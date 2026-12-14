import Foundation
import Observation

/// UI-agnostic directory + monitor/TX selection (#531 / ARC-M10).
@Observable
@MainActor
public final class ArcDirectoryStore {
    public private(set) var channels: [String: ChannelRef] = [:]
    public private(set) var generatedAt: Date?
    public private(set) var freshnessPolicy: ChannelFreshnessPolicy = ChannelFreshnessPolicy()
  /// Monitor selection may include stale/offline channels (operator still hears last-known mix).
    public var monitorChannelIDs: Set<String> = []
  /// TX destination is distinct from monitor taps; never auto-synced to monitor set.
    public private(set) var transmitChannelID: String?
    public private(set) var lastRemovedChannelIDs: Set<String> = []

    public init() {}

    public func applySnapshot(_ snapshot: DirectorySnapshot, now: Date) {
        freshnessPolicy = snapshot.freshnessPolicy
        generatedAt = snapshot.generatedAt
        let nextIDs = Set(snapshot.channels.map(\.channelID))
        let previousIDs = Set(channels.keys)
        lastRemovedChannelIDs = previousIDs.subtracting(nextIDs)

        var map: [String: ChannelRef] = [:]
        for var ref in snapshot.channels {
            ref.state = ArcDirectoryPolicy.resolvedState(for: ref, now: now, policy: freshnessPolicy)
            map[ref.channelID] = ref
        }
        channels = map

        monitorChannelIDs = monitorChannelIDs.intersection(nextIDs)
        if let tx = transmitChannelID {
            if !nextIDs.contains(tx) {
                transmitChannelID = nil
            } else if let failure = transmitFailure(for: tx, now: now) {
                if failure != .unknownChannel {
                    transmitChannelID = nil
                }
            }
        }
    }

    public func setMonitorChannelIDs(_ ids: Set<String>) {
        monitorChannelIDs = ids.intersection(Set(channels.keys))
    }

    @discardableResult
    public func setTransmitDestination(_ channelID: String?, now: Date) -> ArcDirectorySelectionFailure? {
        guard let channelID else {
            transmitChannelID = nil
            return nil
        }
        guard channels[channelID] != nil else {
            return .notInDirectory
        }
        if let failure = transmitFailure(for: channelID, now: now) {
            return failure
        }
        transmitChannelID = channelID
        return nil
    }

    public func canTransmit(to channelID: String, now: Date) -> Bool {
        transmitFailure(for: channelID, now: now) == nil
    }

    public func transmitFailure(for channelID: String, now: Date) -> ArcDirectorySelectionFailure? {
        guard let ref = channels[channelID] else { return .unknownChannel }
        return ArcDirectoryPolicy.transmitFailure(ref: ref, now: now, policy: freshnessPolicy)
    }

    public func refreshDerivedStates(now: Date) {
        guard !channels.isEmpty else { return }
        var updated: [String: ChannelRef] = [:]
        for var ref in channels.values {
            ref.state = ArcDirectoryPolicy.resolvedState(for: ref, now: now, policy: freshnessPolicy)
            updated[ref.channelID] = ref
        }
        channels = updated
        if let tx = transmitChannelID, transmitFailure(for: tx, now: now) != nil {
            transmitChannelID = nil
        }
    }
}