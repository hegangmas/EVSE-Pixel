# RevA 硬件基准

**下单文件**　项目负责人确认使用 [gd32-rgb8x8-reva-thermal-out-gerber.zip](RevA/gd32-rgb8x8-reva-thermal-out-gerber.zip)。SHA-256 为 `a9c44fc5b669d43409a5540b936f7d1e8bfe7357a35b4f76668131d3e6273ff7`。四层，48×62 mm，顶面装配。顶层阻焊经过独立修订。U2 四个外移散热孔，旧八孔方案停用。不要用 EDA 重新导出的 Gerber 替换生产包。

- [RevA.epro2](RevA/RevA.epro2) 是归档 fab/gd32-rgb8x8-reva-thermal-out.epro2 的副本，含 CTRL_USB、RGB_8x8 和 PCB。原生原理图在此打开。
- [连接图 PDF](RevA/schematic.pdf) 由 PCB 焊盘及网络重绘，按控制、外围、矩阵分三页，并非原生原理图打印件。[顶面定位图](RevA/placement.png) 仅标器件和焊盘。
- [BOM](RevA/BOM.csv) 和 [CPL](RevA/CPL.csv) 分别取自归档 jlink-bom、power-cpl，供设计参考。实际替代料以订单和实物为准。
- [引脚](RevA/pinout.md) · [全部网络](RevA/pinout.json) · [像素表](RevA/pixel-map.csv) · [校验清单](RevA/manifest.json)。release.json.gz 来自 work/thermal-out。复建时在仓库根执行 `gzip -dc docs/hardware/RevA/release.json.gz > build/release.json` 后执行 `.venv/bin/python tools/hardware.py build/release.json`，仅在独立复核分支进行。
- 自动检查原理图位号集合和关键值、PCB 设计与快照的焊盘网络。make test 对照订单包中的飞针数据验证坐标、网络及未连接端点。此检查不覆盖实际蚀刻、焊接或完整原理图 ERC。

## 接线与映射

PB0 控制 LED_EN，PB6/7 接 SCL/SDA。U2 VIO 3V3，ADDR1/2 接地。PA9 经 R13 10 kΩ 检测 VBUS，PA11/12 为 USB DM/DP，R11/R12 49.9 Ω。Y1 25 MHz，C13/C14 各 18 pF。USB 时钟目标 48 MHz，PLL、时钟切换失败与 ROM 启动由 A 实测。SW1 为 BOOT0，SW2 为 NRST。

顶面朝向观察者，Type-C 在下。D1 左上，D8 右上，D57 左下，D64 右下。4 脚为 A 共阳，1/2/3 对应 S 组 RGB，色序待逐灯确认。PG1 偏移为 (SW−1)×16+CS−1。D1 的 RGB 为 0、16、32，D64 为 159、175、191。应用始终按像素顺序提交。

## 厂商资料

[GD32F305xx Rev 3.1](datasheets/GD32F305xx-3.1.pdf) · [兆易创新原文](https://www.gd32mcu.com/data/documents/datasheet/GD32F305xx%20Datasheet_Rev3.1.pdf)。表 2-1 的 RC 型为 256 KiB Flash、96 KiB SRAM。

[IS31FL3733 Rev G](datasheets/IS31FL3733-G.pdf) · [Lumissil 原文](https://www.lumissil.com/assets/pdf/core/IS31FL3733_DS.pdf)。第 15 页为 PWM 地址图。资料版权归厂商，内部查阅。灯珠按 BOM 的 SZYY1615RGB-B、C3029071 复核实装版本和脉冲条件。
