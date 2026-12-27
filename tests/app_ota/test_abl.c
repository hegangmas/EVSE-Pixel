#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "ports.h"
#include "board.h"

/* Stubs for PIXEL_MULTI_EFFECT host test of software power cap (ABL). */
void board_set_effect(uint8_t id) { (void)id; }
void board_set_rotation(uint8_t rot) { (void)rot; }
void board_disarm_rotation(void) {}
bool led_recover(void) { return true; }
void led_deghost(bool enable) { (void)enable; }
Result led_scan(uint32_t now, uint8_t flags[48]) { (void)now; memset(flags, 0, 48); return OK; }
uint8_t effect_count(void) { return 7u; }
void effect_select(uint8_t id) { (void)id; }
uint8_t effect_selected(void) { return 0u; }

static uint8_t last_pwm[192];
static uint8_t last_gcc;
static void stub_usb(void) {}
static void stub_disable(void) {}
static Result stub_init(void) { return OK; }
static Result stub_poll(void) { return OK; }
static Result stub_submit(const uint8_t pwm[192], uint8_t gcc) {
    memcpy(last_pwm, pwm, 192u);
    last_gcc = gcc;
    return OK;
}
static void stub_render(Frame *f, uint8_t mode, uint8_t progress, uint32_t elapsed) {
    (void)mode; (void)progress; (void)elapsed;
    memset(f, 0, sizeof *f);
}

static uint32_t sum192(const uint8_t p[192]) {
    uint32_t s = 0u;
    for (unsigned i = 0; i < 192u; ++i) s += p[i];
    return s;
}

int main(void) {
    AppPorts ports = {stub_usb, stub_init, stub_submit, stub_poll, stub_disable, stub_render};
    app_init(&ports, 0u);
    /* Linear gamma (1.0), 100% RGB gains for exact budget math. */
    assert(app_calibrate((Calibration){10u, {100u, 100u, 100u}, 1u}) == OK);
    assert(app_brightness(100u) == OK);

    /* 1. Sparse frame (10 white pixels = 30 * 255 = 7650) -> 7650 * 255 = 1.95M <= 5.0M: uncapped. */
    Frame sparse;
    memset(&sparse, 0, sizeof sparse);
    for (unsigned i = 0; i < 10u; ++i) {
        sparse.rgb[0][i % 8u][0] = 255u;
        sparse.rgb[0][i % 8u][1] = 255u;
        sparse.rgb[0][i % 8u][2] = 255u;
    }
    assert(app_frame(&sparse, 0u) == OK);
    app_tick(20u);
    assert(last_gcc == 255u);

    /* 2. Full-white frame (192 * 255 = 48960) -> 48960 * 255 = 12.48M > 5.0M: capped to 102. */
    Frame full;
    memset(&full, 255, sizeof full);
    assert(app_frame(&full, 20u) == OK);
    app_tick(40u);
    uint32_t s = sum192(last_pwm);
    assert(s == 48960u);
    assert(last_gcc == (uint8_t)(5000000u / 48960u)); /* 102 */
    assert(s * (uint32_t)last_gcc <= 5000000u);

    return 0;
}
