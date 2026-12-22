#pragma once
#include "pixel.h"
typedef enum { OK, BUSY, FAULT } Result;
void board_init(void);
uint32_t board_ms(void);
Result bus_write(uint8_t addr7, const uint8_t *data, uint16_t n);
Result bus_poll(void);
Result led_init(void);
Result led_submit(const uint8_t pwm[192], uint8_t current);
Result led_poll(void);
void usb_poll(void);
uint16_t usb_read(uint8_t *dst, uint16_t capacity);
uint16_t usb_write(const uint8_t *src, uint16_t n);
void protocol_feed(const uint8_t *src, uint16_t n);
void app_tick(uint32_t ms);
#include <stdbool.h>
typedef struct {
    uint32_t slots, submitted, completed, dropped, errors;
} AppStats;
typedef struct {
    void (*service_usb)(void);
    Result (*init)(void);
    Result (*submit)(const uint8_t pwm[192],uint8_t gcc);
    Result (*poll)(void);
    void (*disable)(void);
    void (*render)(Frame *,uint8_t mode,uint8_t progress,uint32_t elapsed);
} AppPorts;
void app_init(const AppPorts *ports, uint32_t now);
Result app_state(uint8_t mode,uint8_t progress,uint32_t now);
Result app_frame(const Frame *src,uint32_t now);
Result app_brightness(uint8_t percent);
AppStats app_stats(void);
// Adapter entry points for B, C, D, E respectively.
void led_disable(void);
void usb_init(void);
void protocol_poll(void);
void effect_render(Frame *frame,uint8_t mode,uint8_t progress,uint32_t elapsed);
#ifdef PIXEL_MULTI_EFFECT
#include "../firmware/effects/charge_v2.h"
uint8_t effect_count(void);
void effect_select(uint8_t id);
uint8_t effect_selected(void);
Result app_select_effect(uint8_t id, uint32_t now);
Result app_set_rotation(uint8_t rot);
void app_init_rotation(uint8_t rot, bool armed, uint32_t now);
Result app_charge_state(const ChargeV2Input *in, uint32_t now);
#endif
bool usb_ready(void);
bool usb_online(void);
bool bus_recover(void);
Result bus_read_reg(uint8_t addr, uint8_t reg, uint8_t *out);
bool led_recover(void);
void led_deghost(bool enable);
Result led_scan(uint32_t now, uint8_t flags[48]);
typedef struct {
    uint8_t gamma10, gain[3], deghost;
} Calibration;
Result app_calibrate(Calibration value);
Result app_scan(void);
uint8_t app_diagnostics(uint8_t flags[48]);
void app_disconnect(void);
