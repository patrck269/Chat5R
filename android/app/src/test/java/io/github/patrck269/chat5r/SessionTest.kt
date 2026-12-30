package io.github.patrck269.chat5r

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class SessionTest {
    private val written = ArrayList<String>()
    private val events = ArrayList<String>()
    private var reopened = 0
    private var now = 1_000L

    private val session = Session(object : Session.Out {
        override fun write(line: String) {
            if (line.isNotEmpty()) written += line
        }
        override fun reopen() { reopened++ }
        override fun ready(info: Line.Info) { events += "ready ${info.address}" }
        override fun wrongVersion(info: Line.Info) { events += "wrong version" }
        override fun status(row: Long, status: Status, failure: Failure?) {
            events += "$row $status" + (failure?.let { " $it" } ?: "")
        }
        override fun pong(row: Long, from: String) { events += "$row pong $from" }
        override fun received(msg: Line.Msg) { events += "msg ${msg.from} ${msg.text}" }
    })

    private fun radio(vararg lines: String) = lines.forEach { session.line(it, now) }

    private fun send(row: Long, peer: String, text: String?) = session.submit(Outgoing(row, peer, text), now)

    /** Lets time pass in the app's ticks; the radio answers probes. */
    private fun pass(ms: Long) {
        val end = now + ms
        while (now < end) {
            now += 500
            val before = written.size
            session.tick(now)
            if (written.drop(before).contains("!RPT")) radio("!RPT 0 0")
        }
    }

    private fun connect(address: String = "N0CALL-1") {
        session.linkUp(now)
        radio("!INFO Chat5R 2 K1 test $address", "!RPT 0 0")
        written.clear()
        events.clear()
    }

    private fun sends() = written.filter { it != "!RPT" }

    @Test fun messageIsQueuedSentAndDelivered() {
        connect()
        send(1, "N0CALL-5", "hello")
        assertEquals(listOf("!SEND N0CALL-5 hello"), written)
        radio("!QUEUED 7", "!ACK 7")
        assertEquals(listOf("1 SENDING", "1 DELIVERED"), events)
    }

    @Test fun nextMessageWaitsForTheResultOfTheFirst() {
        connect()
        send(1, "N0CALL-5", "one")
        send(2, CQ, "two")
        radio("!QUEUED 7")
        pass(5_000)
        assertEquals(listOf("!SEND N0CALL-5 one"), sends())
        radio("!ACK 7", "!QUEUED 8", "!SENT 8")
        assertEquals(listOf("!SEND N0CALL-5 one", "!CQ two"), sends())
        assertEquals(listOf("1 SENDING", "1 DELIVERED", "2 SENDING", "2 SENT"), events)
    }

    @Test fun ackAfterManySecondsStillCounts() {
        connect()
        send(1, "N0CALL-5", "hello")
        radio("!QUEUED 7")
        pass(40_000)
        radio("!ACK 7")
        assertEquals(listOf("1 SENDING", "1 DELIVERED"), events)
    }

    @Test fun ackAfterGivingUpTurnsFailedIntoDelivered() {
        connect()
        send(1, "N0CALL-5", "hello")
        radio("!QUEUED 7")
        pass(95_000)
        radio("!ACK 7")
        assertEquals(listOf("1 SENDING", "1 FAILED NO_RESULT", "1 DELIVERED"), events)
    }

    @Test fun lateAckCancelsAWaitingResend() {
        connect()
        send(1, "N0CALL-5", "hello")
        radio("!QUEUED 7")
        pass(95_000)
        send(2, CQ, "other")
        send(1, "N0CALL-5", "hello")
        radio("!QUEUED 8", "!ACK 7", "!SENT 8")
        assertEquals(listOf("!SEND N0CALL-5 hello", "!CQ other"), sends())
        assertEquals("1 DELIVERED", events.last { it.startsWith("1 ") })
    }

    @Test fun failedResendDoesNotUndoALateAck() {
        connect()
        send(1, "N0CALL-5", "hello")
        radio("!QUEUED 7")
        pass(95_000)
        send(1, "N0CALL-5", "hello")
        radio("!QUEUED 8", "!ACK 7", "!FAIL 8 NOACK")
        assertEquals("1 DELIVERED", events.last())
    }

    @Test fun reusedIdBelongsToTheNewMessage() {
        connect()
        send(1, "N0CALL-5", "old")
        radio("!QUEUED 7")
        pass(95_000)
        send(2, "N0CALL-6", "new")
        radio("!QUEUED 7", "!ACK 7")
        assertEquals("2 DELIVERED", events.last())
        assertEquals("1 FAILED NO_RESULT", events.last { it.startsWith("1 ") })
    }

    @Test fun failuresFromTheRadio() {
        connect()
        send(1, "N0CALL-5", "one")
        radio("!QUEUED 7", "!FAIL 7 NOACK")
        send(2, "N0CALL-5", "two")
        radio("!QUEUED 8", "!FAIL 8 BUSY")
        send(3, "N0CALL-5", "three")
        radio("!ERR BADCALL")
        assertEquals(
            listOf("1 SENDING", "1 FAILED NOACK", "2 SENDING", "2 FAILED BUSY", "3 FAILED BADCALL"), events,
        )
    }

    @Test fun queueFullIsRetriedQuietly() {
        connect()
        send(1, "N0CALL-5", "hello")
        radio("!ERR QFULL")
        assertEquals(emptyList<String>(), events)
        assertEquals(1, sends().size)
        pass(2_000)
        assertEquals(2, sends().size)
        radio("!ERR QFULL", "!SENT 3")      // the radio's own TIME frame ends
        pass(2_000)
        assertEquals(3, sends().size)
        radio("!QUEUED 4", "!ACK 4")
        assertEquals(listOf("1 SENDING", "1 DELIVERED"), events)
    }

    @Test fun queueFullForeverFails() {
        connect()
        send(1, "N0CALL-5", "hello")
        repeat(60) {
            radio("!ERR QFULL")
            pass(2_000)
        }
        assertEquals("1 FAILED RADIO_BUSY", events.last())
    }

    @Test fun resultsOfMessagesTypedOnTheRadioAreIgnored() {
        connect()
        send(1, "N0CALL-5", "hello")
        radio("!QUEUED 7", "!ACK 6", "!FAIL 6 NOACK", "!SENT 7")
        assertEquals(listOf("1 SENDING"), events)
        radio("!ACK 7")
        assertEquals("1 DELIVERED", events.last())
    }

    @Test fun unpluggedAndBackWhileMessagesWait() {
        connect()
        send(1, "N0CALL-5", "on air")
        radio("!QUEUED 7")
        send(2, "N0CALL-5", "waiting")
        session.linkDown(now)
        pass(20_000)
        assertEquals(listOf("1 SENDING"), events)
        session.linkUp(now)
        radio("!INFO Chat5R 2 K1 test N0CALL-1", "!RPT 0 0", "!ACK 7", "!QUEUED 8", "!ACK 8")
        assertEquals(listOf("!SEND N0CALL-5 on air", "!SEND N0CALL-5 waiting"), sends().filter { it != "!INFO" })
        assertEquals(listOf("1 SENDING", "ready N0CALL-1", "1 DELIVERED", "2 SENDING", "2 DELIVERED"), events)
    }

    @Test fun unpluggedForGoodFailsWhatWaits() {
        connect()
        send(1, "N0CALL-5", "on air")
        radio("!QUEUED 7")
        send(2, "N0CALL-5", "waiting")
        session.linkDown(now)
        pass(61_000)
        assertEquals(listOf("1 SENDING", "1 FAILED DISCONNECTED_SENT", "2 FAILED DISCONNECTED"), events)
        session.linkUp(now)
        radio("!INFO Chat5R 2 K1 test N0CALL-1", "!RPT 0 0")
        pass(5_000)
        assertEquals("nothing goes out by itself", 1, sends().count { it.startsWith("!SEND") })
    }

    @Test fun unpluggedBeforeTheRadioReplied() {
        connect()
        send(1, "N0CALL-5", "hello")
        session.linkDown(now)
        assertEquals(listOf("1 FAILED NO_REPLY"), events)
    }

    @Test fun portThatOpensWithoutAnAnswerDoesNotKeepMessagesAlive() {
        connect()
        send(1, "N0CALL-5", "one")
        radio("!QUEUED 7")
        send(2, "N0CALL-5", "two")
        session.linkDown(now)
        repeat(14) {
            session.linkUp(now)
            pass(5_000)
        }
        assertTrue(events.contains("2 FAILED DISCONNECTED"))
    }

    @Test fun otherRadioDoesNotGetTheWaitingMessages() {
        connect("N0CALL-1")
        send(1, "N0CALL-5", "one")
        radio("!QUEUED 7")
        send(2, "N0CALL-5", "two")
        session.linkDown(now)
        session.linkUp(now)
        radio("!INFO Chat5R 2 K1 test N0CALL-6", "!RPT 0 0", "!ACK 7")
        assertEquals(
            listOf("1 SENDING", "1 FAILED DISCONNECTED_SENT", "2 FAILED OTHER_RADIO", "ready N0CALL-6"), events,
        )
    }

    @Test fun silentRadioIsReopenedAndTheMessageNotRepeated() {
        connect()
        send(1, "N0CALL-5", "hello")
        pass(5_000)
        assertEquals(1, reopened)
        assertEquals(listOf("1 FAILED NO_REPLY"), events)
    }

    @Test fun silenceIsNoticedWithoutTraffic() {
        connect()
        var asked = false
        repeat(60) {
            now += 500
            session.tick(now)
            asked = asked || written.contains("!RPT")
        }
        assertTrue(asked)
        assertEquals(1, reopened)
    }

    @Test fun identifyIsRepeatedAndThenGivenUp() {
        session.linkUp(now)
        pass(4_500)
        assertEquals(listOf("!INFO", "!INFO", "!INFO"), written)
        assertEquals(1, reopened)
    }

    @Test fun otherProtocolVersionIsRefused() {
        session.linkUp(now)
        radio("!INFO Chat5R 3 K1 test N0CALL-1")
        assertEquals(listOf("wrong version"), events)
        send(1, "N0CALL-5", "hello")
        assertEquals("1 FAILED DISCONNECTED", events.last())
    }

    @Test fun pingStation() {
        connect()
        send(1, "N0CALL-5", null)
        radio("!QUEUED 7", "!PONG 7 N0CALL-5")
        send(2, "N0CALL-7", null)
        radio("!QUEUED 8", "!FAIL 8 NOACK")
        assertEquals(listOf("!PING N0CALL-5", "!PING N0CALL-7"), written)
        assertEquals(
            listOf("1 SENDING", "1 pong N0CALL-5", "1 DELIVERED", "2 SENDING", "2 FAILED NOACK"), events,
        )
    }

    @Test fun pingCqCollectsAnswersUntilSent() {
        connect()
        send(1, CQ, null)
        radio("!QUEUED 7", "!PONG 7 N0CALL-5", "!PONG 6 N0CALL-9", "!PONG 7 N0CALL-6", "!SENT 7")
        assertEquals(listOf("1 SENDING", "1 pong N0CALL-5", "1 pong N0CALL-6", "1 SENT"), events)
    }

    @Test fun messageArrivesWhileWaitingForAReply() {
        connect()
        send(1, "N0CALL-5", "hello")
        radio("!MSG N0CALL-6 CQ 1 hi", "!QUEUED 7")
        assertEquals(listOf("msg N0CALL-6 hi", "1 SENDING"), events)
    }
}
