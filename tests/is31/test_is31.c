#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "board.h"

typedef struct {
    uint8_t addr7;
    uint16_t len;
    uint8_t data[193];
} TxRecord;

static TxRecord tx_log[64];
static unsigned tx_count;
static bool sdb_enabled = true;
static bool sdb_history[64];
static unsigned sdb_count;

static const uint8_t *active_buf;
static uint16_t active_len;
static bool bus_busy;
static int bus_poll_busy_ticks;
static int bus_write_busy_once;
static Result inject_poll_fault = OK;
static Result inject_write_fault = OK;

void board_init(void) {}
uint32_t board_ms(void) { return 0; }
bool board_ready(void) { return true; }
void board_led_enable(bool enable) {
    sdb_enabled = enable;
    if (sdb_count < 64) sdb_history[sdb_count++] = enable;
}

Result bus_write(uint8_t addr7, const uint8_t *data, uint16_t n) {
    if (inject_write_fault != OK) return inject_write_fault;
    if (bus_write_busy_once > 0) {
        --bus_write_busy_once;
        return BUSY;
    }
    if (bus_busy) return BUSY;
    assert(addr7 == 0x50u);
    assert(data != NULL && n >= 1u && n <= 193u);
    active_buf = data;
    active_len = n;
    bus_busy = true;
    return OK;
}

Result bus_poll(void) {
    if (!bus_busy) return OK;
    if (inject_poll_fault != OK) {
        bus_busy = false;
        active_buf = NULL;
        Result r = inject_poll_fault;
        inject_poll_fault = OK;
        return r;
    }
    if (bus_poll_busy_ticks > 0) {
        --bus_poll_busy_ticks;
        return BUSY;
    }
    assert(tx_count < 64u);
    tx_log[tx_count].addr7 = 0x50u;
    tx_log[tx_count].len = active_len;
    memcpy(tx_log[tx_count].data, active_buf, active_len);
    ++tx_count;
    bus_busy = false;
    active_buf = NULL;
    return OK;
}

static void reset_mock(void) {
    tx_count = 0;
    sdb_enabled = true;
    sdb_count = 0;
    active_buf = NULL;
    active_len = 0;
    bus_busy = false;
    bus_poll_busy_ticks = 0;
    bus_write_busy_once = 0;
    inject_poll_fault = OK;
    inject_write_fault = OK;
}

static void run_init_to_ok(void) {
    Result r;
    unsigned guard = 0;
    do {
        r = led_init();
        assert(++guard < 200u);
    } while (r == BUSY);
    assert(r == OK);
}

bool bus_recover(void) { bus_busy=false; return true; }
static unsigned reads;
Result bus_read_reg(uint8_t addr,uint8_t reg,uint8_t *out) {
    assert(addr==0x50 && reg==0x18+reads);
    *out=reads++;
    return OK;
}
int main(void) {
    uint8_t pwm[192];

    /* 1. Uninitialized guard */
    memset(pwm, 0x11, sizeof pwm);
    assert(led_submit(pwm, 0x20u) == FAULT);
    assert(led_poll() == FAULT);

    /* 2. Init sequence with BUSY retries */
    reset_mock();
    bus_poll_busy_ticks = 2;
    bus_write_busy_once = 1;
    run_init_to_ok();
    assert(!sdb_enabled);
    assert(tx_count == 10u && tx_log[9].data[0]==15 && tx_log[9].data[1]==7 && tx_log[9].data[2]==7);
    /* Unlock + PG0 + 24 LED enable bytes */
    assert(tx_log[0].len == 2u && tx_log[0].data[0] == 0xFEu && tx_log[0].data[1] == 0xC5u);
    assert(tx_log[1].len == 2u && tx_log[1].data[0] == 0xFDu && tx_log[1].data[1] == 0x00u);
    assert(tx_log[2].len == 25u && tx_log[2].data[0] == 0x00u);
    for (unsigned i = 1; i < 25u; ++i) assert(tx_log[2].data[i] == 0xFFu);
    /* Unlock + PG1 + 192 zero PWM bytes (0..191) */
    assert(tx_log[3].len == 2u && tx_log[3].data[0] == 0xFEu && tx_log[3].data[1] == 0xC5u);
    assert(tx_log[4].len == 2u && tx_log[4].data[0] == 0xFDu && tx_log[4].data[1] == 0x01u);
    assert(tx_log[5].len == 193u && tx_log[5].data[0] == 0x00u);
    for (unsigned i = 1; i < 193u; ++i) assert(tx_log[5].data[i] == 0x00u);
    /* Unlock + PG3 + SSD=0, GCC=0 */
    assert(tx_log[6].len == 2u && tx_log[6].data[0] == 0xFEu && tx_log[6].data[1] == 0xC5u);
    assert(tx_log[7].len == 2u && tx_log[7].data[0] == 0xFDu && tx_log[7].data[1] == 0x03u);
    assert(tx_log[8].len == 3u && tx_log[8].data[0] == 0x00u && tx_log[8].data[1] == 0x00u && tx_log[8].data[2] == 0x00u);

    /* 3. Init NACK/timeout fault and recovery */
    reset_mock();
    assert(led_init() == BUSY);
    inject_poll_fault = FAULT;
    assert(led_init() == FAULT);
    assert(!sdb_enabled);
    run_init_to_ok();

    /* 4. Zero GCC keeps output disabled */
    tx_count = 0;
    assert(led_submit(pwm, 0u) == OK);
    assert(!sdb_enabled);
    assert(led_poll() == OK);
    assert(tx_count == 0u);

    /* 5. First non-zero frame loads PG1 PWM (0..191) BEFORE SSD=1/GCC & SDB=1 */
    for (unsigned i = 0; i < 192u; ++i) pwm[i] = (uint8_t)(i + 1u);
    pwm[0] = 0xAAu;
    pwm[191] = 0x55u;
    tx_count = 0;
    assert(led_submit(pwm, 0x20u) == OK);
    assert(!sdb_enabled);
    while (led_poll() == BUSY) {}
    assert(sdb_enabled);
    assert(tx_count == 8u);
    /* PG1 select + 193-byte PWM write */
    assert(tx_log[0].data[0] == 0xFEu && tx_log[1].data[1] == 0x01u);
    assert(tx_log[2].len == 193u && tx_log[2].data[0] == 0x00u);
    assert(tx_log[2].data[1] == 0xAAu && tx_log[2].data[192] == 0x55u);
    /* PG3 select + SSD=1, GCC=0x20 */
    assert(tx_log[3].data[0] == 0xFEu && tx_log[4].data[1] == 0x03u);
    assert(tx_log[5].len == 3u && tx_log[5].data[0] == 0x00u && tx_log[5].data[1] == 0x01u && tx_log[5].data[2] == 0x20u);
    /* Back to PG1 */
    assert(tx_log[6].data[0] == 0xFEu && tx_log[7].data[1] == 0x01u);

    /* 6. Steady-state frame with same GCC uses single 193-byte PG1 write */
    tx_count = 0;
    pwm[0] = 0x12u;
    pwm[191] = 0x34u;
    assert(led_submit(pwm, 0x20u) == OK);
    assert(led_submit(pwm, 0x20u) == BUSY);
    while (led_poll() == BUSY) {}
    assert(tx_count == 1u);
    assert(tx_log[0].len == 193u && tx_log[0].data[1] == 0x12u && tx_log[0].data[192] == 0x34u);

    /* 7. Disable mid-flight: idempotent, immediate SDB=0, poll reclaims, no auto re-enable */
    tx_count = 0;
    bus_poll_busy_ticks = 2;
    assert(led_submit(pwm, 0x10u) == OK);
    led_disable();
    led_disable();
    assert(!sdb_enabled);
    assert(led_poll() == BUSY);
    assert(led_poll() == BUSY);
    assert(led_poll() == OK);
    assert(!sdb_enabled);

    /* 8. Recovery after disable loads full frame before SDB=1 */
    tx_count = 0;
    pwm[0] = 0x77u;
    pwm[191] = 0x88u;
    assert(led_submit(pwm, 0x18u) == OK);
    assert(!sdb_enabled);
    while (led_poll() == BUSY) {}
    assert(sdb_enabled);
    assert(tx_log[0].len == 193u && tx_log[0].data[1] == 0x77u && tx_log[0].data[192] == 0x88u);
    assert(tx_log[3].len == 3u && tx_log[3].data[1] == 0x01u && tx_log[3].data[2] == 0x18u);

    /* 9. Bus BUSY on submit does not take ownership */
    bus_write_busy_once = 1;
    assert(led_submit(pwm, 0x18u) == BUSY);
    assert(led_submit(pwm, 0x18u) == OK);
    while (led_poll() == BUSY) {}

    /* 10. Bus FAULT during poll disables LEDs and releases ownership */
    assert(led_submit(pwm, 0x18u) == OK);
    inject_poll_fault = FAULT;
    assert(led_poll() == FAULT);
    assert(!sdb_enabled);
    assert(led_submit(pwm, 0x18u) == OK);
    while (led_poll() == BUSY) {}
    assert(sdb_enabled);

    led_disable();
    tx_count=0;
    uint8_t flags[48];
    Result result=BUSY;
    for (unsigned i=0;i<200 && result==BUSY;++i) result=led_scan(i,flags);
    assert(result==OK && reads==48 && flags[47]==47 && !sdb_enabled);
    assert(tx_count>=8);
    const TxRecord *osd=&tx_log[tx_count-8];
    assert(osd[1].data[1]==3);
    assert(osd[2].data[0]==15 && osd[2].data[1]==0);
    assert(osd[3].data[0]==16 && osd[3].data[1]==0);
    assert(osd[5].data[0]==0 && osd[5].data[1]==5);
    assert(led_recover());
    tx_count=0;
    run_init_to_ok();
    assert(tx_log[9].data[1]==7 && tx_log[9].data[2]==7);
    assert(led_recover());
    tx_count=0;
    led_deghost(false);
    run_init_to_ok();
    assert(tx_log[9].data[1]==0 && tx_log[9].data[2]==0);
    assert(led_scan(300,flags)==BUSY);
    assert(led_scan(450,flags)==FAULT && !sdb_enabled);
    printf("B IS31FL3733 driver tests passed\n");
    return 0;
}
