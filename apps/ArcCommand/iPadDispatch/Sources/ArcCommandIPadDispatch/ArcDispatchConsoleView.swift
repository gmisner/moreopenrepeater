import ArcCommandDesignSystem
import SwiftUI

/// iPad dispatch console: sidebar, multi-channel grid, fixed TX panel, activity timeline (#528).
public struct ArcDispatchConsoleView: View {
    @Environment(\.horizontalSizeClass) private var horizontalSizeClass

    @Bindable public var model: ArcDispatchConsoleModel
    public let pttInteractor: ArcDispatchPTTInteractor?
    public let hubDisplayName: String
    public let showsFixtureBanner: Bool

    public init(
        model: ArcDispatchConsoleModel,
        pttInteractor: ArcDispatchPTTInteractor?,
        hubDisplayName: String = "ARC Command Hub",
        showsFixtureBanner: Bool = true
    ) {
        self.model = model
        self.pttInteractor = pttInteractor
        self.hubDisplayName = hubDisplayName
        self.showsFixtureBanner = showsFixtureBanner
    }

    public var body: some View {
        let layout = activeLayout
        Group {
            if layout.sidebarWidth > 0, horizontalSizeClass == .regular {
                NavigationSplitView {
                    ArcDispatchSidebar(
                        siteLabel: hubDisplayName,
                        health: model.networkHealth(),
                        latencyMs: model.connectionQuality().latencyMs.roundedMilliseconds,
                        channels: model.channelFixtures(),
                        onSelectChannel: { id in
                            model.selectedSidebarChannelID = id
                        }
                    )
                    .navigationTitle("Dispatch")
                } detail: {
                    consoleDetail(layout: layout)
                }
            } else {
                NavigationStack {
                    consoleDetail(layout: layout)
                        .navigationTitle("Dispatch")
                }
            }
        }
        .arcTheme(.dark)
        .safeAreaInset(edge: .top) {
            if showsFixtureBanner {
                ArcFixtureBanner()
            }
        }
    }

    private var activeLayout: ArcDispatchLayoutConfiguration {
        let sizeClass: ArcDispatchHorizontalSizeClass =
            horizontalSizeClass == .regular ? .regular : .compact
        return model.layout.adapted(for: sizeClass)
    }

    @ViewBuilder
    private func consoleDetail(layout: ArcDispatchLayoutConfiguration) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if horizontalSizeClass != .regular {
                    let quality = model.connectionQuality()
                    ArcNetworkHealthChip(
                        health: ArcDispatchPresentation.networkHealth(quality: quality),
                        latencyMs: quality.latencyMs.roundedMilliseconds
                    )
                }
                ArcDispatchDiagnosticsRow(summary: model.connectionQuality())
                ArcDispatchChannelGrid(
                    channels: model.channelFixtures(),
                    onSelectTransmit: { id in
                        _ = model.selectTransmitDestination(id, now: Date())
                    },
                    onToggleMonitor: { id in
                        Task { await model.toggleMonitor(channelID: id) }
                    }
                )
                if !model.topologyRows.isEmpty {
                    Text("Topology: \(model.topologyRows.count) authorized row(s)")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .accessibilityLabel("Network topology, \(model.topologyRows.count) rows")
                }
                if layout.showsActivityTimeline {
                    ArcActivityTimeline(entries: model.activityTimeline)
                }
            }
            .padding()
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            if layout.txPanelPinned {
                ArcDispatchTXPanel(model: model, pttInteractor: pttInteractor)
                    .padding()
                    .background(.ultraThinMaterial)
            }
        }
    }
}