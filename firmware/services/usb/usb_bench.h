#pragma once
#include <stdbool.h>
#include <stdint.h>

uint8_t usb_bench_cmd_start(const uint8_t *payload, uint16_t len);
void usb_bench_get_stats(uint32_t out[4]);
bool usb_bench_activate_pending(void);
void usb_bench_on_disconnect(void);
bool usb_bench_active(void);
bool usb_bench_skip_sched(void);
void usb_bench_poll(void);
