# E · 四种灯效与渲染

请在 EVSE-Pixel 的 task/E 独立工作区完成本任务。先读 README.md、AGENTS.md、docs/architecture.md、docs/protocol/v1.md 和 docs/hardware/README.md。按仓库当前接口开发。

**写入范围**　firmware/effects、firmware/graphics、assets、tests/visual，另可写 tests/E/ 与 tasks/results/E.md。共享文件需要变更时向 G 提交接口建议。自带模块测试入口，未合并的依赖用模拟对象替代。

## 工作内容

在标准 C 中实现插枪、等待、充电、结束。按绝对毫秒和进度渲染完整 Frame，保留 demo_render。输出固定时刻样帧和预览，不调用板级接口。

## 离线验收

0、50、100% 进度，计时回绕、状态重入、首尾连续性和确定性测试。提供对比动画。

## 实板验收

依赖 B、G。RevA-02 对照面罩调色，核对方向、闪烁、亮度和观感。

## 交付

运行 `make check` 和本模块测试，提交独立分支。结果记录命令、版本、证据路径、未通过项和依赖。没拿到实板时标明待实测，禁止用模拟结果代替。未经设备负责人协调不占用或烧写样板。
