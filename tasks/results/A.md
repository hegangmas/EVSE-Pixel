# A · RevA 板级基线

运行 sh tests/A/run.sh 和 make check。Arm GCC 13.3.1 离线验证 CL 向量、初始栈、SysTick 覆盖、HXTAL 超时、总线忙、跨回绕超时、NACK 和两字节发送。生成 build/a/minimal.elf、minimal.map、minimal.bin。板级初始化只允许从上电复位调用一次。无真实波形验证。

- C 使用 GD32F30X_CL，25 MHz /5 ×8 /10 ×18 = 72 MHz，AHB/APB2 72 MHz、APB1 36 MHz、USBFS PLL/1.5。board_ready 为真后 C 再开 USBFS 门控与中断。USBFS_IRQHandler IRQ67、USBFS_WKUP_IRQHandler IRQ42。C 负责 VBUS 和 USB 引脚。保留 SysTick 给 A，I²C0 EV/ER IRQ31/32 暂不用。时钟失败关闭输出，切回 IRC8M，若回切未确认则不启动时基。
- B 使用 board_led_enable 控制 PB0。I²C0 PB6/7，400 kHz 目标，7 位地址，1–193 字节，调用方保留缓存。持续轮询，接管后 12 ms 超时，提交前总线忙需调用方设置重试上限。硬件拉低 SDA 时需人工排查。不要在中断中调用。
- H 先运行 python3 tools/flash/swd.py 仅列出 USB 信息。当前 PATH 缺 JLinkExe 和 dfu-util。AN053 第 20 页确认 USBFS 启动接口，见 https://www.gd32mcu.com/data/documents/applicationNote/AN053%20GD32F30x_GD32F403%20Hardware%20Development%20Guide_Rev1.3.pdf 。先记录空片枚举和 dfu-util -l 描述符。尚未确认 macOS 下载协议，禁止猜测下载地址或解锁。
- SWD 待 H 放行、人工独占板卡、核对 J-Link 支持型号和探头编号后使用 --board RevA-01 --serial 探头数字编号 --bin 审核过的固件 --approved-sha256 审核摘要。需要交互确认。板号由人绑定，F 的统一设备锁仍待集成。没有实烧。
