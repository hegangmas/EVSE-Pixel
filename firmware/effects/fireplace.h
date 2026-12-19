#pragma once
#include "pixel.h"

/* Deterministic 8x8 cozy fireplace renderer (pure C11, Q8 fixed-point). */
void fireplace_render(Frame *dst, uint32_t elapsed_ms);
