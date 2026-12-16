# D · 设备协议解析

请在 EVSE-Pixel 的 task/D 独立工作区完成本任务。先读 README.md、AGENTS.md、docs/architecture.md、docs/protocol/v1.md 和 docs/hardware/README.md。按仓库当前接口开发。

**写入范围**　firmware/protocol，另可写 tests/D/ 与 tasks/results/D.md。共享文件需要变更时向 G 提交接口建议。自带模块测试入口，未合并的依赖用模拟对象替代。

## 工作内容

实现 protocol_feed 和响应编码，使用事件回调交付有效请求。以 shared/wire.py 为对照，不直接访问 USB 或 LED。与 G 约定队列容量，满时返回忙。

## 离线验收

逐字节、粘包、CRC 错、嵌入 PX、超长、半包超时、序号回绕，验证错误包不改变设备状态。

## 实板验收

依赖 C、F、G。回放相同测试向量并对照字节流。

## 交付

运行 `make check` 和本模块测试，提交独立分支。结果记录命令、版本、证据路径、未通过项和依赖。没拿到实板时标明待实测，禁止用模拟结果代替。未经设备负责人协调不占用或烧写样板。
