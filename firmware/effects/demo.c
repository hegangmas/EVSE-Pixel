#include "pixel.h"
void demo_render(Frame *dst, uint32_t ms) {
    for (unsigned y=0; y<8; ++y) {
        for (unsigned x=0; x<8; ++x) {
            unsigned d = (y*4 + ms/40 + (x>3 ? x-4 : 3-x)) % 32;
            unsigned v = d<8 ? 240-30*d : 0;
            dst->rgb[y][x][0] = v/5;
            dst->rgb[y][x][1] = v;
            dst->rgb[y][x][2] = v*3/4;
        }
    }
}
