#pragma once
#include "pixel.h"
#include <stdint.h>

/* Rotate an 8x8 frame by rot * 90 degrees clockwise (rot 1..3).
   Extracted from app.c so the mapping is host-testable. */
static inline void rotate_frame(const Frame *src, Frame *dst, uint8_t rot) {
    for (unsigned y = 0; y < 8; y++) {
        for (unsigned x = 0; x < 8; x++) {
            unsigned sx, sy;
            if (rot == 1u)      { sx = y;      sy = 7u - x; }
            else if (rot == 2u) { sx = 7u - x; sy = 7u - y; }
            else                { sx = 7u - y; sy = x;      }
            dst->rgb[y][x][0] = src->rgb[sy][sx][0];
            dst->rgb[y][x][1] = src->rgb[sy][sx][1];
            dst->rgb[y][x][2] = src->rgb[sy][sx][2];
        }
    }
}
