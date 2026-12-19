#pragma once
#include <stdint.h>
#include "rgb3.inc"

// Called with validated brightness (0..100), row-major LED and RGB indices.
static inline unsigned rgb3_pwm(unsigned pwm, unsigned brightness, unsigned led, unsigned channel) {
    unsigned row = brightness < 10 ? 0 : 1;
    unsigned w = log_weight[brightness];
    unsigned gain = (gain_rgb[row][led][channel] * (16384u-w)
                   + gain_rgb[row+1][led][channel] * w + 8192u) >> 14;
    unsigned result = (pwm * gain + 8192u) >> 14;
    return result > 255u ? 255u : result;
}

/* Optional common per-LED calibration pass for built-in effects (no temporal dithering). */
static inline void rgb3_apply_buffer(uint8_t rgb[64][3], unsigned brightness) {
    for (unsigned led = 0; led < 64u; ++led) {
        for (unsigned ch = 0; ch < 3u; ++ch) {
            rgb[led][ch] = (uint8_t)rgb3_pwm(rgb[led][ch], brightness, led, ch);
        }
    }
}
