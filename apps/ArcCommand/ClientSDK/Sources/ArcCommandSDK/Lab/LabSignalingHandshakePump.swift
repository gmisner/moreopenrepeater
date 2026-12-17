import Foundation

/// Deterministic mock-hub ↔ coordinator stepping (no wall-clock sleeps or blocking `receive()`).
@MainActor
public enum LabSignalingHandshakePump {
    public static let defaultMaxSteps = 4096

    public static func step(hub: MockArcCommandHub, coordinator: ArcSessionCoordinator, now: Date) async throws {
        while (try? await hub.runOnceIfPending(now: now)) == true {}
        try await coordinator.drainAvailableInbound()
    }

    /// Hub outbound only — use while `connect()` / `reconnect()` is driving client ingress.
    public static func stepHubOnly(hub: MockArcCommandHub, now: Date) async throws {
        while (try? await hub.runOnceIfPending(now: now)) == true {}
    }

  /// `true` when connect/reconnect handshake finished for the current `client.hello`.
    public static func handshakeComplete(
        coordinator: ArcSessionCoordinator,
        store: ArcSessionStateStore,
        directoryStore: ArcDirectoryStore,
        channelID: String = "site_27175.main"
    ) async -> Bool {
        await coordinator.labHasCompletedWelcomeHandshake()
            && store.snapshot.phase == .active
            && directoryStore.channels[channelID] != nil
    }

    public static func connectSession(
        hub: MockArcCommandHub,
        coordinator: ArcSessionCoordinator,
        store: ArcSessionStateStore,
        directoryStore: ArcDirectoryStore,
        now: Date,
        maxSteps: Int = defaultMaxSteps,
        channelID: String = "site_27175.main"
    ) async throws {
        hub.labLeaseRenewalConfirming = coordinator
        async let connectFinished: Void = coordinator.connect()
        for _ in 0..<maxSteps {
            if await handshakeComplete(
                coordinator: coordinator,
                store: store,
                directoryStore: directoryStore,
                channelID: channelID
            ) {
                break
            }
            try await stepHubOnly(hub: hub, now: now)
            await Task.yield()
        }
        try await connectFinished
        for _ in 0..<maxSteps {
            if await handshakeComplete(
                coordinator: coordinator,
                store: store,
                directoryStore: directoryStore,
                channelID: channelID
            ) {
                break
            }
            try await step(hub: hub, coordinator: coordinator, now: now)
            await Task.yield()
        }
        guard await handshakeComplete(
            coordinator: coordinator,
            store: store,
            directoryStore: directoryStore,
            channelID: channelID
        ) else {
            throw ArcSessionError.transportTimeout
        }
    }

    public static func reconnectSession(
        hub: MockArcCommandHub,
        coordinator: ArcSessionCoordinator,
        store: ArcSessionStateStore,
        directoryStore: ArcDirectoryStore,
        sessionAffinityHint: String?,
        now: Date,
        maxSteps: Int = defaultMaxSteps,
        channelID: String = "site_27175.main"
    ) async throws {
        async let reconnectFinished: Void = coordinator.reconnect(sessionAffinityHint: sessionAffinityHint)
        var sawDisconnected = store.snapshot.phase == .disconnected
        for _ in 0..<maxSteps {
            if store.snapshot.phase == .disconnected {
                sawDisconnected = true
            }
            if sawDisconnected,
               await handshakeComplete(
                   coordinator: coordinator,
                   store: store,
                   directoryStore: directoryStore,
                   channelID: channelID
               )
            {
                break
            }
            try await stepHubOnly(hub: hub, now: now)
            await Task.yield()
        }
        try await reconnectFinished
        for _ in 0..<maxSteps {
            if await handshakeComplete(
                coordinator: coordinator,
                store: store,
                directoryStore: directoryStore,
                channelID: channelID
            ) {
                break
            }
            try await step(hub: hub, coordinator: coordinator, now: now)
            await Task.yield()
        }
        guard await handshakeComplete(
            coordinator: coordinator,
            store: store,
            directoryStore: directoryStore,
            channelID: channelID
        ) else {
            throw ArcSessionError.transportTimeout
        }
    }

    public static func pumpUntil(
        hub: MockArcCommandHub,
        coordinator: ArcSessionCoordinator,
        now: Date,
        maxSteps: Int = 512,
        _ predicate: @escaping @MainActor () -> Bool
    ) async throws {
        for _ in 0..<maxSteps {
            if predicate() { return }
            try await step(hub: hub, coordinator: coordinator, now: now)
            await Task.yield()
        }
        throw ArcSessionError.transportTimeout
    }
}