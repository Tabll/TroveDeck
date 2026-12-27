# 文档第二阶段联调

[验收记录](../../../docs/development/DOCUMENT_BLOCKS_QA.md) · [内容块与复用设计](../../../docs/architecture/DOCUMENT_BLOCKS.md) · [检索回归](../retrieval/README.md)

所有命令在仓库根目录运行。只使用空的本机合成环境、Chrome 临时上下文和专用模拟器。不要载入个人部署配置、访问令牌、真实模型连接或生产资料。联调会写入合成草稿、模板、会话和版本，重复运行会累积数据。日志、截图、客户端状态和数据库均不提交。

## 1. 回归库

按[开发起步](../../../docs/development/START_HERE.md#回归数据库隔离)核对本机 PostgreSQL 18、容器和端口。以下示例要求新建的空库，遇到同名库先确认归属。pytest 会清空目标库，三个环境变量必须同时指定。以下两个 pytest 命令任选其一，不要并发执行。

```sh
umask 077
uv sync --frozen --all-extras
npm ci --prefix web
npm run test --prefix web
npm run build --prefix web
export KC_TEST_DATABASE=kc_test_document_blocks_p2_20261227
export KC_TEST_PORT=15440
export KC_TEST_DB_CONTAINER=knowledgecenter-dependencies-db-1
docker port "$KC_TEST_DB_CONTAINER" 5432/tcp
docker exec "$KC_TEST_DB_CONTAINER" createdb -U kc_test "$KC_TEST_DATABASE"
uv run --frozen --all-extras pytest -q tests/test_document_blocks.py tests/test_document_paragraphs.py tests/test_restore_drill.py
# 或执行全套
uv run --frozen --all-extras pytest -q
```

[块与关系测试](../../../tests/test_document_blocks.py)包含扫描换版、迁移结构和降级保护。[段落测试](../../../tests/test_document_paragraphs.py)包含真实 MCP SDK、并发采纳和逐段证据。[恢复演练](../../../tests/test_restore_drill.py)走加密备份与恢复流程，需按开发指南准备 Docker 依赖。

验证候选镜像的 `0028 → 0029` 非空升级时，按[部署手册](../../../docs/operations/DEPLOYMENT.md#数据库迁移模型与调度边界)选择 `--component blocks`。该探针只接受验证器创建的空数据库和容器内临时目录，不使用上述 pytest 数据库。

## 2. 一套独立的 18066 联调服务

停止其他占用 18066 的合成预览后再启动。下面的预览库和目录必须同时为空，或属于同一次成功播种。不要将此库赋给 `KC_TEST_DATABASE`。服务只绑定回环地址，使用[本地助手协议样例](../../dev/assistant_fixture.py)和[Android 合成账户](../../../android/README.md#合成数据边界)。初次启动生成包含表格、同步引用、仅阅读页面和简报模板的两个独立空间。

```sh
umask 077
docker exec "$KC_TEST_DB_CONTAINER" createdb -U kc_test kc_workspace_p2_preview_20261227
uv run --frozen --all-extras python -m tools.qa.blocks.preview
```

另开终端逐项运行。需要本机已安装 Chrome 和 Node.js。仅为联调安装 Playwright 驱动，项目运行时依赖保持不变。脚本只向本机回环地址发请求，页面检查失败时查看 `.local/workspace-p2-preview/screens/`，注意截图里含合成用户会话内容。

```sh
umask 077
npm install --prefix .local/workspace-p2-qa --no-save --no-package-lock --ignore-scripts playwright-core@1.66.1
NODE_PATH="$PWD/.local/workspace-p2-qa/node_modules" node tools/qa/blocks/browser.mjs
uv run --frozen --all-extras python -m tools.qa.blocks.protocols
```

浏览器检查发布、选段、草稿、关联、模板和窄屏布局。协议脚本在真实 HTTP 接口运行三种模型协议的问答和提案，最后通过 MCP SDK 提交修改，再由本人通过 REST 采纳并核对。临时 MCP 客户端在测试结束撤销。请顺序执行各端的联网用例，以免不同测试同时操作同一合成账户。重复运行时注意登录限流，默认同一地址或同一用户名 15 分钟最多 10 次。收到 429 后等窗口恢复，保留限流设置。

## 3. 原生客户端

iOS 使用[原生开发指南](../../../ios/README.md)中的 Xcode 和 iOS 27。先检查模拟器列表，创建一台名为 `TroveDeck Blocks QA` 的空模拟器，并将返回的 UDID 传给测试。专用名称用于隔离会登录合成账户的界面用例。其他模拟器会跳过该项。`native.sh` 会将选中的 UDID 记入 `.local/ios/device-id`。

```sh
umask 077
bash tools/ios/test_contracts.sh
bash tools/ios/native.sh build
KC_BLOCKS_QA=1 bash tools/ios/test_mobile_integration.sh
xcrun simctl list runtimes
xcrun simctl list devices available
device=$(xcrun simctl create "TroveDeck Blocks QA" com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro com.apple.CoreSimulator.SimRuntime.iOS-27-0)
KC_IOS_DEVICE_ID="${device:?missing simulator ID}" bash tools/ios/native.sh test
```

Android 按[原生开发指南](../../../android/README.md)准备 API 36.1 ARM64 和 Gradle。`KC_BLOCKS_QA=1` 会让启动脚本改用 `.local/workspace-p2-qa/device/` 下的无窗口 AVD。先确认 5580 空闲，在单独终端启动，待开机完成后在测试终端核对序列号、路径和 `sys.boot_completed=1`。只连接这台合成模拟器。

```sh
umask 077
KC_BLOCKS_QA=1 bash tools/android/emulator.sh
```

```sh
umask 077
adb devices
adb -s emulator-5580 emu avd path
adb -s emulator-5580 shell getprop sys.boot_completed
bash tools/android/native.sh check
KC_ANDROID_SERIAL=emulator-5580 KC_BLOCKS_QA=1 bash tools/android/native.sh integration
```

检索和设备认证的可选用例需要各自的样本库、模型开关与专用测试 PIN。先关掉本预览，再按[四端检索联调](../retrieval/README.md#四端与助手)和 Android 指南分别运行。不要在个人设备设置测试 PIN。

## 4. 人工复查与收尾

- 从“售后操作指南”打开同步引用，在“季度回顾 · 改进计划”核对来源段落和入链。编辑发布后回到指南，确认同步摘录更新。最后执行这一步，以免改变自动化所需的初始样本。
- 对“仅供阅读 · 工作草记”查看本人的块列表，确认不能把内容发给助手。用另一个账户核对跨账户链接不会暴露标题或正文。
- 停止本次预览与专用模拟器。核对实例标识、数据目录归属和活动连接后，只清理本次创建的数据库和测试设备。不要停共享 PostgreSQL 或重置其他预览。
