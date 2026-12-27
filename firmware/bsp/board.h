#pragma once
#include "ports.h"
#include <stdbool.h>
bool board_ready(void);
void board_led_enable(bool enable);
uint8_t board_boot_effect(uint8_t count);
void board_boot_state(uint8_t count, uint8_t *effect_out, uint8_t *rotation_out, bool *armed_out);
void board_set_effect(uint8_t id);
void board_set_rotation(uint8_t rot);
void board_disarm_rotation(void);
