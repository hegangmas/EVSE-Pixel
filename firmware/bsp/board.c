#include "board.h"
#include <stddef.h>
#include "gd32f30x.h"
_Static_assert(HXTAL_VALUE == 25000000u, "RevA crystal");
uint32_t SystemCoreClock = 8000000;
static volatile uint32_t ticks;
static bool ready;

void SysTick_Handler(void) { ++ticks; }
uint32_t board_ms(void) { return ticks; }
bool board_ready(void) { return ready; }
void board_led_enable(bool enable) {
    if (ready && enable) GPIO_BOP(GPIOB) = 1;
    else GPIO_BC(GPIOB) = 1;
}

enum {
    EFFECT_BKP_MAGIC  = 0x5Au,
    ROT_BKP_MAGIC     = 0xA5u,
    ROT_ARMED_BIT     = 4u,
    ROT_FLASH_MAGIC   = 0x524Fu, /* "RO": legacy rotation-only word */
    STATE_FLASH_MAGIC = 0x5250u, /* "RP": (effect << 8) | (rot & 3) */
};

#if defined(__arm__)
#include "../bootloader/fmc.h"
/* Last 2 KiB page inside OTA_META region (0x0803C000..0x0803FFFF).
   OTA metadata only uses page 0 (0x0803C000); page 7 is completely unused. */
#define ROT_FLASH_PAGE   (OTA_META_BASE + OTA_META_SIZE - OTA_PAGE_SIZE)
#define ROT_FLASH_SLOTS  (OTA_PAGE_SIZE / 4u)

static void state_flash_read(uint8_t count, uint8_t *fx_out, uint8_t *rot_out, uint32_t *next_slot_out) {
    const volatile uint32_t *words = (const volatile uint32_t *)ROT_FLASH_PAGE;
    uint8_t fx = 0u;
    uint8_t rot = 0u;
    uint32_t i = 0u;
    for (; i < ROT_FLASH_SLOTS; ++i) {
        uint32_t w = words[i];
        if (w == 0xFFFFFFFFu) break;
        uint32_t tag = w >> 16;
        if (tag == ROT_FLASH_MAGIC && (w & 0xFFFCu) == 0u) {
            rot = (uint8_t)(w & 3u);
        } else if (tag == STATE_FLASH_MAGIC && (w & 0x00FCu) == 0u) {
            uint8_t saved_fx = (uint8_t)((w >> 8) & 0xFFu);
            if (count == 0u || saved_fx < count) fx = saved_fx;
            rot = (uint8_t)(w & 3u);
        }
    }
    if (fx_out) *fx_out = fx;
    if (rot_out) *rot_out = rot;
    if (next_slot_out) *next_slot_out = i;
}

static void state_flash_write(uint8_t fx, uint8_t rot) {
    rot &= 3u;
    uint32_t slot = 0u;
    uint8_t cur_fx = 0u, cur_rot = 0u;
    state_flash_read(0u, &cur_fx, &cur_rot, &slot);
    if (slot > 0u && cur_fx == fx && cur_rot == rot) return; /* already persisted */
    uint32_t saved;
    __asm__ volatile("mrs %0, primask\ncpsid i" : "=r"(saved));
    fmc_unlock();
    if (slot >= ROT_FLASH_SLOTS) {
        if (fmc_erase_page(ROT_FLASH_PAGE)) slot = 0u;
    }
    if (slot < ROT_FLASH_SLOTS) {
        uint32_t word = ((uint32_t)STATE_FLASH_MAGIC << 16) | ((uint32_t)fx << 8) | rot;
        (void)fmc_program_word(ROT_FLASH_PAGE + slot * 4u, word);
    }
    fmc_lock();
    __asm__ volatile("msr primask, %0" : : "r"(saved));
}
#else
static void state_flash_read(uint8_t count, uint8_t *fx_out, uint8_t *rot_out, uint32_t *next_slot_out) {
    (void)count;
    if (fx_out) *fx_out = 0u;
    if (rot_out) *rot_out = 0u;
    if (next_slot_out) *next_slot_out = 0u;
}
static void state_flash_write(uint8_t fx, uint8_t rot) { (void)fx; (void)rot; }
#endif

uint8_t board_boot_effect(uint8_t count) {
    uint8_t id = 0, rot = 0;
    bool armed = false;
    board_boot_state(count, &id, &rot, &armed);
    return id;
}

void board_boot_state(uint8_t count, uint8_t *effect_out, uint8_t *rotation_out, bool *armed_out) {
    uint32_t rst = RCU_RSTSCK;
    RCU_RSTSCK |= RCU_RSTSCK_RSTFC;
    bool ext_reset = (rst & RCU_RSTSCK_EPRSTF) &&
                     !(rst & (RCU_RSTSCK_PORRSTF | RCU_RSTSCK_SWRSTF |
                              RCU_RSTSCK_FWDGTRSTF | RCU_RSTSCK_WWDGTRSTF |
                              RCU_RSTSCK_LPRSTF));
    RCU_APB1EN |= RCU_APB1EN_PMUEN | RCU_APB1EN_BKPIEN;
    PMU_CTL |= PMU_CTL_BKPWEN;

    uint16_t raw_fx = BKP_DATA0;
    uint16_t raw_rot = BKP_DATA1;
    uint8_t flash_fx = 0u, flash_rot = 0u;
    bool bkp_fx_ok = ((raw_fx >> 8) == EFFECT_BKP_MAGIC && count > 0 && (raw_fx & 0xFFu) < count);
    bool bkp_rot_ok = ((raw_rot >> 8) == ROT_BKP_MAGIC);
    if (!bkp_fx_ok || !bkp_rot_ok) {
        /* Cold boot (power loss cleared BKP domain): restore from Flash. */
        state_flash_read(count, &flash_fx, &flash_rot, NULL);
    }

    uint8_t id = bkp_fx_ok ? (uint8_t)(raw_fx & 0xFFu) : flash_fx;
    uint8_t rot = bkp_rot_ok ? (uint8_t)(raw_rot & 3u) : flash_rot;
    bool armed = bkp_rot_ok && ((raw_rot & ROT_ARMED_BIT) != 0u);

    bool state_changed = false;
    bool next_armed = false;
    if (ext_reset && bkp_fx_ok && count > 1) {
        if (armed) {
            /* Double-tap RESET within the startup window: revert effect & rotate +90 deg CW. */
            id = (uint8_t)((id + count - 1u) % count);
            rot = (uint8_t)((rot + 1u) & 3u);
            next_armed = false;
            state_changed = true;
        } else {
            /* Single RESET: advance to next effect & arm the double-tap window. */
            id = (uint8_t)((id + 1u) % count);
            next_armed = true;
            state_changed = true;
        }
    }

    BKP_DATA0 = (uint16_t)((EFFECT_BKP_MAGIC << 8) | id);
    BKP_DATA1 = (uint16_t)((ROT_BKP_MAGIC << 8) | (next_armed ? ROT_ARMED_BIT : 0u) | rot);
    if (state_changed) state_flash_write(id, rot);
    if (effect_out) *effect_out = id;
    if (rotation_out) *rotation_out = rot;
    if (armed_out) *armed_out = next_armed;
}

void board_set_effect(uint8_t id) {
    RCU_APB1EN |= RCU_APB1EN_PMUEN | RCU_APB1EN_BKPIEN;
    PMU_CTL |= PMU_CTL_BKPWEN;
    BKP_DATA0 = (uint16_t)((EFFECT_BKP_MAGIC << 8) | id);
    uint16_t raw_rot = BKP_DATA1;
    uint8_t rot = ((raw_rot >> 8) == ROT_BKP_MAGIC) ? (uint8_t)(raw_rot & 3u) : 0u;
    state_flash_write(id, rot);
}

void board_set_rotation(uint8_t rot) {
    rot &= 3u;
    RCU_APB1EN |= RCU_APB1EN_PMUEN | RCU_APB1EN_BKPIEN;
    PMU_CTL |= PMU_CTL_BKPWEN;
    BKP_DATA1 = (uint16_t)((ROT_BKP_MAGIC << 8) | rot);
    uint16_t raw_fx = BKP_DATA0;
    uint8_t id = ((raw_fx >> 8) == EFFECT_BKP_MAGIC) ? (uint8_t)(raw_fx & 0xFFu) : 0u;
    state_flash_write(id, rot);
}

void board_disarm_rotation(void) {
    RCU_APB1EN |= RCU_APB1EN_PMUEN | RCU_APB1EN_BKPIEN;
    PMU_CTL |= PMU_CTL_BKPWEN;
    uint16_t raw = BKP_DATA1;
    if ((raw >> 8) == ROT_BKP_MAGIC && (raw & ROT_ARMED_BIT)) {
        BKP_DATA1 = (uint16_t)(raw & (uint16_t)~ROT_ARMED_BIT);
    }
}

static bool wait_bits(volatile uint32_t *reg, uint32_t mask, uint32_t value) {
    for (unsigned i=0; i<1000000; ++i)
        if ((*reg & mask)==value) return true;
    return false;
}

#ifndef PIXEL_SYSCLK_MHZ
#define PIXEL_SYSCLK_MHZ 120
#endif
#if PIXEL_SYSCLK_MHZ == 48
#define PIXEL_PLL_MUL   RCU_PLL_MUL12
#define PIXEL_USB_DIV   RCU_CKUSB_CKPLL_DIV1
#define PIXEL_APB1_MHZ  24u
#define PIXEL_I2C_CLKR  20u
#define PIXEL_I2C_RT    8u
#elif PIXEL_SYSCLK_MHZ == 72
#define PIXEL_PLL_MUL   RCU_PLL_MUL18
#define PIXEL_USB_DIV   RCU_CKUSB_CKPLL_DIV1_5
#define PIXEL_APB1_MHZ  36u
#define PIXEL_I2C_CLKR  30u
#define PIXEL_I2C_RT    11u
#elif PIXEL_SYSCLK_MHZ == 96
#define PIXEL_PLL_MUL   RCU_PLL_MUL24
#define PIXEL_USB_DIV   RCU_CKUSB_CKPLL_DIV2
#define PIXEL_APB1_MHZ  48u
#define PIXEL_I2C_CLKR  40u
#define PIXEL_I2C_RT    15u
#elif PIXEL_SYSCLK_MHZ == 120
#define PIXEL_PLL_MUL   RCU_PLL_MUL30
#define PIXEL_USB_DIV   RCU_CKUSB_CKPLL_DIV2_5
#define PIXEL_APB1_MHZ  60u
#define PIXEL_I2C_CLKR  50u
#define PIXEL_I2C_RT    19u
#else
#error "PIXEL_SYSCLK_MHZ must be 48, 72, 96, or 120"
#endif

// Reset entry on IRC8M only. Do not enable USB on a failed clock transition.
static bool start_pll(void) {
    RCU_CTL |= RCU_CTL_HXTALEN;
    if (!wait_bits(&RCU_CTL,RCU_CTL_HXTALSTB,RCU_CTL_HXTALSTB)) return false;
    RCU_APB1EN |= RCU_APB1EN_PMUEN;
    PMU_CTL |= PMU_CTL_LDOVS;
    RCU_CFG0 = RCU_APB1_CKAHB_DIV2 | RCU_PLLSRC_HXTAL_IRC48M |
               PIXEL_PLL_MUL | PIXEL_USB_DIV;
    RCU_CFG1 = RCU_PREDV0SRC_CKPLL1 | RCU_PLL1_MUL8 |
               RCU_PREDV1_DIV5 | RCU_PREDV0_DIV10;
    RCU_CTL |= RCU_CTL_PLL1EN;
    if (!wait_bits(&RCU_CTL,RCU_CTL_PLL1STB,RCU_CTL_PLL1STB)) return false;
    RCU_CTL |= RCU_CTL_PLLEN;
    if (!wait_bits(&RCU_CTL,RCU_CTL_PLLSTB,RCU_CTL_PLLSTB)) return false;
    PMU_CTL |= PMU_CTL_HDEN;
    if (!wait_bits(&PMU_CS,PMU_CS_HDRF,PMU_CS_HDRF)) return false;
    PMU_CTL |= PMU_CTL_HDS;
    if (!wait_bits(&PMU_CS,PMU_CS_HDSRF,PMU_CS_HDSRF)) return false;
    RCU_CFG0 |= RCU_CKSYSSRC_PLL;
    return wait_bits(&RCU_CFG0,RCU_CFG0_SCSS,RCU_SCSS_PLL);
}

static void bus_reset(void) {
    RCU_APB1RST |= RCU_APB1RST_I2C0RST;
    RCU_APB1RST &= ~RCU_APB1RST_I2C0RST;
    I2C_CTL1(I2C0)=PIXEL_APB1_MHZ;
    I2C_CKCFG(I2C0)=I2C_CKCFG_FAST | PIXEL_I2C_CLKR;
    I2C_RT(I2C0)=PIXEL_I2C_RT;
    I2C_SADDR0(I2C0)=1u<<14;
    I2C_CTL0(I2C0)=I2C_CTL0_I2CEN;
}

void board_init(void) {
    ready=false;
    RCU_APB2EN |= RCU_APB2EN_PBEN;
    board_led_enable(false);
    GPIO_CTL0(GPIOB)=(GPIO_CTL0(GPIOB)&~15u)|2u;
    if (!start_pll()) {
        RCU_CFG0 &= ~RCU_CFG0_SCS;
        if (wait_bits(&RCU_CFG0,RCU_CFG0_SCSS,RCU_SCSS_IRC8M)) {
            SystemCoreClock=8000000;
            SysTick_Config(8000);
        }
        return;
    }
    SystemCoreClock=(uint32_t)PIXEL_SYSCLK_MHZ*1000000u;
    if (SysTick_Config((uint32_t)PIXEL_SYSCLK_MHZ*1000u)) return;
    GPIO_CTL0(GPIOB) |= 0xff000000u; // PB6/7 alternate open drain
    RCU_APB1EN |= RCU_APB1EN_I2C0EN;
    ready=true;
    bus_recover();
}

static enum { IDLE, START, ADDRESS, DATA, DRAIN, RESTART, READ_ADDR, RECEIVE, STOP } phase;
// Only invoked when abandoning the previous transfer. Both lines open-drain.
enum { SCL=1u<<6, SDA=1u<<7 };
#ifndef BUS_SENSE
#define BUS_SENSE() GPIO_ISTAT(GPIOB)
#endif
static void settle(void) {
    for (volatile unsigned n=0;n<100;++n) {}
}
static bool scl_high(void) {
    GPIO_BOP(GPIOB)=SCL;
    for (unsigned n=0;n<1000;++n)
        if (BUS_SENSE()&SCL) return true;
    return false;
}
bool bus_recover(void) {
    if (!ready) return false;
    phase=IDLE;
    I2C_CTL0(I2C0)=0;
    GPIO_BOP(GPIOB)=SCL|SDA;
    GPIO_CTL0(GPIOB)=(GPIO_CTL0(GPIOB)&0xffffffu)|0x66000000u;
    settle();
    bool ok=scl_high();
    if (ok && !(BUS_SENSE()&SDA)) {
        for (unsigned n=0;n<9 && ok && !(BUS_SENSE()&SDA);++n) {
            GPIO_BC(GPIOB)=SCL;
            settle();
            ok=scl_high();
            settle();
        }
        if (ok) {
            GPIO_BC(GPIOB)=SCL;
            settle();
            GPIO_BC(GPIOB)=SDA;
            settle();
            ok=scl_high();
            settle();
            GPIO_BOP(GPIOB)=SDA;
            settle();
        }
    }
    ok=ok && (BUS_SENSE()&(SCL|SDA))==(SCL|SDA);
    GPIO_CTL0(GPIOB)|=0xff000000u;
    bus_reset();
    return ok;
}

static uint8_t *destination;
static uint32_t since;
static const uint8_t *bytes;
static uint16_t left;
static uint8_t target;
Result bus_write(uint8_t addr, const uint8_t *p, uint16_t n) {
    if (!ready || addr>127 || !p || !n || n>193) return FAULT;
    if (phase!=IDLE || (I2C_STAT1(I2C0)&I2C_STAT1_I2CBSY)) return BUSY;
    since=board_ms();
    destination=NULL;
    bytes=p;
    left=n;
    target=addr<<1;
    phase=START;
    I2C_CTL0(I2C0)|=I2C_CTL0_START;
    return OK;
}
Result bus_read_reg(uint8_t addr,uint8_t reg,uint8_t *out) {
    static uint8_t index;
    if (!out) return FAULT;
    Result r=bus_write(addr,&index,1);
    if (r==OK) { index=reg; destination=out; }
    return r;
}

Result bus_poll(void) {
    if (!ready) return FAULT;
    if (phase==IDLE) return OK;
    uint32_t s=I2C_STAT0(I2C0);
    if (board_ms()-since>=12 || (s&0xdf00u)) {
        if (I2C_STAT1(I2C0)&I2C_STAT1_MASTER) I2C_CTL0(I2C0)|=I2C_CTL0_STOP;
        bus_reset();
        phase=IDLE;
        return FAULT;
    }
    switch (phase) {
    case START:
        if (s&I2C_STAT0_SBSEND) { I2C_DATA(I2C0)=target; phase=ADDRESS; }
        break;
    case ADDRESS:
        if (s&I2C_STAT0_ADDSEND) { (void)I2C_STAT1(I2C0); phase=DATA; }
        break;
    case DATA:
        if (s&I2C_STAT0_TBE) {
            I2C_DATA(I2C0)=*bytes++;
            if (!--left) phase=DRAIN;
        }
        break;
    case DRAIN:
        if (s&I2C_STAT0_BTC) {
            if (destination) {
                I2C_CTL0(I2C0)|=I2C_CTL0_START;
                phase=RESTART;
            } else { I2C_CTL0(I2C0)|=I2C_CTL0_STOP; phase=STOP; }
        }
        break;
    case RESTART:
        if (s&I2C_STAT0_SBSEND) { I2C_DATA(I2C0)=target|1; phase=READ_ADDR; }
        break;
    case READ_ADDR:
        if (s&I2C_STAT0_ADDSEND) {
#ifdef __arm__
            uint32_t saved=__get_PRIMASK();
            __disable_irq();
#endif
            I2C_CTL0(I2C0)&=~I2C_CTL0_ACKEN;
            (void)I2C_STAT1(I2C0);
            I2C_CTL0(I2C0)|=I2C_CTL0_STOP;
#ifdef __arm__
            __set_PRIMASK(saved);
#endif
            phase=RECEIVE;
        }
        break;
    case RECEIVE:
        if (s&I2C_STAT0_RBNE) { *destination=I2C_DATA(I2C0); phase=STOP; }
        break;
    case STOP:
        if (!(I2C_STAT1(I2C0)&I2C_STAT1_I2CBSY)) { phase=IDLE; return OK; }
        break;
    default: break;
    }
    return BUSY;
}
