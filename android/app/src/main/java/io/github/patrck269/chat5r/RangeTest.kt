package io.github.patrck269.chat5r

import java.util.Locale
import kotlin.math.roundToInt

/** A GPS position; [at] is on the same clock as the times given to [RangeTest]. */
class Fix(val latitude: Double, val longitude: Double, val accuracy: Float, val at: Long)

/** Why a range test ended without the user stopping it. */
enum class RangeStop { RADIO_GONE, OTHER_RADIO, NO_LEGACY, PERMISSION, LOCATION_OFF, NOT_ALLOWED, APP_CLOSED }

/**
 * Sends the position to [peer] every 30 s through the radio with [address]. Decides when, with
 * which number and which text; the message itself goes the usual way through [session], in legacy
 * speed because a base station may hear no other. Same rules as there: no threads, no clock, and
 * [tick] comes after the session's.
 */
class RangeTest(
    val peer: String,
    private val address: String,
    private val session: Session,
    private val history: History,
    now: Long,
) {
    interface History {
        /** Returns the row of the new message. */
        fun add(text: String): Long
        fun update(row: Long, text: String)
    }

    var fix: Fix? = null

    /** Messages so far, which is also the number of the last one. */
    var count = 0
        private set
    val lastText get() = last?.text

    private var last: Outgoing? = null
    private var dueAt = now

    init {
        session.requireLegacy()
    }

    /** Returns the reason when the test has to end; [stop] is still to be called then. */
    fun tick(now: Long): RangeStop? {
        if (session.legacyFailed) return RangeStop.NO_LEGACY
        val connected = session.radio
        if (connected == null) {
            if (now - session.lostAt >= GIVE_UP_MS) return RangeStop.RADIO_GONE
        } else if (connected != address) {
            return RangeStop.OTHER_RADIO
        }
        if (now < dueAt) return null
        dueAt += ((now - dueAt) / INTERVAL_MS + 1) * INTERVAL_MS
        // A skipped turn takes no number: a gap at the other end means a message that was not heard.
        if (connected != null && last?.let(session::pending) != true) send(now)
        return null
    }

    /** Takes back a message the radio does not have yet. One on air finishes. */
    fun stop(now: Long) {
        last?.let(session::withdraw)
        session.releaseLegacy(now)
    }

    private fun send(now: Long) {
        val number = ++count
        val text = rangeText(number, fix, now)
        val row = history.add(text)
        // It may have to wait for another message or a busy radio, and the position moves on meanwhile.
        val message = Outgoing(row, peer, text) { later ->
            rangeText(number, fix, later).also { if (it != last?.text) history.update(row, it) }
        }
        last = message
        session.submit(message, now)
    }

    companion object {
        const val INTERVAL_MS = 30_000L
        const val GIVE_UP_MS = 60_000L
        const val FRESH_MS = 15_000L
    }
}

fun rangeText(number: Int, fix: Fix?, now: Long): String =
    if (fix == null || now - fix.at > RangeTest.FRESH_MS) {
        "RANGE $number NOFIX"
    } else {
        String.format(
            Locale.ROOT, "RANGE %d %.5f,%.5f %dm", number, fix.latitude, fix.longitude, fix.accuracy.roundToInt(),
        )
    }

private val RANGE_TEXT = Regex("RANGE \\d+ (NOFIX|-?\\d+\\.\\d{5},-?\\d+\\.\\d{5} \\d+m)")

/** Such a message must not be sent again later: the position would look current. */
fun isRangeText(text: String) = RANGE_TEXT.matches(text)
