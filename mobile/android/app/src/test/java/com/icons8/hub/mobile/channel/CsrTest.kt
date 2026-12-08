package com.icons8.hub.mobile.channel

import java.io.File
import java.security.KeyPairGenerator
import java.security.spec.ECGenParameterSpec
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class CsrTest {
    @Test
    fun theRequestIsOnePkcs10ThatOpensslVerifies() {
        val kp = KeyPairGenerator.getInstance("EC").apply { initialize(ECGenParameterSpec("secp256r1")) }.generateKeyPair()
        val pem = Csr.pem(Csr.build(kp.public, kp.private, "Pixel Ω"))
        val f = File.createTempFile("csr", ".pem").apply { writeText(pem); deleteOnExit() }
        val p = ProcessBuilder("openssl", "req", "-in", f.path, "-noout", "-verify", "-subject").redirectErrorStream(true).start()
        val out = p.inputStream.bufferedReader().readText()
        assertEquals(out, 0, p.waitFor())
        assertTrue(out, out.contains("Pixel"))
    }

    @Test
    fun lengthsOfEveryFormAreDer() {
        assertEquals(listOf(0x04, 0x01, 0x00), Csr.der(0x04, ByteArray(1)).take(3).map { it.toInt() and 0xff })
        assertEquals(listOf(0x04, 0x81, 0x80), Csr.der(0x04, ByteArray(0x80)).take(3).map { it.toInt() and 0xff })
        assertEquals(listOf(0x04, 0x82, 0x01, 0x00), Csr.der(0x04, ByteArray(0x100)).take(4).map { it.toInt() and 0xff })
    }
}
