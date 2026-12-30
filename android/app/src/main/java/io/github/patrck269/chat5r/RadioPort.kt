package io.github.patrck269.chat5r

/** An open connection to a radio. Another cable or radio means another implementation. */
interface RadioPort {
    /** False when the bytes did not get out; the port is dead then. */
    fun write(data: ByteArray): Boolean
    fun close()

    /** Called on the port's own thread. */
    interface Listener {
        fun onData(data: ByteArray)
        fun onClosed()
    }
}

enum class Presence { NONE, STOCK_FIRMWARE, NEEDS_PERMISSION, PERMISSION_REFUSED, READY }

/** Finds the radio. All calls come from the radio thread, [start]'s callback goes there too. */
interface PortSource {
    fun start(onChange: () -> Unit)
    fun presence(): Presence
    fun requestPermission()

    /** Null when the port cannot be opened. */
    fun open(listener: RadioPort.Listener): RadioPort?
}
