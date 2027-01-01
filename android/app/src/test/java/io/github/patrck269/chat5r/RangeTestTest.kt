package io.github.patrck269.chat5r

import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Locale

/** The range test with the real [Session] and a radio played by the test. */
class RangeTestTest {
    private val start = 1_000_000L
    private var now = start
    private val sent = ArrayList<Pair<Long, String>>()      // when, command
    private val rows = ArrayList<String>()
    private val status = HashMap<Long, String>()
    private var received = 0                                // commands answered so far
    private var id = 0
    private var answer: (Int) -> List<String> = { listOf("!QUEUED $it", "!SENT $it") }

    private val session = Session(object : Session.Out {
        override fun write(line: String) {
            val message = line.startsWith("!CQ") || line.startsWith("!SEND")
            if (message) {
                sent += now to line
                sentIn += speed
            } else if (line.isNotEmpty() && line != "!INFO") {
                asked = line
            }
            if (message || line.startsWith("!SPEED")) talk += line.split(' ').take(4).joinToString(" ")
            if (line.startsWith("!CLOCK BY ")) timesSet += now
        }
        override fun reopen() { reopened++ }
        override fun ready(info: Line.Info) = Unit
        override fun wrongVersion(info: Line.Info) = Unit
        override fun status(row: Long, status: Status, failure: Failure?) {
            this@RangeTestTest.status[row] = "$status" + (failure?.let { " $it" } ?: "")
        }
        override fun pong(row: Long, from: String) = Unit
        override fun received(msg: Line.Msg) = Unit
        override fun timeOfDay(at: Long) = (at + zone).mod(DAY_MS)
        override fun timeFrom(device: Int?) = Unit
        override fun log(event: String) = Unit
    })
    private var asked: String? = null                       // any other command without an answer yet
    private var reopened = 0
    private var speed: String? = "FAST"                     // the radio's; null: it has only one
    private val sentIn = ArrayList<String?>()               // speed of each message in [sent]
    private val talk = ArrayList<String>()                  // speeds and messages, without positions
    private var speedAnswer: (String?) -> String? = { new ->
        if (speed != null && new != null) speed = new
        if (speed == null) "!ERR BADCMD" else "!SPEED $speed"
    }
    private val timesSet = ArrayList<Long>()
    private var zone = 0L
    private var gps: (() -> Fix?) = { Fix(12.345671, -98.765432, 7.6f, now) }
    private var stopped: RangeStop? = null
    private lateinit var test: RangeTest

    private val locale = Locale.getDefault()

    @After fun restoreLocale() = Locale.setDefault(locale)

    private fun radio(vararg lines: String) = lines.forEach { session.line(it, now) }

    private fun reply() {
        while (true) {
            val line = asked
            asked = null
            if (line != null) {
                when {
                    line == "!CLOCK" -> radio("!CLOCK $now 0")
                    line == "!CLOCK TOD" -> radio("!CLOCK TOD ${now.mod(DAY_MS)} -")
                    line == "!RPT" -> radio("!RPT 0 0")
                    line.startsWith("!SPEED") -> radio(speedAnswer(line.substringAfter(' ', "").ifEmpty { null }) ?: return)
                    else -> radio("!OK")
                }
            } else if (received < sent.size) {
                received++
                radio(*answer(++id).toTypedArray())
            } else {
                return
            }
        }
    }

    private fun drop(restart: Boolean = false) {
        session.linkDown(now)
        pass(1_500)
        if (restart) speed = "FAST"
        connect()
    }

    private fun stop() {
        test.stop(now)
        reply()
    }

    private fun connect(address: String = "N0CALL-1") {
        session.linkUp(now)
        radio("!INFO Chat5R 2 K1 test $address")
        reply()
    }

    private fun begin(peer: String = CQ) {
        if (session.radio == null) connect()
        test = RangeTest(peer, "N0CALL-1", session, object : RangeTest.History {
            override fun add(text: String): Long {
                rows += text
                return rows.size - 1L
            }
            override fun update(row: Long, text: String) {
                rows[row.toInt()] = text
            }
        }, now)
        step()
    }

    private fun step() {
        test.fix = gps() ?: test.fix
        stopped = test.tick(now)
        reply()
    }

    /** As the app does it, until the time is over or the test ends by itself. */
    private fun pass(ms: Long) {
        val end = now + ms
        while (now < end && stopped == null) {
            now += 500
            session.tick(now)
            step()
        }
        if (stopped != null) stop()
    }

    private fun times() = sent.map { it.first - start }

    @Test fun firstMessageAtOnceThenEvery30Seconds() {
        begin()
        pass(95_000)
        assertEquals(listOf(0L, 30_000L, 60_000L, 90_000L), times())
        assertEquals((1..4).map { "!CQ RANGE $it 12.34567,-98.76543 8m" }, sent.map { it.second })
        assertEquals(sent.map { it.second.removePrefix("!CQ ") }, rows)
        assertEquals(setOf("SENT"), status.values.toSet())
    }

    @Test fun keepingTheTimeOfDayDoesNotChangeTheRhythm() {
        answer = { listOf("!QUEUED $it") }      // on air until the next tick
        begin("N0CALL-5")
        repeat(2 * 1300) {
            if (it == 179) zone += 3_600_000    // half a second before a turn
            radio("!ACK $id")
            pass(500)
        }
        assertEquals((0..43).map { it * 30_000L }, times())
        assertEquals((1..44).map { "RANGE $it 12.34567,-98.76543 8m" }, rows)
        val rounds = timesSet.zipWithNext { a, b -> (b - a) / 1_000 }
        assertEquals("the fourth after the jump", listOf(30L, 30L, 30L, 60L, 300L, 300L, 300L), rounds)
    }

    @Test fun lateTicksDoNotShiftOrPileUpTheTurns() {
        begin()
        now += 100_000
        step()
        pass(20_000)
        assertEquals(listOf(0L, 100_000L, 120_000L), times())
    }

    @Test fun stationGetsItAsADirectMessage() {
        begin("N0CALL-5")
        assertEquals("!SEND N0CALL-5 RANGE 1 12.34567,-98.76543 8m", sent.single().second)
    }

    @Test fun numbersDoNotFollowThePhonesLanguage() {
        for (tag in listOf("de-DE", "ar-EG-u-nu-arab", "fa-IR")) {
            Locale.setDefault(Locale.forLanguageTag(tag))
            assertEquals("RANGE 12 12.34567,-98.76543 8m", rangeText(12, Fix(12.34567, -98.76543, 8f, 0), 0))
            assertEquals("RANGE 1234 -0.50000,100.00000 1500m", rangeText(1234, Fix(-0.5, 100.0, 1500f, 0), 0))
        }
    }

    @Test fun oldPositionIsNotSent() {
        val fix = Fix(12.34567, -98.76543, 8f, 1_000)
        assertEquals("RANGE 1 12.34567,-98.76543 8m", rangeText(1, fix, 16_000))
        assertEquals("RANGE 1 NOFIX", rangeText(1, fix, 16_001))
        assertEquals("RANGE 1 NOFIX", rangeText(1, null, 0))
    }

    @Test fun lostFixGivesNofixUntilItIsBack() {
        begin()
        val fix = gps
        gps = { null }
        pass(30_000)
        gps = fix
        pass(30_000)
        assertEquals(
            listOf("RANGE 1 12.34567,-98.76543 8m", "RANGE 2 NOFIX", "RANGE 3 12.34567,-98.76543 8m"), rows,
        )
    }

    @Test fun turnIsSkippedWhileTheLastMessageIsOnAir() {
        answer = { listOf("!QUEUED $it") }
        begin("N0CALL-5")
        pass(65_000)
        assertEquals(1, sent.size)
        answer = { listOf("!QUEUED $it", "!ACK $it") }
        radio("!ACK $id")
        pass(30_000)
        assertEquals(listOf(0L, 90_000L), times())
        assertEquals("!SEND N0CALL-5 RANGE 2 12.34567,-98.76543 8m", sent.last().second)
    }

    @Test fun turnIsSkippedWhileTheLastMessageIsWaiting() {
        connect()
        answer = { listOf("!QUEUED $it") }
        session.submit(Outgoing(100, "N0CALL-6", "long wait"), now)
        reply()
        begin()
        pass(50_000)
        assertEquals("only the other message", 1, sent.size)
        assertEquals(1, rows.size)
        answer = { listOf("!QUEUED $it", "!SENT $it") }
        radio("!FAIL $id NOACK")
        reply()
        pass(10_000)
        assertEquals(listOf("RANGE 1", "RANGE 2"), rows.map { it.substringBeforeLast(' ').substringBeforeLast(' ') })
    }

    @Test fun waitingMessageGetsThePositionOfTheMomentItIsSent() {
        var latitude = 12.0
        gps = { Fix(latitude, -98.76543, 8f, now) }
        answer = { listOf("!ERR QFULL") }
        begin()
        assertEquals("RANGE 1 12.00000,-98.76543 8m", rows.single())
        latitude = 12.5
        pass(1_000)
        answer = { listOf("!QUEUED $it", "!SENT $it") }
        pass(3_000)
        assertEquals("!CQ RANGE 1 12.50000,-98.76543 8m", sent.last().second)
        assertEquals("RANGE 1 12.50000,-98.76543 8m", rows.single())

        answer = { listOf("!ERR QFULL") }
        pass(27_000)
        gps = { null }
        pass(17_000)
        assertEquals("RANGE 2 NOFIX", rows.last())
    }

    @Test fun shortDisconnectOnlySkipsTurns() {
        begin()
        pass(10_000)
        session.linkDown(now)
        pass(55_000)
        assertNull(stopped)
        connect()
        pass(30_000)
        assertEquals(listOf(0L, 90_000L), times())
        assertTrue(rows.last().startsWith("RANGE 2 "))
    }

    @Test fun severalShortDisconnectsDoNotAddUp() {
        begin()
        repeat(4) {
            session.linkDown(now)
            pass(40_000)
            connect()
            pass(5_000)
        }
        assertNull(stopped)
    }

    @Test fun everyMessageInterruptingUsbDoesNotChangeTheRhythm() {
        for (peer in listOf(CQ, "N0CALL-5")) {
            sent.clear()
            rows.clear()
            status.clear()
            received = 0
            val from = now
            answer = { listOf("!QUEUED $it") }
            begin(peer)
            repeat(5) {
                pass(1_000)
                session.linkDown(now)
                pass(1_500)
                connect()
                pass(27_500)
            }
            assertNull(stopped)
            assertEquals((0..5).map { it * 30_000L }, sent.map { it.first - from })
            assertEquals((1..6).map { "RANGE $it 12.34567,-98.76543 8m" }, rows)
            assertEquals(List(5) { "FAILED DISCONNECTED_SENT" } + "SENDING", rows.indices.map { status[it.toLong()] })
            radio("!SENT $id", "!ACK $id")
        }
    }

    @Test fun endsAfter60SecondsWithoutRadio() {
        begin()
        pass(10_000)
        session.linkDown(now)
        pass(59_500)
        assertNull(stopped)
        pass(500)
        assertEquals(RangeStop.RADIO_GONE, stopped)
        assertEquals(1, sent.size)
    }

    @Test fun endsWhenAnotherRadioIsConnected() {
        begin()
        pass(10_000)
        session.linkDown(now)
        pass(5_000)
        connect("N0CALL-2")
        pass(60_000)
        assertEquals(RangeStop.OTHER_RADIO, stopped)
        assertEquals("nothing goes out through the other radio", 1, sent.size)
    }

    @Test fun stopDropsAWaitingMessage() {
        connect()
        answer = { listOf("!QUEUED $it") }
        session.submit(Outgoing(100, "N0CALL-6", "first"), now)
        reply()
        begin()
        test.stop(now)
        assertEquals("FAILED WITHDRAWN", status[0])
        radio("!ACK $id")
        session.tick(now + 5_000)
        assertEquals("!SEND N0CALL-6 first", sent.single().second)
        assertEquals("DELIVERED", status[100])
    }

    @Test fun stopLetsAMessageOnAirFinish() {
        answer = { listOf("!QUEUED $it") }
        begin("N0CALL-5")
        test.stop(now)
        assertEquals("SENDING", status[0])
        radio("!ACK $id")
        assertEquals("DELIVERED", status[0])
    }

    @Test fun messageRefusedAfterStopIsNotTriedAgain() {
        answer = { emptyList() }
        begin()
        test.stop(now)
        radio("!ERR QFULL")
        assertEquals("FAILED WITHDRAWN", status[0])
        session.tick(now + 3_000)
        assertEquals(1, sent.size)
    }

    @Test fun fastRadioIsSwitchedToLegacyAndBack() {
        begin()
        pass(30_000)
        assertEquals(listOf("!SPEED", "!SPEED LEGACY", "!CQ RANGE 1 12.34567,-98.76543", "!CQ RANGE 2 12.34567,-98.76543"), talk)
        assertEquals(listOf("LEGACY", "LEGACY"), sentIn)
        assertEquals(listOf(0L, 30_000L), times())
        talk.clear()
        stop()
        session.submit(Outgoing(100, CQ, "hello"), now)
        reply()
        pass(20_000)
        assertEquals(listOf("!SPEED FAST", "!CQ hello"), talk.take(2))
        assertEquals("FAST", sentIn[2])
    }

    @Test fun legacyRadioStaysInLegacy() {
        speed = "LEGACY"
        begin()
        pass(1_000)
        drop(restart = true)
        pass(30_000)
        assertEquals(listOf("LEGACY", "LEGACY"), sentIn)
        stop()
        assertEquals("LEGACY", speed)
        assertEquals(
            listOf("!SPEED", "!SPEED LEGACY", "!CQ RANGE 1 12.34567,-98.76543", "!SPEED LEGACY", "!CQ RANGE 2 12.34567,-98.76543"),
            talk,
        )
    }

    @Test fun olderFirmwareSendsAsBefore() {
        speed = null
        begin()
        pass(30_000)
        stop()
        assertEquals(listOf("!SPEED", "!CQ RANGE 1 12.34567,-98.76543", "!CQ RANGE 2 12.34567,-98.76543"), talk)
        assertEquals(listOf(0L, 30_000L), times())
    }

    @Test fun legacyIsSetAgainAfterEveryDrop() {
        begin()
        for (restart in listOf(true, false, true)) {
            pass(1_000)
            drop(restart)
            pass(27_500)
        }
        assertEquals(List(4) { "LEGACY" }, sentIn)
        assertEquals((0..3).map { it * 30_000L }, times())
        assertEquals(4, talk.count { it == "!SPEED LEGACY" })
        stop()
        assertEquals("the one from before the test", "FAST", speed)
    }

    @Test fun nothingIsChangedWhenTheTestEndedWhileTheRadioWasGone() {
        begin()
        session.linkDown(now)
        stop()
        talk.clear()
        connect()
        now += 500
        session.tick(now)
        reply()
        assertEquals(emptyList<String>(), talk)

        begin()
        session.linkDown(now)
        pass(60_000)
        assertEquals(RangeStop.RADIO_GONE, stopped)
        talk.clear()
        connect()
        assertEquals(emptyList<String>(), talk)
    }

    @Test fun anotherRadiosSpeedIsLeftAlone() {
        begin()
        session.linkDown(now)
        talk.clear()
        connect("N0CALL-2")
        pass(1_000)
        assertEquals(RangeStop.OTHER_RADIO, stopped)
        assertEquals(emptyList<String>(), talk)
    }

    @Test fun nothingIsSentWithoutConfirmedLegacy() {
        val refusals = listOf<(String?) -> String>(
            { "!SPEED FAST" },
            { if (it == null) "!SPEED FAST" else "!ERR BADCMD" },
            { "!ERR QFULL" },
        )
        for (refusal in refusals) {
            speedAnswer = refusal
            begin()
            pass(500)
            assertEquals(RangeStop.NO_LEGACY, stopped)
            assertEquals(0, sent.size)
            assertEquals("FAILED WITHDRAWN", status[rows.size - 1L])
        }
        assertTrue("nothing to put back", talk.none { it == "!SPEED FAST" })
        session.submit(Outgoing(100, CQ, "hello"), now)
        assertEquals("ordinary messages go on", 1, sent.size)
    }

    @Test fun legacyNotConfirmedAfterADropEndsTheTest() {
        begin()
        pass(1_000)
        speedAnswer = { "!SPEED FAST" }
        drop(restart = true)
        pass(60_000)
        assertEquals(RangeStop.NO_LEGACY, stopped)
        assertEquals(1, sent.size)
    }

    @Test fun radioThatDoesNotAnswerTheSpeedIsAskedTwice() {
        speedAnswer = { null }
        begin()
        pass(5_000)
        assertNull(stopped)
        assertEquals(1, reopened)
        connect()
        pass(5_000)
        assertEquals(RangeStop.NO_LEGACY, stopped)
        assertEquals(0, sent.size)
        assertEquals(listOf("!SPEED", "!SPEED"), talk)
    }

    @Test fun stopWhileTheSpeedIsBeingChanged() {
        connect()
        speedAnswer = { null }
        begin()
        test.stop(now)
        radio("!SPEED FAST")
        assertEquals("only asked so far", listOf("!SPEED"), talk)

        talk.clear()
        begin()
        radio("!SPEED FAST")
        test.stop(now)
        assertEquals(listOf("!SPEED", "!SPEED LEGACY"), talk)
        radio("!SPEED LEGACY")
        assertEquals("!SPEED FAST", talk.last())
        radio("!SPEED FAST")
        assertEquals(3, talk.size)
        assertEquals(0, sent.size)
    }

    @Test fun stopWithAMessageOnAirPutsTheSpeedBackAtOnce() {
        answer = { listOf("!QUEUED $it") }
        begin("N0CALL-5")
        stop()
        assertEquals("FAST", speed)
        radio("!ACK $id")
        assertEquals("DELIVERED", status[0])
    }

    @Test fun newTestBeforeTheSpeedIsBack() {
        begin()
        val answering = speedAnswer
        speedAnswer = { null }
        stop()
        speedAnswer = answering
        begin()
        speed = "FAST"
        radio("!SPEED FAST")            // the first test's
        reply()
        assertEquals(listOf("LEGACY", "LEGACY"), sentIn)
        stop()
        assertEquals("FAST", speed)
    }

    @Test fun onlyRangeMessagesAreKeptFromBeingSentAgain() {
        assertTrue(isRangeText(rangeText(12, Fix(-12.34567, 98.76543, 8f, 0), 0)))
        assertTrue(isRangeText(rangeText(1, null, 0)))
        assertFalse(isRangeText("RANGE is good here"))
        assertFalse(isRangeText("RANGE 1 NOFIX?"))
    }
}
