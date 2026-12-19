# OTA 集成与整改交付记录（`integrate/ota-v0.3.0`）

- **基线**：`main` / `v0.3.0`（`bf314e9`）
- **合入来源**：`task/ota`（`852ba66`），保留数字雨 Gamma 2.2 + 三档 RGB3 逐灯补偿（无时间抖动），保留壁炉自身暖色风格（`{100, 42, 22}`，不走 RGB3），原始 `STREAM` 推帧与诊断绕过 RGB3。
- **状态**：离线整改与自动化测试全部通过，待 Codex 独立复核及实板验收（暂未合入 `main`，未对实板重新烧录）。

## 分区表（严格在 256 KiB 内）

| 区域 | 地址 | 大小 | 说明 |
|---|---|---:|---|
| Bootloader | `0x08000000` | 16 KiB | 永不自我擦写；校验、搬运、安全关灯 |
| App | `0x08004000` | 112 KiB | 运行固件（`Reset_Handler` 设 `VTOR` 并 `cpsie i`） |
| Staging | `0x08020000` | 112 KiB | USB CDC OTA 暂存区（不保证保留上一版） |
| Meta | `0x0803C000` | 16 KiB | `OtaMeta` 标志、长度、CRC32 |

## 逐项整改对应

### P0-1 · 首次安装与后续升级隔离
- [tools/flash/dfu.py](../../tools/flash/dfu.py)：默认 `validate()` 仅放行 **Bootloader+App 首装合包**（校验 `0x08000000` 引导向量严格 `< 0x08004000` 且 `0x08004000` 应用向量合法），**已拒绝** `matrix.bin`、`fireplace.bin` 等单应用及旧版裸镜像；旧版 `v0.3.0` 回退需显式 `--legacy`。不接触选项字节。
- [tools/package_ota.py](../../tools/package_ota.py)：新增首装打包与 manifest 生成脚本，校验板型（`RevA`）、地址、长度、两套向量与 SHA-256。
- [tools/ota.py](../../tools/ota.py)：严格拦截错板型/旧版裸应用（`pc < 0x08004000`）、非 Thumb 奇地址、截断（`< 256 B`）、超长（`> 112 KiB`）及异常 SP。

### P0-2 · 安装失败与断电恢复
- [shared/flash_layout.h](../../shared/flash_layout.h)、[firmware/bootloader/boot.c](../../firmware/bootloader/boot.c)：引入 `BootStatus`（`BOOT_APP_OK` / `BOOT_SAFE_OLD_APP` / `BOOT_RECOVERY_TRAP`）与 `OTA_FLAG_INSTALLED`（`0x00000000` NOR `1→0` 回退）。
  - 暂存 CRC32/向量校验失败时不触碰旧 App（`BOOT_SAFE_OLD_APP`）；
  - App 擦写或全包回读校验失败时保留 `PENDING` 与 `Staging`，进入 `boot_trap()` 关灯停机（**绝不跳转半擦写 App**）；
  - 清除 `Meta` 擦页失败时回退将 `flags` 写 `0`（避免每次重启无限重擦 App）。
- [tests/G/test_boot.c](../../tests/G/test_boot.c)：7/7 故障注入场景通过（正常启动、暂存损坏、坏向量、擦除失败、写入中断后上电重试恢复、回读不一致、清标记失败防重擦）。

### P1 · 升级确认、灯效与自动化测试
- 新增只读协议 `0x24 OTA_INFO`：重启重连后实时计算运行区 `OTA_APP_BASE` 的 CRC32；[tools/ota.py](../../tools/ota.py) 对超时或 CRC 不匹配均返回非零退出码，严格区分“传输已提交”与“新版本启动并校验通过”。
- `Makefile` 新增 `ota-check` 并接入 `make check`，自动执行 `test_ota`、`test_boot`、`test_matrix` 及 `rgb3_vectors`（`tests/G/check_rgb3.py` 纯标准库全量断言 `4,964,352` 组，`max_err = 0.5127 <= 1.0`）。
- 新增 `tests/G/test_ota_tools.py` 覆盖首装打包、DFU 拒绝单应用、OTA 负例与超时/错 CRC 退出码。

## 产物清单与 SHA-256

| 文件 | 大小 | SHA-256 | 用途 |
|---|---:|---|---|
| `build/arm/bootloader.bin` | 952 B | `7d054a788d663aeed5161562c4aac2d2e5ae1f97dcbac86eacda94fc8c53aaea` | 16 KiB 引导程序（`0x08000000`） |
| `build/arm/matrix.bin` | 19,284 B | `aa912def281267362066e774928cd26a7c8a5663df242e7a2f28f1351f03fb59` | 数字雨 + RGB3 三档补偿（`0x08004000`，OTA 用） |
| `build/arm/fireplace.bin` | 17,824 B | `a3e74b47d04a9f816ae7118348cbe2c0ba24cbc469c6efa85ab5891a9964f745` | 默认壁炉暖色（`0x08004000`，OTA 用） |
| `build/arm/bench.bin` | 16,948 B | `c7eef83a2b83ce1f2ab89e6020e0ae4f49fe39a698add58fded4139633fee648` | 台架调试固件（`0x08004000`，OTA 用） |
| `build/arm/factory-matrix.bin` | 35,668 B | `0a1ae256809c333896588559352bd08b9d9097561601af39c2644ad51e8319a6` | 首次安装完整镜像（DFU 写入 `0x08000000`） |

## 复现命令与结果

- `make check`：全部通过（2 CTest、21 pytest、A/B/C/GPIO/OTA/Bootloader 7 项故障注入/Matrix/RGB3 全量校验/文档与向量校验）。
- DFU 负例复现脚本：`matrix.bin` 与 `fireplace.bin` 均被 `dfu.validate()` 拒绝（`invalid bootloader vectors at 0x08000000`）。

## 待实板验收与救援说明

- **待实测**：本次整改镜像的实板首装与分区回读、`matrix.bin`（含 RGB3）↔ `fireplace.bin` 双向 OTA + `0x24 OTA_INFO` 实板校验、搬运中途断电上电恢复、以及 `--legacy` 回退 `v0.3.0` 演练。
- **救援方式**：`Staging` 不保证保留上一版固件。若新应用无法正常启动，按住 `SW1 (BOOT)` 并短按 `SW2 (RESET)` 进入 ROM DFU，使用 `dfu.py` 重刷已验证的 `factory-*.bin`（或带 `--legacy` 回退 `v0.3.0`）。
