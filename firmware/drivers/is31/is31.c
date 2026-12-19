#include "board.h"
#include <string.h>

enum {
    IS31_ADDR7 = 0x50u,
    IS31_REG_CMD = 0xFDu,
    IS31_REG_LOCK = 0xFEu,
    IS31_UNLOCK_KEY = 0xC5u,
    IS31_PAGE_LED = 0x00u,
    IS31_PAGE_PWM = 0x01u,
    IS31_PAGE_FUNC = 0x03u,
    IS31_CONF_SSD = 0x01u
};

typedef enum {
    INIT_IDLE = 0,
    INIT_UNLOCK_PG0,
    INIT_SELECT_PG0,
    INIT_ENABLE_LEDS,
    INIT_UNLOCK_PG1,
    INIT_SELECT_PG1,
    INIT_CLEAR_PWM,
    INIT_UNLOCK_PG3,
    INIT_SELECT_PG3,
    INIT_CONFIG_OFF,
    INIT_GHOST,
    INIT_READY
} InitState;

typedef enum {
    TX_IDLE = 0,
    TX_NOOP_OK,
    TX_UNLOCK_PG1_PRE,
    TX_SELECT_PG1_PRE,
    TX_WRITE_PWM,
    TX_UNLOCK_PG3,
    TX_SELECT_PG3,
    TX_WRITE_GCC,
    TX_UNLOCK_PG1_POST,
    TX_SELECT_PG1_POST
} TxState;

static struct {
    InitState init_state;
    TxState tx_state;
    bool initialized;
    bool bus_pending;
    bool disabled;
    bool output_on;
    uint8_t page;
    uint8_t last_gcc;
    uint8_t target_gcc;
    uint8_t ctrl_buf[25];
    uint8_t pwm_buf[193];
} s;

static bool deghost=true;
static unsigned scan_step;
static bool scanning;
void led_deghost(bool enable) { deghost=enable; }

bool led_recover(void) {
    board_led_enable(false);
    scanning=false;
    memset(&s,0,sizeof s);
    return bus_recover();
}

static void reset_tx(void) {
    s.tx_state = TX_IDLE;
    s.bus_pending = false;
}

void led_disable(void) {
    board_led_enable(false);
    s.disabled = true;
    s.output_on = false;
}

static Result start_write(const uint8_t *buf, uint16_t len) {
    Result r = bus_write(IS31_ADDR7, buf, len);
    if (r == OK) {
        s.bus_pending = true;
    } else if (r == FAULT) {
        led_disable();
    }
    return r;
}

static Result write_cmd2(uint8_t reg, uint8_t val) {
    s.ctrl_buf[0] = reg;
    s.ctrl_buf[1] = val;
    return start_write(s.ctrl_buf, 2u);
}

static Result advance_init(void) {
    switch (s.init_state) {
    case INIT_IDLE:
        board_led_enable(false);
        s.init_state = INIT_UNLOCK_PG0;
        /* fall through */
    case INIT_UNLOCK_PG0:
        return write_cmd2(IS31_REG_LOCK, IS31_UNLOCK_KEY);
    case INIT_SELECT_PG0:
        return write_cmd2(IS31_REG_CMD, IS31_PAGE_LED);
    case INIT_ENABLE_LEDS:
        s.ctrl_buf[0] = 0x00u;
        memset(&s.ctrl_buf[1], 0xFF, 24u);
        return start_write(s.ctrl_buf, 25u);
    case INIT_UNLOCK_PG1:
        return write_cmd2(IS31_REG_LOCK, IS31_UNLOCK_KEY);
    case INIT_SELECT_PG1:
        return write_cmd2(IS31_REG_CMD, IS31_PAGE_PWM);
    case INIT_CLEAR_PWM:
        memset(s.pwm_buf, 0, sizeof s.pwm_buf);
        return start_write(s.pwm_buf, 193u);
    case INIT_UNLOCK_PG3:
        return write_cmd2(IS31_REG_LOCK, IS31_UNLOCK_KEY);
    case INIT_SELECT_PG3:
        return write_cmd2(IS31_REG_CMD, IS31_PAGE_FUNC);
    case INIT_CONFIG_OFF:
        s.ctrl_buf[0] = 0x00u;
        s.ctrl_buf[1] = 0x00u;
        s.ctrl_buf[2] = 0x00u;
        return start_write(s.ctrl_buf, 3u);
    case INIT_GHOST:
        s.ctrl_buf[0]=0x0f;
        s.ctrl_buf[1]=s.ctrl_buf[2]=deghost ? 7 : 0;
        return start_write(s.ctrl_buf,3);
    case INIT_READY:
        return OK;
    }
    return FAULT;
}

Result led_init(void) {
    if (s.init_state == INIT_READY && s.initialized) {
        s.init_state = INIT_IDLE;
        s.initialized = false;
        s.bus_pending = false;
        reset_tx();
    }

    if (s.bus_pending) {
        Result r = bus_poll();
        if (r == BUSY) return BUSY;
        s.bus_pending = false;
        if (r == FAULT) {
            led_disable();
            s.init_state = INIT_IDLE;
            s.initialized = false;
            return FAULT;
        }
        s.init_state = (InitState)(s.init_state + 1);
        if (s.init_state == INIT_READY) {
            s.initialized = true;
            s.page = IS31_PAGE_FUNC;
            s.last_gcc = 0u;
            s.output_on = false;
            return OK;
        }
    }

    Result r = advance_init();
    if (r == FAULT) {
        s.init_state = INIT_IDLE;
        s.initialized = false;
        return FAULT;
    }
    return BUSY;
}

static Result start_tx_step(void) {
    switch (s.tx_state) {
    case TX_UNLOCK_PG1_PRE:
    case TX_UNLOCK_PG1_POST:
    case TX_UNLOCK_PG3:
        return write_cmd2(IS31_REG_LOCK, IS31_UNLOCK_KEY);
    case TX_SELECT_PG1_PRE:
    case TX_SELECT_PG1_POST:
        return write_cmd2(IS31_REG_CMD, IS31_PAGE_PWM);
    case TX_WRITE_PWM:
        return start_write(s.pwm_buf, 193u);
    case TX_SELECT_PG3:
        return write_cmd2(IS31_REG_CMD, IS31_PAGE_FUNC);
    case TX_WRITE_GCC:
        s.ctrl_buf[0] = 0x00u;
        s.ctrl_buf[1] = s.disabled ? 0x00u : IS31_CONF_SSD;
        s.ctrl_buf[2] = s.disabled ? 0x00u : s.target_gcc;
        return start_write(s.ctrl_buf, 3u);
    default:
        return OK;
    }
}

Result led_submit(const uint8_t pwm[192], uint8_t current) {
    if (!s.initialized || !pwm) return FAULT;
    if (s.tx_state != TX_IDLE) return BUSY;

    if (current == 0u) {
        led_disable();
        s.last_gcc = 0u;
        s.tx_state = TX_NOOP_OK;
        return OK;
    }

    s.pwm_buf[0] = 0x00u;
    memcpy(&s.pwm_buf[1], pwm, 192u);
    s.target_gcc = current;
    s.disabled = false;

    s.tx_state = (s.page == IS31_PAGE_PWM) ? TX_WRITE_PWM : TX_UNLOCK_PG1_PRE;
    Result r = start_tx_step();
    if (r != OK) {
        reset_tx();
        return r;
    }
    return OK;
}

Result led_poll(void) {
    if (!s.initialized) return FAULT;
    if (s.tx_state == TX_IDLE) return OK;
    if (s.tx_state == TX_NOOP_OK) {
        s.tx_state = TX_IDLE;
        return OK;
    }

    if (s.bus_pending) {
        Result r = bus_poll();
        if (r == BUSY) return BUSY;
        s.bus_pending = false;
        if (r == FAULT) {
            led_disable();
            reset_tx();
            return FAULT;
        }

        switch (s.tx_state) {
        case TX_UNLOCK_PG1_PRE:
            s.tx_state = TX_SELECT_PG1_PRE;
            break;
        case TX_SELECT_PG1_PRE:
            s.page = IS31_PAGE_PWM;
            s.tx_state = TX_WRITE_PWM;
            break;
        case TX_WRITE_PWM:
            if (s.disabled) {
                reset_tx();
                return OK;
            }
            if (!s.output_on || s.target_gcc != s.last_gcc) {
                s.tx_state = TX_UNLOCK_PG3;
            } else {
                reset_tx();
                return OK;
            }
            break;
        case TX_UNLOCK_PG3:
            s.tx_state = TX_SELECT_PG3;
            break;
        case TX_SELECT_PG3:
            s.page = IS31_PAGE_FUNC;
            s.tx_state = TX_WRITE_GCC;
            break;
        case TX_WRITE_GCC:
            if (!s.disabled) {
                board_led_enable(true);
                s.output_on = true;
                s.last_gcc = s.target_gcc;
            }
            s.tx_state = TX_UNLOCK_PG1_POST;
            break;
        case TX_UNLOCK_PG1_POST:
            s.tx_state = TX_SELECT_PG1_POST;
            break;
        case TX_SELECT_PG1_POST:
            s.page = IS31_PAGE_PWM;
            reset_tx();
            return OK;
        default:
            reset_tx();
            return FAULT;
        }
    }

    Result r = start_tx_step();
    if (r == FAULT) {
        reset_tx();
        return FAULT;
    }
    return BUSY;
}

// Exclusive while the application is OFF. PG0 bitmap order follows PG1 PWM.
Result led_scan(uint32_t now,uint8_t flags[48]) {
    static uint32_t started,triggered;
    static bool pending;
    static const uint8_t commands[][2]={
        {0xfe,0xc5},{0xfd,3},
        // RevA: isolate OSD from deghost bias. Scheduler reinitializes
        // with the user's setting after completion, abort or recovery.
        {0x0f,0},{0x10,0},{0,1},{0,5},
        {0xfe,0xc5},{0xfd,0}
    };
    enum { FIRST_READ=2+sizeof commands/sizeof commands[0],
           OSD_TRIGGER=FIRST_READ-3 };
    if (!scanning) {
        if (!s.initialized || s.tx_state!=TX_IDLE) return FAULT;
        scanning=true;
        started=now;
        scan_step=0;
        pending=false;
        memset(flags,0,48);
    }
    if (now-started>=150) goto fail;
    Result r;
    if (scan_step==0) {
        static uint8_t probe[192];
        memset(probe,255,sizeof probe);
        r=led_submit(probe,1);
        if (r==FAULT) goto fail;
        if (r==OK) scan_step++;
        return BUSY;
    }
    if (scan_step==1) {
        r=led_poll();
        if (r==FAULT) goto fail;
        if (r==BUSY) return BUSY;
        scan_step++;
    }
    if (pending) {
        r=bus_poll();
        if (r==FAULT) goto fail;
        if (r==BUSY) return BUSY;
        pending=false;
        if (scan_step==OSD_TRIGGER) triggered=now;
        scan_step++;
    }
    // Wait at least two complete scan cycles before reading the first bit.
    if (scan_step==OSD_TRIGGER+1 && now-triggered<5) return BUSY;
    if (scan_step<FIRST_READ)
        r=bus_write(IS31_ADDR7,commands[scan_step-2],2);
    else if (scan_step<FIRST_READ+48)
        r=bus_read_reg(IS31_ADDR7,0x18+scan_step-FIRST_READ,&flags[scan_step-FIRST_READ]);
    else {
        led_disable();
        scanning=false;
        return OK;
    }
    if (r==FAULT) goto fail;
    pending=r==OK;
    return BUSY;
fail:
    led_disable();
    scanning=false;
    return FAULT;
}
