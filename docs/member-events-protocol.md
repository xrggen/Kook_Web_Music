# 成员事件协议

成员名单只在打开、成员变化和连接恢复时读取。不为名单设置刷新周期；现有播放进度、队列和连接心跳保持各自职责。

## 数据流

KOOK `joined_channel` / `exited_channel` → Service 缓存失效和内存通知 → Windows 本地桥接、Edge Relay `members.changed` → Cloud 获准订阅者 → 成员快照接口。网关回调仅投递通知，没有 HTTP 请求或界面等待。突发事件合并；通知队列和订阅连接均有上限。

Cloud / 小程序先 `POST /api/bots/{bot_id}/channels/members/subscribe`，请求体包含 `guild_id`、`channel_id`，携带现有会话和 CSRF。该订阅允许获准的 viewer，继续检查 Bot 资格、资源归属和频道 Scope。返回 `success`、`protocol: kook-members-v1`、30 秒一次性内存 `ticket` 与固定 `path: /client/v1/member-events`；响应禁止缓存。

客户端连接既有 Cloud HTTPS 主机和端口对应的 WSS 路径，第一帧发送 `{type: subscribe, protocol: kook-members-v1, ticket}`。票据不放 URL、持久存储或日志。服务端只接受一次使用；每用户最多 2 个活动订阅，全局最多 32 条连接，包括尚未完成握手的连接。订阅期间重新校验会话与资源权限，撤销后关闭连接。

服务端通知字段为 `protocol`、`type`、`bot_id`、`guild_id`、`channel_id`、`service_generation`、`connection_epoch`、`revision`。`type` 为 `ready`、`changed`、`resync` 或 `unavailable`；客户端也统一处理传输/协议错误。通知不携带成员列表。`ready` 后读取首次快照；`changed` / `resync` 合并后重读，读取中再次变化则完成后补读一次。连接保活及权限复核不调用成员接口。

快照仍使用 `GET /api/bots/{bot_id}/channels/members?guild_id=...&channel_id=...`，返回 `{success,guild_id,channel_id,members:[{id,name,avatar,bot}],count,sampled_at}`。读取失败、离线、权限不足和空频道分别处理；中断时不能把旧名单当实时名单或替换成空频道。

## 本地客户端与生命周期

Service 的受限 SSE `/api/channels/members/events` 只发送 ready/变更通知与保活。Windows 由 Python 桥接在独立的可取消监听任务中接收，再通过固定窗口事件通知界面，不占用播放命令请求槽。独立 Web 控制台也可使用该 SSE；Cloud 浏览器与小程序使用票据 WSS。

关闭面板、切换 Bot/服务器/频道、进入后台或退出登录时关闭订阅并丢弃旧响应。只在面板保持打开时对真实断线退避重连，ready 后校准；不以定时读取代替事件流。旧 Edge 未声明 `member-events-v1` 能力时显示不可实时更新，不能伪造支持。

公网反向代理在 Web HTTPS 入口将固定 `/client/v1/member-events` 转发到现有 RelayHub `127.0.0.1:18476`，其余 Web/API 继续到 Flask。无新增公网端口；小程序发布验收须确认同一主机已登记为 socket 合法域名，不关闭平台域名或 TLS 校验绕过。
