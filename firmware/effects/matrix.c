#include "matrix.h"

typedef struct {
    uint16_t speed_q8;  /* pixels per second in Q8 */
    uint16_t tail_q8;   /* trail length in Q8 */
    uint16_t span_q8;   /* full wrap cycle length in Q8 */
    uint16_t phase_q8;  /* initial staggered position in Q8 */
    uint8_t peak;       /* depth brightness scale 0..255 */
} DropStream;

/* 8 primary streams staggered so frame 0 already feels alive and asymmetric. */
static const DropStream primary_streams[8] = {
    { 1380u, 1580u, 3328u, 1024u, 255u }, /* col 0: 5.4 px/s */
    { 1020u, 1340u, 3072u, 2304u, 218u }, /* col 1: 4.0 px/s */
    { 1680u, 1720u, 3584u,  512u, 255u }, /* col 2: 6.6 px/s */
    { 1180u, 1460u, 3200u, 1792u, 232u }, /* col 3: 4.6 px/s */
    { 1840u, 1620u, 3712u, 2816u, 255u }, /* col 4: 7.2 px/s */
    {  960u, 1280u, 2944u, 1280u, 208u }, /* col 5: 3.8 px/s */
    { 1520u, 1680u, 3456u, 2560u, 248u }, /* col 6: 5.9 px/s */
    { 1260u, 1480u, 3168u,  256u, 226u }, /* col 7: 4.9 px/s */
};

/* Subtle secondary layer adds depth without crowding the 8x8 grid. */
static const DropStream secondary_streams[8] = {
    { 1380u, 1024u, 3328u, 2688u, 128u },
    { 1020u,  960u, 3072u,  768u, 118u },
    { 1680u, 1100u, 3584u, 2304u, 132u },
    { 1180u,  920u, 3200u,  192u, 115u },
    { 1840u, 1060u, 3712u,  960u, 136u },
    {  960u,  900u, 2944u, 2752u, 112u },
    { 1520u, 1080u, 3456u,  832u, 128u },
    { 1260u,  980u, 3168u, 1840u, 120u },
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
    uint32_t pos = (uint32_t)((((uint64_t)elapsed_ms * s->speed_q8) / 1000u + s->phase_q8) % s->span_q8);
    int32_t head_q8 = (int32_t)pos - 256; /* enters smoothly above row 0 */

    for (uint8_t y = 0; y < 8u; ++y) {
        int32_t dist = head_q8 - (int32_t)y * 256;
        uint32_t r = 0u, g = 0u, b = 0u;

        if (dist > -256 && dist < 0) {
            /* Sub-pixel leading edge: smooth quadratic ease-in with cool-white-mint tip. */
            uint32_t e = (uint32_t)(dist + 256); /* 1..255 */
            uint32_t env = (e * e) >> 8;
            r = (195u * env) >> 8;
            g = (255u * env) >> 8;
            b = (225u * env) >> 8;
        } else if (dist >= 0 && dist < (int32_t)s->tail_q8) {
            /* Tail decay: smooth quadratic falloff (pairs with Gamma 2.2 LUT). */
            uint32_t u = 256u - ((uint32_t)dist * 256u) / s->tail_q8;
            uint32_t tail = (u * u) >> 8;
            uint32_t shim = shimmer(x, y, elapsed_ms);

            /* Cool-white head cools quickly into emerald green + subtle cyan tail. */
            uint32_t head_mix = 0u;
            if (dist < 280) {
                uint32_t k = (uint32_t)(280 - dist) * 256u / 280u;
                head_mix = (k * k) >> 8; /* 256 right at head -> 0 after ~1.1 px */
            }

            r = ((191u * head_mix) >> 8) + ((4u * tail) >> 8);
            g = (255u * tail) >> 8;
            if (g < head_mix) g = head_mix;
            b = ((169u * head_mix) >> 8) + ((56u * tail) >> 8);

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
            /* Extremely faint cool-green ambient floor for depth. */
            dst->rgb[y][x][0] = 0u;
            dst->rgb[y][x][1] = 2u;
            dst->rgb[y][x][2] = 1u;
        }
    }
    for (uint8_t x = 0; x < 8u; ++x) {
        render_stream(dst, x, &primary_streams[x], elapsed_ms);
        render_stream(dst, x, &secondary_streams[x], elapsed_ms);
    }
}
