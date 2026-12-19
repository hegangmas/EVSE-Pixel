#include "fireworks.h"
#include "fx_util.h"
#include <stdbool.h>
#include <string.h>

static uint32_t hash_u32(uint32_t x) {
    x ^= x >> 16;
    x *= 0x7FEB352Du;
    x ^= x >> 15;
    x *= 0x846CA68Bu;
    x ^= x >> 16;
    return x;
}

static uint8_t trail[8][8][3];
static uint32_t last_ms;
static bool trail_init;

static void decay_trail(uint32_t dt_ms) {
    /* Exponential-ish fade: ~10% loss per 16ms frame. */
    if (dt_ms > 200u) {
        memset(trail, 0, sizeof(trail));
        return;
    }
    uint32_t keep = dt_ms >= 80u ? 140u : (256u - (dt_ms * 116u) / 80u);
    for (int y = 0; y < 8; ++y) {
        for (int x = 0; x < 8; ++x) {
            for (int c = 0; c < 3; ++c) {
                uint32_t v = (trail[y][x][c] * keep) >> 8;
                trail[y][x][c] = (uint8_t)v;
            }
        }
    }
}

static void add_px(int32_t xq, int32_t yq, uint8_t r, uint8_t g, uint8_t b, int32_t bri) {
    if (bri <= 0) return;
    int32_t x0 = xq >> 8;
    int32_t y0 = yq >> 8;
    int32_t fx = xq & 255;
    int32_t fy = yq & 255;
    for (int dy = 0; dy <= 1; ++dy) {
        int y = y0 + dy;
        if (y < 0 || y >= 8) continue;
        int32_t wy = dy ? fy : (256 - fy);
        for (int dx = 0; dx <= 1; ++dx) {
            int x = x0 + dx;
            if (x < 0 || x >= 8) continue;
            int32_t wx = dx ? fx : (256 - fx);
            int32_t w = (wx * wy * bri) >> 16;
            if (w <= 0) continue;
            trail[y][x][0] = fx_clamp_u8((int32_t)trail[y][x][0] + ((r * w) >> 8));
            trail[y][x][1] = fx_clamp_u8((int32_t)trail[y][x][1] + ((g * w) >> 8));
            trail[y][x][2] = fx_clamp_u8((int32_t)trail[y][x][2] + ((b * w) >> 8));
        }
    }
}

static const uint8_t palette[6][3] = {
    { 255,  65,  70 }, /* crimson */
    { 255, 200,  55 }, /* gold */
    {  55, 225, 255 }, /* cyan */
    { 255,  70, 220 }, /* magenta */
    {  85, 255, 115 }, /* lime */
    { 255, 135,  40 }, /* orange */
};

/* 10 fixed burst directions in Q8 (unit-ish circle). */
static const int16_t dir_x[10] = {  256,  207,   79,  -79, -207, -256, -207,  -79,   79,  207 };
static const int16_t dir_y[10] = {    0,  150,  243,  243,  150,    0, -150, -243, -243, -150 };

static void render_shell(uint32_t elapsed_ms, uint32_t period_ms, uint32_t seed_off) {
    uint32_t cyc = elapsed_ms / period_ms;
    uint32_t age = elapsed_ms % period_ms;
    uint32_t seed = hash_u32(cyc * 73856093u + seed_off);

    int32_t tx = 256 + (int32_t)(seed % 1280u);            /* 1.0 .. 6.0 */
    int32_t ty = 256 + (int32_t)((seed >> 8) % 640u);      /* 1.0 .. 3.5 */
    const uint8_t *col = palette[(seed >> 16) % 6u];
    const uint8_t *inner = palette[((seed >> 16) + 2u) % 6u];
    const uint32_t launch_ms = 520u;

    if (age < launch_ms) {
        /* Rising rocket head; persistence buffer naturally draws its curved tail. */
        int32_t u = (int32_t)((age * 256u) / launch_ms);
        int32_t yq = (7 * 256) - (((7 * 256) - ty) * u) / 256;
        add_px(tx, yq, 255, 225, 165, 235);
    } else {
        uint32_t bt = age - launch_ms;
        uint32_t life = period_ms - launch_ms;
        if (bt >= life) return;

        /* Soft warm detonation flash (won't wash out colored burst ring). */
        if (bt < 100u) {
            int32_t flash = (int32_t)(((100u - bt) * 140u) / 100u);
            add_px(tx, ty, 255, 220, 160, flash);
        }

        int32_t fade = (int32_t)(((life - bt) * 255u) / life);
        fade = (fade * fade) >> 8;

        int32_t radius = (int32_t)((bt * 960u) / life);
        int32_t grav = (int32_t)((bt * bt) / 2500u);

        /* Outer color ring. */
        for (unsigned i = 0; i < 10u; ++i) {
            uint32_t sp = 195u + (hash_u32(seed + i * 37u) % 85u);
            int32_t px = tx + ((dir_x[i] * radius * (int32_t)sp) >> 16);
            int32_t py = ty + ((dir_y[i] * radius * (int32_t)sp) >> 16) + grav;
            int32_t bri = (fade * 210) >> 8;
            if (bt > life / 2u && ((bt / 55u + i) & 1u) == 0u) bri = (bri * 3) / 5;
            add_px(px, py, col[0], col[1], col[2], bri);
        }

        /* Secondary inner dual-color ring + golden crackling sparks. */
        int32_t in_r = (radius * 55) / 100;
        for (unsigned i = 0; i < 5u; ++i) {
            unsigned d = i * 2u + 1u;
            int32_t px = tx + ((dir_x[d] * in_r) >> 8);
            int32_t py = ty + ((dir_y[d] * in_r) >> 8) + grav / 2;
            int32_t bri = (fade * 180) >> 8;
            if (bt > 650u && ((bt / 45u + i) & 1u) == 0u) {
                add_px(px, py, 255, 225, 130, bri);
            } else {
                add_px(px, py, inner[0], inner[1], inner[2], bri);
            }
        }
    }
}

void fireworks_render(Frame *dst, uint32_t elapsed_ms) {
    if (!trail_init || elapsed_ms < last_ms) {
        memset(trail, 0, sizeof(trail));
        trail_init = true;
    } else {
        decay_trail(elapsed_ms - last_ms);
    }
    last_ms = elapsed_ms;

    render_shell(elapsed_ms, 1900u, 11u);
    render_shell(elapsed_ms + 950u, 2200u, 97u);

    memcpy(dst->rgb, trail, sizeof(trail));
}
