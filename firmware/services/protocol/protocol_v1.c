// USB CDC v1 protocol parser and command router.
#include "ports.h"
#include "../ota/ota.h"
#ifdef PIXEL_USB_BENCH
#include "../usb/usb_bench.h"
#endif
#include <string.h>

static uint8_t rx[202], tx[64];
static unsigned used, sent, total;
static uint32_t last;
static bool info_pending;

static uint16_t crc(const uint8_t *p, unsigned n) {
    uint16_t v = 0xffff;
    while (n--) {
        v ^= (uint16_t)*p++ << 8;
        for (unsigned i = 0; i < 8; i++) v = (v << 1) ^ ((v & 0x8000) ? 0x1021 : 0);
    }
    return v;
}

static uint16_t get16(const uint8_t *p) { return p[0] + 256u * p[1]; }

static void discard(unsigned n) {
    used -= n;
    memmove(rx, rx + n, used);
}

static void reply(unsigned count) {
    tx[6] = count;
    tx[7] = 0;
    uint16_t sum = crc(tx + 2, count + 6);
    tx[8 + count] = sum;
    tx[9 + count] = sum >> 8;
    total = count + 10;
    sent = 0;
}

static void execute(unsigned n) {
    const uint8_t *p = rx + 8;
    unsigned count = 0;
    uint8_t err = 0;
    Result r = OK;
    memcpy(tx, rx, 6);
    tx[3] |= 128;
    switch (rx[3]) {
    case 1:
        if (n) err = 2;
        break;
    case 2: {
        if (n) { err = 2; break; }
        AppStats s = app_stats();
        uint32_t values[] = {board_ms(), s.submitted, s.dropped, s.errors};
        memcpy(tx + 8, values, 16);
        count = 16;
        break;
    }
    case 3:
        if (n) { err = 2; break; }
        tx[8] = app_diagnostics(tx + 9);
        count = 49;
        break;
    case 4:
        if (n) err = 2;
        else r = app_scan();
        break;
    case 0x10: {
        Frame f;
        if (n != sizeof f) { err = 2; break; }
        memcpy(&f, p, sizeof f);
        r = app_frame(&f, board_ms());
        break;
    }
    case 0x11:
        if (n != 1 || p[0] > 100) err = 2;
        else r = app_brightness(p[0]);
        break;
    case 0x12:
        if (n != 2 || p[0] > 4 || p[1] > 100) err = 2;
        else r = app_state(p[0], p[1], board_ms());
        break;
    case 0x13:
        if (n != 5 || p[0] < 10 || p[0] > 30 || p[1] > 100 || p[2] > 100 || p[3] > 100 || p[4] > 1)
            err = 2;
        else r = app_calibrate((Calibration){p[0], {p[1], p[2], p[3]}, p[4]});
        break;
#ifdef PIXEL_MULTI_EFFECT
    case 0x14:
        if (n != 1 || p[0] >= effect_count()) err = 2;
        else r = app_select_effect(p[0], board_ms());
        break;
    case 0x15: {
        if (n != 14) { err = 2; break; }
        ChargeV2Input in = {
            .state       = p[0],
            .soc_x10     = get16(p + 1),
            .power_w     = get16(p + 3),
            .rated_w     = get16(p + 5),
            .target_soc  = p[7],
            .fault_level = p[8],
            .fault_code  = get16(p + 9),
            .eta_min     = get16(p + 11),
            .flags       = p[13],
        };
        if (in.state > CV2_FAULT || in.soc_x10 > 1000u ||
            in.target_soc > 100u || in.fault_level > CV2_FAULT_CRITICAL) {
            err = 2;
        } else {
            r = app_charge_state(&in, board_ms());
        }
        break;
    }
    case 0x16:
        if (n != 1 || p[0] > 3) err = 2;
        else r = app_set_rotation(p[0]);
        break;
#endif
    case 0x20:
        err = ota_begin(p, (uint16_t)n, board_ms());
        break;
    case 0x21:
        err = ota_data(p, (uint16_t)n, board_ms());
        break;
    case 0x22:
        if (n) err = 2;
        else err = ota_commit(board_ms());
        break;
    case 0x23:
        if (n) err = 2;
        else ota_abort();
        break;
    case 0x24:
        err = ota_info(p, (uint16_t)n, tx + 8);
        if (!err) { info_pending = true; return; }
        break;
#ifdef PIXEL_USB_BENCH
    case 0x30:
        err = usb_bench_cmd_start(p, (uint16_t)n);
        break;
    case 0x31: {
        if (n) { err = 2; break; }
        uint32_t values[4];
        usb_bench_get_stats(values);
        memcpy(tx + 8, values, sizeof values);
        count = sizeof values;
        break;
    }
#endif
    default:
        err = 1;
    }
    if (r != OK) err = r == BUSY ? 3 : 4;
    if (err) { tx[3] = 255; tx[8] = err; count = 1; }
    reply(count);
}

static void parse(bool expired) {
    while (used && !info_pending && sent == total) {
        if (rx[0] != 'P' || (used > 1 && rx[1] != 'X') || (used > 2 && rx[2] != 1)) {
            discard(1);
            continue;
        }
        if (used < 8) { if (expired) used = 0; return; }
        unsigned n = get16(rx + 6);
        if (n > 192) { discard(1); continue; }
        if (used < n + 10) {
            if (!expired) return;
            discard(1);
            continue;
        }
        if (get16(rx + 8 + n) != crc(rx + 2, n + 6)) { discard(1); continue; }
        execute(n);
        discard(n + 10);
    }
}

void protocol_feed(const uint8_t *src, uint16_t n) {
    if (!n) return;
    uint32_t now = board_ms();
    if (now - last >= 100) parse(true);
    last = now;
    while (n--) {
        if (used == sizeof rx) discard(1);
        rx[used++] = *src++;
        parse(false);
    }
}

void protocol_poll(void) {
    ota_poll(board_ms());
    if (!usb_online()) {
        used = sent = total = 0;
        info_pending = false;
#ifdef PIXEL_USB_BENCH
        usb_bench_on_disconnect();
#endif
        return;
    }
    if (info_pending) {
        if (!ota_info_step(tx + 8)) return;
        info_pending = false;
        reply(12);
    }
    parse(board_ms() - last >= 100);
    if (sent < total) sent += usb_write(tx + sent, total - sent);
#ifdef PIXEL_USB_BENCH
    if (sent == total && total > 0 && usb_bench_activate_pending()) {
        used = 0;
    }
#endif
}
