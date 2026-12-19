# 台架交接 · 工程师与 AI

先读[状态快照](bench-status.json)、[已测记录](first-light.md)和[未决问题](known-issues.md)。先确认板号、操作者、供电和目标版本。协议没有版本或唯一身份查询，info 仅验证协议与状态。不能从串口名推断固件。默认只离线运行 make check。未经授权不要烧写、升级亮度或扫描。

## 本机工具与当前进度

最近一次实板运行 v0.2.0，四次自检均无告警，已关灯并请求恢复消影。继续调灯只用串口，无需重刷。下一步建议经授权以 5% 亮度确认扫描后的红色和白点。

本机 Homebrew 已安装 dfu-util 0.11。GUI 启动的终端可能缺少 Homebrew 路径。下面只影响当前会话，项目脚本通过 PATH 调用 dfu-util，须在同一会话运行。

~~~sh
export PATH="/opt/homebrew/bin:$PATH"
command -v dfu-util
/opt/homebrew/bin/dfu-util --version
python3 tools/flash/dfu.py --help
~~~

## 在仓库根目录运行

关闭其他串口工具和 SWD。用插拔前后设备列表确认目标，手工替换端口。以下是独立命令示例，按需求单条执行。测试输出逐行 JSON。

~~~sh
ls /dev/cu.usbmodem*
PORT=/dev/cu.usbmodem实际设备号
pixel_bench() { python3 -m host.bench.pixel --port "$PORT" "$@"; }
pixel_bench info
pixel_bench status
pixel_bench off
pixel_bench single --pixel 1
pixel_bench matrix
pixel_bench rgbw --duration 5 --repeat 2
pixel_bench deghost --repeat 2
pixel_bench open-short
~~~

单灯按红绿蓝白显示，matrix 逐行再逐列。deghost 为纯红先开后关。open-short 会短暂点亮全阵列，关灯后扫描。只有 done 的位图有效。失败保留日志并停止，避免循环重试。新版扫描前后的设置对照可在[交互控制台](bench.md)中依次执行 off、tune 10 100 100 100 1、scan、scan，再改最后一位为 0，等初始化完成后再扫两次，结束恢复 1。旧版保留作对照。

已确认负载允许后，再按需复现高一档测试。

~~~sh
pixel_bench waterfall --brightness 50 --duration 0.13
pixel_bench white-balance --brightness 50 --duration 5 --repeat 2
pixel_bench profile --profile warm-white-v1 --brightness 50
~~~

默认测试亮度 5%，duration 为每步秒数，repeat 为整组次数。最后一条仅预览 E。brightness 5 可单独设置当前亮度，关闭串口后固件可能复位输出。测试以原始增益开始（profile 默认 E），结束尝试关灯、设 5%、恢复原始增益和消影。断线后确认已熄灯，异常立即断电。状态差值含切换开销。记录板号、固件摘要、输入条件、命令、输出、观察和未测项，测量表放在 [measurements](measurements/template.csv)。

## macOS 首烧或回退

以下命令用于 OTA 首装合包。使用同一受控构建发布的独立 bootloader.json 及合包 SHA-256。回退旧版裸应用时将 --boot-manifest 及其路径替换为 --legacy。

按[上电检查](bringup.md)确认供电和芯片丝印。安装 brew install dfu-util。按住 SW1 BOOT，短按 SW2 RESET，再松开 BOOT。执行 dfu-util -l，核对唯一 28e9:0189、alt 0 Internal Flash、路径和序列号。选择已核对的发布文件，从可信 SHA256SUMS 取对应摘要，使用新的私有备份目录。

~~~sh
python3 tools/flash/dfu.py "$BIN" --boot-manifest build/arm/bootloader.json --path "$USB_PATH" --serial "$SERIAL" --sha256 "$SHA256" --archive "$BACKUP" --write
~~~

默认拒绝覆盖非空页。确需替换且已备份现有程序后，另选新目录并显式追加 --overwrite。before.bin 仅包含受影响的整页，末页尾部也可能被擦除。脚本仅适配本次 ROM 描述，不访问选项字节。校验失败停在 DFU，保留日志。看到 Verified 后松开 BOOT、短按 RESET，重新枚举 CDC。首烧时自动 leave 曾挂起，改用手动复位。回退选择 board-verified 文件并同样校验。该脚本已在本机完成一次从旧版到 v0.2.0 的写入和回读。每次仍须核对目标、授权和摘要。

## OTA 首次迁移、日常升级与回退（`integrate/ota-v0.3.0`）

- **分区**：`0x08000000` Bootloader (16 KiB) / `0x08004000` App (112 KiB) / `0x08020000` Staging (112 KiB) / `0x0803C000` Meta (16 KiB)。
- **首次安装（仅一次 DFU）**：`make check` 会生成独立应用清单 `build/arm/matrix.json` 与首装合包 `build/arm/factory-matrix.bin`（亦可手动 `python3 tools/package_ota.py --boot build/arm/bootloader.bin --boot-manifest build/arm/bootloader.json --app build/arm/matrix.bin --app-manifest build/arm/matrix.json --out build/arm/factory-matrix.bin --manifest build/arm/factory-matrix.json`），再用 `dfu.py` 写入 `factory-matrix.bin`（`dfu.py` 默认拒绝单应用，并自动备份和清除 `0x0803C000` 残留 `PENDING` 元数据页）。
- **日常升级（免按键有线 USB CDC）**：`python3 tools/ota.py build/arm/matrix.bin --manifest build/arm/matrix.json`（`--manifest` 为必填项，强制核对板型、类型、基址、完整长度、SHA-256、CRC32 与 OTA 能力标记；显示 8×8 进度条，重启后经 `0x24 OTA_INFO` 核对运行区 CRC32，超时或不一致返回非零退出码）。
- **回退 `v0.3.0` / 救援**：`Staging` 不保证保留上一版。若新应用无法启动，按住 BOOT 短按 RESET 进 ROM DFU，重刷 `factory-*.bin`，或显式加 `--legacy` 回退裸 `v0.3.0` 镜像。详见 [OTA 交付记录](archive/tasks/results/OTA.md)。
