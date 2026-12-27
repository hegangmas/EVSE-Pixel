# FocusMac · Pixel Lab 0.2.1

基于 e85582d，随本提交交接给 macOS 应用维护者。包含七种灯效、Codex 多会话状态管理、菜单栏、登录启动配置生成和应用图标。待机采用 circle.dotted，思考采用像素环。未修改固件。

- make check 通过，包含 2 个 CTest 和 110 个 Python 测试。旧 BSP 构建缓存曾指向 tests/A，备份并重建后通过。
- 在 host/FocusMac 下运行 python3 -B Focus/demo.py、python3 -B Focus/test_live.py、python3 -B Focus/test_manager.py 均通过。覆盖 2952 帧、状态优先级、过期、固定、熄灯和预览。
- bash build.sh 构建、签名校验和启动配置语法检查通过。仓库版复用已有模块，不提交本地安装包和用户路径。
- 本次未重新烧录或安装。实际重新登录自启、长时间运行和多个真实授权弹窗同时出现仍待验证。
