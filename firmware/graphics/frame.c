#include "pixel.h"
static const uint8_t pg1[] = {
#include "pixel_map.inc"
};
_Static_assert(sizeof(pg1)==192, "RevA map");
void frame_pack(const Frame *src, uint8_t pwm[192]) {
    const unsigned char *bytes = (const unsigned char *)src;
    for (unsigned i=0; i<192; ++i) pwm[pg1[i]]=bytes[i];
}
