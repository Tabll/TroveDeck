# Apple 内购验签信任锚

`AppleRootCA-G3.cer` 是公开 DER 根证书，不是账户私钥。

- 官方入口：https://www.apple.com/certificateauthority/
- SHA-256：`63343abfb89a6a03ebb57e9b3f5fa7be7c4f5c756f3017b3a8c488c3653e9179`
- Apple 公布的指纹：https://support.apple.com/en-mo/121672
- 本次官方文件端点返回 403，从 https://distfiles.macports.org/apple-pki-bundle/AppleRootCA-G3.cer 获取相同字节，并核对上述官方指纹。

服务器仅信任此锚，启用 SDK 在线证书撤销检查，限定 Sandbox 和配置的 Bundle ID；不接受 Xcode 或 Production 交易。
