#pragma once
#include "pixel.h"

/* Deterministic 8x8 fireworks renderer (pure C11, Q8 fixed-point). */
void fireworks_render(Frame *dst, uint32_t elapsed_ms);
