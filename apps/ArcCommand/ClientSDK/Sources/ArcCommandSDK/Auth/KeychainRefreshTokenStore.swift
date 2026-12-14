import Foundation
import Security

public enum KeychainRefreshError: Error, Sendable {
    case encodeFailed
    case storeFailed(OSStatus)
    case notFound
}

/// Refresh tokens only — `kSecAttrAccessibleWhenUnlockedThisDeviceOnly`, no iCloud sync.
public struct KeychainRefreshTokenStore: Sendable {
    private let service: String

    public init(service: String = "com.mor.arccommand.refresh") {
        self.service = service
    }

    private func account(profileID: String) -> String { "profile:\(profileID)" }

    public func saveRefreshToken(_ token: String, profileID: String) throws {
        guard let data = token.data(using: .utf8) else { throw KeychainRefreshError.encodeFailed }
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account(profileID: profileID),
            kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly,
            kSecAttrSynchronizable as String: kCFBooleanFalse as Any,
        ]
        SecItemDelete(query as CFDictionary)
        var add = query
        add[kSecValueData as String] = data
        let status = SecItemAdd(add as CFDictionary, nil)
        guard status == errSecSuccess else { throw KeychainRefreshError.storeFailed(status) }
    }

    public func loadRefreshToken(profileID: String) throws -> String {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account(profileID: profileID),
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var item: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &item)
        guard status == errSecSuccess, let data = item as? Data, let token = String(data: data, encoding: .utf8) else {
            throw KeychainRefreshError.notFound
        }
        return token
    }

    public func deleteRefreshToken(profileID: String) {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account(profileID: profileID),
        ]
        SecItemDelete(query as CFDictionary)
    }
}