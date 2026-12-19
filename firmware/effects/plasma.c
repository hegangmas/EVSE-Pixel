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

/* Cinematic 4-stop looping palette: deep indigo -> cyan -> magenta -> warm gold. */
static const uint8_t stops[4][3] = {
    {  18,  10,  96 }, /* deep indigo */
    {   0, 200, 220 }, /* electric cyan */
    { 230,  20, 155 }, /* neon magenta */
    { 255, 160,  20 }, /* warm gold */
};

static void palette_rgb(uint8_t idx, uint8_t rgb[3]) {
    unsigned s = idx >> 6;          /* 0..3 */
    unsigned f = (idx & 63u) << 2;  /* 0..252 */
    const uint8_t *a = stops[s];
    const uint8_t *b = stops[(s + 1u) & 3u];
    for (unsigned c = 0; c < 3u; ++c) {
        rgb[c] = (uint8_t)((int32_t)a[c] + ((((int32_t)b[c] - (int32_t)a[c]) * (int32_t)f) >> 8));
    }
}

void plasma_render(Frame *dst, uint32_t elapsed_ms) {
    uint32_t t = elapsed_ms / 20u;
    int32_t cx = (fx_wave_i8(t / 2u) * 18) / 128;
    int32_t cy = (fx_wave_i8((t * 3u) / 5u + 70u) * 18) / 128;
    for (int y = 0; y < 8; ++y) {
        int32_t dy = (y * 8 - 28) - cy;
        for (int x = 0; x < 8; ++x) {
            int32_t dx = (x * 8 - 28) - cx;
            uint32_t dist = isqrt_u32((uint32_t)(dx * dx + dy * dy));

            int32_t v = 0;
            v += fx_wave_i8((uint32_t)(x * 24) + t);
            v += fx_wave_i8((uint32_t)(y * 22) - (t * 5u) / 4u + 40u);
            v += fx_wave_i8((uint32_t)((x + y) * 17) + (t * 3u) / 2u);
            v += fx_wave_i8(dist * 7u - t * 2u);

            uint8_t p_idx = (uint8_t)((v / 4) + (int32_t)(t / 3u) + 128);
            uint8_t rgb[3];
            palette_rgb(p_idx, rgb);

            /* Higher contrast shading without white blow-out. */
            int32_t crest = fx_wave_i8((uint32_t)(v + 128)); /* -128..127 */
            uint32_t lum = (uint32_t)(135 + (crest * 95) / 128);
            int32_t hi = crest > 105 ? (crest - 105) : 0;

            dst->rgb[y][x][0] = fx_clamp_u8((int32_t)((rgb[0] * lum) >> 8) + hi);
            dst->rgb[y][x][1] = fx_clamp_u8((int32_t)((rgb[1] * lum) >> 8) + hi);
            dst->rgb[y][x][2] = fx_clamp_u8((int32_t)((rgb[2] * lum) >> 8) + hi);
        }
    }
}
