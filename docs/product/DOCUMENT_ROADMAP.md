# 文档工作区规划

目标是让本人、小团队和获准 AI 找到同一段可核验的原文，知道它是否仍有效，并能从原文发起讨论、提出修改或创建待办。保留自托管、私人草稿、显式发布、不可变原件和独立检索策略。本文说明产品方向，实施细节见[检索与证据设计](../architecture/DOCUMENT_RETRIEVAL.md)，当前基线见 [CONTEXT](../development/CONTEXT.md)，未完成项只在 [TODO](../../TODO.md) 跟踪。

## 四个阶段

| 阶段 | 用户应能完成的任务 | 交付条件 |
| --- | --- | --- |
| 一 · 搜索与证据 | 先选资料范围，找到正文、表格行或代码，点击核对对应版本与相邻内容，知道结果是否过时 | Web、iOS、Android、MCP 与助手按相同权限找回同一证据。模型离线、重建、撤权与历史版本可验证 |
| 二 · 写作与复用 | 通过 `/` 插入提示、折叠、代码、表格、行动或决策。用 `[[` 选择页面和段落，查看反链，按模板汇总。选段提问和核对 AI 修订 | 内链追踪逻辑块，引用固定原版，删除或歧义时不误跳。局部采纳不丢图文。导入预检、导出清单说明不能还原的部分 |
| 三 · 协作与治理 | 邀请成员后讨论选区、提及、关注、解决、复审、归档。明确负责人、生效日与替代关系 | 先做空间授权和页面限制，再开放共享内容和通知。更改权限后链接、目录、摘要、缓存及工具复用同步收窄 |
| 四 · 高级能力 | 评估小批量跨编码器重排、视觉与关系扩展。评估独立的实时共享工作稿 | 有相同预算和负载下的收益证据，再决定启用。实时稿不改变私人草稿和发布快照的语义 |

对照对象为 Confluence Cloud 与 Rovo，未覆盖 Data Center、第三方插件或特定租户。对照表中的 P0 对应第一阶段，P1 分布在第二、三阶段，P2 按第四阶段证据取舍。

**竞争判断。** Atlassian 已公开描述 Rovo 用 BM25、近邻检索和多阶段排序来搜索，并在组织答案时对段落再排序。Confluence 可按用户权限提供自然语言回答与来源。TroveDeck 更值得投入的是本地运行、原件可迁移、授权范围可解释、历史证据可复核、AI 提案可以小范围采纳。两边缺少相同语料和相同条件下的实测，不能宣称哪一方召回率更高。[Rovo 搜索原理](https://www.atlassian.com/blog/rovo/unraveling-rovo-search) · [Confluence 问答](https://support.atlassian.com/confluence-cloud/docs/search-for-answers-using-atlassian-intelligence/) · [项目检索模型](../architecture/EMBEDDING.md)

## 第一阶段落点

当前代码先完成服务端范围筛选、原词与向量检索、标题独立导航、结构化切分、版本状态、固定片段和相邻原文。Web、iOS、Android、内置助手和标准 MCP 共用授权与证据规则。见[技术方案](../architecture/DOCUMENT_RETRIEVAL.md)、[操作说明](USER_GUIDE.md#查文档与核对原文)与[验证报告](../development/DOCUMENT_RETRIEVAL_QA.md)。

已建立索引的实例保留现有切分，选择同一模型重建后才会使用新结构。

## 第二阶段落点

当前可以在已发布的文章里定位和复制内容块，跨页查看反链、插入同步引用，使用版本化模板和变量创建私人草稿，按初始属性查询发布页面。Web、iOS、Android 支持选段问答，逐项采纳内置助手和获准 MCP 客户端的文字修改。在人工发布前，既有原文与其他草稿保持独立。规则和实现见[技术方案](../architecture/DOCUMENT_BLOCKS.md)、[使用指南](USER_GUIDE.md#引用和复用已发布内容)和[验证记录](../development/DOCUMENT_BLOCKS_QA.md)。

下表及最后的售后场景保留调研时的起点和目标。下列目标中涉及的团队权限、讨论和审批仍属后续阶段。现状见 [CONTEXT](../development/CONTEXT.md)，未完成项见 [TODO](../../TODO.md)。

## 能力对照

下表基于 2026-12-27 的 `8f112fb`，描述第一阶段开始前的差距。“已有”指源码中找到对应入口，“部分”指仍缺少一段重要流程，“缺口”指在本次检查的主路径中未见完整实现。优先级以自托管个人及小团队为假设。P0 先修证据可靠性和高频入口，P1 完成可复用页面与小团队协作，P2 由使用情况决定。

| 能力 | Confluence Cloud 参考 | TroveDeck 调研基线 | 建议 |
| --- | --- | --- | --- |
| 空间与树 | [文件夹](https://support.atlassian.com/confluence-cloud/docs/use-folders-to-organize-your-work/)、[移动、复制与孤立页](https://support.atlassian.com/confluence-cloud/docs/move-copy-and-hide-pages/) | 部分 · 空间概览、父子树、面包屑、标签、收藏、换上级，树按标题排序 | P1 同级手动排序、复制子树、固定入口和孤立页。跨空间移动需先做权限与原件迁移预检 |
| 页面与实时文档 | [页面有发布历史](https://support.atlassian.com/confluence-cloud/docs/create-edit-and-publish-a-page)，[Live Docs 即时共享](https://support.atlassian.com/confluence-cloud/docs/create-and-collaborate-in-real-time-with-live-docs/) | 已有私人草稿、断网缓冲、版本比较、确认恢复。无共享实时态 | 保留正式页。P1 异步评审，P2 独立的实时协作稿 |
| 编辑器 | [斜杠命令、代码、折叠、日期、决策、行动项](https://support.atlassian.com/confluence-cloud/docs/insert-elements-into-a-page/) | 部分 · Tiptap 图文、表格、粘贴归档，另有 Markdown 和纯文本编辑 | P1 统一插入菜单、键盘操作、提示框、折叠、代码语言、任务及决策块 |
| 模板与台账 | [变量、占位符、标签](https://support.atlassian.com/confluence-cloud/docs/create-a-template/)及[内容属性汇总](https://support.atlassian.com/confluence-cloud/docs/insert-the-page-properties-report-macro/) | 部分 · 空白、会议、项目、笔记为前端初始内容 | P1 空间级版本化模板、必填字段和可筛选汇总表。先做会议、决策、操作手册 |
| 内链与复用 | [页内定位与锚点](https://support.atlassian.com/confluence-cloud/docs/insert-links-and-anchors/)、[按来源权限展示同步块](https://support.atlassian.com/confluence-cloud/docs/create-and-use-synced-blocks/) | 部分 · 可复制文档 URL、页内目录、普通链接和跨模块关联。缺少稳定段落链接、文档反链与复用块 | P0 固定证据跳转，P1 页面选择器、反链、失效检查和同权限内容复用 |
| 附件与导出 | [页面附件版本](https://support.atlassian.com/confluence-cloud/docs/manage-uploaded-files/)、[单页和空间导出](https://support.atlassian.com/confluence-cloud/docs/export-content-to-word-pdf-html-and-xml/) | 部分 · 有原件、子页面、内嵌图、下载与加密备份，缺少保留树和内部链接的交换包 | P1 复用文档做附件关系，支持便携导出和导入预检，区分在线链接与快照 |
| 访问控制 | [站点、空间和内容级权限](https://support.atlassian.com/confluence-cloud/docs/manage-permissions-on-the-page-level/) | 缺口 · 按资料库所有者隔离，客户端范围只收窄，父子仅导航。“仅阅读”控制检索和机器读取 | P1 团队能力的首个前置条件。先私有空间邀请，后加页面限制和权限预览 |
| 评论与协作 | [整页和行内评论、解决、重开](https://support.atlassian.com/confluence-cloud/docs/comment-on-pages-and-blog-posts/) | 缺口 · 跨设备冲突保护能防覆盖，缺少讨论线程 | P1 选区评论、回复、处理、失去锚点后的人工重挂 |
| 提及与行动 | [提及与行动项](https://support.atlassian.com/confluence-cloud/docs/add-action-items-and-mentions/)、[页面或空间关注](https://support.atlassian.com/confluence-cloud/docs/watch-pages-spaces-and-blogs) | 部分 · 能创建阅读待办，助手可提议待办。未见文档通知收件箱 | P1 提及、站内未读、关注、批量已读。待办直接复用现有模块，外发通知另评估 |
| 维护与审批 | [状态](https://support.atlassian.com/confluence-cloud/docs/add-a-status-to-your-page-or-blog/)、[内容管理](https://support.atlassian.com/confluence-cloud/docs/manage-your-content-tree)、[页面审批](https://support.atlassian.com/confluence-cloud/docs/request-and-manage-approvals-in-confluence/) | 部分 · 导入状态、回收站、助手操作审批都存在，缺少页面责任人、复审和过期处置 | P1 增加负责人、到期、替代关系与归档，审批绑定特定版本。过期文档依然能追溯 |
| 检索范围 | [空间、贡献者、类型、时间、标签、父页、标题](https://support.atlassian.com/confluence-cloud/docs/search-for-pages-and-posts/)及 [CQL](https://developer.atlassian.com/cloud/confluence/advanced-searching-using-cql/) | 部分 · 列表筛选与正文检索分离，正文接口只收查询、库范围与条数 | P0 整合筛选与多端结果。P1 保存筛选、明确历史范围，不必先设计整套查询语言 |
| 语义搜索 | [Rovo 关键词与近邻检索](https://www.atlassian.com/blog/rovo/unraveling-rovo-search) | 已有本地混合搜索、SQL 字面匹配和明确降级，可配置云模型 | P0 修复标题占位、旧版候选挤占、正文切碎。P2 再测重排器 |
| AI 问读 | [带来源回答](https://support.atlassian.com/confluence-cloud/docs/search-for-answers-using-atlassian-intelligence/)、[自上次访问以来的变化摘要](https://support.atlassian.com/confluence-cloud/docs/summarize-changes-with-atlassian-intelligence/) | 部分 · 助手可指定资料库或文档并追溯来源。章节和选区入口薄弱 | P0 结果直达证据，P1 问本节、冲突并列、按版本解释变更 |
| AI 编辑 | [编辑器上下文生成与修订](https://support.atlassian.com/confluence-cloud/docs/use-atlassian-intelligence-to-help-write-or-edit-content/) | 部分 · 修改提案按整篇正文表达，可预览并保存为草稿。另有审批后直写路径 | P1 段落级提案与逐项采纳，保留未触及的图片、表格和排版 |
| 外部 AI | [Atlassian MCP 的检索、结构读取、版本差异和细粒度编辑](https://developer.atlassian.com/cloud/rovo-mcp/guides/supported-tools/) | 部分 · 标准 MCP 的知识工具有五个，只读。内置助手的可用动作更多 | P1 增加受限目录、按段读、比较及只提议的能力。不向 MCP 开放私人草稿和授权设置 |
| 移动体验 | 以跨端找回同一条证据为项目目标，未实测对方客户端 | 部分 · 原生端已有主要读写入口，搜索路径不同 | P0 统一服务端范围、版本与位置，手机支持逐段核对和审批 |
| 质量分析 | [页面分析](https://support.atlassian.com/confluence-cloud/docs/view-insights-on-pages/)、[搜索质量评估](https://www.atlassian.com/blog/rovo/rovo-search-quality) | 部分 · 有状态、用量和合成冒烟，缺少可重复的段落质量对照 | P0 离线题集与诊断，P1 过时、断链、无结果反馈。默认不记录查询或正文 |
| 扩展载体 | [白板](https://support.atlassian.com/confluence-cloud/docs/understand-confluence-whiteboards-plans-and-features)、[数据库](https://support.atlassian.com/confluence-cloud/docs/create-and-edit-confluence-databases/) | 缺口 · 已有专用待办、账本等结构化业务 | P2 有明确高频场景后再评估。优先用类型化属性和受控视图实现跨页汇总 |

**套餐边界。** Confluence Free 不提供上述内容级访问限制。内容管理器和页面审批见 Premium / Enterprise。空间开启强制发布审批时须关闭实时文档。Rovo 相关说明列出 Standard / Premium / Enterprise 并受管理设置约束。此表对照可获得的能力，不把它们视为每个租户同时启用的默认值。[权限说明](https://support.atlassian.com/confluence-cloud/docs/manage-permissions-on-the-page-level/) · [内容管理器](https://support.atlassian.com/confluence-cloud/docs/manage-your-content-tree) · [审批限制](https://support.atlassian.com/confluence-cloud/docs/request-and-manage-approvals-in-confluence/) · [Rovo 适用范围](https://support.atlassian.com/confluence-cloud/docs/search-for-answers-using-atlassian-intelligence/)

## 用一次售后政策变更验收产品

1. 编辑人员从空间模板新建《异地退货》，填入适用地区、生效日、负责人和复审日，正文通过 `[[` 选择《退款时效》中的一张表。另一篇指南只引用该表，避免复制出第二份条款。
2. 同事选中“七天”提问“工作日还是自然日”，负责人回复、解决讨论，必要时把该段转成带出处的待办。无权看来源的人看不到表格或通知摘要。
3. 用户问“外省签收后还能退多久？原卡退款多久到账？”搜索卡同时显示现行申请时限、退款表的列名和行值。点击可直接看到对应原文。旧试行稿只有在明确追溯历史时才作为旧政策呈现。
4. 如果刚把七天改成十天而索引尚未赶上，界面提示“已发布新版，搜索仍基于上一版”。助手先核对已发布原文，无法核实时说明限制，不能把七天当现行规则。
5. AI 只提议修改受影响的段落，显示依据、差异和仍引用旧条款的页面。人确认后存入自己的草稿，正式发布后反向链接指向新内容，原对话里的旧引文仍固定在当时的版本。
