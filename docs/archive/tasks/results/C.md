# C · USB 虚拟串口（GD32F305 USBFS CDC）

基于 `task/G`（`a455e81`）在分支 `task/BC` 完成离线开发与验证，未修改 `shared/ports.h` 等共享文件，无公共接口变更建议。

## 交付范围

- `firmware/services/usb/usb_cdc.c`：实现 `usb_init`、`usb_poll`、`usb_read`、`usb_write`、CDC-ACM 描述符、512 B 收发环形缓冲及 GD32F305 `USBFS`（IRQ67 / IRQ42）底层收发与 ISR。
- `tests/C/test_usb.c`、`tests/C/run.sh`：模拟端点与 VBUS 离线测试。

## 设计与约束遵守

- **时钟与启动边界**：不修改 A 配置的系统时钟与 PLL（72 MHz / USBFS 48 MHz）；`usb_init` 检查 `board_ready()` 为真后方使能 `GPIOA`（`PA9` VBUS_S 检测）、`RCU_AHBEN_USBFSEN` 与 `USBFS_IRQn`。
- **缓冲与回压**：收发各 512 B 静态环形缓冲，不保留调用方指针，支持部分写与 0 字节返回；RX 剩余空间不足 64 B 时停止重装 `EP1 OUT` 实现端点 NAK 回压，待 `usb_read` 释放空间后由 `usb_poll` 恢复；TX 满 64 B 且环空时自动补发 ZLP。
- **VBUS 与复位**：`PA9` 掉电或 USB 总线复位时清除配置状态并清空收发环，防止跨重连残留半包。
- **VID/PID 来源**：暂用 `0x1209:0x0001`（pid.codes 开源测试号段），量产或公开发布前需由项目组申请正式 VID/PID 替换。

## 验证命令与结果

- `sh tests/C/run.sh`：通过（C11 `-Wall -Wextra -Werror`，覆盖 0/63/64/65/202 字节收发、64 B 整数包 ZLP、512 B 环形环绕、部分写、RX 端点回压与恢复、调用方缓存改写隔离、VBUS 拔插与总线复位清空状态、CDC 描述符枚举）。
- `arm-none-eabi-gcc`（13.3.1）单文件交叉编译及 `PIXEL_MODULES` 集成链接测试通过（`usb_cdc.o`: 3987 B text / 1194 B bss，`USBFS_IRQHandler` 正确覆写弱符号向量）。
- `make check`：通过。
- 失败项：无。

## 待实测与交接

- **待实测（依赖 A、H）**：实板 USB 枚举描述符、macOS `/dev/cu.usbmodem*` 串口识别、100 次往返、VBUS 热拔插恢复（区分 ROM DFU 与应用 CDC）。
- **交接 G / D**：集成时将 `firmware/services/usb/usb_cdc.c` 加入 `PIXEL_MODULES`；D 可直接通过 `usb_read`/`usb_write` 接入协议帧收发。

## G 集成修订（取代上述临时参数）

- EP0 单包最大 64 B，配置描述符按 64+3 重新提交。新 SETUP 或复位清空剩余状态。EP1 OUT 在完成中断重装，包含零长度包。保留原 512 B 回压。
- FIFO 清空有轮询上限，失败保持软断开，usb_ready() 为假，应用不启动灯效。ready 表示控制器已初始化，不代表枚举成功。前台操作用保留 PRIMASK 的临界区与 ISR 互斥。
- 按 GD32F30x 用户手册 §1.5 读取 0x1FFFF7E8 开始的 96 位 UID，编码为 24 位十六进制序列号。开发仍用 1209:0001，发布构建须指定 -DUSB_PRODUCTION=ON -DUSB_VID=... -DUSB_PID=...，拒绝缺值或沿用测试组合，授权由项目方核实。普通 make build 属于开发模式。
- RevA 总线供电按配置后最大 500 mA 申报，可用 -DUSB_MAX_MA 指定偶数毫安。描述符不执行限流，保留 G 的低 GCC。H 需核实配置前、挂起及最亮时的实际取电。
- make check 包含 B/C 模块测试、模拟寄存器复现、ARM link_check.elf（真实 A/B/C/G，D/E 替身）。默认 pixel.elf 仍为板级启动。实板需验证两块序列号、Mac 枚举、整包及零长度收发、挂起和拔插恢复。
