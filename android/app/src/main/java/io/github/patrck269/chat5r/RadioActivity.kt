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

    /** Whether the title has room for it beside the connection. */
    protected open val showsTime = false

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

    private fun showRange() {
        val running = radio.rangeRunning
        val stopped = radio.rangeStopped
        findViewById<View>(R.id.range_strip).visibility =
            if (running != null || stopped != null) View.VISIBLE else View.GONE
        val title = findViewById<TextView>(R.id.range_title)
        val details = findViewById<TextView>(R.id.range_details)
        val button = findViewById<Button>(R.id.range_button)
        if (running != null) {
            title.text = getString(R.string.range_running, peerTitle(this, running.peer))
            details.text = getString(R.string.range_details, running.lastText)
            button.setText(R.string.range_stop)
            button.setOnClickListener { radio.stopRange() }
        } else if (stopped != null) {
            title.setText(R.string.range_stopped)
            details.text = stopped.describe(this)
            button.setText(android.R.string.ok)
            button.setOnClickListener { radio.dismissRangeStopped() }
        }
    }

    private fun showState() {
        showRange()
        val state = radio.state
        actionBar?.subtitle =
            if (!connected) null
            else listOfNotNull(state.title(this), if (showsTime) state.time(this) else null).joinToString(" · ")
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
