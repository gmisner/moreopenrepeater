import Foundation
import Testing
@testable import ArcCommandSDK

/// Mirrors pre-atomic `replace` + `startReader` as two actor calls (regression probe).
private actor TwoStepSocketBox {
  private var generation: UInt64 = 0
  private var readerTask: Task<Void, Never>?
  private var attachedReaderGeneration: UInt64?

  func replaceOnly() -> UInt64 {
    readerTask?.cancel()
    readerTask = nil
    generation &+= 1
    attachedReaderGeneration = nil
    return generation
  }

  func startReaderOnly(for requestedGeneration: UInt64) {
    readerTask?.cancel()
    readerTask = Task {
      await self.readLoop(generation: requestedGeneration)
    }
  }

  @discardableResult
  func replaceAndStartReaderAtomic() -> UInt64 {
    readerTask?.cancel()
    readerTask = nil
    generation &+= 1
    let current = generation
    attachedReaderGeneration = nil
    readerTask = Task {
      await self.readLoop(generation: current)
    }
    return current
  }

  private func readLoop(generation: UInt64) async {
    attachedReaderGeneration = generation
    defer {
      if attachedReaderGeneration == generation {
        attachedReaderGeneration = nil
      }
    }
    while !Task.isCancelled {
      guard self.generation == generation else { return }
      try? await Task.sleep(for: .milliseconds(5))
    }
  }

  func readerAttachedToCurrentGeneration() -> Bool {
    attachedReaderGeneration == generation
  }

  func currentGeneration() -> UInt64 { generation }
}

@Test func twoStepReplaceStartOverlapLeavesNoReaderForCurrentGeneration() async {
  let box = TwoStepSocketBox()
  let first = await box.replaceOnly()
  let second = await box.replaceOnly()
  #expect(second == first + 1)
  await box.startReaderOnly(for: first)
  try? await Task.sleep(for: .milliseconds(15))
  #expect(await box.readerAttachedToCurrentGeneration() == false)
  #expect(await box.currentGeneration() == second)
}

@Test func atomicReplaceStartOverlapKeepsReaderForCurrentGeneration() async {
  let box = TwoStepSocketBox()
  _ = await box.replaceAndStartReaderAtomic()
  let second = await box.replaceAndStartReaderAtomic()
  try? await Task.sleep(for: .milliseconds(15))
  #expect(await box.readerAttachedToCurrentGeneration() == true)
  #expect(await box.currentGeneration() == second)
}

#if DEBUG
@Test func productionSocketBoxSplitCallsLoseCurrentGenerationReader() async {
  let session = URLSession(configuration: .ephemeral)
  defer { session.invalidateAndCancel() }
  let url = URL(string: "wss://127.0.0.1:9/no-connect")!
  let socket = SocketBox()
  let first = await socket.lab_splitReplaceOnly(task: session.webSocketTask(with: url))
  let second = await socket.lab_splitReplaceOnly(task: session.webSocketTask(with: url))
  #expect(second == first + 1)
  await socket.lab_splitStartReader(generation: first)
  try? await Task.sleep(for: .milliseconds(20))
  #expect(await socket.lab_readerAttachedToCurrentGeneration() == false)
}

#endif