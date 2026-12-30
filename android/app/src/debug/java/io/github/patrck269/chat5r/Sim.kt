package io.github.patrck269.chat5r

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.util.Log

/**
 * The simulated radio replaces the USB port after the first command from adb, until the app's
 * process ends or `off`:
 *
 *   adb shell am broadcast -n io.github.patrck269.chat5r/.SimReceiver --es do plug
 *
 * do = plug | other | unplug | stock | locked | refuse | silent | busy | off | msg | cq
 * other plugs in a second radio with another address.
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
        }
    }
}

class SimPorts(handler: Handler) : PortSource {
    val radio = SimRadio(handler)
    private var presence = Presence.NONE
    private var onChange: () -> Unit = {}

    fun set(new: Presence) {
        presence = new
        onChange()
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
class SimRadio(private val handler: Handler) : RadioPort {
    private val input = LineSplitter(::command)
    var address = ADDRESS
    private var listener: RadioPort.Listener? = null
    private var silent = false
    private var busy = false
    private var nextId = 200
    private var nextReceived = 0

    fun connect(listener: RadioPort.Listener) {
        this.listener = listener
        silent = false
    }

    /** The K1's USB fault: nothing comes out until the port is opened again. */
    fun goSilent() {
        silent = true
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

    private fun queue(run: (Int) -> Unit) {
        if (busy) {
            emit("!ERR QFULL")
            return
        }
        busy = true
        val id = nextId++ and 0xFF
        emit("!QUEUED $id")
        run(id)
    }

    private fun finish(line: String) {
        busy = false
        emit(line)
    }

    private fun after(ms: Long, action: () -> Unit) = handler.postDelayed(action, ms)

    /** In pieces and with stray bytes before it, as a serial line may deliver it. */
    private fun emit(line: String) {
        if (silent) return
        val bytes = byteArrayOf(0x00, 0x7F, 0xAB.toByte()) + (line + "\r\n").toByteArray(Charsets.US_ASCII)
        for (from in bytes.indices step 7) {
            listener?.onData(bytes.copyOfRange(from, minOf(from + 7, bytes.size)))
        }
    }

    companion object {
        const val ADDRESS = "N0CALL-1"
        const val OTHER_ADDRESS = "N0CALL-2"
    }
}
