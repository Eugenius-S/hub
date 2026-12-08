package com.icons8.hub.mobile.channel

import java.io.ByteArrayOutputStream
import java.security.PrivateKey
import java.security.PublicKey
import java.security.Signature
import java.util.Base64

/**
 * A PKCS#10 certificate request for the device's P-256 key (§3.3): subject CN=<name>, the key's SubjectPublicKeyInfo,
 * no attributes, signed ECDSA-SHA256 by the key itself — inside the Keystore, the key never leaves it. A small DER
 * writer instead of a crypto library: the request has one fixed shape.
 */
object Csr {
    private val ECDSA_SHA256 = byteArrayOf(0x06, 0x08, 0x2a, 0x86.toByte(), 0x48, 0xce.toByte(), 0x3d, 0x04, 0x03, 0x02)
    private val CN = byteArrayOf(0x06, 0x03, 0x55, 0x04, 0x03)

    fun der(tag: Int, content: ByteArray): ByteArray {
        val out = ByteArrayOutputStream()
        out.write(tag)
        val n = content.size
        when {
            n < 0x80 -> out.write(n)
            n < 0x100 -> { out.write(0x81); out.write(n) }
            n < 0x10000 -> { out.write(0x82); out.write(n shr 8); out.write(n and 0xff) }
            else -> throw IllegalArgumentException("too long")
        }
        out.write(content)
        return out.toByteArray()
    }

    private fun seq(vararg parts: ByteArray) = der(0x30, parts.fold(ByteArray(0)) { a, b -> a + b })

    fun subject(name: String): ByteArray =
        seq(der(0x31, seq(CN, der(0x0c, name.toByteArray(Charsets.UTF_8)))))   // Name: SET { SEQ { CN, UTF8String } }

    fun build(publicKey: PublicKey, privateKey: PrivateKey, name: String): ByteArray {
        val info = seq(der(0x02, byteArrayOf(0)), subject(name), publicKey.encoded, der(0xa0, ByteArray(0)))
        val sig = Signature.getInstance("SHA256withECDSA").apply { initSign(privateKey); update(info) }.sign()
        return seq(info, seq(ECDSA_SHA256), der(0x03, byteArrayOf(0) + sig))
    }

    fun pem(der: ByteArray): String =
        "-----BEGIN CERTIFICATE REQUEST-----\n" +
            Base64.getMimeEncoder(64, "\n".toByteArray()).encodeToString(der) + "\n-----END CERTIFICATE REQUEST-----\n"
}
