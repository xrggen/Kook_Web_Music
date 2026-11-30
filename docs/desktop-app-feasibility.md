# kookmusic-v3：Windows Edge 桌面应用与安装包评估

`kookmusic-v3` 从 `main` 提交 `7e19be2` 分出。V3 的目标是一个能直接搜索、登录、管理和播放网易云音乐、QQ 音乐、Bilibili 内容的 Windows Edge 应用，而不是启动器在后台分别调起两套音乐 API 服务。三平台的应用内设计见 [三平台能力内建评估](v3-api-integration-assessment.md)，进程职责见 [V3 三进程架构](v3-process-architecture.md)，窗口信息架构和动效见 [桌面界面规划](v3-windows-edge-ui.md)。Cloud 继续作为服务器端控制面，微信小程序继续由其宿主发布。

## 结论

**桌面应用和安装包都可行；三平台内建和三进程职责是应用交付的前置条件。** 守护进程管理窗口、监控和恢复；服务进程以 Python 应用服务层统一承接三平台、Web、KOOK 与播放；CloudBridge 进程独占 WSS 连接和云端上报。只保留受鉴权保护的本地控制台端口 `18473`，网易云与 QQ 不再需要 `node.exe`、全局 npm 包、独立音乐 API 进程或 `18474/18475` 端口。运行所需的 FFmpeg、WebView2 及其许可和分发方式另行确定。

Windows 窗口可评估 pywebview + WebView2，Python 目录式冻结可评估 PyInstaller，安装/卸载可评估 Inno Setup。[pywebview Windows 依赖](https://pywebview.flowrl.com/guide/installation.html)、[PyInstaller 使用说明](https://pyinstaller.org/en/latest/usage.html)、[Inno Setup 安装配置](https://jrsoftware.org/inno-setup/documentation/topic_setupsection.htm)。这些是候选工具，尚未在本仓库完成实机打包验证。

## 从当前运行链到 V3

当前 `start-edge.cmd` 执行 `python edge/run.py`。它通过 `windows/run.py` 启动网易云和 QQ 的 Node 服务，再启动 Flask、Bot、看门狗与 Edge Agent。Python 适配器通过 18474/18475 请求 Node 服务；Bilibili 已直接由 Python 访问。看门狗用 `sys.executable + edge/run.py` 重启，这在冻结为 EXE 后也需要改造。[PyInstaller 冻结运行时路径](https://pyinstaller.org/en/stable/runtime-information.html)与[重启注意事项](https://pyinstaller.org/en/latest/common-issues-and-pitfalls.html)。

```mermaid
flowchart LR
    Shortcut["桌面 / 开始菜单"] --> Guardian["Guardian：窗口、监控、管理指令"]
    Guardian -->|管理进程| Service["Service：Web / KOOK Bot / 三平台 / 播放"]
    Guardian -->|管理进程| Bridge["CloudBridge：WSS / 云端上报"]
    Guardian --> Window["WebView2：现有控制台"]
    Window -->|本机 18473，保持登录鉴权| Service
    Bridge <-->|受限 IPC| Service
    Bridge <-->|WSS| Cloud["Cloud"]
    Service --> Providers["内建三平台 Provider"]
    Providers -->|HTTPS| Music["网易云 / QQ / Bilibili"]
    Service --> Playback["队列 / FFmpeg / KOOK RTP"]
```

快捷方式启动 Guardian，Guardian 启动 Service 与 CloudBridge，形成三个常驻应用角色。WebView2 和 FFmpeg 可能另有系统辅助进程；三个角色的所有权、受限 IPC 和恢复顺序以 [三进程架构](v3-process-architecture.md) 为准。关闭、故障恢复和升级时只清理该实例持有的进程，不按映像名结束其他应用。

## 与其他应用的进程隔离

当前两个 Node 音乐 API 的映像名都是 `node.exe`。外部程序执行 `taskkill /F /IM node.exe` 会按映像名结束匹配进程；本项目虽按 PID 管理自己的 API，无法拦截这种外部误杀。[微软 taskkill 文档](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/taskkill)。V3 在三平台提供者迁入 Service 后**不再运行 Node API 进程**；三个应用角色使用专属 `KookMusic.exe`，不受针对 `node.exe` 或 `python.exe` 的宽泛清理命令影响。外部程序若按实际 PID、进程树或更高权限强杀本应用，进程名不能提供绝对保护；Guardian 还需健康检测与状态恢复。Windows Job Object 可用于回收自己的媒体子进程，但不是阻止外部强杀的边界。[微软 Job Object 文档](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)。

## 安装、数据与安全

| 内容 | 目标布局 |
| --- | --- |
| 只读程序与 Web 资源 | 按用户安装到 `%LOCALAPPDATA%\Programs\KookWebMusic`；包含冻结的 Python 运行时、模板和静态文件。 |
| 可写的用户数据 | `%LOCALAPPDATA%\KookWebMusic`，分开配置、账号状态、数据库与日志；实际结构在实施时固定并测试升级。 |
| 外部运行组件 | FFmpeg 和 WebView2 的安装/内置方式待确定。WebView2 发行时必须检查目标设备上的 Runtime。[微软 WebView2 分发说明](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)。 |

现有代码中 `windows/app.py`、`windows/routes.py`、`windows/run.py` 在源码附近写日志或心跳；`windows/auth.py`、`edge/config_store.py`、`edge/secret_store.py` 在平台 `data/` 下写状态。迁入安装版时必须把这些写入移出只读程序目录。应用仍沿用 Web 登录、CSRF、权限和 Cloud/Edge 协议；账号 Cookie、令牌、数据库、日志及真实环境文件不进入 Git 或安装工件。本机开发/构建依赖仍遵守 VibeCoding 共享 `env` 约定。

## 实施与验收门槛

| 阶段 | 交付 | 验收重点 |
| --- | --- | --- |
| 1. 三进程基础 | Guardian、Service、CloudBridge 的角色入口、IPC、健康与恢复边界 | CloudBridge 故障不停止播放；Service 故障不向 Cloud 返回假成功；重启只针对本实例。 |
| 2. 内建三平台 | 统一 Provider 接口，按 Bilibili、QQ、网易云顺序迁移；断开 Node API 调用 | 三平台搜索、歌单、登录态、取链和播放通过；无 18474/18475 监听；无系统 Node/npm 也可运行。 |
| 3. 窗口与安装包 | WebView2 窗口、单实例、可控退出、PyInstaller 目录式构建与安装脚本 | 双击启动无 CMD；KOOK `/ping`、Cloud 连接正常；干净 Windows 环境安装、升级、卸载，数据不覆盖。 |
| 4. 发布 | 工件安全审计、许可记录、回滚与验收记录 | 不含真实凭据/运行数据；三平台真实操作验收；按 [发布流程](release-workflow.md)清理本会话过时包和脚本。 |

建议先使用目录式冻结包以便核对 Python 模块、Jinja 模板、CSS/JS 与媒体组件；`--onefile` 的临时解包和自重启可在稳定后再评估。[PyInstaller 两种模式](https://pyinstaller.org/en/latest/usage.html)。FFmpeg 二进制许可证随实际构建配置变化，发行前要核对。[FFmpeg 许可说明](https://ffmpeg.org/legal.html)。

## 当前状态

当前 V3 分支已有 [Windows 绿色版入口与本地配置界面](../desktop/README.md)，通过 PyInstaller 目录式冻结提供自带 Python 的测试包；首次管理员密码、Bot Token 和 Cloud 配对可在界面完成。Guardian 用实例身份与 Job Object 管理自己启动的 Edge 服务和浏览器，默认与旧版使用不同端口，UI 样式与字体本地打包。现有 Node API 启动代码和进程内 Edge Agent 仍在；三平台内建、完整三进程、WebView2 原生宿主与安装包仍待实施。实际测试方式与运行依赖见 [绿色版测试说明](portable-testing.md)。
