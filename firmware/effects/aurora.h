#pragma once
#include "pixel.h"

/* Deterministic 8x8 Aurora borealis renderer (pure C11, Q8 fixed-point). */
void aurora_render(Frame *dst, uint32_t elapsed_ms);
