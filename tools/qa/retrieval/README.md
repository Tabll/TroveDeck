# 文档检索回归

全部命令从仓库根目录运行。样本、用户名与问题都是合成的。实际结果见[第一阶段验证记录](../../../docs/development/DOCUMENT_RETRIEVAL_QA.md)。不要在预览、真实账户或现有索引上跑 pytest，不要将真实资料、令牌、截屏或数据库加入仓库。

## 离线样本与单元测试

`manifest.json` 列出两类资料库、隔离账户和各文件状态。`cases.jsonl` 每行一个问题，`gold` 中每个证据单元都要求同一片段同时包含该单元的所有短语，比较时忽略空白和大小写。多个单元可来自不同片段。空 `gold` 需要人工复核，不能简单用是否返回向量结果评分。

```sh
uv sync --frozen --all-extras
uv run --frozen --all-extras python tools/qa/retrieval/score.py
uv run --frozen --all-extras python tools/qa/retrieval/score.py --compare
uv run --frozen --all-extras python tools/qa/retrieval/score.py --preview F1
```

第一条 Python 命令检查 ID、文件、授权与标注。第二条运行两版解析器，统计单片段容纳证据的上限，不做检索。第三条打印指定合成文档的源文件、两版可引用文字与位置、实际向量输入，预览只接受样例库中可检索的 ID。可另传本地 JSONL 预测文件，每题一行，如 `{"id":"Q01","mode":"hybrid","items":[{"doc":"R1","text":"实际返回的文字"}]}`。必须覆盖整套问题，每题最多 20 项。出现越权候选返回非零。

先按[开发起步](../../../docs/development/START_HERE.md#回归数据库隔离)核对 PG18 容器与本机回环端口，选择**新建的空回归库**。下面使用示例名称。已存在的同名库请先停下确认归属。pytest 会清空目标库。

```sh
export KC_TEST_DATABASE=kc_test_document_retrieval
export KC_TEST_PORT=15440
export KC_TEST_DB_CONTAINER=knowledgecenter-dependencies-db-1
docker port "$KC_TEST_DB_CONTAINER" 5432/tcp
docker exec "$KC_TEST_DB_CONTAINER" createdb -U kc_test "$KC_TEST_DATABASE"
uv run --frozen --all-extras pytest -q tests/test_retrieval.py tests/test_document_structure.py
```

## 本地真实模型与索引

下列联调要求本机独占的空 Qdrant（HTTP 16348）和固定 BGE-M3（16349），不得复用预览或正式依赖。示例适用于已按 [模型容器](../../../services/models/Dockerfile)准备 CPU wheel 和镜像的环境。`MODEL_DIR` 指向校验过 manifest 与文件哈希的公开模型副本，挂载目录必须在容器内可读。`MODEL_IMAGE` 为本次测试专用镜像名，含当前 `services/models/server.py`。端口或容器被占用、来源不确定时先停止操作，避免接入已有服务。

```sh
umask 077
: "${MODEL_DIR:?set the path to the verified offline weight directory}"
: "${MODEL_IMAGE:?set the local CPU model image name}"
docker run -d --rm --name trovedeck-retrieval-qa-qdrant \
  -p 127.0.0.1:16348:6333 qdrant/qdrant:v1.20.4
docker run -d --rm --name trovedeck-retrieval-qa-models \
  --platform linux/amd64 --cpus 2 --memory 6g \
  -p 127.0.0.1:16349:8000 -v "$MODEL_DIR:/model:ro" \
  -e KB_EMBEDDING_REVISION=5617a9f61b028005a4858fdac845db406aefb181 "$MODEL_IMAGE"
curl --fail http://127.0.0.1:16349/healthz
curl --fail http://127.0.0.1:16348/healthz
```

等待模型载入再验证。`measure.py` 要求上一节的三个变量和已完成结构升级的独立回归库。不要与 pytest 并发。测量时在同一 PostgreSQL 事务内用临时表遮蔽业务表，结束回滚。每次生成独立集合并在结束时删除。任何降级或无权标题都会中止测量。直接测 `top_k=6` 与请求 20 条后再计算各 K 的结果分开记录。

```sh
umask 077
out=$(mktemp -d .local/retrieval-compare.XXXXXX)
git archive 8f112fb src | tar -x -C "$out"
test -s "$out/src/knowledgecenter/knowledge.py" || exit 1
py=$(uv run --frozen --all-extras python -c 'import sys; print(sys.executable)')
for variant in plain extra; do
  set -- --verify-six
  if [ "$variant" = extra ]; then set -- "$@" --distractors; fi
  PYTHONPATH="$out/src" "$py" tools/qa/retrieval/measure.py "$@" > "$out/base-$variant.json"
  PYTHONPATH="$PWD/src" "$py" tools/qa/retrieval/measure.py "$@" --legacy-split > "$out/ranking-$variant.json"
  PYTHONPATH="$PWD/src" "$py" tools/qa/retrieval/measure.py "$@" > "$out/structure-$variant.json"
done
```

基线需要本地包含 `8f112fb` 的完整 Git 历史。先确认成功解包，避免因为路径缺失导入当前版本。`--distractors` 在临时目录增加 12 组共 96 份近主题文本，原有问题、范围和证据保持不变。工作量测试只限单进程本机，不能据此估算真实双客户端性能。

## 四端与助手

先构建 Web。使用空库 `kc_retrieval_mobile_preview`、新的 `.local/retrieval-mobile`、专用索引与回环 18066，不能同时运行普通 Android 预览。只用独立模拟器和空浏览器上下文。工具沿用[Android 的合成账户](../../../android/README.md#合成数据边界)，不会调用真实对话供应商。

```sh
npm ci --prefix web
npm run test --prefix web
npm run build --prefix web
docker exec "$KC_TEST_DB_CONTAINER" createdb -U kc_test kc_retrieval_mobile_preview
uv run --frozen --all-extras python -m tools.qa.retrieval.mobile serve
```

另开终端执行以下步骤。`prepare` 只执行一次，由真实 Worker 处理 11 份文档，再修改两份政策但保留上一版索引。`titles` 增加 21 篇仅阅读页面。不要启动持续 Worker。标题翻页、旧版提示和跨空间断言依赖这个状态。

```sh
uv run --frozen --all-extras python -m tools.qa.retrieval.mobile prepare
uv run --frozen --all-extras python -m tools.qa.retrieval.mobile titles
uv run --frozen --all-extras python -m tools.qa.retrieval.check_mcp --paired
```

MCP 脚本登录本机合成账户、签发单库只读客户端令牌、通过 SDK 比对 REST，并在退出时撤销。`--paired` 可选，暖机后同时发 20 对请求，逐对检查首条证据并记录入口耗时。助手引用、预算和撤权由 `tests/test_retrieval.py` 覆盖。无答案场景要另用获准的对话模型人工判读，不将标题命中或向量相似当作正确回答。

网页操作需要系统 Chrome。示例把可选测试工具装在独立目录，应用依赖不变。

```sh
umask 077
npm install --ignore-scripts --no-audit --no-fund --prefix .local/retrieval-browser playwright-core@1.66.1
export NODE_PATH="$PWD/.local/retrieval-browser/node_modules"
node tools/qa/retrieval/browser.mjs
```

使用 [iOS](../../../ios/README.md) 或 [Android](../../../android/README.md) 所需的本机工具链。18066 联调需要先完成标题准备。Android 使用项目专用 AVD，验证设备认证另按 Android 入口的合成设备说明进行。

```sh
tools/ios/test_contracts.sh
tools/ios/native.sh test
KC_RETRIEVAL_QA=1 tools/ios/test_mobile_integration.sh
tools/android/native.sh check
KC_RETRIEVAL_QA=1 tools/android/native.sh integration
```

## 旧索引升级和故障降级

可选升级演练用另一个新空库和目录 `.local/retrieval-upgrade`，只监听回环 18067。第一终端先保持测试模型运行，再启动旧绑定预览。

```sh
docker exec "$KC_TEST_DB_CONTAINER" createdb -U kc_test kc_retrieval_upgrade_preview
KC_RETRIEVAL_UPGRADE=1 uv run --frozen --all-extras python -m tools.qa.retrieval.mobile serve
```

第二终端执行一次以下命令。脚本通过管理员接口与 Worker 验证首次导入、读旧版、取消、重建、恢复、切换与重读历史片段。不要对升级预览执行 `prepare`。

```sh
KC_RETRIEVAL_UPGRADE=1 uv run --frozen --all-extras python -m tools.qa.retrieval.upgrade
```

完成其他在线测试后，在仍保持 18066 运行时仅停止本次新建的专用模型，并复核降级。下面的容器名仅适用于使用前述命令创建的实例。

```sh
docker stop trovedeck-retrieval-qa-models
uv run --frozen --all-extras python -m tools.qa.retrieval.check_mcp --offline
node tools/qa/retrieval/browser.mjs --offline
KC_RETRIEVAL_QA=1 KC_RETRIEVAL_OFFLINE=1 tools/ios/test_mobile_integration.sh
KC_RETRIEVAL_QA=1 KC_RETRIEVAL_OFFLINE=1 tools/android/native.sh integration
```

预览也有登录频率限制。同一来源默认 15 分钟最多 10 次尝试，反复运行或同机连续跑多端时分批验证。遇到 429 先等待窗口释放，再运行未完成的客户端。离线参数只改变测试预期，必须真实停掉本轮专用模型。

结束后用 Ctrl+C 停止两个预览，确认进程退出、数据库无活动连接、名称和创建记录完全吻合，再按开发指南清理本次空库衍生的测试库、本次专用 Qdrant 及对应的临时目录。保留的结果必须脱敏，目录权限 0700、文件 0600。不要清空已有预览、数据库卷或共享模型缓存。
