#include <stdint.h>
extern uint32_t _stack, _load, _data, _edata, _bss, _ebss;
int main(void);
void trap(void) {
    // RevA PB0, atomic clear. No stack-dependent driver calls.
    __asm__ volatile("cpsid i");
    *(volatile uint32_t *)0x40010C14u=1u;
    __asm__ volatile("dsb");
    for (;;) {}
}
extern const uintptr_t vectors[128];
void Reset_Handler(void) {
    *(volatile uint32_t *)0xE000ED08u = (uint32_t)vectors;
    __asm__ volatile("dsb\nisb");
    uint32_t *src = &_load;
    for (uint32_t *p = &_data; p < &_edata;) *p++ = *src++;
    for (uint32_t *p = &_bss; p < &_ebss;) *p++ = 0;
    __asm__ volatile("cpsie i");
    main();
    trap();
}
// GNU port of the CL vector layout. See third_party/gd32/reference.
void NMI_Handler(void) __attribute__((weak, alias("trap")));
void HardFault_Handler(void) __attribute__((weak, alias("trap")));
void MemManage_Handler(void) __attribute__((weak, alias("trap")));
void BusFault_Handler(void) __attribute__((weak, alias("trap")));
void UsageFault_Handler(void) __attribute__((weak, alias("trap")));
void SVC_Handler(void) __attribute__((weak, alias("trap")));
void DebugMon_Handler(void) __attribute__((weak, alias("trap")));
void PendSV_Handler(void) __attribute__((weak, alias("trap")));
void SysTick_Handler(void) __attribute__((weak, alias("trap")));
void WWDGT_IRQHandler(void) __attribute__((weak, alias("trap")));
void LVD_IRQHandler(void) __attribute__((weak, alias("trap")));
void TAMPER_IRQHandler(void) __attribute__((weak, alias("trap")));
void RTC_IRQHandler(void) __attribute__((weak, alias("trap")));
void FMC_IRQHandler(void) __attribute__((weak, alias("trap")));
void RCU_CTC_IRQHandler(void) __attribute__((weak, alias("trap")));
void EXTI0_IRQHandler(void) __attribute__((weak, alias("trap")));
void EXTI1_IRQHandler(void) __attribute__((weak, alias("trap")));
void EXTI2_IRQHandler(void) __attribute__((weak, alias("trap")));
void EXTI3_IRQHandler(void) __attribute__((weak, alias("trap")));
void EXTI4_IRQHandler(void) __attribute__((weak, alias("trap")));
void DMA0_Channel0_IRQHandler(void) __attribute__((weak, alias("trap")));
void DMA0_Channel1_IRQHandler(void) __attribute__((weak, alias("trap")));
void DMA0_Channel2_IRQHandler(void) __attribute__((weak, alias("trap")));
void DMA0_Channel3_IRQHandler(void) __attribute__((weak, alias("trap")));
void DMA0_Channel4_IRQHandler(void) __attribute__((weak, alias("trap")));
void DMA0_Channel5_IRQHandler(void) __attribute__((weak, alias("trap")));
void DMA0_Channel6_IRQHandler(void) __attribute__((weak, alias("trap")));
void ADC0_1_IRQHandler(void) __attribute__((weak, alias("trap")));
void CAN0_TX_IRQHandler(void) __attribute__((weak, alias("trap")));
void CAN0_RX0_IRQHandler(void) __attribute__((weak, alias("trap")));
void CAN0_RX1_IRQHandler(void) __attribute__((weak, alias("trap")));
void CAN0_EWMC_IRQHandler(void) __attribute__((weak, alias("trap")));
void EXTI5_9_IRQHandler(void) __attribute__((weak, alias("trap")));
void TIMER0_BRK_TIMER8_IRQHandler(void) __attribute__((weak, alias("trap")));
void TIMER0_UP_TIMER9_IRQHandler(void) __attribute__((weak, alias("trap")));
void TIMER0_TRG_CMT_TIMER10_IRQHandler(void) __attribute__((weak, alias("trap")));
void TIMER0_Channel_IRQHandler(void) __attribute__((weak, alias("trap")));
void TIMER1_IRQHandler(void) __attribute__((weak, alias("trap")));
void TIMER2_IRQHandler(void) __attribute__((weak, alias("trap")));
void TIMER3_IRQHandler(void) __attribute__((weak, alias("trap")));
void I2C0_EV_IRQHandler(void) __attribute__((weak, alias("trap")));
void I2C0_ER_IRQHandler(void) __attribute__((weak, alias("trap")));
void I2C1_EV_IRQHandler(void) __attribute__((weak, alias("trap")));
void I2C1_ER_IRQHandler(void) __attribute__((weak, alias("trap")));
void SPI0_IRQHandler(void) __attribute__((weak, alias("trap")));
void SPI1_IRQHandler(void) __attribute__((weak, alias("trap")));
void USART0_IRQHandler(void) __attribute__((weak, alias("trap")));
void USART1_IRQHandler(void) __attribute__((weak, alias("trap")));
void USART2_IRQHandler(void) __attribute__((weak, alias("trap")));
void EXTI10_15_IRQHandler(void) __attribute__((weak, alias("trap")));
void RTC_Alarm_IRQHandler(void) __attribute__((weak, alias("trap")));
void USBFS_WKUP_IRQHandler(void) __attribute__((weak, alias("trap")));
void TIMER7_BRK_TIMER11_IRQHandler(void) __attribute__((weak, alias("trap")));
void TIMER7_UP_TIMER12_IRQHandler(void) __attribute__((weak, alias("trap")));
void TIMER7_TRG_CMT_TIMER13_IRQHandler(void) __attribute__((weak, alias("trap")));
void TIMER7_Channel_IRQHandler(void) __attribute__((weak, alias("trap")));
void EXMC_IRQHandler(void) __attribute__((weak, alias("trap")));
void TIMER4_IRQHandler(void) __attribute__((weak, alias("trap")));
void SPI2_IRQHandler(void) __attribute__((weak, alias("trap")));
void UART3_IRQHandler(void) __attribute__((weak, alias("trap")));
void UART4_IRQHandler(void) __attribute__((weak, alias("trap")));
void TIMER5_IRQHandler(void) __attribute__((weak, alias("trap")));
void TIMER6_IRQHandler(void) __attribute__((weak, alias("trap")));
void DMA1_Channel0_IRQHandler(void) __attribute__((weak, alias("trap")));
void DMA1_Channel1_IRQHandler(void) __attribute__((weak, alias("trap")));
void DMA1_Channel2_IRQHandler(void) __attribute__((weak, alias("trap")));
void DMA1_Channel3_IRQHandler(void) __attribute__((weak, alias("trap")));
void DMA1_Channel4_IRQHandler(void) __attribute__((weak, alias("trap")));
void ENET_IRQHandler(void) __attribute__((weak, alias("trap")));
void ENET_WKUP_IRQHandler(void) __attribute__((weak, alias("trap")));
void CAN1_TX_IRQHandler(void) __attribute__((weak, alias("trap")));
void CAN1_RX0_IRQHandler(void) __attribute__((weak, alias("trap")));
void CAN1_RX1_IRQHandler(void) __attribute__((weak, alias("trap")));
void CAN1_EWMC_IRQHandler(void) __attribute__((weak, alias("trap")));
void USBFS_IRQHandler(void) __attribute__((weak, alias("trap")));
__attribute__((used,section(".vectors")))
const uintptr_t vectors[128] = {
    [0] = (uintptr_t)&_stack,
    [1] = (uintptr_t)Reset_Handler,
    [2] = (uintptr_t)NMI_Handler,
    [3] = (uintptr_t)HardFault_Handler,
    [4] = (uintptr_t)MemManage_Handler,
    [5] = (uintptr_t)BusFault_Handler,
    [6] = (uintptr_t)UsageFault_Handler,
    [7] = (uintptr_t)0,
    [8] = (uintptr_t)0,
    [9] = (uintptr_t)0,
    [10] = (uintptr_t)0,
    [11] = (uintptr_t)SVC_Handler,
    [12] = (uintptr_t)DebugMon_Handler,
    [13] = (uintptr_t)0,
    [14] = (uintptr_t)PendSV_Handler,
    [15] = (uintptr_t)SysTick_Handler,
    [16] = (uintptr_t)WWDGT_IRQHandler,
    [17] = (uintptr_t)LVD_IRQHandler,
    [18] = (uintptr_t)TAMPER_IRQHandler,
    [19] = (uintptr_t)RTC_IRQHandler,
    [20] = (uintptr_t)FMC_IRQHandler,
    [21] = (uintptr_t)RCU_CTC_IRQHandler,
    [22] = (uintptr_t)EXTI0_IRQHandler,
    [23] = (uintptr_t)EXTI1_IRQHandler,
    [24] = (uintptr_t)EXTI2_IRQHandler,
    [25] = (uintptr_t)EXTI3_IRQHandler,
    [26] = (uintptr_t)EXTI4_IRQHandler,
    [27] = (uintptr_t)DMA0_Channel0_IRQHandler,
    [28] = (uintptr_t)DMA0_Channel1_IRQHandler,
    [29] = (uintptr_t)DMA0_Channel2_IRQHandler,
    [30] = (uintptr_t)DMA0_Channel3_IRQHandler,
    [31] = (uintptr_t)DMA0_Channel4_IRQHandler,
    [32] = (uintptr_t)DMA0_Channel5_IRQHandler,
    [33] = (uintptr_t)DMA0_Channel6_IRQHandler,
    [34] = (uintptr_t)ADC0_1_IRQHandler,
    [35] = (uintptr_t)CAN0_TX_IRQHandler,
    [36] = (uintptr_t)CAN0_RX0_IRQHandler,
    [37] = (uintptr_t)CAN0_RX1_IRQHandler,
    [38] = (uintptr_t)CAN0_EWMC_IRQHandler,
    [39] = (uintptr_t)EXTI5_9_IRQHandler,
    [40] = (uintptr_t)TIMER0_BRK_TIMER8_IRQHandler,
    [41] = (uintptr_t)TIMER0_UP_TIMER9_IRQHandler,
    [42] = (uintptr_t)TIMER0_TRG_CMT_TIMER10_IRQHandler,
    [43] = (uintptr_t)TIMER0_Channel_IRQHandler,
    [44] = (uintptr_t)TIMER1_IRQHandler,
    [45] = (uintptr_t)TIMER2_IRQHandler,
    [46] = (uintptr_t)TIMER3_IRQHandler,
    [47] = (uintptr_t)I2C0_EV_IRQHandler,
    [48] = (uintptr_t)I2C0_ER_IRQHandler,
    [49] = (uintptr_t)I2C1_EV_IRQHandler,
    [50] = (uintptr_t)I2C1_ER_IRQHandler,
    [51] = (uintptr_t)SPI0_IRQHandler,
    [52] = (uintptr_t)SPI1_IRQHandler,
    [53] = (uintptr_t)USART0_IRQHandler,
    [54] = (uintptr_t)USART1_IRQHandler,
    [55] = (uintptr_t)USART2_IRQHandler,
    [56] = (uintptr_t)EXTI10_15_IRQHandler,
    [57] = (uintptr_t)RTC_Alarm_IRQHandler,
    [58] = (uintptr_t)USBFS_WKUP_IRQHandler,
    [59] = (uintptr_t)TIMER7_BRK_TIMER11_IRQHandler,
    [60] = (uintptr_t)TIMER7_UP_TIMER12_IRQHandler,
    [61] = (uintptr_t)TIMER7_TRG_CMT_TIMER13_IRQHandler,
    [62] = (uintptr_t)TIMER7_Channel_IRQHandler,
    [63] = (uintptr_t)0,
    [64] = (uintptr_t)EXMC_IRQHandler,
    [65] = (uintptr_t)0,
    [66] = (uintptr_t)TIMER4_IRQHandler,
    [67] = (uintptr_t)SPI2_IRQHandler,
    [68] = (uintptr_t)UART3_IRQHandler,
    [69] = (uintptr_t)UART4_IRQHandler,
    [70] = (uintptr_t)TIMER5_IRQHandler,
    [71] = (uintptr_t)TIMER6_IRQHandler,
    [72] = (uintptr_t)DMA1_Channel0_IRQHandler,
    [73] = (uintptr_t)DMA1_Channel1_IRQHandler,
    [74] = (uintptr_t)DMA1_Channel2_IRQHandler,
    [75] = (uintptr_t)DMA1_Channel3_IRQHandler,
    [76] = (uintptr_t)DMA1_Channel4_IRQHandler,
    [77] = (uintptr_t)ENET_IRQHandler,
    [78] = (uintptr_t)ENET_WKUP_IRQHandler,
    [79] = (uintptr_t)CAN1_TX_IRQHandler,
    [80] = (uintptr_t)CAN1_RX0_IRQHandler,
    [81] = (uintptr_t)CAN1_RX1_IRQHandler,
    [82] = (uintptr_t)CAN1_EWMC_IRQHandler,
    [83] = (uintptr_t)USBFS_IRQHandler,
};
