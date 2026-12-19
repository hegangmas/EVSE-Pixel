// Cross-link fixture only. No board deployment.
#include "ports.h"
void protocol_feed(const uint8_t *p,uint16_t n) { (void)p; (void)n; }
void protocol_poll(void) {}
void effect_render(Frame *p,uint8_t m,uint8_t g,uint32_t t) {
    (void)m; (void)g;
    demo_render(p,t);
}
