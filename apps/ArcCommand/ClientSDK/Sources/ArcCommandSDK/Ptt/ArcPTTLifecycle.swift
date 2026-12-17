import Foundation

/// Correlates transmit holds with connection generation, hub session binding, and signaling seq (#530).
struct ArcPTTLifecycle: Sendable {
    var connectionGeneration: UInt64 = 0
    var holdGeneration: UInt64 = 0
    var signalingSeq: Int = 0
    var hubGrantSessionKey: String = ""

    var pendingRequestMessageID: String?
    var pendingHoldGeneration: UInt64?
    var pendingConnectionGeneration: UInt64?

    var activeGrantID: String?
    var activeHoldGeneration: UInt64?
    var activeConnectionGeneration: UInt64?
    var leaseExpiresAt: Date?

    var pendingRenewMessageID: String?
    var pendingRenewGrantID: String?
    var pendingRenewHoldGeneration: UInt64?
    var pendingRenewConnectionGeneration: UInt64?
    var consumedRenewMessageIDs: Set<String> = []

    var pendingReleaseMessageID: String?
    var pendingReleaseGrantID: String?
    var pendingReleaseHoldGeneration: UInt64?
    var pendingReleaseConnectionGeneration: UInt64?

    var adoptedGrantRequestMessageID: String?
    var adoptedGrantExpiresAt: Date?

    var fencedRequestMessageIDs: Set<String> = []
    var orphanReleaseRequestIDs: Set<String> = []

    mutating func bumpConnection(nowHubKey: String) {
        connectionGeneration &+= 1
        hubGrantSessionKey = nowHubKey
        signalingSeq = 0
        clearActive()
        clearPending()
        clearPendingRenew()
        clearPendingRelease()
        fencedRequestMessageIDs.removeAll()
        orphanReleaseRequestIDs.removeAll()
        consumedRenewMessageIDs.removeAll()
    }

    mutating func fencePendingAndBumpHold() {
        if let pendingRequestMessageID {
            fencedRequestMessageIDs.insert(pendingRequestMessageID)
        }
        holdGeneration &+= 1
        clearPending()
        clearActive()
        clearPendingRenew()
    }

    mutating func beginPendingRequest(messageID: String) {
        holdGeneration &+= 1
        pendingRequestMessageID = messageID
        pendingHoldGeneration = holdGeneration
        pendingConnectionGeneration = connectionGeneration
        signalingSeq &+= 1
    }

    mutating func adoptGrant(grantID: String, expiresAt: Date, requestMessageID: String) {
        activeGrantID = grantID
        activeHoldGeneration = pendingHoldGeneration ?? holdGeneration
        activeConnectionGeneration = pendingConnectionGeneration ?? connectionGeneration
        leaseExpiresAt = expiresAt
        adoptedGrantRequestMessageID = requestMessageID
        adoptedGrantExpiresAt = expiresAt
        clearPending()
    }

    mutating func beginPendingRenew(messageID: String, grantID: String) {
        pendingRenewMessageID = messageID
        pendingRenewGrantID = grantID
        pendingRenewHoldGeneration = activeHoldGeneration
        pendingRenewConnectionGeneration = activeConnectionGeneration
    }

    mutating func clearPendingRenew() {
        pendingRenewMessageID = nil
        pendingRenewGrantID = nil
        pendingRenewHoldGeneration = nil
        pendingRenewConnectionGeneration = nil
    }

    mutating func beginPendingRelease(messageID: String, grantID: String) {
        pendingReleaseMessageID = messageID
        pendingReleaseGrantID = grantID
        pendingReleaseHoldGeneration = holdGeneration
        pendingReleaseConnectionGeneration = connectionGeneration
    }

    mutating func clearPendingRelease() {
        pendingReleaseMessageID = nil
        pendingReleaseGrantID = nil
        pendingReleaseHoldGeneration = nil
        pendingReleaseConnectionGeneration = nil
    }

    mutating func clearActive() {
        activeGrantID = nil
        activeHoldGeneration = nil
        activeConnectionGeneration = nil
        leaseExpiresAt = nil
        adoptedGrantRequestMessageID = nil
        adoptedGrantExpiresAt = nil
    }

    mutating func clearPending() {
        pendingRequestMessageID = nil
        pendingHoldGeneration = nil
        pendingConnectionGeneration = nil
    }

    func acceptsGrantDecision(requestID: String?) -> Bool {
        guard let requestID, let pendingRequestMessageID else { return false }
        guard requestID == pendingRequestMessageID else { return false }
        guard pendingConnectionGeneration == connectionGeneration else { return false }
        guard pendingHoldGeneration == holdGeneration else { return false }
        return !fencedRequestMessageIDs.contains(requestID)
    }

    func isFenced(requestID: String?) -> Bool {
        guard let requestID else { return false }
        return fencedRequestMessageIDs.contains(requestID)
    }

    func acceptsPendingTerminalDecision(requestID: String?) -> Bool {
        guard let requestID, let pendingRequestMessageID else { return false }
        guard requestID == pendingRequestMessageID else { return false }
        guard pendingConnectionGeneration == connectionGeneration else { return false }
        guard pendingHoldGeneration == holdGeneration else { return false }
        return !fencedRequestMessageIDs.contains(requestID)
    }

    func acceptsReleaseDecision(requestID: String?, grantID: String?) -> Bool {
        guard let requestID, let grantID else { return false }
        guard pendingReleaseMessageID == requestID else { return false }
        guard pendingReleaseGrantID == grantID else { return false }
        guard pendingReleaseConnectionGeneration == connectionGeneration else { return false }
        guard pendingReleaseHoldGeneration == holdGeneration else { return false }
        return true
    }

    func acceptsRevoked(grantID: String?) -> Bool {
        guard let grantID, let activeGrantID, grantID == activeGrantID else { return false }
        return activeConnectionGeneration == connectionGeneration
    }

    func acceptsLabRenewConfirmation(
        requestMessageID: String,
        grantID: String,
        newExpiry: Date
    ) -> Bool {
        guard !consumedRenewMessageIDs.contains(requestMessageID) else { return false }
        guard pendingRenewMessageID == requestMessageID else { return false }
        guard pendingRenewGrantID == grantID else { return false }
        guard pendingRenewConnectionGeneration == connectionGeneration else { return false }
        guard pendingRenewHoldGeneration == holdGeneration else { return false }
        guard activeGrantID == grantID else { return false }
        guard activeConnectionGeneration == connectionGeneration else { return false }
        guard let leaseExpiresAt, newExpiry > leaseExpiresAt else { return false }
        return true
    }

    mutating func markRenewConsumed(requestMessageID: String, newExpiry: Date) {
        consumedRenewMessageIDs.insert(requestMessageID)
        leaseExpiresAt = newExpiry
        clearPendingRenew()
    }

    mutating func recordOrphanRelease(requestID: String) {
        orphanReleaseRequestIDs.insert(requestID)
    }

    func isOrphanRelease(requestID: String?) -> Bool {
        guard let requestID else { return false }
        return orphanReleaseRequestIDs.contains(requestID)
    }
}

@MainActor
public protocol ArcPTTCommitObserver: AnyObject, Sendable {
    func arcPTTStateDidCommit(from previous: ArcPTTPresentationPhase, to next: ArcPTTPresentationPhase)
}