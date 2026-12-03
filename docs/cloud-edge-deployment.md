# Cloud / Edge 部署

在公网服务器运行 Cloud，在常开播放机运行 Edge。Edge 主动建立出站 WSS。本地 Web、Bot、Node API 和 FFmpeg 都在播放机运行。

## 端口

| 节点 | 入口 | 用途 |
| --- | --- | --- |
| Cloud 公网 | TCP `28443` | 浏览器与小程序的 HTTPS Web/API，以及成员通知 WSS |
| Cloud 公网 | TCP `28470–28479` | Edge WSS 端口池，V3 路径 `/edge/v2/connect`；旧接入为 `/edge/v1/connect` |
| Cloud 回环 | `127.0.0.1:18473`、`127.0.0.1:18476` | Flask 与 RelayHub |
| Windows V3 绿色版回环 | `127.0.0.1:18483–18485` | Service、网易云 API、QQ API |
| 源码启动 / 旧 Edge 回环 | `127.0.0.1:18473–18475` | 本地 Web、网易云 API、QQ API |

公网服务器需有域名和可信 TLS 证书。使用 Caddy HTTP-01 时，按证书申请方案放行 TCP 80。Cloud 和 Edge 的内部端口留在回环接口，Edge 无需配置公网入站。

## 证书更新与自动加载

当前音乐网关使用 Certbot 签发证书、Caddy 加载证书文件。`kook-music-cert-renew.timer` 保留原有续期计划；证书文件更新后，由 `kook-music-cert-reload.path` 监听已部署的公开证书 `fullchain.pem`，自动触发同名 service。配置位于 [cloud/deployment](../cloud/deployment/)，用于当前 `music.12306.gd.cn` 部署，其他环境需先修改域名、容器名、路径与端口。

加载服务等待两秒，让证书与私钥安装完成，再比对磁盘证书和 HTTPS/WSS 实际提供的证书。存在差异时，先验证 Caddy 配置，再发送 `SIGUSR1` 重新加载。此方式适用于使用 `caddy run --config` 且关闭管理 API 的网关；无需启用管理端口，也不重启容器。行为依据见 [Caddy 信号说明](https://caddyserver.com/docs/command-line#signals)。

加载后必须在 HTTPS `28443` 和全部十个 WSS 端口验证序列号、证书有效期、域名和受信任证书链。失败时 service 返回失败，并在十秒后重试，五分钟内最多六次。续期脚本末尾同样调用加载服务，即使本次没有改动证书文件，也会检查并修复已加载证书与磁盘证书不一致的问题。已有续期脚本的 Caddy 重载改为 `SIGUSR1`，避免向关闭的管理 API 发请求。

安装文件位置如下：

| 源码 | 服务器位置 |
| --- | --- |
| `kook-music-cert-reload.sh` | `/usr/local/sbin/kook-music-cert-reload`，权限 `0755` |
| `kook-music-cert-reload.service` | `/etc/systemd/system/kook-music-cert-reload.service` |
| `kook-music-cert-reload.path` | `/etc/systemd/system/kook-music-cert-reload.path` |

安装并校验后执行 `systemctl daemon-reload`、`systemctl enable --now kook-music-cert-reload.path`，再运行一次 `systemctl start kook-music-cert-reload.service`。用 `systemctl show kook-music-cert-reload.service -p Result -p ExecMainStatus` 检查结果；用 `systemctl list-timers kook-music-cert-renew.timer` 检查原续期计划。验收需实际触发公开证书的文件监视事件，并确认 service 新的一次执行成功，不能只检查证书文件的到期日。私钥不输出、不复制到源码或发布包。

## 启动 Cloud

V3 多机器人模式需要 Cloud 和 Edge 同时更新。Cloud 管理员登录后进入“机器人与客户端”（`/bots`）生成一次性配对码；Windows Edge 设置页填写 Cloud HTTPS Web 地址和配对码。未预定机器人 ID 时，Cloud 管理员还需批准该设备申请；随后在同页给用户分配机器人权限。Web 和小程序均先选机器人，再选服务器和语音频道。Bot Token 在客户端设置，Cloud 不接收该值。完整行为与验收见 [多机器人设计](v3-cloud-multi-bot.md)。

旧 Relay v1 默认不接入多机器人模式。过渡期仅可由管理员明确设置 `CLOUD_ALLOW_LEGACY_SINGLE_BOT=true`、`CLOUD_LEGACY_BOT_ID`、`CLOUD_LEGACY_AGENT_ID` 固定旧实例；新增机器人前升级旧 Edge。不要把旧单机器人的全局 Scope 授给未来所有机器人。

在服务器以专用服务账号准备仓库和 Python 3.10+。从仓库根目录操作。

```bash
python3 -m venv ~/.venvs/kook-cloud
source ~/.venvs/kook-cloud/bin/activate
python -m pip install -r cloud/requirements.txt
test -e cloud/.env || (umask 077; cp cloud/.env.example cloud/.env)
```

在 `cloud/.env` 设置随机的 `SECRET_KEY` 和 `EDGE_AGENT_TOKEN`。`EDGE_AGENT_ID` 的默认值为 `edge-main`，须与 Edge 一致。保留 `AUTH_COOKIE_SECURE=true`，仅当 Web 入口是受信反代且后端保持回环监听时使用 `AUTH_TRUST_PROXY_HEADERS=true`。若启用小程序微信绑定，另外设置该小程序的 `WECHAT_MINIAPP_APP_ID` 和 `WECHAT_MINIAPP_APP_SECRET`。运行后打开另一个终端检查回环端口。

```bash
python cloud/run.py
# 另开终端
curl -fsS http://127.0.0.1:18473/healthz
```

部署 [Caddy 示例](../cloud/Caddyfile.example)前替换所有 `music.example.com`，并按实际环境校验证书和配置。Web HTTPS 入口的 `/client/v1/member-events` 转发到 RelayHub `127.0.0.1:18476`，其余页面/API 转发到 Flask `127.0.0.1:18473`；Edge WSS 端口池仍仅接受指定接入路径。用 `caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile` 检查配置，再由服务管理器加载。

小程序还需在微信平台将相同 Cloud 主机与 Web 端口登记为 **socket 合法域名**，例如 `wss://music.example.com:28443`，保留原有域名。HTTPS 请求可用不代表 WSS 已获准；不要关闭域名或 TLS 校验。成员通知使用短时一次性票据，不能将其写入代理 URL 或日志，见 [成员事件协议](member-events-protocol.md)。

Cloud 可用 [systemd 示例](deployment.md#systemd)托管，把启动脚本、服务名和解释器改为 Cloud 对应值。Cloud 的 Relay 与状态缓存保存在进程内，先使用单进程部署。

## 启动 Edge

1. 按 [Windows](../windows/README.md) 或 [Ubuntu](../Ubuntu/README.md) 准备播放依赖。Ubuntu Edge 在平台目录配置 Bot Token 与白名单；V3 Windows Edge 可启动并登录后在本地设置页填写，保存后重启 Edge。已有单机进程时先停它。
2. Ubuntu Edge 按 [Edge 配置模板](../edge/.env.example)创建 `edge/.env`，设置 Cloud 主机名、端口池、Agent ID 和与 Cloud 一致的 Agent Token。V3 Windows Edge 可在首次登录后的“设置 → 远程控制节点”填写这些值，无需预先创建 Edge `.env`。公网 TLS 校验保持开启。
3. 从仓库根目录运行 `python edge/run.py`，Windows CMD 可运行 `start-edge.cmd`。Edge 同时提供本地页面和播放服务。
4. 从本地 Web 的设置页查看远程连接状态。Edge 第一次启动从环境配置初始化，后续远程连接设置以 Edge 本地保存的配置为准。在设置页保存修改即可让 Agent 重连。

## 验收与升级

- 访问 `https://<cloud-domain>:28443/healthz`，确认 `role=cloud`、`edge_connected=true`。首次从公网控制台登录后按提示改密。Cloud 与 Edge 各自管理 Web 账号和会话。
- 在 Cloud 选择目标频道并发起播放，核对 Edge 本地页面的队列与 KOOK 实际音频。用 `/ping` 检查 Bot 指令。
- 连接失败时先核对配置中的 Agent ID、Token、域名、WSS 路径与证书。若只有部分端口异常，在 Edge 设置页检测端口池。Cloud 离线时，Edge 可继续本地管理和播放。
- 按 [运维](operations.md)与 [发布流程](release-workflow.md)记录当前版本、备份和回滚能力。仅在运行组件变更需要重启时切换对应单元。完整重启播放端会清空内存队列。
