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
    guard let anchor = SecCertificateCreateWithData(nil, pinnedCAData as CFData) else {
      completionHandler(.cancelAuthenticationChallenge, nil)
      return
    }
    SecTrustSetAnchorCertificates(trust, [anchor] as CFArray)
    SecTrustSetAnchorCertificatesOnly(trust, true)
    var error: CFError?
    if SecTrustEvaluateWithError(trust, &error) {
      completionHandler(.useCredential, URLCredential(trust: trust))
    } else {
      completionHandler(.cancelAuthenticationChallenge, nil)
    }
  }
}