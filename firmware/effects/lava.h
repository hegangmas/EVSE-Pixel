#pragma once
#include "pixel.h"

/* Deterministic 8x8 Lava Lamp (metaball) renderer (pure C11, Q8 fixed-point). */
void lava_render(Frame *dst, uint32_t elapsed_ms);
