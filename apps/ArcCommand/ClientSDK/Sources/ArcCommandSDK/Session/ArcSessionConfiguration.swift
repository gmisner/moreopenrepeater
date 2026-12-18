import Foundation

public struct ArcSessionConfiguration: Sendable, Hashable {
    public var hubBaseURL: URL
    public var selectedHubID: String
    public var clientInstallID: String
    public var deviceModel: String
    public var sessionBootID: String
    public var sessionAffinityHint: String?
    public var mediaOffer: MediaOffer
    public var oidc: OIDCConfiguration
    public var profileID: String?
    /// Expected Hub resource audience (`hub://…`) when discovery publishes `resource_audience`.
    public var resourceAudience: String?
    /// Profile-approved signaling TCP port when it differs from the HTTPS hub base port.
    public var approvedSignalingPort: Int?

    public init(
        hubBaseURL: URL,
        selectedHubID: String,
        clientInstallID: String,
        deviceModel: String = "iPhoneSimulator",
        sessionBootID: String,
        sessionAffinityHint: String? = nil,
        mediaOffer: MediaOffer = MediaOffer(
            codecs: [.opusWB, .opusNB],
            frameMs: 20,
            mediaTransport: .webrtcRtpSrtpOpus
        ),
        oidc: OIDCConfiguration,
        profileID: String? = nil,
        resourceAudience: String? = nil,
        approvedSignalingPort: Int? = nil
    ) {
        self.hubBaseURL = hubBaseURL
        self.selectedHubID = selectedHubID
        self.clientInstallID = clientInstallID
        self.deviceModel = deviceModel
        self.sessionBootID = sessionBootID
        self.sessionAffinityHint = sessionAffinityHint
        self.mediaOffer = mediaOffer
        self.oidc = oidc
        self.profileID = profileID
        self.resourceAudience = resourceAudience
        self.approvedSignalingPort = approvedSignalingPort
    }
}