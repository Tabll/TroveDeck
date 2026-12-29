# 项目上下文

本文记录 **TroveDeck** 当前的代码基线、运行时版本、核心边界与开发约束；后续待办见 [TODO](../../TODO.md)，开发与隔离测试命令见 [开发起步](START_HERE.md)。

> Web、原生客户端、邮件、导出文件和 MCP 服务展示名称统一为 TroveDeck。内部 Python / npm 包名、CLI、Compose 项目与镜像名、移动端工程和应用 ID、已有对象前缀和密钥标识保持兼容。旧 MCP 客户端的本地别名可继续使用。

## 当前功能基线（Schema `0029`）

- **[界面语言](../product/USER_GUIDE.md#切换界面语言)** 支持简体中文和 English，默认简体中文。Web、iOS 和 Android 各自本地保存，登录前即可选择。语言独立于账户主题、助手偏好和业务数据，沿用既有 API、时区和存储格式。
- **网页工作台**支持折叠导航、全局搜索、总览和按需载入的业务页面。智能助手提供对话、分栏、专注三种布局和可选思考动效，工具状态、审批、来源与成果回执沿用既有 API。[总览的五个分类](../product/WEB_APP.md#工作台总览)、个人设置的九个分类、[管理后台的七个分区](../product/WEB_APP.md#管理后台分区)和[会员与用量的六个分类](../product/WEB_APP.md#会员与用量分区)共用导航，桌面左侧导航切换右侧内容，手机使用吸顶分类菜单。各分类按需读取，可通过链接直接打开。通用设置包含语言、助手动效与时区。语言由当前浏览器共用，布局和动效按账户分别保存在当前浏览器。参见[网页规格](../product/WEB_APP.md)与[组件约定](UI_SYSTEM.md)。
- **原生工作台**在 [iOS](../architecture/IOS.md) 与 [Android](../architecture/ANDROID.md) 共用“我的一天”、助手三种布局与三种动效。手机用详情面板，宽屏可并排查看来源与工具过程。审批与待核对操作始终独立显示。主题按账号同步，布局与动效按服务器和账号保存在当前设备，聊天草稿只保存在内存。参见[手机使用说明](../product/USER_GUIDE.md#ios-和-android-工作台)。
- **文档知识库与工作区**：空间概览、父子页面树、标签收藏、模板、全文阅读与目录、图文 / Markdown 富文本编辑、私人草稿自动保存与故障缓冲、不可变原件版本对比与确认恢复、回收站批量操作、单篇「参与检索 / 仅阅读」围栏、NAS 扫描与中文 OCR。
- **[内容块、双向链接与模板](../architecture/DOCUMENT_BLOCKS.md)** HTML、Markdown、TXT 支持可跟随发布的段落链接、入链和出链、同步引用。空间模板保留独立版本、变量和已发布页面汇总。Web、iOS、Android 可选择 1–20 段提问或审阅文字修改，逐项采纳另存私人草稿。MCP 的 `kb:structure` 和 `kb:propose` 需要分别授权，默认范围未扩大。[合成验证](DOCUMENT_BLOCKS_QA.md)覆盖旧数据和恢复，未做生产部署。
- **[文档检索与证据](../architecture/DOCUMENT_RETRIEVAL.md)** 在 Web、iOS、Android、MCP 与助手共用范围筛选、原词和向量候选、片段定位与原件新旧标记。本人可另按标题翻页浏览。新建索引按章节、段落、代码与表格行切分，已有绑定保持原规则，管理员可[选择同一模型重建](../architecture/EMBEDDING.md#升级已有索引)。[合成验证](DOCUMENT_RETRIEVAL_QA.md)独立于实例部署及真实资料验收。
- **原件存储与独立加密备份**：支持本地目录、SMB / NAS、阿里云 OSS V4 与 S3 兼容存储，支持受控迁移（暂停 / 继续 / 逐文件校验 / 确认切换）与迁回；完整加密备份（KCB1）可独立配置 NAS 或 OSS / S3 目的地，支持队列化立即备份与历史副本同步。已实现[分层保留与中断告警](../operations/BACKUP_RECOVERY.md#自动保留与升级保护)，宿主登记成功包，按升级时间额外保护最近 3 次成功升级前的完整包。旧版已启用的 NAS 保护名单经运维预演确认后切换。[应用回滚轮换](../operations/BACKUP_RECOVERY.md#应用回滚材料轮换)沿用同一窗口，按凭据绑定源码摘要及 Service、Worker 镜像 ID。旧版材料明确核对后纳管，清理中断需重新预演。主服务独立检查定时器、备份新鲜度和各项轮换状态。
- **[模型与专项迁移](../operations/BACKUP_RECOVERY.md#模型与专项迁移回滚材料)** 模型只保留上一个实际验证可用的回退镜像。数据库大版本升级、权限修复和本地原件切换 NAS 分别观察，满 30 天且有 30 个成功备份日，核对最新完整包的隔离恢复回执后才可清理。首次纳管和中断恢复需人工核对，正常轮换随成功备份自动执行。
- **检索模型与迁移**：默认本地 CPU BGE-M3（`5617a9f61b028005a4858fdac845db406aefb181`，dense + sparse）；管理员可配置 OpenAI 兼容文本或 DashScope / Jina 图文 embedding，测试能力后在独立 collection 重建并确认切换。
- **复式账本、日历与工资**：精确 `Decimal` / `NUMERIC` 复式分录、收入 / 支出 / 转账 / 退款冲销、CSV / XLSX 导入、独立统计总览（八类图表与期间对比）、月 / 周 / 日程视图、周期自动待办与记账（仅账本内业务）、工资提前预填与本人确认分配。
- **内置加密凭据保险库**：注册 / 首次登录自动初始化与机器槽默认自动解锁，本人验证密码后下载独立恢复文件并确认离线保存，支持紧急暂停、DEK 轮换与多用户独立灾难恢复；MCP 仅开放单独授权的目录元数据，不返回明文。
- **内置智能助手、联网与语音**：共享多协议模型（OpenAI Responses / Chat / Claude）、图片输入与独立图片 Token 预算、思考档位、[按需加载内置工具与简短重试所需的只读工具](../architecture/ASSISTANT.md#按需加载内置工具)、独立提问时预读已授权的资料库、待办清单或账本列表（可[直接展示名称](../architecture/ASSISTANT.md#直接展示名称列表)，数量与列表字段由模型一次整理）、[可中途停止的知识库检索](../architecture/ASSISTANT.md#知识库检索的事务边界)、单次执行内复用模型连接、稳定的提示词前缀、首段正文即时推送与断线快照续接、逐项写入审批、个人 / 共享 MCP、每轮资料范围与可追溯版本引用、成果提案与修改差异、默认关闭的本人加密长期记忆与自动整理、DeepSeek 网页搜索 / 抓取（逐次审批 + 快照引用）以及 DeepSeek ASR 语音输入与时长计量。
- **会员、订阅沙盒与找回**：自主注册开关、免费 / VIP 套餐、周期 Token / 文档空间 / 附件 / 联网 / 语音额度、统一订阅与账单模型、Apple StoreKit 2 与 Paddle 网页沙盒、验证邮箱与一次性找回链接（正式收款默认关闭）。
- **多端客户端与运行加固**：Vue / TypeScript 响应式网页与公开主页粒子保险库、原生 SwiftUI（iOS / iPadOS 27+）与 Kotlin / Jetpack Compose（Android 10+）客户端；主服务支持 `KB_TRUSTED_PROXY_CIDRS` 可信代理限流、SSE 批处理与周期 TTL 清理。
- **[错误上报](../operations/DEPLOYMENT.md#错误上报)** 可接入 Sentry 或 GlitchTip。主服务统一发送服务端、后台任务、Worker 和已登录网页的精简异常信息。[诊断分组](API_CONVENTIONS.md#错误诊断)区分生命周期阶段、Worker 网络类型与网页脚本来源。未配置 DSN 时关闭，测试与恢复环境禁用。沿用五服务网络和现有数据库结构。

## 运行时与组件基线

| 项目 | 当前基准 |
| --- | --- |
| Python / 包管理 | Python `3.14.8` / `uv 0.13.0` |
| 前端运行时 | Node `26.11.1` / Vue 3.5.48 / Vite 8.4.4 / TypeScript ~6.0.3 |
| 数据库与迁移 | PostgreSQL `18.6`（`public` + `vault` 双 schema，Alembic schema `0029`） |
| 向量索引与模型 | Qdrant `1.20.4`（[已有实例切换](../operations/DEPLOYMENT.md#qdrant-版本切换)），Torch 2.14.1+cpu / Transformers 5.27.1，本地默认 `BGE-M3`（revision `5617a9f61b028005a4858fdac845db406aefb181`） |
| 服务拓扑 | 五服务 Compose：`kb-service`、`kb-worker`、`kb-models`、`qdrant`、`postgres` |
| 移动端构建 | Android Gradle 8.13 / AGP 8.13.2 / Kotlin 2.2.21 / compileSdk 36.1；iOS Swift 6 / iOS 27+ |

## 关键架构与安全边界

1. **角色分离**：PostgreSQL 分离管理角色 `kc_owner`、常驻应用角色 `kc_app` 与保险库角色 `kc_vault`；常驻应用角色不持有 DDL 权限。
2. **密钥与隔离**：机器密钥仅挂载给 `kb-service`，不进入备份包与向量库；`kb-worker` 仅以只读方式挂载原件且无数据库连接或机器密钥。
3. **单进程助手与幂等**：`kb-service` 默认单 Uvicorn worker 运行，启动时将中断的助手执行与审批标记为中断，不自动重放未知外部副作用。
4. **恢复围栏**：恢复工具默认撤销旧会话与 MCP Token、作废 AI 租约并递增代次、暂停所有自动计划、停用全部模型 / MCP / 联网 / ASR / 支付与邮件外部连接，并切回本地备份目标。
5. **测试库隔离**：`pytest` 会 `TRUNCATE` 指定测试库的全部业务表，运行前必须按 [开发起步](START_HERE.md#回归数据库隔离) 显式隔离 `KC_TEST_DATABASE`、`KC_TEST_PORT`、`KC_TEST_DB_CONTAINER`。

## 协作与私有配置边界

- 默认分支 `main`，功能分支经 PR 七项必需检查后 Squash 合入（见 [CONTRIBUTING](../../CONTRIBUTING.md) 与 [GITHUB_CI](GITHUB_CI.md)）。
- 自托管运维所需的真实 SSH 配置、主机清单、登录凭据、机器密钥、恢复材料与私有运维笔记均保存在 Git 忽略的 `.local/` 目录，严禁提交到版本库。
