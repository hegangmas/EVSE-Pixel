#include <assert.h>
#include <stdio.h>
#include <string.h>

#ifndef BOOT_MOCK_HW
#define BOOT_MOCK_HW
#endif
#include "../../firmware/bootloader/boot.c"

static uint8_t app_mem[OTA_APP_SIZE];
static uint8_t stage_mem[OTA_STAGE_SIZE];
static OtaMeta meta_mem;
static uint32_t slots[2];
static int fail_erase_addr;
static int fail_erase_count;
static int fail_prog_after;
static int fail_flag_value;
static int corrupt_readback_once;
static unsigned app_erase_calls;
static unsigned meta_erase_calls;

const OtaMeta *boot_read_meta(void) { return &meta_mem; }
const uint8_t *boot_stage_ptr(void) { return stage_mem; }
const uint8_t *boot_app_ptr(void)   { return app_mem; }
void boot_fmc_unlock(void)          {}
void boot_fmc_lock(void)            {}

bool boot_erase_page(uint32_t addr) {
    if (addr == OTA_META_BASE) {
        ++meta_erase_calls;
        if (fail_erase_addr == (int)addr && fail_erase_count > 0) {
            --fail_erase_count;
            return false;
        }
        memset(slots, 0xFF, sizeof slots);
        memset(&meta_mem, 0xFF, sizeof meta_mem);
        return true;
    }
    ++app_erase_calls;
    if (fail_erase_addr == (int)addr && fail_erase_count > 0) {
        --fail_erase_count;
        memset(app_mem + (addr - OTA_APP_BASE), 0xFF, OTA_PAGE_SIZE / 2);
        return false;
    }
    memset(app_mem + (addr - OTA_APP_BASE), 0xFF, OTA_PAGE_SIZE);
    return true;
}

bool boot_prog_bytes(uint32_t addr, const uint8_t *src, uint32_t len) {
    uint32_t off = addr - OTA_APP_BASE;
    if (fail_prog_after >= 0) {
        uint32_t n = (uint32_t)fail_prog_after < len ? (uint32_t)fail_prog_after : len;
        if (n) memcpy(app_mem + off, src, n);
        fail_prog_after = 0;
        return false;
    }
    memcpy(app_mem + off, src, len);
    if (corrupt_readback_once > 0) {
        --corrupt_readback_once;
        app_mem[off + len - 1] ^= 0xFF;
    }
    return true;
}

uint32_t boot_slot(unsigned slot) { return slots[slot]; }
bool boot_write_slot(unsigned slot, uint32_t flag) {
    assert(slot < 2 && slots[slot] == UINT32_MAX);
    if (fail_flag_value == (int)flag) return false;
    slots[slot] = flag;
    return true;
}

static void put_u32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
}

static void setup_valid_pending(uint32_t size) {
    memset(app_mem, 0xAA, size);
    put_u32(app_mem, 0x20018000u);
    put_u32(app_mem + 4, 0x08004101u);

    memset(stage_mem, 0x55, size);
    put_u32(stage_mem, 0x20018000u);
    put_u32(stage_mem + 4, 0x08004201u);

    memset(slots, 0xFF, sizeof slots);
    meta_mem.magic = OTA_META_MAGIC;
    meta_mem.flags = OTA_FLAG_PENDING;
    meta_mem.image_size = size;
    meta_mem.image_crc32 = ota_crc32(stage_mem, size);
    meta_mem.header_crc32 = ota_meta_header_crc(&meta_mem);

    fail_erase_addr = 0;
    fail_erase_count = 0;
    fail_prog_after = -1;
    fail_flag_value = -1;
    corrupt_readback_once = 0;
    app_erase_calls = 0;
    meta_erase_calls = 0;
}

int main(void) {
    const uint32_t img_size = 3000u;

    /* 1. No metadata -> normal boot */
    memset(&meta_mem, 0xFF, sizeof meta_mem);
    assert(install_pending_image() == BOOT_APP_OK);

    /* 2. Corrupted staging CRC -> old App untouched, safe boot */
    setup_valid_pending(img_size);
    stage_mem[1234] ^= 0x01;
    assert(install_pending_image() == BOOT_SAFE_OLD_APP);
    assert(app_erase_calls == 0 && app_mem[100] == 0xAA);

    /* 3. Bad staging vector -> old App untouched, safe boot */
    setup_valid_pending(img_size);
    put_u32(stage_mem + 4, 0x08000201u);
    meta_mem.image_crc32 = ota_crc32(stage_mem, img_size);
    meta_mem.header_crc32 = ota_meta_header_crc(&meta_mem);
    assert(install_pending_image() == BOOT_SAFE_OLD_APP);
    assert(app_erase_calls == 0 && app_mem[100] == 0xAA);

    /* 4. Erase failure on page 0 -> BOOT_RECOVERY_TRAP, INSTALLING persisted */
    setup_valid_pending(img_size);
    fail_erase_addr = (int)OTA_APP_BASE;
    fail_erase_count = 10;
    assert(install_pending_image() == BOOT_RECOVERY_TRAP);
    assert(meta_mem.flags == OTA_FLAG_PENDING && slots[START_SLOT] == OTA_FLAG_INSTALLING);

    /* 5. Interrupted write -> BOOT_RECOVERY_TRAP; next power-on retries and succeeds */
    setup_valid_pending(img_size);
    fail_prog_after = 1000;
    assert(install_pending_image() == BOOT_RECOVERY_TRAP);
    assert(meta_mem.flags == OTA_FLAG_PENDING && slots[START_SLOT] == OTA_FLAG_INSTALLING);
    fail_prog_after = -1;
    assert(install_pending_image() == BOOT_APP_OK);
    assert(memcmp(app_mem, stage_mem, img_size) == 0);
    assert(meta_mem.magic == 0xFFFFFFFFu);

    /* 6. Interrupted write THEN staging corrupted on next boot -> BOOT_RECOVERY_TRAP! */
    setup_valid_pending(img_size);
    fail_prog_after = 1024;
    assert(install_pending_image() == BOOT_RECOVERY_TRAP);
    assert(meta_mem.flags == OTA_FLAG_PENDING && slots[START_SLOT] == OTA_FLAG_INSTALLING);
    stage_mem[2500] ^= 1;
    assert(install_pending_image() == BOOT_RECOVERY_TRAP);

    /* 7. Readback mismatch -> BOOT_RECOVERY_TRAP */
    setup_valid_pending(img_size);
    corrupt_readback_once = 2;
    assert(install_pending_image() == BOOT_RECOVERY_TRAP);
    assert(meta_mem.flags == OTA_FLAG_PENDING && slots[START_SLOT] == OTA_FLAG_INSTALLING);

    /* 8. Meta erase failure -> fallback 1->0 clear prevents endless re-erase */
    setup_valid_pending(img_size);
    fail_erase_addr = (int)OTA_META_BASE;
    fail_erase_count = 1;
    assert(install_pending_image() == BOOT_APP_OK);
    assert(slots[DONE_SLOT] == OTA_FLAG_INSTALLED);
    unsigned erases_after_install = app_erase_calls;
    assert(install_pending_image() == BOOT_APP_OK);
    assert(app_erase_calls == erases_after_install);

    /* 9. Meta erase AND fallback write both fail -> BOOT_RECOVERY_TRAP */
    setup_valid_pending(img_size);
    fail_erase_addr = (int)OTA_META_BASE;
    fail_erase_count = 1;
    fail_flag_value = (int)OTA_FLAG_INSTALLED;
    assert(install_pending_image() == BOOT_RECOVERY_TRAP);

    setup_valid_pending(img_size);
    fail_flag_value = (int)OTA_FLAG_INSTALLING;
    assert(install_pending_image() == BOOT_SAFE_OLD_APP && !app_erase_calls);
    setup_valid_pending(img_size);
    slots[START_SLOT] = 0xffff4444u;
    assert(install_pending_image() == BOOT_RECOVERY_TRAP && !app_erase_calls);

    printf("Bootloader fault-injection tests (11/11 scenarios) passed\n");
    return 0;
}
