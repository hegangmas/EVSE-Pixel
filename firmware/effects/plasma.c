#include "plasma.h"
#include "fx_util.h"

static uint32_t isqrt_u32(uint32_t x) {
    uint32_t r = 0;
    uint32_t bit = 1u << 14;
    while (bit > x) bit >>= 2;
    while (bit != 0) {
        if (x >= r + bit) {
            x -= r + bit;
            r = (r >> 1) + bit;
        } else {
            r >>= 1;
        }
        bit >>= 2;
    }
    return r;
}

/* Cosine palette (Inigo Quilez form): a + b*cos(2pi*(c*t + d)) with
   a=0.46, b=0.54, c=1, d=(0.00, 0.33, 0.67) in Q8. Unlike the old 4-stop
   hard cycle it never passes through muddy brown/grey midpoints: every
   hue stays saturated, which survives the frosted diffuser far better.
   cos is evaluated through fx_wave_i8 (true cosine, phase 256 = 2pi). */
static void palette_rgb(uint8_t idx, uint8_t rgb[3]) {
    static const uint8_t d_off[3] = { 0u, 85u, 171u }; /* d * 256 */
    for (unsigned c = 0; c < 3u; ++c) {
        int32_t cos_q7 = -fx_wave_i8((uint32_t)idx + d_off[c]); /* cos*127 */
        int32_t v = 117 + ((138 * cos_q7) / 127);               /* a,b in Q8 */
        rgb[c] = fx_clamp_u8(v);
    }
}

/* Field sample at sub-pixel position (xq, yq in Q8 pixel coordinates).
   Rendered 2x2 supersampled (offsets +-0.25 px) to soften band edges. */
static void plasma_sample(int32_t xq, int32_t yq, uint32_t elapsed_ms,
                          uint8_t rgb_out[3]) {
    uint32_t t = elapsed_ms / 20u;
    int32_t cx = (fx_wave_i8(t / 2u) * 18) / 128;
    int32_t cy = (fx_wave_i8((t * 3u) / 5u + 70u) * 18) / 128;
    {
        int32_t dy = (((yq * 8) >> 8) - 28) - cy;
        {
            int32_t dx = (((xq * 8) >> 8) - 28) - cx;
            uint32_t dist = isqrt_u32((uint32_t)(dx * dx + dy * dy));

            int32_t v = 0;
            v += fx_wave_i8((uint32_t)((xq * 24) >> 8) + t);
            v += fx_wave_i8((uint32_t)((yq * 22) >> 8) - (t * 5u) / 4u + 40u);
            v += fx_wave_i8((uint32_t)(((xq + yq) * 17) >> 8) + (t * 3u) / 2u);
            v += fx_wave_i8(dist * 7u - t * 2u);

            /* Hue rotation at half the old rate: slow jewel drift, no cycling. */
            uint8_t p_idx = (uint8_t)((v / 4) + (int32_t)(t / 6u) + 128);
            uint8_t rgb[3];
            palette_rgb(p_idx, rgb);

            /* Deep jewel-tone contrast with dark troughs (no flat glow). */
            int32_t crest = fx_wave_i8((uint32_t)(v + 128)); /* -128..127 */
            int32_t l_raw = 95 + (crest * 130) / 128;
            uint32_t lum = l_raw < 12 ? 12u : (uint32_t)l_raw;

            rgb_out[0] = fx_clamp_u8((int32_t)((rgb[0] * lum) >> 8));
            rgb_out[1] = fx_clamp_u8((int32_t)((rgb[1] * lum) >> 8));
            rgb_out[2] = fx_clamp_u8((int32_t)((rgb[2] * lum) >> 8));
        }
    }
}

void plasma_render(Frame *dst, uint32_t elapsed_ms) {
    for (int y = 0; y < 8; ++y) {
        for (int x = 0; x < 8; ++x) {
            uint32_t acc[3] = {0, 0, 0};
            for (int sy = -1; sy <= 1; sy += 2) {
                for (int sx = -1; sx <= 1; sx += 2) {
                    uint8_t rgb[3];
                    plasma_sample(x * 256 + sx * 64, y * 256 + sy * 64,
                                  elapsed_ms, rgb);
                    for (int c = 0; c < 3; ++c) acc[c] += rgb[c];
                }
            }
            for (int c = 0; c < 3; ++c)
                dst->rgb[y][x][c] = (uint8_t)((acc[c] + 2u) >> 2);
        }
    }
}
