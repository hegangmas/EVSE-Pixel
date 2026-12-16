# F · Mac 控制与设备锁

请在 EVSE-Pixel 的 task/F 独立工作区完成本任务。先读 README.md、AGENTS.md、docs/architecture.md、docs/protocol/v1.md 和 docs/hardware/README.md。按仓库当前接口开发。

**写入范围**　host/python、host/cli、tools/device，另可写 tests/F/ 与 tasks/results/F.md。共享文件需要变更时向 G 提交接口建议。自带模块测试入口，未合并的依赖用模拟对象替代。

## 工作内容

实现 Python CLI 的 list/info/status/clear/brightness/state/frame 与 JSON 输出，复用 v1。设备序列号或明确端口选板，串口和 SWD 经统一板号锁。提供模拟设备和退出码。

## 离线验收

模拟超时、忙、占用、拔插、错误 CRC。第二进程必须被拒绝，退出后可重新获取锁。

## 实板验收

依赖 C、D、G。记录双板选择、帧推送吞吐和重连。供 J 调用。

## 交付

运行 `make check` 和本模块测试，提交独立分支。结果记录命令、版本、证据路径、未通过项和依赖。没拿到实板时标明待实测，禁止用模拟结果代替。未经设备负责人协调不占用或烧写样板。
