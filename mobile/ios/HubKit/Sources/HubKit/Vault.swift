import Foundation
import Security

/// What the app keeps of a paired hub, all in the Keychain and only on this device (no backup, no other phone, §7):
/// the device's key (in the Secure Enclave where the phone has one) and the hub's certificate for it, the push key,
/// the device id, the channel (s, pin) and the hub's cookie jar. The push key, id and channel sit in the app group's
/// access group too, so the notification extension can open a push without the app.
public enum Vault {
    /// The keychain group shared with the notification extension (from the entitlements; empty in an unsigned build).
    public static var group: String? {
        Bundle.main.object(forInfoDictionaryKey: "HubKeychainGroup") as? String
    }

    public static func service(_ route: String) -> String { "hub.\(route)" }
    public static func tag(_ route: String) -> Data { Data("hub.device.\(route)".utf8) }

    // ---- small secrets: generic password items

    public static func base(_ route: String, _ name: String) -> [String: Any] {
        var q: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                kSecAttrService as String: service(route), kSecAttrAccount as String: name,
                                kSecUseDataProtectionKeychain as String: true]
        if let g = group, !g.isEmpty { q[kSecAttrAccessGroup as String] = g }
        return q
    }

    public static func put(_ route: String, _ name: String, _ value: Data) {
        let q = base(route, name)
        SecItemDelete(q as CFDictionary)
        var a = q
        a[kSecValueData as String] = value
        a[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        let rc = SecItemAdd(a as CFDictionary, nil)
        if rc != errSecSuccess { NSLog("HubVault put \(name): \(rc)") }
    }

    public static func get(_ route: String, _ name: String) -> Data? {
        var q = base(route, name)
        q[kSecReturnData as String] = true
        q[kSecMatchLimit as String] = kSecMatchLimitOne
        var out: CFTypeRef?
        return SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess ? out as? Data : nil
    }

    /// Every paired hub's route, as the Keychain lists them (the extension walks them to open a push).
    public static func routes() -> [String] {
        var q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrAccount as String: "device",
                                kSecReturnAttributes as String: true, kSecMatchLimit as String: kSecMatchLimitAll,
                                kSecUseDataProtectionKeychain as String: true]
        if let g = group, !g.isEmpty { q[kSecAttrAccessGroup as String] = g }
        var out: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let items = out as? [[String: Any]] else {
            return []
        }
        return items.compactMap { ($0[kSecAttrService as String] as? String)?.replacingOccurrences(of: "hub.", with: "") }
            .filter { LinkPolicy.matches($0, "^[a-z2-7]{26}$") }
    }

    // ---- the device key and its certificate

    /// A new P-256 signing key for this hub: in the Secure Enclave when there is one (never leaves it), else (the
    /// simulator) an ordinary Keychain key of this device only. Either way it is not extractable by the app.
    public static func makeDeviceKey(_ route: String) throws -> SecKey {
        forgetDeviceKey(route)
        func attrs(_ enclave: Bool) -> [String: Any] {
            var flags: SecAccessControlCreateFlags = []
            if enclave { flags.insert(.privateKeyUsage) }
            let access = SecAccessControlCreateWithFlags(nil, kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly, flags, nil)!
            var a: [String: Any] = [kSecAttrKeyType as String: kSecAttrKeyTypeECSECPrimeRandom,
                                    kSecAttrKeySizeInBits as String: 256,
                                    kSecPrivateKeyAttrs as String: [kSecAttrIsPermanent as String: true,
                                                                    kSecAttrApplicationTag as String: tag(route),
                                                                    kSecAttrAccessControl as String: access],
                                    kSecUseDataProtectionKeychain as String: true]
            if enclave { a[kSecAttrTokenID as String] = kSecAttrTokenIDSecureEnclave }
            return a
        }
        var err: Unmanaged<CFError>?
        #if !targetEnvironment(simulator)
        if let k = SecKeyCreateRandomKey(attrs(true) as CFDictionary, &err) { return k }
        #endif
        guard let k = SecKeyCreateRandomKey(attrs(false) as CFDictionary, &err) else {
            throw err!.takeRetainedValue() as Error
        }
        return k
    }

    public static func deviceKey(_ route: String) -> SecKey? {
        let q: [String: Any] = [kSecClass as String: kSecClassKey, kSecAttrApplicationTag as String: tag(route),
                                kSecAttrKeyType as String: kSecAttrKeyTypeECSECPrimeRandom,
                                kSecReturnRef as String: true, kSecUseDataProtectionKeychain as String: true]
        var out: CFTypeRef?
        return SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess ? (out as! SecKey) : nil
    }

    /// The hub's certificate for the device key, next to it: the Keychain then gives the identity for mutual TLS.
    public static func keepCertificate(_ route: String, _ cert: SecCertificate) throws {
        let label = "hub.cert.\(route)"
        SecItemDelete([kSecClass as String: kSecClassCertificate, kSecAttrLabel as String: label,
                       kSecUseDataProtectionKeychain as String: true] as CFDictionary)
        let rc = SecItemAdd([kSecClass as String: kSecClassCertificate, kSecValueRef as String: cert,
                             kSecAttrLabel as String: label,
                             kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
                             kSecUseDataProtectionKeychain as String: true] as CFDictionary, nil)
        if rc != errSecSuccess { throw NSError(domain: NSOSStatusErrorDomain, code: Int(rc)) }
    }

    public static func identity(_ route: String) -> SecIdentity? {
        guard let key = deviceKey(route), let pub = SecKeyCopyPublicKey(key),
              let attrs = SecKeyCopyAttributes(pub) as? [String: Any],
              let label = attrs[kSecAttrApplicationLabel as String] as? Data else { return nil }
        let q: [String: Any] = [kSecClass as String: kSecClassIdentity, kSecAttrApplicationLabel as String: label,
                                kSecReturnRef as String: true, kSecUseDataProtectionKeychain as String: true]
        var out: CFTypeRef?
        return SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess ? (out as! SecIdentity) : nil
    }

    public static func forgetDeviceKey(_ route: String) {
        SecItemDelete([kSecClass as String: kSecClassKey, kSecAttrApplicationTag as String: tag(route),
                       kSecUseDataProtectionKeychain as String: true] as CFDictionary)
        SecItemDelete([kSecClass as String: kSecClassCertificate, kSecAttrLabel as String: "hub.cert.\(route)",
                       kSecUseDataProtectionKeychain as String: true] as CFDictionary)
    }

    /// Forget a hub here: its keys, certificate, push key, id, channel and cookies.
    public static func forget(_ route: String) {
        forgetDeviceKey(route)
        var q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service(route),
                                kSecUseDataProtectionKeychain as String: true]
        if let g = group, !g.isEmpty { q[kSecAttrAccessGroup as String] = g }
        SecItemDelete(q as CFDictionary)
    }

    /// The channel of a paired hub as pairing wrote it.
    public static func channel(_ route: String, dialPort: Int? = nil) -> Channel? {
        guard let d = get(route, "channel"), let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
              let s = j["s"] as? String, let k = j["k"] as? String else { return nil }
        return try? Channel(route: route, s: s, pin: k, dialPort: dialPort ?? (j["dial"] as? Int))
    }
}
