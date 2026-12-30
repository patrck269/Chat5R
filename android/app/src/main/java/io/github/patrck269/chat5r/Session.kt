package io.github.patrck269.chat5r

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
    var delivered = false       // an earlier attempt turned out to have arrived
    var withdrawn = false

    fun renew(now: Long) {
        if (latest != null) text = latest.invoke(now)
    }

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
    }

    private sealed interface Command
    private data object Identify : Command
    private data object Probe : Command
    private class Send(val message: Outgoing) : Command

    private var up = false
    private var ready = false
    private var address: String? = null
    private var repeater = false
    private var lastLineAt = 0L

    private var command: Command? = null
    private var commandAt = 0L
    private var identifyTries = 0

    private val queue = ArrayDeque<Outgoing>()
    private var retryAt = 0L
    private var refusedSince: Long? = null

    private var onAir: Outgoing? = null
    private var onAirId = 0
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

    fun linkUp(now: Long) {
        up = true
        identifyTries = 0
        identify(now)
    }

    fun linkDown(now: Long) {
        if (ready) lostAt = now
        up = false
        ready = false
        (command as? Send)?.let { finish(it.message, Status.FAILED, Failure.NO_REPLY) }
        command = null
    }

    fun submit(message: Outgoing, now: Long) {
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
            is Line.Queued -> if (current is Send) {
                command = null
                refusedSince = null
                overdue.remove(line.id)
                onAir = current.message
                onAirId = line.id
                onAirAt = now
                if (!current.message.delivered) out.status(current.message.row, Status.SENDING, null)
            }
            is Line.Err -> when (current) {
                is Send -> {
                    command = null
                    refused(current.message, line.reason, now)
                }
                Probe -> command = null         // too old for !RPT, but it answers
                else -> {}
            }
            is Line.Ack -> result(line.id, Status.DELIVERED) { it.text != null && it.peer != CQ }
            is Line.Sent -> result(line.id, Status.SENT) { it.peer == CQ }
            is Line.Pong -> {
                val ping = find(line.id)?.takeIf { it.text == null }
                if (ping != null) out.pong(ping.row, line.from)
                result(line.id, Status.DELIVERED) { it.text == null && it.peer != CQ }
            }
            is Line.Fail -> onAir?.takeIf { onAirId == line.id }?.let {
                onAir = null
                finish(it, Status.FAILED, if (line.reason == "BUSY") Failure.BUSY else Failure.NOACK)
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
        when (command) {
            null -> {}
            Identify -> if (now - commandAt >= IDENTIFY_MS) {
                if (identifyTries < IDENTIFY_TRIES) identify(now) else restart(now)
                return
            }
            else -> if (now - commandAt >= REPLY_MS) {
                restart(now)
                return
            }
        }
        if (!ready) return
        onAir?.takeIf { now - onAirAt >= resultLimit() }?.let {
            onAir = null
            overdue[onAirId] = it
            finish(it, Status.FAILED, Failure.NO_RESULT)
        }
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
        }
        address = info.address
        ready = true
        refusedSince = null
        retryAt = 0
        out.ready(info)
        probe(now)                  // tells whether it is on a repeater channel
    }

    private fun restart(now: Long) {
        linkDown(now)
        out.reopen()
    }

    private fun pump(now: Long) {
        if (!ready || command != null || onAir != null || queue.isEmpty() || now < retryAt) return
        val message = queue.removeFirst()
        message.renew(now)
        run(Send(message), now)
        out.write(message.command)
    }

    private fun refused(message: Outgoing, reason: String, now: Long) {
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

    private fun find(id: Int) = onAir?.takeIf { onAirId == id } ?: overdue[id]

    private fun result(id: Int, status: Status, fits: (Outgoing) -> Boolean) {
        val message = find(id)?.takeIf(fits) ?: return
        if (message === onAir) onAir = null else overdue.remove(id)
        finish(message, status, null)
        // A late result can overtake a second attempt at the same message.
        queue.removeAll { it.row == message.row }
        (command as? Send)?.message?.let { if (it.row == message.row) it.delivered = true }
        onAir?.let { if (it.row == message.row) it.delivered = true }
    }

    private fun finish(message: Outgoing, status: Status, failure: Failure?) {
        if (status == Status.FAILED && message.delivered) return
        out.status(message.row, status, failure)
    }

    private fun abandon(queued: Failure, sent: Failure) {
        onAir?.let {
            overdue[onAirId] = it
            finish(it, Status.FAILED, sent)
        }
        onAir = null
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
    }
}
