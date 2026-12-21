// Built-in LED effect dispatcher.
#include "ports.h"
#include <string.h>
#ifdef PIXEL_MULTI_EFFECT
#include "matrix.h"
#include "fireplace.h"
#include "aurora.h"
#include "plasma.h"
#include "lava.h"
#include "fireworks.h"
#include "flow.h"
enum { EFFECT_COUNT = 7 };
static uint8_t active_effect;
uint8_t effect_count(void) { return EFFECT_COUNT; }
void effect_select(uint8_t id) { active_effect = id < EFFECT_COUNT ? id : 0; }
uint8_t effect_selected(void) { return active_effect; }
#elif defined(PIXEL_BOOT_MATRIX)
#include "matrix.h"
#elif defined(PIXEL_BOOT_FIREPLACE)
#include "fireplace.h"
#endif

void effect_render(Frame *frame, uint8_t mode, uint8_t progress, uint32_t elapsed) {
#ifdef PIXEL_MULTI_EFFECT
    if (mode == 1) {
        switch (active_effect) {
        case 1:  fireplace_render(frame, elapsed); break;
        case 2:  aurora_render(frame, elapsed);    break;
        case 3:  plasma_render(frame, elapsed);    break;
        case 4:  lava_render(frame, elapsed);      break;
        case 5:  fireworks_render(frame, elapsed); break;
        case 6:  flow_render(frame, elapsed);      break;
        default: matrix_render(frame, elapsed);    break;
        }
        return;
    }
#elif defined(PIXEL_BOOT_MATRIX)
    if (mode == 1) { matrix_render(frame, elapsed); return; }
#elif defined(PIXEL_BOOT_FIREPLACE)
    if (mode == 1) { fireplace_render(frame, elapsed); return; }
#endif
    // Simple calibration patterns, not the production charging animations.
    for (unsigned i = 0; i < 64; i++) {
        uint8_t v = mode == 1 ? 128 : mode == 2 ? i * 4 : mode == 3 ? ((elapsed / 150) % 64 == i ? 255 : 0) : 255;
        if (mode == 4 && i * 100 >= progress * 64) v = 0;
        memset(frame->rgb[i / 8][i % 8], v, 3);
    }
}
