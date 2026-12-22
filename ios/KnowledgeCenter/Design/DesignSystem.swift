import SwiftUI

enum KC {
    static let accent = Color(uiColor: UIColor { traits in
        traits.userInterfaceStyle == .dark
            ? UIColor(red: 0.49, green: 0.75, blue: 0.63, alpha: 1)
            : UIColor(red: 0.17, green: 0.40, blue: 0.33, alpha: 1)
    })
    static let ink = Color.primary
    static let canvas = Color(uiColor: .systemGroupedBackground)
    static let card = Color(uiColor: .secondarySystemGroupedBackground)
    static let muted = Color.secondary
    static let radius: CGFloat = 24
}

struct Emblem: View {
    @Environment(Workspace.self) private var workspace
    var size: CGFloat = 44
    var body: some View {
        Image(systemName: "square.grid.2x2")
            .font(.system(size: size * 0.44, weight: .medium))
            .foregroundStyle(workspace.accent)
            .frame(width: size, height: size)
            .background(workspace.accent.opacity(0.10), in: .rect(cornerRadius: size * 0.28))
            .accessibilityHidden(true)
    }
}

struct SymbolTile: View {
    @Environment(Workspace.self) private var workspace
    let symbol: String
    var color: Color? = nil
    var body: some View {
        Image(systemName: symbol).font(.system(size: 20, weight: .medium))
            .foregroundStyle(color ?? workspace.accent).frame(width: 48, height: 48)
            .background((color ?? workspace.accent).opacity(0.09), in: .rect(cornerRadius: 15))
            .accessibilityHidden(true)
    }
}

struct Eyebrow: View {
    let text: String
    var body: some View { Text(text).font(.system(size: 11, weight: .semibold, design: .rounded)).tracking(2).foregroundStyle(.secondary) }
}

struct SectionTitle: View {
    let title: String
    var subtitle: String? = nil
    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(title).font(.title3.weight(.semibold))
            if let subtitle { Text(subtitle).font(.subheadline).foregroundStyle(.secondary) }
        }.padding(.top, 8)
    }
}

struct EmptyState: View {
    let symbol: String
    let title: String
    let message: String
    var body: some View {
        ContentUnavailableView {
            Label(title, systemImage: symbol)
        } description: { Text(message) }
    }
}

struct Card<Content: View>: View {
    @ViewBuilder let content: Content
    var body: some View { content.padding(20).frame(maxWidth: .infinity, alignment: .leading).background(KC.card, in: .rect(cornerRadius: KC.radius)) }
}

struct DemoBadge: View {
    var body: some View {
        Label("演示", systemImage: "circle.dotted.circle")
            .labelStyle(.titleAndIcon)
            .font(.caption2.weight(.medium)).foregroundStyle(.secondary)
            .padding(.horizontal, 10).padding(.vertical, 5).background(.quaternary, in: .capsule)
            .accessibilityLabel("当前为合成演示数据")
    }
}

struct MarkdownView: View {
    @Environment(Workspace.self) private var workspace
    let text: String
    private var pieces: [MarkdownPiece] { MarkdownPiece.parse(text) }
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            ForEach(Array(pieces.enumerated()), id: \.offset) { _, piece in
                switch piece.kind {
                case .heading(let level):
                    Text(inline(piece.text)).font(level < 3 ? .title2.weight(.semibold) : .headline).padding(.top, 10)
                case .code:
                    ScrollView(.horizontal) { Text(piece.text).font(.system(.footnote, design: .monospaced)).textSelection(.enabled).padding(16) }
                        .background(KC.canvas, in: .rect(cornerRadius: 14))
                case .quote:
                    HStack(alignment: .top, spacing: 12) { RoundedRectangle(cornerRadius: 2).fill(workspace.accent.opacity(0.45)).frame(width: 3); Text(inline(piece.text)).foregroundStyle(.secondary) }
                case .bullet:
                    HStack(alignment: .firstTextBaseline, spacing: 10) { Text("•").foregroundStyle(workspace.accent); Text(inline(piece.text)) }
                case .table:
                    ScrollView(.horizontal) {
                        Grid(alignment: .leading, horizontalSpacing: 18, verticalSpacing: 12) {
                            ForEach(Array(piece.text.components(separatedBy: "\n").enumerated()), id: \.offset) { index, line in
                                GridRow {
                                    ForEach(Array(line.split(separator: "|", omittingEmptySubsequences: true).enumerated()), id: \.offset) { _, cell in
                                        Text(inline(String(cell).trimmingCharacters(in: .whitespaces))).font(index == 0 ? .subheadline.weight(.semibold) : .subheadline).frame(minWidth: 75, alignment: .leading)
                                    }
                                }
                                if index == 0 { Divider().gridCellColumns(max(1, piece.text.split(separator: "\n").first?.split(separator: "|").count ?? 1)) }
                            }
                        }.padding(16)
                    }.background(KC.canvas, in: .rect(cornerRadius: 14))
                case .paragraph: Text(inline(piece.text)).lineSpacing(5)
                }
            }
        }.frame(maxWidth: .infinity, alignment: .leading).textSelection(.enabled)
    }
    private func inline(_ value: String) -> AttributedString {
        (try? AttributedString(markdown: value, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace))) ?? AttributedString(value)
    }
}

struct MarkdownPiece {
    enum Kind { case heading(Int), paragraph, code, quote, bullet, table }
    let kind: Kind
    let text: String
    static func parse(_ text: String) -> [MarkdownPiece] {
        var result: [MarkdownPiece] = []; var code: [String] = []; var inCode = false
        var table: [String] = []
        for line in text.components(separatedBy: .newlines) {
            if !inCode, line.hasPrefix("|"), line.contains("|") {
                if line.range(of: "^[| :\\-]+$", options: .regularExpression) == nil { table.append(line) }
                continue
            }
            if !table.isEmpty { result.append(.init(kind: .table, text: table.joined(separator: "\n"))); table = [] }
            if line.hasPrefix("```") {
                if inCode { result.append(.init(kind: .code, text: code.joined(separator: "\n"))); code = [] }
                inCode.toggle(); continue
            }
            if inCode { code.append(line); continue }
            if line.isEmpty { continue }
            let count = line.prefix(while: { $0 == "#" }).count
            if count > 0, count <= 6, line.dropFirst(count).hasPrefix(" ") {
                result.append(.init(kind: .heading(count), text: String(line.dropFirst(count + 1))))
            } else if line.hasPrefix("> ") { result.append(.init(kind: .quote, text: String(line.dropFirst(2)))) }
            else if line.hasPrefix("- ") || line.hasPrefix("* ") { result.append(.init(kind: .bullet, text: String(line.dropFirst(2)))) }
            else { result.append(.init(kind: .paragraph, text: line)) }
        }
        if !table.isEmpty { result.append(.init(kind: .table, text: table.joined(separator: "\n"))) }
        if inCode { result.append(.init(kind: .code, text: code.joined(separator: "\n"))) }
        return result
    }
}


extension Workspace {
    var accent: Color {
        let hex = user?["theme_color"].string ?? "#2E6454"
        guard hex.count == 7, hex.first == "#", let rgb = UInt32(hex.dropFirst(), radix: 16) else { return KC.accent }
        let r = Double((rgb >> 16) & 255) / 255, g = Double((rgb >> 8) & 255) / 255, b = Double(rgb & 255) / 255
        return Color(uiColor: UIColor { traits in
            let blend = traits.userInterfaceStyle == .dark ? 0.55 : 0.0
            return UIColor(red: r + (1-r)*blend, green: g + (1-g)*blend, blue: b + (1-b)*blend, alpha: 1)
        })
    }
}
