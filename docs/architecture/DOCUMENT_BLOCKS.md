# 内容块、双向链接、空间模板与段落修改

[文档工作区](DOCUMENT_WORKSPACE.md) · [产品规划](../product/DOCUMENT_ROADMAP.md) · [用户操作](../product/USER_GUIDE.md#引用和复用已发布内容) · [测试记录](../development/DOCUMENT_BLOCKS_QA.md)

第二阶段让使用者能在一篇指南中引用另一页的时限、从引用回到原段落、按同一模板制作新页面，并逐项审阅助手修改。服务端保留三个独立的标识体系。这个区别决定旧链接应该去哪里，以及何时必须请用户重新核对。

| 用途 | 依据 | 再次打开时的行为 |
| --- | --- | --- |
| 跟随更新的页面或段落 | `document_id` 和可选的 `block_id` | 定位当前发布内容。识别到合并时提示，删除或不确定时明确失效 |
| 某次回答引用的原文 | `source_id`、实际发布事件 `version_id` 或解析修订、原件哈希、位置与引文摘要 | 按当时的版本读回并核验。相同字节重新发布也保留原事件 |
| 全文、原词与向量检索 | `document_id / revision / chunk_id` | 固定本次解析的片段，可看相邻原文。换模型或切分策略不改变页面锚点 |

PostgreSQL 保存版本、块映射、关系和草稿。原件仍由现有存储保存，检索仍使用[现有管线](DOCUMENT_RETRIEVAL.md)。没有新增常驻服务，升级无需重建 Qdrant。

## 内容块如何跟随编辑

[解析与匹配](../../src/knowledgecenter/document_block_content.py)和[读写契约](../../src/knowledgecenter/document_blocks.py)只处理在线可编辑的 HTML、Markdown 和 TXT。其他原件仍能作为页面链接目标，可以使用原有按页、表、行或片段的固定证据。

1. 当前版本的 `kb_read_article` 可用 `with_blocks=true` 取得带 `data-kc-block` 的清洗后 HTML。编辑器在移动时保留标记，拆分保留首段，外部粘贴清除标记。服务器只承认同一文档上一次发布的合法 ID。重复标记优先匹配完整原段，其余分配新 ID。新文档和模板副本不能继承原锚点。
2. 发布时把标记从不可变 HTML 中去掉。服务端重算各块指纹，对比清洗后结构再接收编辑器提示。`document_versions.block_map` 按顺序存储块 ID、类别、指纹、可合并文字长度及合并映射。正文与图片保留在原件。即使字节相同，对调两个有标记的相同段落也能形成不同发布事件。
3. HTML 覆盖标题、段落、列表项、引用内文字、代码、分隔线、图片及表格。整表保留行列分隔，单元格内可单独定位，表里的链接只按实际所在块登记一次。旧 HTML 的裸文本、行内链接、嵌套列表和单元格在编辑视图规整为段落。Markdown 和 TXT 按非空行定位，识别常见标题、列表、表格和代码边界。
4. 无标记编辑依靠唯一指纹。两端锚点之间只有一处同类替换且能唯一判定时延续原 ID。外部扫描的变更仅匹配不歧义的原块。不得用向量相似度、行号或近似字符串把链接指向另一段。只有连续、可编辑、逐段指纹可验证的完整拼接才记录合并别名。恢复历史原件时复用该版映射，创建新的发布事件。
5. 对于旧记录，按文档、已校验的内容哈希和位置确定初始 ID。首次读取不改原件。首次保存先固化旧映射，再登记新版。扫描发现外部换版时，读路径与后续发布共用匹配规则。工作进程回报成功后，主服务核验原件与归档，在同一事务内登记扫描版本。重复解析修订仍须核对新一次发布的原件。模型迁移不生成文章版本。

每篇原件最多 20 MiB、10,000 块、2,000 个站内引用，另受套餐单文件限制。接近 20 MiB 时，编辑传输按 HTML 中不同的合法块属性另计标记开销，最多 10,000 个。私人草稿按实际字节占用空间。发布时移除标记，对打包后的原件再次执行 20 MiB 硬限制。超出结构限制的外部文件保留原件下载和已有阅读路径。查询按零起点 `position` 返回，界面按一开始显示。单块最多返回 4,000 字符，`truncated` 表示显示截断，`text_hash` 始终覆盖完整块。机器单页累计最多 12,000 字符，内置助手另受完整工具结果预算限制。继续读取必须使用返回的 `next_offset` 和同一基线。

## 站内链接与按权限复用

允许的相对地址只有以下三种，标识使用小写 UUID。系统不跟随文档里的任意外部地址建立关系。

```text
/app/knowledge?id=<document_id>
/app/knowledge?id=<document_id>&block=<block_id>
/app/knowledge?id=<document_id>&block=<block_id>&embed=1
```

- 编辑器支持普通页面、指定段落及同步引用。Markdown 使用行内链接，TXT 使用空白分隔的相对地址。代码中的示例不登记为反链。HTML 中的属性仍经过双端清洗。
- `document_links` 只保存已发布来源、原件哈希、起点、终点和同步标志。链接随源文发布在事务内替换。当前哈希与索引不一致时旧关系立即不可见。草稿、模板快照及预览不会产生反链。目标清除后保留源文中的失效链接，防止同名新文档接管。
- `kb_document_links` 分别分页返回 `outgoing` 和 `incoming`。传 `block_id` 可只看一个段落，合并别名归入当前目标。先按所有者、空间授权、会话范围和当前状态过滤，再按权限读取关联正文。仅本次请求复用摘录，每条最多 600 字符，按原件大小分批打开，客户端按游标继续。
- 阅读页的同步引用显示最新可读摘录。不会把引用目标正文写进引用方原件、草稿、检索索引或长期缓存，也不递归展开。链接文字本身属于来源文章，填写时避免把保密内容写进开放检索的标题或标签。
- 本人可看到无权访问、原段落删除或原件离线的提示。无权限的目标不返回其标题或 ID。机器不可见的关联直接省略。仅阅读、隔离、回收站、撤权和跨账户检查同样适用于按 ID 读取、模板预览和提案回放。

## 空间模板

[模板业务层](../../src/knowledgecenter/document_templates.py)把已发布的正文和内嵌图片保存为独立快照。模板跟随空间授权，删除或修改原页面不会改写已经保存的模板。全部版本计入文档空间。归档使当前版本不能使用，历史仅供本人核对。恢复归档需再校验版本与原归档状态。

`{{负责人}}` 是必填文本变量。变量名最长 32 字符，每个模板最多 20 个不同变量、500 处引用，每项值最多 300 字符且限单行。变量大小写敏感，保留名、被格式拆开的变量、HTML 属性及 Markdown 地址里的变量会被拒绝。HTML 按文本节点填充再清洗，Markdown 转义控制字符，纯文本禁止通过填值改变站内链接。变量没有表达式、脚本或二次求值。

| 本人操作 | 契约与结果 |
| --- | --- |
| `kb_save_template` | 传 `document_id / expected_hash / expected_version / name`。追加新版本再传 `template_id / template_version`。仅限同一空间，单版本含名称与图片上限 4 MiB |
| `kb_list_templates` | 传 `library_id`，可选 `archived` 筛选。指定 `template_id` 查看版本列表 |
| `kb_preview_template` | 传 `template_id / template_version / values`，返回最多 12,000 字符的纯文本预览和截断标记 |
| `kb_use_template` | 在预览参数上提供新标题和可选的 `parent_id / search_enabled`。只创建独立私人草稿，默认仅阅读，需另行发布 |
| `kb_archive_template` | 用模板 ID、版本、`expected_archived` 和 `archived` 确认归档或恢复 |
| `kb_template_pages` | 按模板 ID 汇总同空间已发布且可用的页面，可用 `field / value` 精确筛选。汇总保存创建时的字段值，不反向猜测用户改写后的正文 |

`template_uses` 关联模板版本、初始字段和草稿。丢弃草稿或转到其他空间时移除关联。仅本人可看汇总。向机器展示模板还要求原页面仍属于同一授权空间、可供 AI 读取且哈希匹配，预览时再核对实际正文。机器不能列历史、归档、复制草稿或读取实例字段。

## 选段问答与修改

[段落提案](../../src/knowledgecenter/document_paragraphs.py)复用[成果与来源](ASSISTANT_RESULTS.md)。下列写操作沿用会话、同源、CSRF 和 `Idempotency-Key`，REST 预览使用 `POST /api/v1/query/{name}`，避免把问题、变量或查询词放入 URL。

1. 客户端读取 `kb_read_blocks`，按当前文档选择 1–20 个不同的块。请求 `POST /api/v1/assistant/paragraph-runs`，传 `connection_id`、`instruction`、`document_id`、`block_ids`、`expected_hash`、`expected_version`、`ask_only`。后两项基线取自块查询返回的 `content_hash` 和 `lifecycle_version`。相同请求键重试复用原会话和轮次，变更参数则冲突。
2. 服务端检查可见性和版本，创建独立会话。工具授权在路由、实际调用与持久化来源三处收窄。只问选段仅允许 `kb_read_blocks`，修改模式额外允许 `assistant_propose_paragraphs`。选段入口不读草稿、长期记忆、其他段落、外部 MCP 或网页。所选连接会收到用户的要求、必要的文档元数据和所选文字。可在 `GET /api/v1/assistant/runs/{id}` 查看结果。
3. 助手必须先在本轮实际读过每个目标块。服务端取真实来源 ID、文本和位置，校验哈希、发布事件、生命周期版本及 `block_id / text_hash`。不接受模型自行提交的原文或未读的证据。固定证据按原件摘要和位置回读，旧证据缺少发布事件时保留原修订或哈希，不用最近一次相同哈希猜测发布事件。
4. 每项提案给出 `block_id / text_hash / replacement` 和可选的 `reason`。仅 `editable=true` 的普通单行文字支持替换。新文字最多 4,000 字符，不执行模型提供的 HTML 或 Markdown 结构。富文本保留未改动文字的行内样式，新增文字沿用相邻样式。图片、表格、代码、带链接及复杂排版的块可定位，有可读文字时可提问，复杂格式需本人编辑。模型不得用此操作改标题、元数据、权限或发布状态。
5. 本人可用 `kb_paragraph_inbox` 查待审建议。`GET /api/v1/assistant/artifacts/{id}` 显示实际原文、建议、理由、来源与冲突。提交 `POST /api/v1/assistant/artifacts/{id}/decision`，传成果自身的 `expected_version / fingerprint`、`operation=paragraphs`、原 `library_id`、零起点的 `selected` 数组和 `confirmed=true`。拒绝时用 `operation=reject` 并省略选择与目标。未选项不会写入草稿。
6. 采纳时锁定原空间、账户及成果，重新核对授权、基线和每段原文。成功返回 `receipt.draft_id`。并发采纳或网络重试只产生一份私人草稿。原有草稿保持独立。纯文本的 `article_drafts.block_plan` 让本人继续修改后仍可匹配已采纳的段落。草稿同步与最终发布继续校验[版本与冲突](DOCUMENT_EDITING.md)。

同一版本中每段最多提议一次。每份成果编码后不超过 256,000 字节，有效期 7 天，超过时限、撤权、失效或原文变化均不能采纳。本人可拒绝清理。助手只对实际开放提案工具的请求增加编辑提示，不挤占其他会话的工具预算。

## 外部 MCP

默认客户端示例保持最小范围。可另行创建短期客户端，在同一空间授予以下权限。若客户端配置了 `enabled_tools`，还需在该客户端显式加入希望使用的工具。服务端再次核对实际资源权限，不能靠猜测名称绕过。

| 授权交集 | 额外可发现工具 |
| --- | --- |
| `kb:read` | 沿用五个知识只读工具 |
| 再授予 `kb:structure` | `kb_read_blocks`、`kb_document_links`、`kb_list_templates`、`kb_preview_template` |
| 再授予 `kb:propose` | `kb_propose_paragraphs`。只登记待审提案 |

典型调用先用 `kb_search` 定位文档，再以 `kb_read_blocks({document_id})` 读取当前块。下面的伪代码使用返回值，不从检索片段推导 ID。

```python
block = next(item for item in page["items"] if item["editable"])
proposal = {
    "document_id": page["document_id"],
    "expected_hash": page["content_hash"],
    "expected_version": page["lifecycle_version"],
    "changes": [{
        "block_id": block["block_id"],
        "text_hash": block["text_hash"],
        "replacement": "请在收到申请后的七个自然日内确认。",
        "reason": "写清日期口径，交负责人核对。",
    }],
    "idempotency_key": request_key,
}
```

外部客户端没有内置助手的轮次和对话来源。服务端独立读取并校验当前原文，将客户端身份绑定到 `paragraphs` 成果。本人打开或采纳时重新校验提交方的有效期、撤销状态和空间范围。MCP 不可查看本人建议箱、代为确认、读写私有草稿或发布原文。

## 升级与恢复

- [迁移 0029](../../migrations/versions/0029_document_blocks.py)从 `0028` 相邻升级。为旧版和草稿加可空 JSONB 字段，新增 `document_links / page_templates / template_uses`。`assistant_artifacts.target_document_id` 在目标彻底清除时级联清理段落成果。仅段落类允许 `run_id` 为空。
- 按[升级手册](../operations/DEPLOYMENT.md)验证完整检查点并停写。升级不扫描整座 NAS，不改旧文件、旧草稿或向量。旧文章即时可读块，已有正文内的链接在该文下一次发布或归档登记时建立反链。外部换版的旧关系由哈希隔离，新关系在成功归档后可见。异常存储不触发删除。
- 有块映射、草稿计划、关系、模板、实例或段落成果时禁止直接降级。需要回退时核对升级前的完整检查点。数据库与原件一起恢复，旧客户端授权撤销，未处理提案过期并清理正文，已保存私人草稿仍需本人重新核对。详见[复现实验](../../tools/qa/blocks/README.md)。
