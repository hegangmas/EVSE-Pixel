#include <assert.h>
#include "gd32f30x.h"
#undef REG32
static volatile uint32_t regs[65536];
#define REG32(addr) regs[((addr)>>2)&65535u]
#include "../../firmware/bsp/board.c"
int main(void) {
    uint8_t p[]={0x44,0x55};
    board_init();
    assert(!board_ready() && reload==8000 && SystemCoreClock==8000000);
    assert(bus_write(1,p,2)==FAULT);
    ready=true;
    I2C_STAT1(I2C0)=2;
    assert(bus_write(1,p,2)==BUSY);
    I2C_STAT1(I2C0)=0;
    ticks=UINT32_MAX-3;
    assert(bus_write(1,p,2)==OK && bus_write(1,p,1)==BUSY);
    ticks+=12;
    assert(bus_poll()==FAULT);
    assert(bus_write(1,p,2)==OK);
    I2C_STAT0(I2C0)=I2C_STAT0_AERR;
    assert(bus_poll()==FAULT);
    assert(bus_write(0x50,p,2)==OK);
    I2C_STAT0(I2C0)=1;
    assert(bus_poll()==BUSY && I2C_DATA(I2C0)==0xa0);
    I2C_STAT0(I2C0)=2;
    assert(bus_poll()==BUSY);
    I2C_STAT0(I2C0)=128;
    assert(bus_poll()==BUSY && I2C_DATA(I2C0)==0x44);
    assert(bus_poll()==BUSY && I2C_DATA(I2C0)==0x55);
    I2C_STAT0(I2C0)=4;
    assert(bus_poll()==BUSY && bus_poll()==OK);
}
