#include "aurora.h"
#include "fx_util.h"

static int32_t abs_i32(int32_t v) { return v < 0 ? -v : v; }

/* Field sample at sub-pixel position (xq, yq in Q8 pixel coordinates).
   Rendered 2x2 supersampled (offsets +-0.25 px) to soften band edges. */
static void aurora_sample(int32_t xq, int32_t yq, uint32_t elapsed_ms,
                          uint8_t rgb[3]) {
    uint32_t t = elapsed_ms / 24u;
    int32_t nt = (int32_t)(elapsed_ms / 18u);
    {
        int32_t yy = (yq * 36) >> 8;
        {
            /* Organic 2D fBm curtain distortion mixed with smooth waves. */
            int32_t fbm1 = (int32_t)fx_fbm_q8(((xq * 115) >> 8) + nt, ((yq * 55) >> 8) + nt / 2) - 128;
            int32_t fbm2 = (int32_t)fx_fbm_q8(((xq * 140) >> 8) - (nt * 3) / 4 + 900, ((yq * 70) >> 8) + 300) - 128;

            int32_t w1 = fx_wave_i8((uint32_t)((xq * 26) >> 8) + t) + (fbm1 * 3) / 5;
            int32_t w2 = fx_wave_i8((uint32_t)((xq * 39) >> 8) - (t * 3u) / 4u + 64u) + (fbm2 * 3) / 5;
            int32_t center1 = 110 + (w1 * 56) / 128;
            int32_t center2 = 152 + (w2 * 60) / 128;

            int32_t d1 = abs_i32(yy - center1);
            int32_t d2 = abs_i32(yy - center2);
            int32_t b1 = d1 < 84 ? ((84 - d1) * 255) / 84 : 0;
            int32_t b2 = d2 < 78 ? ((78 - d2) * 255) / 78 : 0;
            b1 = (b1 * b1) >> 8;
            b2 = (b2 * b2) >> 8;

            /* Curtain rays: noise stretched vertically (fine across x,
               slow along y) with stronger contrast, so the band breaks
               into distinct vertical streaks like a real aurora curtain. */
            int32_t ray_n = (int32_t)fx_noise2d_q8(((xq * 360) >> 8) + nt / 2, ((yq * 12) >> 8) - nt) - 128;
            int32_t ray = 170 + (ray_n * 125) / 128;
            if (ray < 35) ray = 35;
            if (ray > 255) ray = 255;
            int32_t i1 = (b1 * ray) >> 8;
            int32_t i2 = (b2 * (256 - (ray - 166) / 2)) >> 8;

            int32_t hue_shift = 128 + fx_wave_i8(t / 2u + (uint32_t)((xq * 14) >> 8));
            int32_t top_mix = 256 - yy;

            int32_t r = (i2 * (92 + (top_mix * 116) / 256)) / 256
                      + (i1 * hue_shift) / 1500;
            int32_t g = (i1 * (196 + (hue_shift * 50) / 256)) / 256
                      + (i2 * (42 + (yy * 76) / 256)) / 256;
            int32_t b = (i1 * (108 + (top_mix * 96) / 256)) / 256
                      + (i2 * (172 + (hue_shift * 64) / 256)) / 256;

            /* Purple-red lower border: real aurora curtains often carry a
               magenta fringe on their lower edge (nitrogen emission). */
            if (yy > center1 && yy < center1 + 34) {
                int32_t fringe = (i1 * (yy - center1)) / 34;
                r += (fringe * 150) >> 8;
                b += (fringe * 110) >> 8;
            }
            /* Contrast floor: crush the faintest wash to true black so
               more of the sky stays dark and the bands read as ribbons. */
            if (r < 7 && g < 10 && b < 9) { r = 0; g = 0; b = (yq < 512 ? 3 : 0); }

            rgb[0] = fx_clamp_u8(r);
            rgb[1] = fx_clamp_u8(g);
            rgb[2] = fx_clamp_u8(b);
        }
    }
}

void aurora_render(Frame *dst, uint32_t elapsed_ms) {
    for (int y = 0; y < 8; ++y) {
        for (int x = 0; x < 8; ++x) {
            uint32_t acc[3] = {0, 0, 0};
            for (int sy = -1; sy <= 1; sy += 2) {
                for (int sx = -1; sx <= 1; sx += 2) {
                    uint8_t rgb[3];
                    aurora_sample(x * 256 + sx * 64, y * 256 + sy * 64,
                                  elapsed_ms, rgb);
                    for (int c = 0; c < 3; ++c) acc[c] += rgb[c];
                }
            }
            for (int c = 0; c < 3; ++c)
                dst->rgb[y][x][c] = (uint8_t)((acc[c] + 2u) >> 2);
        }
    }
}
