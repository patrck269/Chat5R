package io.github.patrck269.chat5r

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ProtocolTest {
    private val lines = ArrayList<String>()
    private val splitter = LineSplitter { lines += it }

    private fun feed(s: String) = splitter.feed(s.toByteArray(Charsets.ISO_8859_1))

    @Test fun lineSplitAtEveryPosition() {
        val s = "!MSG N0CALL-5 CQ 7 a !b\r\n"
        for (cut in 0..s.length) {
            lines.clear()
            feed(s.substring(0, cut))
            feed(s.substring(cut))
            assertEquals("cut at $cut", listOf("!MSG N0CALL-5 CQ 7 a !b"), lines)
        }
    }

    @Test fun severalLinesInOneRead() {
        feed("!QUEUED 7\r\n!ACK 7\r\n!MS")
        feed("G N0CALL-5 CQ 1 hi\n")
        assertEquals(listOf("!QUEUED 7", "!ACK 7", "!MSG N0CALL-5 CQ 1 hi"), lines)
    }

    @Test fun garbageBetweenLinesIsIgnored() {
        feed("boot text\r\n\u0000\u00FF\u00ABxyz!ACK 7\r\n\u0003\n\n  !SENT 8\n")
        assertEquals(listOf("!ACK 7", "!SENT 8"), lines)
    }

    @Test fun binaryDataEndsALine() {
        feed("!AC\u00ABK\n!ACK 7\n")
        assertEquals(listOf("!ACK 7"), lines)
    }

    @Test fun overlongLineIsDroppedWhole() {
        feed("!" + "x".repeat(200) + "!ACK 1\n!ACK 2\n")
        assertEquals(listOf("!ACK 2"), lines)
    }

    @Test fun resetForgetsAPartialLine() {
        feed("!MSG N0CALL-5 CQ 1 he")
        splitter.reset()
        feed("!ACK 2\n")
        assertEquals(listOf("!ACK 2"), lines)
    }

    @Test fun parsesEveryLineOfTheSpec() {
        assertEquals(Line.Info("Chat5R", 2, "K1", "N0CALL-1"), Line.parse("!INFO Chat5R 2 K1 v7.0.0 N0CALL-1"))
        assertEquals(Line.Queued(255), Line.parse("!QUEUED 255"))
        assertEquals(Line.Pong(3, "N0CALL-PC-0"), Line.parse("!PONG 3 N0CALL-PC-0"))
        assertEquals(Line.Fail(3, "NOACK"), Line.parse("!FAIL 3 NOACK"))
        assertEquals(Line.Err("QFULL"), Line.parse("!ERR QFULL"))
        assertEquals(Line.Repeater(true), Line.parse("!RPT 1 250"))
        assertEquals(Line.Clock(4_294_967_295, true), Line.parse("!CLOCK 4294967295 1 1439"))
        assertEquals(Line.Clock(12, false), Line.parse("!CLOCK 12 0"))
        assertEquals(Line.TimeOfDay(36_000_000, 1), Line.parse("!CLOCK TOD 36000000 0 1 0"))
        assertEquals(Line.TimeOfDay(0, 14), Line.parse("!CLOCK TOD 0 6 14 3"))
        assertEquals(Line.TimeOfDay(86_399_999, null), Line.parse("!CLOCK TOD 86399999 -"))
        assertEquals(Line.TimeOfDay(null, null), Line.parse("!CLOCK TOD - -"))
        assertEquals(Line.TimeOfDay(null, 3), Line.parse("!CLOCK TOD - 1 3 0"))
        assertEquals(Line.Ok, Line.parse("!OK"))
        assertEquals(Line.Speed("FAST"), Line.parse("!SPEED FAST"))
        assertEquals(
            Line.Msg("N0CALL-5", "N0CALL-1", 9, " two  spaces !"),
            Line.parse("!MSG N0CALL-5 N0CALL-1 9  two  spaces !"),
        )
    }

    @Test fun damagedLinesAreNotMistakenForResults() {
        for (s in listOf("!ACK", "!ACK x", "!PONG 3", "!FAIL 3", "!MSG N0CALL-5 CQ", "!INFO Chat5R 2")) {
            assertEquals(Line.Other(s), Line.parse(s))
        }
    }

    @Test fun noTransferEndsOnAFullUsbPacket() {
        assertArrayEquals("!INFO\n".toByteArray(), encodeLine("!INFO"))
        for (length in 0..160) {
            val bytes = encodeLine("x".repeat(length))
            assertEquals(false, bytes.size % 64 == 0)
            assertEquals("x".repeat(length), String(bytes).trimEnd('\n'))
        }
    }

    @Test fun addresses() {
        assertEquals("N0CALL-5", normalizeAddress(" n0call-5 "))
        assertEquals("N0CALL-0", normalizeAddress("N0CALL"))
        assertEquals("N0CALL-PC-0", normalizeAddress("n0call-pc"))
        assertEquals("BOB-12-0", normalizeAddress("BOB-12-0"))
        assertEquals("BOB-12", normalizeAddress("bob-12"))
        assertEquals("BOB-5", normalizeAddress("bob-05"))
        assertEquals("CQ", normalizeAddress("cq"))
        assertEquals("R2-D2-0", normalizeAddress("R2-D2"))
        for (bad in listOf("", "ELEVENCHARS", "A B", "N0CALL-15", "N0CALL-99", "Ü1-2")) {
            assertNull(bad, normalizeAddress(bad))
        }
    }

    @Test fun phoneKeyboardTextBecomesAscii() {
        val clean = cleanText(" \u201CIt\u2019s\u201D 5\u20136 caf\u00E9\u2026\nok ")
        assertEquals("\"It's\" 5-6 cafe... ok", clean.text)
        assertEquals("", clean.unsupported)
        assertEquals("\uD83D\uDE00", cleanText("hi \uD83D\uDE00").unsupported)
    }
}
