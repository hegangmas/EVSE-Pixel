#include "board.h"
#include <string.h>

#if defined(__arm__) && !defined(USB_MOCK_HW)
#include "gd32f30x.h"
#define USB_UID(i) REG32(0x1FFFF7E8u + 4u*(i))
static uint32_t lock_usb(void) {
    uint32_t saved = __get_PRIMASK();
    __disable_irq();
    __DMB();
    return saved;
}
static void unlock_usb(uint32_t saved) {
    __DMB();
    __set_PRIMASK(saved);
}
#else
#ifndef USB_UID
#define USB_UID(i) (i)
#endif
#ifndef USB_REGISTER_TEST
static uint32_t lock_usb(void) { return 0; }
static void unlock_usb(uint32_t saved) { (void)saved; }
#endif
#endif

#if !defined(USB_VID) && !defined(USB_PID) && !defined(USB_PRODUCTION)
#define USB_VID 0x1209u
#define USB_PID 0x0001u
#endif
#if !defined(USB_VID) || !defined(USB_PID) || (defined(USB_PRODUCTION) && USB_VID==0x1209u && USB_PID==1)
#error "Supply an assigned USB_VID and USB_PID for production"
#endif
_Static_assert(USB_VID>0 && USB_VID<65535 && USB_PID>0 && USB_PID<=65535, "invalid USB IDs");
#ifndef USB_MAX_MA
#define USB_MAX_MA 500
#endif
_Static_assert(USB_MAX_MA>=2 && USB_MAX_MA<=500 && USB_MAX_MA%2==0, "USB 2.0 power units");

#ifndef USB_RING_SIZE
#define USB_RING_SIZE 4096u
#endif
#define USB_RING_MASK (USB_RING_SIZE - 1u)
#define USB_EP0_MPS 64u
#define USB_BULK_MPS 64u
#define USB_INT_MPS 8u

typedef struct {
    uint8_t bmRequestType;
    uint8_t bRequest;
    uint16_t wValue;
    uint16_t wIndex;
    uint16_t wLength;
} UsbSetup;

static const uint8_t *ep0_tx_ptr;
static uint16_t ep0_tx_left;
static struct {
    uint8_t rx_ring[USB_RING_SIZE];
    uint8_t tx_ring[USB_RING_SIZE];
    volatile uint16_t rx_head;
    volatile uint16_t rx_tail;
    volatile uint16_t tx_head;
    volatile uint16_t tx_tail;
    volatile bool vbus_present;
    volatile bool configured;
    volatile bool suspended;
    volatile bool tx_in_flight;
    volatile bool rx_armed;
    bool need_zlp;
    uint8_t dev_addr;
    uint8_t config_val;
    uint8_t line_coding[7];
    uint16_t ctrl_line_state;
    uint8_t ep0_buf[64];
    uint8_t ep1_in_buf[USB_BULK_MPS];
    UsbSetup last_setup;
    bool ep0_expect_out_data, coding_received, ep0_zlp;
    uint8_t coding[7];
} u;

static uint16_t rx_used(void) {
    return (uint16_t)(u.rx_head - u.rx_tail);
}

static uint16_t rx_free(void) {
    return (uint16_t)(USB_RING_SIZE - rx_used());
}

static uint16_t tx_used(void) {
    return (uint16_t)(u.tx_head - u.tx_tail);
}

static uint16_t tx_free(void) {
    return (uint16_t)(USB_RING_SIZE - tx_used());
}

static void rx_push(const uint8_t *data, uint16_t len) {
    uint16_t avail = rx_free();
    if (len > avail) len = avail;
    if (!len) return;
    uint16_t head = u.rx_head & USB_RING_MASK;
    uint16_t first = USB_RING_SIZE - head;
    if (first > len) first = len;
    memcpy(u.rx_ring + head, data, first);
    if (len > first) memcpy(u.rx_ring, data + first, len - first);
    u.rx_head = (uint16_t)(u.rx_head + len);
}

static void reset_session_state(void) {
    ep0_tx_left=0;
    ep0_tx_ptr=NULL;
    u.ep0_zlp=u.coding_received=false;
    u.configured = false;
    u.suspended = false;
    u.tx_in_flight = false;
    u.rx_armed = false;
    u.need_zlp = false;
    u.dev_addr = 0u;
    u.config_val = 0u;
    u.ctrl_line_state = 0u;
    u.ep0_expect_out_data = false;
    u.rx_head = 0u;
    u.rx_tail = 0u;
    u.tx_head = 0u;
    u.tx_tail = 0u;
}

/* Standard USB CDC-ACM descriptors */
static const uint8_t dev_desc[18] = {
    18u, 0x01u,
    0x00u, 0x02u, /* USB 2.00 */
    0x02u, 0x02u, 0x00u, /* CDC class */
    USB_EP0_MPS,
    (uint8_t)(USB_VID & 0xFFu), (uint8_t)(USB_VID >> 8),
    (uint8_t)(USB_PID & 0xFFu), (uint8_t)(USB_PID >> 8),
    0x00u, 0x01u, /* bcdDevice 1.00 */
    1u, 2u, 3u,
    1u
};

static const uint8_t cfg_desc[67] = {
    /* Configuration Descriptor */
    9u, 0x02u, 67u, 0u, 2u, 1u, 0u, 0x80u, USB_MAX_MA/2,
    /* Interface 0: CDC Communication */
    9u, 0x04u, 0u, 0u, 1u, 0x02u, 0x02u, 0x01u, 0u,
    /* Header Functional Descriptor */
    5u, 0x24u, 0x00u, 0x10u, 0x01u,
    /* Call Management Functional Descriptor */
    5u, 0x24u, 0x01u, 0x00u, 0x01u,
    /* ACM Functional Descriptor */
    4u, 0x24u, 0x02u, 0x02u,
    /* Union Functional Descriptor */
    5u, 0x24u, 0x06u, 0x00u, 0x01u,
    /* EP2 IN Interrupt */
    7u, 0x05u, 0x82u, 0x03u, USB_INT_MPS, 0u, 16u,
    /* Interface 1: CDC Data */
    9u, 0x04u, 1u, 0u, 2u, 0x0Au, 0x00u, 0x00u, 0u,
    /* EP1 OUT Bulk */
    7u, 0x05u, 0x01u, 0x02u, USB_BULK_MPS, 0u, 0u,
    /* EP1 IN Bulk */
    7u, 0x05u, 0x81u, 0x02u, USB_BULK_MPS, 0u, 0u
};

static const uint8_t str_lang[4] = { 4u, 0x03u, 0x09u, 0x04u };
static const uint8_t str_mfg[22] = {
    22u, 0x03u,
    'E',0,'V',0,'S',0,'E',0,'-',0,'P',0,'i',0,'x',0,'e',0,'l',0
};
static const uint8_t str_prod[30] = {
    30u, 0x03u,
    'E',0,'V',0,'S',0,'E',0,'-',0,'P',0,'i',0,'x',0,'e',0,'l',0,' ',0,'C',0,'D',0,'C',0
};
static uint8_t str_ser[50] = {50, 3};
static bool hw_ready;
#if !defined(USB_MOCK_HW) || defined(USB_REGISTER_TEST)
static void link_set(bool connected);
static bool halted(uint8_t ep, bool clear);
#else
static void link_set(bool connected) { (void)connected; }
static bool halted(uint8_t ep,bool clear) { (void)ep; (void)clear; return false; }
#endif
static void control_in(const uint8_t *data,uint16_t size);

static void serial_init(void) {
    for (unsigned i=0; i<3; ++i) {
        uint32_t word=USB_UID(i);
        for (unsigned j=0; j<8; ++j) {
            str_ser[2+16*i+2*j]="0123456789ABCDEF"[(word>>(28-4*j))&15];
        }
    }
}

/* Low-level hardware hooks (GD32F305 USBFS on ARM, mockable on host) */
static void ll_init_hw(void);
static bool ll_vbus_active(void);
static void ll_set_address(uint8_t addr);
static void ll_ep0_tx(const uint8_t *data, uint16_t len);
static void ll_ep0_stall(void);
static void ll_ep_configure_data(bool enable);
static void ll_ep1_tx(const uint8_t *data, uint16_t len);
static void ll_ep1_rx_arm(void);
static bool ll_ep1_rx_armed(void);

static void control_in(const uint8_t *data,uint16_t size) {
    uint16_t limit=u.last_setup.wLength;
    u.ep0_zlp=size && size<limit && size%USB_EP0_MPS==0;
    ll_ep0_tx(data,size<limit ? size : limit);
}

static bool valid_ep(uint16_t ep) {
    return ep==0 || ep==0x80 || (u.configured && (ep==1 || ep==0x81 || ep==0x82));
}

static void handle_setup_packet(const UsbSetup *req) {
    ep0_tx_left=0;
    ep0_tx_ptr=NULL;
    u.ep0_zlp=u.coding_received=false;
    u.last_setup = *req;
    u.ep0_expect_out_data = false;

    if ((req->bmRequestType & 0x60u) == 0x00u) {
        switch (req->bRequest) {
        case 0: // GET_STATUS
            if (req->wLength!=2 || req->wValue) break;
            u.ep0_buf[0]=u.ep0_buf[1]=0;
            if (req->bmRequestType==0x82 && valid_ep(req->wIndex))
                u.ep0_buf[0]=halted(req->wIndex,false);
            else if (!(req->bmRequestType==0x80 && !req->wIndex) &&
                     !(req->bmRequestType==0x81 && u.configured && req->wIndex<2)) break;
            ll_ep0_tx(u.ep0_buf,2);
            return;
        case 1: // CLEAR_FEATURE ENDPOINT_HALT
            if (req->bmRequestType!=2 || req->wLength || req->wValue ||
                !valid_ep(req->wIndex) || !(req->wIndex&15)) break;
            halted(req->wIndex,true);
            ll_ep0_tx(NULL,0);
            return;
        case 0x05u: /* SET_ADDRESS */
            u.dev_addr = (uint8_t)(req->wValue & 0x7Fu);
            ll_set_address(u.dev_addr);
            ll_ep0_tx(NULL, 0u);
            return;
        case 0x06u: { /* GET_DESCRIPTOR */
            uint8_t dtype = (uint8_t)(req->wValue >> 8);
            uint8_t didx = (uint8_t)(req->wValue & 0xFFu);
            const uint8_t *ptr = NULL;
            uint16_t len = 0u;
            if (dtype == 1u) { ptr = dev_desc; len = sizeof dev_desc; }
            else if (dtype == 2u) { ptr = cfg_desc; len = sizeof cfg_desc; }
            else if (dtype == 3u) {
                if (didx == 0u) { ptr = str_lang; len = sizeof str_lang; }
                else if (didx == 1u) { ptr = str_mfg; len = sizeof str_mfg; }
                else if (didx == 2u) { ptr = str_prod; len = sizeof str_prod; }
                else if (didx == 3u) { ptr = str_ser; len = sizeof str_ser; }
            }
            if (ptr) {
                control_in(ptr,len);
                return;
            }
            break;
        }
        case 0x09u: /* SET_CONFIGURATION */
            u.config_val = (uint8_t)(req->wValue & 0xFFu);
            if (u.config_val == 1u) {
                u.configured = true;
                u.tx_in_flight = false;
                u.need_zlp = false;
                ll_ep_configure_data(true);
                if (rx_free() >= USB_BULK_MPS) {
                    ll_ep1_rx_arm();
                    u.rx_armed = true;
                }
            } else {
                u.configured = false;
                ll_ep_configure_data(false);
                reset_session_state();
            }
            ll_ep0_tx(NULL, 0u);
            return;
        case 0x0au: // GET_INTERFACE
            if (!u.configured || req->bmRequestType!=0x81 || req->wIndex>1 ||
                req->wValue || req->wLength!=1) break;
            u.ep0_buf[0]=0;
            ll_ep0_tx(u.ep0_buf,1);
            return;
        case 0x0bu: // only alternate setting zero
            if (!u.configured || req->bmRequestType!=1 || req->wIndex>1 ||
                req->wValue || req->wLength) break;
            ll_ep0_tx(NULL,0);
            return;
        case 0x08u: /* GET_CONFIGURATION */
            u.ep0_buf[0] = u.config_val;
            ll_ep0_tx(u.ep0_buf, 1u);
            return;
        default:
            break;
        }
    } else if ((req->bmRequestType & 0x60u) == 0x20u) {
        switch (req->bRequest) {
        case 0x20u: /* SET_LINE_CODING */
            if (req->bmRequestType==0x21 && !req->wIndex && req->wLength == 7u) {
                u.ep0_expect_out_data = true;
                return;
            }
            break;
        case 0x21u: /* GET_LINE_CODING */
            ll_ep0_tx(u.line_coding, req->wLength < 7u ? req->wLength : 7u);
            return;
        case 0x22u: /* SET_CONTROL_LINE_STATE */
            u.ctrl_line_state = req->wValue;
            ll_ep0_tx(NULL, 0u);
            return;
        default:
            break;
        }
    }

    ll_ep0_stall();
}

static void kick_ep1_tx(void) {
    if (!u.configured || u.suspended || u.tx_in_flight) return;
    uint16_t avail = tx_used();
    if (avail > 0u) {
        uint16_t chunk = avail > USB_BULK_MPS ? USB_BULK_MPS : avail;
        uint16_t tail = u.tx_tail & USB_RING_MASK;
        uint16_t first = USB_RING_SIZE - tail;
        if (first > chunk) first = chunk;
        memcpy(u.ep1_in_buf, u.tx_ring + tail, first);
        if (chunk > first) memcpy(u.ep1_in_buf + first, u.tx_ring, chunk - first);
        u.tx_tail = (uint16_t)(u.tx_tail + chunk);
        u.tx_in_flight = true;
        u.need_zlp = (chunk == USB_BULK_MPS && tx_used() == 0u);
        ll_ep1_tx(u.ep1_in_buf, chunk);
    } else if (u.need_zlp) {
        u.tx_in_flight = true;
        u.need_zlp = false;
        ll_ep1_tx(u.ep1_in_buf, 0u);
    }
}

static void on_ep1_in_complete(void) {
    u.tx_in_flight = false;
}

static void on_ep1_out_data(const uint8_t *data, uint16_t len) {
    u.rx_armed = false;
    if (len) rx_push(data, len);
    if (u.configured && rx_free() >= USB_BULK_MPS) {
        ll_ep1_rx_arm();
        u.rx_armed = true;
    }
}

static void on_usb_reset(void) {
    reset_session_state();
    ll_set_address(0u);
}

void usb_init(void) {
    memset(&u, 0, sizeof u);
    /* Default 115200 8N1 */
    u.line_coding[0] = 0x00u;
    u.line_coding[1] = 0xC2u;
    u.line_coding[2] = 0x01u;
    u.line_coding[3] = 0x00u;
    u.line_coding[4] = 0u;
    u.line_coding[5] = 0u;
    u.line_coding[6] = 8u;
    serial_init();
    hw_ready=true;
    ll_init_hw();
}

static void poll_locked(void) {
    bool vbus = ll_vbus_active();
    if (vbus!=u.vbus_present) link_set(vbus);
    if (!vbus) {
        if (u.vbus_present || u.configured) {
            reset_session_state();
            ll_ep_configure_data(false);
        }
        u.vbus_present = false;
        return;
    }
    u.vbus_present = true;

    if (!u.configured || u.suspended) return;

    if (!ll_ep1_rx_armed() && rx_free() >= USB_BULK_MPS) {
        ll_ep1_rx_arm();
        u.rx_armed = true;
    }

    kick_ep1_tx();
}

static uint16_t read_locked(uint8_t *dst, uint16_t capacity) {
    if (!dst || !capacity) return 0u;
    uint16_t avail = rx_used();
    if (!avail) return 0u;
    uint16_t count = avail < capacity ? avail : capacity;
    uint16_t tail = u.rx_tail & USB_RING_MASK;
    uint16_t first = USB_RING_SIZE - tail;
    if (first > count) first = count;
    memcpy(dst, u.rx_ring + tail, first);
    if (count > first) memcpy(dst + first, u.rx_ring, count - first);
    u.rx_tail = (uint16_t)(u.rx_tail + count);
    return count;
}

static uint16_t write_locked(const uint8_t *src, uint16_t n) {
    if (!src || !n || !u.vbus_present || !u.configured || u.suspended) return 0u;
    uint16_t space = tx_free();
    if (!space) return 0u;
    uint16_t count = n < space ? n : space;
    uint16_t head = u.tx_head & USB_RING_MASK;
    uint16_t first = USB_RING_SIZE - head;
    if (first > count) first = count;
    memcpy(u.tx_ring + head, src, first);
    if (count > first) memcpy(u.tx_ring, src + first, count - first);
    u.tx_head = (uint16_t)(u.tx_head + count);
    return count;
}

bool usb_online(void) { return hw_ready && u.configured && u.vbus_present && !u.suspended; }
bool usb_ready(void) { return hw_ready; }

void usb_poll(void) {
    if (!hw_ready) return;
    uint32_t saved=lock_usb();
    poll_locked();
    unlock_usb(saved);
}

uint16_t usb_read(uint8_t *dst, uint16_t capacity) {
    if (!hw_ready) return 0;
    uint32_t saved=lock_usb();
    uint16_t n=read_locked(dst,capacity);
    unlock_usb(saved);
    return n;
}

uint16_t usb_write(const uint8_t *src, uint16_t len) {
    if (!hw_ready) return 0;
    uint32_t saved=lock_usb();
    uint16_t n=write_locked(src,len);
    unlock_usb(saved);
    return n;
}

#if (defined(__arm__) && !defined(USB_MOCK_HW)) || defined(USB_REGISTER_TEST)
#define USB_REG(off)       REG32(USBFS_BASE + (off))
#define USB_GAHBCS         USB_REG(0x008u)
#define USB_GUSBCS         USB_REG(0x00Cu)
#define USB_GRSTCTL        USB_REG(0x010u)
#define USB_GINTF          USB_REG(0x014u)
#define USB_GINTEN         USB_REG(0x018u)
#define USB_GRSTATP        USB_REG(0x020u)
#define USB_GRFLEN         USB_REG(0x024u)
#define USB_DIEP0TFLEN     USB_REG(0x028u)
#define USB_GCCFG          USB_REG(0x038u)
#define USB_DIEP1TFLEN     USB_REG(0x104u)
#define USB_DIEP2TFLEN     USB_REG(0x108u)
#define USB_DCFG           USB_REG(0x800u)
#define USB_DCTL           USB_REG(0x804u)
#define USB_DIEPINTEN      USB_REG(0x810u)
#define USB_DOEPINTEN      USB_REG(0x814u)
#define USB_DAEPINT        USB_REG(0x818u)
#define USB_DAEPINTEN      USB_REG(0x81Cu)
#define USB_DIEPCTL(i)     USB_REG(0x900u + 0x20u * (i))
#define USB_DIEPINTF(i)    USB_REG(0x908u + 0x20u * (i))
#define USB_DIEPLEN(i)     USB_REG(0x910u + 0x20u * (i))
#define USB_DOEPCTL(i)     USB_REG(0xB00u + 0x20u * (i))
#define USB_DOEPINTF(i)    USB_REG(0xB08u + 0x20u * (i))
#define USB_DOEPLEN(i)     USB_REG(0xB10u + 0x20u * (i))
#define USB_FIFO(i)        USB_REG(0x1000u + 0x1000u * (i))
#define USB_PWRCLKCTL      USB_REG(0xE00u)


static void write_fifo(uint8_t ep, const uint8_t *src, uint16_t len) {
    uint32_t full = len >> 2;
    for (uint32_t w = 0; w < full; ++w) {
        uint32_t val;
        memcpy(&val, src + (w << 2), 4u);
        USB_FIFO(ep) = val;
    }
    uint32_t rem = len & 3u;
    if (rem) {
        uint32_t val = 0u;
        memcpy(&val, src + (full << 2), rem);
        USB_FIFO(ep) = val;
    }
}

static void read_fifo(uint8_t *dst, uint16_t len) {
    uint32_t full = len >> 2;
    for (uint32_t w = 0; w < full; ++w) {
        uint32_t val = USB_FIFO(0u);
        memcpy(dst + (w << 2), &val, 4u);
    }
    uint32_t rem = len & 3u;
    if (rem) {
        uint32_t val = USB_FIFO(0u);
        memcpy(dst + (full << 2), &val, rem);
    }
}

static void ll_init_hw(void) {
    hw_ready=false;
    if (!board_ready()) return;

    RCU_APB2EN |= RCU_APB2EN_PAEN;
    /* PA9: floating input for VBUS_S */
    GPIO_CTL1(GPIOA) = (GPIO_CTL1(GPIOA) & ~(0xFu << 4)) | (0x4u << 4);

    RCU_AHBEN |= RCU_AHBEN_USBFSEN;
    RCU_AHBRST |= RCU_AHBRST_USBFSRST;
    RCU_AHBRST &= ~RCU_AHBRST_USBFSRST;

    /* Force device mode, internal FS PHY */
    USB_DCTL |= BIT(1);
    USB_GUSBCS = BIT(30) | BIT(6) | (5u << 10);
    USB_PWRCLKCTL = 0u;
    USB_DCFG = 0x3u; /* Full speed */
#ifdef PIXEL_GPIO_VBUS
    USB_GCCFG=BIT(16)|BIT(21);
#else
    USB_GCCFG=BIT(16)|BIT(19);
#endif

    /* 320-word FIFO allocation: RX=128, EP0=32, EP1=128, EP2=32 */
    USB_GRFLEN = 128u;
    USB_DIEP0TFLEN = (32u << 16) | 128u;
    USB_DIEP1TFLEN = (128u << 16) | 160u;
    USB_DIEP2TFLEN = (32u << 16) | 288u;

    USB_GRSTCTL = BIT(5) | BIT(4) | (0x10u << 6);
    uint32_t budget=1000000;
    while (USB_GRSTCTL & (BIT(5) | BIT(4))) {
        if (--budget==0) {
            USB_GAHBCS=0;
            USB_GINTEN=0;
            USB_DCTL |= BIT(1);
            return;
        }
    }
    hw_ready=true;

    USB_GINTF = 0xFFFFFFFFu;
    USB_GINTEN = BIT(12) | BIT(13) | BIT(4) | BIT(18) | BIT(19) | BIT(11) | BIT(31);
    USB_GAHBCS = BIT(0); /* GINTEN */
    link_set(ll_vbus_active());

    NVIC_EnableIRQ(USBFS_IRQn);
}

static void link_set(bool connected) {
    if (connected) USB_DCTL &= ~BIT(1);
    else USB_DCTL |= BIT(1);
}
static bool halted(uint8_t ep,bool clear) {
    unsigned i=ep&15u;
    volatile uint32_t *ctl=(ep&128u) ? &USB_DIEPCTL(i) : &USB_DOEPCTL(i);
    bool was=(*ctl&BIT(21))!=0;
    if (clear) {
        *ctl=(*ctl&~BIT(21))|BIT(28); // DATA0
        if (ep==1 && rx_free()>=USB_BULK_MPS) {
            ll_ep1_rx_arm();
            u.rx_armed=true;
        }
    }
    return was;
}

static bool ll_vbus_active(void) {
#ifdef PIXEL_GPIO_VBUS
    return (GPIO_ISTAT(GPIOA) & GPIO_ISTAT_ISTAT9) != 0u;
#else
    return (USB_REG(0)&BIT(19))!=0; // GOTGCS.BSV
#endif
}

static void ll_set_address(uint8_t addr) {
    USB_DCFG = (USB_DCFG & ~(0x7Fu << 4)) | (((uint32_t)addr & 0x7Fu) << 4);
}

static void ll_ep0_tx(const uint8_t *data, uint16_t len) {
    uint16_t chunk = len > USB_EP0_MPS ? USB_EP0_MPS : len;
    ep0_tx_ptr = len > chunk ? data + chunk : NULL;
    ep0_tx_left = (uint16_t)(len - chunk);
    USB_DIEPLEN(0u) = (1u << 19) | chunk;
    USB_DIEPCTL(0u) |= BIT(31) | BIT(26);
    if (chunk > 0u) write_fifo(0u, data, chunk);
}

static void ll_ep0_stall(void) {
    USB_DIEPCTL(0u) |= BIT(21);
    USB_DOEPCTL(0u) |= BIT(21);
}

static void ll_ep_configure_data(bool enable) {
    if (enable) {
        USB_DIEPCTL(1u) = BIT(15) | (2u << 18) | (1u << 22) | BIT(28) | USB_BULK_MPS;
        USB_DOEPCTL(1u) = BIT(15) | (2u << 18) | BIT(28) | USB_BULK_MPS;
        USB_DIEPCTL(2u) = BIT(15) | (3u << 18) | (2u << 22) | BIT(28) | USB_INT_MPS;
        USB_DAEPINTEN = BIT(0) | BIT(1) | BIT(16) | BIT(17);
        USB_DIEPINTEN = BIT(0);
        USB_DOEPINTEN = BIT(0) | BIT(3);
    } else {
        USB_DIEPCTL(1u) &= ~BIT(15);
        USB_DOEPCTL(1u) &= ~BIT(15);
        USB_DIEPCTL(2u) &= ~BIT(15);
    }
}

static void ll_ep1_tx(const uint8_t *data, uint16_t len) {
    USB_DIEPLEN(1u) = (1u << 19) | len;
    USB_DIEPCTL(1u) |= BIT(31) | BIT(26);
    if (len > 0u) write_fifo(1u, data, len);
}

static bool ll_ep1_rx_armed(void) {
    /* True if EP1 OUT is enabled, RX FIFO has unread entries, or OUT TF IRQ is pending. */
    return ((USB_DOEPCTL(1u) & BIT(31)) != 0u) || ((USB_GINTF & BIT(4)) != 0u) ||
           ((USB_DOEPINTF(1u) & BIT(0)) != 0u);
}

static void ll_ep1_rx_arm(void) {
    USB_DOEPLEN(1u) = (1u << 19) | USB_BULK_MPS;
    USB_DOEPCTL(1u) |= BIT(31) | BIT(26);
}

void USBFS_WKUP_IRQHandler(void) {
    u.suspended = false;
}

void USBFS_IRQHandler(void) {
    uint32_t gint = USB_GINTF & USB_GINTEN;

    if (gint & BIT(12)) { /* RST */
        on_usb_reset();
        USB_DOEPCTL(0u) = BIT(27); /* SNAK */
        USB_DAEPINTEN = BIT(0) | BIT(16);
        USB_DIEPINTEN = BIT(0);
        USB_DOEPINTEN = BIT(0) | BIT(3);
        USB_GINTF = BIT(12);
        return;
    }
    if (gint & BIT(13)) { /* ENUMF */
        USB_DIEPCTL(0u) &= ~0x3u;
        USB_DOEPLEN(0u) = (1u << 29) | (1u << 19) | 64u;
        USB_DOEPCTL(0u) |= BIT(31) | BIT(26);
        USB_GINTF = BIT(13);
    }
    if (gint & BIT(4)) { /* RXFNEIF */
        uint32_t st = USB_GRSTATP;
        uint8_t ep = (uint8_t)(st & 0xFu);
        uint16_t bcnt = (uint16_t)((st >> 4) & 0x7FFu);
        uint8_t pstat = (uint8_t)((st >> 17) & 0xFu);
        if (pstat == 0x6u && ep == 0u && bcnt == 8u) {
            uint8_t raw[8];
            read_fifo(raw, 8u);
            UsbSetup setup;
            setup.bmRequestType = raw[0];
            setup.bRequest = raw[1];
            setup.wValue = (uint16_t)(raw[2] | ((uint16_t)raw[3] << 8));
            setup.wIndex = (uint16_t)(raw[4] | ((uint16_t)raw[5] << 8));
            setup.wLength = (uint16_t)(raw[6] | ((uint16_t)raw[7] << 8));
            u.last_setup = setup;
        } else if (pstat == 0x2u) {
            uint8_t tmp[64];
            uint16_t n = bcnt > 64u ? 64u : bcnt;
            if (n) read_fifo(tmp, n);
            if (ep == 0u && u.ep0_expect_out_data && bcnt==7u) {
                memcpy(u.coding,tmp,7);
                u.coding_received=true;
            } else if (ep == 1u) {
                if (n) rx_push(tmp, n);
            }
        } else if (bcnt > 0u) {
            uint8_t discard[64];
            read_fifo(discard, bcnt > 64u ? 64u : bcnt);
        }
    }
    if (gint & BIT(18)) { /* IEPIF */
        uint32_t daint = USB_DAEPINT & 0xFFFFu;
        if (daint & BIT(0)) {
            uint32_t epint = USB_DIEPINTF(0u);
            USB_DIEPINTF(0u) = epint;
            if ((epint & BIT(0)) && ep0_tx_left > 0u) {
                ll_ep0_tx(ep0_tx_ptr, ep0_tx_left);
            } else if ((epint&BIT(0)) && u.ep0_zlp) {
                u.ep0_zlp=false;
                ll_ep0_tx(NULL,0);
            }
        }
        if (daint & BIT(1)) {
            uint32_t epint = USB_DIEPINTF(1u);
            USB_DIEPINTF(1u) = epint;
            if (epint & BIT(0)) on_ep1_in_complete();
        }
    }
    if (gint & BIT(19)) { /* OEPIF */
        uint32_t daint = (USB_DAEPINT >> 16) & 0xFFFFu;
        if (daint & BIT(0)) {
            uint32_t epint = USB_DOEPINTF(0u);
            USB_DOEPINTF(0u) = epint;
            if (epint & BIT(3)) handle_setup_packet(&u.last_setup);
            else if ((epint&BIT(0)) && u.ep0_expect_out_data) {
                u.ep0_expect_out_data=false;
                if (u.coding_received) {
                    memcpy(u.line_coding,u.coding,7);
                    ll_ep0_tx(NULL,0);
                } else ll_ep0_stall();
            }
            USB_DOEPLEN(0u) = (1u << 29) | (1u << 19) | 64u;
            USB_DOEPCTL(0u) |= BIT(31) | BIT(26);
        }
        if (daint & BIT(1)) {
            uint32_t flags=USB_DOEPINTF(1u);
            USB_DOEPINTF(1u)=flags;
            // Re-arm on transfer completion, even when no FIFO payload arrived.
            if (flags & BIT(0)) on_ep1_out_data(NULL, 0);
        }
    }
    if (gint & BIT(11)) { /* SP */
        u.suspended = true;
        USB_GINTF = BIT(11);
    }
    if (gint & BIT(31)) { /* WKUPIF */
        u.suspended = false;
        USB_GINTF = BIT(31);
    }
}
#endif
