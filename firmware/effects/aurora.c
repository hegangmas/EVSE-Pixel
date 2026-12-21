#include "aurora.h"
#include "fx_util.h"

static int32_t abs_i32(int32_t v) { return v < 0 ? -v : v; }

void aurora_render(Frame *dst, uint32_t elapsed_ms) {
    uint32_t t = elapsed_ms / 24u;
    int32_t nt = (int32_t)(elapsed_ms / 18u);
    for (int y = 0; y < 8; ++y) {
        int32_t yq = y * 36;
        for (int x = 0; x < 8; ++x) {
            /* Organic 2D fBm curtain distortion mixed with smooth waves. */
            int32_t fbm1 = (int32_t)fx_fbm_q8(x * 115 + nt, y * 55 + nt / 2) - 128;
            int32_t fbm2 = (int32_t)fx_fbm_q8(x * 140 - (nt * 3) / 4 + 900, y * 70 + 300) - 128;

            int32_t w1 = fx_wave_i8((uint32_t)(x * 26) + t) + (fbm1 * 3) / 5;
            int32_t w2 = fx_wave_i8((uint32_t)(x * 39) - (t * 3u) / 4u + 64u) + (fbm2 * 3) / 5;
            int32_t center1 = 110 + (w1 * 56) / 128;
            int32_t center2 = 152 + (w2 * 60) / 128;

            int32_t d1 = abs_i32(yq - center1);
            int32_t d2 = abs_i32(yq - center2);
            int32_t b1 = d1 < 98 ? ((98 - d1) * 255) / 98 : 0;
            int32_t b2 = d2 < 90 ? ((90 - d2) * 255) / 90 : 0;
            b1 = (b1 * b1) >> 8;
            b2 = (b2 * b2) >> 8;

            /* Vertical streaking rays for authentic curtain shimmer. */
            int32_t ray_n = (int32_t)fx_noise2d_q8(x * 220 + nt / 2, y * 40 - nt * 2) - 128;
            int32_t ray = 166 + (ray_n * 88) / 128;
            int32_t i1 = (b1 * ray) >> 8;
            int32_t i2 = (b2 * (256 - (ray - 166) / 2)) >> 8;

            int32_t hue_shift = 128 + fx_wave_i8(t / 2u + (uint32_t)(x * 14));
            int32_t top_mix = 256 - yq;

            int32_t r = (i2 * (92 + (top_mix * 116) / 256)) / 256
                      + (i1 * hue_shift) / 1500;
            int32_t g = (i1 * (196 + (hue_shift * 50) / 256)) / 256
                      + (i2 * (42 + (yq * 76) / 256)) / 256;
            int32_t b = (i1 * (108 + (top_mix * 96) / 256)) / 256
                      + (i2 * (172 + (hue_shift * 64) / 256)) / 256;

            /* True dark arctic night sky so aurora bands pop cleanly. */
            b += (y < 2 ? 3 : 0);

            dst->rgb[y][x][0] = fx_clamp_u8(r);
            dst->rgb[y][x][1] = fx_clamp_u8(g);
            dst->rgb[y][x][2] = fx_clamp_u8(b);
        }
    }
}
