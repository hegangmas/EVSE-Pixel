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

/* Linear interpolation over an 8-entry weight table at Q8 position. */
static int32_t weight_at(const uint16_t w[8], int32_t pos_q8) {
    if (pos_q8 <= 0) return w[0];
    if (pos_q8 >= 7 * 256) return w[7];
    int32_t i = pos_q8 >> 8;
    int32_t f = pos_q8 & 255;
    return (int32_t)w[i] + ((((int32_t)w[i + 1] - (int32_t)w[i]) * f) >> 8);
}

/* Field sample at sub-pixel position (xq, yq in Q8 pixel coordinates).
   Rendered 2x2 supersampled (offsets +-0.25 px) to soften the silhouette. */
static void fireplace_sample(int32_t xq, int32_t yq, uint32_t elapsed_ms,
                             uint8_t rgb[3]) {
    int32_t pulse = 244 + (fx_wave_i8(elapsed_ms / 14u) >> 4) + (fx_wave_i8(elapsed_ms / 6u + 90u) >> 5);
    int32_t top_q8 = 7 * 256 - yq; /* distance from bottom row, Q8 */
    /* Rising advection accelerating with height: hot gas speeds up as it
       climbs, so the noise field scrolls ~2x faster at the flame tips than
       at the coal bed (factor 120 at bottom -> 232 at top, mean unchanged).
       Tongues stretch and lick instead of translating rigidly. */
    int32_t scroll_y = (int32_t)((elapsed_ms * (120u + (uint32_t)(top_q8 >> 4))) >> 7);

    /* Stronger sway near the tips (top) so flame tongues lick organically. */
    int32_t sway = (fx_wave_i8(elapsed_ms / 12u + (uint32_t)((top_q8 * 22) >> 8)) *
                    (40 + ((top_q8 * 14) >> 8))) >> 7;
    /* Blend dome -> coal-bed column weights across the bottom two rows. */
    int32_t coal_mix = yq <= 5 * 256 ? 0 : (yq >= 6 * 256 ? 256 : yq - 5 * 256);
    int32_t cw = weight_at(col_weight, xq) +
                 (((weight_at(coal_weight, xq) - weight_at(col_weight, xq)) * coal_mix) >> 8);
    int32_t base = (weight_at(row_base, yq) * cw) >> 8;
    base = (base * pulse) >> 8;

    /* 2-octave fBm turbulence carves dancing tongues into the silhouette. */
    int32_t n = (int32_t)fx_fbm_q8(((xq * 190) >> 8) + sway,
                                   ((yq * 165) >> 8) + scroll_y);
    int32_t turb_scale = 85 + ((top_q8 * 18) >> 8);
    int32_t heat = base + (((n - 135) * turb_scale) >> 8);

    /* Anchored breathing ember bed, fading in over the bottom row. */
    if (yq > 6 * 256) {
        int32_t coal = 148 + (fx_wave_i8(elapsed_ms / 21u + (uint32_t)((xq * 51) >> 8)) >> 2);
        int32_t e_n = (int32_t)fx_noise2d_q8(((xq * 240) >> 8) + (int32_t)(elapsed_ms / 4u),
                                             800 + (int32_t)(elapsed_ms / 6u));
        int32_t ember = ((coal + ((e_n * 62) >> 8)) * weight_at(coal_weight, xq)) >> 8;
        int32_t mix = yq - 6 * 256; /* 0..256 across bottom row */
        int32_t floored = heat + (((ember - heat) * mix) >> 8);
        if (ember > heat) heat = floored;
    }

    /* Crisp dark upper corners for unmistakable triangle flame shape. */
    if (yq < 3 * 256 && (xq < 256 || xq > 6 * 256)) {
        heat -= 75;
    }

    /* Distinct warm-gold sparks twinkling up into the dark top zone. */
    if (yq <= 5 * 256 + 128) {
        for (unsigned s = 0; s < 3u; ++s) {
            uint32_t sp_pos = ((elapsed_ms * (sparks[s].speed_q8 >> 3)) >> 7) + sparks[s].phase_q8;
            int32_t sy = 1536 - (int32_t)(sp_pos % 1920u);
            int32_t sx = sparks[s].x_q8 + ((fx_wave_i8(elapsed_ms / 10u + s * 73u) * 130) >> 7);
            int32_t dx = xq - sx;
            int32_t dy = yq - sy;
            /* Head plus two fading trail ghosts below it (where the spark
               was ~90/180 ms ago), so sparks streak instead of teleporting. */
            for (int k = 0; k < 3; ++k) {
                int32_t tdx = dx + k * 18;
                int32_t tdy = dy - k * 150;
                int32_t td2 = (tdx * tdx + tdy * tdy) >> 8;
                int32_t rad = 120 - k * 35;
                if (td2 < rad) {
                    int32_t twinkle = ((elapsed_ms / 90u + s) & 3u) == 0u ? 145 : 215;
                    int32_t boost = ((rad - td2) * twinkle) / rad;
                    boost = (boost * (256 - k * 90)) >> 8;
                    if (heat < boost) heat = boost;
                }
            }
        }
    }

    heat_to_rgb(heat, rgb);
}

void fireplace_render(Frame *dst, uint32_t elapsed_ms) {
    for (int y = 0; y < 8; ++y) {
        for (int x = 0; x < 8; ++x) {
            uint32_t acc[3] = {0, 0, 0};
            for (int sy = -1; sy <= 1; sy += 2) {
                for (int sx = -1; sx <= 1; sx += 2) {
                    uint8_t rgb[3];
                    fireplace_sample(x * 256 + sx * 64, y * 256 + sy * 64,
                                     elapsed_ms, rgb);
                    for (int c = 0; c < 3; ++c) acc[c] += rgb[c];
                }
            }
            for (int c = 0; c < 3; ++c)
                dst->rgb[y][x][c] = (uint8_t)((acc[c] + 2u) >> 2);
        }
    }
}
