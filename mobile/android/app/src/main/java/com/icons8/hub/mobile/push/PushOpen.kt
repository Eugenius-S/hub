package com.icons8.hub.mobile.push

import com.google.crypto.tink.InsecureSecretKeyAccess
import com.google.crypto.tink.hybrid.HpkeParameters
import com.google.crypto.tink.hybrid.HpkePrivateKey
import com.google.crypto.tink.hybrid.HpkePublicKey
import com.google.crypto.tink.hybrid.internal.HpkeDecrypt
import com.google.crypto.tink.subtle.X25519
import com.google.crypto.tink.util.Bytes
import com.google.crypto.tink.util.SecretBytes
import java.util.Base64
import org.json.JSONObject

/**
 * A push of a paired hub (§3.7), opened on the phone: HPKE base mode, DHKEM(X25519, HKDF-SHA256) + HKDF-SHA256 +
 * ChaCha20-Poly1305, info "hub-connect-v1 push|<route>|<device>", the blob enc || ciphertext. Only the phone and its
 * hub know the push key, so the service in between can neither read nor forge the text.
 */
object PushOpen {
    private val PARAMS: HpkeParameters = HpkeParameters.builder()
        .setKemId(HpkeParameters.KemId.DHKEM_X25519_HKDF_SHA256)
        .setKdfId(HpkeParameters.KdfId.HKDF_SHA256)
        .setAeadId(HpkeParameters.AeadId.CHACHA20_POLY1305)
        .setVariant(HpkeParameters.Variant.NO_PREFIX)
        .build()

    fun info(route: String, device: String) = "hub-connect-v1 push|$route|$device".toByteArray(Charsets.US_ASCII)

    /** The plain object, or null when the blob is not this phone's (another key, another hub, broken). */
    fun open(h: String, privateKey: ByteArray, route: String, device: String): JSONObject? = try {
        val pub = HpkePublicKey.create(PARAMS, Bytes.copyFrom(X25519.publicFromPrivate(privateKey)), null)
        val priv = HpkePrivateKey.create(pub, SecretBytes.copyFrom(privateKey, InsecureSecretKeyAccess.get()))
        val plain = HpkeDecrypt.create(priv).decrypt(Base64.getUrlDecoder().decode(h), info(route, device))
        JSONObject(String(plain, Charsets.UTF_8))
    } catch (e: Exception) {
        null
    }
}

/**
 * Which pushes the phone shows (§3.7, §7): not older than 24 h by the hub's clock against the phone's, not one it
 * has seen, and a "closed" takes away only the banners older than its own time — an old push replayed by the service
 * neither shows again nor clears what is newer.
 */
class PushRules(private val seen: MutableSet<String>, private val now: () -> Long = { System.currentTimeMillis() / 1000 }) {
    fun seenIds(): Set<String> = seen

    /**
     * Show — a banner for hub.key; Clear — banners of keys in hub.closed, and (when hub.open is there) every banner not
     * in it, each only if older than this push. A banner push carries closed/open too: they are applied with it.
     */
    sealed class Verdict {
        object Drop : Verdict()
        data class Show(val id: String, val ts: Long, val key: String, val title: String, val body: String, val url: String,
                        val hub: String, val clear: Clear) : Verdict()
        data class Clear(val keys: List<String>, val open: List<String>?, val before: Long) : Verdict()
    }

    /** p — the opened plain JSON (§3.7: {v, id, ts, name, hub: {…push.py}, title, body, url}); kind — FCM's "alert"|"clear". */
    fun judge(p: JSONObject, kind: String? = null): Verdict {
        val id = p.optString("id")
        val ts = p.optLong("ts", -1)
        // the id only tells a replay apart: hex (§3.7) or base64url (the hub's connect module writes 12 random bytes so)
        if (p.optInt("v") != 1 || !Regex("^[A-Za-z0-9_-]{16,64}$").matches(id) || ts < 0) return Verdict.Drop
        if (ts < now() - DAY || ts > now() + SKEW) return Verdict.Drop
        val hub = p.optJSONObject("hub") ?: return Verdict.Drop
        if (!seen.add(id)) return Verdict.Drop
        fun list(name: String) = hub.optJSONArray(name)?.let { a -> (0 until a.length()).map { a.optString(it) } }
        val clear = Verdict.Clear(list("closed") ?: emptyList(), list("open"), ts)
        val key = hub.optString("key")
        val body = p.optString("body")
        if (kind == "clear" || key.isEmpty() || body.isEmpty()) return clear
        val url = p.optString("url").takeIf { URL.matches(it) } ?: ""
        return Verdict.Show(id, ts, key, p.optString("title").take(80), body.take(160), url, p.optString("name").take(64), clear)
    }

    companion object {
        const val DAY = 24 * 3600L
        const val SKEW = 10 * 60L   // a phone's clock a little behind the hub's still takes a fresh push
        val URL = Regex("^#/s/[A-Za-z0-9._-]{1,80}(/q\\d{1,9})?$")
    }
}
