import SwiftUI

struct FinanceView: View {
    @Environment(Workspace.self) private var workspace
    @State private var book = ""
    @State private var showEntry = false
    @State private var search = ""
    @State private var searchResults: [JSONValue] = []
    var body: some View {
        NavigationStack {
            List {
                Section {
                    VStack(alignment: .leading, spacing: 22) {
                        HStack { Eyebrow(text: "A CLEARER VIEW OF EVERYDAY LIFE"); Spacer(); if workspace.isDemo { DemoBadge() } }
                        Text("每一笔，都心中有数。").font(.title2.weight(.medium))
                        if workspace.books.count > 1 { Picker("账本", selection: $book) { ForEach(workspace.books) { Text($0["name"].string).tag($0.id) } } }
                    }.listRowBackground(Color.clear).listRowInsets(.init(top: 6, leading: 0, bottom: 20, trailing: 0))
                }
                Section("资金账户 · 权威余额") {
                    ForEach(workspace.accounts.filter { book.isEmpty || $0["book_id"].string == book }) { account in
                        HStack(spacing: 14) {
                            SymbolTile(symbol: account["kind"].string == "liability" ? "creditcard" : "building.columns")
                            VStack(alignment: .leading, spacing: 6) { Text(account["name"].string).font(.subheadline); Text(account["kind"].string == "liability" ? "负债账户" : "资产账户").font(.caption).foregroundStyle(.secondary) }
                            Spacer(); Text(Display.money(account["balance"].string, currency: account["currency"].string)).font(.headline.monospacedDigit()).minimumScaleFactor(0.75)
                        }.padding(.vertical, 10)
                    }
                }
                Section("最近记录") {
                    ForEach(visible) { row in
                        NavigationLink { TransactionDetail(transaction: row) } label: {
                            HStack(spacing: 14) {
                                SymbolTile(symbol: row["kind"].string == "income" ? "arrow.down.left" : "arrow.up.right", color: row["kind"].string == "income" ? workspace.accent : .secondary)
                                VStack(alignment: .leading, spacing: 6) { Text(row["merchant"].string.nonempty ?? row["category"].string).font(.body.weight(.medium)); Text(row["business_date"].string + " · " + row["category"].string).font(.caption).foregroundStyle(.secondary) }
                                Spacer(minLength: 4)
                                Text((row["kind"].string == "income" ? "+" : row["kind"].string == "expense" ? "−" : "") + Display.money(row["amount"].string, currency: row["currency"].string)).font(.subheadline.weight(.semibold).monospacedDigit()).foregroundStyle(row["kind"].string == "income" ? workspace.accent : Color.primary)
                            }.padding(.vertical, 10)
                        }
                    }
                }
                if workspace.books.isEmpty { EmptyState(symbol: "chart.bar.xaxis", title: "为生活留一份清晰记录", message: "请先在网页创建账本和资金账户，再开始记账。").listRowBackground(Color.clear) }
            }.listStyle(.insetGrouped).navigationTitle("账本").searchable(text: $search, prompt: "查找最近交易")
                .task(id: book + ":" + search) {
                    guard !search.isEmpty else { searchResults = []; return }
                    do {
                        try await Task.sleep(for: .milliseconds(300))
                        var params: JSONValue = ["query": .string(search), "limit": 100]
                        if !book.isEmpty { params["book_id"] = .string(book) }
                        searchResults = try await workspace.query("finance_list_transactions", params)["items"].array
                    } catch is CancellationError { } catch { workspace.error = error.localizedDescription }
                }
                .toolbar { ToolbarItem(placement: .topBarTrailing) { Button("记一笔", systemImage: "plus") { showEntry = true }.labelStyle(.iconOnly).disabled(workspace.books.isEmpty || workspace.accounts.isEmpty) } }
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

struct TransactionDetail: View {
    @Environment(Workspace.self) private var workspace
    let transaction: JSONValue
    @State private var detail: JSONValue?
    var body: some View {
        List {
            Section {
                VStack(spacing: 18) { SymbolTile(symbol: "receipt"); Text(Display.money(transaction["amount"].string, currency: transaction["currency"].string)).font(.system(size: 36, weight: .medium, design: .rounded)); Text(transaction["merchant"].string.nonempty ?? transaction["category"].string).foregroundStyle(.secondary) }.frame(maxWidth: .infinity).padding(.vertical, 24)
            }
            Section("交易详情") { LabeledContent("日期", value: transaction["business_date"].string); LabeledContent("类别", value: transaction["category"].string); LabeledContent("状态", value: ["posted": "已记账", "draft": "草稿", "reversed": "已冲销"][transaction["status"].string] ?? transaction["status"].string); Text(transaction["note"].string) }
            if let detail, !detail["postings"].array.isEmpty {
                Section("复式分录") { ForEach(Array(detail["postings"].array.enumerated()), id: \.offset) { _, row in LabeledContent(row["account_name"].string, value: Display.money(row["amount"].string, currency: row["currency"].string)) } }
            }
        }.navigationTitle("交易").navigationBarTitleDisplayMode(.inline)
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
    @State private var category = "餐饮"
    @State private var merchant = ""
    @State private var note = ""
    @State private var date = Date.now
    @State private var confirm = false
    @State private var saving = false
    @State private var discard = false
    private var dirty: Bool { !amount.isEmpty || !merchant.isEmpty || !note.isEmpty }
    private var validAmount: Bool { amount.range(of: "^[0-9]{1,12}(\\.[0-9]{1,4})?$", options: .regularExpression) != nil && (Decimal(string: amount) ?? 0) > 0 }
    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Picker("类型", selection: $kind) { Text("支出").tag("expense"); Text("收入").tag("income") }.pickerStyle(.segmented)
                    TextField("0.00", text: $amount).font(.largeTitle.weight(.medium).monospacedDigit()).keyboardType(.decimalPad).padding(.vertical, 18).accessibilityLabel("金额")
                }
                Section {
                    Picker("账本", selection: $book) { ForEach(workspace.books) { Text($0["name"].string).tag($0.id) } }
                    Picker("资金账户", selection: $account) { ForEach(workspace.accounts.filter { $0["book_id"].string == book }) { Text($0["name"].string).tag($0.id) } }
                    TextField("类别", text: $category); TextField("商家 / 来源", text: $merchant)
                    DatePicker("业务日期", selection: $date, displayedComponents: .date)
                    TextField("备注", text: $note, axis: .vertical)
                }
            }.interactiveDismissDisabled(dirty || saving)
                .toolbar { ToolbarItem(placement: .keyboard) { Button("完成编辑") { UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil) } } }
                .alert("放弃未提交的内容？", isPresented: $discard) {
                    Button("继续编辑", role: .cancel) {}
                    Button("放弃", role: .destructive) { dismiss() }
                }
                .navigationTitle("记一笔").navigationBarTitleDisplayMode(.inline)
                .toolbar { ToolbarItem(placement: .cancellationAction) { Button("取消") { if dirty { discard = true } else { dismiss() } } }; ToolbarItem(placement: .confirmationAction) { Button("记账") { confirm = true }.fontWeight(.semibold).disabled(!validAmount || account.isEmpty || category.isEmpty || saving) } }
                .task { book = workspace.books.first?.id ?? ""; account = workspace.accounts.first(where: { $0["book_id"].string == book })?.id ?? "" }
                .onChange(of: book) { _, new in account = workspace.accounts.first(where: { $0["book_id"].string == new })?.id ?? "" }
                .confirmationDialog("确认记入账本？", isPresented: $confirm, titleVisibility: .visible) {
                    Button("确认记账") { Task { await save() } }
                } message: { Text("\(kind == "expense" ? "支出" : "收入") \(amount)\n仅记录账本，不进行实际转账。") }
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
