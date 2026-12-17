import Foundation
import CryptoKit
import LocalAuthentication
import Security

// No software-key fallback. dataRepresentation is a device-sealed blob, not the private key.
enum ApprovalError: Error { case unsupported, invalidRequest }
func approvalOrigin(_ base: String) -> Bool {
    guard let url = URLComponents(string: base), let host = url.host?.lowercased(),
          !host.isEmpty, url.user == nil, url.password == nil, url.query == nil,
          url.fragment == nil, url.path.isEmpty || url.path == "/" else { return false }
    if url.scheme == "https" { return true }
    guard url.scheme == "http" else { return false }
    if ["localhost", "::1", "[::1]"].contains(host) { return true }
    let parts = host.split(separator: ".", omittingEmptySubsequences: false)
    let octets = parts.compactMap { UInt8($0) }
    guard parts.count == 4, octets.count == 4 else { return false }
    let a = octets[0], b = octets[1]
    return a == 10 || a == 127 || (a == 172 && (16...31).contains(b)) || (a == 192 && b == 168)
}

let ctx = LAContext()
defer { ctx.invalidate() }
do {
    let argv = CommandLine.arguments
    guard argv.count == 4, approvalOrigin(argv[3]), SecureEnclave.isAvailable,
          ctx.canEvaluatePolicy(.deviceOwnerAuthentication, error: nil) else {
        throw ApprovalError.unsupported
    }
    let operation = argv[1]
    let file = URL(fileURLWithPath: argv[2])
    let base = argv[3]
    if operation == "public" {
        let key: SecureEnclave.P256.Signing.PrivateKey
        if FileManager.default.fileExists(atPath: file.path) {
            key = try SecureEnclave.P256.Signing.PrivateKey(dataRepresentation: Data(contentsOf: file),
                                                           authenticationContext: ctx)
        } else {
            guard let control = SecAccessControlCreateWithFlags(nil, kSecAttrAccessibleWhenUnlockedThisDeviceOnly,
                             [.privateKeyUsage, .userPresence], nil) else {
                throw ApprovalError.unsupported
            }
            key = try SecureEnclave.P256.Signing.PrivateKey(accessControl: control, authenticationContext: ctx)
            try key.dataRepresentation.write(to: file, options: [.withoutOverwriting])
            try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file.path)
        }
        print(key.publicKey.x963Representation.map { String(format: "%02x", $0) }.joined())
    } else if operation == "sign" {
        let message = FileHandle.standardInput.readDataToEndOfFile()
        guard message.count <= 16_384,
              let value = try JSONSerialization.jsonObject(with: message) as? [String: Any],
              value["site"] as? String == base,
              value["purpose"] as? String == "DevFlow native approval v1",
              let summary = value["summary"] as? String, !summary.isEmpty, summary.count <= 220,
              let nonce = value["nonce"] as? String, nonce.count == 64 else {
            throw ApprovalError.invalidRequest
        }
        // The purpose shown by macOS is from the exact bytes being signed, not tool arguments.
        ctx.localizedReason = "DevFlow · " + base + " · " + summary
        let key = try SecureEnclave.P256.Signing.PrivateKey(dataRepresentation: Data(contentsOf: file),
                                                           authenticationContext: ctx)
        let signature = try key.signature(for: message)
        print(signature.derRepresentation.map { String(format: "%02x", $0) }.joined())
    } else {
        throw ApprovalError.invalidRequest
    }
} catch {
    // Never log the key, dialog content, paired identity or individual OS error.
    exit(1)
}
