import StoreKit
import SwiftUI

struct SubscriptionView: View {
    @Environment(Workspace.self) private var workspace
    @Environment(StorePurchases.self) private var store
    @State private var manage = false
    @State private var selection: Product?
    var body: some View {
        List {
            Section {
                Label(tr("订阅服务 · 沙盒阶段"), systemImage: "shield.lefthalf.filled").font(.headline)
                Text(tr("真实收款尚未开启。Apple 测试订单独立记录，不增加正式套餐额度。")).font(.subheadline).foregroundStyle(.secondary)
            }
            if workspace.isDemo {
                Section { Text(tr("演示模式不连接 Apple，也不会发起购买。登录测试账户后，可查看管理员配置的沙盒商品。")).font(.subheadline) }
            } else if store.loading && store.summary == .null {
                Section { ProgressView(tr("正在读取订阅…")) }
            } else {
                if store.enabled {
                    Section(tr("Apple 订阅")) {
                        ForEach(store.products, id: \.id) { product in
                            VStack(alignment: .leading, spacing: 12) {
                                Text(product.displayName).font(.headline)
                                Text(product.description).font(.subheadline).foregroundStyle(.secondary)
                                Text(product.displayPrice + " / " + period(product)).font(.title3.weight(.semibold))
                                Button(tr("测试订阅")) { selection = product }.buttonStyle(.borderedProminent).disabled(store.busy)
                            }.padding(.vertical, 10)
                        }
                        if store.products.isEmpty { Text(tr("暂无可购买的沙盒商品。请确认管理员已配置商品，并在 Apple 端完成测试准备。")).font(.subheadline).foregroundStyle(.secondary) }
                        Button(tr("恢复购买"), systemImage: "arrow.clockwise") { Task { await store.restore(workspace) } }.disabled(store.busy)
                        Button(tr("管理 Apple 订阅"), systemImage: "gearshape") { manage = true }
                    }
                } else { Section { Text(tr("此账户尚未启用 Apple 沙盒测试，或管理员尚未完成渠道配置。已有正式权益不受影响。")).foregroundStyle(.secondary) } }
                if !store.summary["subscriptions"].array.isEmpty {
                    Section(tr("我的订阅")) {
                        ForEach(store.summary["subscriptions"].array) { sub in
                            VStack(alignment: .leading, spacing: 8) {
                                Text(sub["snapshot"]["plan"]["name"].string).font(.headline)
                                Text(tr("沙盒 · ") + status(sub["status"].string)).font(.caption).foregroundStyle(.secondary)
                                Text(tr("到期 ") + Display.timestamp(sub["period_end"].string, timezone: workspace.timezone)).font(.caption)
                                Text(sub["auto_renew"].bool ? tr("自动续订") : tr("续订已关闭或待核对")).font(.caption).foregroundStyle(.secondary)
                            }.padding(.vertical, 5)
                        }
                    }
                }
                if !store.summary["transactions"].array.isEmpty {
                    Section(tr("最近交易")) {
                        ForEach(store.summary["transactions"].array) { tx in
                            VStack(alignment: .leading, spacing: 6) {
                                Text(Display.money(tx["amount"].string, currency: tx["currency"].string) + " · " + status(tx["state"].string))
                                Text(Display.timestamp(tx["created_at"].string, timezone: workspace.timezone)).font(.caption).foregroundStyle(.secondary)
                                Text(tx["external_id"].string).font(.caption2.monospaced()).foregroundStyle(.secondary).textSelection(.enabled)
                            }.padding(.vertical, 5)
                        }
                    }
                }
                if let notice = store.notice { Section { Text(notice).font(.subheadline).foregroundStyle(.secondary) } }
                if let error = store.error { Section { Label(error, systemImage: "exclamationmark.circle").font(.subheadline).foregroundStyle(.orange) } }
            }
            Section { Text(tr("订阅按所选周期自动续订，可在 Apple 账户中管理。取消续订后，已确认期限保留至到期。退款从 Apple 购买渠道申请。")).font(.caption).foregroundStyle(.secondary) }
        }.navigationTitle(tr("订阅与账单")).navigationBarTitleDisplayMode(.inline)
            .toolbar { Button(tr("刷新"), systemImage: "arrow.clockwise") { Task { await store.load(workspace) } }.disabled(store.loading || store.busy) }
            .task { await store.load(workspace) }
            .manageSubscriptionsSheet(isPresented: $manage)
            .confirmationDialog(tr("确认 Apple 沙盒订阅"), isPresented: Binding(get: { selection != nil }, set: { if !$0 { selection = nil } }), titleVisibility: .visible) {
                if let product = selection { Button(tr("测试订阅 · ") + product.displayPrice + " / " + period(product)) { selection = nil; Task { await store.purchase(product, workspace) } } }
                Button(tr("取消"), role: .cancel) { selection = nil }
            } message: { Text(tr("请确认 Apple 系统购买面板显示 Sandbox 测试环境。自动续订，以 Apple 显示的周期与价格为准。")) }
    }
    private func period(_ product: Product) -> String {
        guard let period = product.subscription?.subscriptionPeriod else { return tr("订阅周期") }
        switch period.unit {
        case .day: return tr("{0} 天", period.value)
        case .week: return tr("{0} 周", period.value)
        case .month: return tr("{0} 个月", period.value)
        case .year: return tr("{0} 年", period.value)
        @unknown default: return tr("{0} 周期", period.value)
        }
    }
    private func status(_ value: String) -> String {
        ["active":tr("有效"),"expired":tr("已到期"),"grace":tr("宽限期"),"billing_retry":tr("扣款重试"),"revoked":tr("已撤销"),"paid":tr("已支付"),"refunded":tr("已退款"),"partially_refunded":tr("部分退款"),"paused":tr("已暂停")][value] ?? value
    }
}
