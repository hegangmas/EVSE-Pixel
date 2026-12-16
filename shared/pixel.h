#pragma once
#include <stdint.h>
typedef struct { uint8_t rgb[8][8][3]; } Frame;
_Static_assert(sizeof(Frame)==192, "RGB888");
void frame_pack(const Frame *src, uint8_t pwm[192]);
void demo_render(Frame *dst, uint32_t ms);
