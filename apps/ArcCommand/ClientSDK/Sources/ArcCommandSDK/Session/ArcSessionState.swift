import Foundation

public enum ArcConnectionPhase: Equatable, Sendable {
    case disconnected
    case discovering
    case authenticating
    case connectingSignaling
    case awaitingWelcome
    case active
    case unsupportedProtocol(client: ProtocolVersion, hub: ProtocolVersion)
    case failed(code: String, message: String)
}

/// UI-facing PTT presentation. **Granted** only after hub `tx.decision` grant (core simulation).
public enum ArcPTTPresentationPhase: Equatable, Sendable {
    case idle
    case requesting
    case granted(grantID: String, expiresAt: Date)
    case denied(code: String)
}

public struct ArcSessionSnapshot: Equatable, Sendable {
    public var phase: ArcConnectionPhase
    public var welcome: HubWelcome?
    public var sessionLeaseToken: String?
    public var sessionAffinityID: String?
    public var sessionScopes: Set<LeaseScope>
    public var ptt: ArcPTTPresentationPhase
    public var channelStates: [String: ChannelState]
    public var inboundDropped: Int
    public var selectedHubID: String?

    public init(
        phase: ArcConnectionPhase = .disconnected,
        welcome: HubWelcome? = nil,
        sessionLeaseToken: String? = nil,
        sessionAffinityID: String? = nil,
        sessionScopes: Set<LeaseScope> = [],
        ptt: ArcPTTPresentationPhase = .idle,
        channelStates: [String: ChannelState] = [:],
        inboundDropped: Int = 0,
        selectedHubID: String? = nil
    ) {
        self.phase = phase
        self.welcome = welcome
        self.sessionLeaseToken = sessionLeaseToken
        self.sessionAffinityID = sessionAffinityID
        self.sessionScopes = sessionScopes
        self.ptt = ptt
        self.channelStates = channelStates
        self.inboundDropped = inboundDropped
        self.selectedHubID = selectedHubID
    }
}