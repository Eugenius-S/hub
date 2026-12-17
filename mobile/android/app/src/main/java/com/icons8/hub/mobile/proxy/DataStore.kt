package com.icons8.hub.mobile.proxy

import java.io.File
import java.io.FileOutputStream
import java.nio.channels.FileChannel
import java.nio.file.StandardOpenOption
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * What a hub's page asks the phone to keep for it (spec d3626933 §2.3): its drafts, the chat it had open, where it was
 * reading, its last feeds — by name, as bytes the page alone understands. One folder per hub; each value a file of its
 * own, sealed with the hub's key (AES-256-GCM, the value's name bound into the seal: a file put under another name does
 * not open) and on the disk before put() returns (a temporary file, fsync, a rename, fsync of the folder). Forgetting
 * the hub drops the key first — what is left on the disk opens no more — then the folder. The same as iOS's DataStore.
 */
class DataStore(private val dir: File, private val key: SecretKey) {
    class BadName : Exception()
    class TooBig : Exception()
    class Full : Exception()

    private val lock = Any()

    /** The values of these names that are kept; a pattern "<prefix>.*" names every kept value under that prefix. */
    fun get(names: List<String>): Map<String, ByteArray> = synchronized(lock) {
        val out = LinkedHashMap<String, ByteArray>()
        val kept = kept()
        for (n in names) {
            val all = if (n.endsWith(".*")) kept.filter { it.startsWith(n.dropLast(1)) } else listOf(n).filter { it in kept }
            for (k in all) open(k)?.let { out[k] = it }
        }
        out
    }

    // the order of the latest change of each name (the page numbers its writes): two writes of a name on their way at
    // once — on the page's way out the newer one does not wait for the older — may come in either order; the older one
    // coming last changes nothing. In memory: a new window is a new page, its numbers (by its clock) are higher
    private val orders = HashMap<String, Long>()

    private fun late(name: String, order: Long) = order > 0 && order < (orders[name] ?: 0L)

    /** Kept, on the disk, before it returns; the earlier value of the name goes. `order` — the change's number from the
     *  page (0: none): one older than the name's latest change is let go, as done. */
    fun put(name: String, value: ByteArray, order: Long = 0) = synchronized(lock) {
        if (!NAME.matches(name)) throw BadName()
        if (value.size > VALUE_MAX) throw TooBig()
        if (wiped) throw Full()   // wiped (a sign-out): nothing is kept again in this window — the page's late writes go
        if (late(name, order)) return@synchronized
        val others = kept().filter { it != name }.sumOf { maxOf(0L, file(it).length() - OVERHEAD) }
        if (others + value.size > TOTAL_MAX) throw Full()
        dir.mkdirs()
        write(file(name), seal(name, value))
        if (order > 0) orders[name] = order
    }

    fun delete(name: String, order: Long = 0) = synchronized(lock) {
        if (!NAME.matches(name)) throw BadName()
        if (wiped || late(name, order)) return@synchronized
        val f = file(name)
        if (f.delete()) syncDir() else if (f.exists()) throw java.io.IOException("not deleted")   // still there: say so
        if (order > 0) orders[name] = order
    }

    /** The hub's stream as last kept (spec d3626933 §2.2): its own folder beside the values, the same key — a wipe or a
     *  forgetting takes it with them. */
    fun frames() = FrameStore(File(dir, "stream"), key)

    /** Every value of the hub (its key is the caller's to drop first). The store takes nothing more until reopen() (the
     *  next sign-in): a write the signed-out page still sends on its way out (its pagehide flush, the outbox's pass) does
     *  not make the folder again under the same key, to come back after the next sign-in. */
    fun wipe() = synchronized(lock) {
        wiped = true
        dir.deleteRecursively()
    }
    private var wiped = false

    /** Signed in again in the same window: the store takes values again, in a folder anew. */
    fun reopen() = synchronized(lock) { wiped = false }

    private fun kept(): List<String> =
        dir.listFiles()?.map { it.name }?.filter { it.endsWith(EXT) }?.map { it.dropLast(EXT.length) }?.filter { NAME.matches(it) }?.sorted()
            ?: emptyList()

    private fun file(name: String) = File(dir, name + EXT)

    /** The value, or null for one that does not open (another key, another name, a broken file). */
    private fun open(name: String): ByteArray? = try {
        val b = file(name).readBytes()
        if (b.size < OVERHEAD || b[0] != VERSION) null
        else Cipher.getInstance(CIPHER).run {
            init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(TAG_BITS, b, 1, NONCE))
            updateAAD(name.toByteArray())
            doFinal(b, 1 + NONCE, b.size - 1 - NONCE)
        }
    } catch (e: Exception) {
        null
    }

    // the nonce is the cipher's own (a key of the Android Keystore makes it and takes none from outside)
    private fun seal(name: String, value: ByteArray): ByteArray = Cipher.getInstance(CIPHER).run {
        init(Cipher.ENCRYPT_MODE, key)
        updateAAD(name.toByteArray())
        val sealed = doFinal(value)
        check(iv.size == NONCE)
        byteArrayOf(VERSION) + iv + sealed
    }

    private fun write(f: File, data: ByteArray) {
        val tmp = File(dir, ".${f.name}.${UUID.randomUUID()}.tmp")
        try {
            FileOutputStream(tmp).use { it.write(data); it.fd.sync() }
            if (!tmp.renameTo(f)) throw java.io.IOException("rename")
            syncDir()
        } finally {
            tmp.delete()
        }
    }

    private fun syncDir() {
        try {
            FileChannel.open(dir.toPath(), StandardOpenOption.READ).use { it.force(true) }
        } catch (e: Exception) {
            // a file system that does not sync folders: the file's own fsync and the rename are what there is
        }
    }

    companion object {
        /** A value's name: what the page may name, nothing that walks out of the folder. */
        val NAME = Regex("[a-z0-9][a-z0-9._-]{0,79}")
        const val VALUE_MAX = 4 * 1024 * 1024
        const val TOTAL_MAX = 32 * 1024 * 1024
        private const val EXT = ".v"
        private const val VERSION: Byte = 1
        private const val NONCE = 12
        private const val TAG_BITS = 128
        /** A kept file is its value and this: the version byte, the nonce, the seal's tag. */
        const val OVERHEAD = 1 + NONCE + TAG_BITS / 8
        private const val CIPHER = "AES/GCM/NoPadding"
    }
}
