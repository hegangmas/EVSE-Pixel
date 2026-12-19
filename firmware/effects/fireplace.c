#include "fireplace.h"

static uint32_t hash2i(int32_t ix, int32_t iy) {
    uint32_t n = (uint32_t)ix * 374761393u + (uint32_t)iy * 668265263u;
    n = (n ^ (n >> 13)) * 1274126177u;
    n ^= n >> 16;
    return n & 255u; /* 0..255 */
}

static uint32_t smooth_q8(uint32_t t) {
    return (t * t * (768u - 2u * t)) >> 16;
}

/* 2D value noise taking Q8 coordinates, returning 0..255. */
static uint32_t noise2d_q8(int32_t xq, int32_t yq) {
    int32_t ix = xq >> 8;
    int32_t iy = yq >> 8;
    uint32_t fx = smooth_q8((uint32_t)(xq & 255));
    uint32_t fy = smooth_q8((uint32_t)(yq & 255));

    uint32_t a = hash2i(ix, iy);
    uint32_t b = hash2i(ix + 1, iy);
    uint32_t c = hash2i(ix, iy + 1);
    uint32_t d = hash2i(ix + 1, iy + 1);

    int32_t ab = (int32_t)a + ((((int32_t)b - (int32_t)a) * (int32_t)fx) >> 8);
    int32_t cd = (int32_t)c + ((((int32_t)d - (int32_t)c) * (int32_t)fx) >> 8);
    return (uint32_t)(ab + (((cd - ab) * (int32_t)fy) >> 8));
}

static uint32_t fbm_q8(int32_t xq, int32_t yq) {
    uint32_t n0 = noise2d_q8(xq, yq);
    uint32_t n1 = noise2d_q8(xq * 2 + 2892, yq * 2 + 1459);
    return (n0 * 176u + n1 * 80u) >> 8;
}

/* Approximate sin wave using triangle-smoothstep, input phase 0..255, output -128..127. */
static int32_t wave_i8(uint32_t ph) {
    ph &= 255u;
    uint32_t tri = ph < 128u ? ph * 2u : (255u - ph) * 2u; /* 0..255 */
    int32_t s = (int32_t)smooth_q8(tri);                  /* 0..255 */
    return s - 128;
}

static void heat_to_rgb(int32_t h, uint8_t rgb[3]) {
    if (h < 0) h = 0;
    if (h > 256) h = 256;

    if (h < 77) {
        /* Deep ember crimson */
        rgb[0] = (uint8_t)((150 * h) / 77);
        rgb[1] = 0u;
        rgb[2] = 0u;
    } else if (h < 159) {
        /* Rich fiery orange */
        int32_t t = ((h - 77) * 256) / 82;
        rgb[0] = (uint8_t)(150 + ((105 * t) >> 8));
        rgb[1] = (uint8_t)((48 * ((t * t) >> 8)) >> 8);
        rgb[2] = 0u;
    } else if (h < 218) {
        /* Bright amber flame */
        int32_t t = ((h - 159) * 256) / 59;
        rgb[0] = 255u;
        rgb[1] = (uint8_t)(48 + ((98 * t) >> 8));
        rgb[2] = (uint8_t)((6 * t) >> 8);
    } else {
        /* Warm golden-white core */
        int32_t t = ((h - 218) * 256) / 38;
        rgb[0] = 255u;
        rgb[1] = (uint8_t)(146 + ((84 * t) >> 8));
        rgb[2] = (uint8_t)(6 + ((30 * t) >> 8));
    }
}

typedef struct {
    int16_t x_q8;
    uint16_t speed_q8;
    uint16_t phase_q8;
} Spark;

static const Spark sparks[5] = {
    { 307, 588u,    0u },
    { 947, 793u,  850u },
    {1408, 665u, 1720u },
    { 614, 896u, 1280u },
    {1587, 742u,  440u },
};

/* Base center-domed heat weights for each column (x=0..7), Q8. */
static const uint16_t col_weight[8] = { 188u, 224u, 246u, 256u, 256u, 246u, 224u, 188u };
/* Vertical falloff from row 0 (top) to row 7 (bottom), Q8. */
static const uint16_t row_base[8]   = {  46u,  76u, 112u, 148u, 186u, 220u, 248u, 272u };

void fireplace_render(Frame *dst, uint32_t elapsed_ms) {
    /* Gentle breathing hearth pulse: ~238..264 in Q8 */
    int32_t pulse = 248 + (wave_i8(elapsed_ms / 12u) >> 4) + (wave_i8(elapsed_ms / 5u + 90u) >> 5);
    int32_t scroll_y = (int32_t)(((uint64_t)elapsed_ms * 1180u) / 1000u);

    for (unsigned y = 0; y < 8u; ++y) {
        int32_t sway = (wave_i8(elapsed_ms / 13u + (7u - y) * 18u) * 84) >> 7;
        for (unsigned x = 0; x < 8u; ++x) {
            int32_t base = ((int32_t)row_base[y] * (int32_t)col_weight[x]) >> 8;
            base = (base * pulse) >> 8;

            int32_t n = (int32_t)fbm_q8((int32_t)x * 160 + sway, (int32_t)y * 160 + scroll_y);
            int32_t turb_scale = 140 + (int32_t)(7u - y) * 24;
            int32_t heat = base + (((n - 110) * turb_scale) >> 8);

            /* Glowing ember bed anchored along bottom row */
            if (y == 7u) {
                int32_t ember = 166 + (int32_t)((noise2d_q8((int32_t)x * 230 + (int32_t)(elapsed_ms / 3u), 790 + (int32_t)(elapsed_ms / 5u)) * 72u) >> 8);
                if (heat < ember) heat = ember;
            }

            /* Floating ember sparks */
            for (unsigned s = 0; s < 5u; ++s) {
                int32_t sy = 1920 - (int32_t)((((uint64_t)elapsed_ms * sparks[s].speed_q8) / 1000u + sparks[s].phase_q8) % 2432u);
                int32_t sx = sparks[s].x_q8 + ((wave_i8(elapsed_ms / 9u + s * 61u) * 110) >> 7);
                int32_t dx = (int32_t)x * 256 - sx;
                int32_t dy = (int32_t)y * 256 - sy;
                int32_t d2 = (dx * dx + dy * dy) >> 8; /* Q8 distance^2 */
                if (d2 < 192) {
                    heat += ((192 - d2) * 96) / 192;
                }
            }

            heat_to_rgb(heat, dst->rgb[y][x]);
        }
    }
}
