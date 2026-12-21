#include "fireplace.h"
#include "fx_util.h"

/*
 * Sculpted cozy fireplace tuned for the 8x8 frosted white RevA enclosure:
 * - True tapered flame silhouette: wide warm ember bed at bottom (y=6,7),
 *   steep falloff to pure black in the upper corners so dancing flame tongues
 *   have clean negative space instead of filling the whole square as a red brick.
 * - Zero-blue heat ramp paired with fx_cal[1] = {22, {68, 30, 0}, 1} removes
 *   pink wash and delivers deep crimson -> fiery orange -> rich amber-gold.
 * - Three distinct swaying golden sparks rise clearly into the dark top sky.
 */

static void heat_to_rgb(int32_t h, uint8_t rgb[3]) {
    if (h < 42) {
        /* Pure black negative space so flame silhouette pops sharply. */
        rgb[0] = 0u;
        rgb[1] = 0u;
        rgb[2] = 0u;
    } else if (h < 105) {
        /* Deep glowing ember crimson */
        int32_t t = ((h - 42) * 256) / 63;
        rgb[0] = (uint8_t)((165 * t) >> 8);
        rgb[1] = (uint8_t)((8 * t) >> 8);
        rgb[2] = 0u;
    } else if (h < 170) {
        /* Fiery red-orange outer flame */
        int32_t t = ((h - 105) * 256) / 65;
        rgb[0] = (uint8_t)(165 + ((90 * t) >> 8));
        rgb[1] = (uint8_t)(8 + ((74 * t) >> 8));
        rgb[2] = 0u;
    } else if (h < 222) {
        /* Rich amber-gold inner flame */
        int32_t t = ((h - 170) * 256) / 52;
        rgb[0] = 255u;
        rgb[1] = (uint8_t)(82 + ((108 * t) >> 8));
        rgb[2] = 0u;
    } else {
        /* Hot golden core (strictly warm gold, never blown-out white) */
        int32_t u = h - 222;
        if (u > 34) u = 34;
        rgb[0] = 255u;
        rgb[1] = (uint8_t)(190 + (u * 50) / 34);
        rgb[2] = 0u;
    }
}

typedef struct {
    int16_t x_q8;
    uint16_t speed_q8;
    uint16_t phase_q8;
} Spark;

/* Three clean golden sparks rising into the dark upper rows. */
static const Spark sparks[3] = {
    {  460, 620u,   120u },
    { 1020, 760u,   980u },
    { 1420, 560u,  1720u },
};

/* Steep tapered dome weights per row (y=0 top .. y=7 bottom). */
static const uint16_t row_base[8] = {
      0u,   8u,  36u,  78u, 134u, 188u, 228u, 250u
};

/* Horizontal dome: widest at center (x=3,4), falls off sharply on edges. */
static const uint16_t col_weight[8] = {
     72u, 152u, 226u, 256u, 256u, 226u, 152u,  72u
};

/* Wider bottom coal bed so the base feels grounded and cozy. */
static const uint16_t coal_weight[8] = {
    170u, 215u, 244u, 256u, 256u, 244u, 215u, 170u
};

void fireplace_render(Frame *dst, uint32_t elapsed_ms) {
    int32_t pulse = 244 + (fx_wave_i8(elapsed_ms / 14u) >> 4) + (fx_wave_i8(elapsed_ms / 6u + 90u) >> 5);
    int32_t scroll_y = (int32_t)((elapsed_ms * 175u) >> 7); /* upward scrolling flame */

    for (unsigned y = 0; y < 8u; ++y) {
        /* Stronger sway near the tips (top) so flame tongues lick organically. */
        int32_t sway = (fx_wave_i8(elapsed_ms / 12u + (7u - y) * 22u) * (40 + (int32_t)(7u - y) * 14)) >> 7;
        const uint16_t *cw = (y >= 6u) ? coal_weight : col_weight;

        for (unsigned x = 0; x < 8u; ++x) {
            int32_t base = ((int32_t)row_base[y] * (int32_t)cw[x]) >> 8;
            base = (base * pulse) >> 8;

            /* 2-octave fBm turbulence carves dancing tongues into the silhouette. */
            int32_t n = (int32_t)fx_fbm_q8((int32_t)x * 190 + sway, (int32_t)y * 165 + scroll_y);
            int32_t turb_scale = 85 + (int32_t)(7u - y) * 18;
            int32_t heat = base + (((n - 135) * turb_scale) >> 8);

            /* Anchored breathing ember bed on bottom row. */
            if (y == 7u) {
                int32_t coal = 148 + (fx_wave_i8(elapsed_ms / 21u + x * 51u) >> 2);
                int32_t e_n = (int32_t)fx_noise2d_q8((int32_t)x * 240 + (int32_t)(elapsed_ms / 4u), 800 + (int32_t)(elapsed_ms / 6u));
                int32_t ember = ((coal + ((e_n * 62) >> 8)) * (int32_t)coal_weight[x]) >> 8;
                if (heat < ember) heat = ember;
            }

            /* Crisp dark upper corners for unmistakable triangle flame shape. */
            if (y < 3u && (x == 0u || x == 7u)) {
                heat -= 75;
            }

            /* Distinct warm-gold sparks twinkling up into the dark top zone. */
            if (y <= 5u) {
                for (unsigned s = 0; s < 3u; ++s) {
                    uint32_t sp_pos = ((elapsed_ms * (sparks[s].speed_q8 >> 3)) >> 7) + sparks[s].phase_q8;
                    int32_t sy = 1536 - (int32_t)(sp_pos % 1920u); /* rises smoothly to y=-1.5 */
                    int32_t sx = sparks[s].x_q8 + ((fx_wave_i8(elapsed_ms / 10u + s * 73u) * 130) >> 7);
                    int32_t dx = (int32_t)x * 256 - sx;
                    int32_t dy = (int32_t)y * 256 - sy;
                    int32_t d2 = (dx * dx + dy * dy) >> 8;
                    if (d2 < 120) {
                        int32_t twinkle = ((elapsed_ms / 90u + s) & 3u) == 0u ? 145 : 215;
                        int32_t boost = ((120 - d2) * twinkle) / 120;
                        if (heat < boost) heat = boost;
                    }
                }
            }

            heat_to_rgb(heat, dst->rgb[y][x]);
        }
    }
}
