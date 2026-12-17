import CryptoKit
import Foundation

/// What a hub's page asks the phone to keep for it (spec d3626933 §2.3): its drafts, the chat it had open, where it was
/// reading, its last feeds — by name, as bytes the page alone understands. One folder per hub, out of the backup; each
/// value a file of its own, sealed with the hub's key (AES-256-GCM, the value's name bound into the seal: a file put
/// under another name does not open), protected by iOS until the first unlock, and on the disk before put() returns (a
/// temporary file, fsync, a rename, fsync of the folder). Forgetting the hub drops the key first — what is left on the
/// disk opens no more — then the folder. The same as Android's DataStore.
public final class DataStore {
    public enum Failure: Error, Equatable { case badName, tooBig, full, disk }

    /// A value's name: what the page may name, nothing that walks out of the folder.
    public static func valid(_ name: String) -> Bool {
        name.range(of: #"^[a-z0-9][a-z0-9._-]{0,79}$"#, options: .regularExpression) != nil
    }
    public static let valueMax = 4 * 1024 * 1024
    public static let totalMax = 32 * 1024 * 1024
    static let ext = ".v"
    static let version: UInt8 = 1
    /// A kept file is its value and this: the version byte, the nonce, the seal's tag.
    public static let overhead = 1 + 12 + 16

    let dir: URL
    private let key: SymmetricKey
    private let lock = NSLock()

    public init(dir: URL, key: SymmetricKey) {
        self.dir = dir
        self.key = key
    }

    /// The values of these names that are kept; a pattern "<prefix>.*" names every kept value under that prefix.
    public func get(_ names: [String]) -> [(String, Data)] {
        lock.lock()
        defer { lock.unlock() }
        let kept = self.kept()
        var out: [(String, Data)] = []
        var seen = Set<String>()
        for n in names {
            let all = n.hasSuffix(".*") ? kept.filter { $0.hasPrefix(String(n.dropLast())) } : kept.filter { $0 == n }
            for k in all where !seen.contains(k) {
                if let v = open(k) { out.append((k, v)); seen.insert(k) }
            }
        }
        return out
    }

    // the order of the latest change of each name (the page numbers its writes): two writes of a name on their way at
    // once — on the page's way out the newer one does not wait for the older — may come in either order; the older one
    // coming last changes nothing. In memory: a new window is a new page, its numbers (by its clock) are higher
    private var orders: [String: Int64] = [:]

    private func late(_ name: String, _ order: Int64) -> Bool { order > 0 && order < (orders[name] ?? 0) }

    /// Kept, on the disk, before it returns; the earlier value of the name goes. `order` — the change's number from the
    /// page (0: none): one older than the name's latest change is let go, as done.
    public func put(_ name: String, _ value: Data, order: Int64 = 0) throws {
        lock.lock()
        defer { lock.unlock() }
        guard Self.valid(name) else { throw Failure.badName }
        guard value.count <= Self.valueMax else { throw Failure.tooBig }
        guard !wiped else { throw Failure.full }   // wiped (a sign-out): nothing is kept again in this window
        if late(name, order) { return }
        let others = kept().filter { $0 != name }.reduce(0) { $0 + max(0, size(file($1)) - Self.overhead) }
        guard others + value.count <= Self.totalMax else { throw Failure.full }
        do {
            try prepare()
            try write(file(name), seal(name, value))
        } catch let f as Failure {
            throw f
        } catch {
            throw Failure.disk
        }
        if order > 0 { orders[name] = order }
    }

    public func delete(_ name: String, order: Int64 = 0) throws {
        lock.lock()
        defer { lock.unlock() }
        guard Self.valid(name) else { throw Failure.badName }
        if wiped || late(name, order) { return }
        do {
            try FileManager.default.removeItem(at: file(name))
            syncDir()
        } catch {
            if FileManager.default.fileExists(atPath: file(name).path) { throw Failure.disk }   // still there: say so
        }
        if order > 0 { orders[name] = order }
    }

    /// The hub's stream as last kept (spec d3626933 §2.2): its own folder beside the values, the same key — a wipe or a
    /// forgetting takes it with them.
    public func frames() -> FrameStore { FrameStore(dir: dir.appendingPathComponent("stream"), key: key) }

    /// Every value of the hub (its key is the caller's to drop first). The store takes nothing more until reopen() (the
    /// next sign-in): a write the signed-out page still sends on its way out (its pagehide flush, the outbox's pass) does
    /// not make the folder again under the same key, to come back after the next sign-in.
    public func wipe() {
        lock.lock()
        defer { lock.unlock() }
        wiped = true
        try? FileManager.default.removeItem(at: dir)
    }
    private var wiped = false

    /// Signed in again in the same window: the store takes values again, in a folder anew.
    public func reopen() {
        lock.lock()
        defer { lock.unlock() }
        wiped = false
    }

    private func kept() -> [String] {
        let names = (try? FileManager.default.contentsOfDirectory(atPath: dir.path)) ?? []
        return names.filter { $0.hasSuffix(Self.ext) }.map { String($0.dropLast(Self.ext.count)) }.filter(Self.valid).sorted()
    }

    private func file(_ name: String) -> URL { dir.appendingPathComponent(name + Self.ext) }

    private func size(_ u: URL) -> Int {
        ((try? FileManager.default.attributesOfItem(atPath: u.path))?[.size] as? NSNumber)?.intValue ?? 0
    }

    /// The value, or nil for one that does not open (another key, another name, a broken file).
    private func open(_ name: String) -> Data? {
        guard let b = try? Data(contentsOf: file(name)), b.count >= Self.overhead, b.first == Self.version,
              let box = try? AES.GCM.SealedBox(combined: b.dropFirst()) else { return nil }
        return try? AES.GCM.open(box, using: key, authenticating: Data(name.utf8))
    }

    private func seal(_ name: String, _ value: Data) throws -> Data {
        guard let combined = try AES.GCM.seal(value, using: key, authenticating: Data(name.utf8)).combined else {
            throw Failure.disk
        }
        return Data([Self.version]) + combined
    }

    /// The folder, out of the backup (the values are this device's, sealed with a key that stays on it).
    private func prepare() throws {
        guard !FileManager.default.fileExists(atPath: dir.path) else { return }
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        var d = dir
        var v = URLResourceValues()
        v.isExcludedFromBackup = true
        try? d.setResourceValues(v)
    }

    private func write(_ to: URL, _ data: Data) throws {
        let tmp = dir.appendingPathComponent(".\(to.lastPathComponent).\(UUID().uuidString).tmp")
        defer { try? FileManager.default.removeItem(at: tmp) }
        #if os(iOS)
        let attributes: [FileAttributeKey: Any] = [.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication]
        #else
        let attributes: [FileAttributeKey: Any] = [:]
        #endif
        guard FileManager.default.createFile(atPath: tmp.path, contents: nil, attributes: attributes) else { throw Failure.disk }
        let h = try FileHandle(forWritingTo: tmp)
        do {
            try h.write(contentsOf: data)
            try h.synchronize()
            try h.close()
        } catch {
            try? h.close()
            throw error
        }
        guard rename(tmp.path, to.path) == 0 else { throw Failure.disk }
        syncDir()
    }

    private func syncDir() {
        let fd = Darwin.open(dir.path, O_RDONLY)
        guard fd >= 0 else { return }
        fsync(fd)
        Darwin.close(fd)
    }
}

/// Where each hub's page keeps what it asks the phone to keep (spec d3626933 §5): a folder of its own under Application
/// Support/hub-data, out of the backup, sealed with the hub's key of the Keychain (Vault.dataKey). Forgetting a hub drops
/// the key first — what is left on the disk opens no more — then the folder; a folder a forgetting could not delete goes
/// at the next start (wipeLeft).
extension DataStore {
    static var root: URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("hub-data", isDirectory: true)
    }

    /// The hub's store; nil — its key could not be had (the page keeps nothing on the phone then).
    public static func of(route: String) -> DataStore? {
        guard let key = Vault.dataKey(route) else { return nil }
        return DataStore(dir: root.appendingPathComponent(route, isDirectory: true), key: key)
    }

    public static func forget(route: String) {
        Vault.forgetData(route)
        try? FileManager.default.removeItem(at: root.appendingPathComponent(route, isDirectory: true))
    }

    /// The folders of hubs this phone no longer has (`paired` says which it has): their keys and folders go.
    public static func wipeLeft(paired: (String) -> Bool) {
        let names = (try? FileManager.default.contentsOfDirectory(atPath: root.path)) ?? []
        for n in names where !paired(n) { forget(route: n) }
    }
}
