# RevA USB CDC 带宽、延迟与主频实测记录

- **硬件**：EVSE-Pixel RevA（GD32F305，USB Full-Speed 12 Mbps，外部 25 MHz 晶振）
- **主机**：macOS（`/dev/cu.usbmodem*`，`termios` Raw 模式，无硬件/软件流控）
- **脚本**：[usb_bench.py](../../host/bench/usb_bench.py)
- **测速协议扩展**（`PIXEL_USB_BENCH`）：
  - `0x30`：`<u8 mode, u8 flags, u16 rsv, u32 duration_ms>`，`mode=1(Sink)/2(Source)/3(Raw Echo)`，`flags bit0=1` 时保持 60 Hz LED 调度，时长限 `100..10000 ms`，超时或断线自动退出。
  - `0x31`：返回上次测速统计 `<u32 mode, u32 elapsed_ms, u32 rx_bytes, u32 tx_bytes>`。

---

## 一、主频与驱动优化总对比

| 阶段 / 配置 | `SINK` 纯下行 | `SOURCE` 纯上行 | `FRAME` 202B RTT | `PING` 10B RTT | `ECHO` 1B RTT |
|---|---:|---:|---:|---:|---:|
| 不改固件（72 MHz，灌 `0xAA`） | 396.12 KiB/s (3.25 Mbps) | — | 0.918 ms | 0.176 ms | — |
| 优化前 · 48 MHz | 468.50 KiB/s (3.84 Mbps) | 563.44 KiB/s (4.62 Mbps) | 1.351 ms | 0.202 ms | 0.135 ms |
| 优化前 · 72 MHz（默认） | 495.38 KiB/s (4.06 Mbps) | 688.88 KiB/s (5.64 Mbps) | 0.947 ms | 0.181 ms | 0.104 ms |
| 优化前 · 96 MHz | 529.25 KiB/s (4.34 Mbps) | 767.72 KiB/s (6.29 Mbps) | 0.759 ms | 0.179 ms | 0.102 ms |
| 优化前 · 120 MHz | 536.22 KiB/s (4.39 Mbps) | 808.75 KiB/s (6.63 Mbps) | 0.674 ms | 0.184 ms | 0.110 ms |
| 优化后 · 72 MHz | 556.60 KiB/s (4.56 Mbps) | 935.41 KiB/s (7.66 Mbps) | 0.824 ms | 0.183 ms | 0.116 ms |
| 优化后 · 120 MHz | 920.88 KiB/s (7.54 Mbps) | 988.12 KiB/s (8.09 Mbps) | 0.537 ms | 0.190 ms | 0.105 ms |
| **LTO + 正常 `memcpy` · 120 MHz（现默认）** | **986.62 KiB/s** (8.08 Mbps) | **1,001.75 KiB/s** (8.21 Mbps) | — | **0.164 ms** | **0.097 ms** |

> 72 MHz 下保持壁炉 60 Hz 实时渲染（`keep_sched=1`）时：`SINK = 556.60 KiB/s`，`SOURCE = 851.44 KiB/s`，60 Hz 渲染 `dropped=0`、`errors=0`。

---

## 二、驱动优化内容（`firmware/services/usb/usb_cdc.c`）

1. **环形缓冲放大**：`USB_RING_SIZE` 从 `512 B` 增至 `4096 B`（可编译覆盖）。
2. **批量拷贝**：`rx_push` / `read_locked` / `write_locked` / `kick_ep1_tx` 由逐字节循环改为两段 `memcpy`。
3. **32-bit 字读写 FIFO**：`read_fifo` / `write_fifo` 按 4 字节直接读写硬件 FIFO 寄存器。
4. **根治 `EP1 OUT` 高频 64 B + ZLP 假死**：
   - **现象**：高频 `Raw Echo 64 B` 约 80~900 次后 `EP1 OUT` 永久拒收后续包（主循环与 LED 渲染仍正常，EP1 IN 仍可发包）。
   - **现场寄存器证据**：`DOEPCTL1 = 0x00088040`（`EPEN=0`）、`DOEPLEN1 = 0x00000040`（`PKTCNT=0, TLEN=64`，刚收完 0 B OUT ZLP）、`DOEPINTF1 = 0`，但软件标志 `u.rx_armed` 仍为 `1`，导致 `poll_locked()` 永不再重装 `ll_ep1_rx_arm()`。
   - **修复**：新增 `ll_ep1_rx_armed()`，以硬件真实状态 `(USB_DOEPCTL(1) & BIT(31)) || (USB_GINTF & BIT(4)) || (USB_DOEPINTF(1) & BIT(0))` 为准。
   - **验证**：`ECHO 64 B`（`keep_sched=1`）连续两轮 **5,000 / 5,000（共 10,000 次）** 零错误、零卡死、零丢帧。

---

## 三、关键结论

- **业务余量**：8×8 LED 60 Hz 推流仅需 `202 B × 60 ≈ 11.8 KiB/s`，默认 72 MHz 下实测单请求在途即可达 **~1,213 FPS**，余量超过 **20 倍**。
- **主频影响**：`FRAME`（含逐字节解析 + CRC-16）随主频提升收益最明显（48→120 MHz 提速 2.0×）；小包 `PING`/`ECHO 1B` 延迟在 72 MHz 已基本饱和（`~0.11–0.18 ms`）。
- **USB Full-Speed 极限**：120 MHz 下纯上行 **988 KiB/s（8.09 Mbps）**、纯下行 **921 KiB/s（7.54 Mbps）**，已贴近 USB 2.0 Full-Speed 单 Bulk 端点的物理上限。
