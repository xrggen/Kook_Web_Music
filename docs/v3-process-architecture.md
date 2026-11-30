# V3 三进程架构设计

本设计约束 Windows Edge 桌面版的**三个常驻应用进程**。快捷方式启动守护进程；守护进程创建服务进程和 Cloud 进程。守护进程是这棵进程树的根，因此严格说是“一个主进程、两个子进程”，运行时对应用户要求的三个独立职责。WebView2 自身和 FFmpeg 可能创建系统辅助进程；“三进程”指本应用的三个长期角色，不是任务管理器里绝对只有三个 PID。三平台音乐能力仍作为服务进程内的模块，不恢复独立的网易云/QQ API 服务。

## 角色与唯一责任

| 角色 | 拥有 | 不拥有 |
| --- | --- | --- |
| **守护进程 Guardian** | 单实例、桌面窗口/托盘、启动与停止、进程句柄、健康监测、退避和重启预算、受控管理指令、进程级诊断 | 音乐平台登录态、播放队列内容、KOOK 指令业务、Cloud Agent Token 或 WSS 会话 |
| **服务进程 Service** | 本地 Web `127.0.0.1:18473`、登录和权限、KOOK Bot 与指令、三平台 Python Provider、频道队列、FFmpeg 解码/编码与 RTP 输出、用户/平台数据、自身创建的 FFmpeg 子进程 | Cloud WSS 连接、Cloud Token 持久化、任意进程管理权限 |
| **Cloud 进程 CloudBridge** | Edge Agent 身份、WSS 连接与重连、心跳、Cloud 状态上报、远程命令接收/结果回传、Relay 结果去重、Cloud 配置和 Agent Token 存储 | 本地播放状态的权威副本、音乐平台 Cookie、Web 用户数据库、FFmpeg 或 KOOK 指令执行 |

“守护进程响应指令”限定为**应用管理指令**，例如查看状态、启动、停止或重启本实例的服务/Cloud 进程、打开控制台与导出脱敏诊断；不接受任意 shell 命令。KOOK `/ping`、播放控制和已有 `/脱离卡死` 的业务恢复仍由服务进程接收并执行。Cloud 进程只转发经过协议校验的远程业务动作；不能直接调用守护进程的进程管理接口。

```mermaid
flowchart LR
    User["快捷方式 / 托盘管理指令"] --> G["Guardian：窗口与监督"]
    G -->|创建、健康、停止| S["Service：Web / Bot / 三平台 / 播放"]
    G -->|创建、健康、停止| C["CloudBridge：WSS / 上报 / RPC"]
    Window["WebView2 窗口"] -->|127.0.0.1:18473| S
    Kook["KOOK 文字频道"] --> S
    C <-->|受限本机 IPC| S
    C <-->|Relay v1 WSS| Remote["Cloud 控制面"]
    S --> Media["FFmpeg 辅助进程"]
    S --> Providers["内建网易云 / QQ / Bilibili Provider"]
```

一个已冻结的应用可用显式角色参数启动 `KookMusic.exe --role=guardian|service|cloud`，只由守护进程创建后两种角色，不经 `cmd.exe`、`npm` 或 Node API 启动器。角色参数不包含凭据。Windows 冻结环境若使用 Python `multiprocessing`，入口必须按 PyInstaller 要求调用 `freeze_support()`，避免子进程重复进入 GUI 启动路径。[PyInstaller 多进程说明](https://pyinstaller.org/en/latest/common-issues-and-pitfalls.html)。

## 启动与正常退出

```mermaid
sequenceDiagram
    participant U as 用户
    participant G as Guardian
    participant S as Service
    participant C as CloudBridge
    participant R as Cloud Relay
    U->>G: 双击启动
    G->>G: 获取单实例锁、建立 IPC、检查配置
    G->>S: 启动服务角色
    S-->>G: IPC ready + Web/Bot/Provider 健康摘要
    G->>C: 启动云角色
    C->>S: 请求脱敏全量状态
    S-->>C: 拓扑、播放、账号状态摘要
    C->>R: WSS hello + state.full
    G-->>U: WebView2 窗口打开本机控制台
    U->>G: 退出应用
    G->>C: 停止远程接收、完成在途结果
    G->>S: 停止 Bot、播放和 Web，回收媒体子进程
    C-->>G: 已退出
    S-->>G: 已退出
```

服务进程的 `ready` 应指业务 IPC 和 Web 可以接请求；KOOK 未登录、单个平台暂时不可用应单独显示状态，不误报整个进程已崩溃。Cloud 功能可被用户禁用；此时 Cloud 进程仍运行但不建立 WSS，守护显示“云连接已禁用”，本地功能完全可用。关闭窗口与“后台驻留”必须是明确的产品设置；首版建议关闭窗口即有序停止三个角色，避免隐藏的播放实例。正常退出先走 IPC 优雅停止，超时后才按守护持有的进程句柄和 Job Object 回收本实例。

## 进程间协议和权限

- Windows 首选带**显式限制 ACL** 的本机命名管道，区分 Guardian↔Service、Guardian↔CloudBridge、CloudBridge↔Service。默认管道安全描述符可能让其他主体获得读权限，不能直接依赖默认值；按当前登录会话 SID 限制访问，连接时再验证实例标识与角色。[微软命名管道安全说明](https://learn.microsoft.com/en-us/windows/win32/ipc/named-pipe-security-and-access-rights)。
- IPC 封套至少包含 `v`、`instance_id`、`service_generation`、`request_id`、`kind`、`action`、`deadline` 和有界 `payload`。连接建立时由守护进程通过继承句柄交付一次性握手材料，不放在命令行、日志或磁盘中。每条消息限制大小、队列深度和等待时间；收到未知版本/动作直接拒绝。
- 服务进程是播放、队列、Provider、Web 用户及音乐账号数据的**唯一写入者**。CloudBridge 通过 IPC 请求状态快照与执行动作，不能打开 Web 用户数据库或直接修改队列。CloudBridge 保存 Cloud 连接配置和 Agent Token；管理页面收到新的 Cloud Token 时，服务进程只经受限 IPC 转交，不持久化或记录其值。
- 保留 `shared/relay_protocol.py` 的 Relay v1 动作白名单、参数校验、截止时间和结果格式。Cloud 在公网 HTTP 入口负责用户登录和 Scope 校验；当前 Relay v1 命令不携带用户主体，故服务进程可二次校验允许的动作、参数和资源标识，却不能声称已独立重做逐用户 Scope 校验。若需要 Service 端再次核对用户 Scope，应先扩展 Cloud→Edge 命令的可信主体上下文并做向后兼容升级。不因调用来自本机进程就接受任意 URL、文件操作或通用命令。Cloud 当前的 `LocalControlClient` 通过本地 HTTP 及 Web 管理员数据库会话调用服务；V3 应改为专用 IPC，取消 Cloud 进程直接写 Web 认证库。
- 远程写动作携带 `request_id` 和服务代次，按频道串行执行。CloudBridge 重连或进程重启后不盲目重放结果不明的播放/队列写动作；返回“结果待确认”并刷新权威状态。只读动作可按截止时间重试。必要的去重记录由服务进程保存或以明确的生命周期缓存，避免两个进程各自认为自己是权威。
- Cloud 目前主要通过 WSS 是否连接判断 `edge_connected`，`runtime_proxy` 会使用 Edge 状态缓存。V3 必须区分 `relay_connected` 与 `service_ready`：CloudBridge 在 Service 故障或代次变化时立即上报 `service_ready=false` 并清除旧播放快照；Cloud 只有在两者均为真时才把 Edge 视为可执行远程动作，旧缓存须标为过期。服务恢复后带新 `service_generation` 发送 `state.full`。先让 Cloud 以向后兼容方式识别这些可选字段，旧 Edge 未提供字段时保留原行为，再上线 V3 Edge；否则 WSS 仍在线会产生“假在线”。

## 故障处理

| 故障 | 守护和应用行为 | 用户可见状态 |
| --- | --- | --- |
| 单个平台上游失败 | 服务进程标记该 Provider 降级并限速重试；不重启整个应用 | 该平台不可用，其余平台、Bot 与当前播放继续 |
| Cloud 网络断线、认证或证书配置错误 | CloudBridge 自行退避/轮换端口；配置错误等待修正；守护不因网络断线重启服务 | 本地功能正常，云端显示离线或配置错误 |
| CloudBridge 进程崩溃或事件循环卡死 | 守护只重启 CloudBridge；重连后重新发送 `hello` 和全量状态 | 短暂云端离线，本地播放不中断 |
| 服务进程崩溃或健康探针持续失败 | 守护隔离并清理该代服务拥有的媒体子进程，按预算重启服务；CloudBridge 暂停命令、清除旧快照并上报 `service_ready=false`，服务恢复后发送新代次全量状态 | Cloud 显示“连接在、服务不可用”并拒绝新写动作；本地队列可按持久化快照恢复，正在输出的音频不能承诺无缝续播 |
| 守护进程崩溃 | 守护不能自我复活；设计目标是其独占的 Job 句柄关闭时回收 Service/CloudBridge，避免孤儿实例和重复监听。仅由任务计划程序启动的常驻模式可配置失败重启；手工双击模式需由用户重新打开应用。重启预算和上次退出原因需落盘 | 可能中断播放；重启后从持久化快照恢复，不宣称无缝续播或未经验收的无人值守自愈 |

守护依据**进程句柄 + 功能心跳**共同判定故障，区分进程退出、事件循环停滞、WSS 断线、KOOK 网关失联与单平台上游错误。建议保留启动宽限、连续失败阈值、退避与时间窗预算，并把 V2 `windows/run.py` 内的全进程 `os.execve` 看门狗迁为守护独占的重启决策；服务只执行局部恢复或请求守护重启。Windows Job Object 可按服务代次回收已登记的媒体子进程；若采用 `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` 防止守护死亡后的孤儿实例，必须验证句柄只由守护持有、不会把 CloudBridge 意外纳入 Service 重启范围，也不按 `ffmpeg.exe`、`python.exe` 等映像名批量结束。[微软 Job Object 文档](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)。若要求守护异常退出后自动拉起，可评估由任务计划程序**启动并管理**的常驻模式：它支持失败重启次数和间隔，但不作用于用户直接双击产生的普通进程，也不能替代应用内状态恢复。[微软 RestartOnFailure 说明](https://learn.microsoft.com/en-us/windows/win32/taskschd/taskschedulerschema-restartonfailure-settingstype-element)。

## 状态、日志和升级边界

- 服务进程将频道队列、循环模式、当前曲目和可恢复的进度检查点持久化到用户数据目录，并定义原子写入/迁移格式。崩溃后可恢复排队与模式，KOOK 语音会话和当前音频重连为尽力而为；不对“无缝续播”作未经验证的承诺。
- 三个角色分别写受控日志，均携带 `instance_id`、`process_role`、`process_generation` 与 `request_id`，让一次 Cloud 命令能跨 WSS、IPC、服务和播放链路追踪。Guardian 记录启动、探针、重启原因和预算；CloudBridge 记录连接状态与脱敏命令结果；Service 记录平台、Bot、Web、队列和媒体阶段。不得记录 Token、Cookie 或签名媒体 URL。具体轮转策略应与项目日志专项的最终规则对齐。
- 程序安装目录只读；Guardian 只写进程元数据，Service 写 Web/音乐账号与队列数据库，CloudBridge 写云连接配置和 Agent Token。配置升级和回滚需按角色确定唯一写入者，旧 `edge/config_store.py`、`edge/secret_store.py` 的默认平台 `data/` 路径要迁到用户数据目录。
- 升级前 Guardian 停止 Cloud 命令入口，再停止 Service 并完成状态检查点，最后更新程序文件。若数据库模式升级，回滚程序必须兼容新模式或走已验证的数据恢复路径。安装包和 Git 均不包含实际凭据、用户数据库或日志。

## 分阶段实施和验收

1. 固化三角色启动、IPC 消息结构、所有权和故障注入测试；先用模拟 Service/CloudBridge 验证退出、卡死、重启预算、单实例及 Guardian 自身恢复边界。
2. 先升级 Cloud 对 `relay_connected`/`service_ready` 的状态和缓存判定，再把现有 `EdgeAgentSupervisor`、状态同步、端口轮换与 Relay 命令处理迁入 CloudBridge；用 IPC 替代 `LocalControlClient` 的本地管理员会话。Cloud 断线、服务故障、重连、命令截止时间和去重行为必须与现有协议一致。
3. 将三平台 Provider、Web、KOOK Bot、队列和媒体归入 Service；移除 Node 音乐 API 的启动与端口依赖，迁移 V2 看门狗的进程级决策到 Guardian，保留局部故障恢复。
4. 接入桌面窗口、安装包和用户数据目录；在干净 Windows 环境进行三平台、KOOK、Cloud 及故障注入验收，特别验证 CloudBridge 崩溃时本地播放不中断、Service 崩溃时 Cloud 不返回假成功，以及其他应用按 `node.exe` 批量清理时本应用不受影响。

本文件是设计，不代表代码已经拆分。目前 `edge/run.py` 仍在一个进程中启动音乐 API、Flask 与 Cloud Agent；现有看门狗仍在平台进程内。实现阶段按 [桌面应用评估](desktop-app-feasibility.md)、[三平台能力内建评估](v3-api-integration-assessment.md) 和本文件共同验收。
