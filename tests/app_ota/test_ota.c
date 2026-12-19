#include <assert.h>
#include <stdio.h>
#include <string.h>

#ifndef OTA_MOCK_HW
#define OTA_MOCK_HW
#endif
#include "ota.h"
#include "ports.h"
#include "flash_layout.h"

static uint8_t stage_mem[OTA_STAGE_SIZE];
static OtaMeta saved_meta;
static bool meta_written;
static bool rebooted;
static unsigned progress_frames;
static unsigned erase_calls;
static uint8_t last_bright;

Result app_brightness(uint8_t percent) { last_bright = percent; return OK; }
Result app_frame(const Frame *src, uint32_t now) { (void)src; (void)now; ++progress_frames; return OK; }

bool ota_stage_erase_page(uint32_t addr) {
    assert(addr >= OTA_STAGE_BASE && addr < OTA_STAGE_BASE + OTA_STAGE_SIZE);
    assert((addr & (OTA_PAGE_SIZE - 1u)) == 0u);
    memset(stage_mem + (addr - OTA_STAGE_BASE), 0xFF, OTA_PAGE_SIZE);
    ++erase_calls;
    return true;
}

bool ota_stage_write(uint32_t addr, const uint8_t *src, uint32_t len) {
    uint32_t off = addr - OTA_STAGE_BASE;
    assert(off + len <= OTA_STAGE_SIZE);
    memcpy(stage_mem + off, src, len);
    return true;
}

bool ota_meta_write(const OtaMeta *meta) {
    saved_meta = *meta;
    meta_written = true;
    return true;
}

uint32_t ota_stage_crc(uint32_t size) {
    return ota_crc32(stage_mem, size);
}

const uint8_t *ota_app_ptr(void) {
    return stage_mem;
}

bool ota_stage_vec_ok(uint32_t size) {
    uint32_t sp, pc;
    memcpy(&sp, stage_mem, 4);
    memcpy(&pc, stage_mem + 4, 4);
    return ota_vector_valid(sp, pc, size);
}

void ota_hw_reset(void) {
    rebooted = true;
}

static void put_u32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
}

int main(void) {
    uint8_t query[4], result[12];
    put_u32(query, 1025);
    assert(ota_info(query,4,result)==0);
    assert(!ota_info_step(result));
    put_u32(query, 257);
    assert(ota_info(query,4,result)==0);
    for (unsigned i=0; i<32; ++i) assert(!ota_info_step(result));
    assert(ota_info_step(result));
    put_u32(query, ota_crc32(stage_mem,257));
    assert(!memcmp(result+8,query,4));
    assert(ota_info(NULL,0,result)==0 && ota_info_step(result));
    assert(!memcmp(result+8,"\0\0\0\0",4));
    uint8_t fake_img[3000];
    memset(fake_img, 0x5A, sizeof fake_img);
    put_u32(fake_img, 0x20018000u);      /* valid SP */
    put_u32(fake_img + 4, 0x08004101u);  /* valid Thumb reset PC in App */
    uint32_t crc = ota_crc32(fake_img, sizeof fake_img);

    ota_init();
    uint8_t beg[8];
    put_u32(beg, sizeof fake_img);
    put_u32(beg + 4, crc);
    assert(ota_begin(beg, 8, 100) == 0);
    assert(ota_active() && progress_frames == 1 && last_bright == 60);

    uint8_t pkt[184];
    for (uint32_t off = 0; off < sizeof fake_img; off += 180) {
        uint32_t chunk = sizeof fake_img - off;
        if (chunk > 180) chunk = 180;
        put_u32(pkt, off);
        memcpy(pkt + 4, fake_img + off, chunk);
        assert(ota_data(pkt, (uint16_t)(4 + chunk), 110 + off) == 0);
    }
    assert(erase_calls == 2); /* 3000 bytes spans 2x 2048B pages */
    assert(ota_commit(500) == 0);
    assert(meta_written && saved_meta.magic == OTA_META_MAGIC && saved_meta.flags == OTA_FLAG_PENDING);
    assert(saved_meta.header_crc32 == ota_meta_header_crc(&saved_meta));
    ota_poll(600);
    assert(!rebooted);
    ota_poll(650);
    assert(rebooted);

    /* Reject bad CRC */
    ota_init();
    meta_written = false;
    put_u32(beg + 4, crc ^ 1u);
    assert(ota_begin(beg, 8, 0) == 0);
    for (uint32_t off = 0; off < sizeof fake_img; off += 180) {
        uint32_t chunk = sizeof fake_img - off;
        if (chunk > 180) chunk = 180;
        put_u32(pkt, off);
        memcpy(pkt + 4, fake_img + off, chunk);
        assert(ota_data(pkt, (uint16_t)(4 + chunk), 1) == 0);
    }
    assert(ota_commit(2) == 2 && !meta_written && !ota_active());

    printf("OTA protocol, CRC32, vector guard and progress bar tests passed\n");
    return 0;
}
