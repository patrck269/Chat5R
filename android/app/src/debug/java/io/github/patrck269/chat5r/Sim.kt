package io.github.patrck269.chat5r

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.SystemClock
import android.util.Log

/**
 * The simulated radio replaces the USB port after the first command from adb, until the app's
 * process ends or `off`:
 *
 *   adb shell am broadcast -n io.github.patrck269.chat5r/.SimReceiver --es do plug
 *
 * do = plug | other | unplug | stock | locked | refuse | silent | busy | off | msg | cq |
 *      drops | restarts | steady | older | settable | newer | mute | lead | fast | legacy | stuck
 * other plugs in a second radio with another address.
 * drops: from now on every transmission interrupts USB for 1.3 s, as a K1's own signal does;
 * restarts: the radio also restarts then; steady ends both.
 * older: firmware that does not know !CLOCK TOD and !SPEED; settable: it only takes the time of day;
 * newer: it also tells and adjusts it; mute: it gives no answer when asked for it.
 * lead: the station --es from has a computer's time, which this radio follows if its number is lower.
 * fast, legacy: the speed is chosen on the radio's keypad; stuck: it stays fast whatever the app says.
 * msg and cq make a station write: --es from N0CALL-5 --es text "hello"
 */
class SimReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val app = context.applicationContext as DebugApp
        val action = intent.getStringExtra("do") ?: return
        val from = intent.getStringExtra("from") ?: "N0CALL-5"
        val text = intent.getStringExtra("text") ?: "hello"
        app.radio.handler.post { app.simulate(action, from, text) }
    }
}

class DebugApp : App() {
    private lateinit var usb: PortSource
    private var sim: SimPorts? = null

    override fun createPorts(handler: Handler): PortSource = super.createPorts(handler).also { usb = it }

    fun simulate(action: String, from: String, text: String) {
        Log.i("Chat5R", "simulated radio: $action")
        if (action == "off") {
            sim = null
            radio.useSource(usb)
            return
        }
        val ports = sim ?: SimPorts(radio.handler).also {
            sim = it
            radio.useSource(it)
        }
        when (action) {
            "plug", "other" -> {
                ports.radio.address = if (action == "plug") SimRadio.ADDRESS else SimRadio.OTHER_ADDRESS
                ports.set(Presence.READY)
            }
            "unplug" -> ports.set(Presence.NONE)
            "stock" -> ports.set(Presence.STOCK_FIRMWARE)
            "locked" -> ports.set(Presence.NEEDS_PERMISSION)
            "refuse" -> ports.set(Presence.PERMISSION_REFUSED)
            "silent" -> ports.radio.goSilent()
            "busy" -> ports.radio.sendTime()
            "msg" -> ports.radio.receive(from, ports.radio.address, text)
            "cq" -> ports.radio.receive(from, CQ, text)
            "drops", "restarts" -> {
                ports.drops = true
                ports.restarts = action == "restarts"
            }
            "steady" -> ports.drops = false
            "older", "settable", "newer", "mute" -> {
                ports.radio.older = action == "older"
                ports.radio.settable = action == "settable"
                ports.radio.mute = action == "mute"
            }
            "lead" -> ports.radio.follow(from.substringAfterLast('-').toInt())
            "fast", "legacy", "stuck" -> {
                ports.radio.speed = if (action == "legacy") LEGACY else SimRadio.FAST
                ports.radio.speedStuck = action == "stuck"
            }
        }
    }
}

class SimPorts(private val handler: Handler) : PortSource {
    val radio = SimRadio(handler, ::transmitting)
    var drops = false
    var restarts = false
    private var presence = Presence.NONE
    private var onChange: () -> Unit = {}

    fun set(new: Presence) {
        presence = new
        onChange()
    }

    private fun transmitting() {
        if (!drops) return
        handler.postDelayed({
            Log.i("Chat5R", "simulated radio: USB lost" + if (restarts) ", restarting" else "")
            if (restarts) radio.restart()
            set(Presence.NONE)
            handler.postDelayed({ set(Presence.READY) }, 1_300)
        }, 800)
    }

    override fun start(onChange: () -> Unit) {
        this.onChange = onChange
    }

    override fun presence() = presence

    override fun requestPermission() = set(Presence.READY)

    override fun open(listener: RadioPort.Listener): RadioPort = radio.also { it.connect(listener) }
}

/**
 * Answers like a K1 (core/c5r_line.c, core/c5r_link.c): one outgoing message at a time, results
 * seconds later. How a message ends depends on the device number it goes to: 7 never answers,
 * 9 finds the channel busy, 8 needs retries, all others confirm.
 */
class SimRadio(private val handler: Handler, private val onTransmit: () -> Unit) : RadioPort {
    private val input = LineSplitter(::command)
    var address = ADDRESS
    private var listener: RadioPort.Listener? = null
    private var silent = false
    private var busy = false
    private var nextId = FIRST_ID
    private var nextReceived = 0
    private var starts = 0
    private var startedAt = clock()
    private var midnightAt: Long? = null        // null: does not know the time of day
    private var timeSource: Int? = null
    private var timeSetAt = 0L
    var older = false
    var settable = false
    var mute = false
    var speed = FAST
    var speedStuck = false

    fun connect(listener: RadioPort.Listener) {
        this.listener = listener
        silent = false
    }

    /** The K1's USB fault: nothing comes out until the port is opened again. */
    fun goSilent() {
        silent = true
    }

    /** Forgets what it was sending and numbers messages from the start again. */
    fun restart() {
        starts++
        startedAt = clock()
        midnightAt = null
        timeSource = null
        speed = FAST
        busy = false
        nextId = FIRST_ID
    }

    /** The TIME frame a radio sends by itself after power-on. */
    fun sendTime() {
        if (busy) return
        busy = true
        val id = nextId++ and 0xFF
        after(5_000) { finish("!SENT $id") }
    }

    fun receive(from: String, to: String, text: String) = emit("!MSG $from $to ${nextReceived++ and 0xFF} $text")

    override fun write(data: ByteArray): Boolean {
        handler.post { input.feed(data) }
        return true
    }

    override fun close() {
        listener = null
    }

    private fun command(line: String) {
        Log.i("Chat5R", "to simulated radio: $line")
        val p = line.split(' ', limit = 3)
        when (p[0]) {
            "!INFO" -> emit("!INFO Chat5R 2 K1 sim $address")
            "!RPT" -> emit("!RPT 0 0")
            "!CLOCK" -> clock(p.drop(1))
            "!SPEED" -> speed(p.getOrNull(1))
            "!CQ" -> queue { id -> after(1500) { finish("!SENT $id") } }
            "!SEND" -> queue { id ->
                when (p[1].substringAfterLast('-')) {
                    "7" -> after(16_000) { finish("!FAIL $id NOACK") }
                    "9" -> after(10_000) { finish("!FAIL $id BUSY") }
                    "8" -> after(12_000) { finish("!ACK $id") }
                    else -> after(1800) { finish("!ACK $id") }
                }
            }
            "!PING" -> queue { id ->
                if (p[1] == CQ) {
                    after(1500) { emit("!PONG $id N0CALL-5") }
                    after(3200) { emit("!PONG $id N0CALL-6") }
                    after(5100) { emit("!PONG $id N0CALL-PC-0") }
                    after(8500) { finish("!SENT $id") }
                } else if (p[1].endsWith("-7")) {
                    after(3500) { finish("!FAIL $id NOACK") }
                } else {
                    after(1500) { finish("!PONG $id ${p[1]}") }
                }
            }
            else -> emit("!ERR BADCMD")
        }
    }

    /** Runs 0.03 % fast, as a radio's may. */
    private fun clock() = SystemClock.elapsedRealtime().let { it + it * 3 / 10_000 }

    fun follow(device: Int) {
        if (device >= number()) return
        timeSource = device
        timeSetAt = clock()
    }

    private fun number() = address.substringAfterLast('-').toInt()

    private fun clock(args: List<String>) {
        val now = clock()
        val midnight = midnightAt
        val newer = !older && !settable
        val value = args.getOrNull(1)?.toLongOrNull()
        if (timeSource != null && now - timeSetAt >= 630_000) timeSource = null
        if (args.isEmpty()) {
            val minute = midnight?.let { " ${(now - it).mod(DAY_MS) / 60_000}" } ?: ""
            emit("!CLOCK ${now - startedAt} 0$minute")
        } else if (newer && args == listOf("TOD")) {
            val source = timeSource?.let { "${(now - timeSetAt + 89_999) / 90_000} $it ${if (it == number()) 0 else 1}" }
            if (!mute) emit("!CLOCK TOD ${midnight?.let { (now - it).mod(DAY_MS) } ?: "-"} ${source ?: "-"}")
        } else if (!older && args[0] == "TOD" && value != null && value in 0 until DAY_MS) {
            setTime(now - value, now)
            emit("!OK")
        } else if (newer && args[0] == "BY" && value != null && value in -DAY_MS / 2..DAY_MS / 2 && midnight != null) {
            setTime(midnight - value, now)
            emit("!OK")
        } else {
            emit("!ERR BADCMD")
        }
    }

    private fun setTime(midnight: Long, now: Long) {
        if (timeSource.let { it != null && it < number() }) return
        midnightAt = midnight
        if (settable) return
        timeSource = number()
        timeSetAt = now
    }

    private fun speed(new: String?) {
        if (older || new != null && new != FAST && new != LEGACY) {
            emit("!ERR BADCMD")
            return
        }
        if (new != null && !speedStuck) speed = new
        emit("!SPEED $speed")
    }

    private fun queue(run: (Int) -> Unit) {
        if (busy) {
            emit("!ERR QFULL")
            return
        }
        busy = true
        val id = nextId++ and 0xFF
        Log.i("Chat5R", "simulated radio: transmits $id in ${if (older) LEGACY else speed}")
        emit("!QUEUED $id")
        onTransmit()
        run(id)
    }

    private fun finish(line: String) {
        busy = false
        emit(line)
    }

    private fun after(ms: Long, action: () -> Unit) {
        val start = starts
        handler.postDelayed({ if (start == starts) action() }, ms)
    }

    /** In pieces and with stray bytes before it, as a serial line may deliver it. */
    private fun emit(line: String) {
        if (silent) return
        val bytes = byteArrayOf(0x00, 0x7F, 0xAB.toByte()) + (line + "\r\n").toByteArray(Charsets.US_ASCII)
        for (from in bytes.indices step 7) {
            listener?.onData(bytes.copyOfRange(from, minOf(from + 7, bytes.size)))
        }
    }

    companion object {
        private const val FIRST_ID = 200
        const val FAST = "FAST"
        const val ADDRESS = "N0CALL-1"
        const val OTHER_ADDRESS = "N0CALL-2"
    }
}
