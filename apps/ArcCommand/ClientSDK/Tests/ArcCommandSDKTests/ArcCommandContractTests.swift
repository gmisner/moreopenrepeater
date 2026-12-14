import Foundation
import Testing
@testable import ArcCommandSDK

@Test func goldenClientHelloRoundTrip() throws {
    let data = try loadFixture("arc_command_client_hello.json")
    let msg = try ArcCommandMessageCodec.parse(data: data)
    guard case .clientHello(let hello) = msg else {
        Issue.record("expected client.hello")
        return
    }
    let encoded = try ArcCommandMessageCodec.encode(.clientHello(hello))
    let again = try ArcCommandMessageCodec.parse(data: encoded)
    guard case .clientHello(let hello2) = again else {
        Issue.record("round-trip kind mismatch")
        return
    }
    #expect(hello2.selectedHubID == "hub_dispatch_1")
    #expect(hello2.header.schemaVersion == ArcCommandConstants.schemaVersion)
}

@Test func goldenHubWelcomeAuthPolicy() throws {
    let data = try loadFixture("arc_command_hub_welcome.json")
    let msg = try ArcCommandMessageCodec.parse(data: data)
    guard case .hubWelcome(let welcome) = msg else {
        Issue.record("expected hub.welcome")
        return
    }
    #expect(welcome.authPolicy.dashboardTokenPermitted == false)
    #expect(welcome.authPolicy.allowedMethods.contains(.oidcAuthorizationCodePKCE))
    #expect(welcome.txLeaseInitialSeconds == 1.0)
    #expect(welcome.txLeaseRenewalSeconds == 0.25)
}

@Test func protocolCompatibilityMatrix() {
    let hub = ProtocolVersion(major: 0, minor: 1)
    #expect(ArcCommandPolicy.isProtocolCompatible(client: ProtocolVersion(major: 0, minor: 1), hub: hub))
    #expect(ArcCommandPolicy.isProtocolCompatible(client: ProtocolVersion(major: 0, minor: 0), hub: hub))
    #expect(!ArcCommandPolicy.isProtocolCompatible(client: ProtocolVersion(major: 0, minor: 2), hub: hub))
    #expect(!ArcCommandPolicy.isProtocolCompatible(client: ProtocolVersion(major: 1, minor: 0), hub: hub))
}

@Test func negotiateMediaPrefersHubOrder() throws {
    let offer = MediaOffer(codecs: [.lpcm16_8k, .opusNB], frameMs: 20, mediaTransport: .webrtcRtpSrtpOpus)
    let profile = try ArcCommandPolicy.negotiateMedia(offer: offer, hubPrefers: [.opusWB, .opusNB])
    #expect(profile.codec == .opusNB)
    #expect(profile.mediaTransport == .webrtcRtpSrtpOpus)
}

@Test func dashboardAuthRejected() {
    #expect(!ArcCommandPolicy.clientAuthMethodAllowed("dashboard.token"))
    #expect(!ArcCommandPolicy.clientAuthMethodAllowed("auth.local.self_hosted"))
    #expect(ArcCommandPolicy.clientAuthMethodAllowed(ClientAuthMethod.oidcAuthorizationCodePKCE.rawValue))
}

@Test func unsupportedSchemaVersion() throws {
    var obj = try loadFixtureJSON("arc_command_client_hello.json")
    var header = obj["header"] as! [String: Any]
    header["schema_version"] = 99
    obj["header"] = header
    let data = try JSONSerialization.data(withJSONObject: obj)
    #expect(throws: ArcCommandCodecError.unsupportedSchemaVersion(99)) {
        _ = try ArcCommandMessageCodec.parse(data: data)
    }
}

private func loadFixture(_ name: String) throws -> Data {
    let base = name.replacingOccurrences(of: ".json", with: "")
    guard let url = Bundle.module.url(forResource: base, withExtension: "json", subdirectory: "Fixtures") else {
        throw NSError(domain: "ArcCommandSDKTests", code: 1, userInfo: [NSLocalizedDescriptionKey: "Missing fixture \(name)"])
    }
    return try Data(contentsOf: url)
}

private func loadFixtureJSON(_ name: String) throws -> [String: Any] {
    let data = try loadFixture(name)
    return try JSONSerialization.jsonObject(with: data) as! [String: Any]
}