# G · 离线集成与交接

基于 A 2187bd0，执行 make check。默认 pixel.elf 只运行 board_init 再休眠，时钟失败不使能 USB。link_check.elf 使用 tests/G/link_only.c 替身，仅验证 ARM 集成链接，不可投板。正式集成由 G 在独立 build/integration 目录配置 CMake，传入 tools/arm.cmake 和 PIXEL_MODULES 分号分隔的 B–E 源文件，补齐各模块头文件路径后重新验收。

## 并行接口（shared/ports.h）

- B 实现 led_init/submit/poll 和 led_disable。disable 必须幂等、立即关输出、禁止自动重亮。进行中的事务仍由 poll 回收。GCC 为零时保持关闭，恢复时先装入完整帧。总线使用 A 的 board.h。
- C 实现 usb_init/poll/read/write，G 每轮读至多 64 B。与 A 共用 CL 库，不能重新设置系统时钟。
- D 实现 protocol_feed 和 protocol_poll。后者负责半包超时和 usb_write 部分写。回调 app_state(mode,progress,board_ms())、app_frame(&frame,board_ms()) 或 app_brightness。输入先校验，STATUS 返回 board_ms、submitted、dropped、errors。errors 为驱动故障次数，含超时，不能当作原始总线 NACK 计数。
- E 提供 effect_render(Frame*,mode,progress,elapsed_ms)，模式 1–4 按 v1 顺序，每次写全帧。亮度由 G 统一缩放。
- F 首次调试必须显式设置非零亮度。0–100% 对应软件比例，首板 GCC 暂定最多 0x20，仅为低亮度验证策略。待 H 实测后评估，不能视为已验证的 USB 电流限制。

## 验证记录

60 秒跨毫秒回绕，3600 时隙，3600 提交，第 60000 ms 完成 3599 帧，下一次轮询完成最后一帧。另测四状态、默认黑帧、亮度、双缓冲、推流复制和 500 ms 熄灯、过载跳帧、驱动持续忙、初始化及发送超时。故障锁存至重新初始化，USB 继续轮询。实物 60 FPS、电流、温升、USB CDC、驱动恢复均待 H 和各模块实测。

## v0.2.0 · 首板联调

基线 58a4101，交付提交由 v0.2.0 标签定位。make check 通过，包含 2 项 CTest、18 项 pytest、A/B/C 模块、两种 USB 配置、虚拟串口、DFU 模拟、硬件快照及文档校验。首次 pytest 收集时新旧文件重名，已改名后重跑。未对实物重新烧录。H/B 接手对照复测，A/C 复核容量、SWD 与重连。见[调试指南](../../docs/AI_DEBUG_GUIDE.md)。

v0.2.0 发布后补测，固件提交 3612089。DFU 回读、CDC 和四次自检通过。扫描切换丢帧 7，后续稳定。H 接手目视复核。详见[首板记录](../../docs/first-light.md)。

## RevA 2026-12-19 · Matrix RGB3

Based on task/matrix 30b3b54. Only the matrix.bin PLUG effect applies this board's per-LED RGB gains after gamma, before global scaling. No temporal dithering. Raw USB frames and diagnostics bypass the table. Brightness 3/10/50 anchors use log interpolation with clamped ends. Default brightness remains 100 (GCC 32), so boot uses the 50% anchor. Recalibrate for another board or diffuser.

Source: tests/G/reva_rgb3.npy contains seven [64,3] arrays for 1/3/5/10/25/50/100%. Regenerate with Python + NumPy: python3 tests/G/generate_rgb3.py tests/G/reva_rgb3.npy. D1 first, channels R,G,B. First anchor pools 1/3/5 measurements, middle uses 10, last pools 25/50/100. Camera-derived relative prototype coefficients only.

make check passed. Host rgb3_vectors.c compared all 101 x 64 x 3 x 256 cases to floating point, <=1 PWM code deviation. Original image matched before programming. Matrix binary 17756 bytes SHA256 d38c44045502c102f9e5f9fbb35d08ec60920bbb13ed67e60a8522b7750f9620 verified by DFU readback.
