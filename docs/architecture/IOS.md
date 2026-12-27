# iOS 原生客户端

客户端位于 `ios/KnowledgeCenter/`，Xcode 工程、运行命令和具体功能边界见 [iOS 入口](../../ios/README.md)。最低 iOS / iPadOS 27.0，本轮以本机 Xcode 27.2 / iOS 27.2 SDK 编译；不引入第三方 Swift 包和新后端服务。

## 设计与结构

登录页和设置页共用 `Core/InterfaceLanguage.swift`。SwiftUI 观察 `LanguagePreference`，以 `UserDefaults` 保存本机选择，更新视图环境的 Locale 和嵌入编辑器的语言。切换不重建 Workspace。工程随应用打包[共享词表](../development/UI_SYSTEM.md#界面语言)，录音和 Face ID 用途说明由系统从两份 `InfoPlist.strings` 选择。

iPhone 使用系统底部 TabView，iPad 使用可适配侧栏。工作台、知识库、助手、待办、账本各自保留 NavigationStack。工作台显示近期待办与资料，连接日历、凭据和设置。导航、菜单、按钮和表单使用系统 Liquid Glass，正文、审批和输入框使用实色表面。输入焦点改变描边，编辑时可直接收起键盘。默认松绿，按账户读取主题色和显示模式，支持动态字体、深浅色、安全区和 VoiceOver 标签。

助手默认使用对话布局和绽放动效。布局、动效和减少动态效果通过 AppStorage 保存在设备上，键名由服务地址与账户标识的摘要派生。AssistantMotion 用 Canvas 绘制当前阶段，进入后台、系统要求减少动态效果或用户关闭动效时停止循环。动效选项只读本地示例。分栏布局在内容宽度达到 780 pt 且未启用辅助字号时显示 TurnInspector，其他情况使用系统面板。用户向上翻看、展开记录或阅读详情时暂停自动跟随。

`Design/` 复用卡片、图标、空状态和 Markdown；`Core/` 统一 JSON、Decimal/时间显示、Keychain、REST、SSE、Workspace 与合成数据；`Features/` 按业务拆分。大规模/复杂管理继续通过现有网页；不声称原生首版完全替代所有管理员或工资/导入/批量工作流。

设计依据：[Apple Adopting Liquid Glass](https://developer.apple.com/documentation/technologyoverviews/adopting-liquid-glass)、[Build a SwiftUI app with the new design](https://developer.apple.com/videos/play/wwdc2025/323/)。优先原生结构和控件，不为玻璃效果添加覆盖内容的自制导航条。

## 身份与数据

沿用 [REST 契约](../development/API_CONVENTIONS.md) 的本人 Cookie/CSRF 会话。配置地址只接受 HTTPS 根地址，开发 HTTP 限 loopback；Origin 等于所选服务器，绝不把旧服务器凭据带入新地址。会话和 CSRF 通过 `WhenUnlockedThisDeviceOnly` Keychain 保存，密码不保存。

URLSession 使用 ephemeral 配置，无 URLCache / 自动 Cookie 持久化，手动发送当前会话；拒绝所有 HTTP 重定向，使用系统 TLS。上传、图片和 SSE 共用此私有连接，不能用共享 session/AsyncImage 泄露缓存或绕过重定向策略。Markdown 不执行 HTML；HTML 使用 nonPersistent WKWebView，通过 `kc-editor://bundle` 自定义协议仅载入应用打包的 HTML/JS/CSS。DOMPurify 过滤文章、CSP 禁止外部脚本/子资源，桥验证主框架、协议/主机与消息类型、大小及账户代次；不开放通用网络代理。链接只在用户点击后交给系统浏览器。

写入采用稳定的请求指纹及幂等键，未知结果保留同键；明确业务响应后清除。版本和正文摘要按服务器要求传递。没有自动重放的离线写队列。金额保持字符串，以 Decimal 格式化，不经 Double 计算余额；账户余额由服务端完整 SQL 统计，不能用最近交易列表推算总额。

凭据目录不预取正文。本人点击后先经设备密码/生物验证，再调用已有审计查看动作；演示仅使用假凭据。后台覆盖内容并清除凭据 sheet；45 秒自动隐藏，剪贴板 localOnly 且 30 秒失效，不与通用剪贴板同步。服务器的自动解锁、客户端授权和恢复策略不变。

## SSE 与工具审批

原生网络层按原始 UTF-8 字节识别 LF / CRLF，保留空行帧边界，支持多 data 行和心跳，每行/事件有 2 MiB 上限。不能使用可能跳过空行的 `AsyncBytes.lines` 直接解 SSE。事件按服务端 seq 应用；重复事件忽略，跳号暂停并提示重新取得快照。

AssistantActivity 将中间文字、思考摘要和工具步骤与最终答复分开。AssistantTrace 展示进行中的步骤，完成后可以折叠。待审批与结果未知项独立显示，审批卡呈现服务端返回的目标、风险、有效期、差异和参数。引用按来源标识重新读取，失效时显示不可用，成果链接沿用已有权限边界。

点击“回到最新”恢复跟随，新对话欢迎页保持顶部。每个对话的未发送文字/附件 ID 只在账户内存中暂存，退出或过期清除。后台暂停 SSE，回前台续接；最多五次有界退避，仍失败提供手动继续。重新连接先 GET 现有 run 快照，再以 event_seq/Last-Event-ID 续读原 run 的 GET SSE；不会重新发送 POST /runs、外部工具或用户消息。思考摘要、工具参数/状态、回复和用量共享持久事件语义。允许/拒绝提交服务端原指纹，只批准本次具体动作，不提供关闭审批的选项。原生端不保存或调用模型 API Key。

图片由系统 PhotosPicker 选择，缩小至 1536 边界后编码为 JPEG，移除来源元数据，再走现有 5 MiB 图片端点。模型未启用图片则禁用选择与发送。移除未发送的附件时等待服务端确认，再清理预览与对应草稿。处理期间禁止发送和切换对话，响应返回后核对会话代次。私有图片加载走会话网络层，不把 Base64 或图片正文放进日志。未知/不完整 Token 数据保留原状态，缺失不显示为零。

## 文档搜索与来源

`DocumentRetrieval.swift` 定义查询、分组、位置与固定证据校验。知识库页通过 SwiftUI 搜索栏和筛选表单按服务端范围检索，长按页面可限定本页与子页。搜索条件变化时取消上一请求，输入稳定 350 毫秒后查询。仅标题按 20 份翻页，包含本人仅阅读页面。最近文档列表不限制检索范围。

从结果或助手的片段来源进入 `DocumentView` 时，先用 `kb_read_chunk` 核对三个标识和同版上下文。固定版禁止编辑，复制可鉴权打开的 Web 链接。文章原件暂不可读时只能展示同版解析内容，授权失败不展示。另设“打开当前文档”。[协议](DOCUMENT_RETRIEVAL.md)和[联调](../../tools/qa/retrieval/README.md)与其他客户端共用。

## 段落、引用与模板

`Core/DocumentBlocks.swift` 校验站内相对地址、编辑基线、模板版本和采纳下标。`Features/DocumentLinksView.swift`、`DocumentParagraphs.swift` 与 `SpaceTemplates.swift` 分别处理原生跳转和插入、分批读段与修改建议、模板保存与汇总。链接在当前服务器重新鉴权。HTML 使用受控编辑器，文本和 Markdown 记录 UTF-16 选择区间后回填。选段页进入后台时暂停追踪，回到前台核验账户范围再读取执行状态。见[完整契约](DOCUMENT_BLOCKS.md)与[专项测试](../../tools/qa/blocks/README.md)。

## 私人文档草稿与共用编辑器

`ArticleDraftSession` 以独立 UUID、原件 hash/version 和服务器 expected_version 保存私人草稿。每次编辑先写本机 AES-GCM 副本；服务器+用户 ID 作为 AAD 和文件名哈希的范围，密钥仅在 ThisDeviceOnly Keychain，文件完全保护并排除备份，总缓存上限 32 MiB。900 ms 防抖、最长 5 秒等待后同步；在途载荷与幂等键一起加密保存，恢复时先核对原请求，再同步新的正文。冲突保留双方，只有本人确认发布才更新公开原件。退出先使编辑会话失效，再清除对应本机副本；会话过期保留恢复副本。

`MobileContentView` 与 Android 复用 `web/src/mobile` 的 Tiptap 和安全内容过滤。编辑器按 documentKey 初始化一次，原生回传不能反向覆盖正在输入的正文/中文组合输入；关闭/发布前读回最新快照并检查待归档图片。字体、主题和只读/发布状态仍可单独更新。正文高度有界，宽表格独立横向滚动。Xcode 构建仅打包锁定的已有网页依赖，不从远端运行编辑器。

## 原生语音输入

`Core/SpeechInput` 统一语音状态、规范 WAV、服务端配置/秒数、待核对请求和短期结果；`Core/SpeechAudio` 负责 AVAudioEngine 内存采集、AVAudioConverter 下混/重采样、AVAudioFile 分块读取和内存试听；`Features/SpeechInputView` 使用原生 sheet、明确取消/确认的 alert 和可编辑转写。它不使用 Apple Speech 云识别、不把供应商密钥发给手机，调用已上线的 [ASR 契约](ASSISTANT_SPEECH.md)。

- 麦克风权限仅在本人点击后通过 `AVAudioApplication` 请求；权限票据隔离取消、后台和迟到结果。iOS 27 错误可捕获的 tap 安装接口不使用抛 Objective-C 异常的旧重载；音频回调在非 MainActor 上创建，由锁保护有界转换器，UI 只定期读进度。通话、离开前台和设备断连停止，不自动恢复录音。
- 音频最大 120 秒 / 3,840,044 字节规范 WAV，导入原文件最大 8 MiB；分块转换和常驻内存均有上限，不复制或创建音频缓存文件。播放也使用 Data；关闭/退出释放引擎、播放器、转换任务及引用。系统文件提供器自身的缓存不属于应用原音频副本。
- 连接 ID/版本绑定显式确认时的请求，沿用私有 URLSession、Cookie/CSRF、Origin、禁止重定向和服务器额度。语音等待允许 180 秒、响应上限 1 MiB；PUT 没有自动重试，断线/超时进入待查询状态，GET 不触发新的识别。明确 4xx（除 408）展示原拒绝原因。
- 语音面板绑定服务器登录代次和助手草稿代次；退出、换账号/服务器、切换会话、新建或发送后，迟到回包不能替换另一个输入框。插入追加至现有草稿，按 Unicode scalar 检查 16000 字符，不自动创建聊天或触发工具。
- 最近结果合并本人短期缓存和本人 `assistant` 用途的未知/进行中元数据；不把管理员连通测试混入。文字清除不清除时长记录，缓存 TTL、账户隔离和恢复围栏仍由服务器执行。

麦克风用途写入 Info.plist；PrivacyInfo 声明语音和用户内容仅用于应用功能、与本人账户关联、不追踪。实际发布 App Store 前仍须结合部署供应商复核完整应用的隐私申报。本轮未采集真实麦克风，真实设备的录音/耳机路由与供应商准确率仍待补验。

Apple 依据：[录音权限](https://developer.apple.com/documentation/avfaudio/avaudioapplication/requestrecordpermission(completionhandler:))、[采样率转换](https://developer.apple.com/documentation/technotes/tn3136-avaudioconverter-performing-sample-rate-conversions)、[隐私数据用途](https://developer.apple.com/documentation/bundleresources/describing-data-use-in-privacy-manifests)；接口以当前安装 SDK 头文件和实际编译核对。

## 验证与发布

`tools/ios/test_contracts.sh` 在本机以内存 URLProtocol 验证会话、金额、时区、SSE、幂等和状态机；`test_integration.sh` 只允许固定 `127.0.0.1:18055` 合成服务；后者通过真实现有后端与模拟模型验证文章/待办/记账/图片/审批，不使用生产或真实云模型。`tools/ios/test_mobile_integration.sh` 连接独立的 `127.0.0.1:18066` 合成服务，验证文章草稿、账户隔离、附件移除和外观设置恢复。

`tools/dev/ios_preview.py` 仅使用 PG18 `kc_ios_preview_20261022` / 15440 和 `.local/ios-preview/`。它不是 pytest 回归库，不重置任何旧预览；启动前先创建独立库。UI tests 仅启动内存演示，结果留 `.local/ios/`。Apple 运行时下载、构建、设备和测试诊断见日期验收报告。

模拟器运行不需要 Apple 账号；真机/分发的签名、设备信任、TestFlight/App Store 资料和隐私申报另行实测。iOS 客户端增加不要求重部署服务器或重建现有数据库。

语音验收固定使用 18065 / `kc_ios_speech_preview_20261117` 与本机合成供应商，`tools/ios/test_speech_integration.sh` 校验上传、幂等、计量、跨账户拒绝和结果清除。`test_contracts.sh` 同时执行真实 AVAudioConverter/文件解码和语音状态机；UI 验收仅使用内存演示音频，不申请系统麦克风。

移动体验联调 `tools/ios/test_mobile_integration.sh` 固定使用既有 Android 独立 18066 / `kc_android_preview_20261117`；只创建和清理自身合成记录、恢复原账户主题，不能指向生产或 pytest 库。
