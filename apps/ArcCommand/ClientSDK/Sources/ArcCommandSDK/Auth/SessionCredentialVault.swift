import Foundation

/// Memory-only handset credentials (ADR 0019).
public final class SessionCredentialVault: @unchecked Sendable {
    private let lock = NSLock()
    private var accessToken: String?
    private var accessExpiresAt: Date?
    private var idToken: String?
    private var operatorSubject: String?

    public init() {}

    public func setAccessSession(accessToken: String, expiresIn: TimeInterval, idToken: String?, operatorSubject: String?, now: Date) {
        lock.lock()
        defer { lock.unlock() }
        self.accessToken = accessToken
        self.accessExpiresAt = now.addingTimeInterval(expiresIn)
        self.idToken = idToken
        self.operatorSubject = operatorSubject
    }

    public func bearerAuthorizationValue(now: Date) -> String? {
        lock.lock()
        defer { lock.unlock() }
        guard let token = accessToken, let exp = accessExpiresAt, exp > now else {
            return nil
        }
        return "Bearer \(token)"
    }

    public func accessTokenValue(now: Date) -> String? {
        lock.lock()
        defer { lock.unlock() }
        guard let token = accessToken, let exp = accessExpiresAt, exp > now else { return nil }
        return token
    }

    public func operatorSubjectValue() -> String? {
        lock.lock()
        defer { lock.unlock() }
        return operatorSubject
    }

    public func wipe() {
        lock.lock()
        defer { lock.unlock() }
        accessToken = nil
        accessExpiresAt = nil
        idToken = nil
        operatorSubject = nil
    }
}