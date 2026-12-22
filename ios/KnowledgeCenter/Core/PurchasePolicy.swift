import Foundation

/// Shared by checkout and transaction recovery; server verification is still authoritative.
enum PurchasePolicy {
    static func canSubmit(environment: String, accountToken: UUID?, expectedToken: UUID?, sameSession: Bool) -> Bool {
        environment == "Sandbox" && accountToken != nil && accountToken == expectedToken && sameSession
    }
    static func canFinish(serverVerified: Bool, environment: String, sameSession: Bool) -> Bool {
        serverVerified && environment == "sandbox" && sameSession
    }
}
