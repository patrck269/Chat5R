package io.github.patrck269.chat5r

import android.annotation.SuppressLint
import android.content.Context
import android.os.Handler
import android.os.HandlerThread
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log

enum class Phase {
    NO_RADIO, DISCONNECTED, STOCK_FIRMWARE, NEEDS_PERMISSION, PERMISSION_REFUSED,
    CONNECTING, CONNECTED, NOT_ANSWERING, WRONG_VERSION,
}

/** Keeps the connection to the radio and moves messages between it and the [Store]. */
class Radio(private val app: App, private val store: Store) : Session.Out {
    data class State(val phase: Phase, val address: String? = null)

    private val thread = HandlerThread("radio").apply { start() }
    val handler = Handler(thread.looper)
    private val main = Handler(Looper.getMainLooper())

    /** Readable from any thread. */
    @Volatile var state = State(Phase.NO_RADIO)
        private set

    /** Main thread only: called after any change of [state] or the history. */
    val observers = LinkedHashSet<() -> Unit>()

    // Everything below belongs to the radio thread.
    private lateinit var source: PortSource
    private val session = Session(this)
    private val splitter = LineSplitter { session.line(it, now()) }
    private var port: RadioPort? = null
    private var link = 0                    // counts opened ports: callbacks of closed ones are ignored
    private var openAt = 0L
    private var silentOpens = 0
    private var wrongVersion = false
    private var unpluggedAt: Long? = null
    private var asked = false               // for USB permission, since it was plugged in
    private var ticking = false

    private val wakeLock = app.getSystemService(PowerManager::class.java)
        .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "Chat5R:radio")
        .apply { setReferenceCounted(false) }

    fun start() {
        handler.post {
            store.failUnfinished()
            useSource(app.createPorts(handler))
        }
    }

    /** Radio thread. */
    fun useSource(ports: PortSource) {
        closePort()
        source = ports
        ports.start { sync() }
        sync()
    }

    /** The app came to the front: look again and catch up on what the background does not allow. */
    fun refresh() {
        handler.post {
            sync()
            if (port != null) RadioService.start(app)
            if (state.phase == Phase.NEEDS_PERMISSION && !asked) {
                asked = true
                source.requestPermission()
            }
        }
    }

    fun requestPermission() {
        handler.post {
            if (source.presence() != Presence.READY) source.requestPermission()
            sync()
        }
    }

    /** [text] null = ping. */
    fun send(peer: String, text: String?) {
        handler.post {
            submit(Outgoing(store.addOutgoing(peer, text, System.currentTimeMillis()), peer, text))
        }
    }

    fun resend(id: Long) {
        handler.post {
            val m = store.message(id)
            if (m != null && !m.ping && store.requeue(id, System.currentTimeMillis())) {
                submit(Outgoing(id, m.peer, m.text))
            }
        }
    }

    fun markRead(peer: String) {
        handler.post {
            if (store.markRead(peer)) changed()
        }
    }

    private fun submit(message: Outgoing) {
        session.submit(message, now())
        changed()
    }

    private fun now() = SystemClock.elapsedRealtime()

    private fun sync() {
        val presence = source.presence()
        if (presence != Presence.READY) {
            if (port != null) unplugged()
            if (presence == Presence.NONE) asked = false
            wrongVersion = false
            silentOpens = 0
            openAt = 0
            setPhase(
                when (presence) {
                    Presence.STOCK_FIRMWARE -> Phase.STOCK_FIRMWARE
                    Presence.NEEDS_PERMISSION -> Phase.NEEDS_PERMISSION
                    Presence.PERMISSION_REFUSED -> Phase.PERMISSION_REFUSED
                    else -> if (unpluggedAt != null) Phase.DISCONNECTED else Phase.NO_RADIO
                }
            )
        } else if (port == null && !wrongVersion && now() >= openAt) {
            openPort()
        }
        startTicking()
    }

    @SuppressLint("WakelockTimeout")        // the K1 goes silent when the phone sleeps through its data
    private fun openPort() {
        unpluggedAt = null
        val current = ++link
        val opened = source.open(object : RadioPort.Listener {
            override fun onData(data: ByteArray) {
                handler.post { if (current == link) splitter.feed(data) }
            }

            override fun onClosed() {
                handler.post { if (current == link) lost() }
            }
        })
        port = opened
        if (opened == null) {
            notAnswering()
            return
        }
        wakeLock.acquire()
        if (silentOpens < SILENT_LIMIT) setPhase(Phase.CONNECTING)
        RadioService.start(app)
        splitter.reset()
        session.linkUp(now())
    }

    private fun closePort() {
        link++
        port?.close()
        port = null
        session.linkDown(now())
        wakeLock.release()
    }

    private fun unplugged() {
        closePort()
        unpluggedAt = now()
    }

    /** The port died. Usually the cable was pulled, and the system says so a moment later. */
    private fun lost() {
        closePort()
        openAt = now() + REOPEN_MS
        if (source.presence() != Presence.READY) unpluggedAt = now() else setPhase(Phase.CONNECTING)
        sync()
    }

    private fun notAnswering() {
        silentOpens++
        openAt = now() + if (silentOpens < SILENT_LIMIT) REOPEN_MS else RETRY_MS
        setPhase(if (silentOpens < SILENT_LIMIT) Phase.CONNECTING else Phase.NOT_ANSWERING)
    }

    private val tick = Runnable {
        ticking = false
        session.tick(now())
        unpluggedAt?.let {
            if (now() - it >= KEEP_SERVICE_MS) RadioService.stop(app)
        }
        sync()
    }

    /** Runs only while there is something to time. */
    private fun startTicking() {
        if (ticking) return
        val opening = source.presence() == Presence.READY && !wrongVersion
        val keepingService = unpluggedAt.let { it != null && now() - it < KEEP_SERVICE_MS }
        if (port == null && !opening && !keepingService && !session.waiting) return
        ticking = true
        handler.postDelayed(tick, TICK_MS)
    }

    private fun setPhase(phase: Phase, address: String? = null) {
        val new = State(phase, address)
        if (new == state) return
        Log.i(TAG, "$phase")
        state = new
        changed()
    }

    private fun changed() {
        main.post { observers.toList().forEach { it() } }
    }

    // ---- Session.Out ----

    override fun write(line: String) {
        if (port?.write(encodeLine(line)) == false) {
            val current = link
            handler.post { if (current == link) lost() }
        }
    }

    override fun reopen() {
        Log.w(TAG, "radio is silent, reopening the port")
        closePort()
        notAnswering()
    }

    override fun ready(info: Line.Info) {
        silentOpens = 0
        setPhase(Phase.CONNECTED, info.address)
    }

    override fun wrongVersion(info: Line.Info) {
        wrongVersion = true
        closePort()
        setPhase(Phase.WRONG_VERSION)
        RadioService.stop(app)
    }

    override fun status(row: Long, status: Status, failure: Failure?) {
        store.setStatus(row, status, failure)
        changed()
    }

    override fun pong(row: Long, from: String) {
        store.addAnswer(row, from)
        changed()
    }

    override fun received(msg: Line.Msg) {
        val peer = if (msg.to == CQ) CQ else msg.from
        store.addReceived(peer, msg.from, msg.text, System.currentTimeMillis())
        if (!app.inFront) app.notifications.showMessages(peer, store.unread(peer))
        changed()
    }

    private companion object {
        const val TAG = "Chat5R"
        const val TICK_MS = 500L
        const val REOPEN_MS = 500L
        const val RETRY_MS = 5_000L
        const val SILENT_LIMIT = 2                  // opened this often without an answer: say so
        const val KEEP_SERVICE_MS = 5 * 60_000L     // wait this long for the cable to come back
    }
}
