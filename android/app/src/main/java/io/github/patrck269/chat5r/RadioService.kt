package io.github.patrck269.chat5r

import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.IBinder
import android.util.Log

/** Keeps the app running with the screen off while a radio is plugged in. The work is in [Radio]. */
class RadioService : Service() {
    private val app get() = application as App
    private var shown: Radio.State? = null
    private val update = {
        val state = app.radio.state
        if (state != shown) {
            shown = state
            app.notifications.updateRadio(state)
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        try {
            startForeground(
                Notifications.RADIO_ID,
                app.notifications.radio(app.radio.state),
                ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE,
            )
            app.radio.observers += update
        } catch (e: RuntimeException) {
            // Without USB permission, or started from the background: works on until the app is closed.
            Log.w("Chat5R", "no foreground service: $e")
            stopSelf()
        }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        app.radio.observers -= update
        super.onDestroy()
    }

    companion object {
        fun start(context: Context) {
            try {
                context.startService(Intent(context, RadioService::class.java))
            } catch (e: IllegalStateException) {
                Log.w("Chat5R", "service not started from the background: $e")
            }
        }

        fun stop(context: Context) {
            context.stopService(Intent(context, RadioService::class.java))
        }
    }
}
