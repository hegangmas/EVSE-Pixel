#include "lava.h"
#include "fx_util.h"

/*
 * Refined Lava Lamp tuned for the 8x8 frosted white RevA enclosure:
 * - Asymmetric 2-blob metaball pair (one larger primary mass + one smaller
 *   satellite droplet), temperature-driven buoyancy (heat at the base,
 *   cool at the top) for organic separation, necking, and merge.
 * - Subtle deep royal-violet liquid backdrop so the matrix reads like a
 *   warm backlit glass bottle instead of isolated dots on white.
 * - Rich thermal wax gradient: deep violet -> magenta rim -> coral-orange
 *   body -> warm molten gold core (paired with fx_cal[4] = {68, 36, 30}).
 */

/* Thermal blob state: each wax mass carries a temperature. Near the
   heater (bottom) it warms, buoyancy lifts it; near the top it cools and
   sinks. Motion emerges from the physics instead of sine oscillation, so the two
   blobs cross, neck and merge at irregular intervals. Fixed 16 ms steps,
   integer only; elapsed jumps are clamped and a backward jump resets. */
typedef struct {
    int32_t x_q8;    /* centre, 100-units-per-pixel space, Q8 */
    int32_t y_q8;
    int32_t vy_q8;   /* vertical velocity, units/step Q8 (up positive) */
    int32_t temp;    /* 0..255 */
} Blob;
static Blob blobs[2];
static uint32_t lava_last_ms;
static int lava_init;

static void lava_reset(void) {
    blobs[0] = (Blob){ 300 << 8, 560 << 8, 0, 235 }; /* hot, about to rise */
    blobs[1] = (Blob){ 410 << 8, 190 << 8, 0, 35 };  /* cold, about to sink */
    lava_init = 1;
}

static void lava_step(uint32_t elapsed_ms) {
    static const int32_t temp_rate[2] = { 96, 48 };  /* big blob: slow */
    static const int32_t buoy[2] = { 14, 20 };        /* small blob: lively */
    if (!lava_init || elapsed_ms < lava_last_ms) {
        lava_reset();
        lava_last_ms = elapsed_ms;
        return;
    }
    uint32_t dt = elapsed_ms - lava_last_ms;
    if (dt > 512u) dt = 512u; /* clamp jumps: at most 32 steps per call */
    while (dt >= 16u) {
        dt -= 16u;
        lava_last_ms += 16u;
        for (int i = 0; i < 2; ++i) {
            Blob *b = &blobs[i];
            int32_t y = b->y_q8 >> 8;
            /* Ambient temperature: hot at the heater, cold at the top. */
            int32_t ambient = (y - 80) * 255 / 600;
            if (ambient < 0) ambient = 0;
            if (ambient > 255) ambient = 255;
            b->temp += (ambient - b->temp) / temp_rate[i];
            /* Buoyancy vs drag -> terminal rise/sink speed. */
            b->vy_q8 += ((b->temp - 128) * buoy[i]) >> 8;
            b->vy_q8 = (b->vy_q8 * 248) >> 8;
            b->y_q8 -= b->vy_q8;
            if (b->y_q8 < (95 << 8)) { b->y_q8 = 95 << 8; b->vy_q8 /= 2; }
            if (b->y_q8 > (645 << 8)) { b->y_q8 = 645 << 8; b->vy_q8 /= 2; }
            /* Horizontal: slow noise drift plus soft centring spring. */
            int32_t n = (int32_t)fx_noise2d_q8((int32_t)(lava_last_ms / 24u),
                                               i * 977) - 128;
            b->x_q8 += n * 2 + (((350 << 8) - b->x_q8) >> 9);
            if (b->x_q8 < (110 << 8)) b->x_q8 = 110 << 8;
            if (b->x_q8 > (590 << 8)) b->x_q8 = 590 << 8;
        }
    }
}

/* Field sample at sub-pixel position (xq, yq in Q8 pixel coordinates).
   Rendered 2x2 supersampled (offsets +-0.25 px) to soften blob rims. */
static void lava_sample(int32_t xq, int32_t yq, uint32_t elapsed_ms,
                        uint8_t rgb[3]) {
    (void)elapsed_ms;
    int32_t bx[2] = { blobs[0].x_q8 >> 8, blobs[1].x_q8 >> 8 };
    int32_t by[2] = { blobs[0].y_q8 >> 8, blobs[1].y_q8 >> 8 };
    static const int32_t strength[2] = { 48000, 32000 };
    static const int32_t eps[2]      = {    95,    88 };

    {
        int32_t py = (yq * 100) >> 8;
        {
            int32_t px = (xq * 100) >> 8;
            int32_t field = 0;
            for (int i = 0; i < 2; ++i) {
                int32_t dx = px - bx[i];
                int32_t dy = py - by[i];
                int32_t d2 = (dx * dx + dy * dy) / 100;
                field += strength[i] / (d2 + eps[i]);
            }
            /* Subtle warm heater base glow. */
            field += (yq * 10) >> 8;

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

            rgb[0] = fx_clamp_u8(r);
            rgb[1] = fx_clamp_u8(g);
            rgb[2] = fx_clamp_u8(b);
        }
    }
}

void lava_render(Frame *dst, uint32_t elapsed_ms) {
    lava_step(elapsed_ms);
    for (int y = 0; y < 8; ++y) {
        for (int x = 0; x < 8; ++x) {
            uint32_t acc[3] = {0, 0, 0};
            for (int sy = -1; sy <= 1; sy += 2) {
                for (int sx = -1; sx <= 1; sx += 2) {
                    uint8_t rgb[3];
                    lava_sample(x * 256 + sx * 64, y * 256 + sy * 64,
                                elapsed_ms, rgb);
                    for (int c = 0; c < 3; ++c) acc[c] += rgb[c];
                }
            }
            for (int c = 0; c < 3; ++c)
                dst->rgb[y][x][c] = (uint8_t)((acc[c] + 2u) >> 2);
            /* Faint glass bottle rim tint on outer columns. */
            if (x == 0 || x == 7)
                dst->rgb[y][x][2] = fx_clamp_u8(dst->rgb[y][x][2] + 10);
        }
    }
}
