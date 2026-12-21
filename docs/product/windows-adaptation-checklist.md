# Windows 适配改造清单

> 目的：让 Windows + 国产 AI 工具（DeepSeek / 千问等）的同事能跑通与 Mac 相同的开发流程：
> 克隆 → 装环境 → 构建 → 离线测试 → Studio（Mock/实板）→ OTA。
> 审计日期 2026-12-21，基于 `bad592e`。优先级 P0=不做就跑不通，P1=跑得通但难用/不安全，
> P2=推广体验。工作量为粗估（人日），不含真实 Windows 机器验证时间。

## 0. 现状审计结论

已经可移植、无需改动：

- 固件 C11 + CMake 交叉编译结构（`CMakeLists.txt`、`tools/arm.cmake` 本身平台无关）。
- Studio 后端纯 Python 标准库，`webbrowser` 打开页面在 Windows 正常。
- `requirements.txt` 已用 pip 版 cmake/ninja/pytest，Windows 有对应 wheel。
- 协议、AGENTS.md 约定、离线测试、MockDevice——推广的底子都在。

硬阻塞集中在四处：入口脚本、串口层、shell 测试、烧录工具。逐项如下。

## 1. P0 · 统一入口与环境安装

- [ ] 新增 `tools/dev.py` 跨平台入口：`setup / doctor / build / sim / test / check / studio / release`。
  Makefile 保留为 Mac/Linux 薄封装，内部转调 dev.py，避免两套逻辑漂移。（1–2 人日）
- [ ] `tools/setup.sh` 平台化：现写死 `Darwin-arm64`，其他平台直接报错。
  改为 dev.py 内按平台选择 Arm GNU Toolchain 13.3.Rel1 包
  （Windows 用 mingw-w64-i686 zip 包），统一 SHA256 校验；venv 路径区分
  `.venv/bin` 与 `.venv/Scripts`；pip 支持内网镜像配置（环境变量或配置文件）。
- [ ] 离线包选项：工具链 + wheels 打包放内网，同事无外网也能装。
  推广成败往往卡在第一步下载，这项建议与 P0 同批做。
- [ ] `CMakePresets.json`：`arm` / `host` 两套 preset，IDE（VS Code/Trae）与命令行共用。
- [ ] 主机编译器决策：`CMakeLists.txt` 的 `-Wall -Wextra -Werror` 是 GCC 风格，
  MSVC 不认。二选一并写进文档：(a) 统一要求 LLVM clang（winget 安装）；
  (b) 按编译器映射警告选项。倾向 (a)，与 Mac/Linux 行为一致。
- [ ] `doctor` 输出可操作诊断：缺什么、去哪装、装完怎么验证，而不是原始报错。

## 2. P0 · 串口层跨平台

- [ ] `host/lib/serial_v1.py` 改 pyserial 实现：现用 `fcntl/termios/tty`，
  Windows 上 import 即失败。pyserial 一套代码覆盖 COM 口与 `/dev/cu.*`。（约 1 人日）
- [ ] 端口枚举按 USB VID/PID 过滤（CDC 设备），替代 `/dev/cu.usbmodem*` glob；
  `host/lib/device_manager.py` 两处 glob 同步改造，自动重连要容忍 Windows
  COM 口重新枚举的延迟与口号变化。
- [ ] 文件锁替代 `fcntl.flock`：Windows 用 `msvcrt.locking` 或引入 filelock 包；
  保持“单进程占用设备”的现有语义。
- [ ] `requirements.txt` 增加 pyserial（注意与 Studio“零依赖”定位的取舍：
  Studio 后端仍零依赖，串口依赖只进 bench/device 层，文档中说明）。
- [ ] 各 CLI 的 `--port` 帮助文案平台化（示例同时给 `COM3` 与 `/dev/cu.usbmodem*`）：
  `tools/ota.py`、`host/bench/tune.py`、`host/bench/usb_bench.py` 等。

## 3. P0 · 测试脚本去 shell 化

- [ ] `tests/bsp/run.sh`、`tests/is31/run.sh`、`tests/usb/run.sh` 迁入 CMake/CTest
  或 dev.py 子命令；其中的 `cc` 直编、`cp`、heredoc Python、grep 断言都要换跨平台写法。
  （约 1 人日）
- [ ] Makefile 中 `cc` 直编的 ota-check 四个测试同样迁入 CMake。
- [ ] `tests/app_ota/test_bench.py` 用 `os.openpty` + `tty`，Windows 无此概念：
  改为 socketpair/管道重构，或在 Windows 上明确 skip 并在 CI 的 Linux/macOS 作业中保底。
  倾向重构，避免平台间测试覆盖不一致。
- [ ] `tests/app_ota/check_rgb3.py` 等调用自编译 exe 处处理 `.exe` 后缀
  （统一走 CMake 目标路径或 `shutil.which` 风格解析）。
- [ ] `sim` 产物路径 `build/host/sim` 在 Windows 为 `sim.exe`，dev.py 内处理。

## 4. P1 · 烧录与硬件工具

- [ ] DFU：`tools/flash/dfu.py` 依赖外部 `dfu-util`。Windows 需 dfu-util Windows 版
  + Zadig 给 DFU 设备（VID:PID 28e9:0189）装 WinUSB 驱动。写图文步骤进 bringup 文档；
  日常升级引导走 Studio 网页 OTA，绕开 DFU 驱动问题。
- [ ] `tools/flash/swd.py`：`system_profiler` 为 macOS 专有，Windows 分支改用
  J-Link 自带工具枚举；`JLinkExe` 在 Windows 为 `JLink.exe`，用 `shutil.which` 双名查找。
- [ ] USB CDC 驱动说明：Win10/11 内置 usbser，插上即出 COM 口，文档中写明预期现象
  与异常排查（设备管理器截图级说明）。
- [ ] `host/mac_status.py` 明确标注 macOS 专有；可选做 `win_status.py` 等价物（P2）。
- [ ] 相机抓拍流程（avfoundation）为 Mac 专有，文档标注；Windows 等价方案（ffmpeg dshow）P2。

## 5. P1 · CI 作为裁判

- [ ] CI 三平台矩阵（Windows / macOS / Linux）跑 `dev.py check`（无硬件部分），
  工具链缓存，固件与 Studio 产物留档。GitHub Actions 或公司内 CI 均可，
  关键是 Windows 作业真实存在——没有它，Windows 适配会持续回退。
- [ ] PR 模板要求贴 CI 结果；AI 改动的验收以 CI 为准，不以模型自述为准。

## 6. P2 · 文档与 AI 工具适配

- [ ] README 增加 Windows 快速开始：winget 装 Python/Git/LLVM，克隆，`dev.py setup`，
  `dev.py check`，`dev.py studio`；目标新机器 15 分钟内跑通。
- [ ] `.gitattributes` 补行尾规则（`*.sh/*.py/*.c/*.md text eol=lf`），
  文档提示 `core.autocrlf` 与长路径、中文路径注意事项；
  Python 入口统一 `PYTHONUTF8=1` 或显式 encoding，避免 GBK 控制台乱码/报错。
- [ ] `GEMINI.md` 中 `/opt/homebrew/bin/dfu-util` 等 Mac 专有路径改平台中立表述；
  按同事实际工具补入口文件（如 Trae rules、Continue/Cline 配置示例），
  内容统一指向 AGENTS.md，避免多份约定漂移。
- [ ] `.vscode/` 共享配置：CMake preset 选择、Python 解释器指向 .venv、常用 tasks
  （check/studio），Trae 等 VS Code 系 IDE 可直接复用。
- [ ] `tools/worktree.sh` 的符号链接在 Windows 需管理员权限，改 junction 或 dev.py 实现。
- [ ] 任务模板与提示词库：加灯效、改协议、跑检查、写结果报告四类标准提示词，
  让弱模型也有稳定下限。

## 7. 验收标准

- [ ] 一台干净 Windows 机器（或 VM）：克隆 → `dev.py setup` → `dev.py check` 全绿，
  全程不超过 15 分钟（不含工具链下载等待时单独记录）。
- [ ] Studio Mock 模式在 Windows 浏览器可用；实板插上后 COM 口被正确识别，
  连接、推帧、网页 OTA 全流程跑通。
- [ ] CI 三平台全绿，且故意引入一个 Windows 专有错误能被 Windows 作业拦下。
- [ ] Mac 现有流程不回归：`make check` 行为不变。

## 8. 顺序与粗估

| 批次 | 内容 | 粗估 |
|---|---|---|
| 第一批 | dev.py 入口 + setup 平台化 + CMakePresets + 编译器决策 | 2–3 人日 |
| 第二批 | pyserial 串口层 + 端口枚举 + 文件锁 | 1–2 人日 |
| 第三批 | 测试去 shell 化 + pty 重构 | 1–2 人日 |
| 第四批 | CI 三平台 + Windows 快速开始文档 | 1 人日 |
| 第五批 | 烧录驱动文档 + AI 工具入口 + 提示词库 | 1 人日 |

最大不确定性不在代码，而在验证：需要一台真实 Windows 机器和一块实板做全流程验收，
建议第一批完成时就找一位 Windows 同事试点，卡点直接回流成清单修复。
