#include "usb_bench.h"
#include "ports.h"
#include <string.h>

static struct {
    uint8_t mode;
    uint8_t pending_mode;
    uint8_t flags;
    uint32_t duration_ms;
    uint32_t start_ms;
    uint32_t last_mode;
    uint32_t last_elapsed_ms;
    uint32_t last_rx;
    uint32_t last_tx;
    uint32_t rx_bytes;
    uint32_t tx_bytes;
    uint8_t buf[2048];
} usb_bench;

static void usb_bench_finish(uint32_t now) {
    usb_bench.last_mode = usb_bench.mode;
    usb_bench.last_elapsed_ms = now - usb_bench.start_ms;
    usb_bench.last_rx = usb_bench.rx_bytes;
    usb_bench.last_tx = usb_bench.tx_bytes;
    usb_bench.mode = 0;
    usb_bench.pending_mode = 0;
}

uint8_t usb_bench_cmd_start(const uint8_t *p, uint16_t n) {
    /* Payload: u8 mode (0=stop,1=sink,2=source,3=echo), u8 flags (bit0=keep sched), u16 rsv, u32 duration_ms */
    if (n != 8u) return 2u;
    uint8_t mode = p[0];
    uint8_t flags = p[1];
    uint32_t dur = (uint32_t)p[4] | ((uint32_t)p[5] << 8) | ((uint32_t)p[6] << 16) | ((uint32_t)p[7] << 24);
    if (mode == 0u) {
        usb_bench.mode = 0;
        usb_bench.pending_mode = 0;
        return 0u;
    }
    if (mode > 3u || dur < 100u || dur > 10000u) return 2u;
    usb_bench.pending_mode = mode;
    usb_bench.flags = flags;
    usb_bench.duration_ms = dur;
    usb_bench.rx_bytes = 0;
    usb_bench.tx_bytes = 0;
    if (mode == 2u) {
        for (unsigned i = 0; i < sizeof usb_bench.buf; ++i) usb_bench.buf[i] = (uint8_t)(i & 0xFFu);
    }
    return 0u;
}

void usb_bench_get_stats(uint32_t out[4]) {
    out[0] = usb_bench.last_mode;
    out[1] = usb_bench.last_elapsed_ms;
    out[2] = usb_bench.last_rx;
    out[3] = usb_bench.last_tx;
}

bool usb_bench_activate_pending(void) {
    if (!usb_bench.pending_mode) return false;
    usb_bench.mode = usb_bench.pending_mode;
    usb_bench.pending_mode = 0;
    usb_bench.start_ms = board_ms();
    return true;
}

void usb_bench_on_disconnect(void) {
    if (usb_bench.mode) usb_bench_finish(board_ms());
    usb_bench.pending_mode = 0;
}

bool usb_bench_active(void) {
    return usb_bench.mode != 0u;
}

bool usb_bench_skip_sched(void) {
    return usb_bench.mode != 0u && (usb_bench.flags & 1u) == 0u;
}

void usb_bench_poll(void) {
    usb_poll();
    if (!usb_online()) {
        usb_bench_on_disconnect();
        return;
    }
    uint32_t now = board_ms();
    if (usb_bench.mode == 1u) {
        /* Sink: drain RX ring in 2048B chunks without parsing/CRC. */
        uint16_t n = usb_read(usb_bench.buf, sizeof usb_bench.buf);
        usb_bench.rx_bytes += n;
    } else if (usb_bench.mode == 2u) {
        /* Source: push 2048B chunks continuously into TX ring. */
        uint16_t n = usb_write(usb_bench.buf, sizeof usb_bench.buf);
        usb_bench.tx_bytes += n;
        usb_poll();
    } else if (usb_bench.mode == 3u) {
        /* Raw Echo: bypass protocol parser, copy RX -> TX directly. */
        uint16_t n = usb_read(usb_bench.buf, sizeof usb_bench.buf);
        if (n) {
            usb_bench.rx_bytes += n;
            uint16_t off = 0;
            while (off < n && usb_online()) {
                uint16_t w = usb_write(usb_bench.buf + off, (uint16_t)(n - off));
                off += w;
                usb_bench.tx_bytes += w;
                usb_poll();
                if ((uint32_t)(board_ms() - usb_bench.start_ms) >= usb_bench.duration_ms) break;
            }
        }
    }
    if (usb_bench.mode && (uint32_t)(now - usb_bench.start_ms) >= usb_bench.duration_ms) {
        usb_bench_finish(now);
    }
}
