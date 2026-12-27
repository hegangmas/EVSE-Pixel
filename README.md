# EVSE Pixel · 家充 8×8 RGB 验证板

**RevA / v0.2.0 / 首板已点亮**　GD32F305RCT6 + IS31FL3733，USB-C 供电，目标 60 FPS。已在 58a4101 实测 DFU、CDC、RGB 和白平衡。v0.2.0 已在同一块板上完成烧录回读与 CDC 复测，四次自检均无开短路告警。默认 pixel.bin 完成板级初始化后休眠。USB、调光和检测使用独立的 [bench.bin 与电脑调试工具](docs/bench.md)。

|我要做什么|入口|
|---|---|
|使用 Pixel Lab 菜单栏应用跟踪 Codex 多会话|[macOS 构建与登录自启](host/FocusMac/)|
|打印白色 PLA 外壳（Case V3，推荐 6.7 mm 键帽）|[打印与装配](docs/hardware/Case-V3/)|
|打印横置黑白双色外壳（PIXEL LAB R4）|[A1 双盘工程与装配](docs/hardware/PixelLab-R4/)|
|分派工作|[10 份任务书](docs/archive/tasks/README.md) · [开发约定](AGENTS.md)|
|看硬件|[投板资料与来源](docs/hardware/README.md) · [原理图工程](docs/hardware/RevA/RevA.epro2) · [按网络标注的连接图](docs/hardware/RevA/schematic.pdf)|
|写程序|[架构](docs/architecture.md) · [协议](docs/protocol/v1.md) · [接口](shared/ports.h)|
|接收样板|[上电与验收](docs/bringup.md) · [测量记录](docs/measurements/template.csv)|

## 首板与交接

- [实测结果及固件摘要](docs/first-light.md) · [已知问题](docs/known-issues.md) · [研发复盘](docs/engineering-retrospective.md)
- [烧录、复测与 AI 调试指南](docs/AI_DEBUG_GUIDE.md) · [机器可读状态](docs/bench-status.json) · [白平衡预设](host/bench/white-balance.json)
- [下载两个版本和校验文件](https://github.com/hegangmas/EVSE-Pixel/releases/tag/v0.2.0)。继续联调选 v0.2.0-bench，旧版对照选 board-verified。默认不开灯，不自动烧录。

## Flash 分区对比（旧版 v0.3.0 vs OTA 分支）

| 模式 | `0x08000000` | `0x08004000` | `0x08020000` | `0x0803C000` | 烧录入口 |
|---|---|---|---|---|---|
| 旧版 `v0.3.0` | 裸应用（256 KiB） | — | — | — | `dfu.py --legacy`（仅回退） |
| 新版 OTA | Bootloader（16 KiB） | App（112 KiB） | Staging（112 KiB） | Meta（16 KiB） | 首装 `dfu.py` 合包，日常 `tools/ota.py` |

### OTA 发布产物

`make release` 从链接后的 ELF 重新导出 Bootloader、数字雨、壁炉和台架固件，在临时目录完成校验后逐文件替换。只发布 `make check` 成功的完整构建。首次安装需要 `factory-matrix.bin`、受控构建的合包摘要和独立 `bootloader.json`。日常升级使用同一次发布的应用与应用清单。清单用于检测文件损坏，须从可信构建获取。详见[烧录指南](docs/AI_DEBUG_GUIDE.md)。

## 本机启动

Apple Silicon Mac 需要 Xcode 命令行工具、Python 3.9–3.12、Make 和 curl。首次运行 make setup 安装项目内工具，Arm 工具链下载较大，已配置的主工作区可直接运行以下命令。

```sh
make check
open build/preview.html
```

make doctor 检查环境，make build 交叉编译到 build/arm，make sim 使用本机 C 编译器生成离线网页，make test 运行 CTest 与 pytest。预览是 32 帧、每帧 40 ms 的循环示例，采用与固件相同的 C 渲染函数。页面不连接实板。其他系统需自行在 PATH 提供 arm-none-eabi-gcc、objcopy、size 和 POSIX shell，尚未验证。

## 版本计划

- 0.1 离线构建、硬件追溯、映射、模拟器和并行契约。
- 0.2 首板 USB 与台架工具，SWD 回退待测。
- 0.3 四状态动效、命令行、帧推送和实测报告。
- 0.4 Studio 与面罩体验。量产移植另立评审。

首次连接样板前先完成硬件验收。编译结果不代表实测。
