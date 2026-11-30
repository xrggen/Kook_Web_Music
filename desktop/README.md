# V3 Windows 客户端首轮实现

当前绿色版以 Microsoft Edge 应用窗口显示真实控制台，并由本程序启动和监督本实例的 Edge Service。窗口使用独立浏览器资料目录；服务通过应用系列与实例 ID 校验，默认使用本机 18483 端口，不会连到 Cloud 或旧实例。

## 启动

1. 从 `KookMusicV3-portable-alpha1.1.zip` 解压 `KookMusicV3` 文件夹，双击 `KookMusicV3.exe`。
2. 首次启动时为本机管理员输入并确认密码，之后登录本地控制台。
3. 进入“设置 → 机器人与媒体配置”，填写 KOOK Bot Token 和指令白名单；进入 Cloud 配对/远程节点区域绑定客户端。Bot Token 在当前 Windows 用户 DPAPI 下保存，浏览器端不会接收原值。

首次启动密码只通过进程环境初始化，不写入凭据 JSON，也不会出现在命令行或日志中。Bot Token 不显示原值，界面只返回是否已配置；DPAPI 加密配置和 Web 密钥存入 `userdata`。本包固定使用端口 18483/18484/18485，不读取现有 `.env`。服务重启时，用户应关闭并重新打开绿色版；Service 的不可恢复故障由 Guardian 停止整个本实例，提示用户重开。

解压目录在 EXE 同级创建独立 `userdata`，含本机控制数据库、凭据、音乐账号登录态、日志与隔离的 Edge 浏览器资料。播放队列目前只保存在 Service 运行内存中，关闭服务会清空。绿色版固定使用端口 18483–18485；同一电脑本轮只运行一份，其他 Bot 请在另一台电脑测试。不要把 `userdata` 加入 Git。

运行依赖和验收步骤见 [绿色版测试说明](../docs/portable-testing.md)。这仍是测试包：Windows 绿色目录包内带 Python，音乐平台连接仍依赖系统 Node/npm 全局 API 与 FFmpeg；Guardian、Service、CloudBridge 三进程和三平台 Python 内建尚未完成。后续目标边界见 [桌面应用评估](../docs/desktop-app-feasibility.md)。
