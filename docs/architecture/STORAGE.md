# 原件、加密备份与存储迁移

知识库原件可使用现有 NAS / 本地目录、阿里云 OSS V4 或 S3 兼容存储。管理员在“管理后台 → 存储与备份”管理连接和迁移。现有环境默认继续使用 NAS；保存连接、测试连接均不切换原件位置。

## 范围与边界

- 当前文件、图文文章内嵌图片、回收站原件和 `.versions/<SHA-256>/original` 历史原件一起迁移；资料库身份标记也复制。助手附件仍随 PostgreSQL 备份。
- PostgreSQL、Qdrant 活跃数据不放对象存储。加密备份位置独立配置为本地、NAS 或对象存储；完整备份从当前存储导出原件，独立恢复无需原云服务在线。
- 一个系统级当前原件位置，覆盖所有用户资料库。迁移允许 NAS→对象、对象→另一连接、对象→原 NAS 挂载，返回时使用新代次目录，不覆盖旧副本。
- 对象 Bucket 必须预先存在；不创建 Bucket、不修改公开访问、ACL、生命周期或版本保留策略。支持标准区域服务 Endpoint，S3 可选 Path Style；不支持网站 Endpoint、加速域名、自定义网关路径、云厂商自动跳转及归档层自动解冻。
- 每个原件最大 50 MiB，迁移清单最多 200000 个文件。大批量实际速度、真实供应商配额/计费和网络稳定性需在用户目标上验证，合成验收不代替真实云验收。

## 权限与连接

只有已登录的人类管理员可调用 `/api/v1/storage`。写操作要求 Origin、CSRF、幂等键及必要的 expected_version，迁移开始/切换/取消还有明确确认。普通用户和 MCP 不能管理存储或获取凭据。

`vault.storage_connections` 保存配置和使用现有 VK 加密的 Access Key / Secret Key / 可选 Session Token。API 不回传这些字段；保存请求的幂等摘要使用服务器 HMAC，审计不保存密钥。机器密钥仍只注入主服务；VK 轮换和独立恢复覆盖存储连接。保险库紧急暂停也会阻止对象凭据解密。

默认 HTTPS 公网；明确勾选内网后允许私网和内网 HTTP，仍拒绝 link-local、元数据网络和公网 HTTP。DNS 解析结果固定到请求，保留原 Host/TLS 名称，禁止跳转和代理环境变量。网络或权限错误只返回有限错误码，不泄露签名头、密钥或供应商 XML。

连接测试在专用前缀 `probes/<随机ID>` 下写入随机合成文件，读回摘要、完整列举、分片上传/完成/中止、删除自己的测试对象并复核。失败不标为通过；中断可能保留测试对象，不能自动删除其他对象。目标连接当前版本必须测试通过才能开始迁移。使用中连接的地址/区域/Bucket/前缀不能直接改；另建连接后迁移。更换闲置连接地址要求重填凭据，避免旧凭据发往新目标。参与排队/运行备份的连接也不能编辑，使用中的备份目标地址不能原地更换。迁移参与连接不能编辑；凭据失效需取消该迁移、更新并测试连接，再重新发起。

## 持久化迁移

schema 0014 新增 public 的 `storage_bindings`、`storage_migrations`、`storage_migration_files` 及 vault 的连接表。数据库事务与全局 advisory lock 协调所有网页/MCP 原件写入、Worker 发布、清理及切换，不增加常驻服务。

1. 管理员选择已测试目标并确认，系统固定 source/destination，创建新的 `generations/<迁移ID>` 命名空间，持久暂停知识库写入和新导入任务；现有索引仍可检索。
2. 清点全部资料库，验证身份、当前原件与历史版本存在；忽略临时隐藏文件，拒绝路径越界、特殊文件、符号链接、不完整分页和失联来源。
3. 主服务分步复制，每次事务处理一个文件；目标不可覆盖，已存在相同摘要的对象可安全续接。当前原件/历史摘要必须匹配已有记录。每次网络写入后 GET 读回 SHA-256。
4. 再次逐文件读回源和目标并核对完整清单，进入“等待确认切换”，此时仍使用原存储且保持写入暂停。
5. 管理员确认后再次复核文件和清单，事务内切换绑定、递增资料库扫描代次并恢复写入。旧扫描/导入的代次及内容摘要仍受检查。

复制、校验、切换复核中可暂停；失败保存阶段和有限错误码，可以继续。取消清除写入围栏并保留目标已复制内容，不删除任何源文件。服务重启从持久状态继续；确认过的切换复核可以续接。状态及版本控制拒绝过期或重复的冲突操作。

**需要先暂停 NAS/云控制台等外部写入。** 应用围栏不能阻止外部客户端；源内容或清单变化会停止任务，但不提供跨两个外部存储的原子快照。已取消/已完成迁移的旧副本不自动清理、也不持续同步。要回退且保留新写入，应再次迁移，不直接翻转旧绑定。

## Worker、备份与恢复

Worker 继续只持有内部 Token。传统 NAS 根目录仍可通过只读挂载扫描；对象存储及返回 NAS 的新代次由主服务扫描/验证并通过带租约的内部下载提供原件。Worker 不拿到云密钥或任意 URL，也不直连数据库。未完成清单或离线存储不增加“缺失扫描”次数。

完整备份停写后用主服务的一次性容器运行 `storage_snapshot`，按当前绑定导出到新的 0700 暂存目录，校验当前/历史摘要，再与 SQL 和 Qdrant 一起加密归档；需要原件总大小加至少 1 GiB 空间。原件导出失败不得发布成功包，服务恢复也必须核对。应用状态会增加一个默认 NAS 绑定，不迁移或重写现有用户原件。

恢复默认清除对象绑定、取消未完成迁移并清除连接测试状态，只读取解包后的独立 source 目录。凭据保留密文并由独立恢复材料解锁；重新接入云位置仍需管理员测试和迁移，不会在演练中访问原云 Bucket。0014 有连接或迁移记录时禁止直接 downgrade。

## 签名依据与验收口径

实现依据 [AWS SigV4](https://docs.aws.amazon.com/AmazonS3/latest/developerguide/sig-v4-header-based-auth.html)、[阿里云 OSS V4](https://www.alibabacloud.com/help/en/oss/developer-reference/recommend-to-use-signature-version-4)、[OSS ListObjectsV2](https://www.alibabacloud.com/help/en/oss/developer-reference/listobjectsv2) 和 [OSS PutObject](https://www.alibabacloud.com/help/en/oss/developer-reference/putobject)。签名回归使用 AWS 完整公开向量及 [阿里云官方 SDK 的 V4 向量](https://github.com/aliyun/alibabacloud-oss-python-sdk-v2/blob/master/tests/unit/signer/test_v4.py)，额外核对 URL 编码与分页。开发 HTTP fixture 只代表合成 S3 协议端点，不代表已连接 MinIO、AWS 或阿里云账户。

临时凭据支持 OSS 的 `STS.` Access Key ID 与 SecurityToken，格式依据 [阿里云 STS CLI 文档](https://www.alibabacloud.com/help/en/ram/developer-reference/sts-cli-reference)。不自动调用 AssumeRole 或续期；到期后管理员更新凭据并重新测试。

## 独立加密备份目的地（0015）

`backup_destinations` 与原件 `storage_bindings` 独立。旧 NAS 环境默认继续 NAS；本地环境默认仅服务器。管理员可以共用一个已测试连接，也可以为备份单独配置 Bucket/前缀。`backup_tested_version` 记录当前连接通过分片测试；旧版本只有普通原件测试的连接需重新测试才能用于备份。

- 对象 key 为 `<连接前缀>/checkpoints/<系统随机ID>/<完整检查点文件名>.kcb`，与原件的 `generations/` 分开。只上传已完成、名称合法、非符号链接且具有 KCB1 标识的包，不上传 SQL 明文、暂存原件或恢复私钥。
- 服务端先流式计算本机 SHA-256。相同 key 已存在时读回比对，相同则复用，不同则报错。8–53 MiB 分片、最多 10000 片，单包上限 512 GiB；合并后必须完整 GET 读回摘要，不以 ETag 代替 SHA-256。内存不随整包大小增长。
- S3 Complete 使用 `If-None-Match: *`，OSS 使用 `x-oss-forbid-overwrite`。OSS 开启/暂停 Bucket 版本控制时不会执行该禁止覆盖条件，应保持项目专用前缀、唯一写者和随机检查点名；本项目不修改 Bucket 版本策略。直接通过云控制台改写文件无法由应用锁阻止。
- 分片失败只中止本次已知 UploadId；完成响应断流/HTTP 200 内嵌错误不自动重放。失败保持本机文件，管理员再次同步时先核对同名目标。进程被强杀可能残留未完成分片，由 Bucket 所有者按自己的生命周期规则处理。
- 自动云备份仅上传本次新包，避免每小时下载全部历史备份；失败的旧包由显式同步补齐。清理超过保留数量的本机旧包前再次核对目标，缺副本则额外保留并提示；不会因新包成功而删掉旧的未同步包。
- 配置保存不自动复制历史，也不删除旧目标。同步只覆盖服务器当前保留的检查点。服务器保留最近 24 份数据库包和 3 份完整包。NAS 经预演批准后保留 24 份数据库包和按日、按周选择的完整包。两端另保护最近 3 次成功升级前的完整包，云端生命周期独立管理。

`backup_jobs` 保存人工/定时任务及目标快照、结果、版本、时间和有限错误码。管理员请求只写数据库，不调用 shell、不持有 Docker socket。现有宿主 systemd 作业每分钟检查队列，每小时自动尝试一次，每日 UTC 19 时选择完整备份。错过每日时段且该时段没有完整包尝试时，恢复轮询后补一次，即使已经有小时 SQL 包。人工完整备份有维护窗口确认。宿主取得原有 `backup.lock` 后先清理带项目专用标签的残留备份辅助容器，再领取任务，证明前一宿主及其辅助执行已退出，旧 running 标为 interrupted，不自动重放同一次任务。排队可取消，运行中等待宿主收尾；配置和凭据在排队/运行期间受围栏保护。

一次性主服务容器负责解密云连接、上传/核验，宿主只接收无密钥的状态。主服务仍只读挂载本机备份目录，NAS 备份目录仍由宿主写入；五个常驻服务、机器密钥注入范围不变。恢复环境会将目的地重置到本地并取消旧任务，CLI 拒绝在 restore 环境发布或核验生产远端。

### 轮换与独立监测

[源码和应用镜像轮换](../../src/knowledgecenter/rollback_retention.py)读取加密备份的成功升级窗口。宿主安装器记录旧源码的压缩包摘要和实际运行的两个镜像 ID。轮换前验证整套材料与对应检查点，将保留清单和本批精确目标写入私有目录并同步。先按[仓库和标签](../../src/knowledgecenter/rollback_images.py)核对当前及停止的容器引用，逐项解绑，再按文件身份移除旧源码。中断后由运维人员重新预演，不自动重放。密文保留规则独立计算，多个升级可以共用一份完整包。主服务只读查看轮换状态，无法调用宿主 Docker。详见[运维手册](../operations/BACKUP_RECOVERY.md#应用回滚材料轮换)。

[专项轮换](../../src/knowledgecenter/special_retention.py)与应用轮换共用维护锁，另存私有状态。宿主用[运行时检查](../../src/knowledgecenter/special_runtime.py)核验前后模型镜像和只读权重，以断网推理确定可用性。[迁移检查](../../src/knowledgecenter/special_migrations.py)将成功报告、备份日、最新完整包、[离线恢复回执](../../src/knowledgecenter/restore_receipt.py)与当前挂载对应。核对通过的范围以目录和文件身份、摘要、镜像标签及存储绑定固定。[文件处理](../../src/knowledgecenter/special_files.py)在同文件系统内暂存，使用打开的目录描述符逐项复核，不跟随链接或跨挂载。中断后保留清单，仅允许人工核对剩余项。策略和操作见[专项轮换](../operations/BACKUP_RECOVERY.md#模型与专项迁移回滚材料)。

[保留算法](../../src/knowledgecenter/backup_retention.py)仅依赖标准库，在宿主维护锁中执行。只有备份完成、写入方恢复、目标读回且任务提交成功后才登记包并轮换。NAS 授权绑定实际 CIFS 挂载和身份标记。宿主清单 v2 只记录最近 3 次成功升级与备份的对应关系，以升级时间排序。记录可共用同一完整包。退出保护的包仍参与常规轮换。v1 已启用 NAS 的实例先保留旧名单，待[运维预演并确认迁移](../operations/BACKUP_RECOVERY.md#启用-nas-清理)。已登记的密文摘要、当前目录清单、升级凭据、新旧保护记录、策略日期和拟删除集合共同决定预演指纹。删除前验证整批摘要，再通过打开的目录逐份检查文件身份。未识别包不占名额，符号链接、硬链接、异常时钟和变更的候选阻止删除。恢复包与清理结果分别记录，完整步骤见[保留策略](../operations/BACKUP_RECOVERY.md#自动保留与升级保护)。

[健康监测](../../src/knowledgecenter/backup_health.py)在已有主服务内每分钟独立检查任务时间和宿主心跳。数据库只读取当前目标对应的结果，不用最近一条任务代替最近成功时间。生产环境可选沿用已启用的错误上报通道。公开探针只读进程内缓存，管理页面按会话授权显示详情。应用进程没有新的宿主写权限，整机中断需要独立的可用性监控。

分片实现依据 [S3 CompleteMultipartUpload](https://docs.aws.amazon.com/AmazonS3/latest/API/API_CompleteMultipartUpload.html)、[S3 条件写入](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html)、[OSS Multipart Upload](https://www.alibabacloud.com/help/en/oss/user-guide/multipart-upload) 与 [OSS CompleteMultipartUpload](https://www.alibabacloud.com/help/en/oss/developer-reference/completemultipartupload)。官方接口向量/合成 HTTP 验收与实际云账户验收分开记录。
