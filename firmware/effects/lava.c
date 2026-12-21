#include "lava.h"
#include "fx_util.h"

/*
 * Refined Lava Lamp tuned for the 8x8 frosted white RevA enclosure:
 * - Asymmetric 2-blob metaball pair (one larger primary mass + one smaller
 *   drifting satellite droplet) for organic separation, necking, and merge.
 * - Subtle deep royal-violet liquid backdrop so the matrix reads like a
 *   warm backlit glass bottle instead of isolated dots on white.
 * - Rich thermal wax gradient: deep violet -> magenta rim -> coral-orange
 *   body -> warm molten gold core (paired with fx_cal[4] = {68, 36, 30}).
 */

void lava_render(Frame *dst, uint32_t elapsed_ms) {
    uint32_t t = elapsed_ms / 28u;

    /* Two asymmetric wax blobs with coprime periods. */
    int32_t bx[2] = {
        350 + (fx_wave_i8((t * 11u) / 23u +  12u) * 230) / 128,
        350 + (fx_wave_i8((t * 13u) / 19u + 135u) * 240) / 128,
    };
    int32_t by[2] = {
        350 + (fx_wave_i8((t * 13u) / 21u +  40u) * 275) / 128,
        350 + (fx_wave_i8((t *  9u) / 19u + 175u) * 285) / 128,
    };
    static const int32_t strength[2] = { 48000, 32000 };
    static const int32_t eps[2]      = {    95,    88 };

    for (int y = 0; y < 8; ++y) {
        int32_t py = y * 100;
        for (int x = 0; x < 8; ++x) {
            int32_t px = x * 100;
            int32_t field = 0;
            for (int i = 0; i < 2; ++i) {
                int32_t dx = px - bx[i];
                int32_t dy = py - by[i];
                int32_t d2 = (dx * dx + dy * dy) / 100;
                field += strength[i] / (d2 + eps[i]);
            }
            /* Subtle warm heater base glow. */
            field += (y * 10);

            int32_t r, g, b;
            if (field < 185) {
                /* Subtle deep royal-violet glass liquid backdrop. */
                r = 6 + (field * 38) / 185;
                g = 0;
                b = 20 + (field * 58) / 185;
            } else if (field < 290) {
                /* Vivid magenta-violet wax rim. */
                int32_t u = ((field - 185) * 256) / 105;
                r = 44 + (206 * u) / 256;
                g = (28 * u) / 256;
                b = 78 + (38 * u) / 256;
            } else if (field < 410) {
                /* Glowing coral-orange wax body. */
                int32_t u = ((field - 290) * 256) / 120;
                r = 250 + (5 * u) / 256;
                g = 28 + (135 * u) / 256;
                b = 116 - (112 * u) / 256;
            } else {
                /* Warm molten golden core. */
                int32_t u = field - 410;
                if (u > 150) u = 150;
                r = 255;
                g = 163 + (u * 68) / 150;
                b = 4 + (u * 18) / 150;
            }

            /* Faint glass bottle rim tint on outer columns. */
            if (x == 0 || x == 7) {
                b += 10;
            }

            dst->rgb[y][x][0] = fx_clamp_u8(r);
            dst->rgb[y][x][1] = fx_clamp_u8(g);
            dst->rgb[y][x][2] = fx_clamp_u8(b);
        }
    }
}
