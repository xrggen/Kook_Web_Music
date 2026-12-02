# Windows 客户端 OTA 接入记录

状态：客户端预埋完成；统一平台尚未交付，未接入 staging 或生产，下载与安装未实现。

依据 ScreenShare 的 `docs/UNIFIED_OTA_INTEGRATION_STANDARD.md`，设计草案 rev 0.2（2026-11-30）。该标准明确声明通用 API、SDK、CLI 和授权链尚未实现。本项目不使用 ScreenShare 的旧 `/api/v3/client-update/*`、部署密钥或发布仓库，也不向文档示例地址发送请求。

## 已实现的入口

- “应用设置 → 应用更新”展示真实客户端版本和未接入状态，提供检查意图；播放服务离线时入口仍可用。
- `desktop/update_controller.py` 在桌面主进程隔离更新意图，`desktop/window_host.py` 的受限 `updates` IPC 检查本地窗口来源。renderer 只能发送固定动作，不能传 URL、项目、通道、文件路径或执行参数。
- 固定动作预留 status、check、download、cancel、install。目前只有 status 成功；check 返回本地 `OTA_NOT_CONFIGURED`，下载/安装返回本地 `OTA_NOT_READY`。这两个是客户端预埋错误码，不冒充中央 HTTP 协议错误。
- 没有网络传输、下载、文件替换、进程退出或安装执行；不读取 Bot Token、Cloud 配对、平台 Cookie、ScreenShare 凭据或环境中的 OTA 开关。不把失败和未接入显示为“最新版”。
- `desktop/build_info.py` 保存当前公开版本及与 Git 远端仓库名一致的 `Kook_Web_Music` 项目标识。当前构建没有受登记的 releaseId、目标或 updater 能力，不宣称有完整的协议 build identity。

## 待交付的接入资料

| 项目 | 当前情况及负责人 |
| --- | --- |
| 项目规范名 | 本仓库为 `Kook_Web_Music`；平台管理员仍须核验 owner、稳定仓库 ID 和控制权后登记 |
| component / line / target | 尚未登记；Windows Edge 是独立安装单元，不与 Cloud 或小程序共用候选 |
| installer / product / scope | 当前为 Windows x64 绿色 ZIP；未实现 NSIS 或经过审查的绿色版更新 profile，不能把 ZIP 冒充 `windows-nsis-v1` |
| versionScheme / policy | 尚未冻结；当前 `3.0.0-alpha1.8` 不符合草案仅接受正式版和 `beta.N` 的首期语法，不自动改名或伪装 GA |
| descriptor / origin / CDN | 尚未交付，不猜用现有 Cloud 或 ScreenShare 域名 |
| root / SDK / Schema / vectors | 平台 P0 尚未交付；不生成临时根，不从远程 capabilities 首次信任公钥 |
| 公开或私有 / 授权 | 尚未登记；公开检查应匿名，私有需中央用户授权，不复用 Bot 或 Cloud 密钥 |
| releaseId / sourceCommit / catalog | 尚无 OTA prepare、freeze、批准记录；本轮 Git 推送不等于 OTA 发行 |
| 真实安装与恢复证据 | 尚未执行；下载、自动安装、回滚和 GA 均不可宣称可用 |

## 正式接入时的实现顺序

1. 取得平台管理员交付的非敏感 integration descriptor、经受控审查的初始 root、固定版本 SDK/OpenAPI/Schema/测试向量及 staging；完成仓库、组件、目标和通道登记。
2. 选择并实际实现本项目安装 profile。绿色版如继续使用，须先与平台扩展目标/profile；不能自动解压覆盖活动程序。安装目录外保留用户数据和事务 journal，明确 DPAPI 同用户约束、数据兼容及恢复范围。
3. 将固定 SDK 接入桌面主进程，保持现有 IPC 意图边界；主进程固定身份、网络入口、受信根和允许 CDN。只有真实支持的 schema、策略和 profile 可上报能力。私有凭据由独立 OS 安全存储提供。
4. 完整验证用途隔离的 Ed25519 decision/manifest/root、nonce/有效期、上下文、目录高水位和 security epoch，再允许显示候选。版本和 beta/GA 采用冻结策略；显式订阅不等于授权，不自动降级。
5. 下载绑定固定 release/artifact/manifest 摘要，独立无业务凭据的请求、有界重试、受控缓存、完整大小和 SHA-256 校验。安装前再次获取固定候选的新鲜许可，持有产品级跨进程锁，用户确认后才调用固定参数安装器。
6. 只停止本产品已识别的进程，保留内存队列退出提示；不按 node/python 名称批量结束进程。新进程核验编译版本/releaseId、用户数据和基本业务健康，确认回执后才显示成功；不把 exit code 0 当作安装成功。
7. UI 按标准区分检查、无更新、不兼容、授权、网络/来源故障、信任错误、下载、待安装、待确认和恢复状态。没有受控接口时不发送遥测或日志。
8. 在隔离 staging 完成两版真实升级、跨项目拒绝、篡改/撤销、断网/续传、UAC/磁盘/占用/并发、重启和数据恢复。通过本项目验收后才能以合法新客户端启用生产；不能只改 JSON 或环境变量激活本轮预埋。

源码构建与包验收遵循 [发布流程](release-workflow.md)，末尾必须完成本项目的 env 历史清理并保留当前交付、凭据、用户数据和最小恢复材料。本轮没有修改中央平台或其他项目文件，也没有执行 OTA 生产写入。
