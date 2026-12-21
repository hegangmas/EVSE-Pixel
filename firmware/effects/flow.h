#pragma once
#include "pixel.h"

/* Deterministic 8x8 Tesla-style liquid chasing flow (pure C11, Q8 sub-pixel). */
void flow_render(Frame *dst, uint32_t elapsed_ms);
