# B · LED 驱动

请在 EVSE-Pixel 的 task/B 独立工作区完成本任务。先读 README.md、AGENTS.md、docs/architecture.md、docs/protocol/v1.md 和 docs/hardware/README.md。按仓库当前接口开发。

**写入范围**　firmware/drivers/is31，另可写 tests/B/ 与 tasks/results/B.md。共享文件需要变更时向 G 提交接口建议。自带模块测试入口，未合并的依赖用模拟对象替代。

## 工作内容

实现 led_init、led_submit、led_poll。用模拟 bus 验证解锁、选页、使能、GCC、PG1 批量写和故障熄灯。封装 SDB 控制需求交 A。核对 ADDR 接地的 7 位地址和 IICRST，禁止重复映射。

## 离线验收

记录事务并按数据手册检查次序、长度、超时、NACK、恢复和缓冲生命周期。验证 0/191 寄存器边界。

## 实板验收

依赖 A、H。低电流逐点逐色，记录 192 路结果、单帧总线耗时与撕裂。

## 交付

运行 `make check` 和本模块测试，提交独立分支。结果记录命令、版本、证据路径、未通过项和依赖。没拿到实板时标明待实测，禁止用模拟结果代替。未经设备负责人协调不占用或烧写样板。
