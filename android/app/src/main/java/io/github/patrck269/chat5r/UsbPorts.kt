package io.github.patrck269.chat5r

import android.annotation.SuppressLint
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbEndpoint
import android.hardware.usb.UsbInterface
import android.hardware.usb.UsbManager
import android.hardware.usb.UsbRequest
import android.os.Build
import android.os.Handler
import android.util.Log
import java.nio.ByteBuffer
import java.util.concurrent.TimeoutException
import kotlin.concurrent.thread

private const val TAG = "Chat5R"
private const val VENDOR = 0x36B7
private const val PRODUCT_CHAT5R = 0xFFFF
private const val PRODUCT_STOCK = 0x0001

/** UV-K1 radios on the phone's USB port. */
class UsbPorts(private val context: Context, private val handler: Handler) : PortSource {
    private val usb = context.getSystemService(UsbManager::class.java)
    private val permissionAction = "${context.packageName}.USB_PERMISSION"
    private var refused: String? = null

    @SuppressLint("UnspecifiedRegisterReceiverFlag")    // the flag exists since API 33
    override fun start(onChange: () -> Unit) {
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(c: Context, intent: Intent) {
                when (intent.action) {
                    permissionAction ->
                        if (!intent.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false)) {
                            refused = device()?.deviceName
                        }
                    UsbManager.ACTION_USB_DEVICE_DETACHED -> refused = null
                }
                onChange()
            }
        }
        val filter = IntentFilter(permissionAction).apply {
            addAction(UsbManager.ACTION_USB_DEVICE_ATTACHED)
            addAction(UsbManager.ACTION_USB_DEVICE_DETACHED)
        }
        if (Build.VERSION.SDK_INT >= 33) {
            context.registerReceiver(receiver, filter, null, handler, Context.RECEIVER_NOT_EXPORTED)
        } else {
            context.registerReceiver(receiver, filter, null, handler)
        }
    }

    private fun device(): UsbDevice? {
        val radios = usb.deviceList.values.filter { it.vendorId == VENDOR }
        return radios.find { it.productId == PRODUCT_CHAT5R } ?: radios.find { it.productId == PRODUCT_STOCK }
    }

    override fun presence(): Presence {
        val device = device() ?: return Presence.NONE
        return when {
            device.productId == PRODUCT_STOCK -> Presence.STOCK_FIRMWARE
            usb.hasPermission(device) -> Presence.READY
            device.deviceName == refused -> Presence.PERMISSION_REFUSED
            else -> Presence.NEEDS_PERMISSION
        }
    }

    override fun requestPermission() {
        val device = device() ?: return
        refused = null
        // The system adds the answer to the intent, so it has to be mutable.
        val flags = if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
        val answer = Intent(permissionAction).setPackage(context.packageName)
        usb.requestPermission(device, PendingIntent.getBroadcast(context, 0, answer, flags))
    }

    override fun open(listener: RadioPort.Listener): RadioPort? {
        val device = device() ?: return null
        val interfaces = (0 until device.interfaceCount).map(device::getInterface)
        val control = interfaces.find { it.interfaceClass == UsbConstants.USB_CLASS_COMM }
        val data = interfaces.find { it.interfaceClass == UsbConstants.USB_CLASS_CDC_DATA }
        val input = data?.bulk(UsbConstants.USB_DIR_IN)
        val output = data?.bulk(UsbConstants.USB_DIR_OUT)
        if (control == null || data == null || input == null || output == null) {
            Log.w(TAG, "no CDC ACM interfaces on ${device.deviceName}")
            return null
        }
        val connection = usb.openDevice(device) ?: return null
        val port = UsbCdcPort(connection, control, data, input, output, listener)
        if (port.start()) return port
        Log.w(TAG, "could not set up ${device.deviceName}")
        connection.close()
        return null
    }

    private fun UsbInterface.bulk(direction: Int): UsbEndpoint? =
        (0 until endpointCount).map(::getEndpoint)
            .find { it.type == UsbConstants.USB_ENDPOINT_XFER_BULK && it.direction == direction }
}

/** USB CDC ACM at 115200 baud. The K1 sends only while DTR is set. */
private class UsbCdcPort(
    private val connection: UsbDeviceConnection,
    private val control: UsbInterface,
    private val data: UsbInterface,
    private val input: UsbEndpoint,
    private val output: UsbEndpoint,
    private val listener: RadioPort.Listener,
) : RadioPort {
    @Volatile private var running = true
    private var reader: Thread? = null

    fun start(): Boolean {
        if (!connection.claimInterface(control, true) || !connection.claimInterface(data, true)) return false
        val lineCoding = byteArrayOf(0x00, 0xC2.toByte(), 0x01, 0x00, 0, 0, 8)     // 115200 8N1
        if (request(SET_LINE_CODING, 0, lineCoding) < 0) return false
        // The K1 stops sending for good when a reply is not fetched within a few ms, so several
        // reads are always pending, and they are queued before DTR lets it send.
        val requests = List(READS) { UsbRequest() }
        val queued = requests.all { r ->
            r.initialize(connection, input).also { r.clientData = ByteBuffer.allocateDirect(READ_SIZE) } &&
                r.queue(r.clientData as ByteBuffer)
        }
        if (!queued || request(SET_CONTROL_LINE_STATE, 0) < 0 || request(SET_CONTROL_LINE_STATE, DTR) < 0) {
            return false
        }
        reader = thread(name = "usb-read") { read(requests) }
        return true
    }

    private fun request(request: Int, value: Int, data: ByteArray? = null) =
        connection.controlTransfer(CLASS_TO_INTERFACE, request, value, control.id, data, data?.size ?: 0, TIMEOUT_MS)

    private fun read(requests: List<UsbRequest>) {
        while (running) {
            val done = try {
                connection.requestWait(WAIT_MS) ?: break
            } catch (e: TimeoutException) {
                continue
            }
            val buffer = done.clientData as ByteBuffer
            buffer.flip()
            val bytes = ByteArray(buffer.remaining()).also(buffer::get)
            buffer.clear()
            if (!done.queue(buffer)) break
            if (bytes.isNotEmpty()) listener.onData(bytes)
        }
        val lost = running
        running = false
        synchronized(this) {
            if (!lost) request(SET_CONTROL_LINE_STATE, 0)
            connection.releaseInterface(data)
            connection.releaseInterface(control)
            connection.close()          // before the requests: this takes them back from the kernel
        }
        requests.forEach(UsbRequest::close)
        if (lost) listener.onClosed()
    }

    override fun write(data: ByteArray): Boolean = synchronized(this) {
        running && connection.bulkTransfer(output, data, data.size, TIMEOUT_MS) == data.size
    }

    override fun close() {
        running = false
        reader?.join(2L * TIMEOUT_MS)
    }

    private companion object {
        const val CLASS_TO_INTERFACE = 0x21
        const val SET_LINE_CODING = 0x20
        const val SET_CONTROL_LINE_STATE = 0x22
        const val DTR = 1
        const val READS = 4
        const val READ_SIZE = 512
        const val WAIT_MS = 200L
        const val TIMEOUT_MS = 1000
    }
}
