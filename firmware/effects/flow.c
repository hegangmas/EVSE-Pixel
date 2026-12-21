#include "flow.h"
#include "fx_util.h"

/*
 * Organic, living Tesla-style charging light bar (refined & restrained).
 *
 * Combines 5 subtle layers of vitality without feeling busy:
 * 1. Nonlinear breathing velocity: gathers gently at top, glides swiftly
 *    through the middle, and settles softly at bottom.
 * 2. Slightly coprime dual-wave periods so overlapping crests drift naturally
 *    instead of ticking like a rigid metronome.
 * 3. Elastic liquid width: shoulders (x=2,5) swell subtly as a wave crest
 *    passes, then relax back into a sleek narrow tube.
 * 4. Delicate color-temperature shift: soft mint-aqua crest fading into deep
 *    emerald-teal tail.
 * 5. Very gentle low-frequency noise (+-10%) + ~3.8s breathing center floor.
 *
 * Strictly zero-teleport: each wave travels from -2.5 rows (y=0 == 0%) to
 * +12.0 rows (y=7 == 0%).
 */

static int32_t wave_energy(int32_t y_q8, int32_t head_q8) {
    int32_t behind = head_q8 - y_q8;
    const int32_t lead_q8 = 640;   /* 2.5 rows gentle bloom-in front */
    const int32_t tail_q8 = 1280;  /* 5.0 rows silky fading tail */

    if (behind >= 0 && behind < tail_q8) {
        int32_t t = 256 - (behind * 256) / tail_q8;
        int32_t t2 = (t * t) >> 8;
        return (t2 * (t + 256)) >> 9; /* 0..255 smooth cubic-quad decay */
    }
    if (behind < 0 && -behind < lead_q8) {
        uint32_t u = (uint32_t)(((lead_q8 + behind) * 255) / lead_q8);
        return (int32_t)fx_smooth_q8(u);
    }
    return 0;
}

/* Nonlinear eased head position across invisible-to-invisible span (-2.5..+12.0). */
static int32_t eased_head(uint32_t elapsed_ms, uint32_t period_ms, uint32_t phase_ms) {
    const int32_t start_q8 = -640;
    const int32_t span_q8 = 3712;

    uint32_t p = (elapsed_ms + phase_ms) % period_ms;
    uint32_t u_lin = (p * 255u) / period_ms;     /* 0..255 */
    uint32_t u_s = fx_smooth_q8(u_lin);          /* slow ends, brisk middle */
    uint32_t u = (u_lin * 2u + u_s * 3u) / 5u;   /* 40% linear + 60% eased */
    return start_q8 + (int32_t)((u * (uint32_t)span_q8) / 255u);
}

void flow_render(Frame *dst, uint32_t elapsed_ms) {
    /* Locked equal periods with exact 180-deg offset: steady, reassuring rhythm. */
    const uint32_t period_ms = 2400u;
    int32_t head1_q8 = eased_head(elapsed_ms, period_ms, 0u);
    int32_t head2_q8 = eased_head(elapsed_ms, period_ms, period_ms / 2u);

    /* Slow human-pace breathing floor (~3.8s cycle). */
    int32_t breath = 24 + (fx_wave_i8(elapsed_ms / 15u) >> 3); /* ~8..40 */
    int32_t nt = (int32_t)(elapsed_ms / 28u);

    for (int y = 0; y < 8; ++y) {
        int32_t y_q8 = y * 256;
        int32_t e1 = wave_energy(y_q8, head1_q8);
        int32_t e2 = wave_energy(y_q8, head2_q8);
        int32_t e = e1 + e2 - ((e1 * e2) / 255); /* C1 screen blend */

        /* Subtle +-6% brightness shimmer (never disturbs wave spacing). */
        int32_t n = (int32_t)fx_noise2d_q8(y * 120, nt) - 128; /* -128..127 */
        int32_t mod = 256 + (n * 15) / 128; /* ~+-6% */
        int32_t e_mod = (e * mod) >> 8;
        if (e_mod > 255) e_mod = 255;

        int32_t row_e = breath + ((e_mod * (255 - breath)) >> 8);

        /* Elastic liquid width: shoulders swell smoothly as the crest passes. */
        int32_t shoulder = 68 + ((e_mod * 68) >> 8); /* 68..136 (26%..53%) */
        int32_t col_g[8] = { 0, 0, shoulder, 256, 256, shoulder, 0, 0 };

        /* Delicate color-temperature lift right on the crest (mint-aqua whisper). */
        int32_t crest = e_mod > 140 ? ((e_mod - 140) * 255) / 115 : 0;
        crest = (crest * crest) >> 8; /* smooth curve, only near the peak */

        for (int x = 0; x < 8; ++x) {
            int32_t g_col = col_g[x];
            if (g_col <= 0) {
                dst->rgb[y][x][0] = 0u;
                dst->rgb[y][x][1] = 0u;
                dst->rgb[y][x][2] = 0u;
                continue;
            }
            int32_t v = (row_e * g_col) >> 8;
            int32_t c_v = (crest * g_col) >> 8;

            /* Pure deep emerald tail -> subtle mint-aqua luminous peak. */
            int32_t r = (c_v * 95) >> 8;
            int32_t g = v;
            int32_t b = ((v * 24) >> 8) + ((c_v * 115) >> 8);

            dst->rgb[y][x][0] = fx_clamp_u8(r);
            dst->rgb[y][x][1] = fx_clamp_u8(g);
            dst->rgb[y][x][2] = fx_clamp_u8(b);
        }
    }
}
