# 备份、恢复与索引维护

本文档说明 **TroveDeck** 的定时加密备份、多目的地同步、隔离环境恢复演练、灾难恢复顺序以及检索模型重建。

## 密钥与职责

| 材料 | 默认位置 | 用途与安全边界 |
| --- | --- | --- |
| 外层备份解密私钥 | 运维本机 `.local/recovery/backup-recovery.json`（`0600`） | 仅用于解密 `.kcb` 备份包，正常服务器不保留私钥 |
| 外层备份加密公钥 | 服务器 `private/backup-public.json` | 宿主备份任务仅持公钥即可加密生成 `.kcb` |
| 保险库独立恢复材料 | 各用户离线保存（运维初始账户可存于 `.local/recovery/vault-recovery.json`） | 用于无机器密钥时的保险库灾难恢复，与备份私钥不可互换 |
| 保险库机器密钥 | 服务器 `private/vault-machine.json`（`0600`） | 仅挂载给 `kb-service` 实现自动解锁，不进入应用备份 |

> 文件权限 `0600` 属于访问控制，不等于静态加密。外层备份私钥与保险库恢复材料必须与备份文件分开离线保管，严禁覆盖已生成材料或提交至 Git。

## 备份策略与定时任务

[deploy/backup.py](../../deploy/backup.py) 为宿主机一次性任务，使用项目 `flock` 互斥锁，与索引切换及应用更新互斥：

- **小时 SQL 包**：每小时执行 `pg_dump` 自定义格式一致性快照，包含 `public`、`vault` 与审计记录（不含数据库角色口令与 ACL）。
- **每日完整检查点**：每天 UTC 19:00、首次运行或显式 `--full` 生成完整包。生成期间短暂暂停 `kb-service`、`kb-worker` 与 `qdrant`，导出当前存储（本地 / NAS / OSS / S3）原件与 `.versions` 归档、SQL 快照、Qdrant 存储、Compose 与版本 manifest。需预留「原件总大小 + 1 GiB」临时空间。
- **信封加密**：流式 KCB1 格式采用 `X25519` + `HKDF-SHA256` + `AES-256-GCM`，校验分段顺序、终段长度与整体 SHA-256。先写入 `.partial` 并 `fsync`，读回摘要一致后再原子改名。
- **保留策略**：宿主机默认保留 48 份小时包与 14 份完整包；NAS 与对象存储默认不自动删除历史包。

部署 systemd 定时器：

```sh
sudo install -m 0644 /srv/knowledgecenter/app/deploy/knowledgecenter-backup.service /etc/systemd/system/knowledgecenter-backup.service
sudo install -m 0644 /srv/knowledgecenter/app/deploy/knowledgecenter-backup.timer /etc/systemd/system/knowledgecenter-backup.timer
sudo systemctl daemon-reload
sudo systemctl enable --now knowledgecenter-backup.timer
systemctl list-timers knowledgecenter-backup.timer
```

手动触发一次完整备份（会有短暂维护窗口）：

```sh
sudo python3 /srv/knowledgecenter/app/deploy/backup.py --full
```

## 独立加密备份目的地（NAS / OSS / S3）

管理员可在「管理后台 → 存储空间 → 加密备份位置」独立选择本地、NAS 或阿里云 OSS / S3：

- **立即完整备份**：排队后由宿主机每分钟触发的定时器领取执行，最长运行 30 分钟（单包格式上限 512 GiB）。
- **同步现有副本**：仅复制服务器现存已加密文件；目标已存在同摘要文件时跳过，摘要不同则失败，不暂停服务也不删除远端旧包。
- **恢复材料提醒**：切勿只将云存储访问凭据保存在它所保护的数据库内，请另行安全保管云 Bucket、Region、前缀与访问方式。

验证刚完成的完整备份：

```sh
uv run --frozen python tools/ops/remote.py tools/ops/verify_backup.py --sudo \
  --output-file '.local/qa/backup-verification.json'
```

## 隔离环境恢复验收

从 NAS（或对象存储控制台）将完整 `.kcb` 下载到本机 `.local/backups/` 后，使用本机 Docker（Unix socket context，禁止远程 `DOCKER_HOST`）执行隔离恢复演练：

```sh
python3 tools/ops/remote.py tools/ops/export_nas_checkpoint.py --sudo \
  --script-arg '<full-checkpoint.kcb>' \
  --output-file '.local/backups/<new-local-file.kcb>'

uv run --frozen python tools/ops/restore_checkpoint.py \
  --checkpoint '.local/backups/<new-local-file.kcb>' \
  --current-data
```

恢复校验会自动完成以下围栏动作（输出报告位于 `.local/recovery/kc-restore-<随机值>/`，不读取凭据正文）：

- 校验 KCB1 密文完整性、归档安全路径、SQL 摘要、schema、复式分录平衡、原件哈希与活跃向量。
- 撤销旧登录会话与 MCP Token，作废旧 AI 租约并递增代次，**暂停所有自动计划**。
- 停用全部外部模型、MCP、对象存储迁移、联网工具、ASR、支付渠道与邮件外发连接，并将备份目标复位为服务器本地。
- 清理未确认的短期转写缓存、过期未采纳助手提案与待发找回邮件；用独立恢复材料验证保险库密钥可恢复。

回归测试合成恢复夹具（必须使用隔离回归库）：

```sh
export KC_TEST_PORT=15440
export KC_TEST_DB_CONTAINER=knowledgecenter-dependencies-db-1
export KC_TEST_DATABASE=kc_test_local_validation
KC_EXPORT_RESTORE_FIXTURE=1 KB_EMBEDDING_REVISION=5617a9f61b028005a4858fdac845db406aefb181 \
  uv run --frozen pytest -q tests/test_restore_drill.py
```

合成夹具导出成功后，`.local/qa/restore-fixture-path.txt` 指向独立目录。运行 `uv run --frozen python tools/ops/build_restore_fixture.py "$FIXTURE" --service-image "$SERVICE_IMAGE"` 构造测试包，其中 `FIXTURE` 为该目录，`SERVICE_IMAGE` 为本机已验证的应用镜像。可在另一份干净的夹具上追加 `--qdrant-image qdrant/qdrant:v1.19.2` 验证旧版。演练必须显式传入该夹具自己的合成恢复材料。

```sh
uv run --frozen python tools/ops/restore_checkpoint.py \
  --checkpoint "$FIXTURE/fixture.kcb" --acceptance-state "$FIXTURE/state.json" \
  --backup-key "$FIXTURE/envelope/backup-recovery.json" \
  --vault-recovery "$FIXTURE/vault-recovery.json" --service-image "$SERVICE_IMAGE"
```

完整备份记录已停机 Qdrant 容器的实际标签与镜像 ID。恢复只在解包副本上启动本机固定的 1.20.4，接受 1.19.2 与 1.20.4 两种来源。早期没有 `images` 字段的格式 1 夹具沿用 1.19.2 假设。未知或相互矛盾的标签会阻止启动，清单不能指定任意待运行的镜像。现有实例升级见 [Qdrant 版本切换](DEPLOYMENT.md#qdrant-版本切换)。

## 灾难恢复顺序

1. 保留故障现场，在受限目录用 `uv run --frozen python -m knowledgecenter.backup_crypto decrypt` 解密并校验检查点。
2. 准备版本匹配的隔离 PostgreSQL 18 与 Qdrant，重建最小权限数据库角色（`kc_owner` / `kc_app` / `kc_vault`）并恢复 `public` / `vault` 数据。
3. 设置 `KB_ENVIRONMENT=restore`，执行 `python -m knowledgecenter.restore` 应用全部恢复围栏（正常重启不要运行此命令）。
4. 使用 `knowledgecenter recover-machine --recovery-file <首个用户恢复文件> --machine-file <新机器文件路径>` 重建机器槽；多用户场景再对其他用户依次执行 `knowledgecenter recover-vault --recovery-file <对应用户恢复文件>`。
5. 核对账本余额、原件哈希、活跃向量、保险库解锁与自动计划错过期次，确认无误后再开放唯一写入入口并逐项恢复外部连接。

## 机器槽与密钥轮换

- 新用户注册或首次登录时自动初始化保险库，需经本人密码复核后下载离线恢复文件并确认保存，确认后服务器清除加密暂存副本。
- 轮换保险库主密钥：`knowledgecenter rotate-vault <用户名> --recovery-file <已验证恢复文件>`，验证历史版本与冷启动正常后再清理旧机器槽（`retire-old-machines`）。
- 紧急暂停状态持久化在数据库，服务重启不自动解除。

## 更换 Embedding 模型与重建索引

管理员可在「管理后台 → 检索模型」配置 OpenAI 兼容文本或 DashScope / Jina 图文 embedding，测试连通性后触发向新 Qdrant collection 重建索引：

- 迁移期间暂停资料修改与扫描，既有查询继续使用旧模型与旧 collection。
- 全部原件、版本与向量校验一致后再人工确认切换；支持暂停、继续、失败重试、取消与迁回本地 BGE-M3。
- 详细契约见 [EMBEDDING](../architecture/EMBEDDING.md)。
