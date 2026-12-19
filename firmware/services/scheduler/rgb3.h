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
