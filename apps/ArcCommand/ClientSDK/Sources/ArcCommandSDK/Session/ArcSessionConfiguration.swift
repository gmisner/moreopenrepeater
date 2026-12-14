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
        profileID: String? = nil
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
    }
}