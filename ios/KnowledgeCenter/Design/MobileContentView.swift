import SwiftUI
import WebKit

/// Executes only the bundled editor, never server-provided scripts or remote subresources.
struct MobileContentView: UIViewRepresentable {
    @Environment(Workspace.self) private var workspace
    @Environment(\.locale) private var locale
    @Environment(\.colorScheme) private var scheme
    @Environment(\.dynamicTypeSize) private var typeSize
    let bodyText: String
    var mode = "html"
    var draft: ArticleDraftSession? = nil
    var imageData: String? = nil
    var insertion: PageLinkInsertion? = nil
    var onReference: (PageReference) -> Void = { _ in }
    var onChange: (String, Int) -> Void = { _, _ in }
    var onImage: () -> Void = {}
    var onHeight: (CGFloat) -> Void = { _ in }
    func makeCoordinator() -> Coordinator { Coordinator() }
    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.setURLSchemeHandler(context.coordinator, forURLScheme: "kc-editor")
        config.userContentController.add(context.coordinator, name: "nativeEditor")
        let view = WKWebView(frame: .zero, configuration: config)
        view.isOpaque = false; view.backgroundColor = .clear; view.scrollView.backgroundColor = .clear
        view.scrollView.keyboardDismissMode = .interactive
        view.navigationDelegate = context.coordinator
        view.scrollView.isScrollEnabled = mode == "edit"
        view.accessibilityIdentifier = mode == "edit" ? "article.richBody" : "article.content"
        context.coordinator.view = view
        context.coordinator.parent = self
        view.load(URLRequest(url: URL(string: "kc-editor://bundle/index.html")!))
        return view
    }
    func updateUIView(_ view: WKWebView, context: Context) {
        context.coordinator.parent = self
        context.coordinator.configure()
        if let imageData, context.coordinator.lastImage != imageData {
            context.coordinator.lastImage = imageData
            if context.coordinator.ready { view.evaluateJavaScript("window.kc.insertImage(\(Coordinator.json(imageData)))", completionHandler: nil) }
        }
    }
    static func dismantleUIView(_ view: WKWebView, coordinator: Coordinator) {
        view.stopLoading(); view.configuration.userContentController.removeScriptMessageHandler(forName: "nativeEditor")
        coordinator.parent = nil; coordinator.view = nil
    }
    @MainActor final class Coordinator: NSObject, WKNavigationDelegate, WKScriptMessageHandler, WKURLSchemeHandler {
        var parent: MobileContentView?
        weak var view: WKWebView?
        var ready = false
        var lastImage: String?
        var lastInsertion: UUID?
        static func json(_ value: String) -> String { String(decoding: try! JSONEncoder().encode(value), as: UTF8.self) }
        func configure() {
            guard ready, let parent else { return }
            if let draft = parent.draft {
                draft.capture = { [weak self] in
                    guard let view = self?.view, self?.ready == true else { throw ClientError.message(tr("编辑器尚未就绪")) }
                    let raw: String = try await withCheckedThrowingContinuation { continuation in
                        view.evaluateJavaScript("window.kc.snapshot()") { result, error in
                            if let error { continuation.resume(throwing: error) }
                            else if let value = result as? String { continuation.resume(returning: value) }
                            else { continuation.resume(throwing: ClientError.message(tr("无法读取编辑器内容"))) }
                        }
                    }
                    let value = try JSONDecoder().decode(JSONValue.self, from: Data(raw.utf8))
                    return (value["html"].string, value["pending"].int)
                }
            }
            let font = UIFont.preferredFont(forTextStyle: .body).pointSize
            let color = UIColor(parent.workspace.accent).resolvedColor(with: UITraitCollection(userInterfaceStyle: parent.scheme == .dark ? .dark : .light))
            var red: CGFloat = 0, green: CGFloat = 0, blue: CGFloat = 0, alpha: CGFloat = 0
            color.getRed(&red, green: &green, blue: &blue, alpha: &alpha)
            let accent = String(format: "#%02X%02X%02X", Int(red * 255), Int(green * 255), Int(blue * 255))
            let data: JSONValue = ["body": .string(parent.bodyText), "mode": .string(parent.mode),
                "language": .string(parent.locale.language.languageCode?.identifier == "en" ? "en" : "zh-CN"),
                "dark": .bool(parent.scheme == .dark), "fontSize": .number(Double(font)),
                "accent": .string(accent),
                "documentKey": .string(parent.draft?.id ?? "read"),
                "disabled": .bool(parent.draft?.publishing ?? false), "sourceUrl": parent.draft?.value["source_url"] ?? ""]
            if let bytes = try? APIClient.encode(data) { view?.evaluateJavaScript("window.kc.configure(\(String(decoding: bytes, as: UTF8.self)))", completionHandler: nil) }
            if let item = parent.insertion, item.id != lastInsertion, parent.draft?.valid == true,
               let bytes = try? APIClient.encode(item.payload) {
                lastInsertion = item.id
                view?.evaluateJavaScript("window.kc.insertLink(\(String(decoding: bytes, as: UTF8.self)))", completionHandler: nil)
            }
        }
        func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
            guard message.frameInfo.isMainFrame, message.frameInfo.securityOrigin.protocol == "kc-editor",
                  message.frameInfo.securityOrigin.host == "bundle", let parent,
                  let raw = message.body as? String, raw.utf8.count <= 24 * 1024 * 1024,
                  let value = try? JSONDecoder().decode(JSONValue.self, from: Data(raw.utf8)) else { return }
            switch value["type"].string {
            case "ready": ready = true; configure()
            case "height":
                view?.scrollView.isScrollEnabled = parent.mode == "edit" || value["height"].int >= 20000
                parent.onHeight(CGFloat(max(40, min(20000, value["height"].int + 8))))
            case "changed":
                if parent.mode == "edit", parent.draft?.valid == true { parent.onChange(value["html"].string, value["pending"].int) }
            case "pickImage": if parent.mode == "edit", parent.draft?.valid == true { parent.onImage() }
            case "link":
                if let reference = PageReference(value["href"].string) { parent.onReference(reference); return }
                if let url = URL(string: value["href"].string), ["https", "http"].contains(url.scheme ?? ""), url.user == nil, url.password == nil { UIApplication.shared.open(url) }
            case "image":
                guard let draft = parent.draft, draft.valid else { return }
                let generation = parent.workspace.client.sessionGeneration
                Task {
                    var result = "", error = ""
                    do {
                        if parent.workspace.isDemo { throw ClientError.message(tr("演示不下载外链图片，可从本机添加图片")) }
                        result = try await parent.workspace.client.call("libraries/\(draft.value["library_id"].string)/article-images", method: "POST", payload: ["source": value["source"]])["data_url"].string
                    } catch let failure { error = failure.localizedDescription }
                    guard draft.valid, self.parent?.draft === draft, generation == parent.workspace.client.sessionGeneration else { return }
                    self.view?.evaluateJavaScript("window.kc.imageResult(\(Self.json(value["id"].string)),\(Self.json(result)),\(Self.json(error)))", completionHandler: nil)
                }
            default: break
            }
        }
        func webView(_ webView: WKWebView, start urlSchemeTask: any WKURLSchemeTask) {
            guard let url = urlSchemeTask.request.url, url.host == "bundle", url.query == nil,
                  let root = Bundle.main.url(forResource: "editor", withExtension: nil) else {
                urlSchemeTask.didFailWithError(URLError(.resourceUnavailable)); return
            }
            let file = root.appendingPathComponent(url.path).standardizedFileURL
            guard file.path.hasPrefix(root.standardizedFileURL.path + "/"), ["html", "js", "css"].contains(file.pathExtension),
                  let data = try? Data(contentsOf: file) else { urlSchemeTask.didFailWithError(URLError(.noPermissionsToReadFile)); return }
            let mime = ["html": "text/html", "js": "text/javascript", "css": "text/css"][file.pathExtension]!
            urlSchemeTask.didReceive(URLResponse(url: url, mimeType: mime, expectedContentLength: data.count, textEncodingName: "UTF-8"))
            urlSchemeTask.didReceive(data); urlSchemeTask.didFinish()
        }
        func webView(_ webView: WKWebView, stop urlSchemeTask: any WKURLSchemeTask) {}
        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping @MainActor @Sendable (WKNavigationActionPolicy) -> Void) {
            let url = action.request.url
            decisionHandler(url?.scheme == "kc-editor" && url?.host == "bundle" && action.navigationType == .other ? .allow : .cancel)
        }
    }
}
