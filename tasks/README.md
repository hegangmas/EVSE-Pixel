# 并行任务分派

第一批建议 A、B、C、D、E、F 同时开始，G 负责接口与合并，H 同步准备仪器，I 独立验收，J 可先用假设备。人手有限时优先 A、B、F、H，随后 C、D、G。每项只交给一个写入者。

|任务书|负责范围|
|---|---|
|[A · 启动与板级驱动](A.md)|firmware/startup、firmware/linker、firmware/platform、firmware/bsp、third_party/gd32、tools/flash|
|[B · LED 驱动](B.md)|firmware/drivers/is31|
|[C · USB 虚拟串口](C.md)|firmware/services/usb|
|[D · 设备协议解析](D.md)|firmware/protocol|
|[E · 四种灯效与渲染](E.md)|firmware/effects、firmware/graphics、assets、tests/visual|
|[F · Mac 控制与设备锁](F.md)|host/python、host/cli、tools/device|
|[G · 应用调度与集成](G.md)|firmware/application、firmware/services/scheduler、根 CMakeLists.txt、Makefile、shared/ports.h|
|[H · 首板验证与测量](H.md)|docs/measurements、tests/hardware|
|[I · 独立验收与回归](I.md)|tests/integration、tools/ci|
|[J · Pixel Studio](J.md)|host/studio|

## 分发方式

在主仓库运行 `sh tools/worktree.sh A`，将字母换为任务编号。脚本从最新 origin/task/G 创建尚不存在的任务分支和独立目录（已存在的 A、G 不重复创建）。通过 WORKTREE_ROOT 指定根目录，离线时用 PIXEL_BASE 显式指定已有集成提交，打印路径。把该路径及对应任务书发给同一台 Mac 上的 AI。不同电脑使用独立克隆和同名分支，先执行 make setup。未配置远程时可用 git bundle 传递提交。

同机工作区共享已装工具，只读使用，build 目录各自独立。任务负责人提交模块、测试、结果。G 先合并 A，接入 B、C，再合并 D、E、F 和调度，I 复测，H 确认实板记录。J 独立交付。各任务可先交离线结果。
