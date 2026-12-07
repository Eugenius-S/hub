import CryptoKit
import Foundation

/// The little DER the app needs: a PKCS#10 request for the device's P-256 key (§3.3) and the SubjectPublicKeyInfo of
/// the hub's certificate for its pin (§3.2). One fixed shape each, so a small writer and reader, not a library.
public enum Der {
    static let ecdsaSha256: [UInt8] = [0x06, 0x08, 0x2a, 0x86, 0x48, 0xce, 0x3d, 0x04, 0x03, 0x02]
    static let cn: [UInt8] = [0x06, 0x03, 0x55, 0x04, 0x03]
    /// SEQUENCE { SEQUENCE { id-ecPublicKey, prime256v1 }, BIT STRING ( 0x00 || 04 X Y ) } up to the point itself
    public static let p256SpkiPrefix: [UInt8] = [
        0x30, 0x59, 0x30, 0x13, 0x06, 0x07, 0x2a, 0x86, 0x48, 0xce, 0x3d, 0x02, 0x01, 0x06, 0x08, 0x2a, 0x86, 0x48, 0xce,
        0x3d, 0x03, 0x01, 0x07, 0x03, 0x42, 0x00,
    ]

    public static func tlv(_ tag: UInt8, _ content: [UInt8]) -> [UInt8] {
        let n = content.count
        var out: [UInt8] = [tag]
        if n < 0x80 {
            out.append(UInt8(n))
        } else if n < 0x100 {
            out += [0x81, UInt8(n)]
        } else {
            precondition(n < 0x10000, "too long")
            out += [0x82, UInt8(n >> 8), UInt8(n & 0xff)]
        }
        return out + content
    }

    static func seq(_ parts: [UInt8]...) -> [UInt8] { tlv(0x30, parts.flatMap { $0 }) }

    /// Name: SET { SEQ { CN, UTF8String } }
    public static func subject(_ name: String) -> [UInt8] {
        seq(tlv(0x31, seq(cn, tlv(0x0c, Array(name.utf8)))))
    }

    /// The SubjectPublicKeyInfo of a P-256 key given as its X9.63 point (04 || X || Y, 65 bytes).
    public static func p256Spki(point: [UInt8]) -> [UInt8] { p256SpkiPrefix + point }

    /// The request: version 0, subject CN=<name>, the key, no attributes, signed ECDSA-SHA256 by the key itself (sign
    /// gets the bytes of the CertificationRequestInfo and returns a DER ECDSA signature — inside the Secure Enclave).
    public static func csr(spki: [UInt8], name: String, sign: ([UInt8]) throws -> [UInt8]) rethrows -> [UInt8] {
        let info = seq(tlv(0x02, [0]), subject(name), spki, tlv(0xa0, []))
        let sig = try sign(info)
        return seq(info, seq(ecdsaSha256), tlv(0x03, [0] + sig))
    }

    public static func pem(_ der: [UInt8], label: String = "CERTIFICATE REQUEST") -> String {
        let b = Data(der).base64EncodedString(options: [.lineLength64Characters, .endLineWithLineFeed])
        return "-----BEGIN \(label)-----\n\(b)\n-----END \(label)-----\n"
    }

    // ---- reading

    struct Item {
        let tag: UInt8
        let start: Int      // of the whole TLV
        let content: Range<Int>
        var end: Int { content.upperBound }
    }

    static func item(_ b: [UInt8], at i: Int) -> Item? {
        guard i + 2 <= b.count else { return nil }
        let tag = b[i]
        var len = Int(b[i + 1])
        var at = i + 2
        if len & 0x80 != 0 {
            let k = len & 0x7f
            guard k >= 1, k <= 3, at + k <= b.count else { return nil }
            len = 0
            for j in 0..<k { len = len << 8 | Int(b[at + j]) }
            at += k
        }
        guard at + len <= b.count else { return nil }
        return Item(tag: tag, start: i, content: at..<at + len)
    }

    static func children(_ b: [UInt8], _ of: Item) -> [Item]? {
        var out: [Item] = []
        var i = of.content.lowerBound
        while i < of.content.upperBound {
            guard let it = item(b, at: i), it.end <= of.content.upperBound else { return nil }
            out.append(it)
            i = it.end
        }
        return out
    }

    /// The DER of the certificate's SubjectPublicKeyInfo: Certificate → tbsCertificate → the 7th field (6th without the
    /// optional [0] version), whatever the key type.
    public static func spki(ofCertificate cert: [UInt8]) -> [UInt8]? {
        guard let c = item(cert, at: 0), c.tag == 0x30, let parts = children(cert, c), let tbs = parts.first,
              tbs.tag == 0x30, var fields = children(cert, tbs) else { return nil }
        if fields.first?.tag == 0xa0 { fields.removeFirst() }
        guard fields.count >= 6, fields[5].tag == 0x30 else { return nil }
        return Array(cert[fields[5].start..<fields[5].end])
    }

    /// base64url (no padding) of SHA-256 over the SPKI — the `k` of the hub's QR (§3.2).
    public static func pin(spki: [UInt8]) -> String {
        base64url(Data(SHA256.hash(data: spki)))
    }

    public static func base64url(_ d: Data) -> String {
        d.base64EncodedString().replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    public static func fromBase64url(_ s: String) -> Data? {
        var t = s.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        guard t.range(of: #"^[A-Za-z0-9+/]*$"#, options: .regularExpression) != nil else { return nil }
        while t.count % 4 != 0 { t += "=" }
        return Data(base64Encoded: t)
    }

    /// Byte-for-byte, without stopping at the first difference.
    public static func same(_ a: String, _ b: String) -> Bool { ProxyRules.equal(Array(a.utf8), Array(b.utf8)) }
}
