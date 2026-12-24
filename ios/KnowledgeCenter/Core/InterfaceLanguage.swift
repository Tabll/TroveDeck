import Foundation
import Observation
import Synchronization

enum InterfaceLanguage: String, CaseIterable, Sendable {
    case chinese = "zh-CN"
    case english = "en"

    var name: String { self == .english ? "English" : "简体中文" }
    var other: Self { self == .english ? .chinese : .english }
}

/// View reads participate in SwiftUI observation. Background requests can also
/// read the current language for local errors without accessing the main actor.
@Observable final class LanguagePreference: Sendable {
    static let shared = LanguagePreference()
    private static let key = "trove.interface.language"
    private let selection: Mutex<InterfaceLanguage>

    init() {
        let saved = UserDefaults.standard.string(forKey: Self.key) ?? ""
        selection = Mutex(InterfaceLanguage(rawValue: saved) ?? .chinese)
    }

    var current: InterfaceLanguage {
        access(keyPath: \.current)
        return selection.withLock { $0 }
    }

    @MainActor func select(_ language: InterfaceLanguage) {
        guard language != current else { return }
        withMutation(keyPath: \.current) {
            selection.withLock { $0 = language }
            UserDefaults.standard.set(language.rawValue, forKey: Self.key)
        }
    }
}

enum InterfaceCopy {
    static let english = catalog("interface.en")
    static let service = catalog("service.en")

    private static func catalog(_ name: String) -> [String: String] {
        guard let url = Bundle.main.url(forResource: name, withExtension: "json"),
              let data = try? Data(contentsOf: url),
              let entries = try? JSONDecoder().decode([String: String].self, from: data)
        else { return [:] }
        return entries
    }

    /// Substitute only the original placeholders. Text inserted by a user
    /// may contain braces or match an interface label and must stay verbatim.
    static func render(_ source: String, _ values: [Any], in table: [String: String]) -> String {
        let singular = values.first as? Int == 1 ? table[source + "#one"] : nil
        let pattern = singular ?? table[source] ?? source
        guard !values.isEmpty else { return pattern }
        return pattern.replacing(/\{([0-9]+)\}/) { match in
            guard let index = Int(match.1), values.indices.contains(index) else { return String(match.0) }
            return String(describing: values[index])
        }
    }
}

func tr(_ source: String, _ values: Any...) -> String {
    let english = LanguagePreference.shared.current == .english
    return InterfaceCopy.render(source, values, in: english ? InterfaceCopy.english : [:])
}

// Only system notices and built-in tool descriptions are looked up. User
// records, message bodies and execution payloads retain their original values.
func serviceText(_ source: String) -> String {
    guard LanguagePreference.shared.current == .english else { return source }
    return InterfaceCopy.service[source] ?? source
}

func toolLabel(_ label: String, name: String) -> String {
    if (name == "web_search" || name == "web_fetch"), let separator = label.range(of: " · ") {
        return serviceText(String(label[..<separator.lowerBound])) + label[separator.lowerBound...]
    }
    return serviceText(label)
}
