#include "fireplace.h"
#include "fx_util.h"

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
    int32_t pulse = 248 + (fx_wave_i8(elapsed_ms / 12u) >> 4) + (fx_wave_i8(elapsed_ms / 5u + 90u) >> 5);
    int32_t scroll_y = (int32_t)((elapsed_ms * 151u) >> 7); /* ~1.18 Q8 px/ms, pure 32-bit */

    for (unsigned y = 0; y < 8u; ++y) {
        int32_t sway = (fx_wave_i8(elapsed_ms / 13u + (7u - y) * 18u) * 84) >> 7;
        for (unsigned x = 0; x < 8u; ++x) {
            int32_t base = ((int32_t)row_base[y] * (int32_t)col_weight[x]) >> 8;
            base = (base * pulse) >> 8;

            int32_t n = (int32_t)fx_fbm_q8((int32_t)x * 160 + sway, (int32_t)y * 160 + scroll_y);
            int32_t turb_scale = 140 + (int32_t)(7u - y) * 24;
            int32_t heat = base + (((n - 110) * turb_scale) >> 8);

            /* Glowing breathing ember bed anchored along bottom row */
            if (y == 7u) {
                int32_t coal = 178 + (fx_wave_i8(elapsed_ms / 19u + x * 47u) >> 2);
                int32_t ember = coal + (int32_t)((fx_noise2d_q8((int32_t)x * 230 + (int32_t)(elapsed_ms / 3u), 790 + (int32_t)(elapsed_ms / 5u)) * 64u) >> 8);
                if (heat < ember) heat = ember;
            }

            /* Floating ember sparks with subtle fading tail and occasional gold pop */
            for (unsigned s = 0; s < 5u; ++s) {
                uint32_t sp_pos = ((elapsed_ms * (sparks[s].speed_q8 >> 3)) >> 7) + sparks[s].phase_q8;
                int32_t sy = 1920 - (int32_t)(sp_pos % 2432u);
                int32_t sx = sparks[s].x_q8 + ((fx_wave_i8(elapsed_ms / 9u + s * 61u) * 110) >> 7);
                int32_t dx = (int32_t)x * 256 - sx;
                int32_t dy = (int32_t)y * 256 - sy;
                int32_t d2 = (dx * dx + dy * dy) >> 8;
                if (d2 < 192) {
                    int32_t boost = ((192 - d2) * 108) / 192;
                    if (s == 1u && ((elapsed_ms / 180u) & 3u) == 0u) boost += 34; /* occasional bright pop */
                    heat += boost;
                }
                /* Subtle trailing spark below the head */
                int32_t tdy = (int32_t)y * 256 - (sy + 180);
                int32_t td2 = (dx * dx + tdy * tdy) >> 8;
                if (td2 < 140) {
                    heat += ((140 - td2) * 44) / 140;
                }
            }

            heat_to_rgb(heat, dst->rgb[y][x]);
        }
    }
}
