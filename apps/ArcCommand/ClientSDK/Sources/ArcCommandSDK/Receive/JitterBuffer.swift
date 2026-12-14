import Foundation

struct JitterBuffer: Sendable {
    var targetDelayMs: Int
    var maxFrames: Int
    private(set) var droppedOverflow = 0
    private var pending: [EncodedMediaFrame] = []
    private var playoutAnchorMonotonic: TimeInterval?
    private var playoutAnchorRtp: UInt32?

    init(targetDelayMs: Int, maxFrames: Int) {
        precondition(maxFrames > 0)
        self.targetDelayMs = targetDelayMs
        self.maxFrames = maxFrames
    }

    var count: Int { pending.count }

    mutating func insert(_ frame: EncodedMediaFrame) {
        if pending.count >= maxFrames {
            pending.removeFirst()
            droppedOverflow += 1
        }
        pending.append(frame)
        pending.sort { $0.sequence < $1.sequence }
    }

    mutating func framesReady(monotonicNow: TimeInterval) -> [EncodedMediaFrame] {
        guard !pending.isEmpty else { return [] }
        if playoutAnchorMonotonic == nil {
            playoutAnchorMonotonic = pending[0].receivedAtMonotonic
            playoutAnchorRtp = pending[0].rtpTimestamp
        }
        guard let anchorMono = playoutAnchorMonotonic, let anchorRtp = playoutAnchorRtp else {
            return []
        }

        let targetDelay = TimeInterval(targetDelayMs) / 1000
        var ready: [EncodedMediaFrame] = []
        while let head = pending.first {
            let rtpDelta = rtpDeltaTicks(from: anchorRtp, to: head.rtpTimestamp)
            let playoutAt = anchorMono + rtpDelta / Double(ReceiveMediaClock.opusRtpClockHz) + targetDelay
            if playoutAt > monotonicNow {
                break
            }
            pending.removeFirst()
            ready.append(head)
        }
        return ready
    }

    mutating func detectGap(after sequence: UInt32) -> UInt32? {
        guard let next = pending.first else { return nil }
        let expected = sequence &+ 1
        if next.sequence == expected { return nil }
        if next.sequence > expected { return expected }
        return nil
    }

    mutating func removeAll() {
        pending.removeAll()
        playoutAnchorMonotonic = nil
        playoutAnchorRtp = nil
    }

    private func rtpDeltaTicks(from: UInt32, to: UInt32) -> Double {
        Double(to &- from)
    }
}