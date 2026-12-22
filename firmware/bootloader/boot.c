#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include "flash_layout.h"

// The application writes only the 20-byte header. Each boot transition
// occupies its own erased word in the same metadata page.
enum { START_SLOT = 0, DONE_SLOT = 1 };
_Static_assert(sizeof(OtaMeta) + 8 <= OTA_PAGE_SIZE, "metadata slots");

#ifndef BOOT_MOCK_HW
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

static const OtaMeta *boot_read_meta(void) { return (const OtaMeta *)OTA_META_BASE; }
static const uint8_t *boot_stage_ptr(void) { return (const uint8_t *)OTA_STAGE_BASE; }
static const uint8_t *boot_app_ptr(void)   { return (const uint8_t *)OTA_APP_BASE; }
static void boot_fmc_unlock(void)          { fmc_unlock(); }
static void boot_fmc_lock(void)            { fmc_lock(); }
static bool boot_erase_page(uint32_t addr) { return fmc_erase_page(addr); }
static bool boot_prog_bytes(uint32_t addr, const uint8_t *src, uint32_t len) {
    return fmc_program_bytes(addr, src, len);
}
static uint32_t boot_slot(unsigned slot) {
    return *(volatile const uint32_t *)(OTA_META_BASE + sizeof(OtaMeta) + slot * 4u);
}
static bool boot_write_slot(unsigned slot, uint32_t value) {
    return fmc_program_word(OTA_META_BASE + sizeof(OtaMeta) + slot * 4u, value);
}
#else
/* Host fault-injection hooks (provided by tests/app_ota/test_boot.c). */
const OtaMeta *boot_read_meta(void);
const uint8_t *boot_stage_ptr(void);
const uint8_t *boot_app_ptr(void);
void boot_fmc_unlock(void);
void boot_fmc_lock(void);
bool boot_erase_page(uint32_t addr);
bool boot_prog_bytes(uint32_t addr, const uint8_t *src, uint32_t len);
uint32_t boot_slot(unsigned slot);
bool boot_write_slot(unsigned slot, uint32_t value);
#endif

static bool boot_set_flag(uint32_t flag) {
    unsigned slot = flag == OTA_FLAG_INSTALLING ? START_SLOT : DONE_SLOT;
    return boot_slot(slot) == UINT32_MAX && boot_write_slot(slot, flag)
        && boot_slot(slot) == flag;
}

static uint32_t read_u32_le(const uint8_t *p) {
    return (uint32_t)p[0]
         | ((uint32_t)p[1] << 8)
         | ((uint32_t)p[2] << 16)
         | ((uint32_t)p[3] << 24);
}

static BootStatus install_pending_image(void) {
    const OtaMeta *meta = boot_read_meta();
    if (meta->magic != OTA_META_MAGIC) return BOOT_APP_OK;
    if (meta->flags == OTA_FLAG_INSTALLED) return BOOT_APP_OK;

    uint32_t done = boot_slot(DONE_SLOT);
    uint32_t start = boot_slot(START_SLOT);
    if (done == OTA_FLAG_INSTALLED && start == OTA_FLAG_INSTALLING) return BOOT_APP_OK;
    if (done != UINT32_MAX || (start != UINT32_MAX && start != OTA_FLAG_INSTALLING))
        return BOOT_RECOVERY_TRAP;
    bool was_installing = start == OTA_FLAG_INSTALLING || meta->flags == OTA_FLAG_INSTALLING;
    if (!was_installing && meta->flags != OTA_FLAG_PENDING) {
        return BOOT_RECOVERY_TRAP;
    }
    if (meta->header_crc32 != ota_meta_header_crc(meta)) {
        return was_installing ? BOOT_RECOVERY_TRAP : BOOT_SAFE_OLD_APP;
    }

    uint32_t size = meta->image_size;
    if (size < 0x100u || size > OTA_APP_SIZE) {
        return was_installing ? BOOT_RECOVERY_TRAP : BOOT_SAFE_OLD_APP;
    }

    const uint8_t *stage = boot_stage_ptr();
    if (ota_crc32(stage, size) != meta->image_crc32) {
        /* If a previous boot already started erasing App, never boot half-written App. */
        return was_installing ? BOOT_RECOVERY_TRAP : BOOT_SAFE_OLD_APP;
    }

    uint32_t stage_sp = read_u32_le(stage);
    uint32_t stage_pc = read_u32_le(stage + 4u);
    if (!ota_vector_valid(stage_sp, stage_pc, size)) {
        return was_installing ? BOOT_RECOVERY_TRAP : BOOT_SAFE_OLD_APP;
    }

    boot_fmc_unlock();
    if (!was_installing) {
        /* Persist INSTALLING in an erased word BEFORE erasing page 0 of App. */
        if (!boot_set_flag(OTA_FLAG_INSTALLING)) {
            boot_fmc_lock();
            return BOOT_SAFE_OLD_APP;
        }
    }

    uint32_t pages = (size + OTA_PAGE_SIZE - 1u) / OTA_PAGE_SIZE;
    bool ok = false;

    for (unsigned attempt = 0; attempt < 2u && !ok; ++attempt) {
        ok = true;
        for (uint32_t p = 0u; p < pages; ++p) {
            if (!boot_erase_page(OTA_APP_BASE + p * OTA_PAGE_SIZE)) {
                ok = false;
                break;
            }
        }
        if (ok && !boot_prog_bytes(OTA_APP_BASE, stage, size)) {
            ok = false;
        }
        if (ok && ota_crc32(boot_app_ptr(), size) != meta->image_crc32) {
            ok = false;
        }
    }

    if (ok) {
        bool cleared = boot_erase_page(OTA_META_BASE);
        if (!cleared) {
            cleared = boot_set_flag(OTA_FLAG_INSTALLED);
        }
        boot_fmc_lock();
        return cleared ? BOOT_APP_OK : BOOT_RECOVERY_TRAP;
    }

    boot_fmc_lock();
    /* Leave INSTALLING in Meta and Staging intact so next power-on retries safely. */
    return BOOT_RECOVERY_TRAP;
}

#ifndef BOOT_MOCK_HW
static void jump_to_app(void) {
    uint32_t sp = read_u32_le(boot_app_ptr());
    uint32_t pc = read_u32_le(boot_app_ptr() + 4u);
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
    if (install_pending_image() == BOOT_RECOVERY_TRAP) {
        boot_trap();
    }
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
#endif
