package com.icons8.hub.mobile.channel

import android.content.Context
import android.os.Build
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.security.keystore.StrongBoxUnavailableException
import com.google.crypto.tink.subtle.X25519
import java.io.ByteArrayInputStream
import java.io.File
import java.io.IOException
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.PrivateKey
import java.security.cert.CertificateFactory
import java.security.cert.X509Certificate
import java.security.spec.ECGenParameterSpec
import java.util.Base64
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject

/**
 * Pairing with a hub (§3.3): a device key made here and never leaving the Keystore, a push key for the hub's
 * encrypted pushes, one request over the pinned channel with the QR's one-time token. The hub answers with the
 * device's certificate; from then on every request carries it (mutual TLS).
 */
class Pairing(private val context: Context) {
    class Failed(val code: String, message: String) : Exception(message)

    data class Paired(val device: String, val hub: String, val status: String?)

    fun pair(channel: Channel, token: String, phoneName: String): Paired {
        val alias = "device-${channel.route}"
        val store = DeviceKeys.androidStore()
        store.deleteEntry(alias)   // pairing again: a new key, the old one is of no use
        val keys = makeDeviceKey(alias)
        val push = X25519.generatePrivateKey()
        val dir = File(context.filesDir, "hubs/${channel.route}").apply { mkdirs() }
        try {
            val csr = Csr.pem(Csr.build(keys.first, keys.second, phoneName.take(64)))
            val body = JSONObject()
                .put("v", 1).put("token", token).put("csr", csr).put("name", phoneName.take(64))
                .put("model", Build.MODEL ?: "").put("os", "Android ${Build.VERSION.RELEASE}")
                .put("push_key", b64url(X25519.publicFromPrivate(push)))
            // no device certificate yet: the hub answers this one path without it
            val client = HubClient.build(channel, null, HubCookies(null))
            val req = Request.Builder().url(channel.webBase + "/connect/v1/pair")
                .post(body.toString().toRequestBody("application/json".toMediaType())).build()
            fun send() = try {
                client.newCall(req).execute().use { it.code to it.body.string() }
            } catch (e: IOException) {
                throw Failed(com.icons8.hub.mobile.proxy.LoopbackProxy.reason(e), e.toString())
            }
            var (code, text) = send()
            if (code == 503 && text.contains("\"busy\"")) {   // the hub's file of devices held by another process: once more
                Thread.sleep(2000)
                send().let { code = it.first; text = it.second }
            }
            val answer = try { JSONObject(text) } catch (e: Exception) { JSONObject() }
            if (code != 200) throw Failed(answer.optString("code").ifEmpty { "http_$code" }, "pair: $code")
            val cert = CertificateFactory.getInstance("X.509")
                .generateCertificate(ByteArrayInputStream(answer.getString("cert").toByteArray())) as X509Certificate
            if (!cert.publicKey.encoded.contentEquals(keys.first.encoded)) throw Failed("bad_cert", "not our key")
            val device = answer.getString("device")
            if (!Regex("^[a-z2-7]{26}$").matches(device)) throw Failed("bad_answer", "device id")
            store.setKeyEntry(alias, keys.second, null, arrayOf(cert))
            File(dir, "push.key").writeBytes(Seal.seal(push))
            File(dir, "device").writeText(device)
            // what the push service needs to reach this hub without the shell (a token change at night)
            File(dir, "channel.json").writeText(JSONObject().put("s", channel.s).put("k", channel.pin)
                .apply { channel.dial?.let { put("dial", "127.0.0.1:${it.port}") } }.toString())
            return Paired(device, answer.optString("hub"), answer.optString("status").takeIf { it.startsWith("https://") })
        } catch (e: Exception) {
            store.deleteEntry(alias)
            throw if (e is Failed) e else Failed("pair_failed", e.toString())
        }
    }

    /** P-256, signing only, in StrongBox where the phone has one; unextractable either way. */
    private fun makeDeviceKey(alias: String): Pair<java.security.PublicKey, PrivateKey> {
        fun spec(strongBox: Boolean) = KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_SIGN)
            .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
            .setDigests(KeyProperties.DIGEST_SHA256, KeyProperties.DIGEST_NONE)
            .setIsStrongBoxBacked(strongBox)
            .build()
        val g = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, "AndroidKeyStore")
        val kp = try {
            g.initialize(spec(true)); g.generateKeyPair()
        } catch (e: StrongBoxUnavailableException) {
            g.initialize(spec(false)); g.generateKeyPair()
        } catch (e: java.security.ProviderException) {
            g.initialize(spec(false)); g.generateKeyPair()
        }
        return kp.public to kp.private
    }

    /** Forget a hub here: its device key, push key and cookies. (The hub's own record goes with its "Unpair".) */
    fun forget(route: String) {
        DeviceKeys.androidStore().deleteEntry("device-$route")
        File(context.filesDir, "hubs/$route").deleteRecursively()
    }

    companion object {
        fun b64url(b: ByteArray): String = Base64.getUrlEncoder().withoutPadding().encodeToString(b)
    }
}
