import SwiftUI

struct AssistantTrace: View {
    @Environment(\.assistantStyle) private var style
    let activity: AssistantActivity
    var inline = true
    var alwaysOpen = false
    var preview = false
    var inspect: (() -> Void)?
    var onRead: () -> Void = {}
    @State private var disclosure: Bool?

    private var expanded: Bool {
        alwaysOpen || (disclosure ?? (preview || (activity.live && style.layout == .flow)))
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            if !alwaysOpen {
                if activity.steps.isEmpty {
                    header
                } else {
                    Button {
                        onRead()
                        if !inline { inspect?() }
                        else { withAnimation(style.transition) { disclosure = !expanded } }
                    } label: {
                        HStack(spacing: 8) {
                            header
                            Image(systemName: !inline ? "rectangle.split.2x1" : "chevron.down")
                                .font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                                .rotationEffect(.degrees(inline && expanded ? -180 : 0))
                        }.frame(maxWidth: .infinity, alignment: .leading).contentShape(Rectangle())
                    }.buttonStyle(TracePressStyle(onRead: onRead))
                        .accessibilityIdentifier("assistant.trace")
                        .accessibilityValue(!inline ? tr("查看详情") : expanded ? tr("已展开") : tr("已收起"))
                }
            }
            if expanded && (inline || alwaysOpen) && !activity.steps.isEmpty {
                VStack(alignment: .leading, spacing: 2) {
                    ForEach(Array(activity.steps.enumerated()), id: \.offset) { _, step in
                        ActivityStep(step: step, onRead: onRead)
                            .id(step["key"].string.nonempty ?? step.id)
                    }
                }
                .padding(.leading, 11)
                .overlay(alignment: .leading) { Rectangle().fill(KC.line).frame(width: 1) }
                .padding(.leading, 10)
                .transition(.opacity)
            }
        }.frame(maxWidth: .infinity, alignment: .leading)
    }

    private var header: some View {
        HStack(spacing: 8) {
            AgentMark(active: activity.live)
            Text("Trove").font(.subheadline.weight(.semibold))
            Text(activity.summary).font(.subheadline)
                .foregroundStyle(activity.warning ? KC.warning : activity.live ? style.tint : KC.muted)
                .contentTransition(style.reduced ? .identity : .opacity)
                .animation(style.transition, value: activity.summary)
        }.frame(minHeight: 44).accessibilityElement(children: .combine)
    }
}

/// Pause following as the finger lands, before another streamed line can move the row.
private struct TracePressStyle: ButtonStyle {
    let onRead: () -> Void
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.opacity(configuration.isPressed ? 0.7 : 1)
            .onChange(of: configuration.isPressed) { _, pressed in if pressed { onRead() } }
    }
}

private struct ActivityStep: View {
    @Environment(\.assistantStyle) private var style
    @Environment(\.dynamicTypeSize) private var typeSize
    let step: JSONValue
    let onRead: () -> Void
    @State private var opened: Bool?
    private var kind: String { step["kind"].string }
    private var state: String { step["state"].string }
    private var active: Bool { state == "executing" }
    private var warning: Bool { ["failed", "interrupted", "denied", "expired"].contains(state) }
    private var expanded: Bool { opened ?? (kind == "reasoning" && style.layout != .quiet) }
    private var detail: String { AssistantActivity.detail(step) }
    private var symbol: String {
        let name = step["name"].string
        if kind == "reasoning" { return "sparkles" }
        if kind == "text" { return "text.alignleft" }
        if name.contains("search") { return "magnifyingglass" }
        if name.hasPrefix("kb_") { return "book" }
        if name.hasPrefix("finance_") { return name.contains("statistic") ? "chart.bar" : "wallet.bifold" }
        if name.hasPrefix("todo_") { return "checklist" }
        if name.hasPrefix("calendar_") { return "calendar" }
        if name.hasPrefix("secrets_") { return "key" }
        if name.hasPrefix("web_") { return "globe" }
        return "wrench.and.screwdriver"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Button {
                onRead()
                withAnimation(style.transition) { opened = !expanded }
            } label: {
                HStack(spacing: 7) {
                    Image(systemName: symbol).font(.system(size: 15, weight: .medium)).frame(width: 18).accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 3) {
                        Text(AssistantActivity.title(step)).fontWeight(active ? .semibold : .medium)
                        if !detail.isEmpty { Text(detail).font(.caption).lineLimit(expanded ? nil : 2) }
                        if typeSize.isAccessibilitySize && !state.isEmpty { Text(AssistantActivity.stateTitle(state)) }
                    }
                    Spacer(minLength: 0)
                    if !typeSize.isAccessibilitySize && !state.isEmpty {
                        if state == "completed" {
                            Image(systemName: "checkmark").foregroundStyle(style.tint).accessibilityLabel(tr("已完成"))
                        } else {
                            Text(AssistantActivity.stateTitle(state)).font(.caption.weight(.medium))
                        }
                    }
                    Image(systemName: "chevron.down").font(.system(size: 12, weight: .semibold))
                        .rotationEffect(.degrees(expanded ? -180 : 0)).accessibilityHidden(true)
                }
                .padding(.horizontal, 8).padding(.vertical, typeSize.isAccessibilitySize ? 10 : 5).frame(minHeight: 44)
                .font(.footnote).foregroundStyle(warning ? KC.warning : active ? style.tint : KC.muted)
                .background(active ? style.tint.opacity(0.08) : Color.clear, in: .rect(cornerRadius: 10))
                .contentShape(Rectangle())
            }.buttonStyle(.plain)
                .accessibilityValue(expanded ? tr("已展开") : tr("已收起"))
            if expanded {
                VStack(alignment: .leading, spacing: 6) {
                    switch kind {
                    case "tool":
                        Text(step["name"].string).font(.caption.monospaced())
                        if let summary = step["preview"]["summary"].string.nonempty { Text(summary) }
                        if let risk = step["preview"]["risk"].string.nonempty { Text(serviceText(risk)).foregroundStyle(KC.warning) }
                        if let error = step["error"].string.nonempty { Text(error).foregroundStyle(KC.warning) }
                        if let message = step["result"]["message"].string.nonempty { Text(message) }
                        if step["arguments"] != .null {
                            DisclosureGroup(tr("调用参数")) {
                                Text(step["arguments"].pretty).font(.caption.monospaced())
                            }
                        }
                    case "tool_stream":
                        // Partial arguments are neither a result nor an approval target.
                        Text(tr("正在准备调用参数"))
                    default:
                        Text(step["text"].string.nonempty ?? tr("正在整理…")).lineSpacing(4)
                    }
                }.font(.footnote).textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading).padding(12)
                    .background(KC.soft, in: .rect(cornerRadius: 11)).padding(.bottom, 4)
                    .transition(.opacity)
            }
        }
    }
}

/// The picker and the conversation deliberately share the same presentation code.
/// No assistant client or run is created by the local sample.
struct MotionPicker: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(\.assistantStyle) private var style
    @Environment(\.accessibilityReduceMotion) private var systemReduced
    @Binding var mark: AssistantMark
    @Binding var reduced: Bool
    @State private var stage = 1

    private var sample: JSONValue {
        var steps: [JSONValue] = [["key": "0:summary", "kind": "reasoning",
            "text": .string(tr("按人民币账本的订阅分类查询本月支出，再核对每笔已入账的流水。"))]]
        if stage > 0 {
            steps.append(["key": "0:book", "kind": "tool", "name": "finance_list_books", "state": "completed",
                          "preview": ["label": .string(tr("查看账本")), "targets": [["title": .string(tr("个人账本 · CNY"))]], "summary": .string(tr("已选定本月账本。"))]])
            steps.append(["key": "0:statistics", "kind": "tool", "name": "finance_statistics",
                          "state": .string(stage == 2 ? "completed" : "executing"),
                          "preview": ["label": .string(tr("查询账本统计")), "targets": [["title": .string(tr("12 月 · 人民币"))]], "summary": .string(tr("按本月日期范围读取收支分类。"))]])
        }
        return ["state": .string(stage == 2 ? "completed" : "running"), "blocks": .array(steps)]
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    HStack(spacing: 8) {
                        ForEach(AssistantMark.allCases, id: \.self) { choice in
                            Button { mark = choice } label: {
                                VStack(spacing: 10) {
                                    AgentMark(kind: choice, size: 30, active: true)
                                    Text(choice.title).font(.subheadline.weight(.medium))
                                }.padding(.vertical, 17).frame(maxWidth: .infinity)
                                    .foregroundStyle(mark == choice ? style.tint : Color.primary)
                                    .background(mark == choice ? style.tint.opacity(0.1) : KC.card, in: .rect(cornerRadius: 15))
                                    .overlay { RoundedRectangle(cornerRadius: 15).strokeBorder(mark == choice ? style.tint : KC.line) }
                                    .overlay(alignment: .topTrailing) {
                                        if mark == choice { Image(systemName: "checkmark").font(.system(size: 11, weight: .bold)).padding(8) }
                                    }
                                    .contentShape(Rectangle())
                            }.buttonStyle(TouchStyle(reduced: style.reduced))
                                .accessibilityAddTraits(mark == choice ? .isSelected : [])
                                .accessibilityIdentifier("motion." + choice.rawValue)
                        }
                    }.sensoryFeedback(.selection, trigger: mark)
                    Picker(tr("预览阶段"), selection: $stage) {
                        Text(tr("思考中")).tag(0)
                        Text(tr("调用工具")).tag(1)
                        Text(tr("已完成")).tag(2)
                    }.pickerStyle(.segmented)
                    AssistantTrace(activity: AssistantActivity(sample), preview: true)
                        .environment(\.assistantStyle, AssistantStyle(layout: .flow, mark: mark, reduced: reduced || systemReduced, tint: style.tint))
                        .id(stage).frame(minHeight: 230, alignment: .top)
                    Text(tr("本地预览 · 不调用模型或工具")).font(.footnote).foregroundStyle(KC.muted)
                    if systemReduced { Text(tr("系统已启用减少动态效果，预览将保持静止。")).font(.footnote).foregroundStyle(KC.muted) }
                }.padding(18).frame(maxWidth: 540)
            }.background(KC.card)
                .safeAreaInset(edge: .bottom, spacing: 0) {
                    HStack(spacing: 10) {
                        Button { reduced.toggle() } label: {
                            Text(tr("减少动态效果")).frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                                .contentShape(Rectangle())
                        }.buttonStyle(.plain).accessibilityHidden(true)
                        Toggle(tr("减少动态效果"), isOn: $reduced).labelsHidden()
                            .accessibilityLabel(tr("减少动态效果")).accessibilityIdentifier("motion.reduced")
                            .frame(minHeight: 44)
                    }.padding(.horizontal, 20).padding(.vertical, 9).background(.bar)
                }
                .navigationTitle(tr("思考与工具动效")).navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .confirmationAction) {
                        Button(tr("完成")) { dismiss() }.accessibilityIdentifier("motion.done")
                    }
                }
        }.tint(style.tint)
    }
}
