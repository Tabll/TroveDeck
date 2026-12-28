# 文档索引

开发先读 [README](../README.md) → [CONTEXT](development/CONTEXT.md) → [START_HERE](development/START_HERE.md)，再按任务选择对应模块。日常使用从 [用户指南](product/USER_GUIDE.md) 开始。

## 模块与架构文档

| 用途 | 文档 | 内容 |
| --- | --- | --- |
| 整体架构 | [OVERVIEW](architecture/OVERVIEW.md) | 五服务、原件、解析、索引与资源约束 |
| 模块核心 | [LEDGER](architecture/LEDGER.md) · [TODOS](architecture/TODOS.md) · [VAULT](architecture/VAULT.md) · [CALENDAR](architecture/CALENDAR.md) · [PAYROLL](architecture/PAYROLL.md) | 账本、待办、凭据、日历与工资的数据、权限和恢复规则 |
| 文档与生命周期 | [DOCUMENT_WORKSPACE](architecture/DOCUMENT_WORKSPACE.md) · [DOCUMENT_EDITING](architecture/DOCUMENT_EDITING.md) · [DOCUMENTS](architecture/DOCUMENTS.md) | 页面树、仅阅读隔离、私人草稿、不可变版本、回收站与扫描 |
| 文档演进与检索 | [DOCUMENT_ROADMAP](product/DOCUMENT_ROADMAP.md) · [DOCUMENT_RETRIEVAL](architecture/DOCUMENT_RETRIEVAL.md) · [DOCUMENT_BLOCKS](architecture/DOCUMENT_BLOCKS.md) | Confluence 与 Rovo 对照、混合检索、块定位与反链、空间模板和 AI 逐段提案 |
| 存储与检索模型 | [STORAGE](architecture/STORAGE.md) · [EMBEDDING](architecture/EMBEDDING.md) | NAS / OSS / S3 迁移、独立加密备份位置、本地与云端 embedding 切换 |
| 内置智能助手 | [ASSISTANT](architecture/ASSISTANT.md) · [ASSISTANT_MEMORY](architecture/ASSISTANT_MEMORY.md) · [ASSISTANT_FOUNDATION](architecture/ASSISTANT_FOUNDATION.md) | 共享模型、图片输入、SSE、审批、长期记忆、附件额度、MCP 隔离与监控 |
| 助手成果与工具 | [ASSISTANT_RESULTS](architecture/ASSISTANT_RESULTS.md) · [ASSISTANT_WEB_TOOLS](architecture/ASSISTANT_WEB_TOOLS.md) · [ASSISTANT_SPEECH](architecture/ASSISTANT_SPEECH.md) | 资料范围引用、成果提案、DeepSeek 联网搜索/抓取、DeepSeek 语音转写 |
| 会员与订阅 | [MEMBERSHIP](architecture/MEMBERSHIP.md) · [BILLING](architecture/BILLING.md) | 自主注册、套餐配额、Apple / Paddle 沙盒订阅、账单与邮箱找回 |
| 移动端架构 | [Android 入口](../android/README.md) · [ANDROID](architecture/ANDROID.md) · [iOS 入口](../ios/README.md) · [IOS](architecture/IOS.md) | Kotlin / Compose 与 SwiftUI 原生客户端架构、安全与验证 |
| 架构决策 | [DECISIONS](architecture/DECISIONS.md) | 核心架构选择及演进记录 |

## 产品、开发与自托管运维

| 用途 | 文档 | 内容 |
| --- | --- | --- |
| 用户与产品 | [USER_GUIDE](product/USER_GUIDE.md) · [REQUIREMENTS](product/REQUIREMENTS.md) · [WEB_APP](product/WEB_APP.md) · [COMPETITIVE_ANALYSIS](product/COMPETITIVE_ANALYSIS.md) | 使用说明、产品边界、网页规格与开源竞品对比 |
| 界面设计评审 | [UI_EXPLORATION](product/UI_EXPLORATION.md) · [交互预览](../web/lab/README.md) · [设计验收](../design-qa.md) | 全站界面调研、助手布局与动效对比、离线运行方式与浏览器截图 |
| 开发协作 | [CONTEXT](development/CONTEXT.md) · [START_HERE](development/START_HERE.md) · [TODO](../TODO.md) · [CONTRIBUTING](../CONTRIBUTING.md) | 当前代码基线、回归库隔离、待办与分支/PR 规范 |
| 接口、UI 与测试 | [API_CONVENTIONS](development/API_CONVENTIONS.md) · [UI_SYSTEM](development/UI_SYSTEM.md) · [ACCEPTANCE](development/ACCEPTANCE.md) · [GITHUB_CI](development/GITHUB_CI.md) | Web / MCP 契约、共用组件、验收范围与七项 CI 门禁 |
| 演进与排错 | [PROGRESS](development/PROGRESS.md) · [LESSONS](development/LESSONS.md) · [DEPENDENCY_UPGRADE](development/DEPENDENCY_UPGRADE.md) | 里程碑概要、常见踩坑与依赖升级策略 |
| 自托管运维 | [DEPLOYMENT](operations/DEPLOYMENT.md) · [NAS](operations/NAS.md) · [BACKUP_RECOVERY](operations/BACKUP_RECOVERY.md) · [BILLING](operations/BILLING.md) | 五服务部署、SMB 挂载、加密备份恢复与订阅/邮件配置 |
| 配置与安全 | [配置说明](../config/README.md) · [.env.example](../.env.example) · [MCP 示例](../config/mcp/codex.example.toml) · [SECURITY](../SECURITY.md) | 无密钥的配置模板与安全边界 |

## 历史记录与验收证据

- [2026-12-28 备份轮换与中断监测](development/BACKUP_RETENTION_QA.md)记录最近 3 次成功升级的完整包、源码和应用镜像保留策略，涵盖[模型、数据库与 NAS 专项材料](operations/BACKUP_RECOVERY.md#模型与专项迁移回滚材料)、真实 Docker 引用检查、故障注入和隔离恢复演练。
- [2026-12-27 文档复用与 AI 修改第二阶段](development/DOCUMENT_BLOCKS_QA.md)记录相邻迁移、恢复、四端联调和权限边界。[复现步骤](../tools/qa/blocks/README.md)只使用合成资料。
- [2026-12-27 文档检索第一阶段](development/DOCUMENT_RETRIEVAL_QA.md)记录切分和排序对照、原生与网页测试、MCP、模型降级及旧索引重建。[复现步骤](../tools/qa/retrieval/README.md)只使用合成资料。
- 其他版本按[里程碑记录](development/PROGRESS.md)查找。当前开放验证项见 [TODO](../TODO.md)。

## 如何维护

- **功能或接口变更**：同步更新对应模块设计、API / UI 约定与用户指南；未实现项明确记录在 `TODO.md`，不混入已支持能力。
- **部署或环境变更**：更新 `CONTEXT.md`、相关运维手册与配置模板。
- **经验沉淀**：问题根因与防复发做法记录在 `LESSONS.md`；架构演进记录在 `DECISIONS.md`。
- **链接完整性**：移动或删除文档时同步检查并修复所有站内入链与锚点。
- **隐私与秘密隔离**：`.local/`、真实 `.env`、密钥、恢复材料、个人服务器资产清单与私密部署报告不进入 Git。
