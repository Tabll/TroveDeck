# 配置示例与生效范围

模板均无真实秘密，不应直接作为正式配置覆盖服务器。

| 配置 | 生效位置与用途 |
| --- | --- |
| [.env.example](../.env.example) | Python [Settings](../src/knowledgecenter/config.py) 的开发模板；真实 .env 不入 Git |
| [compose.yml](../deploy/compose.yml) | 正式五服务、挂载、网络和资源限额 |
| 服务器 private/compose.env | Compose 插值：`KB_PUBLIC_BASE_URL`、`QDRANT_API_KEY`、NAS 模式/来源/路径、备份副本位置，以及可选模型/collection |
| [错误上报](../docs/operations/DEPLOYMENT.md#错误上报) | 可选的 `KB_SENTRY_DSN` 和 `KB_SENTRY_RELEASE` 仅传入主服务。Compose 根据 DSN 是否为空设置 Worker 的 `KB_SENTRY_RELAY` 开关 |
| 服务器 private/*-database-url | 受限数据库连接文件，只给需要的角色/进程 |
| [Codex MCP 示例](mcp/codex.example.toml) | 客户端模板，未改动本机全局配置 |
| Mac .local/access/ssh_config | 项目 SSH 入口；访问材料定向读取，不完整输出 |

**Compose 插值文件不是通用容器环境文件。** 只有 compose.yml 中引用或传入的字段才生效。例如 `KB_SCHEDULER_ENABLED` 是应用 Settings，可在本机服务环境设置；现有生产 Compose 未透传该变量，只把它写进 private/compose.env 不会暂停调度。正式维护应先暂停具体计划，或经审核的 Compose 环境覆盖禁用主服务调度并重建容器。`KB_TRUSTED_PROXY_CIDRS` 已由生产 `compose.yml` 透传（默认 `172.18.0.0/16,172.17.0.0/16,127.0.0.0/8,::1/128`），仅当直连来源位于受信任网段时才从右向左解析 `X-Forwarded-For` / `X-Real-IP`，开发模板默认留空以避免直连环境信任任意代理头。

主服务使用普通业务连接和独立 vault 连接；Worker 无数据库口令，通过内部 API 工作。机器密钥仅主服务挂载；NAS 凭据只在宿主机。外层备份私钥与保险库恢复材料不注入正常服务。职责与路径见 [部署](../docs/operations/DEPLOYMENT.md) 和 [恢复](../docs/operations/BACKUP_RECOVERY.md)。

MCP Token、网页登录会话、NAS 口令、机器密钥、保险库恢复材料、外层备份私钥不可互换。客户端 Token 从网页设置按资源范围创建，服务器只保存摘要，撤销即时生效；临时合成验收令牌已撤销。

`KB_MCP_TOKEN` 必须存在于实际客户端进程环境，另一个终端的 export 不会注入已启动的桌面进程。模板开启知识查询、账本查询和待办读写共 18 项。执行和凭据目录另行授权。读取内容块、双向链接、模板还需要 `kb:structure` 与 `kb:read` 覆盖同一空间。向本人提交修改建议还需 `kb:propose`。按需加入[额外工具](../docs/architecture/DOCUMENT_BLOCKS.md#外部-mcp)，默认模板不开放这些能力。`enabled_tools` 只限制客户端显示，服务端 scope 才是实际边界。本项目使用 Bearer Token，不提供 OAuth。

模板字段于 2026-10-12 按当时的 [官方 MCP 配置说明](https://learn.chatgpt.com/docs/extend/mcp) 核对；以后客户端版本变化时重新核对，不将该日期说明当成最新外部产品承诺。

## 知识库检索模型

schema 0016 后，当前检索模型与 collection 以数据库 `embedding_bindings` 为准；首次使用从既有本地 BGE-M3 环境配置初始化，不改变原向量。管理员通过网页管理云端模型、测试和重建，不能只修改环境变量切换已运行索引。云模型 Endpoint 为完整接口地址，支持能力与维度须与供应商一致，真实密钥不写入环境模板。详见 [检索模型](../docs/architecture/EMBEDDING.md)。

## 订阅测试

Apple/Paddle/SMTP 连接由管理后台配置并加密保存，不把私钥填入环境模板。真实收款固定关闭。`KB_BILLING_SANDBOX_ENTITLEMENTS` 缺省 false，仅 development/test 且账户在测试白名单时允许沙盒额度联调；production/restore 始终忽略。详见 [订阅配置](../docs/operations/BILLING.md)。
