// Cross-link fixture only. No board deployment.
#include "ports.h"
Result led_init(void) { return FAULT; }
Result led_submit(const uint8_t p[192],uint8_t c) { (void)p; (void)c; return FAULT; }
Result led_poll(void) { return FAULT; }
void led_disable(void) {}
void usb_init(void) {}
void usb_poll(void) {}
uint16_t usb_read(uint8_t *p,uint16_t n) { (void)p; (void)n; return 0; }
void protocol_feed(const uint8_t *p,uint16_t n) { (void)p; (void)n; }
void protocol_poll(void) {}
void effect_render(Frame *p,uint8_t m,uint8_t g,uint32_t t) {
    (void)m; (void)g;
    demo_render(p,t);
}
