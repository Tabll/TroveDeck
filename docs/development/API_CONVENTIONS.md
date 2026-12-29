# 数据、业务 API 与 MCP 约定

本文对照当前实现。字段以 [动作注册表](../../src/knowledgecenter/actions.py)、各模块 Pydantic 输入类型和 [迁移](../../migrations) 为准。应用显式关闭 `/docs`、`/redoc`、`/openapi.json`，不能依赖这些地址获取契约。

## 入口与身份

助手的本人记忆、摘要与管理员策略 REST 契约见 [ASSISTANT_MEMORY](../architecture/ASSISTANT_MEMORY.md#用量与接口)。新写入口需要 CSRF、幂等键和适用的版本/代次，清空及批量审批/删除需要显式确认。它们不加入默认 MCP 工具目录；模型不能自行确认或删除长期记忆。SSE `context` 与 `memory` 只补充状态，不替代现有业务审批事件。

| 入口 | 约定 |
| --- | --- |
| `/app/`、`/app/assets/` | Vue 网页及构建资源；只有网页路径进行 SPA 回退 |
| `/api/v1/` | 网页会话 Cookie；写入校验 CSRF、Origin 与业务权限 |
| `/mcp` | 官方 MCP SDK 的 Streamable HTTP，每个客户端使用独立 Bearer Token |
| `/internal/` | Worker 专用身份；反向代理拒绝外部访问 |
| `/healthz` | 进程存活与版本 |
| `/healthz/backup` | 生产备份监测缓存正常返回 `200` 和 `ok`，有告警、无监测或超过 150 秒未检查返回 `503` 和 `unavailable`。响应只有 `status`，不影响进程存活与就绪 |
| `/api/v1/storage/backup/health` | 仅管理员网页会话可读取当前目标的成功时间、心跳、告警码、近期完整包间隔和轮换汇总。与 `GET /api/v1/storage` 的 `backup.health` 同口径 |
| `/readyz` | 数据库可连接；不代表 NAS、模型或全链路验收通过 |

生产环境的管理员 `GET /api/v1/auth/me` 额外返回 `backup_alert` 布尔值，其他用户不返回该字段。管理员备份健康响应中的 `retention.upgrade_review` 表示已启用 NAS 清理的旧名单仍需在宿主预演并确认切换。旧运行记录缺少这个标记时按待复核展示。`server_protected` 和 `nas_protected` 是各处实际受保护的完整包数，同一文件只计一次。备份清理和升级保护不提供网页写接口或 MCP 工具。详见[备份告警](../operations/BACKUP_RECOVERY.md#中断告警)。

管理端备份健康的 `rollback` 仅返回应用材料轮换的时间和状态（`running`、`review`、`success`）。成功时还返回 `upgrades`、`archives_removed` 和 `tags_removed`。失败或没有可信记录时为 `null`，异常用 `rollback_failed` 告警。未启用时允许没有该字段。响应不含主机路径、标签、镜像 ID、摘要或恢复材料。

同一管理员响应可选 `special`。`running` 和 `review` 只给出 `status` 和 `at`。`success` 还包含 `models`（已验证的回退镜像数，0 或 1）、`model_tags` 和 `migration_tags`（本次移除标签数）、`migrations`（本次清理组数）、`observing`、`awaiting`、`approved`（观察中、待验收、已批准待清理组数）。失败、报告不可信或未启用时为 `null`。`special_failed` 和 `special_acceptance_required` 分别表示专项异常和等待隔离恢复验收。公开探针仍只给整体健康状态。客户端、MCP 均无回执签发、镜像管理或删除权限。

身份、拥有者与允许范围由服务端决定，再与请求过滤条件取交集。库、账本、清单及凭据引用分别授权；按 ID、关联、下载、统计和工具发现都检查范围。客户端传入的身份字段不能决定审计操作者。

网页登录、退出、当前用户、密码变更分别由 `/api/v1/auth/login`、`logout`、`me`、`password` 提供；公开注册配置为 `GET /api/v1/auth/registration`，注册为 `POST /api/v1/auth/register`，需要同源检查和幂等键，密码至少12位，新账户只能是免费普通用户。没有找回密码自助入口。修改密码撤销该用户所有网页会话，MCP Token 需另行撤销。客户端管理入口 `/api/v1/clients` 只允许网页登录；明文 Token 只返回一次，数据库仅保存摘要。

会员本人读取 `/api/v1/membership` 与 `/membership/usage`；人类管理员使用 `/api/v1/admin/membership` 管理套餐、账户、注册设置、空间校准和用量核对。写入先检查身份，再检查 CSRF、版本与幂等重放；停用账户撤销会话和客户端令牌。后台不向 MCP/助手开放。配额口径、周期和未知用量处理见 [会员契约](../architecture/MEMBERSHIP.md)。

注册提交后自动准备保险库，失败可按原幂等键重试，成功登录也会补齐缺失初始化。登录响应新增 `vault_recovery_pending`。`secrets_status.recovery` 返回 `pending/saved/external` 与交付 ID、时间，不含秘密。`POST /api/v1/vault/recovery/download` 接收 `delivery_id/current_password`，本人会话+CSRF+密码复核后返回 no-store JSON 附件；`POST /api/v1/vault/recovery/confirm` 接收 `delivery_id/saved:true`，只能确认当前会话已下载的材料。两者使用固定交付 ID 保证重试不生成新密钥，不走会缓存结果的通用写操作。确认后清除交付密文，重复确认返回 saved；管理员不能替别人下载，MCP/助手不能调用。

## 数据和调用

| 类型 | 规则 |
| --- | --- |
| 金额/比例 | NUMERIC / Decimal，API 十进制字符串；币种明确，不用 JavaScript 浮点重新记账 |
| 时间 | API 时间戳使用带时区的 ISO 8601；网页显示 `YYYY-MM-DD HH:mm:ss`。业务日期和 due_date 保持 `YYYY-MM-DD` |
| 版本 | 文档不可变 revision；可编辑记录按动作要求提交 expected_version |
| 幂等 | 写动作使用操作者范围内幂等键；同键同请求返回原结果，同键不同请求拒绝 |
| 查询 | 类型化白名单、参数化 SQL、受限分页；不提供自由 SQL、任意路径或 URL 执行 |
| 审计 | 记录服务端身份、动作、对象和脱敏结果；不全量记录秘密请求体 |
| 关联 | 保存对象引用，展开时再次检查目标权限；不复制凭据正文 |

查询使用 `GET /api/v1/query/{action}?params=<JSON>`；写入使用 `POST /api/v1/commands/{action}`，JSON body、`Idempotency-Key` 和网页 `X-CSRF-Token`。工资和日程复杂预览使用 `POST /api/v1/query/{action}` 的 JSON body，校验 Origin/CSRF，只接受只读 action，不需要幂等键；避免把完整工资配置放进 URL。三个入口调用同一业务 action。MCP 写工具在参数中携带 `idempotency_key`，服务端同样执行权限、事务和版本检查。

错误含 `error.code/message`；业务附加字段（例如 current_version）合并在 error 内，校验错误使用 error.fields，并非统一的嵌套 details 对象。业务 Problem 和内部错误有请求标识，但不能假定所有校验/完整性错误都有 request_id。常见状态为 401 未登录/失效、403 范围不足、409 版本/幂等冲突、422 字段错误。版本冲突返回当前版本，**不返回逐字段自动合并结果**。结果未知先读回，不换新幂等键盲目重放。

账本等写入会记录 outbox；当前没有消费 outbox 的账本/待办语义索引器。精确查询和汇总始终以 PostgreSQL 为准。

知识库批量移入、恢复和彻底删除使用 `kb_trash_documents`、`kb_restore_documents`、`kb_purge_documents`，仅网页会话开放，不增加 MCP 工具。单批 1–100 个唯一 ID，每项带状态版本与内容摘要；事务/幂等以整批为单位，永久删除必须 `confirmed=true`。具体输入、锁顺序及提交后清理边界见 [资料生命周期](../architecture/DOCUMENTS.md#回收站与权限)。

## 错误诊断

- `GET /api/v1/auth/me` 的 `error_reporting` 布尔值控制登录后的网页监听。启用时，`POST /api/v1/diagnostics/web-error` 需要同源会话、CSRF 令牌、UUIDv4 格式的 `Idempotency-Key` 和最多 1 KiB 的 JSON。关闭时返回 404。
- `source` 只接受 `vue`、`window` 或 `unhandledrejection`，`kind` 只接受[预设异常类型](../../src/knowledgecenter/error_reporting.py)。可附 `asset`、`line`、`column`，只转发当前构建中存在的 JS 文件位置。浏览器缺列号时保留可信脚本和行号。没有可用位置的 `window` 事件可带 `script_context`，仅允许 `same_origin`、`external`、`extension` 或 `unknown`。对应分组为 `window/<类别>`。提交的文件未找到时归入 `window/unmatched_asset`，文件名不外发。未提供分类的旧客户端继续可用。每个账号每分钟最多 10 次，进程内按账号与幂等键去重 60 秒。204 仅表示本地处理完成，上游收件需另行核对。
- Worker 通过内部 Bearer 认证调用 `POST /internal/v1/worker-error`，只传 `phase`（`import`、`renew` 或 `loop`）、预设 `kind` 与行号 `line`。`kind` 区分连接、读取、写入和连接池超时等固定类型，旧版 `HTTPError` 仍可用。同一组合在进程内去重 60 秒。两种诊断请求都不写业务表，也不提供 MCP 工具。
- 主服务生命周期错误按 `startup`、`serving` 或 `shutdown` 分组，保留原异常，异常组不展开消息、参数或子异常内容。
- 查找已上报的 HTTP 5xx 时，将响应中的 `request_id` 去掉连字符即可得到事件 ID。配置和验证见[错误上报](../operations/DEPLOYMENT.md#错误上报)。

## 个人资料

`GET /api/v1/auth/me` 返回登录用户的 `user_id`、`username`、`display_name`、`avatar_icon`、`avatar_color`、`profile_version`，以及原有时区、管理员标记和存储模式。空显示名称由界面回退为用户名。

`POST /api/v1/commands/profile_update` 仅本人网页会话可用，需要 CSRF、同源检查、Idempotency-Key 及 `expected_version`，提交四个可编辑字段。用户 ID 由会话确定；额外字段（例如 user_id/is_admin）拒绝，不能经客户端 Token/MCP 修改。读取并锁定本人 users 行，版本不符为 409；用户名使用现有区分大小写的唯一约束，同时重命名也只能有一个成功。

用户名 1–80 字符，仅字母、数字和 `. _ -`（包含中文）；显示名称至多 80 字符、允许留空、不接受控制/不可见字符。图标与配色使用服务端枚举，不能提交图片 URL、SVG 或 CSS。保存前后身份不变，不修改密码、会话、客户端范围和其他用户。审计仅记录发生变化的字段名。没有变化的保存不增加版本或审计；幂等重试返回原结果。

schema 0009 为 users 增加四列，默认空显示名称、人物图标、松绿和版本 1；已有账户原位保留。时区继续使用独立 preferences 接口，不与个人资料编辑互相覆盖。恢复导出包含这些列。

## MCP 目录

当前可注册 **31 项**工具，实际发现结果再按客户端权限和资源交集过滤。

| 范围 | 工具 | 默认客户端示例 |
| --- | --- | --- |
| 知识查询（5） | kb_list_libraries、kb_search、kb_read_document、kb_read_chunk、kb_status | 开启 |
| 知识结构（4） | kb_read_blocks、kb_document_links、kb_list_templates、kb_preview_template | 另行授予 kb:read 和 kb:structure |
| 段落提案（1） | kb_propose_paragraphs | 还需 kb:propose，不能采纳或发布 |
| 账本查询（5） | finance_list_books、finance_list_accounts、finance_list_transactions、finance_summarize、finance_get_transaction | 开启 |
| 账本写入（4） | finance_prepare_entry、finance_create_entry、finance_commit_draft、finance_reverse_entry | 另行授权 |
| 待办查询（4） | todo_list_lists、todo_list_items、todo_get_item、todo_summary | 开启 |
| 待办记录（4） | todo_create_item、todo_update_item、todo_set_status、todo_add_note | 开启，限制清单 |
| 待办执行（2） | todo_claim_item、todo_report_progress | 另行 todo:execute |
| 凭据目录（2） | secrets_find_entries、secrets_get_metadata | 另行 secrets:metadata:read |

[客户端模板](../../config/mcp/codex.example.toml) 仅开启其中 18 项。`enabled_tools` 是客户端显示限制，服务端 scope 才是访问边界；猜测隐藏名称也不能调用网页专用动作。工具结果使用 MCP 内容及结构化结果，失败设置错误状态，不能用成功包装权限失败。

知识命中返回资料库、文档版本、片段、位置、正文和索引时间；top_k 默认 8、最多 20。账本汇总使用完整 SQL 匹配集。待办输入按动作使用 `item_id`，返回对象主键为 `id`，并含 version/status/updated_at；领取和进度另返回运行信息。不要从 Top-K 推算全部金额或事项数量。

## 文档检索和固定证据

Web、iOS 和 Android 用 `POST /api/v1/query/kb_search` 及带查询词的 `POST /api/v1/query/kb_list_documents`，JSON 请求体直接放查询参数，沿用会话与 CSRF 校验。保留旧版 GET。MCP 用 `kb:read` 授权调用同一个 `kb_search`，只有此权限时保持五个知识只读工具，标题浏览接口未开放给 MCP。

- `query` 去首尾空白后 1–1000 字符。`library_ids` 省略或为 `null` 表示本人获准范围，空数组表示不选任何库，最多指定 100 个。`intent` 默认 `search`，传 `exact` 只做字面匹配。`filters` 支持 `labels`、`formats`、`ancestor_id` 和带时区的 `updated_since`。契约与示例见[检索设计](../architecture/DOCUMENT_RETRIEVAL.md#接口与定位)。
- 返回 `items` 和独立的 `title_matches`。后者不携带正文引用。旧客户端忽略新增字段即可。综合搜索是 Top-K，未承诺分页全量。人用 `kb_list_documents` 按标题找文档时传单数 `library_id`、`query` 最多 300 字符、`sort=title`、`limit`、`offset` 及同一组 `filters`，返回 `items / total`。
- `kb_read_chunk` 提交 `document_id / revision / chunk_id` 和 `neighbors`（默认 0，最大 2）。兼容旧客户端省略文档 ID，提供时三者必须一致。`kb_read_document` 用同一 `revision` 和 `next_cursor` 继续。若缺少或无权访问片段则停止，不能自动打开当前版。

## 块、链接、模板与段落审批

- `POST /api/v1/query/{name}` 使用 JSON 请求体提交 `kb_read_blocks`、`kb_document_links`、`kb_list_templates`、`kb_preview_template`。`kb_template_pages` 和 `kb_paragraph_inbox` 仅限本人。分页读取段落需沿用 `expected_hash / expected_version` 和服务返回的 `next_offset`。
- 空间模板的 `kb_save_template`、`kb_archive_template` 与 `kb_use_template` 走本人命令入口。使用模板创建新的私人草稿。HTML 阅读可用 `kb_read_article(with_blocks=true)`，仅本人当前版有编辑标记。
- `POST /api/v1/assistant/paragraph-runs` 启动选段问答或逐段提案。本人通过 `POST /api/v1/assistant/artifacts/{id}/decision` 提交 `operation=paragraphs`、选择项和确认，或用 `reject` 拒绝。MCP 仅能用 `kb_propose_paragraphs` 和 `idempotency_key` 提议。参数、上限、冲突处理和授权交集见[完整契约](../architecture/DOCUMENT_BLOCKS.md)。

## 网页专用功能与文件端点

- 上传：`POST /api/v1/libraries/{library_id}/upload`；原件：`GET /api/v1/documents/{document_id}/original`。
- 文章：`kb_create_article`、`kb_update_article`、`kb_read_article` 通过同一 action 路由供网页使用；图片经 `POST /api/v1/libraries/{library_id}/article-images` 清理和归档。
- 草稿：`article_list_drafts`、`article_read_draft`、`article_save_draft`、`article_discard_draft`、`kb_publish_draft` 仅本人网页使用；读取/写入携带 `account_id`，写入另有 UUID `draft_id`、`expected_version` 和幂等键，丢弃另传 `library_id`。保存返回元数据、不回传正文；首次版本为0，正文由显式读取返回。草稿保存不要求 NAS 在线、不调用模型；发布另检查原件基线和存储围栏。
- 原件历史：`kb_list_source_versions`、`kb_read_source_version`、`kb_compare_source_versions`、`kb_restore_source_version` 仅本人网页使用。版本键为目录 UUID、`parsed:<revision>` 或只读 `current`；比较传 `before`、`after`。恢复必须 `confirmed=true`、`expected_hash`、`expected_version`，形成新版本。下载原件增加 `?source_version=<版本键>`；旧 `revision` 参数继续用于检索引用，两个参数不可同时传。限制见 [编辑契约](../architecture/DOCUMENT_EDITING.md)。
- 回收站：网页专用 `kb_list_trash`、`kb_read_trashed_document`、`kb_trash_document`、`kb_restore_document`、`kb_purge_document`；写入必须同时提交 lifecycle_version 对应的 expected_version、expected_hash 和幂等键，彻底删除另需 confirmed=true。返回 purging 表示已接受清理，不能当作原件/索引均已清除；详见 [资料生命周期](../architecture/DOCUMENTS.md)。
- 统计总览：`finance_statistics` 仅本人网页可读，按账本/币种及 1–366 天范围查询完整分录，返回收支、等长上期、日/月趋势、期末账户、分类/商家及有效已确认工资。金额为字符串，不接受 limit/offset；GET/POST 都在独立可重复读事务汇总，详见 [统计口径](../architecture/LEDGER.md#统计总览)。
- 账本文件：`/api/v1/finance/import/read`、`/api/v1/finance/export`；仍检查拥有者、资源范围和限额。
- 日历：`calendar_save_schedule`、`calendar_preview`、`calendar_list_schedules`、`calendar_get_schedule`、`calendar_set_state`、`calendar_change_run`、`calendar_events` 当前仅网页可调用；`calendar_change_run` 仅支持失败重试/跳过，工资冲销使用独立工资动作。
- 工资：`finance_preview_salary`、`finance_save_salary`、`finance_confirm_salary`、`finance_get_salary`、`finance_list_salaries`、`finance_change_salary`、`finance_contributions` 仅网页登录的本人可用。保存/确认/变更使用版本和幂等键；确认原子提交本期核对内容。账户创建的可选 `benefit_kind` 为 provident/pension/medical，详见 [工资契约](../architecture/PAYROLL.md)。
- 凭据查看/创建/修改/删除/暂停均为本人网页操作；MCP 没有明文读取、写入或受控代用接口。

前端不直连数据库、Qdrant 或 NAS。业务响应 no-store，列表不预取凭据；原始 HTML 不在应用同源执行。文档草稿支持独立的本机缓冲与重连同步，其他模块没有通用离线写队列；可见首页/待办定时刷新、重新聚焦立即读取，旧结果和未提交状态明确显示。

模块详情：[整体](../architecture/OVERVIEW.md) · [账本](../architecture/LEDGER.md) · [待办](../architecture/TODOS.md) · [凭据](../architecture/VAULT.md) · [日历](../architecture/CALENDAR.md) · [工资](../architecture/PAYROLL.md) · [网页](../product/WEB_APP.md)。

## 内置助手 REST / SSE

`/api/v1/assistant` 使用同源网页登录会话与写入 CSRF；不接受共享管理 Token。业务调用复用 `actions.invoke`，服务端以 `assistant:<run_id>` 记录操作者，工具白名单和审批门禁见 [助手设计](../architecture/ASSISTANT.md)。

- `GET /connections` 返回已启用的模型及本人/系统共享 MCP 元数据；`?personal=true` 返回本人 MCP（含停用），`?admin=true` 仅管理员。`POST /connections`、`PUT /connections/{id}`、`POST /connections/{id}/discover` 允许本人管理私有 MCP；模型、共享连接及内网地址策略仅管理员。保存需 `Idempotency-Key`，修改/发现需 `expected_version`；共享配置每次保存需 `confirm_shared=true`。密钥不回传；配置保存的幂等摘要使用机器密钥 HMAC。
- `POST /conversations` 用客户端 UUID 防重复；列表按本人、归档状态分页。`GET /conversations/{id}` 返回最近 30 轮及用量，以 `before` 继续读取；`PUT` 按版本重命名或归档，活动执行期间不能归档。
- `POST /runs` 需要幂等键、conversation_id、connection_id、prompt，及 reasoning/modules/external_ids；可传 `source_scope={mode,library_ids,document_ids}`，由服务端独立收窄权限和上下文。`probe=true` 仅管理员、工具范围必须为空；可测试停用模型。`GET /runs/{id}` 读取本人快照；`POST /runs/{id}/stop` 停止；`POST /approvals/{id}` 提交 allow 和原 fingerprint，不允许替换参数。
- `GET /runs/{id}/events?after=N` 是 SSE，只续读持久化事件，不启动模型/工具；支持 `Last-Event-ID`，每个事件 `id` 与 JSON seq 一致，kind 包含 delta、tool、tool_progress、status、usage、notice、sources、artifact。终止或待审批后结束流，审批响应再续读；心跳 10 秒，代理禁用缓冲。每轮轮询复验会话，撤销/过期后结束。
- `GET /usage` 返回本人逐次记录与已知合计/未知条数，可用 since/until/connection_id；`admin=true` 可聚合全站并按 owner_id 筛选，不提供他人正文。用量口径、供应商差异及空值见设计文档。
- `POST /image-estimate` 接受 `connection_id`、本人 `image_ids`，只读返回图片预算、尺寸及策略；不含文字、历史和最大输出。上传继续使用 `PUT /images/{id}`，按本人附件额度及规范化后字节串行检查；`GET /attachments` 返回本人占用、额度、过期实物字节及有限草稿列表。`DELETE /images/{id}` 仅可移除本人未发送草稿。
- `GET /connections/{id}/capabilities` 仅管理员，返回版本绑定的近期报告及本人活动测试。创建能力测试使用 `POST /runs` 的 `probe=true`、`capability_checks` 与 `expected_connection_version`；禁止携带业务工具、记忆、历史和用户图片。SSE 增加 `capability` 事件。最多六次合成模型调用，同样预占/结算，报告不保存回答正文。
- `GET /operations?days=7&connection_id=...` 仅管理员，返回元数据聚合；`days` 为1至90。`PUT /operations/policy` 需要幂等键与版本，设置并发、排队上限、每用户分钟频率及排队期限。限流/队列满返回429，尚未调用模型。详情见 [资源与运行契约](../architecture/ASSISTANT_FOUNDATION.md)。

来源与成果接口见 [ASSISTANT_RESULTS](../architecture/ASSISTANT_RESULTS.md#接口与实现)。`GET /sources/{id}`、`GET /conversations/{id}/artifacts` 与 `GET /artifacts/{id}` 仅限本人；`POST /artifacts/{id}/decision` 绑定成果版本、内容指纹、目标及所选条目，需 CSRF/幂等键，采纳需 confirmed。模型仅能调用内部提案工具，不能调用确认接口；私人草稿仍不进入模型/MCP。重复确认按持久回执返回，不能修改目标后冒充同次确认。

没有提供以客户端文字声称审批、在 SSE GET 中执行写入、从外部工具 annotations 推断免审批等通道。停止/重启不会自动重放任何工具，结果未知必须人工核对。
