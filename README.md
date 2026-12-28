# TroveDeck

> Self-hosted personal data workbench uniting a hybrid-search knowledge base, double-entry ledger, encrypted credential vault, and human/AI task management — with Web, native iOS/Android clients, and standard MCP.

**TroveDeck** 是一套面向自托管场景的个人数据工作台，将**文档知识库、复式账本、内置凭据保险库与人工 / AI 待办**整合在同一套权限与数据边界内，通过统一日历和跨模块关联衔接。Web、iOS / Android 原生客户端与标准 MCP 共用同一业务层与审计体系。

Web、iOS 和 Android 支持[简体中文与英文切换](docs/product/USER_GUIDE.md#切换界面语言)。Select **English** on the sign-in screen or change **Interface language** in Settings. Your content stays in its original language.

> 注：为保持容器、数据库迁移、移动端包名及既有自托管实例的向后兼容，项目内部 Python 包名与容器服务名保留 `knowledgecenter`。

## 核心能力

- **文档工作区与混合检索**：空间概览、父子页面树、全文阅读与目录、图文 / Markdown 编辑、私人草稿自动保存、不可变原件版本对比与确认恢复；支持上传、NAS 扫描、中文 OCR 与回收站批量操作。文档可独立设为「参与检索 / 仅阅读」（仅阅读排除全文搜索与 AI 读取）。默认本地 BGE-M3（dense + sparse），管理员可配置 OpenAI 兼容文字或 DashScope / Jina 图文 embedding 并受控重建切换。详见 [文档工作区](docs/architecture/DOCUMENT_WORKSPACE.md) 与 [模型配置](docs/architecture/EMBEDDING.md)。
- **可迁移原件与独立加密备份**：支持本地、SMB/NAS、阿里云 OSS V4 与 S3 兼容存储，迁移支持暂停、继续、逐文件校验与确认切换。完整加密备份采用流式 KCB1 信封加密（X25519 + HKDF-SHA256 + AES-256-GCM），可独立选择 NAS 或 OSS / S3 目的地，支持服务器与 NAS 分层保留，额外保护最近 3 次成功升级前的完整包，同步保留配套的[源码和应用镜像](docs/operations/BACKUP_RECOVERY.md#应用回滚材料轮换)，提供中断告警和隔离环境恢复验证。[模型与专项迁移](docs/operations/BACKUP_RECOVERY.md#模型与专项迁移回滚材料)单独管理，模型保留上一个可用镜像，数据库与 NAS 迁移成功运行满 30 天并通过验收后才清理。详见 [存储架构](docs/architecture/STORAGE.md) 与 [备份恢复](docs/operations/BACKUP_RECOVERY.md)。
- **复式账本、日历与工资**：PostgreSQL `NUMERIC` / `Decimal` 精确金额与复式分录，支持收入 / 支出、转账 / 手续费、退款 / 冲销、CSV / XLSX 核对导入及八类统计图表；统一月 / 周 / 日程视图关联待办和账本，支持周期自动记账（仅账本内业务，不触发真实银行划款）与工资预填 / 确认分配。详见 [账本设计](docs/architecture/LEDGER.md) 与 [工资与日历](docs/architecture/PAYROLL.md)。
- **加密凭据保险库**：独立数据库角色（`kc_vault`）与机器密钥槽自动解锁，本人验证密码后下载离线恢复文件，支持紧急暂停、密钥轮换与独立恢复；凭据明文不进入向量索引、日志或默认 MCP 响应。详见 [凭据设计](docs/architecture/VAULT.md)。
- **待办、内置 AI 助手与 MCP**：支持清单、子项、版本冲突校验、AI 执行租约与失联核对；内置助手支持多协议模型（OpenAI Responses / Chat / Claude）、图片输入、思考档位、SSE 流式输出、逐项写入审批、个人 / 共享 MCP、联网搜索与抓取（DeepSeek Search/Fetch）、语音输入（DeepSeek ASR）、每轮资料范围引用与加密长期记忆。详见 [内置助手](docs/architecture/ASSISTANT.md) 与 [API / MCP 约定](docs/development/API_CONVENTIONS.md)。
- **会员、配额与多端覆盖**：支持自主注册开关、免费 / VIP 套餐、周期 Token / 文档空间 / 附件 / 联网 / 语音额度计量、Apple StoreKit 2 与 Paddle 沙盒账单框架及邮箱找回；提供响应式 Vue / TypeScript 网页端、原生 SwiftUI（iOS / iPadOS）与 Kotlin / Jetpack Compose（Android）客户端。

文档工作区的[四阶段规划与 Confluence 对照](docs/product/DOCUMENT_ROADMAP.md)说明后续方向。第一阶段的[检索与证据](docs/architecture/DOCUMENT_RETRIEVAL.md)让 Web、iOS、Android、MCP 和内置助手按相同范围查找原文。已部署旧索引的实例可按[升级步骤](docs/architecture/EMBEDDING.md#升级已有索引)启用结构化切分。

第二阶段的[内容块与页面复用](docs/architecture/DOCUMENT_BLOCKS.md)支持复制段落链接、查看反链、同步引用、用带变量的空间模板创建草稿。Web、iOS、Android 可只问选段或逐项采纳修改，获单独授权的 MCP 客户端也能提交提案。本人核对并发布后原文才会变化。[操作示例](docs/product/USER_GUIDE.md#引用和复用已发布内容) · [合成测试记录](docs/development/DOCUMENT_BLOCKS_QA.md)

## 架构概览

默认五服务 Compose 架构（详见 [整体架构](docs/architecture/OVERVIEW.md)）：

| 服务 | 职责 |
| --- | --- |
| `kb-service` | FastAPI 主服务：网页静态资源、REST / MCP、认证与权限、四模块业务、助手执行与日历调度 |
| `kb-worker` | 后台扫描、受限子进程文档解析 / OCR、向量索引发布（无数据库凭据与机器密钥） |
| `kb-models` | 本地 CPU BGE-M3（dense + sparse）推理服务 |
| `qdrant` | 可由原件与解析缓存重建的混合检索向量索引 |
| `postgres` | PostgreSQL 18 权威业务数据与独立 `vault` schema 密文存储 |

## 快速开始

### 1. 本机开发与回归测试

基准环境：Python 3.14、uv、Node 26、Docker（PostgreSQL 18）。

```sh
uv sync --frozen --all-extras
npm ci --prefix web
npm run test --prefix web
npm run build --prefix web
```

> **重要**：`pytest` 会清空指定测试数据库中的全部业务表，运行回归测试时必须使用独立隔离测试库，详见 [开发起步](docs/development/START_HERE.md#回归数据库隔离)。

```sh
KC_TEST_PORT=15440 docker compose -p knowledgecenter-dependencies -f deploy/compose.test.yml up -d --wait
docker exec knowledgecenter-dependencies-db-1 createdb -U kc_test kc_test_local_validation
export KC_TEST_DATABASE=kc_test_local_validation
export KC_TEST_PORT=15440
export KC_TEST_DB_CONTAINER=knowledgecenter-dependencies-db-1
uv run --frozen pytest -q
uv run --frozen ruff check src tests tools/ci
python3 -m unittest discover -s tools/ci/tests -v
```

### 2. 自托管生产部署

1. 复制 [.env.example](.env.example) 与 [deploy/nginx.conf](deploy/nginx.conf)，在宿主机受限目录 `/srv/knowledgecenter/private/compose.env` 中配置 `KB_PUBLIC_BASE_URL`、`QDRANT_API_KEY` 及存储参数（不要将任何真实密钥或 `.env` 提交到 Git）。
2. 按 [部署与维护](docs/operations/DEPLOYMENT.md) 初始化最小权限数据库角色（`kc_owner` / `kc_app` / `kc_vault`）、机器密钥与离线恢复材料，并启动 `deploy/compose.yml` 五服务。
3. 如需挂载 SMB / NAS 或配置对象存储与定时加密备份，参考 [NAS 接入](docs/operations/NAS.md) 与 [备份恢复](docs/operations/BACKUP_RECOVERY.md)。
4. 如需集中查看服务、后台任务、Worker 和网页异常，可启用 [Sentry 兼容错误上报](docs/operations/DEPLOYMENT.md#错误上报)。默认关闭。

## 目录结构

```text
src/knowledgecenter/   共享业务层、REST / MCP、文档解析、Worker 与恢复工具
web/                   Vue / TypeScript 响应式网页及移动共享编辑器
android/               Kotlin / Jetpack Compose Android 原生客户端
ios/                   SwiftUI iOS / iPadOS 原生客户端与 Xcode 工程
migrations/            PostgreSQL public / vault 的 Alembic 迁移
tests/                 业务、权限、不变量与加密恢复回归测试
services/models/       本地 CPU BGE-M3 模型服务与锁定依赖
deploy/                五服务 Compose、Dockerfile、Nginx 模板与备份脚本
config/                无密钥的配置与 MCP 客户端模板
tools/                 CI 门禁、本机合成预览与参数化运维脚本
docs/                  产品、架构、开发与自托管运维文档
.local/                本机私有配置、恢复材料、缓存与测试产物（Git 忽略）
```

## 文档导航

| 主题 | 入口 |
| --- | --- |
| 本机开发与测试隔离 | [开发起步](docs/development/START_HERE.md) · [贡献规范](CONTRIBUTING.md) |
| 产品与使用指南 | [用户指南](docs/product/USER_GUIDE.md) · [需求范围](docs/product/REQUIREMENTS.md) · [网页规格](docs/product/WEB_APP.md) |
| 架构与接口约定 | [整体架构](docs/architecture/OVERVIEW.md) · [API / MCP](docs/development/API_CONVENTIONS.md) · [UI 系统](docs/development/UI_SYSTEM.md) |
| 移动端客户端 | [Android 客户端](android/README.md) · [iOS 客户端](ios/README.md) |
| 自托管部署与运维 | [部署与维护](docs/operations/DEPLOYMENT.md) · [NAS 接入](docs/operations/NAS.md) · [备份恢复](docs/operations/BACKUP_RECOVERY.md) · [订阅沙盒](docs/operations/BILLING.md) |
| 安全与 CI 门禁 | [安全策略](SECURITY.md) · [GitHub CI](docs/development/GITHUB_CI.md) · [全部文档索引](docs/README.md) |

## 安全与许可协议

- 安全漏洞上报与自托管加固边界见 [SECURITY.md](SECURITY.md)。
- 本项目采用 **MIT + NO CLAUDE License (MITNC-1.0)**（`SPDX-License-Identifier: LicenseRef-MITNC-1.0`），详见 [LICENSE](LICENSE)。
