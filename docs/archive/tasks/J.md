# J · Pixel Studio

请在 EVSE-Pixel 的 task/J 独立工作区完成本任务。先读 README.md、AGENTS.md、docs/architecture.md、docs/protocol/v1.md 和 docs/hardware/README.md。按仓库当前接口开发。

**写入范围**　host/studio，另可写 tests/J/ 与 tasks/results/J.md。共享文件需要变更时向 G 提交接口建议。自带模块测试入口，未合并的依赖用模拟对象替代。

## 工作内容

先用模拟设备实现网页点阵预览、播放暂停、进度、亮度和连接状态。最终通过 F 的本地 API 通信，限本机访问。

## 离线验收

离线可演示四个状态，清晰区分模拟、在线和失联，禁止将模拟帧率当作实测值。

## 实板验收

依赖 E、F、G。验证断线提示、重新选择设备及显示一致性。

## 交付

运行 `make check` 和本模块测试，提交独立分支。结果记录命令、版本、证据路径、未通过项和依赖。没拿到实板时标明待实测，禁止用模拟结果代替。未经设备负责人协调不占用或烧写样板。
