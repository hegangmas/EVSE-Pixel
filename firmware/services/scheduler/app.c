#include "ports.h"
#include <string.h>

enum { OFF, PLUG, WAITING, CHARGING, COMPLETE, STREAM };
enum { GCC_LIMIT=0x20, TX_TIMEOUT=30 };
static struct {
    AppPorts io;
    AppStats stats;
    Frame stream;
    uint8_t pwm[2][192];
    uint32_t last, start, sent_at, init_at;
    uint16_t remainder;
    uint8_t mode, progress, brightness, next;
    bool initialized, pending, failed, blocked;
    uint32_t blocked_at;
} app;

void app_init(const AppPorts *ports, uint32_t now) {
    memset(&app,0,sizeof app);
    app.io=*ports;
    app.last=app.init_at=now;
    app.io.disable();
}

AppStats app_stats(void) { return app.stats; }

static void fault(void) {
    app.failed=true;
    app.stats.errors++;
    app.io.disable();
}

static void off(void) {
    app.mode=OFF;
    app.io.disable();
}

Result app_state(uint8_t mode, uint8_t progress, uint32_t now) {
    if (app.failed || mode>COMPLETE || progress>100) return FAULT;
    if (mode!=app.mode) app.start=now;
    app.mode=mode;
    app.progress=progress;
    if (!mode) off();
    return OK;
}

Result app_brightness(uint8_t percent) {
    if (app.failed || percent>100) return FAULT;
    app.brightness=percent;
    if (!percent) app.io.disable();
    return OK;
}

Result app_frame(const Frame *frame, uint32_t now) {
    if (app.failed || !frame) return FAULT;
    app.stream=*frame;
    app.start=now;
    app.mode=STREAM;
    return OK;
}

static void service_led(uint32_t now) {
    if (app.failed) return;
    if (!app.initialized) {
        Result r=app.io.init();
        if (r==OK) app.initialized=true;
        else if (r==FAULT || now-app.init_at>=250) fault();
    } else if (app.pending) {
        Result r=app.io.poll();
        if (r==OK) {
            app.pending=false;
            app.stats.completed++;
        } else if (r==FAULT || now-app.sent_at>=TX_TIMEOUT) fault();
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
    if (app.failed || !app.initialized || app.pending) {
        app.stats.dropped+=due;
        return;
    }
    app.stats.dropped+=due-1;
    Frame f={0};
    if (app.brightness && app.mode) {
        if (app.mode==STREAM) f=app.stream;
        else app.io.render(&f,app.mode,app.progress,now-app.start);
    }
    uint8_t *out=app.pwm[app.next];
    frame_pack(&f,out);
    for (unsigned i=0;i<192;++i)
        out[i]=(out[i]*app.brightness+50u)/100u;
    uint8_t gcc=(app.brightness && app.mode) ? GCC_LIMIT : 0;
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
        if (r==FAULT || now-app.blocked_at>=TX_TIMEOUT) fault();
    }
}

void app_tick(uint32_t now) {
    schedule(now);
    app.io.service_usb();
}
