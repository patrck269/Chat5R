package io.github.patrck269.chat5r

import android.app.Activity
import android.app.Application
import android.os.Bundle
import android.os.Handler

open class App : Application() {
    lateinit var store: Store
        private set
    lateinit var notifications: Notifications
        private set
    lateinit var radio: Radio
        private set

    @Volatile var inFront = false
        private set

    override fun onCreate() {
        super.onCreate()
        registerActivityLifecycleCallbacks(object : ActivityLifecycleCallbacks {
            override fun onActivityResumed(activity: Activity) {
                inFront = true
            }

            override fun onActivityPaused(activity: Activity) {
                inFront = false
            }

            override fun onActivityCreated(activity: Activity, state: Bundle?) = Unit
            override fun onActivityStarted(activity: Activity) = Unit
            override fun onActivityStopped(activity: Activity) = Unit
            override fun onActivitySaveInstanceState(activity: Activity, state: Bundle) = Unit
            override fun onActivityDestroyed(activity: Activity) = Unit
        })
        store = Store(this)
        notifications = Notifications(this)
        radio = Radio(this, store)
        radio.start()
    }

    open fun createPorts(handler: Handler): PortSource = UsbPorts(this, handler)
}

val Activity.app get() = application as App
