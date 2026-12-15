import ArcCommandDesignSystem
import ArcCommandSDK
import SwiftUI

#Preview("Operator · disconnected") {
    let model = OperatorDashboardViewModel()
    return OperatorDashboardView(model: model)
        .arcTheme(.dark)
}

#Preview("Operator · receive only") {
    let sessionStore = ArcSessionStateStore(
        snapshot: ArcSessionSnapshot(
            phase: .active,
            sessionScopes: [.monitor, .directoryRead],
            ptt: .idle
        )
    )
    let model = OperatorDashboardViewModel(sessionStore: sessionStore)
    return OperatorDashboardView(model: model)
        .arcTheme(.dark)
}

#Preview("Operator · lab connected") {
    OperatorLabPreviewHost()
        .arcTheme(.dark)
}

private struct OperatorLabPreviewHost: View {
    @State private var model = OperatorDashboardViewModel()

    var body: some View {
        OperatorDashboardView(model: model)
            .task {
                guard let welcome = try? OperatorLabPreviewHost.loadWelcome() else { return }
                let session = OperatorLabEnvironment.makeConnectedSession(welcomeTemplate: welcome)
                model.attachLabSession(session)
                await model.connectLab()
                await model.directoryStore.setMonitorChannelIDs(["site_27175.ip"])
            }
    }

    private static func loadWelcome() throws -> HubWelcome {
        let data = """
        {"kind":"hub.welcome","header":{"schema_version":"1.0","message_id":"x","emitted_at":"2026-12-14T20:01:00Z","boot_id":"hub","seq":1,"source":{"module":"hub","version":"0"}},"hub_id":"hub_w7mor","protocol_version":{"major":1,"minor":0},"sites":["site_27175"],"heartbeat_interval_s":30,"tx_lease_renewal_s":5,"freshness_policy":{"stale_after_s":5,"offline_after_s":30},"media_profile":{"codec":"opus","frame_ms":20,"sample_rate_hz":48000,"media_transport":"webrtc.rtp.srtp.opus"},"media_transport":"webrtc.rtp.srtp.opus","capabilities":[]}
        """.data(using: .utf8)!
        guard case .hubWelcome(let w) = try ArcCommandMessageCodec.parse(data: data) else {
            throw NSError(domain: "preview", code: 1)
        }
        return w
    }
}