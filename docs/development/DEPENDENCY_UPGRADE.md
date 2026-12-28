# 依赖升级与验证记录

## 2026-12-22 逐项复核 12 个 Dependabot PR

基于公开仓库 [#16](https://github.com/Tabll/TroveDeck/pull/16) 合入后的 `26ca904`。按原 PR 编号记录，后续机器人重建分组时以包名与目标版本为准。

### 兼容更新

| 原 PR | 合入范围 | 本机隔离验证 |
| --- | --- | --- |
| [#1](https://github.com/Tabll/TroveDeck/pull/1) | Qdrant 1.19.2 → [1.20.4](https://github.com/qdrant/qdrant/releases/tag/v1.20.4) | 用 Linux amd64 旧容器生成两种索引，停机后在副本上升级。核对稠密和稀疏向量、精确计数、资料库与版本过滤、RRF 混合检索、纯稠密检索、增删、重启和原副本回退。两代 KCB1 合成检查点均在新版完成隔离恢复。 |
| [#6](https://github.com/Tabll/TroveDeck/pull/6) | PyMuPDF 1.28.2 → [2.3](https://pypi.org/project/PyMuPDF/2.3/)，同步锁定新增的 8 个传递包 | 在断网、只读、非 root 的 Linux Worker 里对比新旧解析子进程，原生文本、扫描页 Tesseract OCR、视觉页码及加密和损坏文档的错误码符合预期。 |
| [#7](https://github.com/Tabll/TroveDeck/pull/7) | App Store Server Library 3.1.2 → [4.0.0](https://github.com/apple/app-store-server-library-python/releases/tag/v4.0.0)，asn1 3.3.0 | 切换到 `verify_and_decode_transaction`，按 UUID 比较账户，在通知入库时转为字符串。使用真实 SDK 的结构化解码和合成响应验证续订、旧退款、错账户、错应用和环境拒绝，保留非法签名回归。没有连接 Apple 或发起支付。 |
| [#10](https://github.com/Tabll/TroveDeck/pull/10) | jsdom 30.1.2 → 31.3.0 | Node 26.11.1 下 111 项前端测试、vue-tsc、Vite 构建通过，完整 npm 审计 0 项告警。 |
| [#11](https://github.com/Tabll/TroveDeck/pull/11) 的 4 项 | Fragment KTX 1.9.2、Biometric 1.4.0、Coroutines Android 1.11.0、UI Automator 2.4.1 | Gradle 8.13 下完成单元、Lint、Debug、测试 APK 与未签名 Release 构建。API 36.1 独立模拟器通过 17 项普通测试和单独的设备认证测试。Gradle 设备运行插件下载遇到 Maven TLS 错误，改用 ADB 调用相同 AndroidJUnitRunner，使用合成预览与测试 PIN。 |

### 暂缓及重试条件

| 原 PR | 阻塞证据 | 重试条件 |
| --- | --- | --- |
| [#2](https://github.com/Tabll/TroveDeck/pull/2) Python 3.15.2 | 超出项目 `>=3.14,<3.15`，Torch CPU wheel 固定 cp314。[构建日志](https://github.com/Tabll/TroveDeck/actions/runs/50988334780/job/157412629072) 中 uv 仍选用 3.14.8，最终容器加载 `encodings` 失败。 | 同步更新 Python 约束、CI、锁文件和兼容的 CPU wheel，验证全部运行镜像。 |
| [#3](https://github.com/Tabll/TroveDeck/pull/3) PostgreSQL 19.0 | 全新临时卷写入 18.6 标记行，换 19.0 镜像检测到 `18/docker` 后拒绝启动。重新用 18.6 可读回原行。恢复工具目前支持 17 和 18。 | 准备跨大版本迁移、角色和权限核对、独立目标目录、备份恢复与回退演练。 |
| [#9](https://github.com/Tabll/TroveDeck/pull/9) TypeScript 7.1.2 | [类型检查失败](https://github.com/Tabll/TroveDeck/actions/runs/50988381015/job/157412782138)。本地用 vue-tsc 3.4.3 和 3.4.4 均复现 `ERR_PACKAGE_PATH_NOT_EXPORTED`，无法加载 `typescript/lib/tsc`。 | 等待兼容的 Vue 类型检查器，保持现有类型检查。 |
| [#11](https://github.com/Tabll/TroveDeck/pull/11) 的其余 5 项 | Kotlin Android 和 Compose 插件 2.5.0 [最低要求 Gradle 8.14](https://github.com/Tabll/TroveDeck/actions/runs/50966346221/job/157340809248)，项目为 8.13。Serialization JSON 1.13.0 带入 Kotlin 2.4 元数据，2.2.21 编译器拒绝。OkHttp 5.5.1 的 AAR 要求 compileSdk 37。单独升级 MockWebServer 会把单测使用的 OkHttp 也解析到 5.5.1，与正式包 5.3.0 分叉。 | 按 [Kotlin 兼容表](https://kotlinlang.org/docs/gradle-configure-project.html) 联动升级工具链，保持 HTTP 客户端与测试依赖一致。 |
| [#13](https://github.com/Tabll/TroveDeck/pull/13) Compose BOM 2026.12.00 | [AAR 校验](https://github.com/Tabll/TroveDeck/actions/runs/50966397227/job/157340979119) 要求 AGP 至少 9.1.0 和 compileSdk 至少 37，当前 8.13.2 / 36.1。 | 单独验证 AGP、SDK 和 Compose 迁移，复验原生应用与测试 APK。 |
| [#14](https://github.com/Tabll/TroveDeck/pull/14) tokenizers 1.0.0 | Transformers 5.27.1 要求 `>=0.23.1,<0.24.0`。Linux amd64 重新解析无解。 | 等待上游兼容版本，配套验证分词与向量结果。 |
| [#15](https://github.com/Tabll/TroveDeck/pull/15) Gradle 9.9.4 | [应用插件初始化失败](https://github.com/Tabll/TroveDeck/actions/runs/50966427396/job/157341080038)。AGP 8.13.2 使用的 `InternalProblems` 已在 Gradle 9.6 移除。 | 先选与 AGP 和 Kotlin 均兼容的 Wrapper，重新校验分发包哈希与全部构建。 |
| [#17](https://github.com/Tabll/TroveDeck/pull/17) mpmath 1.4.1 | SymPy 1.14.0 要求 `>=1.1.0,<1.4`。Linux amd64 重新解析无解。 | 等待 SymPy 放宽约束并复验模型镜像。 |

本轮未变更模型权重、数据库 schema、支付环境、许可证或线上服务。应用 90 个精确版本仅命中 [现有 Pillow 例外](GITHUB_CI.md#应用与模型依赖审计)，模型 45 项审计无告警，除独立 Torch wheel 外的 44 项冻结约束可共同解析。后端 487 项通过，出现本地 Qdrant 索引提示和 PyMuPDF 的 SWIG 弃用警告。已另外在真实容器上验证向量索引与 PDF 解析。升级现有部署请按 [向量索引维护步骤](../operations/DEPLOYMENT.md#qdrant-版本切换) 操作。


## 2026-12-22 公开仓库修复

基于公开仓库初始提交 `8ddc974` 核对 15 个 Dependabot PR。下列编号只适用于 Tabll/TroveDeck，后文的历史编号属于迁移前的仓库。

| 范围 | 变更及复核 |
| --- | --- |
| Actions 与应用（#4、#5） | 核对官方 tag 对应的完整提交，更新 setup-uv 10.4.2 与 setup-node 7.2.0。同步 uv 锁文件的兼容更新，包括 FastAPI 0.168.3、MCP 2.4.0、SQLAlchemy 2.1.10、Qdrant 客户端 1.20.1。82 项第三方依赖保留 [一条定期复核的例外](GITHUB_CI.md#应用与模型依赖审计)。 |
| Web（#8） | 更新 DOMPurify 3.5.1、Vite 8.4.4 和关联工具链。额外将传递依赖 parse5 锁定至 8.1.1，保持 Tiptap 核心和扩展同为 3.35.3。完整 npm 审计 0 项，类型检查与构建通过。此前的 [picomatch 公告](https://github.com/advisories/GHSA-fc5q-39xc-vjpf) 已于 2026-11-18 撤回。 |
| 模型（#12 的兼容替代） | Filelock 4.7.0、Transformers 5.27.1、Hub 2.8.0，补齐 kernels 0.19.3 与 tomlkit 0.15.3。SymPy 1.14.0 仍要求 mpmath 低于 1.4，保留 1.3.0。45 个冻结版本扫描无告警，例外为空，镜像内 `pip check` 通过。 |

**本地模型验证**。使用同一份固定 BGE-M3 权重与 Torch 2.14.1+cpu，在断网 Linux amd64 容器比较 Transformers 5.19.0 和 5.27.1。12 组固定中英文与混合文本的 token ID、稀疏键和 dense 排序相同，dense 与 sparse 最大绝对差异均为 0，最低余弦 1，超长输入限制通过。仅代表这些样本，未在生产环境切换模型或重建索引。

此阶段留待单独评估的升级及后续新增的 #17，见上方[逐项复核](#2026-12-22-逐项复核-12-个-dependabot-pr)。

## 2026-10-13 依赖统一升级

用户要求升级所有可兼容依赖并关闭被覆盖的10个Dependabot PR。只使用官方稳定版，保留严格类型检查、七项合并门禁和完整漏洞扫描；不采用预发行版本或扩大漏洞例外。

依赖大版本升级已合入主分支，PostgreSQL 18 迁移、表权限与检查点恢复均已通过隔离回归；后续依赖升级继续遵循锁文件与安全审计门禁。

## 版本与兼容性

| 范围 | 本次目标版本 | 处理 |
| --- | --- | --- |
| Python / uv | 3.14.8 / 0.13.0 | 开发、CI、主服务、Worker、模型统一；Python限定3.14系列 |
| Node | 26.11.1 | 仅构建和测试，无常驻Node服务；`.node-version`与CI一致 |
| SQLAlchemy / MCP | 2.1.4 / 2.3.0 | MCP改为显式请求上下文、类型化处理器与结果；授权仍在共享业务层 |
| Vite / Vue / Router | 8.3.4 / 3.5.43 / 5.4.0 | 更新锁文件，保持原网页与组件行为 |
| 图标 / jsdom / vue-tsc | @lucide/vue 1.55.0 / 30.1.2 / 3.3.13 | 移除已弃用的lucide-vue-next，使用官方后继包 |
| TypeScript | 6.0.3 | 7.0.2实际构建失败：vue-tsc仍依赖其未导出的`typescript/lib/tsc`；保留最新兼容6.x |
| Torch / Transformers / Hub | 2.14.1+cpu / 5.19.0 / 2.2.0 | 官方cp314 CPU wheel固定SHA-256，固定BGE-M3权重不变 |
| tokenizers / sentencepiece | 0.23.3 / 0.2.2 | 与模型完整约束共同解析 |
| mpmath | 1.3.0 | 最新1.4.1不满足SymPy 1.14.0的`mpmath<1.4`要求，不强行覆盖传递约束 |
| PostgreSQL / Qdrant | 18.6 / 1.19.2 | PG必须逻辑迁移到新目录；Qdrant 在核对时已是最新稳定版，保持原镜像 |

其余直接/传递依赖均由官方PyPI/npm重新解析并锁定。CI扫描器pip-audit 2.10.1、Gitleaks 8.30.1、actionlint 1.7.12和当前四个Actions在 2026-10-13 核对时均为稳定最新版，继续固定原哈希。

官方依据：[Python镜像版本](https://github.com/docker-library/python/blob/master/versions.json)、[Node发布](https://nodejs.org/dist/index.json)、[MCP迁移](https://py.sdk.modelcontextprotocol.io/migration/)、[Vue类型检查](https://vuejs.org/guide/typescript/overview)、[Lucide迁移](https://lucide.dev/guide/vue/migration)、[Vite迁移](https://vite.dev/guide/migration)、[Transformers迁移](https://github.com/huggingface/transformers/blob/v5.19.0/MIGRATION_GUIDE_V5.md)、[PostgreSQL镜像](https://hub.docker.com/_/postgres)。TypeScript例外来自本机真实构建失败；不通过删除vue-tsc绕过检查。

## 已完成的本机验证

- 独立Python3.14与PostgreSQL18：82项后端回归通过；原15439预览数据库与数据保留。22项前端测试、TypeScript检查、Vite8构建、11项CI工具回归通过。
- MCP通过真实临时HTTP服务验证legacy和auto协议、两客户端并发范围隔离、结构化成功/失败、幂等重放、缺少幂等键拒绝和撤销后401；测试仅在合成库签发临时令牌。
- 应用冻结清单、模型43个精确pin、npm锁文件扫描均无已知漏洞；旧14项模型告警不再出现，例外清单已清空。扫描错误或新增告警仍阻断。
- 三个应用/模型linux/amd64镜像构建完成。模型用同一套校验过的离线BGE-M3权重对比12组中英文、数字及混合文本：token IDs、稀疏键、dense检索排序全部相同，dense最大差异`1.0431e-7`、sparse最大差异`2.0862e-7`、最低余弦`0.9999999999997298`，长度限制通过。这是固定样本兼容性验证，不是大规模检索质量基准。
- 真实17版本NAS加密检查点恢复到18成功：1份原件/2个活跃向量、schema0007、平衡分录、旧授权撤销及独立保险库恢复；未读取凭据明文。报告`.local/recovery/kc-restore-8941e333cb9b/report.json`，6.449秒不是灾难RTO。
- 合成17→18迁移验证行摘要、角色/口令哈希、成员关系、数据库/表/schema/默认权限与所有者一致，主应用仍无vault访问权限。工具`tools/ops/verify_postgres_upgrade.py`可复验。

## 部署与恢复步骤

本节记录已完成的 17→18 一次性迁移顺序，不是当前库可直接重跑的更新流程。源版本/目录保护会拒绝再次执行；日常更新见 [DEPLOYMENT](../operations/DEPLOYMENT.md)。

1. 先构建、测试、扫描并提交受保护PR。使用`docker save --platform linux/amd64`导出三个`:deps`镜像与官方`postgres:18.6-alpine`，核对SHA-256后载入服务器，再逐一核对所有标签Architecture；此时旧服务继续运行。普通save可能夹带Mac测试缓存的ARM镜像。
2. 运行`verify_nas_backup.py`生成并验证最近一小时内完整检查点。升级脚本持有现有`backup.lock`，避免定时备份读取半迁移状态。
3. `upgrade_postgres18.py --apply --release <staging-dir>/knowledgecenter-release.tar.gz --release-sha256 <已验证摘要>`仅限原17/schema0007，目标`data/postgres18`必须不存在。停止主服务/Worker，保存私有SQL、角色和应用归档，保留旧`data/postgres`与旧镜像。
4. PG18挂载`data/postgres18:/var/lib/postgresql`，其数据位于`18/docker`。恢复带`--create`的数据库及权限/角色，并逐表摘要核对，再启动模型和应用。不能把17旧目录直接挂给18。
5. 新应用启动前失败可恢复旧目录/镜像；一旦重新开放写入，失败必须保留18的新数据，禁止自动切回过时17数据。脚本检测已有18目录时不会重放，先读`reports/dependency-upgrade.json`及对应private阶段目录。
6. 复验HTTPS、静态资产、五服务、真实调度和检索；再生成18全量检查点并隔离恢复。备份manifest新增`postgres_major`，恢复工具默认匹配17/18；旧包缺字段按17处理，显式`--postgres-major 18`只允许向上演练。
7. 升级后的旧目录、逻辑导出和独立权限修复材料按[专项迁移退役规则](../operations/BACKUP_RECOVERY.md#模型与专项迁移回滚材料)分别计算观察期。当前 PostgreSQL 数据目录和共享的官方数据库镜像不参与清理。

迁移期间生成的SQL和角色文件含业务密文/口令哈希，仅保留服务器private目录，0600/0700，不进入Git。没有新增常驻服务、生产测试MCP授权或调整其他容器/Nginx/NAS权限。

## Dependabot PR对应

本次升级合入后已关闭：#3 Python基础镜像、#4 Vite、#5 Router、#6旧图标包迁移、#7模型小版本组、#8 Transformers、#9 Hub、#10 PostgreSQL、#12 SQLAlchemy、#13 MCP。#7中的mpmath1.4.1因上游约束保留1.3.0，其余由新模型约束覆盖，不能单独合并旧分组。分支已清理并保留恢复包；不关闭或忽略未来尚未覆盖的更新。

## 后续依赖维护流程

1. 先清点运行时、直接/传递依赖、基础镜像、Actions 与扫描器。核对官方稳定发布和兼容说明，记录核对日期；不把本页的“最新”当作长期版本上限。
2. 同步声明与冻结结果：pyproject/uv.lock、web/package-lock、模型 requirements/constraints、Dockerfile/Compose、CI 版本文件与摘要。使用干净的解析环境，保留完整审计清单。
3. 在独立回归库测试；破坏性升级补协议/权限/类型/加密/恢复验证，模型比较同权重数值及检索排序，数据库大版本先做逻辑迁移与角色/ACL 演练。
4. 原有 TypeScript/vue-tsc 和 mpmath/SymPy 限制每次重新验证；上游兼容后才提高，不忽略约束或删掉类型检查。新漏洞不能自动加入旧基线。
5. 受保护 PR 检查通过后合并；部署前检查点与明确回退边界，部署后核对实际运行镜像和恢复。只改仓库不算线上升级。
6. 逐个核对开放 Dependabot PR 的包、版本和分组差异，只关闭已覆盖/被替代项，记录理由；未覆盖项保留。核对源提交后清理关闭 PR 的分支，最后回到 main。

实际结果写新日期报告，并更新 CONTEXT、相关 runbook 与 TODO；不要改写上面这次升级的历史测量值。

## 2026-10-22 助手发布时的定向安全修复

PR #39 的新扫描发现 certifi 2026.7.22 与 Pillow 12.3.0 的9项告警，分别升级锁定为2026.10.19和13.0.0；仅这两个包的版本变化，Pillow声明同步为`>=13,<14`，没有扩大告警例外。依据为 [certifi官方通告](https://github.com/certifi/python-certifi/security/advisories/GHSA-6q48-6c7w-9gw2) 和 [Pillow 13发布说明](https://pillow.readthedocs.io/en/stable/releasenotes/13.0.0.html)。新版本移除若干旧API，项目图片处理使用RGB标准化路径，仍须以本次冻结环境的图片、正文归档和恢复回归确认兼容；实际检查与发布结果另记录2026-10-22报告，不沿用旧扫描结论。

独立 `.local/venv-release-20261022` 与既有专用回归库已完成完整196项后端回归，包含图片和恢复路径；完整冻结清单重新审计无已知漏洞。未替换18051预览的原Python环境；GitHub及正式发布结果随后另行核对。

## 2026-10-24 外观发布时的安全修补

PR #56 门禁发现既有 undici 8.11.2、filelock 4.1.1 与 setuptools 84.0.0 的新收录告警，分别定向锁定为 8.12.3、4.2.1、84.1.0。依据为 [undici 官方修复](https://github.com/nodejs/undici/releases/tag/v8.12.2)、[filelock 官方发布](https://github.com/tox-dev/filelock/releases/tag/4.2.1) 和 [setuptools 官方通告](https://github.com/pypa/setuptools/security/advisories/GHSA-xmj3-9gf7-h52w)。仅这三个包变化，不扩大空白告警基线。

前端修复属于测试依赖；模型修复需重建现有 kb-models 镜像并验证同权重的 token、dense/sparse 结果与检索排序。Torch、Transformers、BGE-M3 权重和索引集合保持原版本。普通应用安装器只负责主服务/Worker；模型按独立 checkpoint/互斥锁、旧镜像回退标签和健康等待步骤更新同一个现有容器，不新增服务。

## 2026-11-18 picomatch 告警核对

Dependabot 曾提示锁定的 `picomatch` 4.0.7 受 [CVE-2026-112366 / GHSA-fc5q-39xc-vjpf](https://github.com/advisories/GHSA-fc5q-39xc-vjpf) 影响（不可信重复 extglob 可能导致 ReDoS）。核对时上游尚未发布修复版本，主分支 `npm audit` 门禁状态与 GitHub 告警应分别保留跟踪。

实际依赖图包含Vite、vue-tsc与Vue Router工具链；不能仅依赖package-lock的dev标记判断发布暴露面。用当前配置进行不写dist的内存构建，422个产出模块中没有picomatch；生产只交付静态资源与Python服务，没有Node/Vite常驻进程或用户可控glob构建入口。这是当前版本的产物核对，不代表上游漏洞已解决。

证据 `.local/qa/subscriptions-20261117/picomatch-bundle.json`。保留告警，不dismiss，不增加漏洞例外；上游修复可用后更新锁文件、重跑前端测试/构建与完整审计。若后续引入运行时glob或服务端Node，需要重新评估暴露面。
