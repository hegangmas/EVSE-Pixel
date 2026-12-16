# H · 首板验证与测量

请在 EVSE-Pixel 的 task/H 独立工作区完成本任务。先读 README.md、AGENTS.md、docs/architecture.md、docs/protocol/v1.md 和 docs/hardware/README.md。按仓库当前接口开发。

**写入范围**　docs/measurements、tests/hardware，另可写 tests/H/ 与 tasks/results/H.md。共享文件需要变更时向 G 提交接口建议。自带模块测试入口，未合并的依赖用模拟对象替代。

## 工作内容

硬件工程师负责。按 bringup 清单登记两块板和调试器，准备限流电源、万用表和示波器，确认实装 BOM、J2 方向与首烧路径。

## 离线验收

到货前准备测量表、仪器量程、停测条件及逐灯记录模板，列出无法由软件观测的指标。

## 实板验收

先记录空片枚举再烧录。分级测各电源、峰值电流和温升，逐项签署，异常保留原始记录。

## 交付

运行 `make check` 和本模块测试，提交独立分支。结果记录命令、版本、证据路径、未通过项和依赖。没拿到实板时标明待实测，禁止用模拟结果代替。未经设备负责人协调不占用或烧写样板。
