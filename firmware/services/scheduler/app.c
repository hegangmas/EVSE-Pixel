#include "ports.h"
#if defined(PIXEL_BOOT_MATRIX) || defined(PIXEL_MULTI_EFFECT)
#include "rgb3.h"
#endif
#ifdef PIXEL_MULTI_EFFECT
#include "board.h"
#include "rotate.h"
#include "temporal.h"
#endif
#include <string.h>

enum { OFF, PLUG, WAITING, CHARGING, COMPLETE, STREAM, CHARGE_SEMANTIC };
#ifdef PIXEL_MULTI_EFFECT
enum { GCC_LIMIT=0xFF, TX_TIMEOUT=30 };
#else
enum { GCC_LIMIT=0x20, TX_TIMEOUT=30 };
#endif
/* Software total power budget in (sum_pwm * gcc) units.
 * RevA full-white (48960) @ GCC 0xC0 (9.40M) measured ~1.8 W.
 * Default 5.0M caps full-white at ~0.96 W (GCC ~102) while leaving
 * sparse animations (<40% duty) uncapped at full GCC 0xFF.
 */
#ifndef PIXEL_POWER_BUDGET
#define PIXEL_POWER_BUDGET 5000000u
#endif
static const uint8_t gamma_lut[21][33]={
#include "gamma.inc"
};
static uint8_t gamma_eval(const uint8_t lut[33], uint8_t x) {
    if (x == 255u) return 255u;
    unsigned idx = x >> 3;
    unsigned frac = x & 7u;
    int y0 = lut[idx];
    int y1 = lut[idx + 1u];
    if (idx == 31u) return (uint8_t)(y0 + ((y1 - y0) * (int)frac + 3) / 7);
    return (uint8_t)(y0 + (((y1 - y0) * (int)frac + 4) >> 3));
}
static struct {
    Calibration cal;
    uint32_t failed_at;
    unsigned retries;
    bool restart;
    uint8_t scan, flags[48];
    AppPorts io;
    AppStats stats;
    Frame stream;
    uint8_t pwm[2][192];
    uint32_t last, start, sent_at, init_at;
    uint16_t remainder;
    uint8_t mode, progress, brightness, next;
    bool initialized, pending, failed, blocked;
    uint32_t blocked_at;
#ifdef PIXEL_MULTI_EFFECT
    ChargeV2State charge_state;
    ChargeV2Input charge_input;
    uint32_t charge_last_rx;
    uint32_t charge_last_step;
    TemporalState temporal;
    uint8_t rotation;
    bool rot_armed;
    uint32_t rot_arm_at;
#endif
} app;

#ifdef PIXEL_MULTI_EFFECT
static const Calibration fx_cal[] = {
    {22,{ 55,100, 52},1}, /* 0: Matrix (bright white-mint head + rich emerald tail) */
    {22,{ 68, 30,  0},1}, /* 1: Fireplace (zero-blue rich crimson->amber-gold) */
    {22,{ 50, 85, 88},1}, /* 2: Aurora (deep cyan-emerald & violet) */
    {22,{ 42, 68, 72},1}, /* 3: Plasma (balanced jewel tones, cooler U2) */
    {22,{ 68, 36, 30},1}, /* 4: Lava Lamp (warm gold-orange core + violet liquid) */
    {22,{ 60, 58, 65},1}, /* 5: Fireworks (balanced colors, no red/white blow-out) */
    {22,{ 32,100, 34},1}, /* 6: Flow (deep emerald + subtle mint-aqua crest) */
};
Result app_select_effect(uint8_t id, uint32_t now) {
    if (id >= effect_count()) return FAULT;
    if (app.scan == 1) return BUSY;
    if (app.failed) return FAULT;
    effect_select(id);
    board_set_effect(id);
    temporal_reset(&app.temporal);
    app.cal = id < (sizeof fx_cal / sizeof fx_cal[0]) ? fx_cal[id] : fx_cal[0];
    app.mode = PLUG;
    app.brightness = 100;
    app.start = now;
    return OK;
}
Result app_charge_state(const ChargeV2Input *in, uint32_t now) {
    if (!in || in->state > CV2_FAULT || in->soc_x10 > 1000u ||
        in->target_soc > 100u || in->fault_level > CV2_FAULT_CRITICAL) {
        return FAULT;
    }
    if (app.scan == 1) return BUSY;
    if (app.failed) return FAULT;
    if (app.mode != CHARGE_SEMANTIC) {
        app.cal = fx_cal[6];
        app.brightness = 100;
        app.start = now;
        temporal_reset(&app.temporal);
        charge_v2_init(&app.charge_state);
        app.charge_last_step = now;
        app.mode = CHARGE_SEMANTIC;
    }
    app.charge_input = *in;
    app.charge_last_rx = now;
    return OK;
}
void app_init_rotation(uint8_t rot, bool armed, uint32_t now) {
    app.rotation = rot & 3u;
    app.rot_armed = armed;
    app.rot_arm_at = now;
}
Result app_set_rotation(uint8_t rot) {
    if (rot > 3u) return FAULT;
    app.rotation = rot;
    app.rot_armed = false;
    board_set_rotation(rot);
    return OK;
}
#endif

void app_init(const AppPorts *ports, uint32_t now) {
    memset(&app,0,sizeof app);
    app.io=*ports;
#ifdef PIXEL_MULTI_EFFECT
    uint8_t fx = effect_selected();
    app.cal = fx < (sizeof fx_cal / sizeof fx_cal[0]) ? fx_cal[fx] : fx_cal[0];
    app.mode=PLUG;
    app.brightness=100;
    app.start=now;
#elif defined(PIXEL_BOOT_MATRIX)
    app.cal=(Calibration){22,{100,100,100},1};
    app.mode=PLUG;
    app.brightness=100;
    app.start=now;
#elif defined(PIXEL_BOOT_FIREPLACE)
    app.cal=(Calibration){22,{100,42,22},1};
    app.mode=PLUG;
    app.brightness=100;
    app.start=now;
#else
    app.cal=(Calibration){10,{100,100,100},1};
#endif
    app.last=app.init_at=now;
    app.io.disable();
}

AppStats app_stats(void) { return app.stats; }

static void fault(uint32_t now) {
    app.failed_at=now;
    app.pending=app.blocked=false;
    if (app.scan==1) app.scan=3;
    app.failed=true;
    app.stats.errors++;
    app.io.disable();
}

static void off(void) {
    app.mode=OFF;
    app.io.disable();
}

Result app_state(uint8_t mode, uint8_t progress, uint32_t now) {
    if (mode>COMPLETE || progress>100) return FAULT;
    if (!mode) { app_disconnect(); return OK; }
    if (app.scan==1) return BUSY;
    if (app.failed) return FAULT;
    if (mode!=app.mode) app.start=now;
    app.mode=mode;
    app.progress=progress;

    return OK;
}

Result app_brightness(uint8_t percent) {
    if (app.scan==1) return BUSY;
    if (app.failed || percent>100) return FAULT;
    app.brightness=percent;
    if (!percent) app.io.disable();
    return OK;
}

Result app_frame(const Frame *frame, uint32_t now) {
    if (app.scan==1) return BUSY;
    if (app.failed || !frame) return FAULT;
    app.stream=*frame;
    app.start=now;
    app.mode=STREAM;
    return OK;
}

Result app_calibrate(Calibration c) {
    if (c.gamma10<10 || c.gamma10>30 || c.deghost>1) return FAULT;
    for (unsigned i=0;i<3;i++) if (c.gain[i]>100) return FAULT;
    if (app.scan==1 || app.failed) return BUSY;
    if (app.cal.deghost!=c.deghost) app.restart=true;
    app.cal=c;
    return OK;
}
Result app_scan(void) {
    if (app.failed) return FAULT;
    if (!app.initialized || app.mode || app.pending || app.restart || app.scan==1) return BUSY;
    app.scan=1;
    return OK;
}
uint8_t app_diagnostics(uint8_t flags[48]) {
    if (app.scan==2) memcpy(flags,app.flags,48);
    else memset(flags,0,48);
    return app.scan;
}
void app_disconnect(void) {
    off();
    app.brightness=0;
    if (app.scan==1) {
        app.scan=3;
        app.restart=true;
        app.pending=false;
    }
}

static void service_led(uint32_t now) {
    if (app.failed) {
        if (app.retries>=4 || now-app.failed_at<(250u<<app.retries)) return;
        ++app.retries;
        app.failed=false;
        app.restart=true;
    }
    if (app.restart && !app.pending) {
        app.restart=false;
        app.initialized=false;
        app.init_at=now;
        app.io.disable();
        if (!led_recover()) { fault(now); return; }
        led_deghost(app.cal.deghost);
    }
    if (app.scan==1) {
        Result scan=led_scan(now,app.flags);
        if (scan==FAULT) fault(now);
        else if (scan==OK) {
            app.scan=2;
            app.restart=true;
        }
        return;
    }
    if (!app.initialized) {
        Result r=app.io.init();
        if (r==OK) app.initialized=true;
        else if (r==FAULT || now-app.init_at>=250) fault(now);
    } else if (app.pending) {
        Result r=app.io.poll();
        if (r==OK) {
            app.pending=false;
            app.stats.completed++;
            app.retries=0;
        } else if (r==FAULT || now-app.sent_at>=TX_TIMEOUT) fault(now);
    }
}

static void schedule(uint32_t now) {

    service_led(now);
    if (app.mode==STREAM && now-app.start>=500) off();
    uint32_t elapsed=now-app.last;
    app.last=now;
    uint32_t acc=app.remainder+(elapsed%1000)*60;
    uint32_t due=(elapsed/1000)*60+acc/1000;
    app.remainder=acc%1000;
    if (!due) return;
    app.stats.slots+=due;
    if (app.failed || !app.initialized || app.pending || app.restart || app.scan==1) {
        app.stats.dropped+=due;
        return;
    }
    app.stats.dropped+=due-1;
    Frame f={0};
    if (app.brightness && app.mode) {
        if (app.mode==STREAM) f=app.stream;
#ifdef PIXEL_MULTI_EFFECT
        else if (app.mode==CHARGE_SEMANTIC) {
            ChargeV2Input in = app.charge_input;
            if (now - app.charge_last_rx >= 10000u) in.flags |= CV2_FLAG_STALE;
            uint32_t dt = now - app.charge_last_step;
            if (dt > 100u) dt = 100u;
            app.charge_last_step = now;
            charge_v2_step(&app.charge_state, &in, dt);
            charge_v2_render(&app.charge_state, &f);
        }
#endif
        else app.io.render(&f,app.mode,app.progress,now-app.start);
    }
#ifdef PIXEL_MULTI_EFFECT
    /* Temporal smoothing for demo effects only, in logical coordinates.
       STREAM/CHARGE_SEMANTIC bypass it (see temporal.h). */
    if (app.mode==PLUG && app.brightness)
        temporal_apply(&app.temporal, &f, effect_selected());
    else
        temporal_reset(&app.temporal);
#endif
    uint8_t *out=app.pwm[app.next];
#ifdef PIXEL_MULTI_EFFECT
    /* Rotate before post-processing so per-LED rgb3 calibration below is
       indexed by physical LED position, not logical frame position. */
    if (app.rotation) {
        Frame rf;
        rotate_frame(&f, &rf, app.rotation);
        f = rf;
    }
#endif
    unsigned eff_bri = app.brightness;
#ifdef PIXEL_MULTI_EFFECT
    /* Smooth 320ms cubic ease-in after boot/RESET switch. */
    if (app.mode==PLUG && eff_bri) {
        uint32_t age = now - app.start;
        if (age < 320u) {
            uint32_t u = (age * 256u) / 320u;
            uint32_t ease = (u * u * (768u - 2u * u)) >> 16;
            eff_bri = (eff_bri * ease) >> 8;
        }
    }
#endif
    unsigned desired=app.mode ? GCC_LIMIT*eff_bri : 0;
    uint8_t gcc=(desired+99)/100;
    if (gcc) {
        const uint8_t *curve=gamma_lut[app.cal.gamma10-10];
        unsigned divisor=gcc*10000u;
        uint32_t pwm_sum=0u;
        for (unsigned y=0;y<8;y++)
            for (unsigned x=0;x<8;x++)
                for (unsigned c=0;c<3;c++) {
                    uint8_t *v=&f.rgb[y][x][c];
                    unsigned pwm=gamma_eval(curve,*v);
#ifdef PIXEL_MULTI_EFFECT
                    // Preserve raw diagnostics and host-streamed frames.
                    if (app.mode==PLUG && effect_selected()==0)
                        pwm=rgb3_pwm(pwm,eff_bri,8*y+x,c);
                    unsigned scaled=pwm*desired*app.cal.gain[c];
                    *v=(uint8_t)((scaled+divisor/2u)/divisor);
#elif defined(PIXEL_BOOT_MATRIX)
                    // Preserve raw diagnostics and host-streamed frames.
                    if (app.mode==PLUG)
                        pwm=rgb3_pwm(pwm,app.brightness,8*y+x,c);
                    unsigned scaled=pwm*desired*app.cal.gain[c];
                    *v=(scaled+divisor/2)/divisor;
#else
                    unsigned scaled=pwm*desired*app.cal.gain[c];
                    *v=(scaled+divisor/2)/divisor;
#endif
                    pwm_sum+=*v;
                }
#if PIXEL_POWER_BUDGET > 0
        if (pwm_sum>0u && pwm_sum*(uint32_t)gcc>PIXEL_POWER_BUDGET) {
            uint32_t capped=PIXEL_POWER_BUDGET/pwm_sum;
            gcc=(uint8_t)(capped ? capped : 1u);
        }
#endif
    }
    frame_pack(&f,out);
    Result r=app.io.submit(out,gcc);
    if (r==OK) {
        app.blocked=false;
        app.next^=1;
        app.sent_at=now;
        app.pending=true;
        app.stats.submitted++;
    } else {
        app.stats.dropped++;
        if (!app.blocked) {
            app.blocked=true;
            app.blocked_at=now;
        }
        if (r==FAULT || now-app.blocked_at>=TX_TIMEOUT) fault(now);
    }
}

void app_tick(uint32_t now) {
#ifdef PIXEL_MULTI_EFFECT
    if (app.rot_armed && (now - app.rot_arm_at >= 650u)) {
        app.rot_armed = false;
        board_disarm_rotation();
    }
#endif
    schedule(now);
    app.io.service_usb();
}
