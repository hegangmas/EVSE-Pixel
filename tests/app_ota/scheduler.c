#include <assert.h>
#include <string.h>
#include "ports.h"

static unsigned retries;
static bool recover_ok;
bool led_recover(void) { retries++; return recover_ok; }
static bool bias;
void led_deghost(bool enabled) { bias=enabled; }
Result led_scan(uint32_t now,uint8_t flags[48]) {
    (void)now;
    flags[0]=1;
    return OK;
}
static unsigned usb,disabled,calls;
static const uint8_t *inflight;
static uint8_t snapshot[192],current;
static Result completion=OK, submission=OK, initialization=OK;
static void service(void) { ++usb; }
static void disable(void) { ++disabled; }
static Result init(void) { return initialization; }
static Result poll(void) {
    assert(inflight && !memcmp(inflight,snapshot,192));
    return completion;
}
static Result submit(const uint8_t pwm[192],uint8_t gcc) {
    assert(gcc<=32);
    if (submission!=OK) return submission;
    assert(pwm!=inflight);
    inflight=pwm;
    memcpy(snapshot,pwm,192);
    current=gcc;
    return OK;
}
static void render(Frame *f,uint8_t mode,uint8_t progress,uint32_t elapsed) {
    assert(mode>=1 && mode<=4 && progress==65);
    ++calls;
    f->rgb[0][0][0]=elapsed ? 255 : 0;
}
static void start(uint32_t t) {
    AppPorts api={service,init,submit,poll,disable,render};
    inflight=NULL;
    completion=submission=initialization=OK;
    app_init(&api,t);
}
int main(void) {
    uint32_t t=UINT32_MAX-123;
    start(t);
    assert(app_brightness(101)==FAULT && app_state(5,0,t)==FAULT);
    assert(app_state(3,65,t)==OK && app_brightness(50)==OK);
    for (unsigned i=0;i<=60000;i++) app_tick(t+i);
    AppStats s=app_stats();
    assert(s.slots==3600 && s.submitted==3600 && s.completed==3599);
    assert(!s.dropped && !s.errors && calls==3600 && usb==60001);
    app_tick(t+60001);
    assert(app_stats().completed==3600 && snapshot[0]==255 && current==16);
    start(0);
    app_tick(17);
    assert(!current && !snapshot[0]);
    Frame frame;
    memset(&frame,255,sizeof frame);
    assert(app_frame(&frame,17)==OK && app_brightness(100)==OK);
    memset(&frame,0,sizeof frame);
    app_tick(34);
    assert(snapshot[0]==255 && current==32);
    app_tick(516);
    assert(current==32);
    app_tick(517);
    app_tick(534);
    assert(!current && !snapshot[0]);
    start(0);
    app_tick(1000);
    assert(app_stats().dropped==59);
    completion=BUSY;
    app_tick(1017);
    assert(app_stats().dropped==60);
    unsigned d=disabled;
    app_tick(1030);
    assert(app_stats().errors==1 && disabled==d+1 && app_frame(&frame,1030)==FAULT);
    start(0);
    submission=BUSY;
    app_tick(17);
    assert(app_stats().dropped==1 && !app_stats().submitted);
    app_tick(51);
    assert(app_stats().errors==1);
    start(0);
    submission=FAULT;
    app_tick(34);
    assert(app_stats().errors==1);
    start(0);
    initialization=BUSY;
    app_tick(250);
    assert(app_stats().errors==1);
    start(0);
    for (unsigned i=1;i<=4;i++) {
        assert(app_state(i,65,i*20-1)==OK && app_brightness(10)==OK);
        app_tick(i*20);
    }
    assert(calls==3604);
    start(0);
    initialization=FAULT;
    app_tick(0);
    app_tick(249);
    assert(!retries);
    app_tick(250); app_tick(750); app_tick(1750); app_tick(3750); app_tick(9999);
    assert(retries==4 && app_stats().errors==5);
    start(0);
    initialization=FAULT;
    app_tick(0);
    recover_ok=true;
    initialization=OK;
    app_tick(250);
    app_tick(251);
    assert(app_scan()==OK && app_frame(&frame,251)==BUSY);
    app_tick(252);
    uint8_t bits[48];
    assert(app_diagnostics(bits)==2 && bits[0]==1);
    bias=false;
    app_tick(253);
    assert(bias);
    assert(app_calibrate((Calibration){22,{50,100,100},0})==OK);
    assert(app_calibrate((Calibration){31,{50,100,100},0})==FAULT);
    memset(&frame,128,sizeof frame);
    assert(app_frame(&frame,254)==OK && app_brightness(10)==OK);
    app_tick(270);
    assert(!bias);
    assert(current==4 && snapshot[0]==22 && snapshot[16]==45);
    app_disconnect();
    app_tick(300);
    assert(!current && !snapshot[0]);
    start(0);
    memset(&frame,255,sizeof frame);
    assert(app_frame(&frame,0)==OK);
    for (unsigned b=1;b<=100;b++) {
        assert(app_brightness(b)==OK);
        app_tick(17*b);
        assert(current>0 && current<=32);
        int error=current*snapshot[0]*100-32*255*(int)b;
        assert(error>=-1600 && error<=1600);
        assert(app_frame(&frame,17*b)==OK);
    }
}
