# Windows 客户端 OTA 接入记录

状态：客户端本地更新逻辑已实现；控制面和软件源未接入，生产网络、验签适配器和实际安装器均未启用。

依据 ScreenShare 的 `docs/UNIFIED_OTA_INTEGRATION_STANDARD.md`，设计草案 rev 0.2（2026-11-30）。该标准明确声明通用 API、SDK、CLI 和授权链尚未实现。本项目不使用 ScreenShare 的旧 `/api/v3/client-update/*`、部署密钥或发布仓库，也不向文档示例地址发送请求。

## 本轮可用的本地逻辑

“应用设置 → 应用更新”位于设置页最底部，在云端连接配置之后。播放服务离线或配置读取失败时仍可使用。测试版订阅需要用户明确选择，偏好按本机持久化，不能授予通道权限或启用来源。当前实际客户端仍明确显示“更新服务尚未接入”。

| 模块 | 已实现行为 |
| --- | --- |
| `desktop/update_controller.py` | 固定 status/check/subscription/download/cancel/install 意图与参数校验；只接受主进程产生的候选 handle，不接受 URL、项目、文件路径或命令 |
| `desktop/update_core.py` | 检查、候选、下载、校验、安装前复核、安装事务、等待新版本确认及恢复状态；同实例单操作与下载取消；不包含 HTTP 或进程启动代码 |
| `desktop/update_state.py` | 64 KiB 上限、重复字段/异常类型拒绝、原子 JSON 保存、OS 字节锁、目录和文件链接拒绝；更新状态与产品锁不包含业务凭据 |
| `desktop/build_info.py` | 实际公开版本和与仓库名一致的项目 ID；没有虚构已登记的目标/releaseId/updater 能力 |

本地核心接收受信主进程注入的 `VerifyingProvider` 和 `Installer`，当前应用不提供这两个适配器。接口是本项目的 Python 内部端口，不是中央平台已经冻结或上线的 SDK。只有未来验签适配器完整验证中央协议后，才能构造 `VerifiedDecision`；这个类型本身不代替加密验签。

核心会再次核对：请求 nonce/上下文/有效期、完整产品与目标身份、版本严格前进、来源最低版本、订阅、GA 双向晋级、目录修订和安全下限。不能把 alpha 静默映射成 beta，也不能同版本换包或自动降级。产品缓存命名空间由项目/组件/维护线/目标/产品/安装范围派生，不能共享候选或安全高水位。

下载使用主进程固定候选、不可执行 partial、大小上限、可取消分块写入、单调时钟总期限和完整 SHA-256。取消保留不可安装 partial；再次下载从头开始，尚未实现 HTTP Range 续传。Ready 不是永久安装许可：安装前重新检查同一候选、复核文件大小和摘要、要求用户确认并取得产品锁，然后记录 prepared/installing/awaiting-restart。只有新版编译身份与健康检查匹配才写 confirmed；安装器调用返回不能直接显示成功。

~~~mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Checking
    Checking --> Available: 已验签适配器返回并通过本地复核
    Available --> Downloading
    Downloading --> Available: 用户取消
    Downloading --> Ready: 大小及 SHA-256 一致
    Ready --> Rechecking: 用户确认安装
    Rechecking --> Installing: 固定候选复核与产品锁
    Installing --> AwaitingRestart
    AwaitingRestart --> Confirmed: 新版身份及健康确认
    AwaitingRestart --> RecoveryRequired: 身份不符或健康失败
~~~

当前 UI 的未接入状态独立于上述离线核心，不伪造候选或“已是最新版”。网络、来源授权、Ed25519/root 轮换、中央认证、下载 grant、实际解压/安装/退出/重启适配器均未连接；没有使用 ScreenShare 旧密钥、Bot Token、Cloud 配对或平台 Cookie，也没有新增远程地址设置。无外部适配器时只会保存非敏感订阅，不下载、不启动程序、不上报遥测。

## 离线验证边界

使用内存 provider 和惰性 installer fixture 驱动真实核心、非敏感临时文件、OS 锁及持久状态。覆盖包损坏/超长、取消、迟到或错误 nonce、跨项目/组件/目标、过期、回退、GA、并发、安装前撤销、候选变化、文件二次篡改，以及启动确认与失败恢复。fixture 只写入 `abcd` 等惰性字节，绝不执行更新包；这是本地功能验收，不代表真实软件升级或平台接入通过。

安装器端口的后续实现还必须在执行期间控制文件句柄/ACL、消除验包到执行的替换竞态，固定本产品退出与参数，处理 UAC/磁盘/占用并确认用户数据兼容；未通过真实安装验收前不得向生产声明 profile 可用。传输端口还须实现每次 HTTP 截止、取消响应和固定候选 grant；核心对分块间总期限的校验不能中断一个不合作的外部阻塞实现。

## 待交付的接入资料

| 项目 | 当前情况及负责人 |
| --- | --- |
| 项目规范名 | 本仓库为 `Kook_Web_Music`；平台管理员仍须核验 owner、稳定仓库 ID 和控制权后登记 |
| component / line / target | 尚未登记；Windows Edge 是独立安装单元，不与 Cloud 或小程序共用候选 |
| installer / product / scope | 当前为 Windows x64 绿色 ZIP；未实现 NSIS 或经过审查的绿色版更新 profile，不能把 ZIP 冒充 `windows-nsis-v1` |
| versionScheme / policy | 尚未冻结；当前 `3.0.0-alpha1.9` 不符合草案仅接受正式版和 `beta.N` 的首期语法，不自动改名或伪装 GA |
| descriptor / origin / CDN | 尚未交付，不猜用现有 Cloud 或 ScreenShare 域名 |
| root / SDK / Schema / vectors | 平台 P0 尚未交付；不生成临时根，不从远程 capabilities 首次信任公钥 |
| 公开或私有 / 授权 | 尚未登记；公开检查应匿名，私有需中央用户授权，不复用 Bot 或 Cloud 密钥 |
| releaseId / sourceCommit / catalog | 尚无 OTA prepare、freeze、批准记录；Git 源码推送不等于 OTA 发行 |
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
