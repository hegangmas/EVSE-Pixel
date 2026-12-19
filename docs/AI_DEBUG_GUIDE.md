# 台架交接 · 工程师与 AI

先读[状态快照](bench-status.json)、[已测记录](first-light.md)和[未决问题](known-issues.md)。先确认板号、操作者、供电和目标版本。协议没有版本或唯一身份查询，info 仅验证协议与状态。不能从串口名推断固件。默认只离线运行 make check。未经授权不要烧写、升级亮度或扫描。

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

按[上电检查](bringup.md)确认供电和芯片丝印。安装 brew install dfu-util。按住 SW1 BOOT，短按 SW2 RESET，再松开 BOOT。执行 dfu-util -l，核对唯一 28e9:0189、alt 0 Internal Flash、路径和序列号。选择已核对的发布文件，从可信 SHA256SUMS 取对应摘要，使用新的私有备份目录。

~~~sh
python3 tools/flash/dfu.py "$BIN" --path "$USB_PATH" --serial "$SERIAL" --sha256 "$SHA256" --archive "$BACKUP" --write
~~~

默认拒绝覆盖非空页。确需替换且已备份现有程序后，另选新目录并显式追加 --overwrite。before.bin 仅包含受影响的整页，末页尾部也可能被擦除。脚本仅适配本次 ROM 描述，不访问选项字节。校验失败停在 DFU，保留日志。看到 Verified 后松开 BOOT、短按 RESET，重新枚举 CDC。首烧时自动 leave 曾挂起，改用手动复位。回退选择 board-verified 文件并同样校验。脚本仅离线模拟过，首次实际使用需现场监督。
