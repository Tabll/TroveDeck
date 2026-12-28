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
- 宿主机按[保留策略](#自动保留与升级保护)轮换已登记的包。NAS 首次启用自动清理或从旧版保护名单切换到最近 3 次升级时都需要先预演。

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

## 自动保留与升级保护

轮换在宿主机的 `backup.lock` 内执行。新检查点完成加密、写入、目标读回、服务恢复并成功提交任务后，才允许进入清理。失败、排队、取消、仅同步副本和空轮询都不会触发清理。清理失败保留已经成功创建的备份状态，另行告警。

| 位置 | 数据库包 | 完整包 |
| --- | --- | --- |
| 服务器 | 最新 24 份 | 最新 3 份 |
| 已启用清理的 NAS | 最新 24 份 | 最近 7 个 UTC 日期各保留最新一份，再往前按 4 个 ISO 自然周各保留最新一份 |
| OSS / S3 | 存储端管理 | 存储端管理 |

- 每个时间段只从已有包中选取，缺失日期不会凭空补齐。周从周一开始，第一周截至每日窗口的前一天。NAS 额外保留服务器仍持有的包，防止下一次同步重新上传。服务器与 NAS 各自额外保护最近 3 次成功升级前的完整包。与常规保留重合或多次使用同一个包时，文件只保留一份。对象存储的本机旧包须在当前连接读取同名对象并核对大小和 SHA-256，缺副本时保留。工具不删除云端对象。
- 服务器用 `private/backup-retention.json`（`0600`）登记包名、密文 SHA-256、保护名单和启用清理的 NAS 身份摘要。新包自动登记。未登记的包不能占用保留名额或进入删除集合。禁止手动编辑目录清单以释放空间。保管升级凭据和清单时按私有运维资料处理。
- [更新脚本](DEPLOYMENT.md) 要求常规升级传入 `--protect-checkpoint`，核对一小时内已验证的升级前完整包。数据库迁移自动执行同一检查。确认旧标签指向实际运行的应用镜像后，写入 `private/application-before-*.checkpoint`，记录包名、密文摘要和 `pending` 状态。服务就绪、数据库版本、运行镜像及安装报告均通过，且旧源码和镜像标签读回一致后，原子写入 `success`、源码 SHA-256 和两个旧镜像 ID。
- 按成功升级的 UTC 时间排序。同一天升级多次分别计算。第 4 次成功后，最早一次的包退出额外保护，在下次成功备份后的轮换或已确认的运维清理时按常规规则处理。运维报告中的引用不会延长期限。[应用回滚材料](#应用回滚材料轮换)使用同一名单，独立记录执行结果。小型升级凭据继续作为核对依据。
- 最新升级仍为 `pending` 时，备份可继续生成，轮换会停止并报清理失败。先核实安装、数据库迁移与服务状态，确认是否已恢复到可用版本。不要盲目重放安装或手改状态。后续受保护的升级验收成功后可以恢复轮换，未成功的尝试不占名额。
- 加密包清理仅识别标准 UTC 文件名的 `.kcb`。候选需通过 KCB1 结构检查、清单摘要和文件身份复核。宿主没有解密私钥，结构校验与副本比对不能代替离线解密恢复。挂载、身份、摘要、保护记录异常或没有 26 小时内的完整包时停止清理。轮换期间会阻止修改备份目标和对应连接。轮换超过 30 分钟仍未结束时告警。文件系统不能跨两处原子删除，一旦中断要先重新盘点。绝不递归清目录，也不碰原件或临时文件。

### 启用 NAS 清理

新实例和旧版已启用 NAS 轮换的实例使用同一套预演和确认命令。旧版清单（v1）在确认之前继续沿用已有保护名单并追加新升级包。首次切换时，旧式凭据按其时间导入。更早没有凭据的历史版本仅在这次预演中按源码归档时间匹配此前最近的完整包。它是历史推断，需要核对。新清单（v2）保留最近 3 次对应关系，后续轮换不会从旧归档重新推断。仅使用本地或对象存储且未启用 NAS 清理的实例在轮换时按已有升级凭据切换本机策略。

先确认项目独占的备份共享、实际 CIFS 挂载和身份标记。按照上面的步骤新建完整包并运行 `verify_backup.py`。确认最近一小时内的完整包和当前目标一致，没有正在运行或排队的备份。在受限终端运行以下命令，使用实际安装根目录代替示例路径。

```sh
umask 077
export KC_ROOT=/srv/knowledgecenter
python3 tools/ops/remote.py tools/ops/manage_backup_retention.py --sudo \
  --script-arg=--root --script-arg="$KC_ROOT"
```

默认只读预演，输出汇总和本次 `fingerprint`。核对两端预计删除数量、保留数量、保护数量和 `unmanaged`。`upgrade_limit` 为 3，`upgrades` 为本次实际选出的升级次数，`released` 为退出保护的旧包数。退出保护后仍落在日、周或服务器保留范围的包不会删除。仅当完成独立核对后，将该指纹填入 `KC_REVIEWED_PLAN`。执行命令会立即清理并为当前 NAS 启用后续自动轮换。

```sh
python3 tools/ops/remote.py tools/ops/manage_backup_retention.py --sudo \
  --script-arg=--root --script-arg="$KC_ROOT" \
  --script-arg=--apply --script-arg="${KC_REVIEWED_PLAN:?missing reviewed fingerprint}"
```

首次纳管默认仅接受当前目的地和版本的成功任务。任务队列上线前的 NAS 独有包需要额外核对目录用途、旧版发布记录和文件时间。确认该批包属于项目后，方可在预演与执行两条命令中同时追加 `--script-arg=--legacy-before --script-arg="$KC_LEGACY_CUTOFF"`。该参数使用 UTC 格式 `YYYYMMDDTHHMMSSZ`，不得晚于最早的已知任务包。纳管还要求文件时间与包名相符，且最迟在生成后一天内。来源不明时不要使用此选项。日常任务不会自行纳管历史文件。

清单、升级凭据、日期或目标变化后需重新预演。执行后再跑只读预演，核实两端清理数和 `released` 归零、`upgrade_review` 为 `false`、受保护包仍可读，并查看下次定时任务结果。v2 清单不能直接交给 v1 代码写入。回退应用时继续使用兼容 v2 的宿主轮换工具，若需恢复旧版宿主脚本，先暂停清理并核对现有备份。切换到其他 NAS 时旧授权不通用，需先离线留存旧清单并核对两个目标中的保护包。不要通过清空清单或伪造身份标记绕过检查。

### 应用回滚材料轮换

每次成功升级在宿主机保留一套材料，最多 3 套。与完整加密包共用 v2 清单中的升级时间。两次升级共用一份完整包时仍分别保留两套应用材料。每套包含以下内容。

| 材料 | 校验依据 |
| --- | --- |
| `private/application-before-<UTC>.tar.gz` | 单链接的私有普通文件，核对压缩包摘要、gzip 完整性、归档成员和项目入口，不解压到磁盘 |
| `knowledgecenter/service:rollback-<UTC>` 和 `knowledgecenter/worker:rollback-<UTC>` | 按仓库和完整时间戳匹配两个标签，核对各自完整镜像 ID |
| 对应的完整加密包 | 按升级记录定位。切换名单或删除前核对本机和当前 NAS 的 KCB1 结构与摘要。对象存储由一次性容器对受保护副本读回校验 |

每次成功创建数据库包或完整包后，宿主在同一把维护锁中先检查应用回滚材料，再轮换加密包，最后重新核对并清理旧标签和源码。已由新版安装器完整登记的实例自动执行。当前应用标签和其他发布标签均在范围外。模型、数据库大版本迁移和 NAS 切换遵循[专项策略](#模型与专项迁移回滚材料)。停止的容器也参与引用检查。容器直接引用的标签和被引用镜像的最后一个标签不能删除。多个时间戳指向相同镜像时只解除过期标签。禁止按镜像 ID 强删或使用全局 prune。实际释放空间应在共享层去重后测量。

#### 存量核对和中断恢复

先确认 `KC_ROOT` 为目标实例根目录。完成一次成功的备份轮换，使 v2 清单包含最新成功升级。旧版 NAS 清单先按[上节](#启用-nas-清理)迁移。确认近 26 小时有完整包、所需副本可读、没有其他人同时改动应用标签或私有目录。执行期间不要安排其他升级。

1. 首次纳管旧版材料时先只读预演。未提供 `--adopt-legacy` 的日常任务不会自行删除未登记的旧归档。启用该选项前，核对历史部署记录和目录用途。有完整 3 套保留材料时，早于窗口且没有升级凭据和镜像的旧式源码归档可纳入这次清理。仅剩一个标签的残缺组会阻止清理。

```sh
python3 tools/ops/remote.py tools/ops/manage_rollback_retention.py --sudo \
  --script-arg=--root --script-arg="$KC_ROOT" --script-arg=--adopt-legacy
```

2. 对照 `upgrades`、`archives_removed`、`archive_bytes`、`tags_removed`、`legacy_tags`、`pending` 和 `resume`。首次纳管旧版 `before-<小写英文标识>-<12 位提交前缀>` 标签时，逐一确认属于更早的常规应用发布，且同仓库另有非回滚标签保留该镜像。只对核实过的旧提交，在预演与执行命令中同时追加 `--script-arg=--legacy-revision --script-arg="$KC_OLD_REVISION"`，多个提交重复传入。日常任务不扫描这些提交来推断升级次序。
3. 确认 `review` 为 `false`、范围正确后，将同一组选项预演产生的指纹填入 `KC_ROLLBACK_PLAN`。清单、标签、文件身份、凭据或目的地变化时重新预演。

```sh
python3 tools/ops/remote.py tools/ops/manage_rollback_retention.py --sudo \
  --script-arg=--root --script-arg="$KC_ROOT" --script-arg=--adopt-legacy \
  --script-arg=--apply --script-arg="${KC_ROLLBACK_PLAN:?missing reviewed fingerprint}"
```

4. 再次只读预演，确认两种删除数均为零、服务和 Worker 仍使用正确的镜像、配套备份仍可读。常规复核与中断恢复可省略 `--adopt-legacy` 及旧提交参数。每次确认必须使用对应预演的新指纹。

私有清单 `private/rollback-retention.json`（`0600`）保存已核实的保留材料。实际删除前先将本批精确目标写入 `retiring` 并同步目录，再按标签调用 `docker image rm --no-prune`，最后通过已打开的目录逐个复核文件身份并删除。中断后自动任务不会重放，后续升级也会暂停。先核对最后成功升级、当前运行镜像与未完成清单，再重新预演。只允许已记录的批次出现已删除项，任何未知缺项、变更或异常引用都须先排查。不要手改清单、覆盖凭据或强制删镜像。

恢复时核实与目标升级对应的源码、两个镜像及数据版本。数据库迁移后的新写入需要先保护，再按[灾难恢复顺序](#灾难恢复顺序)协调恢复。只回退镜像可能导致数据不兼容。应用回滚材料保存在宿主机，本机磁盘损坏仍需异地恢复方案。

### 模型与专项迁移回滚材料

[专项轮换工具](../../tools/ops/manage_special_retention.py)在应用材料轮换之后使用同一把 `private/backup.lock`。只在成功创建数据库包或完整包后自动运行。首次发现历史记录只标记待核对，管理员需先预演并确认。应用的最近 3 次升级窗口不改变下表的保留期限。

| 范围 | 保留与清理条件 |
| --- | --- |
| 模型运行镜像 | 保留当前运行镜像和最近一次成功切换前、经隔离推理验证的一个镜像。沿成功记录核对前后镜像 ID、时间、标签及当前容器。首次登记、版本或权重清单变化时，以旧镜像 ID 和只读权重在无网络、限资源的临时容器内校验 1024 维稠密向量与稀疏向量。失败时保留所有候选并告警 |
| PostgreSQL 17 → 18 | 仅处理已停止的 17 数据目录与对应的逻辑导出、角色文件、校验记录及旧应用归档。核对升级完成、数据及权限一致、写入已启用、当前 18 主版本和实际挂载。权限修复的材料按自身成功时间单独计算 |
| 本地原件切到 NAS | 只处理切换脚本登记的旧应用、配置、清单与原本地原件目录。核对开机激活、两个服务的当前绑定和 NAS 身份。旧文件须与迁移清单、NAS 现有同路径文件的大小和摘要逐项相符，遇到仅本地存在、已更名或已变化的内容就停止 |

每项迁移必须同时满足以下条件。

1. 成功报告距今至少 30 × 24 小时，且报告完成后至少有 30 个不同 UTC 日期存在成功的数据库或完整备份。一天多次只计一次，失败、中断、同步和没有记录的日子不计。这是累计有运行证据的天数，不代表连续在线时长。
2. 当前备份目标的最新完整任务成功，完整包为本机最新包，生成未超过 26 小时，已在 v2 清单登记，时间晚于迁移。核对服务器与配置的目的地，NAS 还要匹配挂载身份。对象存储通过应用读回副本。
3. 待清理项已通过下述最新完整包的隔离恢复验收。换包、绑定改变、材料变化、挂载异常、并发迁移、目录被容器引用或恢复环境都会阻止使用原批准结果。后到期的项目需要另行验收。

#### 登记模型更新

变更前保留旧模型镜像的完整 ID，并建立 `knowledgecenter/models:rollback-<UTC>` 标签，UTC 采用 `YYYYMMDDTHHMMSSZ`。切到新镜像后，先核对实际 ID、服务健康和推理结果，在一小时内用服务器上的部署根目录 `KC_ROOT` 和完整标签 `MODEL_ROLLBACK_TAG` 登记。普通应用更新无需此步骤。

```sh
python3 tools/ops/remote.py tools/ops/manage_special_retention.py --sudo \
  --script-arg=--root --script-arg="$KC_ROOT" \
  --script-arg=--record-model --script-arg="$MODEL_ROLLBACK_TAG"
```

登记只生成一次成功切换记录。首次接管历史记录时核实每次切换的前后镜像、时间和实际用途，使用下节不带 `--receipt` 和 `--defer` 的预演与确认。后续成功备份会自动验证新回退版本并移除窗口外的已登记标签。缺少前一版、未登记的回退标签、升级链断裂或容器仍引用待移除镜像时，停止并核对。模型权重、业务向量集合、通用数据库镜像、当前应用和其他发布标签均不在清理范围内。迁移专用镜像标签还必须匹配迁移记录中的原始 ID。

#### 用最新完整包验收并启用清理

1. 先按[隔离环境恢复验收](#隔离环境恢复验收)取得最新完整包，核对密文摘要。使用匹配其数据库结构的已验证本地服务镜像。`CHECKPOINT` 为本机完整包，`SERVICE_IMAGE` 为本机镜像，回执使用未占用的新文件名。恢复密钥只留在隔离环境。

```sh
umask 077
mkdir -p .local/recovery
uv run --frozen python tools/ops/restore_checkpoint.py \
  --checkpoint "$CHECKPOINT" --current-data --service-image "$SERVICE_IMAGE" \
  --receipt-out .local/recovery/current-drill.json
```

2. 核对私有验收报告。只有当前数据恢复、业务检查、外部动作隔离和临时容器、网络、卷回收都成功，才生成 `0600` 回执。核对后按本次报告的准确位置清除解密工作目录。回执记录密文 SHA-256、数据库大版本、结构版本、存储类型、时间和通过项。它是管理员经受控通道交接的验收记录，信任依赖传送者及文件权限。只将此小文件通过已验证的 SSH 连接送到目标实例，在 `$KC_ROOT/private` 中以管理员所有、`0600`、不覆盖的方式保存。不要传输密钥、解密目录或详细报告。
3. 令 `RECEIPT` 为该服务器上回执的绝对路径。先用相同参数只读预演，核对保留的模型数、拟移除标签、迁移组、目录和文件字节数。`observing` 表示未满观察期，`awaiting` 表示已到期待验收。将本次输出的 `fingerprint` 填入 `FINGERPRINT` 后确认。

```sh
python3 tools/ops/remote.py tools/ops/manage_special_retention.py --sudo \
  --script-arg=--root --script-arg="$KC_ROOT" \
  --script-arg=--receipt --script-arg="$RECEIPT" --script-arg=--defer

python3 tools/ops/remote.py tools/ops/manage_special_retention.py --sudo \
  --script-arg=--root --script-arg="$KC_ROOT" \
  --script-arg=--receipt --script-arg="$RECEIPT" --script-arg=--defer \
  --script-arg=--apply --script-arg="$FINGERPRINT"
```

4. `--defer` 仅登记已验收且到期的项目，下一次成功创建数据库包或完整包后复核并清理。若下一包就是新的完整包，需要重新恢复验收。建议在每日完整包生成后、下次数据库备份前完成登记。有待清理的旧模型标签时先独立核对模型。确需当场执行时，两条命令均去掉 `--defer` 并重新预演。完成后去掉 `--receipt`、`--defer` 和 `--apply`，确认预演不再选择已处理材料、模型回退版本可用、当前服务与挂载正常，检查下一次轮换。

#### 专项清理中断

`private/special-retention.json` 保存受保护的模型、验收范围、精确清单和已处理记录。启动清理前先持久化 `retiring`，将固定目录原子移入同一文件系统的私有暂存区，复核挂载、完整包及每个文件身份后按项处理。出现异常时不会自动重放。保留成功报告、启用标记和清单。不得手改清单、手删暂存目录或全局清理 Docker。

确认上次操作实际结果和剩余项目后，用上述工具加 `--script-arg=--resume` 重新预演，确认仅含上批剩余项目，再带同样选项和新 `--apply` 指纹执行。若完整包已更新，先为新包完成隔离恢复，再给两条命令均附带新的 `--receipt`。不能同时使用 `--resume` 和 `--defer`。核对未完成批次前，安装器会阻止下一次应用升级。

## 中断告警

主服务在生产模式每分钟独立读取数据库任务和宿主心跳。只统计当前目的地版本。同步副本不算新备份，完整包包含 SQL，单独成功的 SQL 包无法消除完整备份失败。定时器在每日 UTC 19 时创建完整包。如果整段停机导致错过时段，恢复后首次轮询补一次完整包，可能在白天产生短暂停写。已有失败或中断尝试时不会在同一时段反复停机重试。

| 条件 | 首先核对 |
| --- | --- |
| 超过 5 分钟无定时器心跳 | 检查定时器、Docker 和维护锁。运行中的备份或轮换改用各自超时判定。首次安装缺少心跳文件时给第一轮询 90 秒宽限 |
| 排队超过 10 分钟或运行超过 30 分钟 | 检查一次性服务及辅助容器是否仍在执行，先确认结果再重试 |
| 数据库超过 2 小时或完整包超过 26 小时未成功，或当前目标无相应记录 | 检查最近任务、系统时间、主机开关机记录、NAS 挂载和目标容量 |
| 失败、中断、时钟异常或清理未完成 | 核对服务恢复情况、目标身份、升级凭据和摘要，尽量保留现场 |
| `rollback_failed` | 应用材料核对或清理失败、超过 30 分钟未结束、成功报告超过 2 小时、必要状态缺失或损坏。核对升级凭据、回滚标签、容器引用与配套数据，按[中断恢复](#存量核对和中断恢复)处理 |
| `special_acceptance_required` | 至少一组专项材料已满观察期，尚无匹配的有效验收。核对最新完整包并[隔离恢复](#用最新完整包验收并启用清理)，不能仅凭时间移除 |
| `special_failed` | 专项检查或清理失败、运行超过 30 分钟、成功或首次待核对状态已超过 2 小时，或必要报告缺失、损坏。检查模型、升级记录和挂载，按[专项清理中断](#专项清理中断)核对 |

管理员从网页提示进入“管理后台 → 存储与备份”，可查看两种成功时间、心跳、轮换结果及最近 90 天内恢复的上一次完整包长间隔。查看宿主服务、定时器和引导日志时统一时区，对比关机、开机时间和时钟跳变，再核对任务表中是否有尝试。连续几天没有任务记录时，先排查整机停机和定时器，不要仅按 NAS 写入失败处理。

```sh
systemctl is-active knowledgecenter-backup.timer
sudo journalctl --list-boots
sudo journalctl --utc -u knowledgecenter-backup.timer -u knowledgecenter-backup.service --since '48 hours ago'
```

主服务按告警状态变化记录 `backup_alert` 和 `backup_recovered`。已启用 Sentry 时只上报白名单告警码，不传文件名、连接、路径或时间明细。整机离线时站内进程无法实时通知。可从独立主机用现有可用性监控每分钟请求 `GET /healthz/backup`，连续多次超时、连接失败或 `503` 后通知运维，恢复 `200` 后解除。完整备份会短暂停止服务，外部监控应留足维护宽限。该探针只返回状态，不作为容器存活检查。

定期将验证过的完整包和必要的数据库包复制到独立故障域或离线介质。先在目标读回密文并核对 SHA-256，再在隔离环境演练恢复。单独保管恢复材料，避免备份与私钥同时丢失。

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
