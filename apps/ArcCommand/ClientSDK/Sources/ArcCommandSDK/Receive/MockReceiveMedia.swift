import Foundation

public actor MockMediaReceiveTransport: ArcMediaReceiveTransport {
    private var connected = false
    private var fifo: [EncodedMediaFrame] = []

    public private(set) var lastBinding: ReceiveMediaSessionBinding?

    public init() {}

    public func connect(binding: ReceiveMediaSessionBinding) async throws {
        guard !binding.wssSessionBinding.isEmpty else {
            throw ReceiveAudioError.invalidSessionBinding
        }
        connected = true
        lastBinding = binding
    }

    public func disconnect() async {
        connected = false
        lastBinding = nil
        fifo.removeAll()
    }

    public func receiveEncodedFrame() async throws -> EncodedMediaFrame? {
        guard connected else { return nil }
        guard !fifo.isEmpty else { return nil }
        return fifo.removeFirst()
    }

    public func enqueue(_ frame: EncodedMediaFrame) {
        fifo.append(frame)
    }
}

public actor MockAudioOutputSink: AudioOutputSink {
    public private(set) var submitted: [PCMFrame] = []
    public private(set) var flushCount = 0
    public private(set) var resetCount = 0
    public var maxBufferedFrames: Int

    public init(maxBufferedFrames: Int = 128) {
        self.maxBufferedFrames = maxBufferedFrames
    }

    public func submit(_ frame: PCMFrame) async {
        if submitted.count >= maxBufferedFrames {
            submitted.removeFirst()
        }
        submitted.append(frame)
    }

    public func flush() async {
        flushCount += 1
    }

    public func reset() async {
        resetCount += 1
        submitted.removeAll()
    }
}