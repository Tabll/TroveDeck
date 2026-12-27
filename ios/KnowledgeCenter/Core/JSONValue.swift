import Foundation

/// A lossless boundary for the existing REST contract. Money remains a string.
enum JSONValue: Codable, Sendable, Equatable, Identifiable {
    case object([String: JSONValue]), array([JSONValue]), string(String), number(Double), bool(Bool), null

    init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if c.decodeNil() { self = .null }
        else if let v = try? c.decode(Bool.self) { self = .bool(v) }
        else if let v = try? c.decode(String.self) { self = .string(v) }
        else if let v = try? c.decode([String: JSONValue].self) { self = .object(v) }
        else if let v = try? c.decode([JSONValue].self) { self = .array(v) }
        else { self = .number(try c.decode(Double.self)) }
    }
    func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch self {
        case .object(let v): try c.encode(v)
        case .array(let v): try c.encode(v)
        case .string(let v): try c.encode(v)
        case .number(let v): try c.encode(v)
        case .bool(let v): try c.encode(v)
        case .null: try c.encodeNil()
        }
    }
    subscript(_ key: String) -> JSONValue {
        get { if case .object(let v) = self { return v[key] ?? .null }; return .null }
        set { if case .object(var v) = self { v[key] = newValue; self = .object(v) } }
    }
    var string: String { if case .string(let v) = self { return v }; return "" }
    var array: [JSONValue] { if case .array(let v) = self { return v }; return [] }
    var bool: Bool { if case .bool(let v) = self { return v }; return false }
    var int: Int { if case .number(let v) = self { return Int(v) }; return 0 }
    var id: String { self["id"].string }
    static func text(_ value: String?) -> JSONValue { value.map(JSONValue.string) ?? .null }
}

extension JSONValue: ExpressibleByStringLiteral, ExpressibleByIntegerLiteral, ExpressibleByBooleanLiteral, ExpressibleByDictionaryLiteral, ExpressibleByArrayLiteral {
    init(stringLiteral value: String) { self = .string(value) }
    init(integerLiteral value: Int) { self = .number(Double(value)) }
    init(booleanLiteral value: Bool) { self = .bool(value) }
    init(dictionaryLiteral elements: (String, JSONValue)...) { self = .object(Dictionary(uniqueKeysWithValues: elements)) }
    init(arrayLiteral elements: JSONValue...) { self = .array(elements) }
}

enum Display {
    static func timestamp(_ value: String, timezone: String = "Asia/Shanghai") -> String {
        let parser = ISO8601DateFormatter()
        parser.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        let date = parser.date(from: value) ?? ISO8601DateFormatter().date(from: value)
        guard let date else { return value.isEmpty ? "—" : value }
        let f = DateFormatter(); f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: timezone); f.dateFormat = "yyyy-MM-dd HH:mm:ss"
        return f.string(from: date)
    }
    static func day(_ date: Date = .now, timezone: String = "Asia/Shanghai") -> String {
        let f = DateFormatter(); f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: timezone); f.dateFormat = "yyyy-MM-dd"
        return f.string(from: date)
    }
    static func money(_ value: String, currency: String = "CNY") -> String {
        guard let decimal = Decimal(string: value, locale: Locale(identifier: "en_US_POSIX")) else { return "—" }
        let f = NumberFormatter(); f.locale = Locale(identifier: LanguagePreference.shared.current.rawValue); f.numberStyle = .decimal
        let digits = ["JPY": 0, "KRW": 0, "KWD": 3][currency] ?? 2
        f.minimumFractionDigits = digits; f.maximumFractionDigits = digits
        return (currency == "CNY" ? "¥ " : currency + " ") + (f.string(from: decimal as NSDecimalNumber) ?? value)
    }
}

struct SSEParser {
    private var data: [String] = []
    private var size = 0
    mutating func feed(_ line: String) throws -> JSONValue? {
        if line.isEmpty {
            defer { data = []; size = 0 }
            guard !data.isEmpty else { return nil }
            return try JSONDecoder().decode(JSONValue.self, from: Data(data.joined(separator: "\n").utf8))
        }
        if line.hasPrefix("data:") {
            let body = String(line.dropFirst(5)).trimmingCharacters(in: .whitespaces)
            size += body.utf8.count
            guard size <= 2 * 1024 * 1024 else { throw ClientError.message(tr("事件内容超过限制，请重新载入对话")) }
            data.append(body)
        }
        return nil
    }
}

enum ClientError: LocalizedError, Equatable {
    case message(String), originalUnavailable(String), unauthenticated
    var errorDescription: String? {
        switch self {
        case .message(let text), .originalUnavailable(let text): text
        case .unauthenticated: tr("登录已过期，请重新登录")
        }
    }
}
