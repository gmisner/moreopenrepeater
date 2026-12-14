import Foundation
import Observation

@Observable
@MainActor
public final class ArcSessionStateStore {
    public private(set) var snapshot: ArcSessionSnapshot

    public init(snapshot: ArcSessionSnapshot = ArcSessionSnapshot()) {
        self.snapshot = snapshot
    }

    public func apply(_ mutation: (inout ArcSessionSnapshot) -> Void) {
        var next = snapshot
        mutation(&next)
        snapshot = next
    }
}