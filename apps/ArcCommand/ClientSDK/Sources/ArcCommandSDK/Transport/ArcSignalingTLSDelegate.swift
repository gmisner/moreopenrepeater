import Foundation
import Security

/// URLSession delegate that pins Hub TLS to configured lab CA material (WSS).
final class ArcSignalingTLSDelegate: NSObject, URLSessionDelegate, @unchecked Sendable {
  let pinnedCAData: Data?

  init(pinnedCAData: Data?) {
    self.pinnedCAData = pinnedCAData
  }

  func urlSession(
    _ session: URLSession,
    didReceive challenge: URLAuthenticationChallenge,
    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void
  ) {
    _ = session
    guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust,
          let trust = challenge.protectionSpace.serverTrust
    else {
      completionHandler(.performDefaultHandling, nil)
      return
    }
    guard let pinnedCAData else {
      completionHandler(.performDefaultHandling, nil)
      return
    }
    guard let der = Self.derCertificateBytes(from: pinnedCAData),
          let pinnedCert = SecCertificateCreateWithData(nil, der as CFData)
    else {
      completionHandler(.cancelAuthenticationChallenge, nil)
      return
    }
    guard let wireLeaf = Self.wireLeafCertificate(from: trust) else {
      completionHandler(.cancelAuthenticationChallenge, nil)
      return
    }
    let observed = SecCertificateCopyData(wireLeaf) as Data
    let expected = SecCertificateCopyData(pinnedCert) as Data
    guard observed == expected else {
      completionHandler(.cancelAuthenticationChallenge, nil)
      return
    }
    let host = challenge.protectionSpace.host as CFString
    let policy = SecPolicyCreateSSL(true, host)
    SecTrustSetPolicies(trust, policy)
    SecTrustSetAnchorCertificates(trust, [pinnedCert] as CFArray)
    SecTrustSetAnchorCertificatesOnly(trust, true)
    var evaluateError: CFError?
    guard SecTrustEvaluateWithError(trust, &evaluateError) else {
      completionHandler(.cancelAuthenticationChallenge, nil)
      return
    }
    completionHandler(.useCredential, URLCredential(trust: trust))
  }

  private static func wireLeafCertificate(from trust: SecTrust) -> SecCertificate? {
    if let chain = SecTrustCopyCertificateChain(trust) as? [SecCertificate], let leaf = chain.first {
      return leaf
    }
    if SecTrustGetCertificateCount(trust) > 0 {
      return SecTrustGetCertificateAtIndex(trust, 0)
    }
    return nil
  }

  /// Accepts PEM-wrapped or raw DER certificate material for lab pinning.
  static func derCertificateBytes(from data: Data) -> Data? {
    guard let text = String(data: data, encoding: .utf8),
          text.contains("BEGIN CERTIFICATE")
    else {
      return data
    }
    let payload = text
      .split(whereSeparator: \.isNewline)
      .filter { !$0.hasPrefix("-----") }
      .joined()
    return Data(base64Encoded: payload)
  }
}