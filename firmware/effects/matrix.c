#include "matrix.h"

/* Not supersampled: streams already render with sub-pixel head/tail
   envelopes, so 2x2 field supersampling would only blur the rain heads. */
typedef struct {
    uint16_t speed_q8;  /* pixels per second in Q8 */
    uint16_t tail_q8;   /* trail length in Q8 */
    uint16_t span_q8;   /* full wrap cycle length in Q8 */
    uint16_t phase_q8;  /* initial staggered position in Q8 */
    uint8_t peak;       /* depth brightness scale 0..255 */
} DropStream;

/* 8 sparse primary streams: longer graceful tails with generous dark gaps. */
static const DropStream primary_streams[8] = {
    { 1420u, 1400u, 4864u, 1024u, 255u }, /* col 0: 5.5 px/s, 5.5 px tail */
    { 1040u, 1180u, 5376u, 3072u, 224u }, /* col 1: 4.1 px/s, 4.6 px tail */
    { 1700u, 1480u, 5120u,  512u, 255u }, /* col 2: 6.6 px/s, 5.8 px tail */
    { 1220u, 1280u, 5632u, 2560u, 236u }, /* col 3: 4.8 px/s, 5.0 px tail */
    { 1860u, 1440u, 4736u, 3584u, 255u }, /* col 4: 7.3 px/s, 5.6 px tail */
    {  980u, 1160u, 5248u, 1792u, 214u }, /* col 5: 3.8 px/s, 4.5 px tail */
    { 1540u, 1460u, 5504u, 4096u, 248u }, /* col 6: 6.0 px/s, 5.7 px tail */
    { 1280u, 1260u, 4992u,  256u, 232u }, /* col 7: 5.0 px/s, 4.9 px tail */
};

static uint8_t sat_add(uint8_t a, uint32_t b) {
    uint32_t s = (uint32_t)a + b;
    return s > 255u ? 255u : (uint8_t)s;
}

static uint32_t hash_u32(uint32_t x) {
    x ^= x >> 16;
    x *= 0x7FEB352Du;
    x ^= x >> 15;
    x *= 0x846CA68Bu;
    x ^= x >> 16;
    return x;
}

/* Smooth deterministic shimmer in range [216..255] (~15% gentle variation). */
static uint32_t shimmer(uint8_t x, uint8_t y, uint32_t elapsed_ms) {
    const uint32_t period = 160u;
    uint32_t seg = elapsed_ms / period;
    uint32_t frac = (elapsed_ms % period) * 256u / period;
    /* Smoothstep frac in Q8 */
    uint32_t t = (frac * frac * (768u - 2u * frac)) >> 16;
    uint32_t seed = ((uint32_t)x << 8) | (uint32_t)y;
    uint32_t v0 = 216u + (hash_u32(seed ^ (seg * 0x9E3779B9u)) % 40u);
    uint32_t v1 = 216u + (hash_u32(seed ^ ((seg + 1u) * 0x9E3779B9u)) % 40u);
    return v0 + (((int32_t)v1 - (int32_t)v0) * (int32_t)t >> 8);
}

static void render_stream(Frame *dst, uint8_t x, const DropStream *s, uint32_t elapsed_ms) {
    /* Gentle organic surge/ebb modulation so drops flow instead of sliding linearly. */
    uint32_t ph = ((elapsed_ms / 18u) + (uint32_t)x * 37u) & 255u;
    uint32_t tri = ph < 128u ? ph * 2u : (255u - ph) * 2u;
    int32_t ease = (int32_t)((tri * tri * (768u - 2u * tri)) >> 16) - 128;
    int32_t surge_q8 = (ease * 150) >> 7; /* +-150 Q8 (~0.6 px gentle pulse) */

    uint32_t travel = (elapsed_ms / 1000u) * s->speed_q8 + ((elapsed_ms % 1000u) * s->speed_q8) / 1000u;
    uint32_t raw_pos = (travel + s->phase_q8) % s->span_q8;
    int32_t pos = (int32_t)raw_pos + surge_q8;
    if (pos < 0) pos += (int32_t)s->span_q8;
    int32_t head_q8 = pos - 256; /* enters smoothly above row 0 */

    for (uint8_t y = 0; y < 8u; ++y) {
        int32_t dist = head_q8 - (int32_t)y * 256;
        uint32_t r = 0u, g = 0u, b = 0u;

        if (dist > -256 && dist < 0) {
            /* Sub-pixel leading edge: cold white-green tip. Pure white
               blows out through the frosted shell; green penetrates best,
               so the head leans green with red/blue held back. */
            uint32_t e = (uint32_t)(dist + 256); /* 1..255 */
            uint32_t env = (e * e) >> 8;
            r = (165u * env) >> 8;
            g = (255u * env) >> 8;
            b = (195u * env) >> 8;
        } else if (dist >= 0 && dist < (int32_t)s->tail_q8) {
            /* Longer emerald tail with gentle flowing shimmer. */
            /* Exponential tail decay exp(-3*dist/tail) via 17-entry LUT:
               bright shoulder near the head, long faint fade, no hard end
               (quadratic decay cut off visibly at the tail tip). */
            static const uint16_t exp_lut[17] = {
                256, 212, 176, 146, 121, 100, 83, 69, 57,
                47, 39, 32, 27, 22, 18, 15, 13
            };
            uint32_t pos16 = ((uint32_t)dist * 16u * 256u) / s->tail_q8;
            uint32_t li = pos16 >> 8;
            uint32_t tail = exp_lut[li] -
                (((exp_lut[li] - exp_lut[li + 1u]) * (pos16 & 255u)) >> 8);
            uint32_t shim = shimmer(x, y, elapsed_ms);

            /* Crisp cold-white head fading cleanly into saturated emerald green. */
            uint32_t head_mix = 0u;
            if (dist < 360) {
                uint32_t k = (uint32_t)(360 - dist) * 256u / 360u;
                head_mix = (k * k) >> 8;
            }

            r = (165u * head_mix) >> 8;
            g = (255u * tail) >> 8;
            if (g < head_mix) g = head_mix;
            b = ((195u * head_mix) >> 8) + ((18u * tail) >> 8);

            r = (r * shim) >> 8;
            g = (g * shim) >> 8;
            b = (b * shim) >> 8;
        } else {
            continue;
        }

        /* Apply column depth peak scale and saturate-add into frame. */
        r = (r * s->peak) >> 8;
        g = (g * s->peak) >> 8;
        b = (b * s->peak) >> 8;

        dst->rgb[y][x][0] = sat_add(dst->rgb[y][x][0], r);
        dst->rgb[y][x][1] = sat_add(dst->rgb[y][x][1], g);
        dst->rgb[y][x][2] = sat_add(dst->rgb[y][x][2], b);
    }
}

void matrix_render(Frame *dst, uint32_t elapsed_ms) {
    for (uint8_t y = 0; y < 8u; ++y) {
        for (uint8_t x = 0; x < 8u; ++x) {
            /* Extremely faint pale-mint ambient floor for depth. */
            dst->rgb[y][x][0] = 1u;
            dst->rgb[y][x][1] = 2u;
            dst->rgb[y][x][2] = 1u;
        }
    }
    for (uint8_t x = 0; x < 8u; ++x) {
        render_stream(dst, x, &primary_streams[x], elapsed_ms);
    }
    /* Lateral micro-diffusion: each column bleeds ~5% into its neighbours,
       pre-compensating the frosted shell so tails read as glowing columns
       instead of isolated 1px lines. */
    {
        Frame src = *dst;
        for (uint8_t y = 0; y < 8u; ++y) {
            for (uint8_t x = 0; x < 8u; ++x) {
                for (uint8_t c = 0; c < 3u; ++c) {
                    uint32_t halo = 0;
                    if (x > 0u) halo += src.rgb[y][x - 1u][c];
                    if (x < 7u) halo += src.rgb[y][x + 1u][c];
                    dst->rgb[y][x][c] = sat_add(dst->rgb[y][x][c],
                                                (halo * 13u) >> 8);
                }
            }
        }
    }
}
