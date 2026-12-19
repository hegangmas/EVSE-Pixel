#pragma once
#include <stdint.h>
#include <stdbool.h>

/* Strictly within the verified 256 KiB GD32F305RCT6 Flash. */
#define OTA_FLASH_BASE   0x08000000u
#define OTA_FLASH_SIZE   0x00040000u
#define OTA_PAGE_SIZE    2048u

#define OTA_BOOT_BASE    0x08000000u
#define OTA_BOOT_SIZE    0x00004000u /* 16 KiB (8 pages) */

#define OTA_APP_BASE     0x08004000u
#define OTA_APP_SIZE     0x0001C000u /* 112 KiB (56 pages) */

#define OTA_STAGE_BASE   0x08020000u
#define OTA_STAGE_SIZE   0x0001C000u /* 112 KiB (56 pages) */

#define OTA_META_BASE    0x0803C000u
#define OTA_META_SIZE    0x00004000u /* 16 KiB (8 pages) */

#define OTA_RAM_BASE     0x20000000u
#define OTA_RAM_SIZE     0x00018000u /* 96 KiB */

#define OTA_META_MAGIC      0x4F544131u /* "OTA1" */
#define OTA_FLAG_PENDING    0x50454E44u /* "PEND" */
#define OTA_FLAG_INSTALLING 0x50454444u /* separate erased word at Meta + 20 */
#define OTA_FLAG_INSTALLED  0x00000000u /* fallback word at Meta + 24 */

#define OTA_CAP_MAGIC       0x544F5850u /* "PXOT" */
#define OTA_CAP_BOARD_REVA  0x41564552u /* "REVA" */

typedef enum {
    BOOT_APP_OK = 0,       /* No pending update, or pending update verified & installed */
    BOOT_SAFE_OLD_APP = 1, /* Staging/meta rejected before touching App (old App intact) */
    BOOT_RECOVERY_TRAP = 2 /* App modified but incomplete/corrupt; never jump */
} BootStatus;

typedef struct {
    uint32_t magic;
    uint32_t flags;
    uint32_t image_size;
    uint32_t image_crc32;
    uint32_t header_crc32;
} OtaMeta;

static inline uint32_t ota_crc32_update(uint32_t crc, const uint8_t *data, uint32_t len) {
    for (uint32_t i = 0; i < len; ++i) {
        crc ^= (uint32_t)data[i];
        for (unsigned b = 0; b < 8u; ++b) {
            uint32_t mask = (uint32_t)(-(int32_t)(crc & 1u));
            crc = (crc >> 1) ^ (0xEDB88320u & mask);
        }
    }
    return crc;
}

static inline uint32_t ota_crc32(const uint8_t *data, uint32_t len) {
    return ~ota_crc32_update(0xFFFFFFFFu, data, len);
}

static inline bool ota_vector_valid(uint32_t sp, uint32_t reset_pc, uint32_t image_size) {
    if (image_size < 0x100u || image_size > OTA_APP_SIZE) return false;
    if (sp <= OTA_RAM_BASE || sp > OTA_RAM_BASE + OTA_RAM_SIZE || (sp & 7u) != 0u) return false;
    if ((reset_pc & 1u) == 0u) return false;
    uint32_t pc = reset_pc & ~1u;
    if (pc < OTA_APP_BASE || pc >= OTA_APP_BASE + image_size) return false;
    return true;
}

static inline uint32_t ota_meta_header_crc(const OtaMeta *m) {
    /* Keep the original wire header CRC. Boot progress uses separate words. */
    uint32_t words[3] = { m->magic, m->image_size, m->image_crc32 };
    return ota_crc32((const uint8_t *)words, sizeof words);
}
