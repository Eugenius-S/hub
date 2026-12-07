package com.icons8.hub.mobile.channel

import java.net.Socket
import java.security.KeyStore
import java.security.MessageDigest
import java.security.Principal
import java.security.PrivateKey
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import java.util.Base64
import javax.net.ssl.SSLEngine
import javax.net.ssl.X509ExtendedKeyManager
import javax.net.ssl.X509TrustManager

/** base64url (no padding) of SHA-256 over the certificate's SubjectPublicKeyInfo — the `k` of the hub's QR (§3.2). */
fun spkiPin(cert: X509Certificate): String =
    Base64.getUrlEncoder().withoutPadding().encodeToString(MessageDigest.getInstance("SHA-256").digest(cert.publicKey.encoded))

/** Thrown when the hub answers with another key than the one paired: the app says "the hub's key changed". */
class PinMismatch(message: String) : CertificateException(message)

/**
 * The hub's certificate is self-signed: no CA, no dates — only its key decides. The leaf's SPKI must equal the pin
 * from the QR, byte for byte; anything else ends the handshake (§3.2).
 */
class PinnedTrust(private val pin: String) : X509TrustManager {
    override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
        val leaf = chain?.firstOrNull() ?: throw PinMismatch("no certificate")
        val got = spkiPin(leaf)
        if (!MessageDigest.isEqual(got.toByteArray(), pin.toByteArray())) throw PinMismatch("hub key $got")
    }

    override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) =
        throw CertificateException("not a server")

    override fun getAcceptedIssuers(): Array<X509Certificate> = arrayOf()
}

/**
 * The device's certificate for mutual TLS (§3.4): the key lives in the Android Keystore under [alias], unextractable;
 * the hub's certificate for it sits next to it (written at pairing). No key yet (before pairing) — no certificate is
 * offered, and the hub answers only /connect/v1/pair.
 */
class DeviceKeys(private val alias: String, private val store: KeyStore = androidStore()) : X509ExtendedKeyManager() {
    private fun has() = store.isKeyEntry(alias) && store.getCertificateChain(alias)?.isNotEmpty() == true

    override fun chooseClientAlias(keyType: Array<out String>?, issuers: Array<out Principal>?, socket: Socket?) =
        if (has()) alias else null

    override fun chooseEngineClientAlias(keyType: Array<out String>?, issuers: Array<out Principal>?, engine: SSLEngine?) =
        if (has()) alias else null

    override fun getCertificateChain(a: String?): Array<X509Certificate>? =
        if (a == alias && has()) store.getCertificateChain(alias).map { it as X509Certificate }.toTypedArray() else null

    override fun getPrivateKey(a: String?): PrivateKey? = if (a == alias && has()) store.getKey(alias, null) as PrivateKey else null

    override fun getClientAliases(keyType: String?, issuers: Array<out Principal>?) = if (has()) arrayOf(alias) else null
    override fun getServerAliases(keyType: String?, issuers: Array<out Principal>?): Array<String>? = null
    override fun chooseServerAlias(keyType: String?, issuers: Array<out Principal>?, socket: Socket?): String? = null

    companion object {
        fun androidStore(): KeyStore = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
    }
}
