# G · 应用调度与集成

请在 EVSE-Pixel 的 task/G 独立工作区完成本任务。先读 README.md、AGENTS.md、docs/architecture.md、docs/protocol/v1.md 和 docs/hardware/README.md。按仓库当前接口开发。

**写入范围**　firmware/application、firmware/services/scheduler、根 CMakeLists.txt、Makefile、shared/ports.h，另可写 tests/G/ 与 tasks/results/G.md。共享文件需要变更时向 G 提交接口建议。自带模块测试入口，未合并的依赖用模拟对象替代。

## 工作内容

负责共享接口变更与构建接入。实现 app_tick、双缓冲、状态机、亮度与电流上限、启动默认关灯、故障回退及统计。先用模拟时钟和假驱动。

## 离线验收

模拟 60 秒应产生 3600 个调度时隙，覆盖计时回绕、过载丢帧、推流超时关灯。分别记录提交和完成，不阻塞 USB。

## 实板验收

汇合 A–F，H 放行后检查 60 秒完成帧数、丢帧、功耗和温升，记录未达标原因。

## 交付

运行 `make check` 和本模块测试，提交独立分支。结果记录命令、版本、证据路径、未通过项和依赖。没拿到实板时标明待实测，禁止用模拟结果代替。未经设备负责人协调不占用或烧写样板。
