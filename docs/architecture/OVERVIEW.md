# 整体架构

本文描述当前代码和部署职责；当前版本与运行基线见 [CONTEXT](../development/CONTEXT.md)，预算与目标不等于实测能力。

## 服务和数据职责

```mermaid
flowchart LR
    Web[响应式网页] -->|会话与 CSRF| Main[Python 主服务]
    AI[MCP 客户端] -->|独立 Bearer Token| Main
    Main --> DB[(PostgreSQL)]
    Main --> Q[Qdrant]
    Main --> Models[BGE-M3 CPU]
    Worker[导入 Worker] -->|受限任务接口| Main
    Worker --> Models
    Worker --> Q
    NAS[NAS 原件与历史版本] -->|只读绑定| Worker
    Main -->|归档与编辑| NAS
    Key[宿主机器密钥] -->|仅主服务| Main
    Backup[宿主一次性备份任务] -->|加密完成后复制| Copy[NAS 备份共享]
    DB --> Backup
    NAS --> Backup
    Q --> Backup
```

| 组件 | 职责 | 数据边界 |
| --- | --- | --- |
| `kb-service` | FastAPI 网页/REST、官方 MCP SDK、身份、共享 actions、凭据加密、内部日历调度 | 业务写入入口；独立普通/vault 数据库角色；唯一持有机器密钥的常驻服务 |
| `kb-worker` | 约 60 秒扫描、单任务解析/OCR、模型批处理、版本发布 | 只读原件，经 Worker Token 调主服务；无数据库连接或 vault 密钥 |
| `kb-models` | 固定 BGE-M3 dense + sparse，CPU FP32，查询优先的单队列 | 只接收获准解析文本/查询；无凭据正文 |
| `postgres` | 目录、解析片段、身份、账本、待办、日程、凭据密文与审计 | 权威数据，在服务器块存储 |
| `qdrant` | 文档向量索引 | 可重建派生数据；命中后回查 PostgreSQL |

仍为五个常驻服务。Vue 静态网页随主服务镜像部署；Node 只参与构建和测试。备份、NAS 开机绑定、迁移和恢复均是一次性任务。默认一个 ASGI 应用进程，不未经设计增加常驻执行器或共享密钥缓存。

Compose 名为 `knowledgecenter`，根 `/srv/knowledgecenter`；当前配额合计 4 CPU / 13.5 GiB，逐服务限额、目录和网络统一维护在 [部署](../operations/DEPLOYMENT.md)。最初的 `personal-kb` 路径和 15 GiB 预算未采用。

## 权威记录与权限

NAS 保存原件和不可变版本。PostgreSQL 保存文档目录/解析文本，以及无法从文件或向量还原的账本、待办、人工修订、日程和凭据。Qdrant 不承担金额统计或待办计数；NAS 暂不可用时已发布文本和 SQL 业务仍可用，原件读写暂停。

网页与 MCP 经 `actions.invoke` 调同一业务函数。身份、所有者、客户端范围和审计操作者由服务端决定；列表、直接 ID、附件、关联与幂等重放都重新验证权限。客户端只能缩小资源范围。Worker 使用独立受限接口，外部代理拒绝 `/internal/`。

写入在事务中保存审计和幂等结果，可编辑对象校验 `expected_version`；文章以预期内容哈希防覆盖。账本使用 Decimal / NUMERIC 和字符串金额。各模块契约见 [账本](LEDGER.md)、[待办](TODOS.md)、[凭据](VAULT.md)、[日历](CALENDAR.md) 和 [API](../development/API_CONVENTIONS.md)。

账本事务保存 outbox 事件作为扩展点；当前没有消费这些事件的交易语义索引管线。账本与待办的搜索、完整集汇总直接走 SQL，不能把预留结构写成已运行的后台功能。

## 原件、扫描与发布

NAS 使用单一普通账户 `kb-service`：`knowledge` 根只读，`knowledge/inbox` 与 `knowledge-backup` 可写。凭据只在宿主机，应用只接收挂载；Worker 的只读来自容器绑定，并非独立只读 SMB 账户。挂载类型、身份标记、启动顺序与异常恢复见 [NAS](../operations/NAS.md)。

资料库在 source 下使用服务端分配的目录及 `.kb-source-id`；NAS 挂载另有 `.kb-storage-id`。用户不能提供任意 NAS 路径，隐藏目录、符号链接、受限名称和非白名单格式不扫描。

1. Worker 检查 CIFS/存储身份、资料库标记及资源门槛，遍历白名单文件。每次健康扫描实际计算哈希，并核对读取前后属性；刚修改不足 3 秒或未稳定的来源不计为健康扫描。
2. 变化写入导入队列；只领取在线来源的当前任务，续租并在受限子进程解析。疑似秘密、损坏、加密或超限内容进入明确错误/隔离状态。
3. 以内容摘要、解析器和切分版本形成 revision；主服务按当前绑定调用本地或云端模型，每批最多 4 块文本或 1 幅图片，产生配置对应的 dense/sparse，写入带 revision 的 Qdrant points 并核对数量。
4. 主服务完成原件归档与完整性核对，再事务发布解析片段和活跃 revision。新版本失败不替代旧已发布内容。
5. 只有连续三次完整健康扫描确认缺失才标记自动删除；离线、权限丢失、空挂载或不稳定文件不会累计误删。人工回收站是独立状态，不会被扫描恢复；扫描代次也会拒绝生命周期变化前的旧快照。

文章创建和编辑也走原件、归档与索引流程。编辑读取当前原件，引用读取指定发布版本；两者不能互相覆盖。图文和网络图片限制见 [网页规格](../product/WEB_APP.md#文件上传和预览)。

本人可在网页移入回收站、恢复及确认后彻底删除。原件清理采用已提交意图与可继续处理的流程，不在可回滚 SQL 事务中先做不可撤销删除；历史归档/备份独立保留。权限、版本、Worker 协调与恢复约束见 [资料生命周期](DOCUMENTS.md)。

## 解析与检索

实际适配器在 [parsers.py](../../src/knowledgecenter/parsers.py)，没有引入 Docling 或 FlagEmbedding。

| 格式 | 实现与引用位置 |
| --- | --- |
| TXT / Markdown / HTML | UTF-8/GB18030，HTML 清理活动内容后提取文字；行与字符位置 |
| PDF | PyMuPDF 按页取文本，文本少的页面使用 Tesseract 中英文 OCR；页码 |
| PNG / JPEG / WebP | Tesseract OCR；图片名 |
| DOCX / PPTX | python-docx / python-pptx；段落、表格行、幻灯片 |
| CSV / XLSX | csv / openpyxl，行附表头；工作表与行位置 |

[第二版切分](DOCUMENT_RETRIEVAL.md#切分与重建)优先保留段落、标题路径、表格行与代码结构，长段再按最多 640 字符、相邻约 80 字符重叠拆分。早期索引保留第一版步长 560 的切分规则。这里不做代码 AST 解析。本地模型拒绝超过 2048 token 的输入，不静默截断。原始 PDF 限 1000 页，表格限 100000 行，解析文本限 1000 万字符、20000 块。其他文件与图片限额以对应校验器为准。

BGE-M3 使用固定权重 manifest、Transformers 编码器和 sparse 线性头，1024 维 dense 与 learned sparse；不启用 ColBERT 或 reranker。启动核对 revision 与文件 SHA-256，仅加载本地模型。模型更换建立新 collection 并配对切换，依赖升级若保持同一定义也必须验证实际输出兼容。

[检索范围与候选](DOCUMENT_RETRIEVAL.md#范围与候选)由主服务统一计算。本地 dense 和 sparse 两路融合后先取 80 条，必要时复用查询向量补查到 160 条。SQL 原词命中独立参与排序，只有标题匹配的页面单列导航。重新核对活动修订与权限后，每篇最多 3 段，默认共 8 段，上限 20。可以按固定修订取前后文或继续分页。

模型/索引故障可明确返回 `text-only` 降级；模型 revision 不匹配直接拒绝。默认本地模型仅检索 OCR 文本；管理员可配置云端文字/图文模型，图片、HTML 内嵌图片和 PDF 页面可进入视觉索引，详见 [检索模型与迁移](EMBEDDING.md)。不包含音视频转录。真实资料质量目标集中在 [验收清单](../development/ACCEPTANCE.md)，小型合成结果只证明已覆盖的功能。

## 日历、凭据与恢复

日历聚合待办日期、账本业务日期和日程；主服务每 30 秒运行有界内部调度。执行记录与内部记账同事务，失败暂停，恢复备份后暂停所有自动计划。自动记账不是实际支付，也不是常驻 AI 执行，详见 [CALENDAR](CALENDAR.md)。

凭据使用独立 vault schema/角色、每版本 DEK、库密钥、机器槽与恢复槽。默认按机器文件自动解封；本人网页查看与 MCP 目录授权独立。没有手动口令槽、MCP 明文工具或连接器，详见 [VAULT](VAULT.md)。

小时 SQL 备份与每日全量检查点使用 KCB1 加密，再复制到 NAS。全量任务短暂停止主服务、Worker 和 Qdrant，期间网页不可用；不是“在线读取不断”的快照方案。恢复作废旧会话、客户端授权和 AI 执行代次，并核对原件、账本与向量。当前保留策略和命令见 [备份恢复](../operations/BACKUP_RECOVERY.md)。

## 扩展边界

NAS 原件、备份及数据库职责不变。杭州云节点仅为历史备选，未部署本项目；迁移需要重新确认容量、数据托管位置、密钥与唯一写入口，不把旧资源采样作为当前容量。长期 VM 稳定性、真实资料规模与真机仍在 [TODO](../../TODO.md) 跟踪。

可靠通知、离线写入、通用工作流、凭据代用、交易向量索引和常驻 AI 均需新的具体设计及验收。已实现的日历周期执行不依赖这些扩展。
