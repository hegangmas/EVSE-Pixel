# 统一环境守护进程（host/ambient）

板子插在 Mac 上时作为桌面环境灯：多个状态源产生信号，仲裁器按优先级
选一，渲染器以 20 fps 推帧，状态切换约 400 ms 交叉淡化。与充电显示
共用同一套语义语言（颜色=状态、节奏=紧迫度、柱高=进度）。

## 运行

```sh
python3 -m host.ambient                 # 连板运行，断连自动重连，Ctrl+C 退出
python3 -m host.ambient --mock          # 离线渲染冒烟（默认 2 秒）
python3 -m host.ambient set thinking    # 写 agent 状态（wrapper/hook 用）
python3 -m host.ambient set building --progress 0.5
python3 -m host.ambient set done
tools/check-with-light.sh               # make check 上灯（见 Wrapper 节）
tools/gemini-with-light.sh              # Gemini 会话上灯
```

## 架构

```
StateSource.poll(now) -> Signal | None      低频轮询（默认 0.5 s）
        |
Arbiter.decide(signals, now)                优先级 + ttl 过期
        |
CrossFader                                  状态切换 400 ms 交叉淡化
        |
ClockSource.modulate(frame)                 昼夜全局调制（夜间 ~15% 上限+暖移）
        |
send(frame)                                 串口 0x10 推帧 / Mock 计数
```

- `Signal(kind, state, priority, progress, ttl, timestamp, payload)`：
  priority 缺省由 state 推导；ttl 到期信号自动失效。
- 优先级：`error(100) > waiting_input(90) > done(80, 限时 3 s) >
  thinking/building(60) > system(20) > idle(10)`。
- 渲染器注册表：`register_renderer(state, fn)`，fn 为纯函数
  `(t_in_state, progress, payload) -> 192 字节帧`，可金帧测试。

## 内置状态源

| 源 | 说明 |
|---|---|
| `AgentStateFileSource` | 读 `~/.evse-pixel/agent-state.json`；缺失/损坏/未知状态/超过 30 s 未更新一律降级 idle，不崩溃 |
| `SystemSource` | 复用 `host.mac_status` 的 CPU/内存/温度采样与三柱渲染，作为 ambient 底噪；非 macOS 或采样失败时静默 |
| `ClockSource` | 昼夜调制而非独立画面：22:00–07:00 夜间上限约 15% 并暖移，两端 30 分钟渐变（与 v2 夜间语义一致） |

六个 agent 状态：idle 余烬微光、thinking 薄荷绿上行流动（2.4 s 周期）、
waiting_input 琥珀边框脉冲、done 暖白庆祝后稳态（上限 0.36）、
error 红色双闪、building 蓝柱高度=进度。

## 状态文件格式

```json
{"state": "thinking", "progress": 0.0, "updated_at": 1766448000.0}
```

`state` ∈ idle/thinking/waiting_input/done/error/building；
`progress` 0..1（building 用）；`updated_at` 为 Unix 秒。
写入应原子化（先写临时文件再 rename），`set` 子命令已如此实现。
长任务需周期性刷新 `updated_at`（建议每 10 s），否则 30 s 后降级 idle。

## Wrapper：让命令自己报状态

状态文件靠被监控方主动写，守护进程不猜进程。通用入口是
`wrap` 子命令：运行期间每 10 秒心跳刷新状态文件（否则超过
30 秒过期降级 idle，长构建中途灯就灭了），退出时按退出码写
`done`/`error`，并原样透传子进程退出码（信号杀死为 128+N，
命令不存在为 127，用户 Ctrl+C/SIGTERM 停掉的写 `idle` 不写
`error`）。Ctrl+C 留给子进程自己处理，wrapper 只在子进程真正
退出时结束。

```sh
tools/check-with-light.sh            # make check：building -> done/error
tools/gemini-with-light.sh           # Gemini 会话：thinking -> idle/error
python3 -m host.ambient wrap --state thinking -- <任意命令>
python3 -m host.ambient wrap --state building --progress 0.5 -- make check
```

两个现成脚本都在 `tools/`，额外参数透传给被包的命令。

限制，说清楚：

- Gemini wrapper 跟踪的是**整个会话**，不是单轮对话。等你输入
  时灯仍是 `thinking`，拿不到 `waiting_input`——那需要 Gemini
  自身的 hook，wrapper 层推断不出来（猜进程不可靠，见上）。
- 一个状态文件同一时刻只有一个写入者。后启动的 wrapper 接管
  灯，先启动的停止心跳且退出时不覆盖；手动 `set` 同样接管。
  同时跑构建和 agent 时，灯只跟最后启动的那个。
- `building` 的 progress 是固定值（脚本里 0.5），表示"在跑"，
  不是实测百分比。

AI agent 若有 hook，仍可直接用 `set` 写细粒度状态：开始思考
`thinking`，等用户输入 `waiting_input`，完成 `done`，失败
`error`；长任务记得周期刷新 `updated_at`。

## 加新状态源

1. 实现 `poll(now) -> Signal | None`（低频、无阻塞、异常自理；
   守护循环也会兜底捕获异常，坏源不拖垮整机）。
2. 若是新画面状态，用 `register_renderer` 注册纯函数渲染器，
   并在 `PRIORITY` 里给它定级（或在 Signal 里显式传 priority）。
3. 把源加入 `AmbientDaemon(sources=[...])`；会议/日历/音乐等
   后续源都按此接入，仲裁与淡化无需改动。
4. 补测试：仲裁顺序、ttl、降级路径、帧互异性。

## 打字热力图（--typing，默认关）

```sh
python3 -m host.ambient --typing
```

打字越快，Matrix 雨越密越快、雨头越亮；停打后约数秒衰减回系统
三柱底噪。优先级 `typing(40)`：盖过 system(20)，agent
thinking/building(60) 时让位。

隐私设计：只测节奏，不记内容。采样用 CoreGraphics 的
`CGEventSourceSecondsSinceLastEventType`，只读"距上次按键多少秒"
这一个时间间隔——不装事件监听、不读键码、不知道按了什么键。
热度模型：每次检测到按键热度 +0.08，指数衰减时间常数 6 秒，
封顶 1.0（约等于持续 125 键/分钟）。默认关闭，显式加
`--typing` 才开启；非 macOS 自动静默忽略。

## Codex / ChatGPT 桌面状态源（--codex，默认关）

```sh
python3 -m host.ambient --codex
```

原理：ChatGPT/Codex 桌面应用与 CLI 共用 `~/.codex`（`CODEX_HOME`
可覆盖），每个会话把事件逐行追加到
`sessions/YYYY/MM/DD/rollout-*.jsonl`。状态源尾随最近修改的
rollout（只扫近两天目录），把事件类型映射为灯状态：
任务开始/工具调用/推理 → `thinking`，审批请求类 →
`waiting_input`，任务完成 → `done`（3 秒后回 idle），错误类 →
`error`。`thinking` 超过 120 秒无新事件降级 idle（防崩溃残留）；
`waiting_input` 不超时，它本来就在等你。用户中断
（`turn_aborted`）立即回 idle。守护进程启动时回放文件尾部会按
文件最后写入时间回溯状态年龄，旧的完成/错误/被遗弃的审批不会
被当成刚发生重新亮起（回放的等待状态超过 2 小时视为遗弃）。

隐私设计：只读事件类型名。提取用正则只取每行的两个 `type`
字段（信封与 payload），消息正文不解析、不保存、不打印。
默认关闭，显式加 `--codex` 才读本地会话文件。

优先级与 agent 状态文件源同级（同一 PRIORITY 带），仲裁时
时间戳新者胜：同时用 Codex 和 wrapper 时，灯跟最近有动静的
那个。

失效风险：事件名是逆向 rollout 格式所得，不是官方 API。
Codex 升级改名后未知事件会被忽略、灯保持 idle，需要更新
`host/ambient/codex.py` 里的 `EVENT_STATE_MAP`（映射表集中
一处）。审批事件名在不同版本有变体，表里已尽量列全，但仍需
在真实桌面应用上验证。

## Antigravity 状态源（--antigravity，默认关）

```sh
python3 -m host.ambient --antigravity
python3 -m host.ambient --antigravity --antigravity-quota --codex --typing --inbox
```

原理：只读 `~/.gemini/antigravity` 与 `~/.gemini/antigravity-cli`
的 `conversation_summaries.db`（只取 conversation_id / status /
killed / last_modified_time / last_user_input_step_index 列），
`status=CASCADE_RUN_STATUS_RUNNING`、未 killed、5 分钟内有更新
才算活跃；再读对应 `conversations/<uuid>.db` 的 steps 步号与
gen_metadata / executor_metadata 的 protobuf 元数据，只按字段
tag/length 偏移定位模型名、取 gemini/claude 前缀归因，解析
失败计入 unknown 不乱归因。SQLite 以只读方式打开（有 WAL 时
可见、无 WAL 用 immutable，不在对方目录建 -wal/-shm），符号
链接拒绝，扫描节流 2 秒，任何异常降级为无信号。

边界，说清楚：**这个源只能给忙闲**。有活跃会话 → `thinking`
（与 Codex/wrap 同优先级带，时间戳新者胜，payload 带活跃会话
数与 gemini/claude/unknown 计数）；无活跃 → 无信号，让位给
系统/打字/idle，绝不假装 idle 抢占。它看不到
waiting_input / done / error——等审批、完成、失败要靠 hook
写状态文件或下面的事件投递箱补。元数据格式是逆向本地文件
所得（参考 TriBody-Agents 的同类做法），不是官方 API，
Antigravity 升级改 schema 后会静默降级为无信号，需要更新
`host/ambient/antigravity.py`。

隐私设计：不读对话正文、标题、凭据；session id 不出模块，
Signal 只带计数。默认关闭，显式加 `--antigravity` 才读。

`--antigravity-quota`（隐含 `--antigravity`）：后台线程每
60 秒跑一次 `agy usage --json`（找不到 agy 静默），只保留
归一化的剩余百分比（Gemini 池与 Claude/GPT 共享池各取
5 小时/周窗口较低者），以底行额度条叠加显示（见下）。
读数超过 150 秒显示未知（灰色），绝不编造或外推额度。

## 五类事件协议与投递箱（--inbox，默认关）

事件模型参考 TriBody-Agents 的遥测投递箱，按 8×8 灯语义
裁剪为五类。任何本地脚本/hook 把 JSON（单对象或数组）写进
`~/.evse-pixel/inbox/`，守护进程轮询摄入后归档到
`processed/`（保留最近 100 个，坏文件跳过计数不崩）。
写入辅助（原子写：唯一临时文件 + replace）：

```sh
python3 -m host.ambient --inbox            # 守护进程开启投递箱
python3 -m host.ambient emit '{"type":"decision","question":"Ship it?","options":["Yes","No"],"recommended":"Yes"}'
python3 -m host.ambient emit '{"type":"quota","role":"executor","remaining_pct":64,"burn_rate_pct_per_h":7.5}'
python3 -m host.ambient emit '{"type":"session","session_id":"S-01","role":"executor","status":"running"}'
python3 -m host.ambient emit '{"type":"dispatch","source":"hub","target":"executor","kind":"dispatch"}'
python3 -m host.ambient emit '{"type":"task","title":"Build CSV","owner":"executor","stage":"execute","progress":65}'
python3 -m host.ambient emit '{"type":"decision","decision_id":"D1","status":"resolved"}'
```

每类事件可带 `timestamp`（Unix 秒或 ISO-8601，缺省为摄入
时刻）与 `source`（来源标识）。字段与过期策略：

| 类 | 关键字段 | 过期 |
|---|---|---|
| quota | role / remaining_pct（null=未知）/ burn_rate_pct_per_h / resets_at | 超 150 s 未更新 → 未知 |
| session | session_id / role / status | running 需 5 分钟内心跳；非 running 立即移除 |
| dispatch | source / target / kind（dispatch/receipt/consult） | 瞬时动画事件，保留 5 s |
| task | title / owner / stage / progress（0..1 或 0..100） | 完成移除；1 小时无更新过期 |
| decision | question / options / recommended / decision_id | 未解决不失效；status=resolved 移除 |

事件到灯的映射（集中在 `host/ambient/events.py` 的
`map_events` / `event_overlay`）：

- **decision 未解决 → `waiting_input`**（最高 agent 优先级）；
  积压 >1 时内圈顶行亮计数点。
- **session running → `thinking`**，payload 带并行会话数。
- **task 进行中 → `building`**，柱高 = progress。
- **quota → 叠加层，不抢占状态**：底行额度条，宽度 = 剩余
  比例，颜色绿→黄→红；未知画两颗暗灰像素（不是零、不是满）。
- **dispatch → 叠加扫光动画**：亮柱 0.8 秒横扫（receipt
  反向），不抢占状态。

未知语义：额度曾经已知、后来过期（或被显式报为 null），且
没有其他活跃信号时，灯显示**灰色慢呼吸 `unknown`**（优先级
25，盖过 system 底噪、让位 typing 与 agent 状态），与 idle
暖色余烬明确可区分——监工设备宁可说"不知道"，不假装空闲。

隐私设计：事件不含消息正文；decision 的 question、task 的
title 只存在于本机投递箱与守护进程内存，灯上只显示计数与
进度。投递箱默认关闭，显式加 `--inbox` 才摄入。

## 双 Agent 分区显示（--codex --antigravity 同时启用）

两个 agent 源同时启用时自动进入分区模式；只启用一个时保持
整屏单赢者行为不变。

```sh
python3 -m host.ambient --codex --antigravity --antigravity-quota --typing
```

- **分区**：左 4 列 Codex、右 4 列 Antigravity，中间两列压暗
  作分隔缝。身份色（配色 B）：Codex 天蓝 `(50,160,255)`、
  Antigravity 品红 `(240,80,200)`，只染 thinking / idle /
  building 的主体色调；waiting 琥珀、error 红、done 暖白保留
  状态语义不染色。done 在半区内铺满，不只亮中心。某区无信号
  时显示该区身份色的余烬微光。
- **整屏接管**：任一区 waiting_input / error，或 decision 事件
  的 waiting、非分区源的 done/error/waiting，整屏渲染该状态
  （error > waiting，同级新者胜，decision 积压计数点保留）；
  接管结束自动回分区。需要你介入时不用先分辨是哪一边。
- **会话计数点**：顶行每区最多 3 颗白点表示并行会话数
  （源 payload 的 `sessions`；Antigravity 有计数，Codex 源
  目前只跟最新一条 rollout、无计数则不画）。
- **额度条分区**：底行左右各 4 格显示各自额度，降饱和压暗
  （绿 `(70,150,95)` / 黄 `(190,140,45)` / 红 `(200,55,45)`，
  亮段约 0.56 强度、轨道约 0.06），退到背景、变黄变红才
  被注意到。Antigravity 额度来自 `--antigravity-quota`；
  Codex 源不解析 rate_limits（只读事件类型名），左区额度可
  由投递箱 quota 事件补入（通用额度填没有数据的那一区）；
  无数据不画，过期画暗灰未知。
- **dispatch 扫光**在分区模式下左区扫到右区（receipt 反向），
  表示派单传球。交叉淡化在分区合成后统一做，夜间调制作用
  于合成帧。typing / system 底噪在分区模式下让位（两区余烬
  即背景），不再整屏显示。
