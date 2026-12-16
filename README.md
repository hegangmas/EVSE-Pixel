# EVSE Pixel · 家充 8×8 RGB 验证板

**RevA / 台架联调 / 待实板验证**　GD32F305RCT6 + IS31FL3733，USB-C 供电，目标 60 FPS。样板待验证。默认 pixel.bin 完成板级初始化后休眠。USB、调光和检测使用独立的 [bench.bin 与电脑调试工具](docs/bench.md)。

|我要做什么|入口|
|---|---|
|分派工作|[10 份任务书](tasks/README.md) · [开发约定](AGENTS.md)|
|看硬件|[投板资料与来源](docs/hardware/README.md) · [原理图工程](docs/hardware/RevA/RevA.epro2) · [按网络标注的连接图](docs/hardware/RevA/schematic.pdf)|
|写程序|[架构](docs/architecture.md) · [协议](docs/protocol/v1.md) · [接口](shared/ports.h)|
|接收样板|[上电与验收](docs/bringup.md) · [测量记录](docs/measurements/template.csv)|

## 本机启动

Apple Silicon Mac 需要 Xcode 命令行工具、Python 3.9–3.12、Make 和 curl。首次运行 make setup 安装项目内工具，Arm 工具链下载较大，已配置的主工作区可直接运行以下命令。

```sh
make check
open build/preview.html
```

make doctor 检查环境，make build 交叉编译到 build/arm，make sim 使用本机 C 编译器生成离线网页，make test 运行 CTest 与 pytest。预览是 32 帧、每帧 40 ms 的循环示例，采用与固件相同的 C 渲染函数。页面不连接实板。其他系统需自行在 PATH 提供 arm-none-eabi-gcc、objcopy、size 和 POSIX shell，尚未验证。

## 版本计划

- 0.1 离线构建、硬件追溯、映射、模拟器和并行契约。
- 0.2 厂商启动库、SWD、USB、LED 单灯。首烧前由硬件负责人放行。
- 0.3 四状态动效、命令行、帧推送和实测报告。
- 0.4 Studio 与面罩体验。量产移植另立评审。

首次连接样板前先完成硬件验收。编译结果不代表实测。
