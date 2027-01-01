package io.github.patrck269.chat5r

import android.annotation.SuppressLint
import android.content.Context
import android.os.Handler
import android.os.HandlerThread
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log
import java.util.TimeZone

enum class Phase {
    NO_RADIO, DISCONNECTED, STOCK_FIRMWARE, NEEDS_PERMISSION, PERMISSION_REFUSED,
    CONNECTING, CONNECTED, NOT_ANSWERING, WRONG_VERSION,
}

/** What the screens and the notification show of a running range test. */
data class RangeRunning(val peer: String, val count: Int, val lastText: String)

/** Keeps the connection to the radio and moves messages between it and the [Store]. */
class Radio(private val app: App, private val store: Store) : Session.Out {
    /** [timeFrom]: the device whose computer or phone gives the radio its time of day, if any. */
    data class State(val phase: Phase, val address: String? = null, val timeFrom: Int? = null)

    private val thread = HandlerThread("radio").apply { start() }
    val handler = Handler(thread.looper)
    private val main = Handler(Looper.getMainLooper())

    /** Readable from any thread. */
    @Volatile var state = State(Phase.NO_RADIO)
        private set

    /** Readable from any thread, null when no range test runs. */
    @Volatile var rangeRunning: RangeRunning? = null
        private set

    /** Why the last range test ended by itself, until the user has seen it. */
    @Volatile var rangeStopped: RangeStop? = null
        private set

    /** Main thread only: called after any change of the above or the history. */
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
    private var range: RangeTest? = null
    private val gps = Gps(app, thread.looper)
    private val rangeMemory = app.getSharedPreferences("range", Context.MODE_PRIVATE)

    private val wakeLock = app.getSystemService(PowerManager::class.java)
        .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "Chat5R:radio")
        .apply { setReferenceCounted(false) }

    fun start() {
        handler.post {
            store.failUnfinished()
            recallRangeStop()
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
            if (m != null && m.canResend && store.requeue(id, System.currentTimeMillis())) {
                submit(Outgoing(id, m.peer, m.text))
            }
        }
    }

    fun markRead(peer: String) {
        handler.post {
            if (store.markRead(peer)) changed()
        }
    }

    // ---- range test ----

    /** The app is in front and [locationProblem] found nothing. */
    fun startRange(peer: String) {
        handler.post {
            val address = session.radio
            if (range != null || address == null) return@post
            val test = RangeTest(peer, address, session, rangeHistory(peer), now())
            range = test
            gps.start { test.fix = it }
            keepAwake()
            setRangeStopped(null)
            rememberRangeStop(RangeStop.APP_CLOSED)     // true if nothing else is written until the next start
            stepRange()
            if (!RadioService.start(app)) endRange(RangeStop.NOT_ALLOWED)
        }
    }

    /** [reason] null = the user did it. */
    fun stopRange(reason: RangeStop? = null) {
        handler.post { endRange(reason) }
    }

    fun dismissRangeStopped() {
        handler.post {
            if (rangeStopped == null) return@post
            setRangeStopped(null)
            rememberRangeStop(null)
            changed()
        }
    }

    private fun stepRange() {
        val test = range ?: return
        val reason = locationProblem(app) ?: test.tick(now())
        if (reason != null) {
            endRange(reason)
            return
        }
        val running = RangeRunning(test.peer, test.count, test.lastText ?: "")
        if (running == rangeRunning) return
        rangeRunning = running
        changed()
    }

    private fun endRange(reason: RangeStop?) {
        val test = range ?: return
        Log.i(TAG, "range test ended: ${reason ?: "by the user"}")
        range = null
        rangeRunning = null
        gps.stop()
        test.stop(now())
        keepAwake()
        rememberRangeStop(reason)
        setRangeStopped(reason)
        changed()
    }

    private fun setRangeStopped(reason: RangeStop?) {
        rangeStopped = reason
        if (reason == null) app.notifications.cancelRangeStopped()
        else if (!app.inFront) app.notifications.showRangeStopped(reason)
    }

    private fun rememberRangeStop(reason: RangeStop?) =
        rangeMemory.edit().putString(RANGE_STOPPED, reason?.name).apply()

    /** Android ends the app without a word when a permission is taken away. */
    private fun recallRangeStop() {
        val reason = rangeMemory.getString(RANGE_STOPPED, null)?.let(RangeStop::valueOf) ?: return
        val refused = reason == RangeStop.APP_CLOSED && locationProblem(app) == RangeStop.PERMISSION
        rangeStopped = if (refused) RangeStop.PERMISSION else reason
        changed()
    }

    private fun rangeHistory(peer: String) = object : RangeTest.History {
        override fun add(text: String) = store.addOutgoing(peer, text, System.currentTimeMillis())
        override fun update(row: Long, text: String) = store.setText(row, text)
    }

    // ---- connection ----

    /** The K1 goes silent when the phone sleeps through its data; a range test has its own times. */
    @SuppressLint("WakelockTimeout")
    private fun keepAwake() {
        if (port != null || range != null) wakeLock.acquire() else wakeLock.release()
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
        keepAwake()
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
        keepAwake()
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
        stepRange()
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
        if (port == null && !opening && !keepingService && !session.waiting && range == null) return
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
        endRange(RangeStop.OTHER_RADIO)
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

    override fun timeOfDay(at: Long) = timeOfDay(System.currentTimeMillis() - now() + at, TimeZone.getDefault())

    override fun timeFrom(device: Int?) {
        state = state.copy(timeFrom = device)
        changed()
    }

    override fun log(event: String) {
        Log.i(TAG, event)
    }

    private companion object {
        const val TAG = "Chat5R"
        const val RANGE_STOPPED = "stopped"
        const val TICK_MS = 500L
        const val REOPEN_MS = 500L
        const val RETRY_MS = 5_000L
        const val SILENT_LIMIT = 2                  // opened this often without an answer: say so
        const val KEEP_SERVICE_MS = 5 * 60_000L     // wait this long for the cable to come back
    }
}
