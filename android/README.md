# TroveDeck Android 客户端

Kotlin + Jetpack Compose 原生客户端，使用现有 TroveDeck REST / SSE / ASR 接口。最低 Android 10（API 29）；本轮在 Android 16 / API 36.1 ARM64 专用模拟器验收。服务器、iOS 与网页继续独立运行。

## Android Studio 打开

1. 打开本目录 `android/`，使用 Android Studio 自带 JBR 21。
2. SDK Manager 安装 Android SDK Platform 36.1、Build Tools 36.1.0 和 Platform Tools。模拟器使用 API 36.1 Google Play ARM64 镜像。
3. 在项目根目录按 `.node-version` 安装 Node，然后运行 `npm ci --prefix web`。Gradle 构建时自动打包本地富文本编辑器，不加载远程网页应用。
4. Gradle 同步后运行 `app`。本机 `local.properties`、Gradle 缓存、编辑器生成文件和 APK 均不提交。

工具固定：Gradle 8.13（Wrapper 带官方 SHA-256）、AGP 8.13.2、Kotlin 2.2.21、Compose BOM 2025.10.01。Java 字节码目标 17；compileSdk 36.1、targetSdk 36。依赖写在 [app/build.gradle.kts](app/build.gradle.kts)，不要求 NDK。

## 当前 Mac 上运行

在仓库根目录执行：

```sh
# 首次安装网页编辑器依赖；本机已有按开发指南配置的 Node 环境。
npm ci --prefix web

# 独立预览需要已经存在的 kc_android_preview_20261117 数据库；见下节。
.local/venv-deps/bin/python -m tools.dev.android_preview
```

另一个终端：

```sh
bash tools/android/emulator.sh
```

再一个终端：

```sh
bash tools/android/native.sh run
```

`emulator.sh` 仅创建/运行 `.local/android/avd/KnowledgeCenter_API_36_1.avd`，端口 5580，不修改已有 AVD，不执行 wipe。自动化模式 `-no-audio` 不采集 Mac 麦克风。`native.sh` 明确使用 `emulator-5580`，通过 `adb reverse` 把设备的 127.0.0.1:18066 映射到本机服务。默认缓存放 `.local/android/gradle`，已有本机官方 Gradle 分发包可复用；其他电脑使用 Wrapper 下载并校验。

点击调试登录页 **进入本机合成预览** 即可使用。合成账号是 `assistant-preview` / `synthetic-assistant-password`；不应改成生产密码。仅调试包允许 loopback HTTP，正式包必须 HTTPS。在登录页“服务器设置”输入服务器根地址即可连接已有系统，管理员仍在网页配置模型和语音连接，客户端不保存供应商 API Key。

这台 Mac 的 SDK 位于 `~/Library/Android/sdk`，JBR 位于 `/Applications/Android Studio.app/Contents/jbr/Contents/Home`。其他平台通过 `ANDROID_SDK_ROOT` / `ANDROID_HOME` 与 `JAVA_HOME` 指定；ARM64 模拟器脚本专用于 Apple Silicon。指定其他已授权设备使用 `KC_ANDROID_SERIAL`，设备认证自动化只允许项目专用 AVD。

## 合成数据边界

预览端口 **18066**，PostgreSQL 18 容器 `knowledgecenter-dependencies-db-1` / 15440，数据库 **`kc_android_preview_20261117`**。它不是 pytest 目标，也不是生产库。第一次启动前由开发者在现有独立测试数据库实例创建该空库；脚本核对名称与端口后迁移，不创建/清空其他库。

原件和机器材料保存在 `.local/android-preview`，与正式 NAS、OSS 和恢复材料隔离。脚本初始化两篇图文/Markdown 文章、三个待办、一个合成资金账户及一条合成凭据；重复启动不清空内容。模拟模型和 ASR 仅返回合成结果，不连接真实供应商。未启动 Worker / Qdrant 时，上传文档的索引状态不能当作完整语义检索验收。

## 使用

- **工作台**：文档、助手、待办、账本、日历、保险库与会员用量。主题色及浅色/深色/跟随系统按账户同步。
- **助手**：点模型名选择共享模型、思考级别、内部工具、授权 MCP 与资料库范围；图片选择、Markdown、思考摘要与工具过程、允许/拒绝审批、停止生成、历史归档/恢复/批量删除。有用量报告时点回复下方的用量图标查看；旧消息未全部加载时明确标为已加载部分。
- **断线**：先读既有 run 快照，再使用事件序号与 `Last-Event-ID` 续接 GET。不会自动重发提问；后台暂停接收，前台恢复。五次重连失败后保留手动“继续接收”。写入结果未知保留幂等键，显式重试使用原键。
- **语音**：点击后申请权限，录音或选择音频；本机转为 16 kHz / 单声道 / PCM16 WAV，最长 120 秒且受后台配置与套餐额度限制。试听后确认上传，可编辑转写并追加到输入框，不自动发送。未知结果查询原请求，支持本人近期转写恢复和清除。
- **文档**：HTML / Markdown / 文本阅读编辑；富文本支持标题、强调、列表、引用、表格、对齐、图片、撤销重做与网页图文粘贴。新增文章可设“参与检索 / 仅阅读”。每次编辑保存加密本机副本，900 ms 防抖、持续编辑最长 5 秒发起服务器同步；未确认同步不会显示已保存。支持多份本机草稿、服务器草稿、确认发布、版本对比/恢复及回收站恢复/确认彻底删除。版本冲突保留内容，由用户核对，不覆盖新原文。
- **保险库**：只先读取目录；系统生物识别或锁屏密码认证后读取所选秘密。默认遮罩，45 秒或切后台隐藏，页面禁止截图；复制加敏感标记，30 秒后尝试清除仍匹配本次复制值的剪贴板，后台访问受 Android 系统限制。未设置设备锁时需先设置。恢复材料使用本人登录密码验证后，经系统文件保存器导出，再本人确认保存。
- **待办与账本**：待办创建/完成/截止日期/分配，账本账户余额、交易明细与确认收入/支出，日历查看日程。金额以 Decimal 字符串传输，统计来自服务器。

文档树/标签/批量组织、复杂账本导入与工资配置、长期记忆管理、后台配置等高级管理继续使用网页；本版不是所有网页设置的原生复制。PDF 等上传原件当前提供解析文字阅读，不能直接改写该原始二进制格式。后台运行由服务器负责，安卓端不新增常驻执行器。

文档搜索覆盖服务器授权范围，独立支持原词检索与标题翻页。从搜索和助手来源核对固定版本、上下文与旧版提示。文档详情可限定本页及子页。按[检索联调步骤](../tools/qa/retrieval/README.md)启动独立合成服务后，可用 `KC_RETRIEVAL_QA=1 tools/android/native.sh integration` 运行扩展检索测试。

## 文档内容块和模板

连接支持 schema 0029 的服务后，在文章打开段落定位、双向链接、空间模板和选段问答。编辑器用链接按钮在光标处插入页面或同步引用。修改建议按段勾选，采纳结果与模板副本均以新私人草稿打开，需单独发布。

[专项联调](../tools/qa/blocks/README.md)通过 `KC_BLOCKS_QA=1` 启用单独的合成预览和测试。专用 AVD 目录与日常开发隔离。不要把真机、日常模拟器或其他预览当成本项测试环境。

## 移动交互

[原生工作台使用说明](../docs/product/USER_GUIDE.md#ios-和-android-工作台)涵盖首页、键盘、布局、动效与审批。点顶部模型名或输入区调节图标打开底部面板。对话、分栏和专注以及绽放、星轨、声波按当前设备和账号分别记忆。动效预览只读本机示例，审批和结果待核对的操作在所有布局中独立显示。横屏软键盘占用较高时，输入和发送排在一行。上传或移除图片期间保留文字并暂停发送与切换对话。

手机使用底部导航；宽度达到 720 dp 后切为侧栏，短横屏隐藏侧栏文字并保留可访问名称，侧栏可滚动。普通内容最大 840 dp、编辑器最大 1040 dp、助手最大 1180 dp；模块保留阅读位置。键盘弹出时收起底部导航，系统返回优先关闭键盘，输入区提供收起键盘入口。

助手回看历史时暂停自动跟随，点击“回到最新”恢复；不同对话的未发送文字和附件 ID 在本次账户内存中分别保留，退出/过期清除，不承诺杀进程恢复聊天输入。输入超过 16000 字符不可发送。文档正文跟随系统字体和账户外观，宽表格单独横向滚动；编辑器不会用原生回传打断中文输入，关闭/发布前读取最后正文。待办可筛选当前已加载内容，新建待办与记账在已有文字/金额时确认放弃，避免误触返回丢失。

## 验证

```sh
bash tools/android/native.sh check       # 单元、Lint、仪器测试 APK、未签名 Release
bash tools/android/native.sh integration # 专用模拟器 + 18066 真实 REST/界面
```

在仅含合成数据的专用模拟器上，可为 `am instrument` 增加 `-e kcRequireIme true`，要求横屏测试等到软件键盘真正弹出，并校验整个发送按钮位于键盘上方。宽屏验收可传 `-e kcRequireSplit true`，要求详情与对话并排，检查栏宽和工具标题行高。添加 `-e kcWorkspaceShots true` 会在当前测试应用的私有缓存保存合成工作台截图。这些选项默认关闭。截图会包含系统状态栏和输入法，只能在无私人资料的隔离模拟器中启用，不能提交到仓库。

系统身份认证验收只针对上述 AVD。先核对 `adb -s emulator-5580 emu avd name` 为 `KnowledgeCenter_API_36_1`，在该合成设备设置测试 PIN `246810`，然后：

```sh
KC_ANDROID_TEST_PIN_READY=yes bash tools/android/native.sh device-auth
```

测试不设置或猜测真实设备的锁屏密码；普通集成测试跳过需要合成 PIN 的用例。Gradle 设备测试结束可能卸载测试包，再执行 `native.sh run` 即可留在模拟器展示。

GitHub 的 `Frontend and container builds` 检查包含 Android 单元、Lint、Debug、仪器测试 APK 和未签名 Release 构建。设备用例在专用模拟器和合成服务上单独执行。架构与设计边界见 [Android 架构](../docs/architecture/ANDROID.md)。

正式签名密钥、商店上架、真机麦克风音质/生物识别、OEM 后台策略与真实供应商识别质量尚需后续实测；未签名 Release 成功不代表已发布 Android 安装包。
