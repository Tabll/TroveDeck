# TroveDeck for iOS

原生 SwiftUI 客户端，最低 iOS / iPadOS 27.0，使用 Xcode 27 和兼容的 iOS 27 模拟器运行时。没有第三方 Swift 包或新增服务器进程；富文本使用与 Android 共用、随应用打包的编辑器。共享现有 REST / SSE 业务接口，支持 iPhone 与 iPad。

## 在本机运行

先按 `.node-version` 准备 Node 并在仓库根目录运行 `npm ci --prefix web`；Xcode 构建阶段通过 `tools/ios/editor.sh` 打包锁定的本地编辑器。打开 `ios/KnowledgeCenter.xcodeproj`，选择 KnowledgeCenter scheme 和 iOS 27 模拟器后运行。首次运行显示登录页，可使用已有服务器账号或进入明确标记的本地演示。模拟器无需 Apple 开发者账号。Xcode 27 使用 Device Hub 显示模拟设备（Xcode → Open Developer Tool → Device Hub），本项目脚本会自动打开。

在仓库根目录也可运行：

```sh
./tools/ios/native.sh run                 # 构建并打开独立的 TroveDeck iPhone，合成演示
./tools/ios/native.sh run --live          # 打开真实服务器登录页，密码由本人输入
./tools/ios/native.sh run --screen assistant
./tools/ios/native.sh build               # 只构建 iOS Simulator，不启动设备
./tools/ios/test_contracts.sh              # 本机无网络协议/状态机回归
./tools/ios/native.sh test                # 原生 UI 验收，合成数据
./tools/ios/test_integration.sh           # 连接下述专用合成后端，真实 REST / SSE
./tools/ios/test_speech_integration.sh    # 仅连接 18065 的独立合成 ASR 后端
./tools/ios/test_mobile_integration.sh    # 仅连接 18066 的草稿、冲突、隔离和账户外观联调
```

脚本仅终止/重启本项目的模拟器应用，不重置其他设备。运行时按 `supportedDeviceTypes` 选择兼容机型，本机 iOS 27.1 专用运行时支持 iPhone Duo；其闭合态使用系统侧边导航。第一次需要在 Xcode Settings → Components 安装 iOS 27 模拟器运行时；亦可从 Apple 下载 `xcodebuild -downloadPlatform iOS -buildVersion 27.1 -architectureVariant arm64`。构建、截图及测试结果只放 `.local/ios/`，不入 Git。默认不会安装到真实 iPhone，不替换已有签名团队。

独立后端联调仅使用 `tools/dev/ios_preview.py` 的 18055 / `kc_ios_preview_20261022`，需要先在已有 PG18 / 15440 回归容器中创建这个专用库，再运行脚本。它不是 pytest 的目标库，不使用生产或原 18051 预览。

## 范围

[原生工作台使用说明](../docs/product/USER_GUIDE.md#ios-和-android-工作台)涵盖首页、键盘、布局、动效与审批。打开助手，点顶部模型名切换对话、分栏和专注。点输入区动效图标可在本地试用绽放、星轨、声波并减少动态效果。分栏按可用宽度选择详情面板或右栏。试用和切换都保留输入。

- 原生工作台、知识库检索/阅读、Markdown 写作/修改、HTML 富文本阅读/编辑、私人草稿自动保存与恢复、文件上传、回收站恢复与确认后清除。
- 助手选择管理员模型、思考与工具范围，图片输入，Markdown、SSE 回复与可展开的工具过程、引用版本、逐项允许或拒绝、用量和最近对话。移除未发送图片会在服务器确认后清除本机预览。回看不被流式滚动打断，支持回到最新、收起键盘和每个对话独立的未发送输入；这些聊天草稿仅在内存中保留，退出或应用进程结束后不恢复。断线/回前台通过快照 + GET 续读，最多五次重连后提供手动继续，不重发模型请求。
- 原生语音输入：麦克风录音或选择系统可解码的音频，本机转换、试听并确认识别；转写可编辑后插入草稿，不自动发消息。共用后台 ASR 连接、单段上限和账户秒数额度；显示剩余额度、短期本人结果及未知请求查询。
- 待办阅读、创建与完成/重开，账本与权威账户余额、交易/分录详情、确认后收入/支出记账。
- 日历按日查看待办/交易/日程，凭据目录、设备身份验证后按需查看，受限复制和自动隐藏。
- 自主注册免费账户、账户主题色与浅色/深色/跟随系统、动态字体、VoiceOver 标签、系统安全区/键盘处理；设置中的网页管理后台入口仅向管理员显示，打开 `/app/admin`。

本轮原生端重点覆盖日常使用。复杂图文排版、批量整理、账本导入/工资计划、周期日程与管理员模型/存储迁移仍在现有网页管理。原生列表显示最近 100 条，知识库可检索全部授权内容，不以列表子集推算财务总计。文档有加密本机故障恢复副本；发布、待办和记账仍需联网，没有自动重放的离线写队列或后台常驻 Agent。

搜索支持综合、原词和仅标题三种方式，长按文档可搜本页及子页。搜索和助手来源可核对指定版本的命中段与前后文，也可复制证据链接。按[检索联调步骤](../tools/qa/retrieval/README.md)准备独立合成服务，再用 `KC_RETRIEVAL_QA=1 tools/ios/test_mobile_integration.sh` 运行额外的真实 REST 用例。

## 文档内容块和模板

连接支持 schema 0029 的服务后，从当前文章进入“段落与 AI”或“段落链接”。可复制同一服务器下的链接、查看入链与出链、选段问答和核对提案。正文编辑器用链接按钮选择页面或同步引用。知识库菜单可打开空间模板与修改建议。模板及采纳结果按返回 ID 打开本人新草稿，需单独发布。

[专项联调](../tools/qa/blocks/README.md)使用合成数据和独立模拟器。`KC_BLOCKS_QA=1` 扩展 REST 集成，UI 用例只在命名为 `TroveDeck Blocks QA` 的专用设备运行。演示模式不访问预览服务。

## 连接与安全

默认占位地址为 `https://kb.example.com`，可在登录页展开服务器连接配置你的 HTTPS 根地址；仅 loopback 开发地址允许 HTTP。Cookie 和 CSRF 保存在设备 Keychain（WhenUnlockedThisDeviceOnly），密码不保存；接口请求使用私有无磁盘缓存 URLSession、拒绝重定向、系统 TLS 和既有服务端权限。资金通过 Decimal / 十进制字符串，不用 Double 计算。时间显示 `YYYY-MM-DD HH:mm:ss`，业务日期保持 `YYYY-MM-DD`。

演示业务数据在内存中，文章恢复副本保存在独立的本机演示加密范围，与正式服务器完全隔离；演示 AI 不调用供应商。真实模型、密钥、审批、NAS/OSS、账本和凭据仍由服务器管理。HTML 使用受控本地编辑器：只执行应用自带脚本，文章先过滤，禁止远程资源与持久浏览器存储；Markdown 不执行 HTML。后台隐藏内容；凭据 45 秒隐藏，复制不进入通用剪贴板同步、30 秒到期。

## 写作与恢复

新建文章默认使用富文本，支持标题、列表、表格、图片、撤销和图文粘贴；原有 Markdown 保留文本编辑。通过“添加资料 → 草稿箱”恢复本机副本或服务器私人草稿。编辑后先保存 AES-GCM 加密的账户隔离副本，再以 900 ms 防抖、最长 5 秒等待同步；页面明确区分本机保留、服务器确认和冲突。关闭前读取最后正文，发布需本人确认且图片归档完成。其他设备更新原文时保留当前草稿，不覆盖新版本。

本机草稿排除系统备份，密钥使用 ThisDeviceOnly Keychain；会话过期后同一账户可恢复，主动退出清除该账户本机副本。读取与编辑跟随动态字体和账户外观，宽表格单独横向滚动。待办/记账有未提交文字或金额时，返回会确认放弃。

## 手机语音输入

助手输入框点击麦克风即可打开原生语音面板。服务未启用时说明需由管理员配置；管理员可从面板进入现有网页语音管理，普通用户不接触供应商密钥。套餐额度为 0 时无法开始新识别；已完成的本人结果仍可找回。

1. 本人点击“开始录音”后才申请麦克风；拒绝权限时仍可选择文件。录音在内存中处理，停止、关闭面板、进入后台、来电中断或音频设备切换时停止，不在后台自动继续。权限迟到不会重新启动取消的录音。
2. 文件限定 8 MiB 和管理员单段时长（最多 120 秒）；支持系统可解码的 WAV、M4A、MP3 等。超长需先裁剪，不静默截取。分块下混/重采样成 16 kHz 单声道 PCM WAV，再试听和确认。
3. 点击“识别为文字”后再次显示服务名称、预占秒数，允许取消。整段识别完成后可编辑，插入保留原草稿，由本人另点发送。聊天模型、图片支持和工具选择不影响独立 ASR。
4. 网络中断后只查询原请求，不自动重新上传。近期本人结果和待核对请求可查看；插入或主动清除时删除服务器文字缓存，计量保留。转写最多 5 条 / 1 小时，原音频不提供服务器回放。

本地演示提供明确标注的 2 秒合成音频和合成转写，不打开真实麦克风。独立网络联调需先创建 PG18/15440 的 `kc_ios_speech_preview_20261117`，再运行 `.local/venv-deps/bin/python -m tools.dev.ios_speech_preview`，固定 18065；回归脚本没有生产地址参数，不重置旧预览。详见 [语音设计](../docs/architecture/ASSISTANT_SPEECH.md)。

## 真机与分发

真机安装需要在 Xcode 的 Signing & Capabilities 选择本人的 Apple Development Team，并连接/信任设备。App Store / TestFlight 还需要 Apple Developer 账户、真实设备验收、图标/隐私清单与商店资料复核。未完成签名和上传不代表已经发布。架构与功能边界见 [iOS 架构](../docs/architecture/IOS.md)。

## Apple 订阅沙盒

设置 → 订阅与账单提供 StoreKit 2 商品、本地化价格、购买确认、恢复购买、管理续订及本站交易记录。只有服务器启用渠道并允许的测试账户可用；演示模式不连接 Apple，正式 App Store 购买仍关闭。客户端持久化由 StoreKit 未完成交易负责，服务器验签和查单成功后才 finish；切换项目账户不能认领他人购买。服务器断线时使用恢复购买核对，避免再次支付。找回密码入口打开服务器受控邮箱流程。

`tools/ios/test_contracts.sh` 包含沙盒/账户/会话完成条件；UI 测试覆盖演示入口禁止购买。这些测试不等于真实 StoreKit 交易验收。开发签名真机或 TestFlight、有效付费协议与 Sandbox Apple Account 的准备见 [Apple 配置](../docs/operations/BILLING.md#apple-storekit-2-沙盒配置)。
