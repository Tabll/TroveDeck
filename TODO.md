# TroveDeck 待办与后续事项

本页只保留当前开放中的验证项与后续演进方向；已完成模块的架构与契约见 [文档索引](docs/README.md) 与 [项目上下文](docs/development/CONTEXT.md)。

## 待完成验证与集成项

- [ ] **依赖兼容性跟踪**。按[阻塞证据及重试条件](docs/development/DEPENDENCY_UPGRADE.md#暂缓及重试条件)分别验证 Python 与 CPU wheel、PostgreSQL 大版本迁移、TypeScript 与 Vue 类型检查器、Android 工具链与网络库，以及 Transformers / SymPy 的版本约束。保留尚未覆盖的 Dependabot 更新。
- [ ] **真机与移动端发布验证**：在真实 iOS / Android 设备上补验键盘、安全区、麦克风录音、系统生物识别、签名打包与商店分发流程（当前以模拟器及浏览器响应式验证为主）。
- [ ] **云端存储与备份实测**：在真实阿里云 OSS / S3 环境中完成对象存储原件迁移、跨存储切换、独立加密备份上传与端到端灾难恢复演练。
- [ ] **备份保留与异地副本策略**：为 NAS / 对象存储补充可控的历史加密包保留数量与异地 / 离线备份同步指引。
- [ ] **云端检索模型与真实多模态模型评测**：在真实云端文本 / 图文 embedding 与真实 LLM / 视觉 / 联网 / ASR 供应商上核对召回质量、延迟与计费口径。
- [ ] **支付渠道与找回邮件端到端联调**：在具备公网可达 HTTPS 回调、正式开发者协议、Paddle 沙盒与 SMTP 服务的环境中完成真实端到端联调（正式收款默认保持关闭）。
- [ ] **Pillow 修复与依赖跟踪**。在 [修复版](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9) 发布后升级，移除 [临时例外](docs/development/GITHUB_CI.md#应用与模型依赖审计)，重跑图片、文档、OCR 和恢复测试。原版本最迟自 2027-01-15 UTC 起阻断。继续逐项评估尚未覆盖的 Dependabot 更新。

## 后续候选能力（未承诺排期）

- [ ] 根据网页版使用反馈，评估 iOS 与 Android 原生端的助手交互更新。
- [ ] 预算体系、对账工作台与多币种报表汇总
- [ ] 更细粒度的文档协作、离线写队列与音视频内容管线
- [ ] OAuth / OIDC 外部身份接入与可靠异步通知通道
- [ ] 大规模文档库（万级文档 / 高并发检索）基准压测与长期稳定性观察
