#include "board.h"

#ifdef PIXEL_INTEGRATED
static void service_usb(void) {
    static bool online;
    uint8_t packet[64];
    usb_poll();
    if (!usb_online()) {
        if (online) { app_disconnect(); protocol_poll(); }
        online=false;
        return;
    }
    online=true;
    uint16_t n=usb_read(packet,sizeof packet);
    if (n) protocol_feed(packet,n);
    protocol_poll();
}
#endif

int main(void) {
    board_init();
#ifdef PIXEL_INTEGRATED
    if (board_ready()) {
        const AppPorts ports={service_usb,led_init,led_submit,led_poll,led_disable,effect_render};
        usb_init();
        if (!usb_ready()) { for (;;) __asm__ volatile("wfi"); }
        app_init(&ports,board_ms());
        for (;;) app_tick(board_ms());
    }
#endif
    // Missing modules or clock failure: PB0 remains low.
    for (;;) __asm__ volatile("wfi");
}
