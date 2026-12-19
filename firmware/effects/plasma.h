#pragma once
#include "pixel.h"

/* Deterministic 8x8 demoscene plasma renderer (pure C11, Q8 fixed-point). */
void plasma_render(Frame *dst, uint32_t elapsed_ms);
