#include "fx_util.h"

uint32_t fx_smooth_q8(uint32_t t) {
    return (t * t * (768u - 2u * t)) >> 16;
}

/* Quarter-wave cosine table: round(cos(i * pi / 128) * 127), i = 0..64. */
static const int8_t cos_qtr[65] = {
    127, 127, 127, 127, 126, 126, 126, 125,
    125, 124, 123, 122, 122, 121, 120, 118,
    117, 116, 115, 113, 112, 111, 109, 107,
    106, 104, 102, 100, 98, 96, 94, 92,
    90, 88, 85, 83, 81, 78, 76, 73,
    71, 68, 65, 63, 60, 57, 54, 51,
    49, 46, 43, 40, 37, 34, 31, 28,
    25, 22, 19, 16, 12, 9, 6, 3,
    0,
};

int32_t fx_wave_i8(uint32_t ph) {
    /* True cosine: -cos(ph * 2pi / 256) * 127, ph = 0 -> -127, 128 -> 127.
       Replaces the smooth-triangle approximation, whose odd harmonics made
       breathing/sway motion subtly non-sinusoidal. */
    ph &= 255u;
    if (ph < 64u) return -(int32_t)cos_qtr[ph];
    if (ph < 128u) return (int32_t)cos_qtr[128u - ph];
    if (ph < 192u) return (int32_t)cos_qtr[ph - 128u];
    return -(int32_t)cos_qtr[256u - ph];
}

uint32_t fx_hash2i(int32_t ix, int32_t iy) {
    uint32_t n = (uint32_t)ix * 374761393u + (uint32_t)iy * 668265263u;
    n = (n ^ (n >> 13)) * 1274126177u;
    n ^= n >> 16;
    return n & 255u;
}

uint32_t fx_noise2d_q8(int32_t xq, int32_t yq) {
    int32_t ix = xq >> 8;
    int32_t iy = yq >> 8;
    uint32_t fx = fx_smooth_q8((uint32_t)(xq & 255));
    uint32_t fy = fx_smooth_q8((uint32_t)(yq & 255));

    uint32_t a = fx_hash2i(ix, iy);
    uint32_t b = fx_hash2i(ix + 1, iy);
    uint32_t c = fx_hash2i(ix, iy + 1);
    uint32_t d = fx_hash2i(ix + 1, iy + 1);

    int32_t ab = (int32_t)a + ((((int32_t)b - (int32_t)a) * (int32_t)fx) >> 8);
    int32_t cd = (int32_t)c + ((((int32_t)d - (int32_t)c) * (int32_t)fx) >> 8);
    return (uint32_t)(ab + (((cd - ab) * (int32_t)fy) >> 8));
}

uint32_t fx_fbm_q8(int32_t xq, int32_t yq) {
    uint32_t n0 = fx_noise2d_q8(xq, yq);
    uint32_t n1 = fx_noise2d_q8(xq * 2 + 2892, yq * 2 + 1459);
    return (n0 * 176u + n1 * 80u) >> 8;
}
