#include "lava.h"
#include "fx_util.h"

void lava_render(Frame *dst, uint32_t elapsed_ms) {
    uint32_t t = elapsed_ms / 28u;

    /* Three wax blobs with coprime-ish periods so motion feels non-repeating. */
    int32_t bx[3] = {
        350 + (fx_wave_i8((t * 11u) / 23u +  12u) * 220) / 128,
        350 + (fx_wave_i8((t * 13u) / 19u + 115u) * 225) / 128,
        350 + (fx_wave_i8((t *  7u) / 17u + 205u) * 195) / 128,
    };
    int32_t by[3] = {
        350 + (fx_wave_i8((t * 13u) / 21u +  40u) * 270) / 128,
        350 + (fx_wave_i8((t *  9u) / 19u + 165u) * 260) / 128,
        350 + (fx_wave_i8((t * 11u) / 29u +  90u) * 245) / 128,
    };

    for (int y = 0; y < 8; ++y) {
        int32_t py = y * 100;
        /* Subtle vertical glass edge shading. */
        for (int x = 0; x < 8; ++x) {
            int32_t px = x * 100;
            int32_t field = 0;
            for (int i = 0; i < 3; ++i) {
                int32_t dx = px - bx[i];
                int32_t dy = py - by[i];
                int32_t d2 = (dx * dx + dy * dy) / 100;
                field += 43000 / (d2 + 115);
            }
            /* Warm heater base glow. */
            field += (y * 13);

            int32_t r, g, b;
            if (field < 195) {
                /* True dark violet liquid background so blobs pop sharply */
                r = (field * 26) / 195;
                g = 0;
                b = (field * 38) / 195;
            } else if (field < 305) {
                /* Vivid magenta wax rim */
                int32_t u = ((field - 195) * 256) / 110;
                r = 26 + (222 * u) / 256;
                g = (22 * u) / 256;
                b = 38 + (90 * u) / 256;
            } else if (field < 425) {
                /* Translucent glowing coral-orange body */
                int32_t u = ((field - 305) * 256) / 120;
                r = 248 + (7 * u) / 256;
                g = 22 + (145 * u) / 256;
                b = 128 - (122 * u) / 256;
            } else {
                /* Warm golden core (no blown-out white) */
                int32_t u = field - 425;
                if (u > 150) u = 150;
                r = 255;
                g = 167 + (u * 55) / 150;
                b = 6 + (u * 36) / 150;
            }

            /* Faint glass tube rim specular on left/right outer columns. */
            if (x == 0 || x == 7) {
                r += 3;
                b += 6;
            }

            dst->rgb[y][x][0] = fx_clamp_u8(r);
            dst->rgb[y][x][1] = fx_clamp_u8(g);
            dst->rgb[y][x][2] = fx_clamp_u8(b);
        }
    }
}
