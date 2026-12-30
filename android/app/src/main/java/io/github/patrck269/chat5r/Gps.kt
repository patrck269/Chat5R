package io.github.patrck269.chat5r

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Looper

/** The phone's GPS, on only between [start] and [stop]. */
class Gps(context: Context, private val looper: Looper) {
    private val manager = context.getSystemService(LocationManager::class.java)
    private var listener: LocationListener? = null

    /** The caller has checked [locationProblem]. */
    @SuppressLint("MissingPermission")
    fun start(onFix: (Fix) -> Unit) {
        val new = LocationListener { location -> location.toFix()?.let(onFix) }
        listener = new
        manager.getLastKnownLocation(LocationManager.GPS_PROVIDER)?.toFix()?.let(onFix)
        manager.requestLocationUpdates(LocationManager.GPS_PROVIDER, INTERVAL_MS, 0f, new, looper)
    }

    fun stop() {
        listener?.let(manager::removeUpdates)
        listener = null
    }

    private fun Location.toFix() =
        if (hasAccuracy()) Fix(latitude, longitude, accuracy, elapsedRealtimeNanos / 1_000_000) else null

    private companion object {
        const val INTERVAL_MS = 1_000L
    }
}

/** What keeps the app from using GPS, or null. */
fun locationProblem(context: Context): RangeStop? = when {
    context.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED ->
        RangeStop.PERMISSION
    !context.getSystemService(LocationManager::class.java).isProviderEnabled(LocationManager.GPS_PROVIDER) ->
        RangeStop.LOCATION_OFF
    else -> null
}
