import ArcCommandWatchCompanion
import SwiftUI

/// Read-only watch glance surface for lab / device validation (#539). No PTT controls.
public struct ArcWatchCompanionRootView: View {
  @Bindable public var model: ArcWatchCompanionViewModel

  public init(model: ArcWatchCompanionViewModel) {
    self.model = model
  }

  public var body: some View {
    List {
      Section("Phone link") {
        Text(model.phoneSyncLabel)
          .foregroundStyle(model.phoneSyncIsWarning ? .orange : .primary)
        if let age = model.snapshotAgeLabel {
          Text(age)
            .font(.caption2)
            .foregroundStyle(.secondary)
        }
      }
      Section("Hub") {
        Text(model.hubLinkLabel)
        if let hubID = model.presentation.snapshot?.hubID {
          Text(hubID)
            .font(.caption2)
            .foregroundStyle(.secondary)
        }
      }
      if model.presentation.showsSensitiveFields {
        Section("TX destination") {
          Text(model.txDestinationLabel)
        }
        Section("Monitor") {
          Text(model.monitorFocusLabel)
        }
        if !model.historyLines.isEmpty {
          Section("History") {
            ForEach(model.historyLines, id: \.self) { line in
              Text(line)
                .font(.caption2)
            }
          }
        }
      }
    }
    .navigationTitle("ARC")
  }
}

@Observable
public final class ArcWatchCompanionViewModel {
  public var presentation: ArcWatchCompanionPresentation
  public var preferences: ArcWatchCompanionPreferences

  public init(
    presentation: ArcWatchCompanionPresentation = ArcWatchCompanionPresentation(
      hubLink: .cleared,
      phoneSync: .awaitingFirstContext,
      snapshot: nil,
      showsSensitiveFields: false
    ),
    preferences: ArcWatchCompanionPreferences = .labDefault
  ) {
    self.presentation = presentation
    self.preferences = preferences
  }

  public var phoneSyncLabel: String {
    switch presentation.phoneSync {
    case .awaitingFirstContext: return "Waiting for iPhone"
    case .live: return "Synced via iPhone"
    case .iphoneDisconnected: return "iPhone disconnected"
    case .staleSync: return "Stale sync"
    }
  }

  public var phoneSyncIsWarning: Bool {
    switch presentation.phoneSync {
    case .iphoneDisconnected, .staleSync: return true
    default: return false
    }
  }

  public var hubLinkLabel: String {
    switch presentation.hubLink {
    case .cleared: return "Signed out"
    case .hubOffline: return "Hub offline"
    case .hubActive: return "Hub active"
    }
  }

  public var snapshotAgeLabel: String? {
    guard let snapshot = presentation.snapshot else { return nil }
    let seconds = Int(max(0, Date().timeIntervalSince(snapshot.snapshotEmittedAt)))
    return "Snapshot age \(seconds)s"
  }

  public var txDestinationLabel: String {
    presentation.complicationPrimaryLabel ?? "—"
  }

  public var monitorFocusLabel: String {
    presentation.complicationSecondaryLabel ?? "—"
  }

  public var historyLines: [String] {
    guard let tail = presentation.snapshot?.historyTail else { return [] }
    return tail.map { "\($0.direction) \($0.channelLabel ?? $0.channelID)" }
  }

  public func apply(context: [String: Any], receivedAt: Date, now: Date = Date()) {
    let receiver = ArcWatchConnectivityReceiver()
    receiver.applyApplicationContext(context, receivedAt: receivedAt)
    presentation = receiver.presentation(now: now, preferences: preferences)
  }
}