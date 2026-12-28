# NAS / SMB 接入与维护

本文档说明如何将局域网 SMB 3.1.1 NAS 接入 **TroveDeck**，用于保存知识库原件与加密备份副本。活跃 PostgreSQL 与 Qdrant 数据仍保留在服务器本地块存储。

## 权限与共享规划

建议在 NAS 上为本项目创建单一非管理员专用账户（如 `kb-service`），仅开放 SMB 访问并拒绝管理界面及其他无关共享：

| 共享 / 路径 | 推荐 NAS 权限 | 应用使用方式 |
| --- | --- | --- |
| `knowledge` | 只读 | 根目录不可直接上传 |
| `knowledge/inbox` | 读写、管理子项（不授予修改 ACL / 取得所有权） | 主服务按资料库 UUID 建目录；Worker 容器仅只读挂载 |
| `knowledge-backup` | 读写 | 仅宿主机备份任务挂载，不挂载进应用容器 |
| 其他个人共享与管理界面 | 拒绝 | 仅允许 SMB 协议 |

建议为上述共享启用文件系统校验（如 Btrfs 数据校验）与隐藏无权限内容。单账户简化了凭据维护，Worker 的只读约束由容器只读挂载强制保证，SMB 凭据只留在宿主机而不注入应用容器。

## 安全挂载与身份校验

- 原件挂载点：`/srv/knowledgecenter/nas/source` → `//<nas-host>/knowledge/inbox`（UID/GID `10001`，文件 `0640`、目录 `0750`）。
- 备份挂载点：`/srv/knowledgecenter/nas/backup` → `//<nas-host>/knowledge-backup`（`root`，文件 `0600`、目录 `0700`）。
- CIFS 挂载选项固定使用 SMB 3.1.1 加密传输与安全标志：`seal,nosuid,nodev,noexec,cache=none,actimeo=0,soft,echo_interval=15`。
- 源目录与备份目录均校验 `.kb-storage-id`，未挂载时底层空目录保持 `root 0000`。应用会进一步核对 `/proc/self/mountinfo` 确认准确路径为 CIFS 挂载，单纯伪造目录或标记文件无法通过检查。
- SMB 凭据保存在宿主机 `/srv/knowledgecenter/private/nas-smb.credentials`（`0600`），挂载身份清单位于 `private/nas-storage.json`。两类文件均不得提交到 Git 或随普通应用包分发。

接入前可用只读脚本探测 SMB 连通性：

```sh
python3 tools/ops/remote.py tools/ops/inspect_nas_connection.py --sudo \
  --script-arg=--host --script-arg=nas
```

参考选项语义见 [mount.cifs 手册](https://man7.org/linux/man-pages/man8/mount.cifs.8.html)。

## 开机挂载与离线保护

- 使用配套的 systemd `.mount` 单元（配置网络依赖）与一次性 `knowledgecenter-nas.service` 单元，等待 Docker 与原件挂载就绪后再重建主服务 / Worker 绑定，避免 Docker 抢先绑定空目录。
- NAS 离线或重新上线后，核对名称解析与凭据，然后执行：

```sh
sudo systemctl start srv-knowledgecenter-nas-source.mount srv-knowledgecenter-nas-backup.mount
sudo systemctl restart knowledgecenter-nas.service
sudo systemctl status knowledgecenter-nas.service --no-pager
```

- 挂载异常时，原件上传 / 下载返回 `503`，Worker 暂停扫描且**绝不触发删除同步**；其他模块仍以服务器 PostgreSQL 为准。

## 备份复制与恢复

- 小时 SQL 包与每日完整包先在服务器本地完成 KCB1 加密，再写入 NAS `.partial` 文件，经 `fsync` 与 SHA-256 读回校验后原子改名。
- 目标已存在同名同摘要文件时安全跳过；摘要不一致则报错并保留双方文件。
- 宿主机保留最近 24 份数据库包和 3 份完整包，并额外保护最近 3 次成功升级前的完整包。NAS 的日、周轮换和旧版保护名单切换均需[预演并启用](BACKUP_RECOVERY.md#启用-nas-清理)。同局域网副本仍需补充异地或离线备份。
- 从 NAS 拉取完整包并在本机隔离恢复的流程见 [备份恢复](BACKUP_RECOVERY.md)。

## 切换与对象存储迁移

- 使用 `tools/ops/cutover_nas.py` 从本地目录切换到 NAS 时，必须提供精确的源码与镜像 SHA-256，并在切换前完成完整检查点。原 `/srv/knowledgecenter/source` 先完整保留，回退材料写入 `private/nas-rollback-<时间戳>/`。
- [专项轮换](BACKUP_RECOVERY.md#模型与专项迁移回滚材料)只处理这类切换。运行满 30 天且有足够的成功备份日后，需用最新完整包完成隔离恢复，并逐项复核旧目录、清单和 NAS 原件。任一原件无法确认时保留现场。活动挂载、对象存储代次和通用备份均不在此范围内。
- 管理员亦可在「管理后台 → 存储空间」将原件迁移至阿里云 OSS V4 或 S3 兼容存储，或从对象存储迁回 NAS（迁回时使用 `source/.storage/generations/<迁移ID>` 新代次目录）。详见 [存储架构](../architecture/STORAGE.md)。
