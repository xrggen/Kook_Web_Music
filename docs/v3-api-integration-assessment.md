# V3 音乐 API 组件随应用交付评估

本评估面向 Windows Edge 桌面应用，基于 `kookmusic-v3` 的现有代码与本机已安装的两个**指定版本** npm 包。这里的“融进应用”定义为：用户安装一个安装包，由桌面应用管理全部音乐 API 运行时和进程；不要求 Python 与 Node 共用一个操作系统进程。当前仅形成设计，没有创建构建产物或修改现有运行实例。

## 结论与取舍

**建议作为 V3 的目标方案。** 在安装包中放一份应用专用 Node 运行时、`NeteaseCloudMusicApi@4.25.0`、`@sansenjian/qq-music-api@2.3.1` 及其经锁定的传递依赖，运行时不再调用系统 `npm root --global` 或要求用户手工全局安装。两个 API 仍各自运行在受控的本地后台进程中，Python 业务适配器及现有 HTTP 接口可基本保留。Bilibili 已由 Python 直接访问，不需要第三个 Node 组件。构建机继续遵守共享 `env` 依赖与缓存约定；依赖只进入安装工件，不进入 Git 仓库。

这会改变 V2 用户指定的“系统 Node/npm”运行方式，故 **V3 安装版** 与 **现有 CLI 版** 应有明确模式边界。CLI 保持系统 Node 兼容，V3 安装版默认只使用自身经校验的组件，不因包缺失回退到未知系统全局包。Node 组件内置后，FFmpeg 与 WebView2 是否内置仍是单独的安装决策，不能据此宣称整个应用已经完全免前置依赖。

| 方案 | 用户侧依赖 | 风险与判断 |
| --- | --- | --- |
| **一份安装包 + 应用专用 Node + 两个 API 子进程** | 不需用户安装 Node/npm/API 包 | 推荐。保留现有 Python 调用边界，组件版本固定，子进程故障可独立恢复；仍需检查端口、状态写入和许可。 |
| 一个 Node 子进程同时承载网易云与 QQ | 同上 | 可做后续优化。要写联合启动器，核对 Express/Koa 路由、全局变量、端口与退出行为；减少一个进程不足以抵消首版兼容风险。 |
| Node SEA，把每个 API 做成独立 EXE | 同上 | 可探索。Node 官方 SEA 当前要求将依赖整理为单个入口脚本，资源和动态文件访问需特殊处理；两套上游项目均有文件读取/写入，首版不选。[Node SEA 文档](https://nodejs.org/docs/latest-v24.x/api/single-executable-applications.html)。 |
| Node C++ 嵌入 Python/GUI 进程，或把两套 API 重写为 Python | 表面上可减少子进程 | 不建议当前版本。Node 嵌入接口涉及 V8/进程状态，官方提示主要版本间可能有破坏性变化；重写则需长期追随音乐平台协议。[Node 嵌入接口文档](https://nodejs.org/docs/latest-v24.x/api/embedding.html)。 |

## 当前三平台边界

| 平台 | 当前实现 | 安装版建议 |
| --- | --- | --- |
| 网易云 | `windows/utils.py`、`windows/account_api.py` 经 `127.0.0.1:18474` 调用全局 Node 包；`windows/run.py` 启动其 `app.js` | 固定版本 API 随安装包交付，仍用 18474 与 Python 适配器；API 进程由应用持有。 |
| QQ | `windows/qq_utils.py`、`windows/qq_account_api.py` 经 `127.0.0.1:18475` 调用全局 Node 包；`windows/run.py` 加载其 `dist/app.js` | 固定版本 API 随安装包交付，仍用 18475 与 Python 适配器；账号状态留在用户数据目录。 |
| Bilibili | `windows/bili_utils.py` 通过 Python `requests` 调用上游接口 | 随 Python 冻结包交付，无独立 API 进程。 |

本机包的 `package.json` 声明：网易云 4.25.0 有 13 个直接依赖，QQ 2.3.1 有 6 个直接依赖；两包都声明 MIT。此处没有完成传递依赖许可证或漏洞审计，不能仅凭顶层许可证批准发行。[网易云 npm 包](https://www.npmjs.com/package/NeteaseCloudMusicApi)、[QQ npm 包](https://www.npmjs.com/package/%40sansenjian/qq-music-api)。

```mermaid
flowchart LR
    Installer["一个 Windows 安装包"] --> GUI["KookMusic.exe：窗口"]
    Installer --> Edge["Edge 后台：Flask / Bot / Cloud Agent"]
    Installer --> Runtime["专用 Node 运行时：一份"]
    Installer --> Packages["固定版本网易云与 QQ API"]
    GUI -->|127.0.0.1:18473| Edge
    Edge -->|127.0.0.1:18474| N["网易云 API 子进程"]
    Edge -->|127.0.0.1:18475| Q["QQ API 子进程"]
    Runtime --> N
    Runtime --> Q
    Packages --> N
    Packages --> Q
    Edge --> B["Bilibili Python 适配器"]
    N & Q & B --> Upstream["各音乐平台"]
```

“一个安装包”不等于“一个进程”。保持两个 Node 服务可复用现有接口和故障隔离；安装器内只有一份 Node 可执行文件。应用专用可执行文件应使用独立映像名，并在隔离 Windows 环境验证：其他应用按 `node.exe` 批量结束进程时，KOOK Music API 不受影响。详见 [V3 桌面应用评估中的进程隔离](desktop-app-feasibility.md#与其他应用的-node-进程隔离)。

## 实施前必须解决的兼容点

1. **运行模式与路径。** `windows/run.py` 当前以系统 `PATH` 查找 Node/npm、检查全局模块并拒绝项目内 `node_modules`。安装版需要从可信的应用资源清单解析专用运行时和包路径；现有 CLI 模式继续走系统分支。不能仅修改 `PATH` 来伪装成系统全局包，也不能在用户机器运行 `npm install --global`。
2. **组件写入。** 指定版本网易云 `app.js` / `generateConfig.js` 在操作系统临时目录写 `anonymous_token`；QQ 的 `dist/config/service-config.js` 在默认配置缺失或损坏时会向包目录写 `service-config.json`。安装目录应视作只读，匿名状态和配置应迁到应用用户数据目录；不能把运行时产生的凭据写入共享临时文件名或发行包。改动应以可审计的小补丁/受控 fork 管理，不直接修改共享全局包，也不复制用户 Cookie。
3. **依赖与资源。** 用固定版本、锁文件和完整性校验生成安装输入，打包所需 JS、静态资源与许可文件。构建依赖应复用共享 `env` 缓存并登记库存；源码仓库不提交 `node_modules`。npm 的锁文件与 `npm ci` 支持复现依赖树，但仍需检查包内动态加载和运行时文件路径。[npm 锁文件](https://docs.npmjs.com/files/package-lock.json.html/)、[npm ci](https://docs.npmjs.com/cli/v11/commands/npm-ci/)。
4. **进程与安全。** 后台按 PID、启动时间、可执行文件路径及实例标识管理自己的子进程；未知端口占用者只报错。两个 API 只绑定 `127.0.0.1`；评估是否为本地调用加入每次启动的访问凭据或使用受限 IPC。检查上游 API 是否会自动输出账号参数；日志须脱敏且写入用户数据目录。
5. **升级与许可。** Node 与两套 API 作为安装包的一部分独立于系统版本更新；每次升级要回归三个平台的搜索、取链、登录态和播放。收集 Node、所有 npm 传递依赖和拟附带媒体组件的许可文本及安全公告，不用 `npm audit fix` 在发行工件上临时改版本。[Node 许可文件](https://github.com/nodejs/node/blob/main/LICENSE)、[npm 审计说明](https://docs.npmjs.com/getting-started/running-a-security-audit/)。

## 最小验证门槛

- 在干净 Windows 测试环境中，不预装 Node/npm/两套 API，也能安装并启动 V3；同时确认安装目录只读时三平台搜索、账号状态、取链与播放可用。
- 进程清单显示 KOOK 专用的 Node 映像名；关闭、崩溃恢复、看门狗重启、升级、卸载后没有遗留子进程或端口。外部批量结束普通 `node.exe` 的测试只在隔离环境进行。
- 验证 Cloud 连接、KOOK `/ping`、Web 登录和静态资源、Bilibili、网易云与 QQ 的代表性操作；安装版运行时不得调用系统 `npm root --global`，也不得将真实凭据、数据库或日志包含在工件中。
- 发布前保存依赖清单、各版本哈希和许可归属；执行源码与工件安全扫描。WebView2、FFmpeg 的交付模式、安装包签名与最终大小在真实构建后再确认。

## 评估范围

已静态审阅本仓库的启动与三平台适配代码，以及本机共享 npm 根中两个指定版本包的**公开代码和包元数据**；未读取任何项目凭据或用户运行数据。没有新增或安装依赖，没有运行打包、许可证全量扫描或干净环境验收。因此结论为“推荐实施且边界清晰”，不是已完成的内置 API 版本。
