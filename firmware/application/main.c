#include "board.h"

#if defined(PIXEL_MULTI_EFFECT) && defined(__arm__)
#include <stddef.h>
/* Compact byte-copy memcpy replacing libc's 308 B unrolled version. */
__attribute__((used, noinline, optimize("no-tree-loop-distribute-patterns")))
void *memcpy(void *dst, const void *src, size_t n) {
    unsigned char *d = (unsigned char *)dst;
    const unsigned char *s = (const unsigned char *)src;
    while (n--) *d++ = *s++;
    return dst;
}
#endif

#ifdef PIXEL_USB_BENCH
#include "../services/usb/usb_bench.h"
#endif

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
#ifdef PIXEL_USB_BENCH
    if (usb_bench_active()) {
        usb_bench_poll();
        return;
    }
#endif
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
#ifdef PIXEL_MULTI_EFFECT
        uint8_t fx = 0, rot = 0;
        bool armed = false;
        board_boot_state(effect_count(), &fx, &rot, &armed);
        effect_select(fx);
#endif
        app_init(&ports,board_ms());
#ifdef PIXEL_MULTI_EFFECT
        app_init_rotation(rot, armed, board_ms());
#endif
        for (;;) {
#ifdef PIXEL_USB_BENCH
            if (usb_bench_skip_sched()) {
                usb_bench_poll();
                continue;
            }
#endif
            app_tick(board_ms());
        }
    }
#endif
    // Missing modules or clock failure: PB0 remains low.
    for (;;) __asm__ volatile("wfi");
}
