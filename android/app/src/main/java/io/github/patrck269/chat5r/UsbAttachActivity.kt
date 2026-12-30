package io.github.patrck269.chat5r

import android.app.Activity
import android.app.ActivityManager
import android.content.Intent
import android.os.Bundle

/** Android starts this when a K1 is plugged in, which also grants the USB permission. */
class UsbAttachActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        app.radio.refresh()
        val open = getSystemService(ActivityManager::class.java).appTasks.find {
            it.taskInfo.baseActivity?.className == MainActivity::class.java.name
        }
        if (open != null) {
            open.moveToFront()          // as it was left, with the conversation and what was typed
        } else {
            startActivity(Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        }
        finish()
    }
}
