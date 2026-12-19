#include <stdint.h>
#include <stdbool.h>
#include "flash_layout.h"
#include "fmc.h"

extern uint32_t _stack, _load, _data, _edata, _bss, _ebss;

#define SCB_VTOR      (*(volatile uint32_t *)0xE000ED08u)
#define RCU_APB2EN    (*(volatile uint32_t *)0x40021018u)
#define GPIOB_CTL0    (*(volatile uint32_t *)0x40010C00u)
#define GPIOB_BC      (*(volatile uint32_t *)0x40010C14u)

static void leds_off(void) {
    /* Force PB0 (LED_EN / SDB) low immediately. */
    RCU_APB2EN |= (1u << 3);
    GPIOB_CTL0 = (GPIOB_CTL0 & ~15u) | 2u;
    GPIOB_BC = 1u;
    __asm__ volatile("dsb");
}

static void boot_trap(void) {
    __asm__ volatile("cpsid i");
    leds_off();
    for (;;) __asm__ volatile("wfi");
}

static bool install_pending_image(void) {
    const OtaMeta *meta = (const OtaMeta *)OTA_META_BASE;
    if (meta->magic != OTA_META_MAGIC || meta->flags != OTA_FLAG_PENDING) return true;
    if (meta->header_crc32 != ota_meta_header_crc(meta)) return false;

    uint32_t size = meta->image_size;
    if (size < 0x100u || size > OTA_APP_SIZE) return false;

    const uint8_t *stage = (const uint8_t *)OTA_STAGE_BASE;
    if (ota_crc32(stage, size) != meta->image_crc32) return false;

    uint32_t stage_sp = *(const uint32_t *)OTA_STAGE_BASE;
    uint32_t stage_pc = *(const uint32_t *)(OTA_STAGE_BASE + 4u);
    if (!ota_vector_valid(stage_sp, stage_pc, size)) return false;

    uint32_t pages = (size + OTA_PAGE_SIZE - 1u) / OTA_PAGE_SIZE;
    bool ok = false;
    fmc_unlock();
    for (unsigned attempt = 0; attempt < 2u && !ok; ++attempt) {
        ok = true;
        for (uint32_t p = 0u; p < pages; ++p) {
            if (!fmc_erase_page(OTA_APP_BASE + p * OTA_PAGE_SIZE)) {
                ok = false;
                break;
            }
        }
        if (ok && !fmc_program_bytes(OTA_APP_BASE, stage, size)) {
            ok = false;
        }
        if (ok && ota_crc32((const uint8_t *)OTA_APP_BASE, size) != meta->image_crc32) {
            ok = false;
        }
    }
    if (ok) {
        /* Clear PENDING flag only after App readback CRC passes. */
        (void)fmc_erase_page(OTA_META_BASE);
    }
    fmc_lock();
    return ok;
}

static void jump_to_app(void) {
    uint32_t sp = *(const uint32_t *)OTA_APP_BASE;
    uint32_t pc = *(const uint32_t *)(OTA_APP_BASE + 4u);
    if (!ota_vector_valid(sp, pc, OTA_APP_SIZE)) {
        boot_trap();
    }
    __asm__ volatile("cpsid i");
    SCB_VTOR = OTA_APP_BASE;
    __asm__ volatile(
        "dsb\n"
        "isb\n"
        "msr msp, %0\n"
        "bx %1\n"
        :
        : "r"(sp), "r"(pc)
        : "memory"
    );
    for (;;) {}
}

void Boot_Reset_Handler(void) {
    leds_off();
    uint32_t *src = &_load;
    for (uint32_t *p = &_data; p < &_edata;) *p++ = *src++;
    for (uint32_t *p = &_bss; p < &_ebss;) *p++ = 0;
    (void)install_pending_image();
    jump_to_app();
}

__attribute__((used, section(".vectors")))
const uintptr_t boot_vectors[16] = {
    [0]  = (uintptr_t)&_stack,
    [1]  = (uintptr_t)Boot_Reset_Handler,
    [2]  = (uintptr_t)boot_trap,
    [3]  = (uintptr_t)boot_trap,
    [4]  = (uintptr_t)boot_trap,
    [5]  = (uintptr_t)boot_trap,
    [6]  = (uintptr_t)boot_trap,
    [11] = (uintptr_t)boot_trap,
    [12] = (uintptr_t)boot_trap,
    [14] = (uintptr_t)boot_trap,
    [15] = (uintptr_t)boot_trap,
};
