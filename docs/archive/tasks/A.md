# A · 启动与板级驱动

请在 EVSE-Pixel 的 task/A 独立工作区完成本任务。先读 README.md、AGENTS.md、docs/architecture.md、docs/protocol/v1.md 和 docs/hardware/README.md。按仓库当前接口开发。

**写入范围**　firmware/startup、firmware/linker、firmware/platform、firmware/bsp、third_party/gd32、tools/flash，另可写 tests/A/ 与 tasks/results/A.md。共享文件需要变更时向 G 提交接口建议。自带模块测试入口，未合并的依赖用模拟对象替代。

## 工作内容

实现 board_init、board_ms、bus_write、bus_poll。接入官方 GD32F30x CL 启动和 CMSIS，登记来源与许可，替换临时向量表。25 MHz 输入，推导 USB 48 MHz、SysTick、I²C0 PB6/7 和 PB0 默认关闭。提供只读设备探测、显式选板的 SWD 烧录入口，调查 ROM USB 工具。

## 离线验收

独立最小 ELF 和 map，检查栈顶、向量、时钟失败回退、I²C 忙及超时。给 C 提供时钟和中断清单。

## 实板验收

H 放行后实测时基、USB 枚举、SWD 恢复、400 kHz 波形。禁止改写保护位。

## 交付

运行 `make check` 和本模块测试，提交独立分支。结果记录命令、版本、证据路径、未通过项和依赖。没拿到实板时标明待实测，禁止用模拟结果代替。未经设备负责人协调不占用或烧写样板。
