// POSIX test peer: actual bench framing, scheduler and render code with fake LED I/O.
#include "ports.h"
#include <stdio.h>
#include <unistd.h>
#include <time.h>
#include <poll.h>
#include <string.h>
static uint32_t ms;
uint32_t board_ms(void) { return ms; }
bool usb_online(void) { return true; }
uint16_t usb_write(const uint8_t *src,uint16_t n) {
    int count=write(1,src,n>5?5:n);
    return count<0?0:count;
}
static Result success(void) { return OK; }
static void noop(void) {}
bool led_recover(void) { return true; }
void led_deghost(bool enable) { (void)enable; }
void ota_poll(uint32_t now_ms) { (void)now_ms; }
void ota_abort(void) {}
uint8_t ota_begin(const uint8_t *p, uint16_t n, uint32_t now) { (void)p; (void)n; (void)now; return 3; }
uint8_t ota_data(const uint8_t *p, uint16_t n, uint32_t now) { (void)p; (void)n; (void)now; return 3; }
uint8_t ota_commit(uint32_t now) { (void)now; return 3; }
uint8_t ota_info(const uint8_t *p, uint16_t n, uint8_t out[12]) {
    (void)p; (void)n; memset(out, 0, 12); return 3;
}
Result led_scan(uint32_t now,uint8_t flags[48]) {
    (void)now;
    memset(flags,0,48);
    flags[0]=1;
    flags[47]=128;
    return OK;
}
static Result submit(const uint8_t *data,uint8_t gcc) {
    (void)data;
    return gcc<=32?OK:FAULT;
}
int main(void) {
    struct pollfd fd={0,POLLIN,0};
    AppPorts api={protocol_poll,success,submit,success,noop,effect_render};
    app_init(&api,0);
    if (write(2,"R",1)!=1) return 1;
    while (poll(&fd,1,1)>=0) {
        if (fd.revents&POLLIN) {
            uint8_t buf[64];
            int n=read(0,buf,sizeof buf);
            if (n<=0) break;
            protocol_feed(buf,n);
        } else if (fd.revents) break;
        app_tick(++ms);
    }
}

bool ota_info_step(uint8_t out[12]) { (void)out; return true; }
