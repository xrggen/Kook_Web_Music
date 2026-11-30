# V3 Windows 客户端首轮实现

当前客户端复用真实的 Edge Web 控制台，以 Microsoft Edge 应用窗口打开本机播放服务。窗口使用独立浏览器资料目录，并在打开前检查 `127.0.0.1:18473/healthz` 的 Edge 角色，防止误连到 Cloud 或旧实例。它不会结束或重启现有进程。

## 启动

1. 在 V3 仓库根目录运行 `python edge/run.py`，等待本地 Edge 就绪。首轮仍需 Python、系统 Node/npm、两个全局音乐 API 和 FFmpeg；参见 [Windows 快速启动](../windows/README.md)。
2. 双击 `desktop/client.pyw`，或运行 `pythonw desktop/client.pyw`。首次打开需使用本地控制台管理员账号登录。
3. 进入“设置 → 机器人与媒体配置”，填写 KOOK Bot Token、允许的服务器/频道/用户 ID，以及需要指定时的 FFmpeg/FFprobe 路径。点击保存后重启 Edge 服务。Cloud WSS 和 Agent Token 继续在同一页面的“远程控制节点”区域修改，保存后自动重连。

Bot Token 输入框不会显示已保存原值。服务端只返回“是否已配置”，用当前 Windows 用户的 DPAPI 加密存储 UI 设置；网页不将 Token 写入 localStorage。首次未提供 `SECRET_KEY` 时，Edge 还会生成并用 DPAPI 保存稳定的 Web 密钥。既有 `.env` 配置仍可启动；一旦从界面保存本地设置，它在下一次启动时覆盖对应的 `.env` 值。页面保存不会中断当前播放，重启才会让 Bot/白名单/媒体路径生效。

开发工作树下的可写资料位于共享 `env/projects/kookmusic-v3/`；离开 VibeCoding 工作树的默认位置为 `%LOCALAPPDATA%\KookWebMusic`。`KOOK_MUSIC_V3_DATA_DIR` 与 `KOOK_MUSIC_V3_PROFILE_DIR` 可以指定绝对目录。不要把这些运行数据加入 Git。

这一轮只提供窗口入口、真实控制台的桌面动效与状态、以及 Windows 本地配置入口。Guardian、Service、CloudBridge 仍未拆成三个进程，网易云和 QQ 仍使用现有 Node API；尚无安装包或自动启动服务能力。后续边界见 [桌面应用评估](../docs/desktop-app-feasibility.md)。
