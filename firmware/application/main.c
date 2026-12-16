#include "pixel.h"
volatile unsigned smoke_signature;
int main(void) {
    Frame frame;
    uint8_t pwm[192];
    demo_render(&frame, 0);
    frame_pack(&frame, pwm);
    smoke_signature = 0x50495800u | pwm[0];
    for (;;) __asm__ volatile ("wfi");
}
