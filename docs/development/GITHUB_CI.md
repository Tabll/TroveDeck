# GitHub 自动检查与仓库规范

默认分支 `main`，开发分支使用短期 `codex/*`。现有范围为测试与构建、Dependabot、秘密与漏洞扫描、PR 规范和分支保护。没有自动部署、镜像发布、Release、自托管 Runner 或浏览器 E2E 工作流。

## 七项必需检查

| 完整检查名称 | 实际内容 |
| --- | --- |
| CI / Backend tests | Python 3.14.8、冻结 uv 依赖、Ruff、独立 PostgreSQL 18 与完整后端回归 |
| CI / Frontend and container builds | Node 26.11.1、npm ci、前端测试、vue-tsc/Vite、Android 单元/Lint/Debug及未签名Release、主服务与 Worker 镜像构建、非 root 迁移入口检查 |
| Repository policy / Repository policy | 英文带 scope 的 PR 标题、受限文件、校验器回归、actionlint |
| Security / Secret scan | 完整可用 Git 历史的 Gitleaks 扫描与文件策略，报告脱敏 |
| Security / Python dependency audit | uv.lock 中应用、Worker 和开发依赖的完整冻结清单及哈希 |
| Security / Model dependency audit | 模型冻结依赖、CPU Torch 对应版本、精确告警基线与扫描完整性 |
| Security / Frontend dependency audit | 前端运行及构建依赖；high / critical 阻断，其他等级仍报告 |

工作流见 [.github/workflows](../../.github/workflows)。默认分支 push、PR 和手动触发均检查；Security 另在每周一 UTC 02:17（北京时间 10:17）重查漏洞库，PR 标题编辑重跑 Repository policy。没有路径过滤，文档 PR 也获得完整的必需检查；同一 PR 的过期运行会取消。

工作流仅申请 `contents: read`，checkout 不持久保存令牌，Actions 固定完整提交哈希。不使用 `pull_request_target`，不读取生产凭据。Gitleaks/actionlint 的官方发布版本、平台与 SHA-256 由 [install_scanner.py](../../tools/ci/install_scanner.py) 固定，升级时一并核对。PR 标题从事件 JSON 读取，不直接插入 shell。

## 默认分支保护与日常流程

默认分支保护规则（目标 `main`）建议配置为 Active，无 bypass，禁止强推和删除。要求 PR、七项检查、与目标分支同步和讨论全部解决；仅允许 Squash 合并。提交标题和描述采用已验证的 PR 内容。

从最新 main 建分支 → 修改及必要验证 → PR → 七项通过 → Squash → 核对 main 检查 → 清理对应分支并回到 main。详细规则见 [CONTRIBUTING](../../CONTRIBUTING.md)。Squash 后按已合并 PR 和精确源提交核对，不能只依赖祖先关系；开放 PR 和尚未覆盖的 Dependabot 分支保留。

2026-10-12 已完成默认分支正式重命名与规则迁移；旧克隆的处理历史见 [PROGRESS](PROGRESS.md)。当前克隆不应再执行旧的分支重命名命令。规则或仓库设置发生变化时，另行记录实际读回结果；本页不是实时 GitHub 状态页。

## 模型告警与审计报告

[模型基线](../../.github/model-audit-baseline.json) 当前的例外为空。每次扫描结果只对应当次锁文件及漏洞库状态。

每次扫描仍覆盖全部冻结包。新告警、包/版本/ID 不匹配、漏扫、重复包、无效 JSON 或异常返回码均阻断；旧基线不会隐含允许新版本或新告警。禁止在 CI 自动扩大忽略范围或重建基线。以后确需接纳风险时单独核对和记录，不沿用已结束的历史授权。

Actions 摘要列出已接纳/新增项和修复版本。`model-dependency-audit` artifact 保留 30 天，失败也保留可用的原始 JSON、清单、门禁及摘要；不含权重或生产数据。检查开始移除旧输出，网络失败不能误用上次报告。

本机轻量检查不触及业务数据库：

```sh
python3 -m tools.ci.audit_models --report-dir .local/qa/model-audit
python3 -m unittest discover -s tools/ci/tests -v
```

## 测试与构建边界

- CI 的 [测试 Compose](../../deploy/compose.test.yml) 在隔离执行器创建 PostgreSQL，结束只清理该任务资源。本机同一默认端口可能用于预览，必须遵守 [独立回归配置](START_HERE.md#回归数据库隔离)。
- 后端 CI 包含业务、权限、加密及恢复回归。前端 CI 先生成 `web/dist` 再构建镜像；构建成功不代表线上更新。
- 模型镜像需要 Git 之外的 `services/models/vendor` 和权重，不在每个 PR 重建。CI 审计其固定依赖；改动模型时另外运行推理对比与完整索引/恢复验证。
- 轻量审计不缓存不存在的项目 uv 目录，避免成功扫描被缓存收尾错误覆盖。安装完整应用依赖的后端任务仍保留缓存。
- 全量历史秘密扫描不通过忽略整个 tests/docs 目录规避告警。合成测试值与真实凭据必须分开。

## Dependabot 与升级维护

[dependabot.yml](../../.github/dependabot.yml) 每周一北京时间 09:00 起错峰检查七类生态：Gradle（Android）、uv、npm、pip（模型与扫描器）、Docker、Compose、GitHub Actions。小版本/补丁分组，大版本独立；没有自动合并或自动部署。仓库已启用依赖关系图、Dependabot alerts、security updates 和 grouped security updates。

运行器使用 Standard GitHub runner。历史上无实际运行器的 `dependabot` 标签导致任务等待，处理方法见 [LESSONS](LESSONS.md)。Compose 仅排除三个本地构建产物 `knowledgecenter/service`、`knowledgecenter/worker`、`knowledgecenter/models`；PostgreSQL/Qdrant 仍检查，不为本地产物提供 Docker Hub 密码。

模型 requirements 与 constraints 必须同步，不能只合并机器人改动的单个文件。升级步骤和明确保留的兼容版本见 [DEPENDENCY_UPGRADE](DEPENDENCY_UPGRADE.md)。2026-10-13 的十个旧机器人 PR 已由统一升级覆盖并关闭；之后的新 PR 逐项处理，不一概清理。

运行结果可在 GitHub 仓库的 Actions 与 Dependabot Updates 页面查看。GitHub 合并、部署与生产验收是不同证据。

Android 构建使用 JDK 21、SDK Platform 36.1 / Build Tools 36.1.0；Gradle Wrapper 校验分发包 SHA-256，自动打包本地富文本资源。Android 仪器测试只在本机专用 AVD 与 18066 合成服务执行，CI 不连接生产。当前没有单独 Android 漏洞审计门禁；Gradle 纳入 Dependabot 跟踪，现有前端审计覆盖共享编辑器依赖。
