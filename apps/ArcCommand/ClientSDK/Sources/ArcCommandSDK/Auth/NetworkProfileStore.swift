import Foundation

public protocol NetworkProfileStore: Sendable {
    func loadProfiles() throws -> [NetworkProfile]
    func saveProfiles(_ profiles: [NetworkProfile]) throws
    func activeProfileID() throws -> String?
    func setActiveProfileID(_ id: String?) throws
}

/// File-backed lab store (nonsensitive profiles only).
public final class FileNetworkProfileStore: NetworkProfileStore, @unchecked Sendable {
    private let fileURL: URL
    private let activeIDURL: URL
    private let encoder = JSONEncoder()
    private let decoder = JSONDecoder()

    public init(directory: URL) {
        self.fileURL = directory.appending(path: "arc_network_profiles.json")
        self.activeIDURL = directory.appending(path: "arc_active_profile_id.txt")
        encoder.outputFormatting = [.sortedKeys]
    }

    public func loadProfiles() throws -> [NetworkProfile] {
        guard FileManager.default.fileExists(atPath: fileURL.path) else { return [] }
        let data = try Data(contentsOf: fileURL)
        return try decoder.decode([NetworkProfile].self, from: data)
    }

    public func saveProfiles(_ profiles: [NetworkProfile]) throws {
        try FileManager.default.createDirectory(at: fileURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        try encoder.encode(profiles).write(to: fileURL, options: .atomic)
    }

    public func activeProfileID() throws -> String? {
        guard FileManager.default.fileExists(atPath: activeIDURL.path) else { return nil }
        let raw = try String(contentsOf: activeIDURL, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines)
        return raw.isEmpty ? nil : raw
    }

    public func setActiveProfileID(_ id: String?) throws {
        if let id {
            try id.write(to: activeIDURL, atomically: true, encoding: .utf8)
        } else if FileManager.default.fileExists(atPath: activeIDURL.path) {
            try FileManager.default.removeItem(at: activeIDURL)
        }
    }
}