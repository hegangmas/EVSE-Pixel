# OTA 集成与整改交付记录（`integrate/ota-v0.3.0`）

- **基线**：`main` / `v0.3.0`（`bf314e9`）
- **合入来源**：`task/ota`（`852ba66`），保留数字雨 Gamma 2.2 + 三档 RGB3 逐灯补偿（无时间抖动），保留壁炉自身暖色风格（`{100, 42, 22}`，不走 RGB3），原始 `STREAM` 推帧与诊断绕过 RGB3。
- **二次复核整改**：已逐项修复 [795fb6f 复核报告] 指出的全部 4 项问题，并补充自动化回归。暂未合入 `main`。

> 早期集成记录。当前实板结果及镜像摘要以 [RevA 实板验收](OTA-bench.md) 为准。

## 分区表（严格在 256 KiB 内）

| 区域 | 地址 | 大小 | 说明 |
|---|---|---:|---|
| Bootloader | `0x08000000` | 16 KiB | 永不自我擦写；校验、搬运、持久化 `INSTALLING` 状态、安全关灯 |
| App | `0x08004000` | 112 KiB | 运行固件（`Reset_Handler` 设 `VTOR` 并 `cpsie i`） |
| Staging | `0x08020000` | 112 KiB | USB CDC OTA 暂存区（不保证保留上一版） |
| Meta | `0x0803C000` | 16 KiB | `OtaMeta` 标志（`PENDING` → `INSTALLING` → 擦除/`0`）、长度、CRC32 |

## 二次复核 4 项问题修复说明

1. **回退模式严格拒绝 `0x08004000` 应用**：[tools/flash/dfu.py](../../../../tools/flash/dfu.py) 的 `legacy=True` 现强制要求 `0x08000200 <= pc < 0x08004000`，已拒绝 `matrix.bin`、`fireplace.bin`、`bench.bin`；仅放行旧版裸 `v0.3.0`。
2. **首装及救援自动备份并清除 `0x0803C000` 残留 `PENDING`**：[tools/flash/dfu.py](../../../../tools/flash/dfu.py) 在非 legacy 写入前读取并备份 `meta_before.bin`；若非全 `0xFF` 则擦写 `0x0803C000` 并回读断言 `meta_after.bin == 0xFF * 2048`，失败即中止，避免旧暂存包覆盖新装应用。不接触选项字节。
3. **跨重启持久 `INSTALLING` 状态防半擦写跳转**：[shared/flash_layout.h](../../../../shared/flash_layout.h) 与 [firmware/bootloader/boot.c](../../../../firmware/bootloader/boot.c) 在擦除 App 第 0 页前先通过 NOR `1→0` 将 `flags` 置为 `OTA_FLAG_INSTALLING`（`header_crc32` 不覆盖可变 `flags` 字）。下次重启若仍为 `INSTALLING` 且暂存损坏，返回 `BOOT_RECOVERY_TRAP`（绝不跳转半擦写 App）；若清 `Meta` 擦页与备用 `0` 写同时失败，同样返回 `BOOT_RECOVERY_TRAP`。
4. **OTA 能力标记与发布包清单校验**：[firmware/services/ota/ota.c](../../../../firmware/services/ota/ota.c) 内置 16 B `ota_cap_tag`（`PXOT`/`REVA`/`0x08004000`/`0x1000`）；[tools/ota.py](../../../../tools/ota.py) 强制校验该标记并支持 `--manifest` 核对板型、类型、基址、完整长度、SHA-256 与 CRC32，校验与发送共用同一份内存数据，已拒绝 `pixel.bin` 与截断镜像 `matrix.bin[:2048]`。
5. **RGB3 可选公共入口**：[firmware/services/scheduler/rgb3.h](../../../../firmware/services/scheduler/rgb3.h) 新增可选 `rgb3_apply_buffer()`（无时间抖动），仍仅 `PIXEL_BOOT_MATRIX` 的 `PLUG` 路径启用。

## 产物清单与 SHA-256（本次构建实测值）

| 文件 | 字节数 | SHA-256 | 用途 |
|---|---:|---|---|
| `build/arm/bootloader.bin` | 1,008 B | `686d8c9bb814ada8e22f6f9d0afc04d4d934dae7bc2d6efbd809d124b423e54e` | 16 KiB 引导程序（`0x08000000`） |
| `build/arm/matrix.bin` | 19,304 B | `1a66e6ba25ae246a5add596507c5dfbe3e1bb72fdc17d34a0b9cf33b3b15621d` | 数字雨 + RGB3 三档补偿（`0x08004000`，OTA 用） |
| `build/arm/fireplace.bin` | 17,952 B | `184c53045454a02387273de9118b922e5297661398f3e90c9d1bdfbead0021cc` | 默认壁炉暖色（`0x08004000`，OTA 用） |
| `build/arm/bench.bin` | 17,076 B | `43836afb5cc3041f02da627ddc6a64c618a734f54e3d5fa417387050b8ac1d1f` | 台架调试固件（`0x08004000`，OTA 用） |
| `build/arm/factory-matrix.bin` | 35,688 B | `129b937dfff35285abe3effaa2f32ce306e24b016a04ca71887e1dd80a69dfb1` | 首次安装完整镜像（DFU 写入 `0x08000000`） |

## 验证结果（离线模拟 vs 实板待测）

### 离线模拟与自动化回归（已通过）
- `make check`：2 CTest、22 pytest（含 `test_dfu_clears_stale_meta`、DFU/OTA 负例与 `OTA_INFO` CRC/超时退出码）、A/B/C/GPIO、`test_ota`、**`test_boot` 9/9 故障注入**（含半擦写后暂存损坏、擦元页与备用写双失败）、`test_matrix`、`check_rgb3.py`（`4,964,352` 组 `max_err=0.5127 <= 1.0`）、文档与向量校验全部通过。
- 镜像分类矩阵校验（7 类镜像 × 3 入口）：
  - `factory` → 仅 `factory=YES`
  - `matrix` / `fireplace` / `bench` → 仅 `ota=YES`（DFU `factory` 与 `legacy` 均拒绝）
  - `pixel` / `cut`（`matrix.bin[:2048]`） → 全部拒绝
  - `old`（模拟 `v0.3.0` 裸镜像 `pc=0x08000249`） → 仅 `legacy=YES`

### 首轮离线交付时的待测项
- 本次整改镜像的首装写入与分区回读（含残留 `0x0803C000` 元数据清除实测）；
- `matrix.bin`（含 RGB3）↔ `fireplace.bin` 双向有线 OTA 与 `0x24 OTA_INFO` 实板校验；
- 搬运中途真实断电重试恢复；
- `--legacy` 回退原版 `v0.3.0` 实板演练。

## 救援说明

`Staging` 不保证保留上一版固件。若新应用无法正常启动，按住 `SW1 (BOOT)` 并短按 `SW2 (RESET)` 进入 ROM DFU，使用 `dfu.py` 重刷已验证的 `factory-*.bin`（工具会自动备份并清除 `0x0803C000`），或显式加 `--legacy` 回退原版 `v0.3.0`。

## b59b1c3 后续修复 · 发布构建与引导程序

- 以受控构建产生的 ELF 为输入。移除从任意二进制直接生成清单的 --emit-app 命令。make release 暂存并验证整套文件后逐文件替换，make check 自动执行发布与回归。应在构建成功后分发同批次产物，清单不提供来源认证。
- 首装打包及 DFU 均须提供独立的 --boot-manifest build/arm/bootloader.json，验证真实复位范围、文件长度、摘要及合包填充。旧版 --legacy 和应用 OTA 参数保持不变。
- 在独立目录先跑 make check，将 matrix、bench、fireplace、bootloader 分别截至 17256、16948、17948、64 字节，再跑 make check。Ninja 未重新链接，五个二进制及五份清单与完整构建逐字节一致。手工打包也与自动产物一致。原固件摘要不变。
- 2 CTest、23 pytest、9 项引导故障模拟、RGB3 向量、12 个应用截断和 2 个引导截断场景通过。仅做离线验证，实板首装、双向升级、断电和回退仍待验收。
