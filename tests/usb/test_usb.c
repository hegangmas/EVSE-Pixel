#include <assert.h>
#include <stdio.h>
#include <string.h>

#define USB_MOCK_HW
#include "board.h"

void board_init(void) {}
uint32_t board_ms(void) { return 0; }
bool board_ready(void) { return true; }
void board_led_enable(bool enable) { (void)enable; }

#include "../../firmware/services/usb/usb_cdc.c"

static bool mock_vbus;
static uint8_t mock_addr;
static bool mock_data_ep_enabled;
static bool mock_ep0_stalled;
static uint16_t mock_ep0_tx_len;
static uint8_t mock_ep0_tx_buf[128];

static uint8_t host_rx_stream[USB_RING_SIZE * 2u];
static uint16_t host_rx_len;
static unsigned zlp_count;
static unsigned rx_arm_count;

static void ll_init_hw(void) {
    mock_addr = 0;
    mock_data_ep_enabled = false;
    mock_ep0_stalled = false;
    mock_ep0_tx_len = 0;
}

static bool ll_vbus_active(void) {
    return mock_vbus;
}

static void ll_set_address(uint8_t addr) {
    mock_addr = addr;
}

static void ll_ep0_tx(const uint8_t *data, uint16_t len) {
    mock_ep0_tx_len = len;
    if (data && len) memcpy(mock_ep0_tx_buf, data, len);
}

static void ll_ep0_stall(void) {
    mock_ep0_stalled = true;
}

static void ll_ep_configure_data(bool enable) {
    mock_data_ep_enabled = enable;
}

static void ll_ep1_tx(const uint8_t *data, uint16_t len) {
    if (len == 0u) {
        ++zlp_count;
    } else {
        assert(host_rx_len + len <= sizeof host_rx_stream);
        memcpy(&host_rx_stream[host_rx_len], data, len);
        host_rx_len = (uint16_t)(host_rx_len + len);
    }
}

static bool ll_ep1_rx_armed(void) {
    return u.rx_armed;
}

static void ll_ep1_rx_arm(void) {
    ++rx_arm_count;
}

static void enumerate_device(void) {
    UsbSetup s;
    /* GET_DESCRIPTOR Device */
    s = (UsbSetup){0x80u, 0x06u, 0x0100u, 0u, 18u};
    handle_setup_packet(&s);
    assert(mock_ep0_tx_len == 18u);
    assert(mock_ep0_tx_buf[8] == 0x09u && mock_ep0_tx_buf[9] == 0x12u); /* VID 0x1209 */
    assert(mock_ep0_tx_buf[10] == 0x01u && mock_ep0_tx_buf[11] == 0x00u); /* PID 0x0001 */

    /* GET_DESCRIPTOR Config */
    s = (UsbSetup){0x80u, 0x06u, 0x0200u, 0u, 67u};
    handle_setup_packet(&s);
    assert(mock_ep0_tx_len == 67u);

    /* SET_ADDRESS */
    s = (UsbSetup){0x00u, 0x05u, 7u, 0u, 0u};
    handle_setup_packet(&s);
    assert(mock_addr == 7u);

    /* SET_CONFIGURATION 1 */
    s = (UsbSetup){0x00u, 0x09u, 1u, 0u, 0u};
    handle_setup_packet(&s);
    assert(mock_data_ep_enabled && u.configured && u.rx_armed);
}

static void pump_tx(void) {
    unsigned guard = 0;
    while (tx_used() > 0u || u.tx_in_flight || u.need_zlp) {
        usb_poll();
        if (u.tx_in_flight) on_ep1_in_complete();
        assert(++guard < 100u);
    }
}

static void test_sizes(const uint16_t *sizes, size_t n_sizes) {
    uint8_t tx[256], rx[256];
    for (size_t i = 0; i < n_sizes; ++i) {
        uint16_t sz = sizes[i];
        for (uint16_t k = 0; k < sz; ++k) tx[k] = (uint8_t)(k ^ (sz & 0xFFu));

        /* TX path: usb_write -> ep1_in -> host_rx_stream, mutating tx immediately */
        host_rx_len = 0;
        uint16_t written = usb_write(tx, sz);
        assert(written == sz);
        memset(tx, 0xCC, sz);
        pump_tx();
        assert(host_rx_len == sz);
        for (uint16_t k = 0; k < sz; ++k) {
            assert(host_rx_stream[k] == (uint8_t)(k ^ (sz & 0xFFu)));
        }

        /* RX path: host -> on_ep1_out_data (64B chunks) -> usb_read */
        for (uint16_t k = 0; k < sz; ++k) tx[k] = (uint8_t)(k + sz);
        uint16_t off = 0;
        while (off < sz) {
            uint16_t chunk = (uint16_t)((sz - off) > 64 ? 64 : (sz - off));
            on_ep1_out_data(&tx[off], chunk);
            off = (uint16_t)(off + chunk);
        }
        uint16_t got = usb_read(rx, sz);
        assert(got == sz);
        if (sz > 0u) assert(memcmp(rx, tx, sz) == 0);
        assert(usb_read(rx, sizeof rx) == 0u);
    }
}

int main(void) {
    uint8_t buf[512];
    const uint16_t sizes[] = {0u, 63u, 64u, 65u, 202u};

    usb_init();
    mock_vbus = false;
    usb_poll();
    assert(usb_write((const uint8_t *)"hi", 2u) == 0u);
    assert(usb_read(buf, sizeof buf) == 0u);

    /* Connect VBUS and enumerate */
    mock_vbus = true;
    usb_poll();
    enumerate_device();

    /* 1. 0, 63, 64, 65, 202 byte TX/RX */
    zlp_count = 0;
    test_sizes(sizes, sizeof sizes / sizeof sizes[0]);
    assert(zlp_count >= 1u); /* 64-byte exact transfer triggers ZLP */

    /* 2. Ring wraparound */
    for (unsigned round = 0; round < 5u; ++round) {
        memset(buf, (int)(0x20u + round), 300u);
        assert(usb_write(buf, 300u) == 300u);
        host_rx_len = 0;
        pump_tx();
        assert(host_rx_len == 300u);
        for (unsigned i = 0; i < 300u; ++i) assert(host_rx_stream[i] == (uint8_t)(0x20u + round));

        for (unsigned j = 0; j < 300u; j += 60u) on_ep1_out_data(buf, 60u);
        assert(usb_read(buf, 300u) == 300u);
    }

    /* 3. Partial write when TX ring nearly full */
    static uint8_t big[USB_RING_SIZE];
    unsigned prefill = USB_RING_SIZE - 12u;
    memset(big, 0x5Au, sizeof big);
    assert(usb_write(big, (uint16_t)prefill) == prefill);
    assert(usb_write(big, 64u) == 12u);
    assert(usb_write(big, 1u) == 0u);
    host_rx_len = 0;
    pump_tx();
    assert(host_rx_len == USB_RING_SIZE);

    /* 4. RX endpoint backpressure (< 64B free -> not re-armed until usb_read + usb_poll) */
    unsigned full_chunks = (USB_RING_SIZE - 64u) / 64u;
    for (unsigned k = 0; k < full_chunks; ++k) on_ep1_out_data(buf, 64u); /* 64B free */
    assert(u.rx_armed);
    on_ep1_out_data(buf, 16u); /* 48B free < 64 -> NAK backpressure */
    assert(!u.rx_armed);
    assert(usb_read(buf, 64u) == 64u); /* now 112B free >= 64 */
    unsigned prev_arms = rx_arm_count;
    usb_poll();
    assert(u.rx_armed && rx_arm_count == prev_arms + 1u);
    unsigned remain = USB_RING_SIZE - 112u;
    assert(usb_read(big, (uint16_t)sizeof big) == remain);

    /* 5. Disconnect & reconnect flushes stale buffers */
    assert(usb_write((const uint8_t *)"stale", 5u) == 5u);
    on_ep1_out_data((const uint8_t *)"rxstale", 7u);
    mock_vbus = false;
    usb_poll();
    assert(!u.configured && !mock_data_ep_enabled);
    assert(usb_read(buf, sizeof buf) == 0u);
    assert(usb_write((const uint8_t *)"x", 1u) == 0u);

    mock_vbus = true;
    usb_poll();
    enumerate_device();
    assert(usb_write((const uint8_t *)"ok", 2u) == 2u);
    host_rx_len = 0;
    pump_tx();
    assert(host_rx_len == 2u && memcmp(host_rx_stream, "ok", 2u) == 0);

    /* 6. USB bus reset mid-session resets address, config and buffers */
    assert(usb_write((const uint8_t *)"rst", 3u) == 3u);
    on_usb_reset();
    assert(mock_addr == 0u && !u.configured && usb_read(buf, sizeof buf) == 0u);
    enumerate_device();

    printf("C USB CDC ring/endpoint tests passed\n");
    return 0;
}
