import ArcCommandDesignSystem
import ArcCommandIPadDispatch
import ArcCommandOperatorShell
import ArcCommandSDK
import SwiftUI
import UIKit

struct LabHostRootView: View {
    private var isPad: Bool { UIDevice.current.userInterfaceIdiom == .pad }

    var body: some View {
        Group {
            if isPad {
                LabHostIPadRootView()
            } else {
                LabHostIPhoneRootView()
            }
        }
        .arcTheme(.dark)
        .safeAreaInset(edge: .top, spacing: 0) {
            LabMockHubBanner()
        }
    }
}

private struct LabHostIPhoneRootView: View {
    @State private var model = OperatorDashboardViewModel()
    @State private var hubPump: Task<Void, Never>?
    @State private var bootstrapError: String?
    @State private var showBootstrapError = false

    var body: some View {
        OperatorDashboardView(model: model)
            .task {
                await bootstrap()
            }
            .alert("Lab bootstrap failed", isPresented: $showBootstrapError) {
                Button("OK") { bootstrapError = nil }
            } message: {
                Text(bootstrapError ?? "")
            }
    }

    @MainActor
    private func bootstrap() async {
        do {
            let welcome = try LabHostWelcomeLoader.loadFromBundle()
            let session = LabHostMockHub.makeSession(welcome: welcome)
            let phoneModel = OperatorDashboardViewModel(
                sessionStore: session.sessionStore,
                directoryStore: session.directoryStore
            )
            phoneModel.showsLabBanner = false
            phoneModel.attachLabSession(session)
            hubPump?.cancel()
            hubPump = LabHostMockHub.startHubPump(
                hub: session.hub,
                coordinator: session.coordinator,
                monitorController: phoneModel.monitorController
            )
            model = phoneModel
            try await LabHostMockHub.connect(
                session: session,
                monitorController: phoneModel.monitorController
            )
        } catch {
            bootstrapError = error.localizedDescription
            showBootstrapError = true
        }
    }
}

private struct LabHostIPadRootView: View {
    @State private var model: ArcDispatchConsoleModel?
    @State private var ptt: ArcDispatchPTTInteractor?
    @State private var hubPump: Task<Void, Never>?
    @State private var bootstrapError: String?
    @State private var showBootstrapError = false

    var body: some View {
        Group {
            if let model, let ptt {
                ArcDispatchConsoleView(
                    model: model,
                    pttInteractor: ptt,
                    hubDisplayName: "Mock Hub (lab)",
                    showsFixtureBanner: false
                )
            } else {
                ProgressView("Connecting mock hub…")
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .task {
            await bootstrap()
        }
        .alert("Lab bootstrap failed", isPresented: $showBootstrapError) {
            Button("OK") { bootstrapError = nil }
        } message: {
            Text(bootstrapError ?? "")
        }
    }

    @MainActor
    private func bootstrap() async {
        do {
            let welcome = try LabHostWelcomeLoader.loadFromBundle()
            let session = LabHostMockHub.makeSession(welcome: welcome)
            let console = ArcDispatchConsoleModel(
                sessionStore: session.sessionStore,
                directoryStore: session.directoryStore
            )
            console.bindSessionCoordinator(session.coordinator)
            if let profileID = session.coordinator.configuration.profileID {
                let store: ArcWorkspaceStore
                if let fileStore = try? ArcWorkspaceStoreFactory.makeFileStoreInApplicationSupport() {
                    store = fileStore
                } else {
                    store = InMemoryArcWorkspaceStore()
                }
                console.workspaceController = ArcWorkspaceController(networkProfileID: profileID, store: store)
                try? console.workspaceController?.reloadFromDisk()
            }
            let interactor = ArcDispatchPTTInteractor(
                coordinator: session.coordinator,
                directoryStore: session.directoryStore,
                sessionStore: session.sessionStore
            )
            hubPump?.cancel()
            hubPump = LabHostMockHub.startHubPump(
                hub: session.hub,
                coordinator: session.coordinator,
                monitorController: console.monitorController
            )
            model = console
            ptt = interactor
            try await LabHostMockHub.connect(
                session: session,
                monitorController: console.monitorController
            )
            if let welcome = session.sessionStore.snapshot.welcome {
                console.applyHubMonitorCapabilities(welcome.capabilities)
            }
        } catch {
            bootstrapError = error.localizedDescription
            showBootstrapError = true
        }
    }
}