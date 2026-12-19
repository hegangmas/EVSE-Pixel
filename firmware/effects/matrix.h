#pragma once
#include "pixel.h"

/* Deterministic 8x8 Matrix digital rain renderer (pure C11, Q8 sub-pixel). */
void matrix_render(Frame *dst, uint32_t elapsed_ms);
