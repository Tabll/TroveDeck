import SwiftUI

enum KC {
    static func pair(_ day: UInt32, _ night: UInt32) -> Color {
        Color(uiColor: UIColor { traits in
            let rgb = traits.userInterfaceStyle == .dark ? night : day
            return UIColor(red: CGFloat(rgb >> 16) / 255, green: CGFloat((rgb >> 8) & 255) / 255,
                           blue: CGFloat(rgb & 255) / 255, alpha: 1)
        })
    }

    static let accent = pair(0x166953, 0x85D5BB)
    static let ink = Color.primary
    static let canvas = pair(0xF8FAF9, 0x111514)
    static let card = pair(0xFFFFFF, 0x191E1C)
    static let soft = pair(0xF4F6F5, 0x232B28)
    static let muted = pair(0x626A6B, 0xAFBDB7)
    static let line = pair(0xDFE5E1, 0x39443F)
    static let warning = pair(0x935311, 0xFFC683)
    static let destructive = pair(0xAC352F, 0xFFAAA4)
    static let radius: CGFloat = 17
}

extension View {
    func prominentAction() -> some View {
        buttonStyle(.glassProminent).foregroundStyle(KC.card)
    }
}

/// Works for native inputs and the rich article editor's WKWebView. Keeping the
/// action in the navigation bar leaves the keyboard area free on short screens.
struct EditorKeyboardControl: ViewModifier {
    let id: String
    var editing = false
    @State private var keyboardVisible = false

    func body(content: Content) -> some View {
        content
            .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillShowNotification)) { _ in keyboardVisible = true }
            .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillHideNotification)) { _ in keyboardVisible = false }
            .toolbar {
                if editing || keyboardVisible {
                    ToolbarItem(placement: .topBarTrailing) {
                        Button(tr("完成编辑"), systemImage: "keyboard.chevron.compact.down") {
                            UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
                        }.labelStyle(.iconOnly).accessibilityIdentifier(id + ".dismissKeyboard")
                    }
                }
            }
    }
}

struct TouchStyle: ButtonStyle {
    @Environment(\.accessibilityReduceMotion) private var systemReduced
    var reduced = false
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .contentShape(Rectangle())
            .opacity(configuration.isPressed ? 0.72 : 1)
            .scaleEffect(configuration.isPressed && !systemReduced && !reduced ? 0.982 : 1)
            .animation(systemReduced || reduced ? nil : .smooth(duration: 0.16), value: configuration.isPressed)
    }
}

struct Emblem: View {
    @Environment(Workspace.self) private var workspace
    var size: CGFloat = 44
    var body: some View {
        AgentMark(kind: .bloom, size: size * 0.68)
            .environment(\.assistantStyle, AssistantStyle(tint: KC.card))
            .frame(width: size, height: size)
            .background(workspace.accent, in: .rect(cornerRadius: size * 0.28))
            .accessibilityHidden(true)
    }
}

struct SymbolTile: View {
    @Environment(Workspace.self) private var workspace
    let symbol: String
    var color: Color? = nil
    var body: some View {
        Image(systemName: symbol).font(.system(size: 16, weight: .medium))
            .foregroundStyle(color ?? workspace.accent).frame(width: 36, height: 36)
            .background((color ?? workspace.accent).opacity(0.08), in: .rect(cornerRadius: 11))
            .accessibilityHidden(true)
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

extension View {
    func workspaceList() -> some View {
        listStyle(.insetGrouped)
            .listSectionSpacing(14)
            .scrollContentBackground(.hidden)
            .background(KC.canvas)
            .scrollDismissesKeyboard(.interactively)
    }
}

struct DemoBadge: View {
    var body: some View {
        Label(tr("演示"), systemImage: "circle.dotted.circle")
            .labelStyle(.titleAndIcon)
            .font(.caption2.weight(.medium)).foregroundStyle(.secondary)
            .padding(.horizontal, 10).padding(.vertical, 5).background(.quaternary, in: .capsule)
            .accessibilityLabel(tr("当前为合成演示数据"))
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
        let hex = user?["theme_color"].string.uppercased() ?? ""
        if ["#2D624C", "#2E6454", "#166953"].contains(hex) { return KC.accent }
        guard hex.count == 7, hex.first == "#", let rgb = UInt32(hex.dropFirst(), radix: 16) else { return KC.accent }
        let r = Double((rgb >> 16) & 255) / 255, g = Double((rgb >> 8) & 255) / 255, b = Double(rgb & 255) / 255
        return Color(uiColor: UIColor { traits in
            if traits.userInterfaceStyle == .dark {
                return UIColor(red: r + (1-r)*0.55, green: g + (1-g)*0.55, blue: b + (1-b)*0.55, alpha: 1)
            }
            // Constrain relative luminance while preserving hue, including for saturated colors.
            func linear(_ channel: Double) -> Double {
                channel <= 0.04045 ? channel / 12.92 : pow((channel + 0.055) / 1.055, 2.4)
            }
            func luminance(_ k: Double) -> Double {
                0.2126 * linear(r * k) + 0.7152 * linear(g * k) + 0.0722 * linear(b * k)
            }
            var scale = 1.0
            if luminance(scale) > 0.15 {
                var low = 0.0, high = 1.0
                for _ in 0..<10 {
                    let mid = (low + high) / 2
                    if luminance(mid) <= 0.15 { low = mid } else { high = mid }
                }
                scale = low
            }
            return UIColor(red: r * scale, green: g * scale, blue: b * scale, alpha: 1)
        })
    }
}
