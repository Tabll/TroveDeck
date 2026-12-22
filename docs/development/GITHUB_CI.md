# GitHub 自动检查与仓库规范

默认分支 `main`，开发分支使用短期 `codex/*`。现有范围为测试与构建、Dependabot、秘密与漏洞扫描、PR 规范和分支保护。没有自动部署、镜像发布、Release、自托管 Runner 或浏览器 E2E 工作流。

## 七项必需检查

| 完整检查名称 | 实际内容 |
| --- | --- |
| CI / Backend tests | Python 3.14.8、冻结 uv 依赖、Ruff、独立 PostgreSQL 18 与完整后端回归 |
| CI / Frontend and container builds | Node 26.11.1、npm ci、前端测试、vue-tsc/Vite、Android 单元/Lint/Debug/仪器测试 APK 及未签名 Release、主服务与 Worker 镜像构建、非 root 迁移入口检查 |
| Repository policy / Repository policy | 英文带 scope 的 PR 标题、受限文件、校验器回归、actionlint |
| Security / Secret scan | 完整可用 Git 历史的 Gitleaks 扫描与文件策略，报告脱敏 |
| Security / Python dependency audit | 校验 uv.lock 同步性，按哈希扫描全部平台的应用、Worker 和开发依赖，检查临时例外条件 |
| Security / Model dependency audit | 模型冻结依赖、CPU Torch 对应版本、精确告警基线与扫描完整性、Linux amd64 冻结约束联合解析 |
| Security / Frontend dependency audit | 前端运行及构建依赖；high / critical 阻断，其他等级仍报告 |

工作流见 [.github/workflows](../../.github/workflows)。默认分支 push、PR 和手动触发均检查；Security 另在每周一 UTC 02:17（北京时间 10:17）重查漏洞库，PR 标题编辑重跑 Repository policy。没有路径过滤，文档 PR 也获得完整的必需检查；同一 PR 的过期运行会取消。

工作流仅申请 `contents: read`，checkout 不持久保存令牌，Actions 固定完整提交哈希。不使用 `pull_request_target`，不读取生产凭据。Gitleaks/actionlint 的官方发布版本、平台与 SHA-256 由 [install_scanner.py](../../tools/ci/install_scanner.py) 固定，升级时一并核对。PR 标题从事件 JSON 读取，不直接插入 shell。

## 默认分支保护与日常流程

默认分支保护规则以 Default（当前为 `main`）为目标，设为 Active，不添加 bypass，禁止强推和删除。要求 PR、七项检查、与目标分支同步和讨论全部解决。个人维护模式要求 0 人审批，只允许 Squash。提交标题和描述采用已验证的 PR 内容。

新仓库不继承旧仓库的规则集。添加检查时选择上表斜线右侧的实际任务名，来源选 GitHub Actions。不要手工录入带工作流前缀的名称。保存后从分支和规则集读回启用状态、目标、合并方式和七项来源，未通过 GitHub 的身份确认不能视为保存成功。

从最新 main 建分支 → 修改及必要验证 → PR → 七项通过 → Squash → 核对 main 检查 → 清理对应分支并回到 main。详细规则见 [CONTRIBUTING](../../CONTRIBUTING.md)。Squash 后按已合并 PR 和精确源提交核对，不能只依赖祖先关系；开放 PR 和尚未覆盖的 Dependabot 分支保留。

2026-10-12 已完成默认分支正式重命名与规则迁移；旧克隆的处理历史见 [PROGRESS](PROGRESS.md)。当前克隆不应再执行旧的分支重命名命令。规则或仓库设置发生变化时，另行记录实际读回结果；本页不是实时 GitHub 状态页。

## 应用与模型依赖审计

[应用审计](../../tools/ci/audit_application.py) 先执行 `uv lock --check`，从锁文件导出所有 PyPI 包及其 SHA-256，包含仅适用于其他平台的依赖。导出清单只用于漏洞审计，禁止拿来安装。未知来源、缺少哈希、漏扫、重复包、版本不符和异常返回码均阻断。原始 JSON、清单、门禁结果和摘要以 `python-dependency-audit` 保留 30 天。

2026-12-22 经维护者确认，仅对 `pillow==13.0.0` 的 [CVE-2026-137940](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9) 暂时放行。应用与 Worker 没有调用公告涉及的 ImageMath 运算。CI 扫描源代码的模块导入、属性访问及字符串字面量，禁止引入 `ImageMath` 和 `_imagingmath`。它只检查可静态识别的引用，不构成运行时沙箱。

每次扫描都保留此告警并显示警告。若扫描器报告修复版本、PyPI 最新正式版改变、上游查询失败或到达 **2027-01-15 00:00:00 UTC**，旧版停止放行。升级后删除临时策略和相关测试，重跑图片、文档与恢复验证。禁止自动延期、扩大范围或跨用模型基线。

[模型基线](../../.github/model-audit-baseline.json) 当前的例外为空。每次扫描结果只对应当次锁文件及漏洞库状态。

每次扫描仍覆盖全部冻结包。新告警、包/版本/ID 不匹配、漏扫、重复包、无效 JSON 或异常返回码均阻断；旧基线不会隐含允许新版本或新告警。禁止在 CI 自动扩大忽略范围或重建基线。以后确需接纳风险时单独核对和记录，不沿用已结束的历史授权。

Actions 摘要列出已接纳/新增项和修复版本。`model-dependency-audit` artifact 保留 30 天，失败也保留可用的原始 JSON、清单、门禁及摘要；不含权重或生产数据。检查开始移除旧输出，网络失败不能误用上次报告。

本机轻量检查不触及业务数据库：

```sh
uv run --no-project --python 3.14.8 -m tools.ci.audit_application --report-dir .local/qa/python-audit
python3 -m tools.ci.audit_models --report-dir .local/qa/model-audit
python3 -m unittest discover -s tools/ci/tests -v
```

## 测试与构建边界

- CI 的 [测试 Compose](../../deploy/compose.test.yml) 在隔离执行器创建 PostgreSQL，结束只清理该任务资源。本机同一默认端口可能用于预览，必须遵守 [独立回归配置](START_HERE.md#回归数据库隔离)。
- 后端 CI 包含业务、权限、加密及恢复回归。前端 CI 先生成 `web/dist` 再构建镜像；构建成功不代表线上更新。
- 模型镜像需要 Git 之外的 `services/models/vendor` 和权重，不在每个 PR 重建。完成全量模型审计后，CI 用 `uv pip compile` 在 Python 3.14.8、Linux amd64 下联合解析 `constraints.txt` 的全部二进制依赖，保留 `resolved-constraints.txt`，无法共同安装时阻断。单独固定的 Torch CPU wheel 纳入漏洞审计，完整安装兼容性由模型镜像的 `pip check` 验证。改动模型时还要做推理对比与完整索引/恢复验证。
- 轻量审计不缓存不存在的项目 uv 目录，避免成功扫描被缓存收尾错误覆盖。安装完整应用依赖的后端任务仍保留缓存。
- 全量历史秘密扫描不通过忽略整个 tests/docs 目录规避告警。合成测试值与真实凭据必须分开。

## Dependabot 与升级维护

[dependabot.yml](../../.github/dependabot.yml) 每周一北京时间 09:00 起错峰检查七类生态：Gradle（Android）、uv、npm、pip（模型与扫描器）、Docker、Compose、GitHub Actions。小版本/补丁分组，大版本独立；没有自动合并或自动部署。仓库已启用依赖关系图、Dependabot alerts、security updates 和 grouped security updates。

运行器使用 Standard GitHub runner。历史上无实际运行器的 `dependabot` 标签导致任务等待，处理方法见 [LESSONS](LESSONS.md)。Compose 仅排除三个本地构建产物 `knowledgecenter/service`、`knowledgecenter/worker`、`knowledgecenter/models`；PostgreSQL/Qdrant 仍检查，不为本地产物提供 Docker Hub 密码。

模型 requirements 与 constraints 必须同步。镜像只安装清单内的包并运行 `pip check`，新增的传递依赖也必须固定并接受审计。升级步骤和明确保留的兼容版本见 [依赖复核](DEPENDENCY_UPGRADE.md#暂缓及重试条件)。迁移前的历史 PR 编号不适用于当前公开仓库。

运行结果可在 GitHub 仓库的 Actions 与 Dependabot Updates 页面查看。GitHub 合并、部署与生产验收是不同证据。

Android 构建使用 JDK 21、SDK Platform 36.1 / Build Tools 36.1.0；Gradle Wrapper 校验分发包 SHA-256，自动打包本地富文本资源。Android 仪器测试只在本机专用 AVD 与 18066 合成服务执行，CI 不连接生产。当前没有单独 Android 漏洞审计门禁；Gradle 纳入 Dependabot 跟踪，现有前端审计覆盖共享编辑器依赖。
