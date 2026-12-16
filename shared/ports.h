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
