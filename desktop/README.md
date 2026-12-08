# V3 Windows 客户端

客户端使用 WebView2 承载独立的本地界面资源。窗口、导航、页面切换和播放栏属于桌面进程，Service 只提供数据与操作接口。客户端不导航到 Flask 页面；Service 断开或返回错误时，窗口与设置入口继续可用。

## 启动

1. 解压整个 `KookMusicV3-portable-alpha1.14.zip`，双击 `KookMusicV3/KookMusicV3.exe`。
2. 直接进入工作台，默认浅色，无需创建账号、登录或设置密码。无边框标题栏支持拖动、最大化和还原；窗口可通过边缘和四角调整大小。
3. 在“应用设置”填写 KOOK Bot Token、指令白名单，保存后在界面重启播放服务，再选择服务器与语音频道。Cloud 通过 HTTPS 地址与一次性配对码连接。

语音频道菜单支持悬浮或信息按钮预览成员，移开后收起；点击才选择，加入仍需确认操作。首次订阅后读取名单，成员进出或连接恢复才触发更新，不做成员定时轮询。成员查询经本机 Service 处理，界面不会接收 Bot Token。

播放方式位于页面标题旁。服务器、频道、输出设备和主题选择共用圆角菜单，支持键盘选择、Escape 关闭及深浅色主题；状态刷新不会收回未变化的菜单。

标题栏、导航和右侧区域使用连续的窗口底色，白色卡片呈现主要内容。浅色与深色主题均保留统一窗口按钮、拖动和边角缩放。

“应用设置”最底部的“应用更新”独立于播放服务，提供检查和测试版订阅；本地状态机、包校验、取消、安装事务与启动确认逻辑已实现。统一 OTA 标准当前为未上线草案，客户端明确显示“更新服务尚未接入”；不发 OTA 请求、不下载或执行更新。正式接入条件与产品安装边界见 [客户端 OTA 接入记录](../docs/client-ota.md)。

Bot Token 由当前 Windows 用户的 DPAPI 加密保存，只显示配置状态。客户端 IPC 限定操作名称与固定接口，不提供任意 URL、脚本或命令执行。二维码轮询参数和平台 Cookie 留在 Python 与 Service 内，界面只接收二维码和结果。Cloud 的登录、角色和权限不受 Windows 本机免登录设置影响。

EXE 同级的 `userdata` 保存配置、音乐账号状态、日志与 WebView2 资料，不能加入 Git 或打入分发包。旧版认证文件不迁移或删除。播放队列保存在 Service 内存中，关闭或重启服务会清空。绿色版固定使用回环端口 18483–18485；同一电脑本轮只运行一份。窗口关闭仅回收本实例 Windows Job Object 内的 Service 与子进程。

## 实现入口

“播放控制”标题旁可切换“本机播放”，使用 Windows 默认设备或指定设备聆听三平台音乐。无需配置 Bot 或加入语音频道；本机队列、循环、播放控制、音量和静音独立于 KOOK。详细用法和边界见 [本机播放](../docs/local-playback.md)。

| 位置 | 职责 |
| --- | --- |
| `ui/index.html`、`ui/app.css`、`ui/app.js` | 独立桌面工作台、视图状态、外观、窗口控件与持续播放栏 |
| `window_host.py` | WebView2、窗口来源检查、原生窗口操作和缩放 |
| `bridge.py` | 受限操作 IPC、平台二维码状态隔离、非敏感外观偏好 |
| `client.py` | Guardian 启动、实例识别、服务重启和自有进程回收 |
| `edge/local_playback.py`、`edge/audio_output.py` | Service 内的本机队列、三平台解析、FFmpeg PCM 解码和 Windows 音频设备输出 |
| `portable.spec` | 非敏感资源允许清单与冻结打包 |

运行依赖和验收见 [绿色版测试说明](../docs/portable-testing.md)。此 alpha 仍使用系统 Node/npm 音乐 API；FFmpeg/FFprobe 已随包内置，尚未完成三平台能力内建和 Guardian、Service、CloudBridge 的最终三进程拆分。
