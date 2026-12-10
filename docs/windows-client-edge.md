# Windows Client Edge：纯云控客户端

这是给最终用户使用的 Windows 桌面控制器。它登录已有 Cloud 账号，控制该账号获授权的 KOOK 机器人。机器人托管、音乐平台能力、解码与语音输出仍由已有 Edge 承担。

首版仅控制 KOOK 频道播放。三个音乐来源均可搜索、添加到队列、导入歌单；支持暂停、继续、下一首、停止、拖动进度、单曲循环和列表循环。个人收藏保存在 Cloud 当前用户下，携带来源平台、原始歌曲编号与 Bilibili 分 P 信息，可跨平台直接点播。

## 运行绿色版

1. 使用 Windows 10/11 x64，安装 Microsoft Edge WebView2 Runtime。
2. 完整解压已验收包 `KookMusicClientEdge-0.1.0-alpha.5.zip`。
3. 双击 `KookMusicClientEdge/KookMusicClientEdge.exe`。不用安装 Python、Node 或 FFmpeg。
4. 直接填写 Cloud 用户名和密码。Cloud 固定为 `https://music.12306.gd.cn:28443`，认证固定使用已有账号登录与 Session/CSRF 协议，不支持选择服务地址或认证提供方。这里填写 Cloud 账号，不是 Bot Token 或 KOOK 账号。
5. 选择机器人、服务器、语音频道，加入频道后搜索歌曲并添加。只有查看权限的账号不能控制播放；没有机器人授权时请联系 Cloud 管理员。

可选“保持登录”：仅保存当前 Windows 用户可解密、绑定本产品和 Cloud 地址的 DPAPI 会话，不保存密码。初始账号被要求改密码时，须完成修改后使用。退出账号会请求 Cloud 撤销会话并清除本机记录；网络故障时明确提示远端会话未即时撤销。

内置服务目标同时用于 HTTPS 和成员 WSS；网络层拒绝登录参数中的地址/认证提供方。旧会话仅在绑定同一内置 Cloud 时恢复，其他地址的旧会话会失效，不会将会话信息发送给其他服务。客户端不内置公共登录账号或密码，用户权限继续由 Cloud 校验。

默认用户数据在 `%LOCALAPPDATA%/genMusic/client-edge`；开发和本机验收可用 `KOOKMUSIC_CLIENT_EDGE_DATA` 指向共享环境 `env/projects/kookmusic-client-edge/`。不要指向原 Edge 的 userdata，也不要迁移 Token、Cookie 或连接密钥。关闭窗口与退出账号都不停止远端播放、不清空远端队列。

拖动窗口边角时，界面按可用尺寸与显示器 DPI 自动调整比例；缩小后导航、频道控制和底部播放器仍完整显示。标题与播放栏固定，长搜索结果、队列和设置内容在各自区域内滚动。最大化恢复正常比例，不支持用 Ctrl+滚轮单独改变浏览器缩放。

## 与原 Windows Edge 的关系

| 项目 | Windows Edge（`KookMusicV3.exe`） | 新 Client Edge（`KookMusicClientEdge.exe`） |
| --- | --- | --- |
| 使用者 | 机器人维护者 | Cloud 最终用户 |
| 登录 | 本机打开即用 | Cloud 账号和资源授权 |
| Bot / 音频 / 平台 API | 本机托管 | 使用远端现有 Edge |
| 本机播放 | 支持 | 首版不提供 |
| 网络监听 | Service 与平台组件端口 | 无监听端口；仅出站 HTTPS / WSS |
| 配置、更新标识、互斥锁 | Edge 独立命名 | Client Edge 独立命名 |

程序不提供 Bot Token、Agent 配对、平台凭据导入、服务重启、运行日志读取或本机音频设备管理。平台状态和平台歌单按 Cloud 授权读取；平台登录由维护者管理。首版收藏不提供本地文件导入/导出，原 Edge 的此功能保留。OTA 在“应用设置”最底部预留独立产品状态和测试版订阅；没有连接控制面或软件源，不能下载或安装更新。

## 设计

```mermaid
flowchart LR
  U[最终用户] --> W[原生无边框窗口 / 本地界面资源]
  W --> N[Python HTTPS 网络层 / 私有会话]
  N -->|Session + CSRF / 明确 Bot 目标| C[Cloud 身份与范围鉴权]
  C -->|既有 Relay 协议| E[已有 Edge Service]
  E --> P[网易云 / QQ 音乐 / Bilibili]
  E -->|音频输出| K[KOOK 语音频道]
  C --> F[当前用户的云端收藏]
```

界面在 WebView2 中加载随程序打包的 HTML/CSS/JS，不加载 Cloud 网页。CSP 禁止界面直接访问网络；网络请求只通过固定动作桥发出。桥拒绝不支持的本机托管和管理动作。TLS 使用 Windows 系统信任验证证书链和主机名，不提供跳过验证。

```mermaid
sequenceDiagram
  participant UI as 客户端界面
  participant N as 私有网络层
  participant C as Cloud
  participant E as Edge
  UI->>N: 登录 Cloud 账号
  N->>C: POST /login (HTTPS)
  C-->>N: 会话 Cookie / CSRF
  N-->>UI: 公开用户信息
  UI->>N: 查询授权机器人与选择目标
  N->>C: GET /api/bots/{bot}/status
  C-->>N: 执行代次 / 连接代次
  UI->>N: 频道命令 + 捕获的目标上下文
  N->>C: Bot 路径 / CSRF / 代次 / 唯一操作编号
  C->>E: 经权限校验的播放命令
  E-->>C: 执行结果
  C-->>N: JSON
  N-->>UI: 结果（目标变化时丢弃旧响应）
```

播放状态每 5 秒读取一次，进度由本机连续时钟在两次快照间平滑显示。成员名单不做定时轮询：悬浮或点击频道信息时申请单次票据，通过同源 WSS 订阅通知，在 ready/changed/resync 事件后读取名单。离开、切换目标、退出或关闭会取消订阅。连接失败使用有限退避重新订阅，不循环查询名单。成员订阅使用独立网络通道，不占播放命令请求槽的长连接。

401 返回登录；403 显示权限不足；428 要求修改初始密码；429 提示限流；机器人离线与 Cloud 网络故障分别展示。超时的写操作不自动重试，提示先刷新确认结果。关闭界面不向 Edge 发送停止命令。

## 开发与交付

入口 `client_edge/entrypoint.py`，网络层 `transport.py`，DPAPI 状态 `storage.py`，原生桥 `window.py`，成员通知 `member_watch.py`，界面在 `ui/`。与 Edge 共用原生窗口控件、进度时钟、频道菜单、收藏组件及数据模型，业务托管模块没有进入新产品依赖图。

在兼容共享环境中运行 `pythonw -B -m client_edge.entrypoint`。本机打包用 `scripts/build-client-edge.ps1`，复用 `env/packages/kookmusic-v3-build-py313`，不下载依赖。临时构建在 `env/codex_temp-script/` 下的任务专属目录，交付在 `releases/`。资源采用精确允许清单，构建断言禁止引入 Edge、Cloud 服务端、KOOK SDK 与语音模块。

验证入口为 `python -B -m unittest client_edge.tests.test_transport client_edge.tests.test_product client_edge.tests.test_members desktop.tests.test_window_host`（测试前将 `KOOKMUSIC_QA_SCRATCH` 指向任务专属 env 临时目录）和 `node --test client_edge/tests/renderer.test.cjs`。另运行平台同步与秘密扫描。发布后必须完成[项目收尾与 env 历史清理](release-workflow.md)，仅处理本次可确认归属的非敏感临时项。
