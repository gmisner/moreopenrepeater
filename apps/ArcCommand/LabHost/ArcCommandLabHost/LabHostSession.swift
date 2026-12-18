import ArcCommandIPadDispatch
import ArcCommandOperatorShell
import ArcCommandSDK
import Foundation

enum LabHostWelcomeLoader {
    static func loadFromBundle() throws -> HubWelcome {
        guard let url = Bundle.main.url(forResource: "arc_command_hub_welcome", withExtension: "json") else {
            throw LabHostError.missingWelcomeFixture
        }
        let data = try Data(contentsOf: url)
        guard case .hubWelcome(let welcome) = try ArcCommandMessageCodec.parse(data: data) else {
            throw LabHostError.invalidWelcomeFixture
        }
        return welcome
    }
}

enum LabHostError: LocalizedError {
    case missingWelcomeFixture
    case invalidWelcomeFixture

    var errorDescription: String? {
        switch self {
        case .missingWelcomeFixture:
            return "Lab welcome fixture is missing from the app bundle."
        case .invalidWelcomeFixture:
            return "Lab welcome fixture could not be parsed."
        }
    }
}

/// Mock Hub pump + connect helpers shared by iPhone and iPad lab shells.
@MainActor
enum LabHostMockHub {
    static func makeSession(welcome: HubWelcome) -> OperatorLabEnvironment.Session {
        OperatorLabEnvironment.makeConnectedSession(welcomeTemplate: welcome)
    }

    static func startHubPump(
        hub: MockArcCommandHub,
        coordinator: ArcSessionCoordinator,
        monitorController: ArcMonitorController?
    ) -> Task<Void, Never> {
        Task {
            while !Task.isCancelled {
                while (try? await hub.runOnceIfPending(now: Date())) == true {}
                do {
                    try await coordinator.drainAvailableInbound()
                } catch ArcSignalingTransportError.readerStopped {
                    // Coordinator fail-safes TX on current-generation reader stop.
                    break
                } catch {
                    // Transient signaling read errors; keep pumping until cancelled.
                }
                if let monitorController, monitorController.scanStateLabel == "scanning" {
                    await monitorController.tickScan()
                }
                try? await Task.sleep(for: .milliseconds(5))
            }
        }
    }

    static func connect(
        session: OperatorLabEnvironment.Session,
        monitorController: ArcMonitorController?
    ) async throws {
        let coordinator = session.coordinator
        let hub = session.hub
        let sessionStore = session.sessionStore
        let directoryStore = session.directoryStore
        let instant = Date()

        try await OperatorLabEnvironment.connectMockHub(session: session, now: instant)
        if let welcome = sessionStore.snapshot.welcome {
            monitorController?.applyHubCapabilities(welcome.capabilities)
        }
        if directoryStore.channels.isEmpty {
            try? await coordinator.subscribeDirectory()
            try await OperatorLabEnvironment.pumpHub(
                hub,
                coordinator: coordinator,
                until: { !directoryStore.channels.isEmpty },
                now: instant
            )
        }
        if directoryStore.transmitChannelID == nil,
           let first = directoryStore.channels.values.sorted(by: { $0.channelID < $1.channelID }).first?.channelID
        {
            _ = await coordinator.setTransmitDestination(first)
        }
    }
}