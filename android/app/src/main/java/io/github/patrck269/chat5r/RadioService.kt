package io.github.patrck269.chat5r

import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.IBinder
import android.util.Log

/**
 * Keeps the app running with the screen off while a radio is plugged in, and lets it use GPS then
 * while a range test runs. The work is in [Radio].
 */
class RadioService : Service() {
    private val app get() = application as App
    private var types = 0           // what it runs in the foreground for, 0 = not yet
    private var shown: Pair<Radio.State, RangeRunning?>? = null
    private val update = { show() }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == STOP_RANGE) app.radio.stopRange() else show()
        if (types != 0) app.radio.observers += update else stopSelf()
        return START_NOT_STICKY
    }

    private fun show() {
        val state = app.radio.state
        val range = app.radio.rangeRunning
        val wanted = ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE or
            if (range != null) ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION else 0
        if (wanted == types && shown == state to range) return
        val notification = app.notifications.radio(state, range)
        if (wanted == types) {
            app.notifications.updateRadio(notification)
        } else {
            try {
                startForeground(Notifications.RADIO_ID, notification, wanted)
                types = wanted
            } catch (e: RuntimeException) {
                // Without USB permission, or started from the background: works on until the app is closed.
                Log.w("Chat5R", "no foreground service: $e")
                if (range != null) app.radio.stopRange(RangeStop.NOT_ALLOWED)
                return
            }
        }
        shown = state to range
    }

    override fun onDestroy() {
        app.radio.observers -= update
        super.onDestroy()
    }

    companion object {
        const val STOP_RANGE = "stop_range"

        /** False when Android does not allow it now. */
        fun start(context: Context): Boolean = try {
            context.startService(Intent(context, RadioService::class.java))
            true
        } catch (e: IllegalStateException) {
            Log.w("Chat5R", "service not started from the background: $e")
            false
        }

        fun stop(context: Context) {
            context.stopService(Intent(context, RadioService::class.java))
        }
    }
}
