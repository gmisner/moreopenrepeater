import Foundation
import Testing
@testable import ArcCommandSDK

@Test func arcCommandDatesParseWholeSecondAndFractionalEmittedAt() throws {
  let whole = ArcCommandDates.parse("2026-12-14T20:01:00Z")!
  let fractional = ArcCommandDates.parse("2026-12-14T20:01:00.050Z")!
  #expect(abs(fractional.timeIntervalSince(whole) - 0.05) < 0.001)

  let encodedWhole = try ArcCommandMessageCodec.jsonEncoder.encode(whole)
  let encodedFractional = try ArcCommandMessageCodec.jsonEncoder.encode(fractional)
  let decodedWhole = try ArcCommandMessageCodec.jsonDecoder.decode(Date.self, from: encodedWhole)
  let decodedFractional = try ArcCommandMessageCodec.jsonDecoder.decode(Date.self, from: encodedFractional)
  #expect(decodedWhole == whole)
  #expect(decodedFractional == fractional)
}