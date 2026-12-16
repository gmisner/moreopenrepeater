import ArcCommandDesignSystem
import SwiftUI

public struct OperatorDashboardView: View {
    @Environment(\.arcPalette) private var palette
    @Environment(\.verticalSizeClass) private var verticalSizeClass

  @Bindable public var model: OperatorDashboardViewModel

    public init(model: OperatorDashboardViewModel) {
        self.model = model
    }

    public var body: some View {
        Group {
            if verticalSizeClass == .compact {
                landscapeBody
            } else {
                portraitBody
            }
        }
        .background(palette.background)
    }

    private var portraitBody: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    if model.showsLabBanner { ArcFixtureBanner() }
                    statusHeader
                    transmitCard
                    speakerCard
                    channelsCard
                    OperatorTopologySection(
                        rows: model.topologyRows,
                        mapAnnotations: model.topologyMapAnnotations
                    )
                    OperatorActivityStrip(events: model.activityEvents)
                    OperatorDiagnosticsRow(summary: model.connectionQuality)
                    controlsRow
                }
                .padding()
            }
            pttBar
        }
    }

    private var landscapeBody: some View {
        HStack(alignment: .top, spacing: 12) {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    if model.showsLabBanner { ArcFixtureBanner() }
                    statusHeader
                    transmitCard
                    channelsCard
                }
                .padding([.leading, .vertical])
            }
            .frame(maxWidth: .infinity)

            VStack(spacing: 12) {
                speakerCard
                OperatorActivityStrip(events: model.activityEvents)
                controlsRow
                Spacer(minLength: 0)
                pttBarLandscape
            }
            .padding([.trailing, .vertical])
            .frame(width: 320)
        }
    }

    private var statusHeader: some View {
        HStack(spacing: 8) {
            ArcNetworkHealthChip(
                health: OperatorPresentation.networkHealth(
                    quality: model.connectionQuality,
                    sessionMode: model.sessionMode
                ),
                latencyMs: model.connectionQuality.latencyMs.roundedMilliseconds
            )
            sessionChip
            Spacer(minLength: 0)
            Button(model.scanState.label) {
                Task { await model.toggleScan() }
            }
            .buttonStyle(.bordered)
            .frame(minHeight: ArcMetrics.minTouchTarget)
            .accessibilityLabel("Scan, \(model.scanState.label)")
        }
    }

    private var sessionChip: some View {
        let label: String = {
            switch model.sessionMode {
            case .disconnected: return "Disconnected"
            case .connected: return "Connected"
            case .receiveOnly: return "Receive only"
            }
        }()
        return Text(label)
            .font(.caption.weight(.semibold))
            .padding(.horizontal, 10)
            .padding(.vertical, 6)
            .background(palette.surfaceElevated)
            .overlay(Capsule().stroke(palette.border))
            .clipShape(Capsule())
            .accessibilityLabel("Session \(label)")
    }

    private var transmitCard: some View {
        ArcAdaptiveCard(
            title: "Transmit destination",
            subtitle: model.transmitDestinationLabel ?? "None selected",
            attention: model.destinationBlocked && model.transmitDestinationLabel != nil
        ) {
            VStack(alignment: .leading, spacing: 8) {
                if model.directoryStore.monitorChannelIDs.isEmpty {
                    Text("No monitor taps selected")
                        .font(.caption)
                        .foregroundStyle(palette.textSecondary)
                } else {
                    Text("Monitoring \(model.directoryStore.monitorChannelIDs.count) channel(s)")
                        .font(.caption)
                        .foregroundStyle(palette.textSecondary)
                }
                if let error = model.destinationError {
                    Text(error)
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(palette.fault)
                        .accessibilityLabel("Transmit error, \(error)")
                }
                if let hint = model.transmitRestoreHint {
                    Text(hint)
                        .font(.caption)
                        .foregroundStyle(palette.textSecondary)
                }
                if let status = model.workspaceStatusMessage {
                    Text(status)
                        .font(.caption)
                        .foregroundStyle(palette.textSecondary)
                }
            }
        }
    }

  @ViewBuilder
    private var speakerCard: some View {
        ArcAdaptiveCard(title: "On the air", subtitle: "Receive status") {
            if let speaker = model.activeSpeaker,
               let fixture = OperatorPresentation.speakerFixture(identity: speaker, localOperatorSubject: nil)
            {
                ArcSpeakerIdentity(speaker: fixture, activity: .receiving)
                    .accessibilityLabel(OperatorPresentation.speakerAccessibilityLabel(identity: speaker))
            } else {
                Text("No active speaker")
                    .font(.subheadline)
                    .foregroundStyle(palette.textSecondary)
            }
        }
    }

    private var channelsCard: some View {
        ArcAdaptiveCard(title: "Channels", subtitle: "Star = favorite · Ear = monitor · Row = TX destination") {
            VStack(spacing: 8) {
                ForEach(model.channelRows) { channel in
                    OperatorChannelRow(
                        channel: channel,
                        isMonitor: model.directoryStore.monitorChannelIDs.contains(channel.id),
                        isTransmitDestination: model.directoryStore.transmitChannelID == channel.id,
                        isFavorite: model.isFavoriteChannel(channel.id),
                        monitorVolume: Double(model.channelMonitorVolume(channel.id)),
                        monitorMuted: model.channelMonitorMuted(channel.id),
                        onSelectTransmit: {
                            Task { await model.selectTransmitDestination(channel.id) }
                        },
                        onToggleMonitor: {
                            Task { await model.toggleMonitor(channel.id) }
                        },
                        onToggleFavorite: { model.toggleFavoriteChannel(channel.id) },
                        onMonitorVolumeChange: { model.setChannelMonitorVolume(channel.id, volume: Float($0)) },
                        onMonitorMutedChange: { model.setChannelMonitorMuted(channel.id, muted: $0) }
                    )
                }
            }
        }
    }

    private var controlsRow: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 16) {
                ArcScanIndicator(state: model.scanState)
                OperatorVolumeControl(level: $model.listenVolume)
            }
            HStack(spacing: 8) {
                Button("Save workspace") {
                    Task { await model.saveLabWorkspace() }
                }
                .buttonStyle(.bordered)
                Button("Restore workspace") {
                    Task { await model.restoreLabWorkspace() }
                }
                .buttonStyle(.bordered)
            }
        }
    }

    private var pttBar: some View {
        ArcAdaptiveCard(title: "Push to talk", subtitle: "Mock hub grant only") {
            ArcPTTControl(
                phase: model.pttPhase,
                isInteractive: model.sessionMode == .connected && !model.destinationBlocked,
                onPress: { Task { await model.pttPressBegan() } },
                onRelease: { Task { await model.pttPressEnded() } }
            )
        }
        .padding()
        .background(palette.surface)
    }

    private var pttBarLandscape: some View {
        ArcPTTControl(
            phase: model.pttPhase,
            isInteractive: model.sessionMode == .connected && !model.destinationBlocked,
            onPress: { Task { await model.pttPressBegan() } },
            onRelease: { Task { await model.pttPressEnded() } }
        )
    }
}