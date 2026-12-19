#pragma once
#include "ports.h"
#include <stdbool.h>
bool board_ready(void);
void board_led_enable(bool enable);
uint8_t board_boot_effect(uint8_t count);
