# I · 独立验收与回归

请在 EVSE-Pixel 的 task/I 独立工作区完成本任务。先读 README.md、AGENTS.md、docs/architecture.md、docs/protocol/v1.md 和 docs/hardware/README.md。按仓库当前接口开发。

**写入范围**　tests/integration、tools/ci，另可写 tests/I/ 与 tasks/results/I.md。共享文件需要变更时向 G 提交接口建议。自带模块测试入口，未合并的依赖用模拟对象替代。

## 工作内容

独立建立干净检出构建、协议异常样本、映射核对和测试报告。按飞针记录反算角点，不复用被测映射算法。

## 离线验收

故意改动一处映射、CRC、Gerber 摘要，证明测试能失败。仅在临时副本操作。

## 实板验收

依赖 A–H。抽查原始测量和版本，输出可复现缺陷、阻塞项和放行建议。

## 交付

运行 `make check` 和本模块测试，提交独立分支。结果记录命令、版本、证据路径、未通过项和依赖。没拿到实板时标明待实测，禁止用模拟结果代替。未经设备负责人协调不占用或烧写样板。
