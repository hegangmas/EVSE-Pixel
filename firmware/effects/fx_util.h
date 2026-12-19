#pragma once
#include <stdint.h>

/* Cubic smoothstep in Q8: t in 0..255 -> 0..255. */
uint32_t fx_smooth_q8(uint32_t t);

/* Smooth periodic wave: phase 0..255 -> -128..127. */
int32_t fx_wave_i8(uint32_t ph);

/* Integer hash for 2D coordinates, returning 0..255. */
uint32_t fx_hash2i(int32_t ix, int32_t iy);

/* 2D value noise taking Q8 coordinates, returning 0..255. */
uint32_t fx_noise2d_q8(int32_t xq, int32_t yq);

/* 2-octave fBm noise taking Q8 coordinates, returning 0..255. */
uint32_t fx_fbm_q8(int32_t xq, int32_t yq);

/* Clamp signed integer to 0..255. */
static inline uint8_t fx_clamp_u8(int32_t v) {
    return v < 0 ? 0u : (v > 255 ? 255u : (uint8_t)v);
}
