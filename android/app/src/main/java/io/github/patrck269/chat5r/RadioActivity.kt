package io.github.patrck269.chat5r

import android.app.Activity
import android.view.View
import android.widget.Button
import android.widget.TextView

/** A screen with the connection strip on top that is redrawn after every change. */
abstract class RadioActivity : Activity() {
    protected val radio get() = app.radio
    protected val connected get() = radio.state.phase == Phase.CONNECTED

    private val changed = {
        showState()
        show()
    }

    /** Draw the current history and state. */
    protected abstract fun show()

    override fun onResume() {
        super.onResume()
        radio.observers += changed
        radio.refresh()
        changed()
    }

    override fun onPause() {
        radio.observers -= changed
        super.onPause()
    }

    private fun showState() {
        val state = radio.state
        actionBar?.subtitle = if (connected) state.title(this) else null
        findViewById<View>(R.id.strip).visibility = if (connected) View.GONE else View.VISIBLE
        findViewById<TextView>(R.id.strip_title).text = state.title(this)
        findViewById<TextView>(R.id.strip_help).apply {
            text = state.help(this@RadioActivity)
            visibility = if (text.isEmpty()) View.GONE else View.VISIBLE
        }
        findViewById<Button>(R.id.strip_allow).apply {
            val ask = state.phase == Phase.NEEDS_PERMISSION || state.phase == Phase.PERMISSION_REFUSED
            visibility = if (ask) View.VISIBLE else View.GONE
            setOnClickListener { radio.requestPermission() }
        }
        invalidateOptionsMenu()
    }
}
