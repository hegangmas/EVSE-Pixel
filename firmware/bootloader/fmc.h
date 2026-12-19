#pragma once
#include <stdint.h>
#include <stdbool.h>
#include "flash_layout.h"

#define FMC_BASE_ADDR   0x40022000u
#define FMC_REG_KEY0    (*(volatile uint32_t *)(FMC_BASE_ADDR + 0x04u))
#define FMC_REG_STAT0   (*(volatile uint32_t *)(FMC_BASE_ADDR + 0x0Cu))
#define FMC_REG_CTL0    (*(volatile uint32_t *)(FMC_BASE_ADDR + 0x10u))
#define FMC_REG_ADDR0   (*(volatile uint32_t *)(FMC_BASE_ADDR + 0x14u))

#define FMC_KEY_0       0x45670123u
#define FMC_KEY_1       0xCDEF89ABu

#define FMC_STAT_BUSY   (1u << 0)
#define FMC_STAT_PGERR  (1u << 2)
#define FMC_STAT_WPERR  (1u << 4)
#define FMC_STAT_ENDF   (1u << 5)

#define FMC_CTL_PG      (1u << 0)
#define FMC_CTL_PER     (1u << 1)
#define FMC_CTL_START   (1u << 6)
#define FMC_CTL_LK      (1u << 7)

static inline void fmc_unlock(void) {
    if (FMC_REG_CTL0 & FMC_CTL_LK) {
        FMC_REG_KEY0 = FMC_KEY_0;
        FMC_REG_KEY0 = FMC_KEY_1;
    }
}

static inline void fmc_lock(void) {
    FMC_REG_CTL0 |= FMC_CTL_LK;
}

static inline bool fmc_wait_ready(uint32_t budget) {
    while (FMC_REG_STAT0 & FMC_STAT_BUSY) {
        if (--budget == 0u) return false;
    }
    return true;
}

static inline bool fmc_erase_page(uint32_t page_addr) {
    if ((page_addr & (OTA_PAGE_SIZE - 1u)) != 0u) return false;
    if (page_addr < OTA_APP_BASE || page_addr >= OTA_FLASH_BASE + OTA_FLASH_SIZE) return false;
    if (!fmc_wait_ready(500000u)) return false;
    FMC_REG_STAT0 = FMC_STAT_PGERR | FMC_STAT_WPERR | FMC_STAT_ENDF;
    FMC_REG_CTL0 |= FMC_CTL_PER;
    FMC_REG_ADDR0 = page_addr;
    FMC_REG_CTL0 |= FMC_CTL_START;
    bool ok = fmc_wait_ready(2000000u);
    uint32_t stat = FMC_REG_STAT0;
    FMC_REG_STAT0 = FMC_STAT_PGERR | FMC_STAT_WPERR | FMC_STAT_ENDF;
    FMC_REG_CTL0 &= ~FMC_CTL_PER;
    return ok && ((stat & (FMC_STAT_PGERR | FMC_STAT_WPERR)) == 0u);
}

static inline bool fmc_program_word(uint32_t addr, uint32_t word) {
    if ((addr & 3u) != 0u) return false;
    if (addr < OTA_APP_BASE || addr >= OTA_FLASH_BASE + OTA_FLASH_SIZE) return false;
    if (!fmc_wait_ready(500000u)) return false;
    FMC_REG_STAT0 = FMC_STAT_PGERR | FMC_STAT_WPERR | FMC_STAT_ENDF;
    FMC_REG_CTL0 |= FMC_CTL_PG;
    *(volatile uint32_t *)addr = word;
    bool ok = fmc_wait_ready(500000u);
    uint32_t stat = FMC_REG_STAT0;
    FMC_REG_STAT0 = FMC_STAT_PGERR | FMC_STAT_WPERR | FMC_STAT_ENDF;
    FMC_REG_CTL0 &= ~FMC_CTL_PG;
    if (!ok || (stat & (FMC_STAT_PGERR | FMC_STAT_WPERR)) != 0u) return false;
    return (*(const volatile uint32_t *)addr) == word;
}

static inline bool fmc_program_bytes(uint32_t addr, const uint8_t *src, uint32_t len) {
    for (uint32_t off = 0u; off < len; off += 4u) {
        uint32_t word = 0xFFFFFFFFu;
        uint32_t rem = len - off;
        if (rem >= 4u) {
            word = (uint32_t)src[off]
                 | ((uint32_t)src[off + 1u] << 8)
                 | ((uint32_t)src[off + 2u] << 16)
                 | ((uint32_t)src[off + 3u] << 24);
        } else {
            for (uint32_t b = 0u; b < rem; ++b) {
                word &= ~(0xFFu << (8u * b));
                word |= ((uint32_t)src[off + b]) << (8u * b);
            }
        }
        if (!fmc_program_word(addr + off, word)) return false;
    }
    return true;
}
