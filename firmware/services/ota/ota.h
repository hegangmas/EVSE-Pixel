#pragma once
#include <stdint.h>
#include <stdbool.h>

void ota_init(void);
void ota_poll(uint32_t now_ms);
void ota_abort(void);
bool ota_active(void);

/* Returns 0 on success, or v1 error code (2=bad param, 3=busy, 4=hw error). */
uint8_t ota_begin(const uint8_t *payload, uint16_t len, uint32_t now_ms);
uint8_t ota_data(const uint8_t *payload, uint16_t len, uint32_t now_ms);
uint8_t ota_commit(uint32_t now_ms);
/* On success poll ota_info_step until the 12-byte reply is complete. */
uint8_t ota_info(const uint8_t *payload, uint16_t len, uint8_t out[12]);

bool ota_info_step(uint8_t out[12]);
