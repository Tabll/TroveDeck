# 待办与人工、AI 协作

待办已部署，与知识库、账本、凭据共用主服务、PostgreSQL、网页和 MCP。业务入口为 [todos.py](../../src/knowledgecenter/todos.py)，关联入口为 [links.py](../../src/knowledgecenter/links.py)。不新增常驻 AI 执行器。

## 状态与数据

支持标题、说明、清单、标签、0–3 优先级（低/普通/高/紧急，默认 1）、日期或具体截止时刻、负责人、一层子事项、归档和处理记录。网页有收集箱、今天、未来七天、逾期和全部视图；“收集箱”是初始化创建的真实清单，不是额外状态。

```mermaid
stateDiagram-v2
    [*] --> todo: 新建
    todo --> in_progress: 开始处理
    in_progress --> blocked: 受阻并说明原因
    blocked --> in_progress: 恢复处理
    todo --> done: 完成
    in_progress --> done: 完成
    blocked --> done: 完成
    done --> todo: 重新打开
    todo --> canceled: 取消
    in_progress --> canceled: 取消
    blocked --> canceled: 取消
    canceled --> todo: 重新打开
```

显示名称为待处理、处理中、受阻、已完成、已取消。归档独立于状态；完成与取消分别统计，重新打开保留历史事件。受阻必须提供原因；AI 完成必须有结果摘要，本人完成不要求证明材料。

| 表 | 用途 |
| --- | --- |
| todo_lists | 拥有者、名称、颜色、归档状态；访问范围在客户端授权中 |
| todo_items | 清单/父项、正文、状态、版本、截止、时区、负责人、审计身份及当前执行代次 |
| todo_events | 创建、修改、备注、状态和执行进度，绑定操作者与版本 |
| todo_runs | 客户端、代次、租约、执行状态及结果 |
| entity_links | 待办与文档、交易、凭据目录的引用 |

没有独立 todo_notes / todo_links 表，也没有订阅模块。子事项继承清单，禁止循环、跨用户父项和额外嵌套。完成父项不默认完成子项；显式 complete_children 才一起完成，有其他 AI 执行的子项不能由普通 AI 批量覆盖。移动父项时一并验证和迁移子项。后台导入 jobs 与用户待办分表。

## 时间与查询

仅日期使用 due_date，明确时刻使用带时区 due_at，两者互斥；日期型事项在自身时区跨过截止日后才逾期。没有截止时刻就留空。默认时区 Asia/Shanghai；网页显示采用用户时区，具体时刻编辑明确采用设备时区，格式见 [UI_SYSTEM](../development/UI_SYSTEM.md)。

列表、逾期和状态统计均查询 PostgreSQL 全部匹配集。标题/说明/标签使用参数化文本查询，当前没有待办向量索引，不从 Top-K 计算总数。AI 客户端负责把自然语言转换成输入字段，服务端只接收类型化数据，不内置语言模型理解或提醒投递。

## 执行与并发

创建/写入使用幂等键，必要的修改提交 expected_version；版本冲突返回当前版本，调用者重新读取。没有逐字段自动合并。身份、拥有者与事件操作者由服务端确定；分配对象不等于实际执行者。

领取单个事项时加行锁，生成 run_id、单调递增的 generation 和默认 300 秒租约，再提交事务。外部工作由客户端在事务之外完成；客户端应在到期前报告进度续租。当前没有批量领取接口。

同一事项只能有一个当前执行。租约过期或结果未知时，新领取返回需要本人核对，**不会自动重新领取**。本人接手、编辑或取消会作废旧许可；AI 状态写入校验 run_id、代次、租约和实际客户端。迟到结果只能作为待核对记录，不能覆盖当前状态。

客户端权限分为 todo:read、todo:write、todo:execute，再限制清单。写待办不赋予账本、文件、凭据或外部平台权限。设置“AI 协作”不会启动客户端；当前由正在运行的 MCP 客户端主动领取。外部操作已经发出时，数据库围栏不能撤回它；未知结果先核对，不能因重启、取消或超时重复付款/发送消息。

## MCP 与网页

| 工具 | 能力 |
| --- | --- |
| todo_list_lists / todo_list_items | 有权清单、类型化筛选和分页 |
| todo_get_item / todo_summary | 详情、子项/事件/执行记录与 SQL 汇总 |
| todo_create_item / todo_update_item | 创建与白名单修改，检查幂等和版本 |
| todo_set_status / todo_add_note | 状态变化和处理记录 |
| todo_claim_item / todo_report_progress | 执行领取、进度、续租或结果待核对 |

REST 和 MCP 调用同一模块函数。输入使用 item_id，返回对象使用 id，并带 version/status/updated_at；领取另含 run_id、generation、lease_until。工具清单和默认 18 项客户端配置见 [API_CONVENTIONS](../development/API_CONVENTIONS.md)。

关联每次展开重新检查目标权限，无权对象不泄露名称或正文；凭据只关联目录，不复制秘密到待办。网页可见时刷新，隐藏时暂停，重新聚焦读取；网络失败保留并标记旧结果。

## 日历、提醒与恢复

截止日期/时刻已显示在统一日历。周期生成待办已由 [日历调度](CALENDAR.md) 实现，每期保存执行结果并防重复；这是主服务的明确计划，不是自动运行 AI。站外通知、邮件和手机后台推送尚未实现。

待办与执行记录纳入 PostgreSQL 备份；NAS 离线不阻止已存待办编辑。灾难恢复撤销客户端和旧租约、递增围栏、保留未结束执行待核对，并暂停自动日程。正常重启不执行灾难恢复重置。

回归覆盖状态、时间、一层子项、关联权限、幂等/冲突、双客户端领取、过期租约、人工接手和恢复，持续清单见 [ACCEPTANCE](../development/ACCEPTANCE.md)。真机验收仍待补，不能用桌面视口测试代替。
