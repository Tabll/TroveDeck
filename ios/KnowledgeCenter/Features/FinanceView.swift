import SwiftUI

struct FinanceView: View {
    @Environment(Workspace.self) private var workspace
    @State private var book = ""
    @State private var showEntry = false
    @State private var search = ""
    @State private var searchResults: [JSONValue] = []
    @State private var searching = false
    var body: some View {
        NavigationStack {
            List {
                Section {
                    VStack(alignment: .leading, spacing: 8) {
                        HStack {
                            Text(workspace.books.first { $0.id == book }?["name"].string.nonempty ?? tr("资金账户")).font(.headline)
                            Spacer()
                            if workspace.isDemo { DemoBadge() }
                        }
                        if workspace.books.count > 1 { Picker(tr("账本"), selection: $book) { ForEach(workspace.books) { Text($0["name"].string).tag($0.id) } } }
                    }.listRowBackground(Color.clear).listRowInsets(.init(top: 2, leading: 0, bottom: 0, trailing: 0))
                }
                Section(tr("账户余额")) {
                    ForEach(workspace.accounts.filter { book.isEmpty || $0["book_id"].string == book }) { account in
                        AccountBalanceRow(account: account)
                    }
                }
                Section(search.isEmpty ? tr("最近记录") : tr("搜索结果")) {
                    if searching { ProgressView(tr("正在查找交易…")) }
                    if !searching && visible.isEmpty && !workspace.books.isEmpty {
                        Text(search.isEmpty ? tr("当前账本还没有交易") : tr("没有匹配的交易"))
                            .font(.subheadline).foregroundStyle(KC.muted)
                    }
                    ForEach(visible) { row in
                        NavigationLink { TransactionDetail(transaction: row) } label: {
                            TransactionRow(row: row)
                        }
                    }
                }
                if workspace.books.isEmpty { EmptyState(symbol: "chart.bar.xaxis", title: tr("还没有账本"), message: tr("请先在网页创建账本和资金账户，再开始记账。")).listRowBackground(Color.clear) }
            }.workspaceList().navigationTitle(tr("账本")).searchable(text: $search, prompt: tr("查找最近交易"))
                .task(id: book + ":" + search) {
                    let term = search
                    searchResults = []
                    searching = !term.isEmpty
                    guard searching else { return }
                    defer { if !Task.isCancelled { searching = false } }
                    do {
                        try await Task.sleep(for: .milliseconds(300))
                        var params: JSONValue = ["query": .string(term), "limit": 100]
                        if !book.isEmpty { params["book_id"] = .string(book) }
                        let rows = try await workspace.query("finance_list_transactions", params)["items"].array
                        try Task.checkCancellation()
                        searchResults = rows
                    } catch { if !Task.isCancelled { workspace.error = error.localizedDescription } }
                }
                .toolbar { ToolbarItem(placement: .topBarTrailing) { Button(tr("记一笔"), systemImage: "plus") { showEntry = true }.labelStyle(.iconOnly).disabled(workspace.books.isEmpty || workspace.accounts.isEmpty) } }
                .sheet(isPresented: $showEntry) { EntryEditor() }.refreshable { await workspace.refresh() }
                .task { if book.isEmpty { book = workspace.books.first?.id ?? "" } }
        }
    }
    private var visible: [JSONValue] {
        (search.isEmpty ? workspace.transactions : searchResults).filter { row in
            (book.isEmpty || row["book_id"].string == book) && (search.isEmpty || (row["merchant"].string + row["category"].string + row["note"].string).localizedCaseInsensitiveContains(search))
        }
    }
}

private struct AccountBalanceRow: View {
    let account: JSONValue
    var body: some View {
        let liability = account["kind"].string == "liability"
        MoneyRow(symbol: liability ? "creditcard" : "building.columns",
                 title: account["name"].string, detail: liability ? tr("负债账户") : tr("资产账户"),
                 amount: Display.money(account["balance"].string, currency: account["currency"].string),
                 balance: true)
    }
}

private struct TransactionRow: View {
    let row: JSONValue
    var body: some View {
        let kind = row["kind"].string
        let symbol = kind == "income" ? "arrow.down.left" : kind == "expense" ? "arrow.up.right" : "arrow.left.arrow.right"
        let amount = Display.money(row["amount"].string, currency: row["currency"].string)
        let sign = row["amount"].string.hasPrefix("-") ? "" : kind == "income" ? "+" : kind == "expense" ? "−" : ""
        let detail = [row["business_date"].string, row["category"].string,
                      ["reversed": tr("已冲销"), "draft": tr("草稿")][row["status"].string] ?? ""]
            .filter { !$0.isEmpty }.joined(separator: " · ")
        MoneyRow(symbol: symbol, title: row["merchant"].string.nonempty ?? row["category"].string.nonempty ?? tr("账本记录"),
                 detail: detail, amount: sign + amount, income: kind == "income")
    }
}

private struct MoneyRow: View {
    @Environment(Workspace.self) private var workspace
    let symbol: String
    let title: String
    let detail: String
    let amount: String
    var balance = false
    var income = false

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            SymbolTile(symbol: symbol, color: balance || income ? workspace.accent : KC.muted)
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 8) {
                    description.fixedSize(horizontal: true, vertical: false)
                    Spacer(minLength: 0)
                    figure.fixedSize(horizontal: true, vertical: false)
                }
                VStack(alignment: .leading, spacing: 8) { description; figure }
            }
        }.frame(maxWidth: .infinity, alignment: .leading).padding(.vertical, 9)
    }

    private var description: some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(title).font(.body.weight(.medium))
            Text(detail).font(.caption).foregroundStyle(KC.muted)
        }
    }

    private var figure: some View {
        Text(amount).font((balance ? Font.headline : Font.subheadline.weight(.semibold)).monospacedDigit())
            .foregroundStyle(income ? workspace.accent : Color.primary)
    }
}

struct TransactionDetail: View {
    @Environment(Workspace.self) private var workspace
    let transaction: JSONValue
    @State private var detail: JSONValue?
    var body: some View {
        List {
            Section {
                VStack(spacing: 18) { SymbolTile(symbol: "receipt"); Text(Display.money(transaction["amount"].string, currency: transaction["currency"].string)).font(.system(size: 36, weight: .medium, design: .rounded)); Text(transaction["merchant"].string.nonempty ?? transaction["category"].string).foregroundStyle(.secondary) }.frame(maxWidth: .infinity).padding(.vertical, 24)
            }
            Section(tr("交易详情")) { LabeledContent(tr("日期"), value: transaction["business_date"].string); LabeledContent(tr("类别"), value: transaction["category"].string); LabeledContent(tr("状态"), value: ["posted": tr("已记账"), "draft": tr("草稿"), "reversed": tr("已冲销")][transaction["status"].string] ?? transaction["status"].string); Text(transaction["note"].string) }
            if let detail, !detail["postings"].array.isEmpty {
                Section(tr("复式分录")) { ForEach(Array(detail["postings"].array.enumerated()), id: \.offset) { _, row in LabeledContent(row["account_name"].string, value: Display.money(row["amount"].string, currency: row["currency"].string)) } }
            }
        }.navigationTitle(tr("交易")).navigationBarTitleDisplayMode(.inline)
            .task { await workspace.perform { detail = try await workspace.query("finance_get_transaction", ["transaction_id": .string(transaction.id)]) } }
    }
}

struct EntryEditor: View {
    @Environment(Workspace.self) private var workspace
    @Environment(\.dismiss) private var dismiss
    @State private var book = ""
    @State private var account = ""
    @State private var kind = "expense"
    @State private var amount = ""
    @State private var category = tr("餐饮")
    @State private var merchant = ""
    @State private var note = ""
    @State private var date = Date.now
    @State private var confirm = false
    @State private var saving = false
    @State private var discard = false
    private enum Field { case amount, category, merchant, note }
    @FocusState private var focusedField: Field?
    private var dirty: Bool { !amount.isEmpty || !merchant.isEmpty || !note.isEmpty }
    private var validAmount: Bool { amount.range(of: "^[0-9]{1,12}(\\.[0-9]{1,4})?$", options: .regularExpression) != nil && (Decimal(string: amount) ?? 0) > 0 }
    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Picker(tr("类型"), selection: $kind) { Text(tr("支出")).tag("expense"); Text(tr("收入")).tag("income") }.pickerStyle(.segmented)
                    TextField("0.00", text: $amount)
                        .font(.largeTitle.weight(.medium).monospacedDigit()).keyboardType(.decimalPad)
                        .focused($focusedField, equals: .amount).padding(.vertical, 18)
                        .accessibilityLabel(tr("金额")).accessibilityIdentifier("ledger.amount")
                }
                Section {
                    Picker(tr("账本"), selection: $book) { ForEach(workspace.books) { Text($0["name"].string).tag($0.id) } }
                    Picker(tr("资金账户"), selection: $account) { ForEach(workspace.accounts.filter { $0["book_id"].string == book }) { Text($0["name"].string).tag($0.id) } }
                    TextField(tr("类别"), text: $category).focused($focusedField, equals: .category)
                    TextField(tr("商家 / 来源"), text: $merchant).focused($focusedField, equals: .merchant)
                    DatePicker(tr("业务日期"), selection: $date, displayedComponents: .date)
                    TextField(tr("备注"), text: $note, axis: .vertical).focused($focusedField, equals: .note)
                }
            }.interactiveDismissDisabled(dirty || saving)
                .scrollDismissesKeyboard(.interactively)
                .modifier(EditorKeyboardControl(id: "ledger", editing: focusedField != nil))
                .alert(tr("放弃未提交的内容？"), isPresented: $discard) {
                    Button(tr("继续编辑"), role: .cancel) {}
                    Button(tr("放弃"), role: .destructive) { dismiss() }
                }
                .navigationTitle(tr("记一笔")).navigationBarTitleDisplayMode(.inline)
                .toolbar { ToolbarItem(placement: .cancellationAction) { Button(tr("取消")) { if dirty { discard = true } else { dismiss() } } }; ToolbarItem(placement: .confirmationAction) { Button(tr("记账")) { confirm = true }.fontWeight(.semibold).disabled(!validAmount || account.isEmpty || category.isEmpty || saving) } }
                .task { book = workspace.books.first?.id ?? ""; account = workspace.accounts.first(where: { $0["book_id"].string == book })?.id ?? "" }
                .onChange(of: book) { _, new in account = workspace.accounts.first(where: { $0["book_id"].string == new })?.id ?? "" }
                .confirmationDialog(tr("确认记入账本？"), isPresented: $confirm, titleVisibility: .visible) {
                    Button(tr("确认记账")) { Task { await save() } }
                } message: { Text(tr("{0} {1}\n仅记录账本，不进行实际转账。", kind == "expense" ? tr("支出") : tr("收入"), amount)) }
        }
    }
    private func save() async {
        saving = true; defer { saving = false }
        await workspace.perform {
            let currency = workspace.accounts.first { $0.id == account }?["currency"] ?? "CNY"
            _ = try await workspace.command("finance_create_entry", ["book_id": .string(book), "account_id": .string(account), "kind": .string(kind), "amount": .string(amount), "currency": currency, "category": .string(category), "merchant": .string(merchant), "business_date": .string(Display.day(date, timezone: workspace.timezone)), "note": .string(note)])
            await workspace.refresh(); dismiss()
        }
    }
}
