import Foundation

public enum SignalingTransport: String, Codable, Sendable {
    case wss
}

public enum MediaTransport: String, Codable, Sendable {
    case webrtcRtpSrtpOpus = "webrtc.rtp.srtp.opus"
    case quicReserved = "quic.reserved"
}

public enum ClientAuthMethod: String, Codable, Sendable {
    case oidcAuthorizationCodePKCE = "oidc.authorization_code.pkce"
}

public enum ClientCodec: String, Codable, Sendable {
    case opusNB = "opus_nb"
    case opusWB = "opus_wb"
    case lpcm16_8k = "lpcm16_8k"
    case lpcm16_16k = "lpcm16_16k"
}

public enum ChannelState: String, Codable, Sendable {
    case unknown
    case online
    case degraded
    case offline
    case stale
}

public enum TxStatus: String, Codable, Sendable {
    case granted
    case denied
    case duplicate
    case expired
    case released
    case revoked
}

public enum LeaseScope: String, Codable, Sendable {
    case monitor
    case pttRequest = "ptt.request"
    case directoryRead = "directory.read"
}

public enum SpeakerSourceType: String, Codable, Sendable {
    case localRF = "local.rf"
    case arcLink = "arc.link"
    case remoteCommand = "remote.command"
}

public enum SpeakerVerificationLevel: String, Codable, Sendable {
    case unverified
    case operatorAsserted = "operator.asserted"
    case siteAttested = "site.attested"
}

public enum ServiceClass: String, Codable, Sendable {
    case amateur, gmrs, commercial, other
}