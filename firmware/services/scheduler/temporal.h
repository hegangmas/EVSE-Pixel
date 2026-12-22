#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include "pixel.h"

/* Temporal low-pass accumulation for demo effects (motion smoothing).
   State is per-channel Q8; each frame keeps TEMPORAL_KEEP_Q8/256 of history
   (~31% at 60 fps, ~2-frame time constant). Applied in logical coordinates
   before rotation/post-processing. STREAM and CHARGE_SEMANTIC never pass
   through here: streamed frames are host-authored and the semantic engine
   already provides continuity. */
enum { TEMPORAL_KEEP_Q8 = 80 };

typedef struct {
    uint16_t acc[8][8][3];
    bool valid;
    uint8_t effect;
} TemporalState;

static inline void temporal_reset(TemporalState *st) {
    memset(st, 0, sizeof *st);
}

/* Blend frame toward history in place. Switching effect reseeds the buffer
   from the current frame so no ghost of the previous effect remains. */
static inline void temporal_apply(TemporalState *st, Frame *frame,
                                  uint8_t effect) {
    if (!st->valid || st->effect != effect) {
        for (unsigned y = 0; y < 8; y++)
            for (unsigned x = 0; x < 8; x++)
                for (unsigned c = 0; c < 3; c++)
                    st->acc[y][x][c] = (uint16_t)(frame->rgb[y][x][c] << 8);
        st->valid = true;
        st->effect = effect;
        return;
    }
    for (unsigned y = 0; y < 8; y++) {
        for (unsigned x = 0; x < 8; x++) {
            for (unsigned c = 0; c < 3; c++) {
                int32_t target = (int32_t)frame->rgb[y][x][c] << 8;
                int32_t cur = (int32_t)st->acc[y][x][c];
                cur += ((target - cur) * (256 - TEMPORAL_KEEP_Q8)) >> 8;
                st->acc[y][x][c] = (uint16_t)cur;
                frame->rgb[y][x][c] = (uint8_t)((cur + 128) >> 8);
            }
        }
    }
}
