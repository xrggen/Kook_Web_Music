# Windows 绿色版测试说明

## 当前测试包

由 `scripts/build-portable.ps1` 生成的 `KookMusicV3-portable-alpha1.1.zip` 是 Windows x64 免安装目录包，内含应用自己的 Python 运行时。解压后运行 `KookMusicV3\KookMusicV3.exe`。使用前保留整个 `KookMusicV3` 文件夹；不要只复制 EXE。

首开会弹出本地管理员密码输入框，输入并确认 8–128 位密码，至少包括大小写字母和特殊字符。请记住输入的密码；首次登录后 Web 会要求再次修改。密码仅在初始化时通过进程环境传给本机 Service，不放入命令行或日志。

登录后可配置 KOOK Bot Token、指令白名单和 Cloud 配对。Bot Token 在界面只写入，由当前 Windows 用户的 DPAPI 加密。`userdata` 位于 EXE 同级，保存本机控制数据库、DPAPI 配置、音乐账号登录态、浏览器资料和运行日志。播放队列目前仅在 Service 内存中，关闭服务后会清空。绿色版固定使用 18483–18485 端口；当前同一电脑只运行一份，测试不同 Bot 时请使用不同电脑。

## 端口与运行依赖

绿色版仅绑定本机回环地址，使用 Web `127.0.0.1:18483`，网易云 API `127.0.0.1:18484`，QQ 音乐 API `127.0.0.1:18485`；不接入旧 V2 的 Web/API 默认端口，不读取仓库或系统 `.env`。这些端口固定，同一电脑当前只支持运行一份绿色版。`userdata` 位于 EXE 同级；复制或升级前请关闭应用，并保留此目录。

测试机仍需安装 Microsoft Edge、系统 Node.js 20+、npm 全局包 `NeteaseCloudMusicApi@4.25.0` 和 `@sansenjian/qq-music-api@2.3.1`，以及 FFmpeg/FFprobe。包中冻结了 Python 与 Web 运行依赖。当前包仍用 Node 音乐 API；尚未完成 V3 目标的三进程拆分和三平台 Python 内建。

## 进程和故障边界

客户端按 Edge `healthz` 中的应用系列与实例 ID 识别自己创建的本机服务。端口上运行旧 V2、Cloud 或其他 V3 实例时会停止并提示，不会附着、结束或占用它们。绿色版启动的 Service、Node 音乐 API 和独立浏览器由 Windows Job Object 归属；关闭应用后只回收本实例的进程树。Cloud 断线不影响本机页面与播放。

测试版关闭 Service 的全进程自动 `exec` 自重启；Service 出现不可恢复的 Web/Bot 故障时，请关闭绿色版并重新打开。Cloud 配对与机器人选择能力取决于对应 Cloud 版本；多 Bot 场景下请在切换目标前确认页面顶部的 Bot 名称。

## 建议验收

1. 解压并双击 EXE，输入新管理员密码，登录并完成首次改密。
2. 重新打开同一个包，确认使用既有账号且没有再次创建管理员；检查登录页、播放页、设置页静态资源均能加载。
3. 在设置页配置 Bot Token 与 Cloud 配对，确认 Token 保存后只显示“已配置”，并在 Cloud 选择当前机器人。
4. 在 KOOK 文字频道发送 `/ping`；选择服务器/语音频道后检查本机控制、Cloud 控制和实际播放。
5. 在另一台测试机使用另一 Bot 配置绿色版，确认 Cloud 中能选择对应机器人，且两 Bot 的账号、服务器和播放目标隔离。
6. 关闭绿色版，确认 V2 旧实例和其他 Node 应用仍在运行。

绿色包不含真实账号、Cloud Agent Token、Cookie、数据库或 `.env`。此 alpha 包是在当前开发机验证的冻结产物；分发到其他 Windows 设备前，还应核对目标机 Edge、Node/npm、API 包、FFmpeg 和网络条件。

## alpha1.1 构建与验收记录

- 以 Windows x64、Python 3.13.16 和 PyInstaller 6.16.0 构建；Python 运行时随目录包提供，目标机器不需要安装 Python。
- TLS 通过 Windows 系统信任根验证服务器证书链和主机名；包内不包含 PEM 证书文件。Bootstrap 与 Bootstrap Icons 的 CSS、字体和许可证均随包提供。
- 使用专属构建依赖运行 Cloud、Edge、Windows、Ubuntu 和 Desktop 的 Python 回归，共执行 283 项，1 项跳过，其余通过。Web/小程序的 63 项 Node 回归通过。
- 冻结版 Service 的 `/healthz` 返回本实例身份；`/login`、应用样式、Bootstrap/Icons 样式和 WOFF2 字体均返回 HTTP 200。关闭自有 Windows Job Object 后，绿色版 Web/API 测试端口均已释放。
- 通过 Windows 系统信任根对官方 PyPI 执行无认证 HTTPS 请求，返回 HTTP 200。首次管理员对话框、Edge 应用窗口、真实 KOOK Bot 连接和音乐播放尚未做端到端人工验收；测试包未使用真实 Token、Cookie 或 Cloud 凭据。
- 压缩包 SHA-256 保存在同名 `.sha256` 文件中。

## 本机构建环境收尾

`luna_worker` 已清理本任务独占的 `env/codex_temp-script/kookmusic-v3-portable-luna-20261130/pyinstaller-work`：16 个非敏感文件，逻辑大小 28,620,308 字节；同时移除空 `tmp` 目录。共享构建依赖、当前缓存和最终 alpha1.1 包仍用于复现与交付，予以保留；依赖库存已追加实际构建版本，并保留其他项目原有条目。

专属 `test-tmp` 含名称受保护的目录，`smoke-alpha11-data` 含合成认证数据库和日志，均保留且不递归清理。两个未完成中间构建含 PEM 证书项，也保持排除、未归档到交付包。此前 UI 验证目录含浏览器认证资料，继续保留。这些保护项不作为普通垃圾删除；未跟随目录链接或读取凭据内容。
