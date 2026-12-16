#include <stdint.h>
extern uint32_t _stack, _load, _data, _edata, _bss, _ebss;
int main(void);
static void trap(void) { for (;;) {} }
void Reset_Handler(void) {
    uint32_t *src = &_load;
    for (uint32_t *p = &_data; p < &_edata;) *p++ = *src++;
    for (uint32_t *p = &_bss; p < &_ebss;) *p++ = 0;
    main();
    trap();
}
// Offline smoke build only. Replace before enabling peripherals or IRQs.
__attribute__((used,section(".vectors")))
const uintptr_t vectors[128] = {
    (uintptr_t)&_stack, (uintptr_t)Reset_Handler, [2 ... 127] = (uintptr_t)trap
};
