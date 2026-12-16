#include <stdint.h>
#include <stdio.h>
#include <assert.h>
#include "board.h"
#define USB_REGISTER_TEST
static bool ready=true, stuck;
bool board_ready(void) { return ready; }
static uint32_t regs[16384],uid[]={0x12345678,0x9abcdef0,0xabc};
#define USB_UID(i) uid[i]
static uint32_t *reg(unsigned off) {
    if (off==0x10 && !stuck) regs[4]=0; // peripheral auto-clears flush request
    return &regs[off/4];
}
#define REG32(x) (*reg(x))
static unsigned masked,entries;
static uint32_t lock_usb(void) { unsigned old=masked; masked=1; entries++; return old; }
static void unlock_usb(uint32_t saved) { masked=saved; }
#define USBFS_BASE 0
#define BIT(x) (1u<<(x))
#define RCU_APB2EN regs[9000]
#define GPIO_CTL1(x) regs[9001]
#define RCU_AHBEN regs[9002]
#define RCU_AHBRST regs[9003]
#define RCU_APB2EN_PAEN 1
#define RCU_AHBEN_USBFSEN 1
#define RCU_AHBRST_USBFSRST 1
static volatile unsigned power=1;
#define GPIO_ISTAT(x) power
#define GPIO_ISTAT_ISTAT9 1
#define NVIC_EnableIRQ(x) ((void)0)
#include "../../firmware/services/usb/usb_cdc.c"

static void complete_in(void) {
    USB_DIEPLEN(0)=USB_DIEPCTL(0)=0;
    USB_GINTF=BIT(18);
    USB_DAEPINT=1;
    USB_DIEPINTF(0)=1;
    USBFS_IRQHandler();
}
static void receive(unsigned n) {
    USB_GRSTATP=(2u<<17)|(n<<4)|1u;
    USB_GINTF=BIT(4)|BIT(19);
    USB_DAEPINT=BIT(17);
    USB_DOEPINTF(1)=1;
    USB_DOEPCTL(1)=0;
    USBFS_IRQHandler();
}
int main(void) {
    regs[0]=BIT(19);
    ready=false;
    usb_init();
    assert(!usb_ready());
    ready=true;
    stuck=true;
    usb_init();
    assert(!usb_ready() && !USB_GINTEN && (USB_DCTL & BIT(1)));
    stuck=false;
    usb_init();
    assert(usb_ready() && cfg_desc[8]*2==USB_MAX_MA);
    assert(str_ser[0]==50 && str_ser[2]=='1' && str_ser[48]=='C');
    uid[2]++;
    usb_init();
    assert(str_ser[48]=='D');
    UsbSetup q={0x80,6,0x200,0,67};
    handle_setup_packet(&q);
    assert(USB_DIEPLEN(0)==(BIT(19)|64) && ep0_tx_left==3);
    complete_in();
    assert(USB_DIEPLEN(0)==(BIT(19)|3) && (USB_DIEPCTL(0)&BIT(31)));
    assert(USB_FIFO(0)==64 && !ep0_tx_left);
    complete_in();
    assert(!USB_DIEPLEN(0));
    handle_setup_packet(&q);
    USB_GINTF=BIT(12);
    USBFS_IRQHandler();
    assert(!ep0_tx_left && !ep0_tx_ptr);
    q.wLength=9;
    handle_setup_packet(&q);
    assert(USB_DIEPLEN(0)==(BIT(19)|9) && !ep0_tx_left);
    ll_ep0_tx(NULL,0);
    assert(!ep0_tx_ptr && USB_DIEPLEN(0)==BIT(19));
    u.configured=u.rx_armed=true;
    receive(0);
    assert(u.rx_armed && (USB_DOEPCTL(1)&BIT(31)) && !rx_used());
    USB_FIFO(0)=0x434241;
    receive(3);
    uint8_t out[3];
    masked=1;
    usb_poll();
    assert(usb_read(out,3)==3 && !memcmp(out,"ABC",3));
    assert(usb_write(out,3)==3 && masked==1 && entries==3);
    masked=0;
    USB_GINTF=BIT(12);
    USBFS_IRQHandler();
    assert(!tx_used() && !rx_used() && !usb_write(out,3) && !masked);
#ifdef PIXEL_GPIO_VBUS
    assert(USB_GCCFG==(BIT(16)|BIT(21)));
#else
    assert(USB_GCCFG==(BIT(16)|BIT(19)));
#endif
    regs[0]=0;
    power=0;
    usb_poll();
    assert(USB_DCTL&BIT(1));
    regs[0]=BIT(19);
    power=1;
    usb_poll();
    assert(!(USB_DCTL&BIT(1)));
    u.configured=true;
    handle_setup_packet(&(UsbSetup){0x81,10,0,1,1});
    assert(USB_FIFO(0)==0 && USB_DIEPLEN(0)==(BIT(19)|1));
    handle_setup_packet(&(UsbSetup){1,11,0,1,0});
    assert(USB_DIEPLEN(0)==BIT(19));
    USB_DIEPCTL(1)=BIT(21);
    handle_setup_packet(&(UsbSetup){0x82,0,0,0x81,2});
    assert(USB_FIFO(0)==1);
    handle_setup_packet(&(UsbSetup){2,1,0,0x81,0});
    assert(!(USB_DIEPCTL(1)&BIT(21)) && (USB_DIEPCTL(1)&BIT(28)));
    u.last_setup.wLength=100;
    control_in(cfg_desc,64);
    complete_in();
    assert(USB_DIEPLEN(0)==BIT(19));
    complete_in();
    assert(!USB_DIEPLEN(0));
    handle_setup_packet(&(UsbSetup){0x21,0x20,0,0,7});
    USB_FIFO(0)=42;
    USB_GRSTATP=(2u<<17)|(7u<<4);
    USB_GINTF=BIT(4);
    USBFS_IRQHandler();
    assert(!USB_DIEPLEN(0) && u.coding_received);
    USB_DOEPINTF(0)=1; USB_DAEPINT=BIT(16); USB_GINTF=BIT(19);
    USBFS_IRQHandler();
    assert(u.line_coding[0]==42 && USB_DIEPLEN(0)==BIT(19));
    puts("USB register regression passed");
}
