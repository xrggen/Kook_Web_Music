# kookmusic-v3：Windows Edge 桌面应用与安装包评估

本评估基于 `main` 提交 `7e19be2` 创建的 `kookmusic-v3` 分支。目标是让 Windows Edge 播放主机由双击应用程序启动，并提供可安装、可卸载的 Windows 安装包。Cloud 继续作为服务器端服务，微信小程序继续由其宿主发布。本文件是实施设计与验收依据；当前分支尚无桌面启动器、安装包或安装验收结果。

## 结论

**可行，建议分阶段交付。** 用桌面窗口承载现有本地 Web 控制台，以独立后台进程运行 Edge 服务，再用目录式 Python 冻结包制作按用户安装的安装包。结合后续的 [API 组件随应用交付评估](v3-api-integration-assessment.md)，V3 安装版建议内置一份专用 Node 运行时和固定版本的网易云、QQ API；现有 CLI 入口保留系统 Node/npm 兼容。它能实现“无需打开 CMD、手动运行 `run.py` 或全局安装音乐 API 包”。FFmpeg 与 WebView2 的交付方式仍需单独确定。

推荐技术路线是 **pywebview + Windows WebView2、PyInstaller `--onedir`、Inno Setup**。pywebview 提供桌面窗口，PyInstaller 打包 Python 运行时，Inno Setup 负责安装、快捷方式与卸载。[pywebview Windows 安装说明](https://pywebview.flowrl.com/guide/installation.html)、[PyInstaller 使用说明](https://pyinstaller.org/en/latest/usage.html)、[Inno Setup 安装配置](https://jrsoftware.org/inno-setup/documentation/topic_setupsection.htm)。这是设计选择，尚未在本仓库完成兼容性和实机打包验证。

| 能力 | 评估 | 需要完成的工作 |
| --- | --- | --- |
| 双击启动桌面窗口 | 可行 | 增加 GUI 启动器，先启动 Edge 后台，健康检查通过后打开本地控制台；关闭时优雅退出。 |
| 生成 Windows 安装包 | 可行，有前置项 | 冻结 Python 与静态资源，内置经审计的 Node 与两个 API 包；安装器检查 WebView2、FFmpeg。 |
| 完全离线、免前置依赖安装 | 本阶段不承诺 | 仍需确定 FFmpeg、WebView2 的交付方式及所有内置组件的许可、版本和更新办法。 |
| 保持现有 Cloud/Edge 协议 | 可行 | 后台继续运行 `edge/run.py` 的业务入口和 Edge Agent，不改 Cloud 协议及 Web 登录流程。 |

## 当前运行链与约束

```mermaid
flowchart LR
    CMD["start-edge.cmd / Python CLI"] --> Entry["edge/run.py"]
    Entry --> Platform["windows/run.py"]
    Platform --> Node["系统 Node/npm 全局 API :18474/:18475"]
    Entry --> Flask["本地 Flask :18473"]
    Flask --> Bot["KOOK Bot / 播放 / FFmpeg"]
    Entry --> Agent["Edge Agent"]
    Agent <-->|WSS| Cloud["Cloud"]
    Browser["浏览器"] -->|本机 HTTP| Flask
```

- `start-edge.cmd` 只调用 `python edge/run.py`。`edge/run.py` 加载平台和 Edge 环境文件，启动两个本地音乐 API、Flask、Bot、看门狗与 Edge Agent，最后在前台运行 Flask。
- `windows/run.py` 只从项目之外的系统 `PATH` 查找 Node/npm，通过 `npm root --global` 定位指定版本的 `NeteaseCloudMusicApi@4.25.0` 与 `@sansenjian/qq-music-api@2.3.1`。GUI 与安装器不能假设自己的进程和交互式 CMD 使用同一环境变量或 npm 全局根目录。
- 现有代码根据 `__file__` 和当前目录定位模板、静态文件、日志、心跳文件、数据库、Edge 配置、Cookie 与音乐平台状态。安装后的程序目录可能只读；这些**运行时写入**必须迁到用户数据目录，模板及静态文件作为只读资源打包。开发机的环境与依赖布局仍遵守 VibeCoding 共享 `env` 约定。
- 看门狗在 `windows/run.py` 中用 `sys.executable + edge/run.py` 构造重启命令。冻结后 `sys.executable` 是应用 EXE；必须显式区分脚本和冻结模式，重启后台角色而不是重复打开窗口。PyInstaller 的 [运行时路径](https://pyinstaller.org/en/stable/runtime-information.html) 与 [子进程、重启注意事项](https://pyinstaller.org/en/latest/common-issues-and-pitfalls.html)也要求分别处理资源路径与冻结进程重启。
- `windows/app.py`、`windows/routes.py`、`windows/run.py` 均在源码目录附近使用日志或心跳文件；`windows/auth.py`、`edge/config_store.py`、`edge/secret_store.py` 默认在平台 `data/` 下写库与本机状态。仅在安装器中更改工作目录不足以解决这些路径。

### 与其他应用的 Node 进程隔离

当前两个音乐 API 都以系统 `node.exe` 启动。项目自己的停止流程保存了子进程句柄，按 PID 停止；端口清理也先核对目标 API 目录，再用 `taskkill /PID`。但其他应用若运行 `taskkill /F /IM node.exe`，Windows 会按映像名选中所有匹配进程，包括本项目的两个 API。[微软 `taskkill` 文档](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/taskkill)。`CREATE_NEW_PROCESS_GROUP` 或 Windows Job Object 能帮助管理本项目自己的子进程，不能阻止有权限的外部进程按映像名或 PID 结束它们；Job Object 不是防误杀的安全边界。[微软 Job Object 文档](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)。

V3 应同时处理三层：

1. 桌面主程序使用独立的 `KookMusic.exe` 映像名，避免其他应用批量结束 `python.exe` 时连带结束 Edge 后台。
2. V3 安装版随应用交付一份经版本和完整性校验的 Node 运行时，让两个 API 使用**经过验证的 KOOK 专用映像名**，例如 `KookMusicApi.exe`；运行时不用系统 `node.exe` 和全局 npm 包。保留系统 Node 的 CLI 模式可另行评估同卷 NTFS 硬链接别名：它能给同一文件不同名称且不复制 Node，但需核对升级后的链接与进程映像名。[微软硬链接说明](https://learn.microsoft.com/en-us/windows/win32/fileio/hard-links-and-junctions)。两种模式都须实机验证，失败时不能声称已启用隔离。
3. GUI 监测两个 API 的存活与健康，意外退出后记录原因并按预算重启；端口已有未知进程时提示冲突，不结束对方。恢复机制减少故障时间，无法消除外部持续强杀造成的中断。能修改其他应用时，也应把其 `taskkill /IM node.exe` 改为只结束它自己保存并复核的 PID/进程树。

验收须在隔离的 Windows 测试环境进行：先确认安装版两个 API 的映像名确实不是 `node.exe`，再模拟其他应用结束普通 `node.exe`，检查 KOOK 两个 API、播放、Web、Cloud 连接仍在；补测组件升级、端口冲突及正常卸载。系统 Node 硬链接的失败场景只属于可选 CLI 兼容模式。不要在共用开发主机上直接执行全局 `taskkill /IM node.exe` 作为测试。

## 建议的 V3 进程与数据布局

```mermaid
flowchart TD
    Shortcut["开始菜单 / 桌面快捷方式"] --> GUI["kookmusic.exe：桌面窗口与生命周期管理"]
    GUI -->|单实例、启动、状态检查、停止| Backend["kookmusic.exe --backend：Edge 服务"]
    GUI -->|WebView2 打开 127.0.0.1:18473| Web["现有 Flask 控制台"]
    Backend --> Web
    Backend --> Bot["KOOK Bot / Edge Agent / 播放"]
    Backend --> APIs["安装包内专用 Node 与网易云/QQ API"]
    Backend --> Data["用户数据：配置、数据库、Cookie、日志"]
    Backend --> Media["系统 FFmpeg"]
```

1. GUI 作为唯一用户入口。检查单实例与端口占用；只在确认自己拥有的进程上执行停止操作。后台未准备好时展示可操作的错误状态，不能直接显示空白 WebView。
2. 后台角色复用现有 Edge 启动顺序，沿用控制台登录、KOOK 指令与 Cloud WSS。窗口加载 `http://127.0.0.1:18473/`；所有业务请求继续走现有 HTTP 鉴权与 CSRF 规则，不开放不受保护的本地管理捷径。
3. 安装程序和运行数据分离。建议按用户安装到 `%LOCALAPPDATA%\Programs\KookWebMusic`，可写数据放在 `%LOCALAPPDATA%\KookWebMusic`，其中再区分 `config/`、`data/`、`Cookie/`、`logs/`。具体目录名在实现时固定并测试升级路径。已部署实例的数据迁移必须由用户选择来源、停旧实例后进行；绝不把真实环境文件、令牌、Cookie、数据库或日志打进发行包。
4. 保留本机回环绑定：Web 默认 `127.0.0.1:18473`，两个音乐 API 默认 `127.0.0.1:18474/18475`。安装器不添加公网防火墙开放规则。WebView2 的 Evergreen Runtime 应在启动时检测；缺失时给出明确安装指引或由安装器按官方分发方式安装。[Microsoft WebView2 分发说明](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)。
5. 退出、看门狗重启、电脑关机以及升级安装时都要确保 Bot/Agent、Flask、Node 子进程按所有权清理。用户选择“关闭窗口”是否保留后台驻留，需要在实施时确定；首版建议关闭即停止，避免隐形播放实例。

## 实施顺序与验收门槛

| 阶段 | 交付 | 必须验证 |
| --- | --- | --- |
| 1. 路径与生命周期 | 统一资源目录、用户数据目录、角色化启动、重启与停止；验证专用 Node 映像名 | CLI 入口仍能运行；GUI/后台互斥；数据目录可写；看门狗只重启后台；端口冲突有明确提示；其他应用按 `node.exe` 批量结束进程不影响两个 API。 |
| 2. 桌面窗口 | pywebview/WebView2 窗口、启动状态、首次配置入口、错误提示 | 无 CMD 双击启动；登录、静态样式、播放、KOOK `/ping`、Cloud 连接；关闭后无遗留子进程。 |
| 3. 安装包 | PyInstaller 目录式构建、Node/API 组件打包与 Inno Setup 安装脚本 | 全新 Windows 用户环境无系统 Node/npm 也能启动；安装、升级、卸载可验证；缺失 FFmpeg/WebView2 时提示准确；不覆盖用户数据。 |
| 4. 发布 | 签名与发布工件、回滚说明、安装验证记录 | 在与开发机不同的干净 Windows 环境验收；扫描工件与拟提交历史，确认不含凭据和运行数据；按项目发布流程清理本会话所属旧包与脚本。 |

建议先用目录式冻结包，便于定位 Python 模块、Jinja 模板、CSS/JS 与原生依赖的缺失。`--onefile` 需要额外处理临时解包、启动耗时与自重启，不作为首版门槛。[PyInstaller `--onedir`/`--onefile` 说明](https://pyinstaller.org/en/latest/usage.html)。安装包是否可称为“免配置”取决于 FFmpeg、WebView2 和 KOOK/Cloud 凭据的取得方式；本评估没有把这些条件当作已解决。

## 安全与发布边界

- 安装工件仅含代码、模板、静态资源和经核准可分发的组件。构建输入使用明确允许清单，排除 `.env`、`Cookie/`、`data/`、日志、私钥、用户配置及构建机缓存；不能直接把工作树整体打包。
- V3 安装版计划内置 Node 与两个 API 包，构建依赖仍放在共享 `env`，源码仓库不提交 Node 或 `node_modules`；CLI 模式保留现有 `CLAUDE.md` 的系统 Node/npm 来源约定。发行前检查内置组件的确切版本、传递依赖与许可证并建立更新机制。FFmpeg 构建许可证依启用组件而异，需按实际二进制核对。[FFmpeg 法律与许可说明](https://ffmpeg.org/legal.html)。
- 冻结包的 `--windowed` 模式不能依赖控制台输出排错；启动失败、后台崩溃、Node API 缺失和 Cloud 断线应在 GUI 中有可理解的状态，并写入受控日志。[PyInstaller 控制台模式说明](https://pyinstaller.org/en/latest/usage.html)。
- 现有 GitHub CI 仅覆盖代码同步、Python/小程序测试与源码扫描，尚无 Windows 桌面安装验收。增加构建流水线前先在受控本地环境跑通安装、升级、卸载，再扩展 CI。

## 本次评估的验证范围

已核对仓库入口、依赖声明、路径读写点、看门狗重启、现有 CI 与本机 `Python 3.13.16`、`Node v24.21.0`、`npm 11.19.0`。当前 `PATH` 未发现 PyInstaller、pywebview、Inno Setup 或 .NET 构建工具，尚未安装新依赖、生成 EXE 或测试 WebView2。Windows Edge 桌面化与安装包因此是**技术上可行、需要实施与实机验收**的结论，不是已完成的发布声明。
