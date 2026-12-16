# C · USB 虚拟串口

请在 EVSE-Pixel 的 task/C 独立工作区完成本任务。先读 README.md、AGENTS.md、docs/architecture.md、docs/protocol/v1.md 和 docs/hardware/README.md。按仓库当前接口开发。

**写入范围**　firmware/services/usb，另可写 tests/C/ 与 tasks/results/C.md。共享文件需要变更时向 G 提交接口建议。自带模块测试入口，未合并的依赖用模拟对象替代。

## 工作内容

实现 usb_poll/read/write，先写环形缓冲和模拟端点，待 A 固定 SDK 后接 USBFS CDC。处理 VBUS、断开重连、端点回压及合法 VID/PID 来源。

## 离线验收

测试 0、63、64、65、202 字节，环绕、部分写、断连复位。禁止依赖固定设备路径。

## 实板验收

依赖 A、H。在 Mac 记录枚举和 100 次往返、拔插恢复。区分 ROM 和应用串口。

## 交付

运行 `make check` 和本模块测试，提交独立分支。结果记录命令、版本、证据路径、未通过项和依赖。没拿到实板时标明待实测，禁止用模拟结果代替。未经设备负责人协调不占用或烧写样板。
