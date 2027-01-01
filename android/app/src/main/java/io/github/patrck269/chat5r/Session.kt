package io.github.patrck269.chat5r

import kotlin.math.roundToLong

enum class Status { QUEUED, SENDING, SENT, DELIVERED, FAILED }

enum class Failure {
    NOACK, BUSY, BADCALL, TOOLONG, REFUSED,
    RADIO_BUSY,         // !ERR QFULL for longer than any transmission takes
    NO_REPLY,           // the radio never answered the command: it may have sent it or not
    NO_RESULT,          // accepted, but neither !ACK nor !FAIL came
    DISCONNECTED,       // never handed to the radio
    DISCONNECTED_SENT,  // handed over, result unknown
    OTHER_RADIO,        // written for one radio, another one is connected now
    WITHDRAWN,          // taken back before the radio got it
    APP_CLOSED,
}

/**
 * A message or ping (text null) to [peer]; [row] is its row in the history. [latest] gives the text
 * anew, for the time in ms, whenever the message is handed to the radio.
 */
class Outgoing(val row: Long, val peer: String, text: String?, private val latest: ((Long) -> String)? = null) {
    var text = text
        private set
    var id = -1                 // the radio's number for it, once accepted
    var delivered = false       // an earlier attempt turned out to have arrived
    var repeated = false        // the user has sent it again since
    var withdrawn = false

    fun renew(now: Long) {
        if (latest != null) text = latest.invoke(now)
    }

    val kind get() = if (text == null) "ping" else if (peer == CQ) "cq" else "direct"

    val command: String
        get() = when {
            text == null -> "!PING $peer"
            peer == CQ -> "!CQ $text"
            else -> "!SEND $peer $text"
        }
}

/**
 * The conversation with one radio: identification, one command at a time, one message on air at
 * a time, retries and timeouts. No threads and no clock of its own: every call passes the time
 * in ms and must come from the same thread.
 */
class Session(private val out: Out) {
    interface Out {
        fun write(line: String)

        /** The radio went silent: close and open the port. The session already counts it as down. */
        fun reopen()
        fun ready(info: Line.Info)
        fun wrongVersion(info: Line.Info)
        fun status(row: Long, status: Status, failure: Failure?)
        fun pong(row: Long, from: String)
        fun received(msg: Line.Msg)

        /** The phone's local time when the session's clock shows [at], in ms since midnight. */
        fun timeOfDay(at: Long): Long

        /**
         * Number of the device whose computer or phone gives the radio its time of day; the
         * radio's own number when it is this phone. Null: nobody any more. Not repeated while the
         * same, and forgotten when the link goes down.
         */
        fun timeFrom(device: Int?)

        /** For diagnosis; never contains texts or positions. */
        fun log(event: String)
    }

    private sealed interface Command
    private data object Identify : Command
    private data object Probe : Command
    private data object AskClock : Command
    private data object AskTime : Command
    private class SetTime(val timeOfDay: Long) : Command
    private class AdjustTime(val ms: Long, val trip: Long) : Command
    private data object AskSpeed : Command
    private class SetSpeed(val speed: String) : Command
    private class Send(val message: Outgoing) : Command

    private var up = false
    private var ready = false
    private var address: String? = null
    private var repeater = false
    private var lastLineAt = 0L

    private var command: Command? = null
    private var commandAt = 0L
    private var identifyTries = 0

    private var clock: Line.Clock? = null       // the radio's last answer to !CLOCK
    private var clockAt = 0L

    /** The radio said [radio] as its time of day, [trip] ms after it was asked at [askedAt]. */
    private class Reading(val askedAt: Long, val trip: Long, val radio: Long)

    // The radio's time of day, kept on the phone's as in section 4.1 of the protocol.
    private var timeDueAt = 0L
    private var timeRounds = 0                  // completed in this connection
    private var timeOlder = false               // the radio takes the time, but does not tell or adjust it
    private var timeOff = false                 // leave it alone until the next connection
    private var timeUnanswered = 0              // commands for it, since the cable was last plugged in
    private var timeMissing = false             // the radio does not know the time of day
    private var timeGiven = false               // in this round
    private var readings = 0
    private var bestReading: Reading? = null
    private var timeSetAt = 0L
    private var timeOffset = 0L                 // time of day minus session time when it was set
    private var timeSource: Int? = null         // in the radio's last answer
    private var timeFrom: Int? = null           // as last reported

    private enum class Legacy { UNSURE, CONFIRMED, FAILED }

    private var legacyWanted = false            // by a range test
    private var legacy = Legacy.UNSURE
    private var speed: String? = null           // the radio's last answer in this connection
    private var speedBefore: String? = null     // to be put back after the range test
    private var speedUnanswered = 0

    /** The radio did not confirm legacy speed. Nothing is sent until [releaseLegacy]. */
    val legacyFailed get() = legacyWanted && legacy == Legacy.FAILED

    private val queue = ArrayDeque<Outgoing>()
    private var retryAt = 0L
    private var refusedSince: Long? = null

    private var onAir: Outgoing? = null
    private var onAirAt = 0L

    /** Messages given up on whose result may still come, by radio message id. */
    private val overdue = HashMap<Int, Outgoing>()

    val waiting get() = queue.isNotEmpty() || onAir != null

    /** Address of the connected radio; null while none is ready. */
    val radio get() = address.takeIf { ready }

    /** When the last radio was lost; only meaningful while [radio] is null. */
    var lostAt = 0L
        private set

    /** Still waiting, or handed to the radio without a result yet. */
    fun pending(message: Outgoing) =
        onAir === message || (command as? Send)?.message === message || message in queue

    /** Drops a message the radio does not have yet; one it has takes its course. */
    fun withdraw(message: Outgoing) {
        message.withdrawn = true
        if (queue.remove(message)) {
            refusedSince = null
            finish(message, Status.FAILED, Failure.WITHDRAWN)
        }
    }

    /** From now on messages only go out in legacy speed. */
    fun requireLegacy() {
        legacyWanted = true
        legacy = Legacy.UNSURE
        speedUnanswered = 0
    }

    /** Puts the radio's speed back, unless the radio is gone: it stays as it is then. */
    fun releaseLegacy(now: Long) {
        legacyWanted = false
        if (!ready) speedBefore = null
        pump(now)
    }

    fun linkUp(now: Long) {
        up = true
        identifyTries = 0
        identify(now)
    }

    fun linkDown(now: Long) {
        if (up) timeUnanswered = 0
        down(now)
    }

    private fun down(now: Long) {
        if (ready) lostAt = now
        up = false
        ready = false
        timeFrom = null
        speed = null                // it may restart meanwhile, and then has its own again
        if (legacy == Legacy.CONFIRMED) legacy = Legacy.UNSURE
        if (!legacyWanted) speedBefore = null
        (command as? Send)?.let { finish(it.message, Status.FAILED, Failure.NO_REPLY) }
        command = null
    }

    fun submit(message: Outgoing, now: Long) {
        overdue.values.forEach { if (it.row == message.row) it.repeated = true }
        if (!ready) {
            finish(message, Status.FAILED, Failure.DISCONNECTED)
            return
        }
        queue.addLast(message)
        pump(now)
    }

    fun line(text: String, now: Long) {
        if (!up) return
        lastLineAt = now
        val line = Line.parse(text)
        val current = command
        when (line) {
            is Line.Info -> if (current == Identify) identified(line, now)
            is Line.Repeater -> {
                repeater = line.on
                if (current == Probe) command = null
            }
            is Line.Clock -> if (current == AskClock) {
                compareClock(line, now)
                probe(now)              // tells whether it is on a repeater channel
            }
            is Line.TimeOfDay -> if (current == AskTime) {
                command = null
                timeRead(line, now)
            }
            is Line.Ok -> when (current) {
                is SetTime -> {
                    command = null
                    val s = current.timeOfDay / 1000
                    val shown = listOf(s / 3600, s / 60 % 60, s % 60).joinToString(":") { "$it".padStart(2, '0') }
                    out.log("radio's time of day set to $shown")
                    timeMissing = false
                    timeGiven = true
                    if (timeOlder) endTimeRound(now)
                }
                is AdjustTime -> {
                    command = null
                    out.log("radio's time of day put right by ${current.ms} ms, round trip ${current.trip} ms")
                    // Of two computers the one with the lower device number counts; the radio says OK all the same.
                    val own = address?.substringAfterLast('-')?.toIntOrNull()
                    reportTimeFrom(timeSource?.takeIf { own != null && it < own } ?: own)
                    endTimeRound(now)
                }
                else -> {}
            }
            is Line.Speed -> if (current == AskSpeed || current is SetSpeed) {
                command = null
                speed = line.name
                speedUnanswered = 0
                out.log("radio's speed is ${line.name}")
                if (legacyWanted && current == AskSpeed) speedBefore = line.name
                if (legacyWanted && current is SetSpeed && current.speed == LEGACY) {
                    legacy = if (line.name == LEGACY) Legacy.CONFIRMED else Legacy.FAILED
                }
            }
            is Line.Queued -> if (current is Send) {
                command = null
                refusedSince = null
                overdue.remove(line.id)
                onAir = current.message
                current.message.id = line.id
                onAirAt = now
                out.log("message ${current.message.row} queued as ${line.id}")
                if (!current.message.delivered) out.status(current.message.row, Status.SENDING, null)
            }
            is Line.Err -> when (current) {
                is Send -> {
                    command = null
                    refused(current.message, line.reason, now)
                }
                Probe -> command = null         // too old for !RPT, but it answers
                AskClock -> {
                    out.log("no clock: ${line.reason}")
                    probe(now)
                }
                AskTime -> {
                    command = null
                    timeOlder = true
                }
                is SetTime -> {
                    command = null
                    out.log("radio does not take the time of day: ${line.reason}")
                    timeOff = true
                }
                is AdjustTime -> {
                    command = null
                    out.log("radio does not adjust its time of day: ${line.reason}")
                    endTimeRound(now)
                }
                AskSpeed, is SetSpeed -> {
                    command = null
                    speedUnanswered = 0
                    out.log("radio does not take the speed command: ${line.reason}")
                    // Firmware that does not know the question has legacy speed only.
                    val legacyOnly = current == AskSpeed && line.reason == "BADCMD"
                    legacy = if (legacyOnly) Legacy.CONFIRMED else Legacy.FAILED
                }
                else -> {}
            }
            is Line.Ack -> result(line.id, Status.DELIVERED) { it.text != null && it.peer != CQ }
            is Line.Sent -> result(line.id, Status.SENT) { it.peer == CQ }
            is Line.Pong -> {
                val ping = find(line.id)?.takeIf { it.text == null }
                if (ping != null) out.pong(ping.row, line.from)
                result(line.id, Status.DELIVERED) { it.text == null && it.peer != CQ }
            }
            is Line.Fail -> find(line.id)?.let {
                settled(it)
                // After a second attempt only success of the first still matters.
                if (!it.repeated) finish(it, Status.FAILED, if (line.reason == "BUSY") Failure.BUSY else Failure.NOACK)
            }
            is Line.Msg -> out.received(line)
            is Line.Other -> {}
        }
        pump(now)
    }

    fun tick(now: Long) {
        if (!ready && waiting && now - lostAt >= DISCONNECT_MS) {
            abandon(Failure.DISCONNECTED, Failure.DISCONNECTED_SENT)
        }
        if (!up) return
        if (timeFrom != null && now - timeSetAt >= TIME_VALID_MS) reportTimeFrom(null)
        when (val current = command) {
            null -> {}
            Identify -> if (now - commandAt >= IDENTIFY_MS) {
                if (identifyTries < IDENTIFY_TRIES) identify(now) else restart(now)
                return
            }
            else -> if (now - commandAt >= REPLY_MS) {
                if (legacyWanted && (command == AskSpeed || command is SetSpeed) && ++speedUnanswered >= SPEED_TRIES) {
                    out.log("radio does not answer the speed command")
                    legacy = Legacy.FAILED
                }
                if (current == AskTime || current is SetTime || current is AdjustTime) timeUnanswered++
                restart(now)
                return
            }
        }
        if (!ready) return
        if (now - onAirAt >= resultLimit()) giveUp(Failure.NO_RESULT)
        if (command == null && now - lastLineAt >= PROBE_MS) probe(now)
        pump(now)
    }

    private fun identify(now: Long) {
        identifyTries++
        run(Identify, now)
        out.write("")               // ends whatever an interrupted write left in the radio
        out.write("!INFO")
    }

    private fun probe(now: Long) {
        run(Probe, now)
        out.write("!RPT")
    }

    private fun run(c: Command, now: Long) {
        command = c
        commandAt = now
    }

    private fun identified(info: Line.Info, now: Long) {
        command = null
        if (info.firmware != "Chat5R" || info.protocol != PROTOCOL_VERSION) {
            up = false
            out.wrongVersion(info)
            return
        }
        if (address != null && address != info.address) {
            abandon(Failure.OTHER_RADIO, Failure.DISCONNECTED_SENT)
            overdue.clear()
            clock = null
            legacyWanted = false        // the range test ends, and this radio's speed is its own
            speedBefore = null
        }
        // The K1 often loses USB while it transmits, and the result with it. If it is still busy
        // with this message, it refuses the next one for now.
        giveUp(Failure.DISCONNECTED_SENT)
        address = info.address
        ready = true
        refusedSince = null
        retryAt = 0
        timeDueAt = now
        timeRounds = 0
        timeOlder = false
        timeOff = timeUnanswered >= TIME_TRIES
        if (timeOff) out.log("radio does not answer about its time of day, left alone until it is plugged in again")
        timeGiven = false
        timeMissing = false
        dropReadings()
        out.ready(info)
        run(AskClock, now)
        out.write("!CLOCK")
    }

    /**
     * The shared clock never steps back by more than 2 s, the most it is adjusted at once. One that
     * did belongs to a radio that has restarted.
     */
    private fun compareClock(new: Line.Clock, now: Long) {
        val passed = now - clockAt
        val restarted = clock.let { it != null && new.ms < it.ms + passed - passed / 100 - 3_000 }
        out.log("radio clock ${new.ms} synced ${new.synced}" + if (restarted) ", radio has restarted" else "")
        // Its results are gone, and it numbers messages anew, also ones that are not from here.
        if (restarted) overdue.clear()
        clock = new
        clockAt = now
    }

    /**
     * The next command of a round that puts the radio's time of day right: give it the time if it
     * has none, ask for its time [READINGS] times, adjust it. Only while no message is there.
     */
    private fun keepTime(now: Long) {
        if (!timeDue(now)) return
        val best = bestReading
        if (timeOlder || timeMissing) {
            setTime(now)
        } else if (best == null || readings < READINGS) {
            run(AskTime, now)
            out.write("!CLOCK TOD")
        } else {
            adjustTime(best, now)
        }
    }

    /** The radio's clock drifts, and the phone's jumps: set by hand, another time zone, daylight saving. */
    private fun timeDue(now: Long): Boolean {
        if (timeOff) return false
        if (now >= timeDueAt) return true
        val jump = (out.timeOfDay(now) - now - timeOffset).mod(DAY_MS)
        if (jump !in TIME_JUMP_MS..DAY_MS - TIME_JUMP_MS) return false
        timeDueAt = now
        return true
    }

    private fun setTime(now: Long) {
        val time = out.timeOfDay(now)
        run(SetTime(time), now)
        out.write("!CLOCK TOD $time")
        timeSetAt = now
        timeOffset = time - now
    }

    private fun timeRead(line: Line.TimeOfDay, now: Long) {
        timeSource = line.source
        if (line.ms == null) {
            dropReadings()
            timeMissing = true
            if (timeGiven) {
                out.log("radio does not keep the time of day")
                endTimeRound(now)
            }
            return
        }
        readings++
        val trip = now - commandAt
        if (bestReading.let { it == null || trip < it.trip }) bestReading = Reading(commandAt, trip, line.ms)
    }

    /** The radio read its clock about halfway between question and answer. */
    private fun adjustTime(best: Reading, now: Long) {
        timeSetAt = now
        timeOffset = out.timeOfDay(now) - now       // the phone's clock may have jumped since the reading
        val half = DAY_MS / 2
        val behind = timeOffset + best.askedAt + best.trip / 2.0 - best.radio
        val ms = ((behind + half).mod(DAY_MS.toDouble()) - half).roundToLong()
        run(AdjustTime(ms, best.trip), now)
        out.write("!CLOCK BY $ms")
    }

    private fun endTimeRound(now: Long) {
        timeDueAt = if (timeOlder) Long.MAX_VALUE else now + TIME_WAITS.getOrElse(timeRounds) { TIME_REPEAT_MS }
        timeRounds++
        timeUnanswered = 0
        timeGiven = false
        dropReadings()
    }

    private fun dropReadings() {
        readings = 0
        bestReading = null
    }

    private fun reportTimeFrom(device: Int?) {
        if (device == timeFrom) return
        timeFrom = device
        out.timeFrom(device)
    }

    private fun askSpeed(now: Long) {
        run(AskSpeed, now)
        out.write("!SPEED")
    }

    private fun setSpeed(speed: String, now: Long) {
        run(SetSpeed(speed), now)
        out.write("!SPEED $speed")
    }

    /**
     * Brings the radio to the speed it should have; false while messages have to wait for that. A
     * message on air is not affected: the radio fixes its speed when it accepts it.
     */
    private fun speedSettled(now: Long): Boolean {
        val before = speedBefore
        if (legacyWanted) {
            if (legacy == Legacy.UNSURE) if (before == null) askSpeed(now) else setSpeed(LEGACY, now)
            return legacy == Legacy.CONFIRMED
        }
        speedBefore = null
        if (before == null || before == speed) return true
        setSpeed(before, now)
        return false
    }

    private fun restart(now: Long) {
        down(now)
        out.reopen()
    }

    private fun pump(now: Long) {
        if (!ready || command != null || !speedSettled(now) || onAir != null || now < retryAt) return
        if (queue.isEmpty()) {
            keepTime(now)
            return
        }
        dropReadings()              // too old once the message is done
        val message = queue.removeFirst()
        message.renew(now)
        run(Send(message), now)
        out.log("message ${message.row} (${message.kind}) handed over")
        out.write(message.command)
    }

    private fun refused(message: Outgoing, reason: String, now: Long) {
        out.log("message ${message.row} refused: $reason")
        if (reason == "QFULL" && message.withdrawn) {
            finish(message, Status.FAILED, Failure.WITHDRAWN)
            return
        }
        if (reason == "QFULL") {
            // the radio's own TIME frame, or a message typed on its keypad
            val since = refusedSince ?: now.also { refusedSince = it }
            if (now - since < resultLimit()) {
                queue.addFirst(message)
                retryAt = now + QFULL_RETRY_MS
                return
            }
            refusedSince = null
            finish(message, Status.FAILED, Failure.RADIO_BUSY)
            return
        }
        val failure = when (reason) {
            "BADCALL" -> Failure.BADCALL
            "TOOLONG" -> Failure.TOOLONG
            else -> Failure.REFUSED
        }
        finish(message, Status.FAILED, failure)
    }

    private fun find(id: Int) = onAir?.takeIf { it.id == id } ?: overdue[id]

    private fun settled(message: Outgoing) {
        if (message === onAir) onAir = null else overdue.remove(message.id)
    }

    /** Stops waiting for the result of the message on air. If it still comes, it counts. */
    private fun giveUp(failure: Failure) {
        val message = onAir ?: return
        onAir = null
        overdue[message.id] = message
        finish(message, Status.FAILED, failure)
    }

    private fun result(id: Int, status: Status, fits: (Outgoing) -> Boolean) {
        val message = find(id)?.takeIf(fits) ?: return
        settled(message)
        finish(message, status, null)
        // A late result can overtake a second attempt at the same message.
        queue.removeAll { it.row == message.row }
        (command as? Send)?.message?.let { if (it.row == message.row) it.delivered = true }
        onAir?.let { if (it.row == message.row) it.delivered = true }
    }

    private fun finish(message: Outgoing, status: Status, failure: Failure?) {
        if (status == Status.FAILED && message.delivered) return
        val id = if (message.id >= 0) " as ${message.id}" else ""
        out.log("message ${message.row} (${message.kind})$id settled: $status" + (failure?.let { " $it" } ?: ""))
        out.status(message.row, status, failure)
    }

    private fun abandon(queued: Failure, sent: Failure) {
        giveUp(sent)
        while (queue.isNotEmpty()) finish(queue.removeFirst(), Status.FAILED, queued)
    }

    /**
     * Longest time the radio can spend on one message: four attempts, each with up to 10 s of
     * waiting for a clear channel (60 s on a repeater), and the pauses between them.
     */
    private fun resultLimit() = if (repeater) 330_000L else 90_000L

    companion object {
        const val IDENTIFY_MS = 1_500L
        const val IDENTIFY_TRIES = 3
        const val REPLY_MS = 5_000L
        const val PROBE_MS = 15_000L
        const val QFULL_RETRY_MS = 2_000L
        const val DISCONNECT_MS = 60_000L
        const val READINGS = 8
        const val TIME_REPEAT_MS = 5 * 60_000L
        const val TIME_JUMP_MS = 1_000L
        const val TIME_VALID_MS = 630_000L      // the radio takes a setting for nobody's after that
        const val TIME_TRIES = 2
        private val TIME_WAITS = listOf(30_000L, 30_000L, 60_000L, 60_000L)     // the radio learns its clock's rate
        const val SPEED_TRIES = 2
    }
}
