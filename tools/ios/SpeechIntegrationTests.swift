import Foundation

@main struct SpeechIntegrationTests {
    @MainActor static func main() async throws {
        // Fixed synthetic fixture; no production switch, audio files, API key or microphone input.
        let server = "http://127.0.0.1:18065"
        let api = APIClient(server: server, restore: false, persist: false)
        _ = try await api.login(server: server, username: "assistant-preview", password: "synthetic-assistant-password")
        let connection = try await api.speechCatalog()["items"].array.first { $0["kind"].string == "speech" }!
        precondition(connection["name"].string.hasPrefix("Synthetic"))
        let before = try await api.speechMembership()["speech"]["used"].int
        let conversations = try await api.call("assistant/conversations")["items"].array
        let id = UUID().uuidString.lowercased(), clip = try SpeechClip.synthetic()
        let result = try await api.recognizeSpeech(id: id, connection: connection, audio: clip.wav)
        precondition(result["state"].string == "settled" && result["charged_seconds"].int == 2 && result["text"].string.contains("合成"))
        print("PASS native authenticated canonical WAV upload and real server two-second settlement")
        let repeated = try await api.recognizeSpeech(id: id, connection: connection, audio: clip.wav)
        precondition(repeated == result)
        let after = try await api.speechMembership()["speech"]["used"].int
        precondition(after - before == 2)
        print("PASS duplicate UUID uses the original result without charging again")
        do {
            _ = try await api.recognizeSpeech(id: id, connection: connection, audio: SpeechClip(pcm: Data(repeating: 0, count: 32000)).wav)
            preconditionFailure("Changed audio accepted under same UUID")
        } catch let error as SpeechHTTPError { precondition(error.status == 409) }
        print("PASS same UUID with changed audio is rejected")
        let recent = try await api.recentSpeech()
        precondition(recent["items"].array.contains { $0.id == id && $0["result_available"].bool })
        let found = try await api.speechResult(id: id)
        precondition(found["text"] == result["text"])
        print("PASS own transcript recovery through real GET endpoints")
        let other = APIClient(server: server, restore: false, persist: false)
        _ = try await other.login(server: server, username: "assistant-member", password: "synthetic-member-password")
        do { _ = try await other.speechResult(id: id); preconditionFailure("Cross-account transcript leaked") }
        catch let error as SpeechHTTPError { precondition(error.status == 404) }
        do { try await other.clearSpeechResult(id: id); preconditionFailure("Cross-account result removed") }
        catch let error as SpeechHTTPError { precondition(error.status == 404) }
        print("PASS cross-account read and deletion remain forbidden")
        try await api.clearSpeechResult(id: id)
        let cleared = try await api.speechResult(id: id)
        precondition(!cleared["result_available"].bool && cleared["text"] == .null && cleared["charged_seconds"].int == 2)
        let finalConversations = try await api.call("assistant/conversations")["items"].array
        precondition(conversations == finalConversations)
        print("PASS transcript clearing preserves metering and ASR creates no conversation or AI run")
        try await api.logout(); try await other.logout()
        print("6 native speech integration groups passed against dedicated synthetic backend.")
    }
}
