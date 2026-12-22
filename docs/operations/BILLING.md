# 订阅沙盒与找回邮件运维

设计契约见 [BILLING](../architecture/BILLING.md)。默认情况下真实收款保持关闭，不能将本文档的沙盒配置直接用于生产收款。所有私钥、SMTP 密码与回调密钥均通过后台加密存入保险库，严禁写入 Git、命令行参数或聊天记录。

## 管理后台配置顺序

进入「管理后台 → 订阅与账单」：

1. 先在会员管理中创建 VIP 套餐。
2. 配置对应渠道（Apple 沙盒 / Paddle 沙盒 / SMTP 找回邮件）并保存加密凭据。
3. 建立商品映射（商品额度在保存时冻结为快照，后续调整套餐不追溯已有订阅）。
4. 按需为指定测试账户开启沙盒测试资格。生产环境中测试账户仅看到独立沙盒账单，不改写正式会员权益；完整额度联调可在独立 `development` / `test` 环境开启 `KB_BILLING_SANDBOX_ENTITLEMENTS=true`。

## Apple StoreKit 2 沙盒配置

在 Apple Developer 与 App Store Connect 中准备你自己的应用标识，并在管理后台填写：

| 配置项 | 说明 |
| --- | --- |
| Bundle ID | 应用的准确 Bundle ID（不可使用通配符，例如工程默认 `cn.tabll.knowledgecenter` 或你自定义的 Bundle ID） |
| App Apple ID | App Store Connect 中创建的纯数字 App ID |
| Issuer ID / Key ID | App Store Connect 生成的 App 内购买专用 API 密钥标识 |
| Private Key (`.p8`) | 一次性下载的私钥内容，建议本机以 `0600` 权限保存在 `.local/access/apple/` |
| Sandbox 通知地址 | `https://<your-domain>/api/v1/billing/callbacks/apple` |

关键边界：

- `AppleRootCA-G3` 公共证书随代码提供，在线证书状态检查需要服务器可外连 Apple OCSP / Sandbox API，不要为绕过网络问题关闭验签。
- 真实沙盒购买需要账户持有人签署有效的「付费 App 协议」、在 App Store Connect 配置好订阅组与商品、准备 Sandbox Apple Account 并使用开发签名真机或 TestFlight 测试；Xcode 本地 StoreKit 交易不会由服务端发放权益。
- 通过后台触发 Apple Server API `requestTestNotification` 仅证明公网回调链路可达，不等同于真实购买、续订或退款验收。

## Paddle 网页沙盒配置

- 后台填写 Sandbox API Key（`pdl_sdbx_apikey_` 前缀）、通知 HMAC 签名密钥及沙盒托管收银台链接（仅允许 `https://sandbox.pay.paddle.io/checkout/hsc_…`，不含查询参数）。
- 服务端固定连接 `sandbox-api.paddle.com`，回调路径为 `https://<your-domain>/api/v1/billing/callbacks/paddle`，至少订阅 `transaction`、`subscription`、`adjustment` 状态事件。
- 在 Paddle 沙盒创建周期价格后，将 `pri_…` 映射为本站商品，金额、币种和周期需保持一致。遇到未知订单时，管理员可按渠道交易编号 `txn_…` 主动查单核对。

## SMTP 与账户找回邮件

- 支持 TLS `465` 或 STARTTLS `587` 的公网 SMTP 服务；必须正确配置 `KB_PUBLIC_BASE_URL` 为本站正式 HTTPS 根地址。
- 邮箱绑定前要求验证当前登录密码并发送一次性确认链接；密码重置不会重新初始化凭据保险库。
- 发送状态未知时不自动重发，用户可重新申请新链接。备份恢复后邮件与支付外发均自动停用，需人工核对后再逐项启用。

## 升级与隔离探针

部署包含订阅表结构（schema `0028`）的版本前，可先在服务器上传 `tools/ops/billing_probe.py` 至运维用户家目录（或 `KC_STAGE_DIR`），使用隔离探针验证非空相邻迁移、真实 `kc_app` / `kc_vault` 角色分离与账户隔离：

```sh
python3 tools/ops/remote.py tools/ops/verify_assistant_runtime.py --sudo \
  --script-arg=--component --script-arg=billing \
  --script-arg=--image --script-arg=knowledgecenter/service:0.1.0
```

正式升级前务必先完成并核对近一小时的完整加密检查点，切勿用 `pytest` 连接生产或预览数据库。
