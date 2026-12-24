import Foundation
import Observation
import StoreKit

@MainActor @Observable
final class StorePurchases {
    private(set) var products: [Product] = []
    private(set) var summary: JSONValue = .null
    private(set) var loading = false
    private(set) var busy = false
    var notice: String?
    var error: String?
    private var processing = Set<UInt64>()
    private var scope = ""
    private var expectedToken: UUID? { UUID(uuidString: summary["apple_account_token"].string) }
    var enabled: Bool { summary["sandbox_enabled"].bool && summary["channels"]["apple"].bool }

    func load(_ workspace: Workspace) async {
        let captured = workspace.accountScope
        guard !workspace.isDemo, workspace.user != nil else {
            products = []; summary = .null; return
        }
        loading = true
        defer { if workspace.accountScope == captured { loading = false } }
        do {
            let value = try await workspace.client.call("billing")
            guard workspace.accountScope == captured, !Task.isCancelled else { return }
            summary = value
            let ids = value["products"].array.filter { $0["provider"].string == "apple" }.map { $0["external_id"].string }
            let loaded = enabled ? try await Product.products(for: ids) : []
            guard workspace.accountScope == captured, !Task.isCancelled else { return }
            products = loaded.filter { $0.type == .autoRenewable }.sorted { $0.price < $1.price }
            error = nil
        } catch {
            guard workspace.accountScope == captured else { return }
            products = []; summary = .null
            self.error = tr("暂时无法读取订阅商品。请检查连接后刷新。")
        }
    }

    func observe(_ workspace: Workspace) async {
        let captured = workspace.accountScope
        scope = captured; products = []; summary = .null; notice = nil; error = nil; loading = false
        guard workspace.user != nil, !workspace.isDemo else { return }
        await load(workspace)
        guard scope == captured, !Task.isCancelled else { return }
        // Unfinished transactions survive app termination. Never persist raw JWS in defaults or logs.
        for await result in Transaction.unfinished {
            guard scope == captured, !Task.isCancelled else { return }
            await accept(result, workspace, captured)
        }
        for await result in Transaction.updates {
            guard scope == captured, !Task.isCancelled else { return }
            await accept(result, workspace, captured)
        }
    }

    func purchase(_ product: Product, _ workspace: Workspace) async {
        guard !busy, enabled, !workspace.isDemo else { return }
        let captured = workspace.accountScope, generation = workspace.client.sessionGeneration
        busy = true; notice = nil; error = nil
        defer { busy = false }
        do {
            await load(workspace)
            guard captured == workspace.accountScope, generation == workspace.client.sessionGeneration,
                  enabled, let token = expectedToken, products.contains(where: { $0.id == product.id }) else { return }
            if summary["subscriptions"].array.contains(where: { item in
                ["active", "grace", "billing_retry"].contains(item["status"].string)
            }) {
                throw ClientError.message(tr("已有订阅，请先恢复购买或管理现有订阅，避免重复购买。"))
            }
            // Production cannot purchase until a separate reviewed live rollout exists.
            let application = try await AppTransaction.shared
            guard case .verified(let appTransaction) = application, appTransaction.environment == .sandbox else {
                throw ClientError.message(tr("当前仅开放 Apple 沙盒。请使用 TestFlight 或已配置沙盒账户的测试安装包；正式商店购买尚未开启。"))
            }
            guard captured == workspace.accountScope, generation == workspace.client.sessionGeneration, !Task.isCancelled else { return }
            let result = try await product.purchase(options: [.appAccountToken(token)])
            guard captured == workspace.accountScope, generation == workspace.client.sessionGeneration else { return }
            switch result {
            case .success(let verified): await accept(verified, workspace, captured)
            case .pending: notice = tr("购买等待 Apple 确认。确认后会自动核对，请勿重复购买。")
            case .userCancelled: notice = tr("已取消购买。")
            @unknown default: notice = tr("购买结果待确认，请使用恢复购买核对。")
            }
        } catch {
            guard captured == workspace.accountScope else { return }
            self.error = (error as? ClientError)?.localizedDescription ?? tr("未确认购买结果。请使用恢复购买核对，避免再次付款。")
        }
    }

    func restore(_ workspace: Workspace) async {
        guard !busy, enabled, !workspace.isDemo else { return }
        let captured = workspace.accountScope
        busy = true; notice = nil; error = nil
        defer { busy = false }
        do {
            try await AppStore.sync()
            guard captured == workspace.accountScope, !Task.isCancelled else { return }
            await load(workspace)
            for await result in Transaction.currentEntitlements {
                guard captured == workspace.accountScope, !Task.isCancelled else { return }
                await accept(result, workspace, captured)
            }
            for await result in Transaction.unfinished {
                guard captured == workspace.accountScope, !Task.isCancelled else { return }
                await accept(result, workspace, captured)
            }
            if error == nil { notice = tr("恢复购买核对完成。购买归属于原项目账户，不会转移到其他账户。") }
        } catch {
            guard captured == workspace.accountScope else { return }
            self.error = tr("恢复购买未完成，请确认 Apple 沙盒账户和网络后重试。")
        }
    }

    private func accept(_ result: VerificationResult<Transaction>, _ workspace: Workspace, _ captured: String) async {
        guard case .verified(let transaction) = result else {
            error = tr("Apple 交易验证未通过，尚未确认购买。"); return
        }
        guard enabled, !processing.contains(transaction.id), transaction.productType == .autoRenewable else { return }
        guard PurchasePolicy.canSubmit(environment: transaction.environment.rawValue,
            accountToken: transaction.appAccountToken, expectedToken: expectedToken,
            sameSession: captured == workspace.accountScope && scope == captured && !Task.isCancelled) else {
            error = tr("此交易不是当前项目账户的 Apple 沙盒订阅。请登录购买时的账户；交易尚未完成确认。"); return
        }
        processing.insert(transaction.id)
        defer { processing.remove(transaction.id) }
        let generation = workspace.client.sessionGeneration
        do {
            let response = try await workspace.client.call("billing/apple/claim", method: "POST",
                payload: ["signed_transaction": .string(result.jwsRepresentation)])
            guard PurchasePolicy.canFinish(serverVerified: response["verified"].bool,
                environment: response["environment"].string,
                sameSession: captured == workspace.accountScope && generation == workspace.client.sessionGeneration && !Task.isCancelled) else { return }
            await transaction.finish()
            notice = tr("Apple 沙盒购买已验证。测试记录已保存，正式套餐保持不变。")
            await load(workspace)
        } catch {
            guard captured == workspace.accountScope else { return }
            self.error = tr("服务器暂未确认此笔购买。记录保留在 Apple，可稍后恢复购买；请勿重复支付。")
        }
    }
}
