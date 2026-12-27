package com.anka.companion

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PairingValidatorTest {
    @Test
    fun acceptsOnlyTailscaleHttpsUrls() {
        assertTrue(PairingValidator.isTailscaleHttpsUrl("https://anka-pc.tailnet.ts.net"))
        assertTrue(PairingValidator.isTailscaleHttpsUrl("https://100.100.10.20:8765"))
        assertFalse(PairingValidator.isTailscaleHttpsUrl("http://anka-pc.tailnet.ts.net"))
        assertFalse(PairingValidator.isTailscaleHttpsUrl("https://abc.trycloudflare.com"))
        assertFalse(PairingValidator.isTailscaleHttpsUrl("https://example.com"))
    }

    @Test
    fun parsesValidQrWithCodeOnlyAndRejectsInvalidQr() {
        val parsed = PairingValidator.parsePairingQr("https://anka.ts.net/?code=123456-abcd")
        assertNotNull(parsed)
        assertEquals("https://anka.ts.net", parsed!!.baseUrl)
        assertEquals("123456-abcd", parsed.code)

        assertNull(PairingValidator.parsePairingQr("http://anka.ts.net/?code=123456"))
        assertNull(PairingValidator.parsePairingQr("https://abc.trycloudflare.com/?code=123456"))
        assertNull(PairingValidator.parsePairingQr("https://anka.ts.net/?token=legacy"))
    }
}
