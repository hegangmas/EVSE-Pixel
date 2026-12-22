#include "charge_v2.h"
#include "fx_util.h"
#include <string.h>

/*
 * Charging light experience v2 — shared continuity, choreography, and
 * semantic renderer.
 *
 * Key properties:
 * - Zero hard cuts: colour, power amplitude/width, brightness, and night
 *   factor all glide via first-order exponential low-pass smoothing (strictly
 *   overshoot-free). Only fault attacks quickly (~120 ms).
 * - Continuous phase integration: changing charging power or breathing period
 *   only adjusts angular velocity, never jumping phase.
 * - Pure integer fixed-point math: no float, no libm, no globals.
 */

/* Base palette (0..255). */
static const uint8_t COL_OFF[3]        = {   0u,   0u,   0u };
static const uint8_t COL_PLUGGED[3]    = { 255u, 158u,  64u };
static const uint8_t COL_WAITING[3]    = {  64u, 128u, 255u };
static const uint8_t COL_WAIT_NIGHT[3] = {  72u,  86u, 210u }; /* indigo */
static const uint8_t COL_CHARGING[3]   = {  26u, 205u,  88u };
static const uint8_t COL_CREST[3]      = { 150u, 255u, 196u };
static const uint8_t COL_TRICKLE[3]    = { 240u, 170u,  60u };
static const uint8_t COL_COMPLETE[3]   = { 255u, 214u, 170u }; /* warm white */
static const uint8_t COL_CELEB[3]      = { 255u, 235u, 205u };
static const uint8_t COL_WARN[3]       = { 255u, 108u,  42u }; /* amber-red */
static const uint8_t COL_FAULT[3]      = { 255u,  48u,  40u };

/* Timing & brightness constants (single source of truth). */
static const uint32_t RATED_PERIOD_MS  = 2400u;
static const uint32_t CELEB_DUR_MS     = 3000u;
static const uint32_t EMBER_HOLD_MS    = 60000u;  /* 1 min at 0.36 cap */
static const uint32_t EMBER_FADE_MS    = 180000u; /* 3 min fade to ember */
static const uint32_t WARM_CAP_Q8      = 92u;     /* 0.36 * 256 */
static const uint32_t EMBER_CAP_Q8     = 22u;     /* ~8.6% * 256 */
static const uint32_t NIGHT_CAP_Q8     = 38u;     /* ~15% * 256 */
static const uint32_t STALE_CAP_Q8     = 115u;    /* ~45% * 256 */
static const uint32_t TARGET_TICK_V    = 26u;     /* dim target marker */

/* Quarter-wave sine table: round(sin(i * pi / 128) * 127) for i = 0..64. */
static const int8_t SIN_QTR[65] = {
      0,   3,   6,   9,  12,  16,  19,  22,  25,  28,  31,  34,  37,  40,  43,  46,
     49,  51,  54,  57,  60,  63,  65,  68,  71,  73,  76,  78,  81,  83,  85,  88,
     90,  92,  94,  96,  98, 100, 102, 104, 106, 107, 109, 111, 112, 113, 115, 116,
    117, 118, 120, 121, 122, 122, 123, 124, 125, 125, 126, 126, 126, 127, 127, 127,
    127
};

static int32_t sin_step_i8(uint32_t step) {
    step &= 255u;
    if (step < 64u)  return  (int32_t)SIN_QTR[step];
    if (step < 128u) return  (int32_t)SIN_QTR[128u - step];
    if (step < 192u) return -(int32_t)SIN_QTR[step - 128u];
    return -(int32_t)SIN_QTR[256u - step];
}

/* Linearly interpolated sine from Q8 phase (65536 = full cycle) -> -127..127. */
static int32_t sin_q8(uint32_t ph_q8) {
    uint32_t idx = (ph_q8 >> 8) & 255u;
    uint32_t frac = ph_q8 & 255u;
    int32_t a = sin_step_i8(idx);
    int32_t b = sin_step_i8((idx + 1u) & 255u);
    return a + (((b - a) * (int32_t)frac) >> 8);
}

static uint32_t mix_u8(uint32_t a, uint32_t b, uint32_t frac_q8) {
    return (a * (256u - frac_q8) + b * frac_q8 + 128u) >> 8;
}

static int32_t clamp_i32(int32_t v, int32_t lo, int32_t hi) {
    return v < lo ? lo : (v > hi ? hi : v);
}

/* First-order fixed-point low-pass step toward target with time constant tau_ms. */
static int32_t lpf_step(int32_t cur, int32_t target, uint32_t dt_ms, uint32_t tau_ms) {
    int32_t diff = target - cur;
    if (diff == 0 || dt_ms == 0u) return cur;
    if (tau_ms == 0u || dt_ms >= tau_ms) return target;
    int32_t delta = (int32_t)(((int64_t)diff * (int64_t)dt_ms) / (int64_t)tau_ms);
    if (delta == 0) return cur + (diff > 0 ? 1 : -1);
    return cur + delta;
}

static void target_rgb(const ChargeV2Input *in, uint8_t out[3]) {
    const uint8_t *src = COL_OFF;
    switch (in->state) {
    case CV2_PLUGGED:  src = COL_PLUGGED; break;
    case CV2_WAITING:  src = (in->flags & CV2_FLAG_NIGHT) ? COL_WAIT_NIGHT : COL_WAITING; break;
    case CV2_CHARGING: src = COL_CHARGING; break;
    case CV2_COMPLETE: src = COL_COMPLETE; break;
    case CV2_FAULT:
        src = (in->fault_level == CV2_FAULT_WARN) ? COL_WARN : COL_FAULT;
        break;
    default: src = COL_OFF; break;
    }
    out[0] = src[0]; out[1] = src[1]; out[2] = src[2];
}

static uint32_t target_period_ms(const ChargeV2Input *in) {
    if (in->state == CV2_PLUGGED)  return 3000u;
    if (in->state == CV2_COMPLETE) return 8000u;
    if (in->state == CV2_FAULT) {
        if (in->fault_level == CV2_FAULT_WARN)     return 3000u;
        if (in->fault_level == CV2_FAULT_CRITICAL) return 1800u;
        return 1600u;
    }
    if (in->state == CV2_WAITING) {
        /* Shorter period as start time approaches (1500..5000 ms). */
        if (in->eta_min == 0xFFFFu || in->eta_min >= 180u) return 5000u;
        if (in->eta_min <= 1u) return 1400u;
        return 1400u + ((uint32_t)in->eta_min * 3600u) / 180u;
    }
    return 3000u;
}

static uint32_t power_ratio_q8(const ChargeV2Input *in) {
    if (in->state != CV2_CHARGING &&
        !(in->state == CV2_FAULT && in->fault_level == CV2_FAULT_WARN)) {
        return 0u;
    }
    if (in->rated_w == 0u) return 0u;
    uint32_t p = ((uint32_t)in->power_w * 256u) / (uint32_t)in->rated_w;
    if (in->state == CV2_FAULT && in->fault_level == CV2_FAULT_WARN) {
        p = (p * 128u) >> 8; /* slower warning flow */
    }
    return p > 256u ? 256u : p;
}

static uint32_t target_tint_q8(const ChargeV2Input *in) {
    if (in->state != CV2_CHARGING || in->soc_x10 <= 800u) return 0u;
    uint32_t ramp_q8 = ((uint32_t)(in->soc_x10 - 800u) * 256u) / 50u; /* 80..85% */
    if (ramp_q8 > 256u) ramp_q8 = 256u;
    return (ramp_q8 * 64u + 128u) >> 8; /* 0..64 (0..25%) */
}

static void start_event(ChargeV2State *s, uint8_t ev_type, uint32_t dur_ms) {
    s->ev_type = ev_type;
    s->ev_age_ms = 0u;
    s->ev_dur_ms = dur_ms;
    s->ev_snap_soc = (uint8_t)(s->soc_x10 / 10u);
    s->salience_q8 = 256;
}

void charge_v2_init(ChargeV2State *s) {
    memset(s, 0, sizeof *s);
    s->period_ms = 3000;
    s->bright_q8 = 256;
}

void charge_v2_snap(ChargeV2State *s, const ChargeV2Input *in) {
    uint8_t rgb[3];
    target_rgb(in, rgb);
    memset(s, 0, sizeof *s);
    s->state = in->state;
    s->fault_level = in->fault_level;
    s->fault_code = in->fault_code;
    s->target_soc = in->target_soc;
    s->flags = in->flags;
    s->eta_min = in->eta_min;
    s->soc_x10 = in->soc_x10 > 1000u ? 1000u : in->soc_x10;
    s->power_q8 = (uint8_t)power_ratio_q8(in);
    s->rgb_q8[0] = (int32_t)rgb[0] * 256;
    s->rgb_q8[1] = (int32_t)rgb[1] * 256;
    s->rgb_q8[2] = (int32_t)rgb[2] * 256;
    s->power_sm_q8 = (int32_t)s->power_q8;
    s->bright_q8 = (in->state == CV2_UNPLUGGED) ? 0 : 256;
    s->height_q8 = ((int32_t)s->soc_x10 * 2048) / 1000;
    s->night_q8 = (in->flags & CV2_FLAG_NIGHT) ? 256 : 0;
    s->tint_q8 = (int32_t)target_tint_q8(in);
    s->period_ms = (int32_t)target_period_ms(in);
    s->state_age_ms = 999999u; /* steady: do not replay entry animation */
    s->initialized = 1u;
}

void charge_v2_step(ChargeV2State *s, const ChargeV2Input *in, uint32_t dt_ms) {
    if (!s->initialized) {
        charge_v2_snap(s, in);
        return;
    }

    uint8_t prev_state = s->state;
    uint16_t clamped_soc = in->soc_x10 > 1000u ? 1000u : in->soc_x10;
    uint8_t wake_edge = (uint8_t)((in->flags & CV2_FLAG_WAKE) && !(s->flags & CV2_FLAG_WAKE));

    /* Detect state transitions and trigger event choreography. */
    if (in->state != prev_state) {
        s->state_age_ms = 0u;
        s->salience_q8 = 256;
        s->celebrating = 0u;
        s->celeb_ms = 0u;
        if (in->state == CV2_PLUGGED && prev_state == CV2_UNPLUGGED) {
            start_event(s, CV2_EV_PLUG_IN, 600u);
        } else if (in->state == CV2_CHARGING && prev_state == CV2_FAULT) {
            start_event(s, CV2_EV_FAULT_RECV, 800u);
        } else if (in->state == CV2_CHARGING) {
            start_event(s, CV2_EV_IGNITION, 800u);
        } else if (in->state == CV2_COMPLETE) {
            s->celebrating = 1u;
            s->celeb_ms = 0u;
        } else if (in->state == CV2_UNPLUGGED && prev_state != CV2_UNPLUGGED) {
            start_event(s, CV2_EV_UNPLUG, 500u);
            s->ev_snap_soc = (uint8_t)(s->soc_x10 / 10u);
        }
        if (in->state != CV2_CHARGING) {
            s->trickle_fired = 0u;
        }
    } else {
        s->state_age_ms += dt_ms;
    }

    if (in->state == CV2_CHARGING && clamped_soc >= 800u && !s->trickle_fired) {
        s->trickle_fired = 1u;
        start_event(s, CV2_EV_TRICKLE, 1200u);
    }
    if (wake_edge && in->state != CV2_UNPLUGGED) {
        start_event(s, CV2_EV_WAKE, 600u);
    }

    s->state = in->state;
    s->fault_level = in->fault_level;
    s->fault_code = in->fault_code;
    s->target_soc = in->target_soc;
    s->flags = in->flags;
    s->eta_min = in->eta_min;
    s->soc_x10 = clamped_soc;
    s->power_q8 = (uint8_t)power_ratio_q8(in);
    s->clock_ms += dt_ms;

    /* Advance celebration timer. */
    if (s->celebrating) {
        s->celeb_ms += dt_ms;
        if (s->celeb_ms >= CELEB_DUR_MS) {
            s->celebrating = 0u;
            s->celeb_ms = CELEB_DUR_MS;
        }
    }

    /* Advance active event choreography overlay. */
    if (s->ev_type != CV2_EV_NONE) {
        s->ev_age_ms += dt_ms;
        if (s->ev_age_ms >= s->ev_dur_ms) {
            s->ev_type = CV2_EV_NONE;
            s->ev_age_ms = 0u;
            s->ev_dur_ms = 0u;
        }
    }

    /* Smooth colour transition: fast attack for fault (120 ms), calm otherwise. */
    uint8_t rgb[3];
    target_rgb(in, rgb);
    uint32_t tau_rgb = 500u;
    if (in->state == CV2_FAULT && in->fault_level >= CV2_FAULT_STOP) {
        tau_rgb = 120u;
    } else if (prev_state == CV2_FAULT && in->state == CV2_CHARGING) {
        tau_rgb = 600u;
    }
    for (int c = 0; c < 3; ++c) {
        s->rgb_q8[c] = lpf_step(s->rgb_q8[c], (int32_t)rgb[c] * 256, dt_ms, tau_rgb);
    }

    /* Smooth power dual-channel (wave amplitude / shoulder width). */
    s->power_sm_q8 = lpf_step(s->power_sm_q8, (int32_t)s->power_q8, dt_ms, 600u);

    /* Smooth trickle warm tint (80%..85% SOC). */
    s->tint_q8 = lpf_step(s->tint_q8, (int32_t)target_tint_q8(in), dt_ms, 300u);

    /* Smooth night mode transition (caller typically ramps, LPF guards edges). */
    int32_t tgt_night = (in->flags & CV2_FLAG_NIGHT) ? 256 : 0;
    s->night_q8 = lpf_step(s->night_q8, tgt_night, dt_ms, 1200u);

    /* Global brightness target (handles unplug fade and stale-link dimming). */
    int32_t tgt_bright = 256;
    if (in->state == CV2_UNPLUGGED) {
        tgt_bright = (s->ev_type == CV2_EV_UNPLUG) ? 256 : 0;
    } else if (in->flags & CV2_FLAG_STALE) {
        tgt_bright = (int32_t)STALE_CAP_Q8;
    }
    s->bright_q8 = lpf_step(s->bright_q8, tgt_bright, dt_ms, 450u);

    /* Salience boost decays gently after state changes. */
    s->salience_q8 = lpf_step(s->salience_q8, 0, dt_ms, 4000u);

    /* Smooth breathing period without resetting breathing phase. */
    s->period_ms = lpf_step(s->period_ms, (int32_t)target_period_ms(in), dt_ms, 800u);
    if (s->period_ms < 800) s->period_ms = 800;

    /* Continuous phase accumulators (only rate changes, never jumps). */
    s->breath_ph_q8 += (dt_ms * 65536u) / (uint32_t)s->period_ms;
    if (s->power_q8 > 0u) {
        s->flow_ph_q8 += (dt_ms * (uint32_t)s->power_q8 * 256u) / RATED_PERIOD_MS;
    }

    /* Rendered column height (SOC follows data directly; unplug drains smoothly). */
    if (s->ev_type == CV2_EV_UNPLUG && s->ev_dur_ms > 0u) {
        uint32_t rem = s->ev_dur_ms - s->ev_age_ms;
        int32_t start_h = ((int32_t)s->ev_snap_soc * 2048) / 100;
        s->height_q8 = (int32_t)(((int64_t)start_h * (int64_t)rem) / (int64_t)s->ev_dur_ms);
    } else if (s->ev_type == CV2_EV_PLUG_IN && s->ev_dur_ms > 0u) {
        /* 0 -> slight overshoot (106%) -> settle at target SOC height. */
        int32_t tgt_h = ((int32_t)s->soc_x10 * 2048) / 1000;
        uint32_t u = (s->ev_age_ms * 256u) / s->ev_dur_ms; /* 0..256 */
        uint32_t h_scale = u < 180u
            ? (fx_smooth_q8((u * 255u) / 180u) * 272u) >> 8 /* 0..1.06 */
            : 272u - (((u - 180u) * 16u) / 76u);           /* 1.06..1.00 */
        s->height_q8 = (tgt_h * (int32_t)h_scale) >> 8;
    } else if (s->ev_type == CV2_EV_WAKE && s->ev_dur_ms > 0u) {
        int32_t tgt_h = ((int32_t)s->soc_x10 * 2048) / 1000;
        uint32_t u = (s->ev_age_ms * 256u) / s->ev_dur_ms;
        int32_t dip = sin_q8(u * 256u); /* 0 -> +127 -> 0 */
        int32_t scale = 256 + (dip * 20) / 127; /* gentle rise & settle */
        s->height_q8 = clamp_i32((tgt_h * scale) >> 8, 0, 2048);
    } else if (in->state == CV2_UNPLUGGED) {
        s->height_q8 = 0;
    } else {
        s->height_q8 = ((int32_t)s->soc_x10 * 2048) / 1000;
    }
}

/* Breath envelope 0..256 for current state/fault rhythm. */
static uint32_t eval_breath_q8(const ChargeV2State *s, uint32_t lo_q8, uint32_t hi_q8) {
    uint32_t w;
    if (s->state == CV2_FAULT && s->fault_level == CV2_FAULT_CRITICAL) {
        /* Double pulse: two brief beats + long calm pause (well under 3 Hz). */
        uint32_t p = (s->breath_ph_q8 >> 8) & 255u;
        if (p < 52u)      w = (uint32_t)(sin_q8((p * 128u * 256u) / 52u) > 0 ? sin_q8((p * 128u * 256u) / 52u) * 2 : 0);
        else if (p >= 78u && p < 130u) w = (uint32_t)(sin_q8(((p - 78u) * 128u * 256u) / 52u) > 0 ? sin_q8(((p - 78u) * 128u * 256u) / 52u) * 2 : 0);
        else w = 0u;
        if (w > 255u) w = 255u;
    } else {
        /* -cos shape: phase 0 is trough, phase 128 is peak. */
        int32_t sv = sin_q8(s->breath_ph_q8 + (192u << 8)); /* -127..127 */
        w = (uint32_t)clamp_i32(sv + 128, 0, 255);
    }
    return lo_q8 + ((hi_q8 - lo_q8) * w + 127u) / 255u;
}

/* Steady complete brightness cap: 0.36 for 1 min, then smooth fade to ember. */
static uint32_t complete_cap_q8(const ChargeV2State *s) {
    if (s->state_age_ms < EMBER_HOLD_MS) {
        return WARM_CAP_Q8;
    }
    uint32_t fade_age = s->state_age_ms - EMBER_HOLD_MS;
    if (fade_age >= EMBER_FADE_MS) {
        return EMBER_CAP_Q8;
    }
    uint32_t frac_q8 = (fade_age * 256u) / EMBER_FADE_MS;
    return mix_u8(WARM_CAP_Q8, EMBER_CAP_Q8, frac_q8);
}

void charge_v2_render(const ChargeV2State *s, Frame *out) {
    memset(out, 0, sizeof *out);
    if (s->bright_q8 <= 0 || (s->height_q8 <= 0 && !s->celebrating)) {
        return;
    }

    uint32_t base_r = (uint32_t)clamp_i32((s->rgb_q8[0] + 128) >> 8, 0, 255);
    uint32_t base_g = (uint32_t)clamp_i32((s->rgb_q8[1] + 128) >> 8, 0, 255);
    uint32_t base_b = (uint32_t)clamp_i32((s->rgb_q8[2] + 128) >> 8, 0, 255);

    /* Night cap multiplier: 1.0 by day -> ~0.15 by night (256 -> 38). */
    uint32_t night_mul_q8 = mix_u8(256u, NIGHT_CAP_Q8, (uint32_t)clamp_i32(s->night_q8, 0, 256));
    uint32_t global_mul_q8 = ((uint32_t)clamp_i32(s->bright_q8, 0, 256) * night_mul_q8 + 128u) >> 8;

    /* Subtle low-frequency breathing shimmer (+-3%) so steady glow feels alive. */
    int32_t n_val = (int32_t)fx_noise2d_q8(32, (int32_t)(s->clock_ms / 180u)) - 128;
    uint32_t micro_mul_q8 = (uint32_t)(256 + (n_val * 8) / 128); /* ~248..264 */

    /* Choreography ignition sweep position (bottom row 0 -> top row 8). */
    int32_t sweep_q8 = -1024;
    if ((s->ev_type == CV2_EV_IGNITION || s->ev_type == CV2_EV_FAULT_RECV) && s->ev_dur_ms > 0u) {
        sweep_q8 = (int32_t)((s->ev_age_ms * 2560u) / s->ev_dur_ms) - 256;
    }

    /* Choreography trickle pulse (1.2 s gentle bloom across column). */
    uint32_t pulse_boost_q8 = 0u;
    if (s->ev_type == CV2_EV_TRICKLE && s->ev_dur_ms > 0u) {
        uint32_t u = (s->ev_age_ms * 256u) / s->ev_dur_ms;
        int32_t sv = sin_q8((u * 128u * 256u) / 256u); /* 0 -> 127 -> 0 */
        if (sv > 0) pulse_boost_q8 = ((uint32_t)sv * 48u) / 127u;
    }

    /* Top liquid-surface row (for subtle meniscus highlight). */
    int top_row = (s->height_q8 > 0) ? ((s->height_q8 - 1) >> 8) : -1;
    int target_row = (s->target_soc > 0u && s->target_soc <= 100u)
        ? (((int)s->target_soc * 8 - 1) / 100)
        : -1;
    if (target_row > 7) target_row = 7;

    /* Power-coupled wave amplitude (second visual channel for power). */
    uint32_t p_sm = (uint32_t)clamp_i32(s->power_sm_q8, 0, 256);
    uint32_t wave_amp = 24u + ((p_sm * 48u + 128u) >> 8); /* 24..72 Q8 */
    uint32_t wave_ctr = 256u - wave_amp;

    for (int row_from_bottom = 0; row_from_bottom < 8; ++row_from_bottom) {
        int y = 7 - row_from_bottom;
        int32_t cov_q8 = s->height_q8 - row_from_bottom * 256;
        if (s->celebrating) cov_q8 = 256;

        /* Dim target SOC tick on unlit target row. */
        if (cov_q8 <= 0) {
            if (row_from_bottom == target_row && s->state != CV2_UNPLUGGED && s->state != CV2_COMPLETE) {
                uint32_t tick = (TARGET_TICK_V * global_mul_q8 + 128u) >> 8;
                out->rgb[y][1][0] = (uint8_t)tick;
                out->rgb[y][1][1] = (uint8_t)tick;
                out->rgb[y][1][2] = (uint8_t)tick;
                out->rgb[y][6][0] = (uint8_t)tick;
                out->rgb[y][6][1] = (uint8_t)tick;
                out->rgb[y][6][2] = (uint8_t)tick;
            }
            continue;
        }
        if (cov_q8 > 256) cov_q8 = 256;

        uint32_t r = base_r, g = base_g, b = base_b;
        uint32_t level_q8;
        uint32_t shoulder_q8 = 90u; /* ~0.35 baseline */

        if (s->celebrating) {
            uint32_t surge_ph = ((uint32_t)(row_from_bottom * 32) - ((s->celeb_ms * 256u) / 900u)) & 255u;
            int32_t s_raw = 141 + (sin_step_i8(surge_ph) * 115) / 127;
            level_q8 = (uint32_t)clamp_i32(s_raw, 0, 256);
            r = COL_CELEB[0]; g = COL_CELEB[1]; b = COL_CELEB[2];
            shoulder_q8 = 110u;
        } else if (s->state == CV2_CHARGING ||
                   (s->state == CV2_FAULT && s->fault_level == CV2_FAULT_WARN)) {
            uint32_t ph_q8 = (uint32_t)(row_from_bottom * 32 * 256) - s->flow_ph_q8;
            int32_t sv = sin_q8(ph_q8); /* -127..127 */
            int32_t w_raw = (int32_t)wave_ctr + (sv * (int32_t)wave_amp) / 127;
            uint32_t wave_q8 = (uint32_t)clamp_i32(w_raw, 0, 256);

            /* Crest colour lift (only strong at rated power). */
            if (wave_q8 > 220u && s->state == CV2_CHARGING) {
                uint32_t crest_q8 = ((wave_q8 - 220u) * 256u) / 36u;
                if (crest_q8 > 256u) crest_q8 = 256u;
                r = mix_u8(r, COL_CREST[0], crest_q8);
                g = mix_u8(g, COL_CREST[1], crest_q8);
                b = mix_u8(b, COL_CREST[2], crest_q8);
            }
            /* Smooth trickle warm tint (80..85% SOC). */
            if (s->tint_q8 > 0) {
                uint32_t tq = (uint32_t)clamp_i32(s->tint_q8, 0, 64);
                r = mix_u8(r, COL_TRICKLE[0], tq);
                g = mix_u8(g, COL_TRICKLE[1], tq);
                b = mix_u8(b, COL_TRICKLE[2], tq);
            }
            /* Elastic shoulder width coupled to power & wave crest. */
            shoulder_q8 = 54u + ((p_sm * 36u + 128u) >> 8) + ((wave_q8 * 24u + 128u) >> 8);
            if (shoulder_q8 > 140u) shoulder_q8 = 140u;

            level_q8 = ((uint32_t)cov_q8 * wave_q8 + 128u) >> 8;
            if (s->state == CV2_FAULT && s->fault_level == CV2_FAULT_WARN) {
                uint32_t br = eval_breath_q8(s, 115u, 256u);
                level_q8 = (level_q8 * br + 128u) >> 8;
            }
        } else if (s->state == CV2_PLUGGED) {
            level_q8 = ((uint32_t)cov_q8 * eval_breath_q8(s, 31u, 108u) + 128u) >> 8;
        } else if (s->state == CV2_WAITING) {
            level_q8 = ((uint32_t)cov_q8 * eval_breath_q8(s, 46u, 128u) + 128u) >> 8;
        } else if (s->state == CV2_FAULT) {
            level_q8 = ((uint32_t)cov_q8 * eval_breath_q8(s, 64u, 243u) + 128u) >> 8;
        } else if (s->state == CV2_COMPLETE) {
            uint32_t cap = complete_cap_q8(s);
            if (s->state_age_ms >= EMBER_HOLD_MS) {
                /* Gentle 8 s slow breath once entering ember phase. */
                uint32_t ember_br = eval_breath_q8(s, 192u, 256u);
                cap = (cap * ember_br + 128u) >> 8;
            }
            level_q8 = ((uint32_t)cov_q8 * cap + 128u) >> 8;
        } else {
            /* Draining unplug fallback. */
            level_q8 = ((uint32_t)cov_q8 * 108u + 128u) >> 8;
        }

        /* Ignition / fault-recovery bright sweep overlay. */
        if (sweep_q8 > -512) {
            int32_t dist = row_from_bottom * 256 - sweep_q8;
            if (dist < 0) dist = -dist;
            if (dist < 384) {
                uint32_t boost = (uint32_t)(((384 - dist) * 180) / 384);
                r = mix_u8(r, 255u, boost);
                g = mix_u8(g, 255u, boost);
                b = mix_u8(b, 245u, boost);
                level_q8 = level_q8 + (((256u - level_q8) * boost + 128u) >> 8);
            }
        }

        /* Subtle meniscus highlight on top liquid-surface row. */
        if (row_from_bottom == top_row && !s->celebrating && s->state != CV2_COMPLETE) {
            uint32_t lift = 28u;
            level_q8 = level_q8 + (((256u - level_q8) * lift + 128u) >> 8);
        }

        /* Trickle pulse overlay. */
        if (pulse_boost_q8 > 0u) {
            level_q8 = level_q8 + (((256u - level_q8) * pulse_boost_q8 + 128u) >> 8);
        }

        /* Global brightness, night cap, and +-3% low-frequency life shimmer. */
        level_q8 = (level_q8 * micro_mul_q8 + 128u) >> 8;
        level_q8 = (level_q8 * global_mul_q8 + 128u) >> 8;
        if (level_q8 > 256u) level_q8 = 256u;

        /* Slight night-mode warmth shift (non-complete/non-fault states). */
        if (s->night_q8 > 0 && s->state != CV2_WAITING && s->state != CV2_FAULT) {
            uint32_t nw = ((uint32_t)clamp_i32(s->night_q8, 0, 256) * 32u + 128u) >> 8;
            r = mix_u8(r, 255u, nw);
            g = mix_u8(g, 200u, nw);
            b = mix_u8(b, 140u, nw);
        }

        for (int x = 0; x < 8; ++x) {
            uint32_t gain = 0u;
            if (x >= 2 && x <= 5)      gain = 255u;
            else if (x == 1 || x == 6) gain = shoulder_q8;
            if (gain == 0u) continue;

            uint32_t lg_q8 = (level_q8 * gain + 128u) >> 8;
            /* Deterministic rising micro-bubbles inside the liquid column during
               charging (density scales with power, zero RNG state, gentle lift). */
            if (s->state == CV2_CHARGING && !s->celebrating && p_sm >= 32u &&
                x >= 2 && x <= 5 && row_from_bottom < top_row) {
                uint32_t col_off = (uint32_t)((x - 2) * 59u);
                uint32_t b_ph = ((s->clock_ms / 18u) + col_off + (uint32_t)(row_from_bottom * 37u)) & 255u;
                uint32_t thresh = 246u - ((p_sm * 18u) >> 8); /* 228..246 */
                if (b_ph > thresh) {
                    uint32_t b_span = 256u - thresh;
                    uint32_t half = b_span >> 1;
                    uint32_t d = b_ph - thresh;
                    uint32_t tri = (d <= half) ? d : (b_span - d);
                    uint32_t b_lift = half ? ((tri * 22u) / half) : 0u; /* smooth 0->22->0 Q8 */
                    uint32_t b_scaled = (b_lift * global_mul_q8 + 128u) >> 8;
                    lg_q8 = lg_q8 + b_scaled;
                    if (lg_q8 > 256u) lg_q8 = 256u;
                }
            }
            out->rgb[y][x][0] = fx_clamp_u8((int32_t)((r * lg_q8 + 128u) >> 8));
            out->rgb[y][x][1] = fx_clamp_u8((int32_t)((g * lg_q8 + 128u) >> 8));
            out->rgb[y][x][2] = fx_clamp_u8((int32_t)((b * lg_q8 + 128u) >> 8));
        }
    }
}
