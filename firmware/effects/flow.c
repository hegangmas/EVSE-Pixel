#include "flow.h"
#include "charge_v2.h"

/*
 * Charging-session simulation effect (7th built-in effect, case 6).
 *
 * Drives the shared v2 continuity & choreography engine (charge_v2.c) with a
 * 70 s looping demonstration script:
 *   0..2 s   plugged  : plug-in rise choreography + amber breathing (32% SOC)
 *   2..41 s  charging : ignition sweep, amber->green glide, rated flow (32->80%)
 *   41..57 s trickle  : gentle 80% pulse, smooth warm fade-in, power-coupled
 *                       slower & narrower wave (80->90% SOC)
 *   57..60 s complete : 3 s full-column warm-white surge celebration
 *   60..70 s complete : steady warm white (0.36 cap) held 10 s, then loops
 */

static const uint32_t T_PLUG_END_MS    = 2000u;
static const uint32_t T_FLAT_END_MS    = 41000u;
static const uint32_t T_TRICKLE_END_MS = 57000u;
static const uint32_t T_LOOP_MS        = 70000u;

static const uint16_t RATED_W          = 7000u;
static const uint16_t POWER_FULL_W     = 6860u;
static const uint16_t POWER_MIN_W      = 1540u;

static ChargeV2State sim_state;
static uint32_t sim_last_ms;
static uint8_t sim_ready;

static void script_input(uint32_t t, ChargeV2Input *in) {
    in->rated_w = RATED_W;
    in->target_soc = 90u;
    in->fault_level = CV2_FAULT_NONE;
    in->fault_code = 0u;
    in->eta_min = 0xFFFFu;
    in->flags = 0u;

    if (t < T_PLUG_END_MS) {
        in->state = CV2_PLUGGED;
        in->soc_x10 = 320u;
        in->power_w = 0u;
    } else if (t < T_FLAT_END_MS) {
        uint32_t dt = t - T_PLUG_END_MS;
        uint32_t span = T_FLAT_END_MS - T_PLUG_END_MS;
        in->state = CV2_CHARGING;
        in->soc_x10 = (uint16_t)(320u + (dt * 480u) / span);
        in->power_w = POWER_FULL_W;
    } else if (t < T_TRICKLE_END_MS) {
        uint32_t dt = t - T_FLAT_END_MS;
        uint32_t span = T_TRICKLE_END_MS - T_FLAT_END_MS;
        uint32_t u_q10 = (dt * 1024u) / span;
        uint32_t avg_p = POWER_FULL_W - (((POWER_FULL_W - POWER_MIN_W) * u_q10) >> 11);
        in->state = CV2_CHARGING;
        in->soc_x10 = (uint16_t)(800u + (((dt * 100u) / span) * avg_p) / 4200u);
        if (in->soc_x10 > 900u) in->soc_x10 = 900u;
        in->power_w = (uint16_t)(POWER_FULL_W - (((POWER_FULL_W - POWER_MIN_W) * dt) / span));
    } else {
        in->state = CV2_COMPLETE;
        in->soc_x10 = 900u;
        in->power_w = 0u;
    }
}

void flow_render(Frame *dst, uint32_t elapsed_ms) {
    uint32_t t = elapsed_ms % T_LOOP_MS;
    ChargeV2Input in;

    if (!sim_ready || t < sim_last_ms) {
        ChargeV2Input start_in;
        script_input(0u, &start_in);
        charge_v2_init(&sim_state);
        start_in.state = CV2_UNPLUGGED;
        charge_v2_snap(&sim_state, &start_in);
        sim_last_ms = 0u;
        sim_ready = 1u;
    }

    /* Advance in bounded steps so large jumps stay smooth & deterministic. */
    while (sim_last_ms < t) {
        uint32_t dt = t - sim_last_ms;
        if (dt > 50u) dt = 50u;
        sim_last_ms += dt;
        script_input(sim_last_ms, &in);
        charge_v2_step(&sim_state, &in, dt);
    }

    if (t == 0u) {
        script_input(0u, &in);
        charge_v2_step(&sim_state, &in, 0u);
    }

    charge_v2_render(&sim_state, dst);
}
