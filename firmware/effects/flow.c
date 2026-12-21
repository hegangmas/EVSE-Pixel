#include "flow.h"
#include "fx_util.h"

/*
 * Charging-session simulation effect (7th built-in effect, case 6).
 *
 * Matches the tuned Studio replay semantics ("typical-night") plus a 10 s
 * steady warm-white hold before looping back to the beginning:
 *   0..2 s   plugged   : amber breathing at 32% SOC (0.12..0.42)
 *   2..41 s  charging  : green upward flow, rated speed (2.4 s period), 32->80% SOC,
 *                        wave brightness 0.44..1.00 (112..255 Q8)
 *   41..57 s trickle   : power tapers 98%->22%, wave slows smoothly (integrated
 *                        phase, never reverses), slight warm tint, 80->90% SOC
 *   57..60 s complete  : 3 s full-column warm-white surge celebration (0.9 s period,
 *                        brightness 0.10..1.00, 26..255 Q8)
 *   60..70 s complete  : steady warm white capped at 36% brightness (90% SOC),
 *                        held for 10 s, then loops cleanly from t=0
 *
 * Pure integer fixed-point math (no float/libm, stateless in elapsed_ms).
 */

static const uint32_t T_PLUG_END_MS     = 2000u;
static const uint32_t T_FLAT_END_MS     = 41000u;
static const uint32_t T_TRICKLE_END_MS  = 57000u;
static const uint32_t T_CELEB_END_MS    = 60000u;
static const uint32_t T_LOOP_MS         = 70000u;

static const uint32_t RATED_PERIOD_MS   = 2400u;
static const uint32_t POWER_FULL_Q8     = 251u; /* 0.98 * 256 */
static const uint32_t POWER_MIN_Q8      = 56u;  /* 0.22 * 256 */
static const uint32_t WARM_WHITE_CAP_Q8 = 92u;  /* 0.36 * 256 */

/* Column geometry: x=2..5 main body, x=1/6 shoulders at ~0.35 gain. */
static const uint8_t COL_GAIN[8] = { 0u, 90u, 255u, 255u, 255u, 255u, 90u, 0u };

static uint32_t mix_u8(uint32_t a, uint32_t b, uint32_t frac_q8) {
    return (a * (256u - frac_q8) + b * frac_q8 + 128u) >> 8;
}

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
static int32_t wave_interp_i8(uint32_t ph_q8) {
    uint32_t idx = (ph_q8 >> 8) & 255u;
    uint32_t frac = ph_q8 & 255u;
    int32_t a = sin_step_i8(idx);
    int32_t b = sin_step_i8((idx + 1u) & 255u);
    return a + (((b - a) * (int32_t)frac) >> 8);
}

static uint32_t breath_q8(uint32_t t_ms, uint32_t period_ms, uint32_t lo_q8, uint32_t hi_q8) {
    uint32_t ph = ((t_ms % period_ms) * 256u) / period_ms;
    uint32_t w = (uint32_t)(fx_wave_i8(ph) + 128); /* 0..255 */
    return lo_q8 + ((hi_q8 - lo_q8) * w) / 255u;
}

void flow_render(Frame *dst, uint32_t elapsed_ms) {
    uint32_t t = elapsed_ms % T_LOOP_MS;

    enum { ST_PLUGGED, ST_CHARGING, ST_TRICKLE, ST_CELEBRATE, ST_STEADY } state;
    uint32_t soc_q8;          /* 0..25600 (100% = 25600) */
    uint32_t flow_ph_q8 = 0u; /* 1/65536 cycle (sub-step phase, analytical integral) */

    if (t < T_PLUG_END_MS) {
        state = ST_PLUGGED;
        soc_q8 = 32u * 256u;
    } else if (t < T_FLAT_END_MS) {
        uint32_t dt = t - T_PLUG_END_MS;
        uint32_t span = T_FLAT_END_MS - T_PLUG_END_MS;
        state = ST_CHARGING;
        soc_q8 = (32u * 256u) + (dt * (48u * 256u)) / span;
        flow_ph_q8 = (dt * POWER_FULL_Q8 * 256u) / RATED_PERIOD_MS;
    } else if (t < T_TRICKLE_END_MS) {
        uint32_t flat_span = T_FLAT_END_MS - T_PLUG_END_MS;
        uint32_t flat_end_ph_q8 = (flat_span * POWER_FULL_Q8 * 256u) / RATED_PERIOD_MS;
        uint32_t dt = t - T_FLAT_END_MS;
        uint32_t span = T_TRICKLE_END_MS - T_FLAT_END_MS;
        uint32_t u_q10 = (dt * 1024u) / span; /* 0..1024 */
        /* Exact integral of linear power taper p0 -> p1 over [0, dt]. */
        uint32_t avg_p_q8 = POWER_FULL_Q8 - (((POWER_FULL_Q8 - POWER_MIN_Q8) * u_q10) >> 11);
        state = ST_TRICKLE;
        soc_q8 = (80u * 256u) + (((dt * (10u * 256u)) / span) * avg_p_q8) / 154u;
        if (soc_q8 > 90u * 256u) soc_q8 = 90u * 256u;
        flow_ph_q8 = flat_end_ph_q8 + (dt * avg_p_q8 * 256u) / RATED_PERIOD_MS;
    } else if (t < T_CELEB_END_MS) {
        state = ST_CELEBRATE;
        soc_q8 = 90u * 256u;
    } else {
        state = ST_STEADY;
        soc_q8 = 90u * 256u;
    }

    uint32_t fill_rows_q8 = (soc_q8 * 8u) / 100u; /* 0..2048 (8 rows) */
    uint32_t celeb_age_ms = (state == ST_CELEBRATE) ? (t - T_TRICKLE_END_MS) : 0u;

    for (int row_from_bottom = 0; row_from_bottom < 8; ++row_from_bottom) {
        int32_t cov_q8 = (int32_t)fill_rows_q8 - row_from_bottom * 256;
        if (state == ST_CELEBRATE) cov_q8 = 256;
        if (cov_q8 <= 0) {
            int y = 7 - row_from_bottom;
            for (int x = 0; x < 8; ++x) {
                dst->rgb[y][x][0] = 0u;
                dst->rgb[y][x][1] = 0u;
                dst->rgb[y][x][2] = 0u;
            }
            continue;
        }
        if (cov_q8 > 256) cov_q8 = 256;

        uint32_t r = 0u, g = 0u, b = 0u;
        uint32_t level_q8 = 0u;

        if (state == ST_PLUGGED) {
            r = 255u; g = 158u; b = 64u;
            level_q8 = ((uint32_t)cov_q8 * breath_q8(t, 3000u, 31u, 108u)) >> 8;
        } else if (state == ST_CHARGING || state == ST_TRICKLE) {
            uint32_t ph_q8 = (uint32_t)(row_from_bottom * 32 * 256) - flow_ph_q8;
            /* wave = 0.72 + 0.28 * sin(...) in 0.44..1.00 -> 112..255 Q8. */
            int32_t w_raw = 184 + (wave_interp_i8(ph_q8) * 72) / 127;
            uint32_t wave_q8 = w_raw < 0 ? 0u : (w_raw > 256 ? 256u : (uint32_t)w_raw);
            uint32_t crest_q8 = 0u;
            if (wave_q8 > 220u) {
                crest_q8 = ((wave_q8 - 220u) * 256u) / 36u;
                if (crest_q8 > 256u) crest_q8 = 256u;
            }
            r = mix_u8(26u, 150u, crest_q8);
            g = mix_u8(205u, 255u, crest_q8);
            b = mix_u8(88u, 196u, crest_q8);
            if (soc_q8 > 80u * 256u) {
                /* Smoothly fade in 25% warm tint across 80%..85% SOC. */
                uint32_t ramp_q8 = ((soc_q8 - 80u * 256u) * 256u) / (5u * 256u);
                if (ramp_q8 > 256u) ramp_q8 = 256u;
                uint32_t tint_q8 = (ramp_q8 * 64u + 128u) >> 8;
                if (tint_q8 > 0u) {
                    r = mix_u8(r, 240u, tint_q8);
                    g = mix_u8(g, 170u, tint_q8);
                    b = mix_u8(b, 60u, tint_q8);
                }
            }
            level_q8 = ((uint32_t)cov_q8 * wave_q8 + 128u) >> 8;
        } else if (state == ST_CELEBRATE) {
            uint32_t surge_ph = ((uint32_t)(row_from_bottom * 32) - ((celeb_age_ms * 256u) / 900u)) & 255u;
            /* surge = 0.55 + 0.45 * sin(...) in 0.10..1.00 -> 26..255 Q8.
             * fx_wave_i8 is -cos shaped, so add +64 to align with sin. */
            int32_t s_raw = 141 + (fx_wave_i8(surge_ph + 64u) * 115) / 128;
            uint32_t surge_q8 = s_raw < 0 ? 0u : (s_raw > 256 ? 256u : (uint32_t)s_raw);
            r = 255u; g = 235u; b = 205u;
            level_q8 = surge_q8;
        } else { /* ST_STEADY */
            r = 255u; g = 214u; b = 170u;
            level_q8 = ((uint32_t)cov_q8 * WARM_WHITE_CAP_Q8) >> 8;
        }

        int y = 7 - row_from_bottom;
        for (int x = 0; x < 8; ++x) {
            uint32_t gain = COL_GAIN[x];
            if (gain == 0u) {
                dst->rgb[y][x][0] = 0u;
                dst->rgb[y][x][1] = 0u;
                dst->rgb[y][x][2] = 0u;
                continue;
            }
            uint32_t lg_q8 = (level_q8 * gain + 128u) >> 8;
            dst->rgb[y][x][0] = fx_clamp_u8((int32_t)((r * lg_q8 + 128u) >> 8));
            dst->rgb[y][x][1] = fx_clamp_u8((int32_t)((g * lg_q8 + 128u) >> 8));
            dst->rgb[y][x][2] = fx_clamp_u8((int32_t)((b * lg_q8 + 128u) >> 8));
        }
    }
}
