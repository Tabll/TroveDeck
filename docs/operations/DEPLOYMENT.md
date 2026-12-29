# 部署与维护

本文档说明 **TroveDeck**（Compose 项目名 `knowledgecenter`）在 Linux 自托管服务器上的部署、更新、迁移与反向代理配置。当前运行时与功能基线见 [CONTEXT](../development/CONTEXT.md)。

## 服务与目录布局

Compose 文件位于 [deploy/compose.yml](../../deploy/compose.yml)，宿主机环境变量文件建议保存在 `/srv/knowledgecenter/private/compose.env`（权限 `0600`）。

| 服务 | 默认限额 | 职责 |
| --- | --- | --- |
| `kb-service` | 1536 MiB / 0.75 CPU | 网页静态资源、REST / MCP、认证、四模块、助手执行与日历调度 |
| `kb-worker` | 2 GiB / 0.5 CPU | 文件扫描、受限子进程解析 / OCR、向量索引发布 |
| `kb-models` | 6 GiB / 2 CPU | 本地 CPU BGE-M3（dense + sparse）单队列推理 |
| `qdrant` | 2 GiB / 0.25 CPU | 可由原件与解析缓存重建的混合检索索引 |
| `postgres` | 2 GiB / 0.5 CPU | PostgreSQL 18 业务权威数据与 `vault` 密文 |

三个自建镜像均以非 root 用户、只读根文件系统与受限 tmpfs 运行。只有 `kb-service` 加入外部 `nginx_bridge` 网络；其余服务仅在内部网络通信，不暴露数据库、模型或 Qdrant 宿主端口。`kb-worker` 不挂载数据库凭据或保险库机器密钥。

| `/srv/knowledgecenter/` 路径 | 用途 |
| --- | --- |
| `app` | 发布的源码与已构建的 `web/dist` |
| `source` / `nas/source` | 本地或 SMB 挂载的原件目录（含 `.versions` 历史归档） |
| `backups` / `nas/backup` | 本地与可选 NAS 加密备份包 |
| `data/postgres18` | PostgreSQL 18 数据目录（挂载至 `/var/lib/postgresql`） |
| `data/qdrant` | Qdrant 活跃向量存储 |
| `model` | 公开 BGE-M3 模型权重及校验 manifest（目录 `0755`、文件 `0444`） |
| `private` | `0700` 受限目录：数据库连接、机器密钥、NAS 凭据与 `compose.env` |

## 必填环境变量与首次初始化

在 `/srv/knowledgecenter/private/compose.env` 中至少配置：

```env
KB_PUBLIC_BASE_URL=https://kb.example.com
QDRANT_API_KEY=<随机强密钥>
KB_STORAGE_MODE=local-pilot
KB_NAS_BACKUP_CONFIGURED=false
KB_TRUSTED_PROXY_CIDRS=172.18.0.0/16,172.17.0.0/16,127.0.0.0/8,::1/128
```

首次部署在目标服务器依次准备目录、唯一随机凭据（含 `kc_owner` / `kc_app` / `kc_vault` 分权连接、机器密钥和备份公钥）、初始化数据库和启动服务（参见 `tools/ops/prepare_paths.py`、`prepare_secrets.py`、`install_base.py`、`install_application.py`、`initialize_database.py`、`start_services.py`）。这些脚本仅用于首次冷启动，不能用于重复初始化已有生产库或覆盖已有机器密钥。

## 错误上报

可选接入 Sentry 或 GlitchTip。在收件平台为本实例创建项目，检查成员权限、保留期限与 IP 脱敏设置。仅将该项目的 HTTPS 公共 DSN 写入宿主机受限的 `private/compose.env` 中的 `KB_SENTRY_DSN`，格式为 `https://<public-key>@<host>/<project-id>`。不要填 Issues 页面地址、管理令牌或含密码的旧式 DSN。可用 `KB_SENTRY_RELEASE=trovedeck@<commit>` 标记发布版本，缺省使用应用包版本。每次更新或回滚时，用已验证的制品对应提交同步这个标记。更新后核对运行镜像、实际入口资源与生效的标记，避免新错误归在旧版本。不要把真实值放入 Git、前端构建变量、命令行或公开日志，避免输出展开后的 Compose 配置。

按下节流程更新主服务和 Worker。仅 `kb-service` 接收 DSN 并向收件平台发起 HTTPS 请求。Compose 自动设置 Worker 的内部转发开关。网页登录后通过本站接口提交，保持原有 CSP。未配置 DSN 时默认关闭，`KB_ENVIRONMENT=test` 或 `restore` 时强制关闭。要停用，移除 DSN 并重建这两个容器，重新载入网页。

上报范围包括主服务未处理异常、业务层 5xx、MCP 与后台任务异常、Worker 失败，以及登录后网页的 Vue、脚本和未处理的 Promise 异常。事件限于组件、环境、版本、异常类型、操作或路由模板、代码位置及可用的状态码和请求 ID。不发送原始异常消息、请求路径与参数、用户身份、Cookie、局部变量、SQL、对话、凭据或文件内容。接收方仍能看到主服务的网络来源。未启用性能追踪、会话回放或移动端原生崩溃采集。

网页和服务端各自每进程每分钟最多接纳 60 条，具体去重规则见[诊断接口](../development/API_CONVENTIONS.md#错误诊断)。发送使用有界内存队列。配置错误、限流、网络故障或关闭进程时可能丢弃事件，不落盘补发。业务审计和备份结果仍以既有记录为准。

在主服务中执行一次合成检查，无需触发真实业务故障：

```sh
docker compose --env-file /srv/knowledgecenter/private/compose.env \
  -f /srv/knowledgecenter/app/deploy/compose.yml exec -T kb-service knowledgecenter sentry-test
```

命令确认收件端返回 HTTP 2xx 后输出事件 ID。在项目 Issues 中打开 `TroveDeckIntegrationCheck`，核对最新事件的 ID、环境、版本和 `component=smoke`。若超时，先检查是否已收到。配置无效时查主服务的 `sentry_configuration_invalid`，收件端拒绝请求时查 `sentry_delivery_failed` 及状态码。

## 构建与常规应用更新

构建前确认源码干净、CI 检查通过，并已完成一次可验证的完整加密备份。按 [开发起步](../development/START_HERE.md) 准备好 Node 与 Docker 后执行：

镜像和源码包必须包含仓库根目录原样的 `LICENSE`，用于 Hatchling 打包。用同一版本的 [打包工具](../../tools/ops/push.py) 和 [更新脚本](../../tools/ops/install_update.py)，旧安装器可能拒绝新增文件。模型依赖有变更时还需单独重建模型镜像并验证离线推理，普通应用更新只覆盖主服务与 Worker。

```sh
npm ci --prefix web
npm run build --prefix web
docker build --platform linux/amd64 --target service -t knowledgecenter/service:0.1.0 -f deploy/Dockerfile .
docker build --platform linux/amd64 --target worker -t knowledgecenter/worker:0.1.0 -f deploy/Dockerfile .
docker run --rm --network none --read-only --tmpfs /tmp knowledgecenter/service:0.1.0 alembic heads
docker save --platform linux/amd64 -o .local/kc-application-amd64.tar knowledgecenter/service:0.1.0 knowledgecenter/worker:0.1.0
python3 tools/ops/push.py
scp -F .local/access/ssh_config .local/kc-application-amd64.tar kc-local:kc-application-amd64.tar
```

- [push.py](../../tools/ops/push.py) 按白名单打包，绝不包含 `.local/`、真实 `.env`、凭据、原件、模型权重或 `.git`；可用 `--prepare-only` 仅生成本地发布包。
- 在多架构开发机（如 Apple Silicon Mac）上必须显式指定 `--platform linux/amd64`，载入目标服务器后核对架构与 Image ID。
- 更新前先[创建完整备份并核对独立副本](BACKUP_RECOVERY.md#独立加密备份目的地nas--oss--s3)。即使不改数据库，也使用 `--protect-checkpoint` 核对一小时内的完整包并为它留存独立保护记录。安装脚本会在服务就绪、运行镜像及数据库版本核对成功并写完报告后确认本次升级。升级后检查 `/healthz/backup`、定时器心跳和保护数量。最近 3 次成功升级前的完整包额外保留。首次从已启用 NAS 清理的旧版本切换时，先按[备份手册](BACKUP_RECOVERY.md#启用-nas-清理)预演并确认。日常升级在下次成功备份后自动轮换。源码包和两个应用回滚标签沿用同一窗口。首次启用请核对[应用材料纳管与中断恢复](BACKUP_RECOVERY.md#存量核对和中断恢复)，确认待删集合，再按预演指纹执行。核对时请为本次升级新增的一套材料留出空间。
- [install_update.py](../../tools/ops/install_update.py) 默认从当前运维用户的家目录（或环境变量 `KC_STAGE_DIR` 指定目录）读取发布包与镜像包，保存旧源码回滚包与旧镜像标签后更新 `kb-service` 和 `kb-worker`，并持有与备份/索引维护相同的互斥锁：

```sh
python3 tools/ops/remote.py tools/ops/install_update.py --sudo --script-arg=--protect-checkpoint
```

常规更新省略 `--protect-checkpoint` 会在改动前停止。安装器会核对旧标签和当前容器使用的镜像 ID，已有未完成的清理批次时应先恢复清理。不要在安装前手动将候选镜像覆盖到生产当前标签。使用相同版本的宿主脚本完成轮换，未理解私有清单的新旧脚本不可交替执行。

查看运行状态：

```sh
docker compose --env-file /srv/knowledgecenter/private/compose.env -f /srv/knowledgecenter/app/deploy/compose.yml ps
```

> `/readyz` 仅验证 SQL 连通性，不能代替模型、原件挂载、HTTPS 静态资源和核心业务验证。

## 数据库迁移、模型与调度边界

- 模型镜像更新后按[登记模型更新](BACKUP_RECOVERY.md#登记模型更新)记录切换，再由宿主验证上一个可用版本。数据库和 NAS 专项材料遵循[单独的观察期和恢复验收](BACKUP_RECOVERY.md#模型与专项迁移回滚材料)。应用安装前若检测到未完成批次、异常清单或遗留暂存目录，先核对上次操作结果。

- `install_update.py` 仅接受**显式相邻迁移**参数（如 `--migrate-from 0028 --migrate-to 0029`），要求源库版本精确匹配且近一小时内已有通过校验的完整检查点，随后使用一次性 `kc_owner` 连接执行 Alembic 升级。常驻 `kc_app` 角色不提升权限。主服务与 Worker 必须同步更新。
- [文档内容块与模板](../architecture/DOCUMENT_BLOCKS.md#升级与恢复)使用 schema 0029。相邻升级保留旧原件、哈希、历史版本和私人草稿，无需向量重建。先用测试账号核对旧档、段落链接、提案和本人草稿。产生块映射、模板、关联或段落提案后禁止直接降级。
- 使用 `tools/ops/verify_assistant_runtime.py --component <module> --image <candidate>` 运行**发布前隔离探针**。探针在服务器临时内部网络与一次性 PostgreSQL 18 容器中验证非空相邻迁移和 `kc_app` / `kc_vault` 权限隔离，不挂载生产目录。探针脚本默认从运维用户家目录（或 `KC_STAGE_DIR`）读取。对 `0028 → 0029`，暂存 [blocks_probe.py](../../tools/ops/blocks_probe.py)，使用 `--component blocks`。核验 `role_split`、`preserved_keys_and_originals`、`private_draft_conflict`、`stable_blocks_and_backlinks`、`template_copy` 和 `temporary_resources_removed` 均为真。
- **禁止盲目降级**：包含不可变版本目录、附件、记忆围栏、会员计量或订阅账单的新写入后，不要直接 `alembic downgrade` 或仅回退旧镜像；确需回滚时按 [备份恢复](BACKUP_RECOVERY.md) 从配套检查点恢复。
- **单进程运行约束**：`kb-service` 默认保持单 Uvicorn worker 进程，重启时自动将未完成的助手执行与审批标为中断，不自动重放未知外部副作用。
- **调度开关**：`KB_SCHEDULER_ENABLED` 在 `test` / `restore` 环境强制禁用；生产环境如需显式透传关闭，请参考 [配置说明](../../config/README.md)。
- **Worker 背压保护**：宿主机磁盘空闲低于 40 GiB、`MemAvailable` 低于 10 GiB，或 memory/IO PSI avg10 超过 10% 时，Worker 暂停领取新扫描/解析任务。

## Qdrant 版本切换

当前 Compose 固定 `qdrant/qdrant:v1.20.4`。已有 1.19.2 实例执行普通应用更新后仍可能运行旧容器。应单独安排维护窗口，禁止在运行中的存储目录上复制或直接降级。

1. 核对正在运行的镜像和存储路径，准备已验证的目标平台新旧镜像、可用空间和一次可隔离恢复的[完整检查点](BACKUP_RECOVERY.md)。保留旧版 Compose。确认无进行中的索引迁移。
2. 使用与备份相同的 `private/backup.lock` 互斥锁，暂停外部写入，停止 `kb-worker`、`kb-service` 和 `qdrant`。确认已停机，制作独立、只读保管的 `data/qdrant` 冷副本并核对完整性。
3. 使用同一 Compose 项目及私有环境文件，按新版清单单独执行 `docker compose --env-file "$COMPOSE_ENV" -f "$COMPOSE_FILE" up -d --no-deps --no-build --pull never qdrant`。两个变量分别指向私有环境文件和新版 Compose 文件。核对运行版本、collection 状态、向量维度、计数、权限过滤与检索样本，确认后启动主服务和 Worker，放开写入并释放维护锁。重新生成和隔离恢复完整检查点。
4. 开放写入前若验证失败，停机后保留失败目录，使用未被新版打开的冷副本与旧镜像、旧清单恢复。开放写入后保留新增数据，按数据库与原件重建或协调恢复，避免直接用旧索引覆盖新状态。

## 反向代理与可信代理配置

反向代理参考模板见 [deploy/nginx.conf](../../deploy/nginx.conf)（部署前将 `server_name` 替换为你的域名，并由上游网关或同一 Nginx 终结 TLS）：

- 必须拒绝外部访问 `/internal/`（返回 `404`）。
- 透传 `Host`、`Authorization`、`X-Real-IP`、`X-Forwarded-For`、`X-Forwarded-Proto`。
- 关闭代理响应缓冲（`proxy_buffering off`）以支持 MCP 与助手 SSE 流式输出；语音路由 `/api/v1/assistant/speech/` 额外关闭 `proxy_request_buffering` 并限制请求体为 `4m`。
- 在主服务配置精确的 `KB_TRUSTED_PROXY_CIDRS`，应用从右向左解析最右非受信任 IP 用于限流，防止直连伪造代理头或所有用户共享同一容器网段限流桶。
- 如使用容器化 Nginx，可用参数化脚本校验并热加载配置：

```sh
python3 tools/ops/remote.py tools/ops/configure_nginx.py --sudo \
  --script-arg=--nginx-dir --script-arg=/path/to/nginx \
  --script-arg=--container --script-arg=<nginx-container-name> \
  --script-arg=--domain --script-arg=kb.example.com
```
