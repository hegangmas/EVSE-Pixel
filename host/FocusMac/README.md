# Pixel Lab 0.2.2 · 日常使用

应用位于 ~/Applications/Pixel Lab.app，当前用户登录后由 ~/Library/LaunchAgents/local.pixellab.menu.plist 启动。无需打开终端。程序没有 Dock 窗口。菜单栏图标随状态变化，数字是仍在提示或执行的会话数。点击图标时刷新列表，菜单打开期间列表固定，避免误选。

- 默认自动选择。优先级为等待回复、错误、刚完成、正在工作、待机。同级按会话文件最近更新时间选择。黑点标记当前提示的任务。
- 点击会话固定显示，勾选表示固定。固定时其他任务不会抢占。点“自动选择会话”解除固定并恢复亮灯。
- “暂时熄灯”保留状态监控。预览播放一轮约 49 秒，期间暂时覆盖真实提醒。提前结束可点“结束预览”回到自动。退出会尝试恢复板载 pattern 1。固定和熄灯只在本次运行有效。
- 菜单列出最近 10 个及最近两小时内更新的其他本地 Codex 会话。未索引标题的会话显示编号。读取 ~/.codex/sessions 下的事件及 session_index.jsonl 的标题，不上传。标题在菜单中可见，屏幕共享时请留意。
- 明确的等待事件最多保留 2 小时，失败 60 秒，完成 6 秒，无活动工作 120 秒回待机。依赖本地事件格式，无明确事件的弹窗和文字提问可能漏报。普通工具执行和明确补丁分别对应追逐和灯雨。未接入其他 AI 工具。
- 仅连接一块 EVSE-Pixel CDC 板，断开时继续跟踪会话。退出后可从个人应用目录重新打开。自启在登录时生效，不在登录前运行。依赖本机 /usr/bin/python3 和 Apple 命令行工具。应用内已打包本地 Python 模块。当前构建为本机签名，未公证。
- 如需禁用登录启动，先退出应用，再将 ~/Library/LaunchAgents/local.pixellab.menu.plist 移出 LaunchAgents 并重新登录。不要同时运行旧版 Focus 服务。

## 验证与维护

~/Library/Logs/PixelLab-status.txt 每约 10 秒覆盖一次，只含连接状态、发送速率、错误计数、会话数量和扫描错误类型。错误数为本次连接板端丢帧与错误之和。没有记录标题和正文。

## 从源码构建

在安装了 Apple 命令行工具的 Mac 上执行以下命令。构建会从仓库复制运行依赖，并按当前用户目录生成启动配置。

```sh
cd host/FocusMac
python3 -B Focus/test_manager.py
python3 -B Focus/test_live.py
bash build.sh
```

首次安装前退出旧版推流服务。将生成的 Pixel Lab.app 放入 ~/Applications，将 local.pixellab.menu.plist 放入 ~/Library/LaunchAgents，然后重新登录。也可直接打开应用临时使用。

菜单入口为 Menu.swift，状态管理入口为 Focus/manager.py。七种灯效采用 Focus v0.1 冻结参数，45% 全局亮度，目标 60 FPS，冰蓝光环周期 4.6 秒。应用图标源文件位于 Assets/PixelLab.png。

从 0.2.2 起，Focus 在每次连接后的首个亮灯帧前下发 light 45 和 tune 22 72 72 78 1，避免继承演示模式的颜色增益。仅改变运行时设置。协议不能读回原增益，退出时板载灯效可能沿用 Focus 增益，重启板子可恢复板载预设。
