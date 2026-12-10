# 项目文件地图

纯云控 Windows 产品入口为 [`client_edge/entrypoint.py`](../client_edge/entrypoint.py)，网络与登录在 `client_edge/transport.py`，窗口与固定动作桥在 `client_edge/window.py`，DPAPI 在 `client_edge/storage.py`，事件订阅在 `client_edge/member_watch.py`，界面和测试在 `client_edge/ui/`、`client_edge/tests/`。与原 Edge 共用的原生窗口控件已抽到 `desktop/window_controls.py`；独立打包入口为 `scripts/build-client-edge.ps1`。参见 [用法与设计](windows-client-edge.md)。

路径以仓库根目录为起点。播放端的 Windows 和 Ubuntu 目录共享运行逻辑，修改共享实现时需要同步对应文件。

| 查找目标 | 入口 | 继续查 |
| --- | --- | --- |
| 播放端启动、本地 API、进程监督 | [windows/run.py](../windows/run.py) · [Ubuntu/run.py](../Ubuntu/run.py) | `config.py`、`runtime_health.py`、`service_watchdog.py` |
| Web 与 Bot 指令 | [windows/app.py](../windows/app.py) | `routes.py`、`api.py`、`bot_gateway.py` |
| 控制台账号、权限、微信绑定 | [windows/auth.py](../windows/auth.py) | [鉴权](authentication.md)、[Web API](web-api.md) |
| 页面、样式和前端脚本 | [windows/templates/](../windows/templates/) · [windows/static/](../windows/static/) | `_app_early_ui.html`、`theme-init.js`、`auth-client.js` |
| 队列、FFmpeg、RTP、KOOK 语音 | [windows/kookvoice/](../windows/kookvoice/) | `kookvoice.py` 管理播放，`requestor.py` 调用语音服务 |
| 音乐平台、搜索、账号登录 | [windows/](../windows/) · [Ubuntu/](../Ubuntu/) | `utils.py` / `account_api.py`（网易云），`qq_utils.py` / `qq_account_api.py`，`bili_utils.py` / `bili_account_api.py` |
| Cloud Web、Relay、多机器人与路由缓存 | [cloud/run.py](../cloud/run.py) · [cloud/app.py](../cloud/app.py) | `relay.py`、`runtime_proxy.py`、`agent_registry.py`、`bot_registry.py`、`management.py`；[多机器人设计](v3-cloud-multi-bot.md)。Web 页面和鉴权复用 `windows/` |
| Edge 启动、重连、设置 | [edge/run.py](../edge/run.py) · [edge/agent.py](../edge/agent.py) | `local_control.py` 调用本地 Web API，`management.py` 提供管理入口，`templates/` 提供 Edge 设置页 |
| V3 Windows 独立客户端与本地配置 | [desktop/client.py](../desktop/client.py) · [edge/local_settings.py](../edge/local_settings.py) | [测试说明](portable-testing.md)、`desktop/window_host.py`、`desktop/native_frame.py`、`desktop/ffmpeg-runtime.json`、`desktop/bridge.py`、`desktop/ui/`、`edge/local_access.py`、`desktop/portable.spec`、`scripts/build-portable.ps1`、`edge/identity.py`、`edge/templates/settings.html`、`edge/static/edge-settings.js` |
| Windows 登录信息加密备份 | [备份说明](login-transfer.md) · [desktop/login_transfer.py](../desktop/login_transfer.py) | `desktop/transfer_crypto.py` 使用 Windows CNG，原生文件对话框与类别选择；导入在 Guardian 暂停服务后执行并重启；无 Cloud/Relay 接口 |
| 客户端 OTA 本地逻辑 | [desktop/update_controller.py](../desktop/update_controller.py) · [接入记录](client-ota.md) | `desktop/update_core.py`、`desktop/update_state.py` 负责状态、包校验、事务及产品隔离；`desktop/build_info.py` 为公开构建身份；`window_host.py` 限定窗口来源，`ui/app.js` 提供设置页入口；统一平台未接入，下载与安装未启用 |
| Windows 本机音频播放 | [edge/local_playback.py](../edge/local_playback.py) · [用法与设计](local-playback.md) | `edge/audio_output.py` 输出 PCM 到 Windows 设备；`desktop/bridge.py` 的固定 `local.*` 操作；独立队列、音量、循环和解码进程，不进入 Cloud Relay |
| 跨平台个人收藏 | [收藏功能设计](favorites-design.md) | Windows 安装级存储、Cloud 用户级存储、三平台来源身份与直接点播、本地 JSON 导入导出；`shared/favorites.py`、`cloud/favorites.py`、`desktop/favorites.py` 与共用 `static/js/favorites.js` |
| 频道成员预览与事件订阅 | [windows/channel_members.py](../windows/channel_members.py) · [成员事件协议](member-events-protocol.md) | `shared/member_events.py`、`windows/member_stream.py`、`cloud/member_events.py`、`desktop/member_watch.py`；共用 `static/js/channel-picker.js` / `member-events.js`，事件通知后读取短缓存快照 |
| Cloud / Edge 协议 | [shared/relay_protocol.py](../shared/relay_protocol.py) | 消息封装、业务动作白名单、超时与校验 |
| Cloud 证书自动加载 | [cloud/deployment/](../cloud/deployment/) | 公开证书文件监视、Caddy 信号加载、11 个端口的证书与 TLS 校验；[部署说明](cloud-edge-deployment.md#证书更新与自动加载) |
| 微信小程序 | [wechat-miniapp/](../wechat-miniapp/) · [适配验收](wechat-miniapp-adaptation.md) | `tool.json` 描述宿主入口，`pages/console/` 为原生页面，`services/kook-api.js` 处理多机器人上下文，`services/member-channel.js` 处理票据 WSS，`utils/` 处理映射与布局 |
| 回归测试 | [windows/tests/](../windows/tests/) · [Ubuntu/tests/](../Ubuntu/tests/) · [cloud/tests/](../cloud/tests/) · [edge/tests/](../edge/tests/) · [desktop/tests/](../desktop/tests/) · [wechat-tests/](../wechat-tests/) | 测试播放、鉴权、Relay、启动、桌面进度计时与拖动交互、微信客户端 |
| 提交前验证 | [scripts/](../scripts/) · [.github/workflows/](../.github/workflows/) | 平台同步、凭据扫描和 CI |

传统单机与 Cloud 角色根据对应目录的 `.env.example` 创建运行配置。V3 Windows Edge 的 Bot Token 与白名单可在免登录的客户端应用设置中修改，Cloud 连接配置也可在该页修改。`.env`、`Cookie/` 实际凭据、`data/` 数据库、日志、虚拟环境和全局 Node 包属于运行环境，发布只包含源码、文档、配置模板及测试。
