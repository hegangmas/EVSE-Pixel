#include "ota.h"
#include "ports.h"
#include "flash_layout.h"
#include <string.h>

typedef struct {
    uint32_t magic;
    uint32_t board_id;
    uint32_t app_base;
    uint32_t min_size;
} OtaCapTag;

/* Embedded only in OTA-capable RevA apps (absent from pixel.bin and truncated images). */
#if defined(__ELF__)
__attribute__((used, section(".rodata.ota_tag")))
#else
__attribute__((used))
#endif
const OtaCapTag ota_cap_tag = {
    OTA_CAP_MAGIC,
    OTA_CAP_BOARD_REVA,
    OTA_APP_BASE,
    0x00001000u
};

#if defined(__arm__) && !defined(OTA_MOCK_HW)
#include "../bootloader/fmc.h"
#define SCB_AIRCR (*(volatile uint32_t *)0xE000ED0Cu)
static void ota_hw_reset(void) {
    __asm__ volatile("dsb");
    SCB_AIRCR = 0x05FA0004u; /* VECTKEY | SYSRESETREQ */
    for (;;) __asm__ volatile("nop");
}
static uint32_t ota_hw_lock(void) {
    uint32_t saved;
    __asm__ volatile("mrs %0, primask\ncpsid i" : "=r"(saved));
    return saved;
}
static void ota_hw_unlock(uint32_t saved) {
    __asm__ volatile("msr primask, %0" : : "r"(saved));
}
static bool ota_stage_erase_page(uint32_t addr) {
    uint32_t s = ota_hw_lock();
    fmc_unlock();
    bool ok = fmc_erase_page(addr);
    fmc_lock();
    ota_hw_unlock(s);
    return ok;
}
static bool ota_stage_write(uint32_t addr, const uint8_t *src, uint32_t len) {
    uint32_t s = ota_hw_lock();
    fmc_unlock();
    bool ok = fmc_program_bytes(addr, src, len);
    fmc_lock();
    ota_hw_unlock(s);
    return ok;
}
static bool ota_meta_write(const OtaMeta *meta) {
    uint32_t s = ota_hw_lock();
    fmc_unlock();
    bool ok = fmc_erase_page(OTA_META_BASE)
           && fmc_program_bytes(OTA_META_BASE, (const uint8_t *)meta, sizeof(*meta));
    fmc_lock();
    ota_hw_unlock(s);
    return ok;
}
static uint32_t ota_stage_crc(uint32_t size) {
    return ota_crc32((const uint8_t *)OTA_STAGE_BASE, size);
}
static const uint8_t *ota_app_ptr(void) {
    return (const uint8_t *)OTA_APP_BASE;
}
static bool ota_stage_vec_ok(uint32_t size) {
    uint32_t sp = *(const uint32_t *)OTA_STAGE_BASE;
    uint32_t pc = *(const uint32_t *)(OTA_STAGE_BASE + 4u);
    return ota_vector_valid(sp, pc, size);
}
#else
/* Host mock hooks (defined in tests/app_ota/test_ota.c) */
bool ota_stage_erase_page(uint32_t addr);
bool ota_stage_write(uint32_t addr, const uint8_t *src, uint32_t len);
bool ota_meta_write(const OtaMeta *meta);
uint32_t ota_stage_crc(uint32_t size);
const uint8_t *ota_app_ptr(void);
bool ota_stage_vec_ok(uint32_t size);
void ota_hw_reset(void);
#endif

static struct {
    bool active;
    bool reboot_pending;
    uint32_t reboot_at;
    uint32_t total_size;
    uint32_t expected_crc;
    uint32_t offset;
    uint32_t erased_end;
} ota;

static uint32_t get_u32(const uint8_t *p) {
    return (uint32_t)p[0]
         | ((uint32_t)p[1] << 8)
         | ((uint32_t)p[2] << 16)
         | ((uint32_t)p[3] << 24);
}

static void draw_progress(uint32_t done, uint32_t total, bool complete, uint32_t now_ms) {
    Frame f;
    memset(&f, 0, sizeof f);
    uint32_t lit_q8 = total ? (uint32_t)(((uint64_t)done * 64u * 256u) / total) : 0u;
    if (complete) lit_q8 = 64u * 256u;

    for (unsigned i = 0; i < 64u; ++i) {
        unsigned y = i / 8u;
        unsigned x = i % 8u;
        unsigned base = i * 256u;
        if (complete) {
            /* Bright emerald-mint completion flash */
            f.rgb[y][x][0] = 60u;
            f.rgb[y][x][1] = 255u;
            f.rgb[y][x][2] = 140u;
        } else if (lit_q8 >= base + 256u) {
            /* Completed pixel: crisp cyan-emerald */
            f.rgb[y][x][0] = 10u;
            f.rgb[y][x][1] = 220u;
            f.rgb[y][x][2] = 90u;
        } else if (lit_q8 > base) {
            /* Leading sub-pixel tip: cool white-green */
            unsigned e = lit_q8 - base;
            f.rgb[y][x][0] = (uint8_t)((180u * e) >> 8);
            f.rgb[y][x][1] = (uint8_t)((255u * e) >> 8);
            f.rgb[y][x][2] = (uint8_t)((200u * e) >> 8);
        } else {
            /* Unfilled dim guide */
            f.rgb[y][x][0] = 0u;
            f.rgb[y][x][1] = 6u;
            f.rgb[y][x][2] = 4u;
        }
    }
    (void)app_brightness(60u);
    (void)app_frame(&f, now_ms);
}

void ota_init(void) {
    memset(&ota, 0, sizeof ota);
}

bool ota_active(void) {
    return ota.active || ota.reboot_pending;
}

void ota_abort(void) {
    ota.active = false;
    ota.reboot_pending = false;
    ota.total_size = 0u;
    ota.offset = 0u;
    ota.erased_end = 0u;
}

uint8_t ota_begin(const uint8_t *payload, uint16_t len, uint32_t now_ms) {
    if (ota.reboot_pending) return 3u;
    if (!payload || len != 8u) return 2u;
    uint32_t total = get_u32(payload);
    uint32_t crc = get_u32(payload + 4u);
    if (total < 0x100u || total > OTA_APP_SIZE) return 2u;

    ota.active = true;
    ota.total_size = total;
    ota.expected_crc = crc;
    ota.offset = 0u;
    ota.erased_end = OTA_STAGE_BASE;
    draw_progress(0u, total, false, now_ms);
    return 0u;
}

uint8_t ota_data(const uint8_t *payload, uint16_t len, uint32_t now_ms) {
    if (!ota.active || ota.reboot_pending) return 3u;
    if (!payload || len < 5u || len > 192u) return 2u;
    uint32_t off = get_u32(payload);
    uint32_t chunk = (uint32_t)len - 4u;
    if (off != ota.offset || off + chunk > ota.total_size) return 2u;

    uint32_t dst = OTA_STAGE_BASE + off;
    uint32_t end = dst + chunk;
    while (ota.erased_end < end) {
        if (!ota_stage_erase_page(ota.erased_end)) {
            ota_abort();
            return 4u;
        }
        ota.erased_end += OTA_PAGE_SIZE;
    }

    if (!ota_stage_write(dst, payload + 4u, chunk)) {
        ota_abort();
        return 4u;
    }

    ota.offset += chunk;
    draw_progress(ota.offset, ota.total_size, false, now_ms);
    return 0u;
}

uint8_t ota_commit(uint32_t now_ms) {
    if (!ota.active || ota.reboot_pending) return 3u;
    if (ota.offset != ota.total_size) return 2u;
    if (ota_stage_crc(ota.total_size) != ota.expected_crc) {
        ota_abort();
        return 2u;
    }
    if (!ota_stage_vec_ok(ota.total_size)) {
        ota_abort();
        return 2u;
    }

    OtaMeta meta;
    meta.magic = OTA_META_MAGIC;
    meta.flags = OTA_FLAG_PENDING;
    meta.image_size = ota.total_size;
    meta.image_crc32 = ota.expected_crc;
    meta.header_crc32 = ota_meta_header_crc(&meta);
    if (!ota_meta_write(&meta)) {
        ota_abort();
        return 4u;
    }

    ota.active = false;
    ota.reboot_pending = true;
    ota.reboot_at = now_ms;
    draw_progress(ota.total_size, ota.total_size, true, now_ms);
    return 0u;
}

void ota_poll(uint32_t now_ms) {
    if (ota.reboot_pending && (now_ms - ota.reboot_at) >= 150u) {
        ota_hw_reset();
    }
}

static void put_u32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
}

static uint32_t info_size, info_off, info_crc;

uint8_t ota_info(const uint8_t *payload, uint16_t len, uint8_t out[12]) {
    info_off = info_size = 0u;
    info_crc = 0xffffffffu;
    if (len == 4u && payload) {
        uint32_t size = get_u32(payload);
        if (size < 0x100u || size > OTA_APP_SIZE) return 2u;
        info_size = size;
    } else if (len != 0u) {
        return 2u;
    }
    put_u32(out, OTA_APP_BASE);
    put_u32(out + 4u, OTA_APP_SIZE);
    return 0u;
}

// Bound each work slice so the LED bus is serviced between CRC updates.
bool ota_info_step(uint8_t out[12]) {
    uint32_t n = info_size - info_off;
    if (n > 8u) n = 8u; // I2C polling drains one byte per loop.
    if (n) {
        info_crc = ota_crc32_update(info_crc, ota_app_ptr() + info_off, n);
        info_off += n;
    }
    if (info_off != info_size) return false;
    put_u32(out + 8u, ~info_crc);
    return true;
}
