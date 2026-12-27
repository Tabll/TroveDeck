import CryptoKit
import Foundation

/// Presentation only. Preferences never contain the server URL, a prompt or a tool payload.
enum AssistantMark: String, CaseIterable {
    case bloom, orbit, wave

    var title: String {
        switch self {
        case .bloom: tr("绽放")
        case .orbit: tr("星轨")
        case .wave: tr("声波")
        }
    }
}

enum AssistantLayout: String, CaseIterable {
    case flow, desk, quiet

    var title: String {
        switch self {
        case .flow: tr("对话")
        case .desk: tr("分栏")
        case .quiet: tr("专注")
        }
    }

    static func preferenceKey(_ accountScope: String) -> String {
        let hash = SHA256.hash(data: Data(accountScope.utf8))
        return "trove.assistant." + hash.map { String(format: "%02x", $0) }.joined()
    }

    func showsColumn(width: Double, largeText: Bool) -> Bool {
        self == .desk && width >= 780 && !largeText
    }
}

enum AssistantUsage {
    static func total(_ calls: [JSONValue], key: String) -> String {
        guard calls.contains(where: { $0[key] != .null }) else { return tr("未提供") }
        var result = 0
        for call in calls {
            guard case .number(let value) = call[key], let count = Int(exactly: value),
                  count >= 0, count <= Int.max - result else { return tr("未完整报告") }
            result += count
        }
        return String(result)
    }
}

struct AssistantActivity {
    let answer: [JSONValue]
    let steps: [JSONValue]
    let summary: String
    let live: Bool
    let attention: Bool
    let warning: Bool

    init(_ run: JSONValue, paused: Bool = false) {
        let state = run["state"].string
        let blocks = run["blocks"].array
        let tools = blocks.filter { $0["kind"].string == "tool" }
        // The server keys text by round. Keep unnumbered replies from older clients visible.
        func round(_ b: JSONValue) -> Int? {
            Int(b["key"].string.prefix { $0 != ":" })
        }
        let last = blocks.compactMap(round).max()
        let hasTool = blocks.contains {
            round($0) == last && ["tool", "tool_stream"].contains($0["kind"].string)
        }
        func isAnswer(_ b: JSONValue) -> Bool {
            b["kind"].string == "text" && (round(b) == nil || (round(b) == last && !hasTool))
        }
        answer = blocks.filter(isAnswer)
        steps = blocks.filter { b in
            switch b["kind"].string {
            case "text": !isAnswer(b)
            case "reasoning", "tool_stream": true
            case "tool": !["pending", "unknown"].contains(b["state"].string)
            default: false
            }
        }
        let pending = state == "awaiting_approval" || tools.contains { $0["state"].string == "pending" }
        let unknown = tools.contains { $0["state"].string == "unknown" }
        let failed = tools.filter { $0["state"].string == "failed" }.count
        let executing = tools.filter { $0["state"].string == "executing" }
        let active = ["running", "queued"].contains(state)
        attention = pending || unknown
        warning = attention || failed > 0 || ["failed", "interrupted"].contains(state)
        live = active && !attention && !paused
        if unknown { summary = tr("结果待核对") }
        else if pending { summary = tr("等待你的确认") }
        else if paused && active { summary = tr("接收已暂停") }
        else if !active {
            let calls = tools.filter { ["completed", "failed"].contains($0["state"].string) }.count
            var parts: [String] = []
            if state != "completed" { parts.append(Self.stateTitle(state)) }
            if calls > 0 { parts.append(tr("{0} 次工具调用", calls)) }
            else if !steps.isEmpty { parts.append(tr("执行过程")) }
            if failed > 0 { parts.append(tr("{0} 次失败", failed)) }
            summary = parts.isEmpty ? Self.stateTitle(state) : parts.joined(separator: " · ")
        }
        else if run["context_info"]["state"].string == "compacting" { summary = tr("正在整理上下文") }
        else if executing.count > 1 { summary = tr("正在同时调用 {0} 个工具", executing.count) }
        else if let first = executing.first { summary = toolLabel(first["preview"]["label"].string, name: first["name"].string).nonempty ?? tr("正在调用工具") }
        else if tools.contains(where: { $0["state"].string == "approved" }) { summary = tr("已允许，等待执行") }
        else if state == "queued" { summary = tr("正在准备") }
        else if !answer.isEmpty { summary = tr("正在回复") }
        else if blocks.last?["kind"].string == "tool_stream" || tools.last?["state"].string == "proposed" { summary = tr("正在准备工具") }
        else if blocks.last?["kind"].string == "reasoning" { summary = tr("正在思考") }
        else { summary = tools.isEmpty ? tr("正在处理") : tr("正在整理结果") }
    }

    static func stateTitle(_ value: String) -> String {
        ["completed": tr("已完成"), "failed": tr("未完成"), "denied": tr("已拒绝"), "expired": tr("已过期"),
         "interrupted": tr("已中断"), "canceled": tr("已停止"), "unknown": tr("结果待核对"),
         "approved": tr("已允许"), "executing": tr("进行中"), "proposed": tr("准备调用"),
         "pending": tr("等待审批"), "awaiting_approval": tr("等待审批")][value] ?? tr("待核对")
    }

    static func title(_ step: JSONValue) -> String {
        switch step["kind"].string {
        case "reasoning": return tr("思考摘要")
        case "text": return tr("过程说明")
        case "tool_stream": return tr("准备工具")
        default:
            if let label = step["preview"]["label"].string.nonempty { return toolLabel(label, name: step["name"].string) }
            let name = step["name"].string
            return ["kb_read_blocks": tr("文档段落"), "kb_document_links": tr("双向链接"),
                    "kb_list_templates": tr("空间模板"), "kb_preview_template": tr("预览文字"),
                    "assistant_propose_paragraphs": tr("逐段修改"),
                    "kb_search": tr("搜索知识库"), "kb_read_article": tr("阅读文章"), "kb_read_document": tr("阅读资料"),
                    "todo_list_items": tr("查看待办"), "calendar_events": tr("查看日程"), "finance_list_books": tr("查看账本"),
                    "finance_list_transactions": tr("查看交易"), "finance_statistics": tr("查询账本统计"),
                    "web_search": tr("搜索网页"), "web_fetch": tr("读取网页")][name] ?? name.nonempty ?? tr("工具调用")
        }
    }

    static func detail(_ step: JSONValue) -> String {
        let result = step["result"]
        if step["state"].string == "completed" {
            if result["truncated"].bool { return tr("仅返回部分结果") }
            if case .array(let items) = result["items"] {
                return tr("返回 {0} 项", items.count) + (result["has_more"].bool ? tr("，还有更多") : "")
            }
        }
        if step["state"].string == "executing" {
            let progress = step["progress"]
            var parts = [progress["message"].string].filter { !$0.isEmpty }
            if case .number(let value) = progress["progress"] {
                let unit = value.formatted(.number.precision(.fractionLength(0...2)))
                let total = progress["total"].int
                parts.append(total > 0 ? "\(unit) / \(total)" : unit)
            }
            if !parts.isEmpty { return parts.joined(separator: " · ") }
        }
        let targets = step["preview"]["targets"].array
        return targets.count > 1 ? tr("{0} 个对象", targets.count) : targets.first?["title"].string ?? ""
    }
}

enum AssistantReferences {
    static func summary(_ run: JSONValue) -> String {
        let sources = run["sources"].array.count
        let artifacts = run["artifacts"].array.count
        return [sources > 0 ? tr("{0} 个来源", sources) : "", artifacts > 0 ? tr("{0} 份成果", artifacts) : ""]
            .filter { !$0.isEmpty }.joined(separator: " · ")
    }

    static func readable(_ text: String, sources: [JSONValue]) -> String {
        guard text.contains("[[source:") else { return text }
        return text.replacing(/\[\[source:([a-f0-9-]{36})\]\]/) { match in
            guard let index = sources.firstIndex(where: { $0.id == match.1 }) else { return tr("〔来源待核对〕") }
            return sources[index]["available"].bool ? tr("〔来源 {0}〕", index + 1) : tr("〔来源不可用〕")
        }
    }
}
