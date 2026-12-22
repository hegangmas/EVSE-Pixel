#pragma once
#include "pixel.h"
#include <stdint.h>

/*
 * Charging light experience v2 — shared continuity, choreography, and
 * semantic renderer.
 *
 * Pure integer fixed-point math (no float/libm, no dynamic allocation, no
 * mutable global state). Callers own a ChargeV2State instance and advance it
 * with charge_v2_step() before calling charge_v2_render().
 *
 * See docs/product/charging-light-experience-v2.md for the product spec.
 */

enum {
    CV2_UNPLUGGED = 0,
    CV2_PLUGGED   = 1,
    CV2_WAITING   = 2,
    CV2_CHARGING  = 3,
    CV2_COMPLETE  = 4,
    CV2_FAULT     = 5
};

enum {
    CV2_FAULT_NONE     = 0,
    CV2_FAULT_WARN     = 1, /* amber-red slow breath, charging flow continues */
    CV2_FAULT_STOP     = 2, /* red 1.6 s breath, height & flow frozen */
    CV2_FAULT_CRITICAL = 3  /* red double-pulse, height & flow frozen */
};

enum {
    CV2_FLAG_NIGHT = 1u << 0,
    CV2_FLAG_WAKE  = 1u << 1,
    CV2_FLAG_STALE = 1u << 2  /* >10 s without semantic update */
};

/* Event choreography ids (overlay layer; never alters steady semantics). */
enum {
    CV2_EV_NONE       = 0,
    CV2_EV_PLUG_IN    = 1, /* 600 ms rise from bottom with subtle overshoot */
    CV2_EV_IGNITION   = 2, /* 800 ms bottom-to-top bright sweep */
    CV2_EV_TRICKLE    = 3, /* 1200 ms gentle whole-column pulse at 80% SOC */
    CV2_EV_UNPLUG     = 4, /* 500 ms drain downwards */
    CV2_EV_FAULT_RECV = 5, /* 800 ms recovery sweep red -> green */
    CV2_EV_WAKE       = 6  /* 600 ms SOC rise-and-settle replay */
};

typedef struct {
    uint8_t  state;        /* CV2_* */
    uint16_t soc_x10;      /* 0..1000 (0.0..100.0%) */
    uint16_t power_w;      /* instantaneous power (W) */
    uint16_t rated_w;      /* rated power (W), flow normalization baseline */
    uint8_t  target_soc;   /* 0 = no tick, 1..100 = target SOC row */
    uint8_t  fault_level;  /* CV2_FAULT_* */
    uint16_t fault_code;   /* host fault code, 0 = none (display: Studio/App) */
    uint16_t eta_min;      /* minutes until start/complete, 0xFFFF = unknown */
    uint8_t  flags;        /* CV2_FLAG_* */
} ChargeV2Input;

typedef struct {
    /* Current target copy (for rendering semantics & target tick). */
    uint8_t  state;
    uint8_t  fault_level;
    uint16_t fault_code;
    uint8_t  target_soc;
    uint8_t  flags;
    uint16_t eta_min;
    uint16_t soc_x10;
    uint8_t  power_q8;     /* instantaneous power ratio 0..256 */

    /* Continuous smoothed state (Q8 fixed-point, zero hard cuts). */
    int32_t  rgb_q8[3];    /* current base colour 0..65280 (255*256) */
    int32_t  power_sm_q8;  /* smoothed power ratio 0..256 (amplitude/width) */
    int32_t  bright_q8;    /* smoothed global brightness 0..256 */
    int32_t  height_q8;    /* rendered fill height 0..2048 (8*256 rows) */
    int32_t  night_q8;     /* 0 = day, 256 = night */
    int32_t  tint_q8;      /* trickle warm tint 0..64 (0..25%) */
    int32_t  period_ms;    /* smoothed breathing period (ms) */
    int32_t  salience_q8;  /* temporary boost after state change 0..256 */

    /* Continuous phase accumulators (never reset on rate change). */
    uint32_t flow_ph_q8;   /* 1/65536 cycle (sub-step upward wave) */
    uint32_t breath_ph_q8; /* 1/65536 cycle (breathing & fault pulse) */
    uint32_t clock_ms;     /* free-running animation clock (ms) */

    /* State & celebration timing. */
    uint32_t state_age_ms;
    uint32_t celeb_ms;     /* 0..3000 ms during complete celebration */
    uint8_t  celebrating;
    uint8_t  trickle_fired;
    uint8_t  initialized;

    /* Active event choreography overlay. */
    uint8_t  ev_type;
    uint32_t ev_age_ms;
    uint32_t ev_dur_ms;
    uint8_t  ev_snap_soc;  /* start height/ref for unplug drain */
} ChargeV2State;

/* Initialize state to a clean baseline. */
void charge_v2_init(ChargeV2State *s);

/* Snap directly to input (no transitions/choreography; used for scrub/seek). */
void charge_v2_snap(ChargeV2State *s, const ChargeV2Input *in);

/* Advance continuity state, phase accumulators, and choreography by dt_ms. */
void charge_v2_step(ChargeV2State *s, const ChargeV2Input *in, uint32_t dt_ms);

/* Pure render function: converts ChargeV2State into an 8x8 RGB Frame. */
void charge_v2_render(const ChargeV2State *s, Frame *out);
