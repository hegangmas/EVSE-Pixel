# B · LED 驱动（IS31FL3733）

基于 `task/G`（`a455e81`）在分支 `task/BC` 完成离线开发与验证，未修改 `shared/ports.h` 等共享文件，无公共接口变更建议。

## 交付范围

- `firmware/drivers/is31/is31.c`：实现 `led_init`、`led_submit`、`led_poll`、`led_disable`。
- `tests/B/test_is31.c`、`tests/B/run.sh`：模拟 I²C 总线与 SDB（`board_led_enable`）离线测试。

## 设计与硬件核对

- **7 位从机地址**：按 `docs/hardware/RevA/pinout.json` 核对 `U2` 引脚 43/44（`ADDR1`/`ADDR2`）均接地，7 位地址为 `0x50`。引脚 47（`IICRST`）经 `R8` 下拉至 `GND`，引脚 46（`SDB`）接 `PB0`（`LED_EN`），通过 A 的 `board_led_enable` 控制，未做重复映射。
- **初始化与时序**：`led_init` 非阻塞可重复轮询至 `OK`，保持 `SDB` 拉低完成解锁（`0xFE=0xC5`）→ 选页 PG0 开全矩阵 192 路（`0x00..0x17=0xFF`）→ PG1 清零 PWM（`0x00..0xBF=0x00`）→ PG3 置 `SSD=0`、`GCC=0x00`。
- **提交与关闭策略**：`led_disable` 幂等、立即拉低 `SDB` 且禁止自动重亮，在途事务仍由 `led_poll` 回收。`GCC=0` 时保持关闭；恢复输出时先写入完整 192 字节 PG1 PWM 帧，再写 PG3 `SSD=1` 与受限 `GCC` 并拉高 `SDB`。任意总线故障立即关闭输出并释放缓存所有权。

## 验证命令与结果

- `sh tests/B/run.sh`：通过（C11 `-Wall -Wextra -Werror`，覆盖未初始化保护、初始化 `BUSY`/NACK 重试与恢复、0/191 寄存器边界、首帧先装 PWM 再开 `SSD`/`SDB`、稳态单次 193 B 写、`led_disable` 幂等与在途回收、`bus_write` 忙不接管及 `bus_poll` 故障熄灯）。
- `arm-none-eabi-gcc`（13.3.1）单文件交叉编译及 `PIXEL_MODULES` 集成链接测试通过（`is31.o`: 1344 B text / 227 B bss）。
- `make check`：通过。
- 失败项：无。

## 待实测与交接

- **待实测（依赖 A、H）**：实板 I²C 400 kHz 波形、低电流逐点逐色点亮（核对 RGB 色序）、192 路通道与 60 FPS 单帧总线耗时及撕裂情况。
- **交接 G**：集成时将 `firmware/drivers/is31/is31.c` 加入 `PIXEL_MODULES` 即可。
