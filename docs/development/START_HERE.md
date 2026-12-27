# 开发起步

先读 [README](../../README.md)、[CONTEXT](CONTEXT.md)、[TODO](../../TODO.md) 和对应模块。开发流程见 [CONTRIBUTING](../../CONTRIBUTING.md)，生产操作见 [部署](../operations/DEPLOYMENT.md)。下面的命令在项目根目录执行；本机预览、回归和生产是不同环境。

## 选择 Python 和 Node

基准版本由 `.python-version`、`.node-version`、`pyproject.toml` 和锁文件定义：Python 3.14.8、uv 0.13.0、Node 26.11.1。新克隆使用自己的项目环境，不借用其他目录的虚拟环境。

当前这台 Mac 已有项目工具；在当前终端设置后再运行下面的命令：

```sh
export PATH="$PWD/.local/dependency-tools/bin:$PWD/.local/runtime/node-v26.11.1-darwin-arm64/bin:$PATH"
export UV_PYTHON_INSTALL_DIR="$PWD/.local/python"
export UV_PROJECT_ENVIRONMENT="$PWD/.local/venv-deps"
uv --version
node --version
uv run --frozen python --version
```

这些路径不随 Git 分发。新电脑先安装上述工具，不设置不存在的本机专用路径；默认使用新克隆的 `.venv`。这台 Mac 残留的旧 `.venv` 是历史 Python 3.12 环境，不能当成最新验证环境。同步锁定依赖与网页产物：

```sh
uv sync --frozen --all-extras
npm ci --prefix web
npm run test --prefix web
npm run build --prefix web
```

## 回归数据库隔离

**pytest 会 TRUNCATE 选中的全部业务表。不要直接运行默认 pytest，也不要在本机用新版测试 Compose 的默认项目覆盖既有 PG17 tmpfs 预览。**

| 用途 | 容器 / 端口 | 数据库 |
| --- | --- | --- |
| 既有 18042 预览 | knowledgecenter-test-db-1 / 15439，PG17 | kc_test，保留当前合成数据 |
| 新版回归 | knowledgecenter-dependencies-db-1 / 15440，PG18 | 每个任务显式创建 kc_test_<后缀> |
| CI | 一次性 GitHub runner / 15439，PG18 | kc_test，随该 runner 清理 |

开始前检查 Docker context 和两个容器的用途；下面只用于本机专用回归容器。若它已被其他回归任务使用，先协调，不能并发清空同一库。

```sh
docker context show
docker ps --format '{{.Names}} {{.Ports}}'
KC_TEST_PORT=15440 docker compose -p knowledgecenter-dependencies -f deploy/compose.test.yml up -d --wait
docker exec knowledgecenter-dependencies-db-1 createdb -U kc_test kc_test_local_validation
```

`createdb` 仅执行一次；数据库已存在时先确认归属，复用自己的库或换唯一后缀，不删除不明数据库。新镜像/大版本不能未经核对重建仍在使用的 tmpfs 容器。运行回归时三项配置必须匹配：

```sh
export KC_TEST_DATABASE=kc_test_local_validation
export KC_TEST_PORT=15440
export KC_TEST_DB_CONTAINER=knowledgecenter-dependencies-db-1
uv run --frozen pytest -q
uv run --frozen ruff check src tests tools/ci
python3 -m unittest discover -s tools/ci/tests -v
```

命名只允许 `kc_test` 或 `kc_test_[a-z0-9_]{1,40}`；端口只允许 15439/15440，容器只允许表中的两个。配置相互独立，错误组合会影响恢复测试，不能只改数据库名。测试原件和机器文件使用 `.local/<数据库名>/`；默认库使用 `.local/test-runtime/`。新终端需要重新设置上述变量。

测试结束不执行全局 prune，不停止/重建既有预览。确认没有服务引用后，只清理本次专用数据库和受限产物。tmpfs 容器停止、移除或重建可能丢数据，不作为持久开发存储。

## 文档检索回归

范围、排序、切分和授权先跑 `tests/test_retrieval.py` 与 `tests/test_document_structure.py`，必须沿用上节三项隔离变量。离线语料检查、真实模型对照、四端共用合成预览与独立旧索引迁移见[检索验收工具](../../tools/qa/retrieval/README.md)。预览固定使用单独的 PG 库，不能交给 pytest。

## 内容块与段落提案回归

保持[回归库隔离](#回归数据库隔离)的三项变量。`uv run --frozen --all-extras pytest -q tests/test_document_blocks.py tests/test_document_paragraphs.py tests/test_restore_drill.py` 覆盖相邻迁移、块身份、NAS 重复修订、模板、MCP SDK、提案与恢复。迁移测试要求独占回归库，不要与另一组 pytest 并行。

[文档复用联调](../../tools/qa/blocks/README.md)使用本机独立 PG 预览库和合成模型。Web、iOS、Android 及 MCP 在同一套新建示例上操作。与 Android 常规预览、第一阶段检索预览共用 18066，不能同时运行或交叉使用数据目录。

## 已有预览和持久开发

当前 `http://127.0.0.1:18042/app/` 使用合成账户 `owner`，口令 `synthetic-login-password`，仅适用于本机合成预览，绝不是正式登录。它已使用 `.local/venv-deps`；升级前备份在 `.local/backups/dependency-preview-before.dump`。无需为了文档或 CI 重新启动/重建它。8000 是其他应用，不要占用或结束。

新建持久开发实例时：

1. 准备独立的持久 PostgreSQL 数据库及受限登录资料，不能使用 pytest 的库。按 [.env.example](../../.env.example) 新建受限 `.env`，修改数据库连接、独立 data/source 路径及未占用端口，例如经检查未占用的 18047。将 `KB_PUBLIC_BASE_URL` 与实际地址对应；首次启动前创建这些独立目录（尤其 source_root），否则创建用户的来源健康检查会拒绝执行。迁移使用该开发库的管理身份，正式角色隔离不能靠这份本机示例替代。
2. 先运行 `uv run --frozen alembic upgrade head`，再运行 `uv run --frozen knowledgecenter create-user <用户名>`，通过隐藏输入设置 12–512 字符口令。它建立默认资料库、账本、清单，不立即初始化保险库，也不重置已有用户；在机器文件准备好后，首次成功登录会自动创建保险库并引导本人下载恢复文件。
3. 在该新实例的 `KB_VAULT_MACHINE_KEY_FILE` 位置准备独立随机机器文件；可调用 `vault.save_private` 保存包含 format_version=1、随机 machine_key_id、随机 32 字节 key 的 JSON，使用 `vault.encoded` 编码。该函数以 0600 排他创建；不要借用正式材料或覆盖现有文件。正常网页注册/首次登录自动初始化。仅需离线运维交付时，在用户首次登录前执行 `knowledgecenter init-vault <用户名> --recovery-file <新的受限恢复路径>`（同样通过 `uv run --frozen`）；不能对已有保险库重复执行。

保险库自助交付独立预览：PG18/15440 的 `kc_vault_preview_20261025`，启动 `python tools/dev/vault_preview.py`，入口18058，合成账户 `vault-member` / `synthetic-vault-password`。它通过真实注册接口准备演示，不连接正式数据；恢复文件也仅属于演示保险库。回归单独使用 `KC_TEST_DATABASE=kc_test_vault_handoff_20261025 KC_TEST_PORT=15440 KC_TEST_DB_CONTAINER=knowledgecenter-dependencies-db-1`，不得混用。
4. 网页构建后运行下例，端口必须与配置一致；数据写入前确认正在使用该独立环境。

```sh
KB_PUBLIC_BASE_URL=http://127.0.0.1:18046 uv run --frozen uvicorn knowledgecenter.app:app --host 127.0.0.1 --port 18046 --no-access-log --no-proxy-headers
```

不启动模型/Qdrant 时检索会明确降级为精确文本；不启动 Worker 时新资料只能保存/阅读，索引保持排队。完整检索需要独立的模型、Qdrant、Worker Token 和服务连接，按五服务职责配置，不能让开发 Worker 连正式数据。

`npm run dev --prefix web` 的现有 Vite 代理目标是 8000；这台 Mac 不适合直接照搬。通常构建后由本项目服务同源预览；确需热更新时先将 Vite 代理指向自己的后端，并让 Origin/CSRF 配置与所选入口一致。

调度在 development / production 且 `KB_SCHEDULER_ENABLED=true` 时运行；test / restore 始终禁用。需要停止开发自动记账时显式设为 false。独立日历演示脚本 `tools/dev/calendar_preview.py` 固定使用 18045、PG18 / 15440 的 `kc_payroll_preview_20261013` 合成库，执行前阅读脚本，不能改为正式库。

## 代码入口与验证范围

Android 原生客户端见 [Android 入口](../../android/README.md)。`tools/android/native.sh check` 执行单元测试和 Lint，构建仪器测试 APK 和未签名 Release；`emulator.sh` 仅使用项目专用 AVD，`native.sh integration` 明确设备并连接 18066。独立库为 PG18/15440 的 `kc_android_preview_20261117`，启动 `.local/venv-deps/bin/python -m tools.dev.android_preview`，不交给 pytest、不连接正式数据。标准 SDK、JBR、Node 和 Compose/Gradle 版本以 Android 工程为准；本机可复用 `.local/android/tooling` 的已验证 Gradle 分发包。设备 PIN 验收须先核对专用 AVD，不能对真实用户设备设置测试密码。

iOS 移动体验与富文本：先准备项目 Node 和 `npm ci --prefix web`，Xcode 会打包共享移动编辑器。`tools/ios/test_mobile_integration.sh` 固定连接上述 18066 / `kc_android_preview_20261117`，验证私人草稿、跨设备冲突、账户隔离及主题保存并还原；不清空库。两端联调共用合成账户时避免密集重复登录：真实服务有 10 次 / 15 分钟限制，等待窗口，不修改生产限流。

iOS 原生语音：`tools/ios/test_contracts.sh`、`tools/ios/native.sh test` 仅使用本机合成音频，不触发麦克风。真实 REST 联调固定 18065 / PG18 15440 的 `kc_ios_speech_preview_20261117`：先单独创建数据库，再运行 `.local/venv-deps/bin/python -m tools.dev.ios_speech_preview` 和 `tools/ios/test_speech_integration.sh`。该库不是 pytest 目标，不与原 18055、18064 或正式数据混用。实际运行和真机边界见 [iOS 入口](../../ios/README.md)。

语音独立合成预览：PG18/15440 的 `kc_asr_preview_20261115`，运行 `.local/venv-deps/bin/python tools/dev/speech_preview.py`，端口18064，账户 `assistant-preview` / `synthetic-assistant-password`；仅本机合成ASR，不发送真实音频。回归单独使用 `KC_TEST_DATABASE=kc_test_asr_20261115 KC_TEST_PORT=15440 KC_TEST_DB_CONTAINER=knowledgecenter-dependencies-db-1`。入口为 `assistant_speech.py`、`speech_metering.py`、`speech_api.py` 与网页 `AssistantSpeech/SpeechSettings`。不能把预览库交给pytest。

联网工具独立预览：PG18/15440 创建 `kc_web_tools_preview_20261115`，构建后运行 `.local/venv-deps/bin/python tools/dev/web_tools_preview.py`，入口18063，仅挂本机合成服务；账户 `assistant-preview` / `synthetic-assistant-password`。回归另用 `KC_TEST_DATABASE=kc_test_web_tools_20261115 KC_TEST_PORT=15440 KC_TEST_DB_CONTAINER=knowledgecenter-dependencies-db-1`，不得清空预览或正式库。入口为 `assistant_web.py`、`web_metering.py`、`web_tools_api.py`，实际供应商由管理员配置。

第二阶段 A 独立合成预览：先在 PG18/15440 创建 `kc_assistant_results_preview_20261115`，构建网页后运行 `.local/venv-deps/bin/python tools/dev/assistant_results_preview.py`，入口18062，登录 `assistant-preview` / `synthetic-assistant-password`。只在空库播种3篇合成文章与三协议模型夹具，不接正式NAS/供应商。回归必须另用 `KC_TEST_DATABASE=kc_test_assistant_results_20261115 KC_TEST_PORT=15440 KC_TEST_DB_CONTAINER=knowledgecenter-dependencies-db-1`。新入口为 `assistant_scope/sources/artifacts.py`，来源与成果状态归属当前账户。

文档草稿独立预览：先在 PG18/15440 创建 `kc_document_history_preview_20261115`，构建网页后运行 `.local/venv-deps/bin/python tools/dev/document_history_preview.py`，入口 `http://127.0.0.1:18061/app/knowledge`，合成账户 `document-preview` / `synthetic-document-password`。仅空库播种，原件在 `.local/document-history-preview`，不连接正式 NAS 或模型。回归必须另用 `KC_TEST_DATABASE=kc_test_document_history_20261115 KC_TEST_PORT=15440 KC_TEST_DB_CONTAINER=knowledgecenter-dependencies-db-1`；不得用 pytest 清空预览库。

助手资源管理独立预览：先创建 `kc_foundation_preview_20261108`（PG18/15440），构建网页后运行 `.local/venv-deps/bin/python tools/dev/foundation_preview.py`，入口 `http://127.0.0.1:18060/app/admin#assistant-config`，合成账户 `assistant-preview` / `synthetic-assistant-password`。仅使用合成服务；回归必须另用 `KC_TEST_DATABASE=kc_test_assistant_foundation_20261108 KC_TEST_PORT=15440 KC_TEST_DB_CONTAINER=knowledgecenter-dependencies-db-1`。能力测试可验证全部三种模型协议，真实供应商不会被测试脚本调用。

记忆与上下文独立预览：先在 PG18/15440 创建 `kc_memory_preview_20261108`，构建网页后运行 `.local/venv-deps/bin/python tools/dev/memory_preview.py`，入口 `http://127.0.0.1:18059/app/assistant`，合成账户沿用 `assistant-preview` / `synthetic-assistant-password`。脚本仅挂载合成模型，不访问正式库或真实供应商；只在空库播种，不能用 pytest 清空。重启前确认旧进程已退出、端口已释放，避免第二个进程在绑定失败前执行启动围栏。回归使用完全独立的 `KC_TEST_DATABASE=kc_test_memory_20261108 KC_TEST_PORT=15440 KC_TEST_DB_CONTAINER=knowledgecenter-dependencies-db-1`。实现入口为 `assistant_memory.py`、`assistant_context.py` 和 `assistant_memory_api.py`。

| 入口 | 职责 |
| --- | --- |
| document_block_content.py / document_blocks.py | 逻辑内容块、稳定身份与授权入链、出链 |
| document_templates.py / document_paragraphs.py | 模板快照和汇总、逐段提案与私人草稿 |
| app.py / mcp_server.py / actions.py | 网页与标准 MCP 适配、动作 schema 与注册、统一调用 |
| auth.py / common.py / db.py | 身份、权限、事务、幂等与审计 |
| knowledge.py / articles.py / article_content.py / article_images.py | 检索、文章版本、清理和图片归档 |
| article_drafts.py / document_versions.py | 私人草稿、发布、不可变原件历史、对比与确认恢复 |
| files.py / internal.py / worker.py / parsers.py | 原件、受控任务、扫描解析及发布 |
| ledger.py / analytics.py / imports.py / candidates.py | 复式记账、完整 SQL 统计、导入和待补全候选 |
| todos.py / links.py | 人工/AI 待办和跨模块权限 |
| scheduling.py / recurrence.py / payroll.py | 日历聚合、周期执行、工资预填/确认与缴纳分配 |
| vault.py / vault_ops.py | 凭据加密、暂停、轮换和独立恢复 |
| backup_crypto.py / backup_copy.py / storage_guard.py / restore.py / index_admin.py | 备份、挂载、恢复围栏和索引维护 |
| web/src/components/ui / tokens.css | 共用控件和主题；详见 [UI_SYSTEM](UI_SYSTEM.md) |
| services/models / deploy / tools/ops | 固定模型、容器和运维 |

按变更选必要验证：业务权限/金额/版本/恢复用隔离 PostgreSQL；前端跑 Node 测试及包含 vue-tsc 的 build；共享控件补桌面和窄屏实际操作；数据库迁移/模型更新另做隔离验收。纯文档修改核对链接、命令和代码契约，不为文档重置预览。七项 GitHub 门禁仍正常运行，见 [GITHUB_CI](GITHUB_CI.md)。

新功能、命令和边界写对应文档，实际结果写日期报告和 PROGRESS，排错写 LESSONS。不要用构建成功代替部署，也不要将历史测试数字当成本轮重跑结果。


个人资料合成预览使用 `tools/dev/profile_preview.py`，固定 18046 和 PG18/15440 的 `kc_profile_preview_20261013`，用户名 `profile-preview`、口令 `synthetic-profile-password`，只适用于这个本机合成环境。先建独立库、构建网页，再以项目 Python 启动；不会创建正式用户或初始化保险库。回归库另为 `kc_test_profile_20261013`，不要互换。


统计专用合成预览为 `tools/dev/analytics_preview.py`，固定 18047 / PG18 15440 / `kc_analytics_preview_20261013`。合成用户名 `analytics-preview`、口令 `synthetic-analytics-password`，仅本机演示；预置 2026 年 1–10 月数据，完整月份可选择 9 月。脚本只在自己的空实例播种，不清空既有数据库，调度关闭。回归另外使用 `kc_test_analytics_20261013`，不可将两个库混用；预览退出后数据库保留，Docker tmpfs 不提供持久性保证。

回收站合成预览使用 `tools/dev/trash_preview.py`：18048 / PG18 15440 / `kc_trash_preview_20261014`，用户名 `trash-preview`、口令 `synthetic-trash-password` 仅用于本机。独立本地原件与嵌入式 Qdrant，不连接正式索引/模型，启动只在空库播种，重启保留已有操作。回归另用 `kc_test_trash_20261014` 并显式设置三项 KC_TEST_*；预览库不能交给 pytest。

批量操作预览使用同脚本的 `--bulk`：18049 / PG18 15440 / `kc_bulk_trash_preview_20261015`，账户同上，原件与索引在独立 `.local/bulk-trash-preview/`。先创建该空库并构建网页；首次播种 23 篇正常文章、4 篇回收站文章，便于验证分页和多选，不重置既有数据。批量回归另用 `KC_TEST_DATABASE=kc_test_bulk_trash_20261015`、`KC_TEST_PORT=15440`、`KC_TEST_DB_CONTAINER=knowledgecenter-dependencies-db-1`，不能指向预览库。

内置助手使用 `assistant_*.py`（管理、出站连接、协议、工具门禁、持久执行、API）；网页为 `AssistantPage` 与 `AssistantSettings/Tool/Usage`，共用现有 UI 控件和 tokens。专用回归为 `kc_test_assistant_20261016` / PG18 15440 / `knowledgecenter-dependencies-db-1`。合成预览另为 `kc_assistant_preview_20261016` / 18050：先创建独立数据库，再运行 `tools/dev/assistant_preview.py`。合成账户 `assistant-preview` / `synthetic-assistant-password`，普通用户 `assistant-member` / `synthetic-member-password`；仅用于本机验收。模型/MCP 合成 HTTP fixture 仅在该开发脚本挂载，不进入生产应用路由，不使用真实密钥。预览重启保留数据，不交给 pytest。

### 助手图片与界面预览

M23 回归固定 `KC_TEST_DATABASE=kc_test_assistant_ui_20261017 KC_TEST_PORT=15440 KC_TEST_DB_CONTAINER=knowledgecenter-dependencies-db-1`；不可把此回归指向预览库。新的合成预览是 `kc_assistant_ui_preview_20261017` / 18051，创建该独立库后运行 `.local/venv-deps/bin/python tools/dev/assistant_preview.py --composer`。账户与上节相同，上传附件仅留在该合成库；Responses/Claude启用图片，Chat默认仅文字供能力拦截检查。fixture实际解码三种协议中的图片，回复明确标为合成，不证明真实识图。

2026-10-21对话整理迭代回归另用 `KC_TEST_DATABASE=kc_test_assistant_history_20261021 KC_TEST_PORT=15440 KC_TEST_DB_CONTAINER=knowledgecenter-dependencies-db-1`，保留18051既有Demo。新增0013仅增加对话删除围栏；预览脚本启动会升级自身数据库，先停止该预览、保存专用备份，再重启，不重置或重播种。正式部署状态仍以CONTEXT为准。


2026-10-25 助手滑块验收已备份并恢复18051合成预览，schema升级至0021，原Demo保留。使用当前锁定的Python环境运行 `tools/dev/assistant_preview.py --composer`；不要为验证网页样式重置其数据库，也不要把它作为pytest回归库。

### 对象存储合成预览

M25 回归使用 `KC_TEST_DATABASE=kc_test_object_storage_20261022 KC_TEST_PORT=15440 KC_TEST_DB_CONTAINER=knowledgecenter-dependencies-db-1`。独立预览为 18052 / `kc_storage_preview_20261022`，必须先在 PG18 的 15440 实例创建该库；构建网页后运行 `tools/dev/storage_preview.py`。账户 `storage-preview` / `synthetic-storage-password` 仅用于这个本机合成环境。它保留已有资料和配置，不能交给 pytest 清空。

`tools/dev/object_fixture.py` 启动只监听 127.0.0.1:19052 的内存 S3 合成端点，Bucket `synthetic-bucket`，Access Key `synthetic-access`，Secret Key `synthetic-secret`，Region `us-east-1`，勾选内网与 Path Style。这是测试数据协议夹具，不校验真实云签名，不模拟耐久存储，退出后对象丢失；不要用于真实资料或写入正式配置。迁移演示结束先迁回本机，再停止夹具。签名准确性另由官方完整向量回归验证。

### 独立备份管理预览

`tools/dev/backup_preview.py` 使用独立 PG18 / 15440 的 `kc_backup_preview_20261022`、18053 页面及 `.local/backup-preview/`；先以 kc_test 创建空库，再用当前冻结 Python 运行。登录为 `backup-preview` / `synthetic-backup-password`，只供本机合成验收。可用 `tools/dev/object_fixture.py --port 19053` 提供 loopback S3 分片夹具；它没有真实云权限。预览没有宿主生产定时器，排队任务由独立验收脚本推进，不能据此声称真实主机备份已完成。pytest 单独使用 `kc_test_backup_storage_20261022`，禁止清空该预览库。


### 云端 embedding 合成预览

`tools/dev/embedding_preview.py` 仅使用 `kc_embedding_preview_20261022` / PG18 15440 / HTTP 18054，含本机合成模型接口和独立嵌入式 Qdrant，不能用于生产。回归数据库另外使用 `KC_TEST_DATABASE=kc_test_embedding_20261022 KC_TEST_PORT=15440 KC_TEST_DB_CONTAINER=knowledgecenter-dependencies-db-1`。两者都不能沿用或重置 18051 助手预览。

Mac 没有 Tesseract 时，先构建 `knowledgecenter/worker:embedding-qa` Linux 镜像，再设置 `KC_PREVIEW_PARSER_IMAGE=knowledgecenter/worker:embedding-qa` 启动预览；只把临时原件只读挂载给无网络的 OCR 子容器。预览登录 `embedding-preview` / `synthetic-embedding-password`，合成接口 `http://127.0.0.1:18054/demo/embeddings`，模拟 Key 为 `synthetic-embedding-key`，测试维度为 32，必须明确允许内网。所有这些值仅用于合成环境，不能复制为正式凭据。


文档工作区合成预览：先在 PG18 / 15440 创建 `kc_workspace_preview_20261023`，构建网页后运行 `python tools/dev/workspace_preview.py`，入口为 18056，合成账户沿用预览夹具 `embedding-preview` / `synthetic-embedding-password`。使用独立本地原件、嵌入式 Qdrant 和模拟 HTTP 模型，重启保留数据；不连接正式 NAS 或供应商。回归另用 `kc_test_workspace_20261023`，不得互换。

## 会员与配额开发

业务入口 `membership.py` / `metering.py` / `membership_api.py`，前端 `MembershipPage` / `MembershipAdmin` / `PlanEditor`，schema0020。合成预览使用 `tools/dev/membership_preview.py`：先在 PG18/15440 创建 `kc_membership_preview_20261025`，再运行脚本，入口 18057。管理员 `embedding-preview` / `synthetic-embedding-password`；普通合成用户 `demo-free` / `demo-vip` / `demo-expired` / `demo-limited` 口令均为 `synthetic-member-password`，`demo-disabled` 为停用演示。所有演示账户仅在该隔离本机环境使用。回归另用 `KC_TEST_DATABASE=kc_test_membership_20261025 KC_TEST_PORT=15440 KC_TEST_DB_CONTAINER=knowledgecenter-dependencies-db-1`，不能指向预览库。
