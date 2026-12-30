package io.github.patrck269.chat5r

import android.Manifest
import android.app.AlertDialog
import android.app.NotificationManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.provider.Settings
import android.text.Editable
import android.text.TextWatcher
import android.view.Gravity
import android.view.Menu
import android.view.MenuItem
import android.view.View
import android.view.ViewGroup
import android.widget.BaseAdapter
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ListView
import android.widget.TextView

/** One conversation: messages and pings with their outcome, and the line to write in. */
class ChatActivity : RadioActivity() {
    private lateinit var peer: String
    private lateinit var input: EditText
    private var messages = emptyList<Message>()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_chat)
        actionBar?.setDisplayHomeAsUpEnabled(true)
        input = findViewById(R.id.input)
        input.addTextChangedListener(object : TextWatcher {
            override fun afterTextChanged(s: Editable) = showInput()
            override fun beforeTextChanged(s: CharSequence, start: Int, count: Int, after: Int) = Unit
            override fun onTextChanged(s: CharSequence, start: Int, before: Int, count: Int) = Unit
        })
        findViewById<Button>(R.id.send).setOnClickListener { send() }
        findViewById<ListView>(R.id.messages).apply {
            adapter = rows
            emptyView = this@ChatActivity.findViewById(R.id.empty)
        }
        peer = intent.data?.schemeSpecificPart ?: CQ
        title = peerTitle(this, peer)
        input.hint = getString(if (peer == CQ) R.string.input_hint_cq else R.string.input_hint, peer)
        findViewById<TextView>(R.id.empty).setText(if (peer == CQ) R.string.empty_cq else R.string.empty_station)
    }

    override fun show() {
        messages = app.store.messages(peer)
        rows.notifyDataSetChanged()
        showInput()
        radio.markRead(peer)
        app.notifications.cancelMessages(peer)
    }

    private fun showInput() {
        val clean = cleanText(input.text)
        val length = clean.text.length
        val problem = when {
            clean.unsupported.isNotEmpty() -> getString(R.string.unsupported, clean.unsupported)
            length > MAX_TEXT -> getString(R.string.too_long, length, MAX_TEXT)
            else -> null
        }
        findViewById<TextView>(R.id.counter).apply {
            text = problem ?: getString(R.string.counter, length, MAX_TEXT)
            setTextColor(getColor(if (problem != null) R.color.error else R.color.muted))
            visibility = if (problem != null || length > 0) View.VISIBLE else View.GONE
        }
        findViewById<Button>(R.id.send).isEnabled = connected && problem == null && length > 0
    }

    private fun send() {
        radio.send(peer, cleanText(input.text).text)
        input.text.clear()
        findViewById<ListView>(R.id.messages).setSelection(messages.size)
    }

    override fun onCreateOptionsMenu(menu: Menu): Boolean {
        menuInflater.inflate(R.menu.chat, menu)
        return true
    }

    override fun onPrepareOptionsMenu(menu: Menu): Boolean {
        menu.findItem(R.id.ping).isEnabled = connected
        val running = radio.rangeRunning != null
        menu.findItem(R.id.range).setTitle(if (running) R.string.range_stop_menu else R.string.range_start)
            .isEnabled = running || connected
        return true
    }

    override fun onOptionsItemSelected(item: MenuItem): Boolean {
        when (item.itemId) {
            R.id.ping -> radio.send(peer, null)
            R.id.range -> if (radio.rangeRunning != null) radio.stopRange() else confirmRange()
            else -> return super.onOptionsItemSelected(item)
        }
        return true
    }

    private fun confirmRange() {
        val notified = getSystemService(NotificationManager::class.java).areNotificationsEnabled()
        AlertDialog.Builder(this)
            .setTitle(getString(R.string.range_confirm_title, peerTitle(this, peer)))
            .setMessage(
                getString(R.string.range_confirm, radio.state.address) +
                    if (notified) "" else getString(R.string.range_confirm_silent)
            )
            .setPositiveButton(R.string.range_confirm_start) { _, _ ->
                if (locationProblem(this) == RangeStop.PERMISSION) {
                    requestPermissions(
                        arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION),
                        ASK_LOCATION,
                    )
                } else {
                    startRange()
                }
            }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    /** The user has confirmed. */
    private fun startRange() {
        when (locationProblem(this)) {
            null -> radio.startRange(peer)
            RangeStop.LOCATION_OFF -> explain(
                R.string.range_needs_location, R.string.location_settings, Intent(Settings.ACTION_LOCATION_SOURCE_SETTINGS),
            )
            else -> {
                val approximate = checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) ==
                    PackageManager.PERMISSION_GRANTED
                explain(
                    if (approximate) R.string.range_needs_precise else R.string.range_needs_permission,
                    R.string.app_settings,
                    Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", packageName, null)),
                )
            }
        }
    }

    private fun explain(text: Int, button: Int, settings: Intent) {
        AlertDialog.Builder(this)
            .setTitle(R.string.range_not_started)
            .setMessage(text)
            .setPositiveButton(button) { _, _ -> startActivity(settings) }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<String>, grantResults: IntArray) {
        // Empty when the question was interrupted, for example by turning the phone.
        if (requestCode == ASK_LOCATION && grantResults.isNotEmpty()) startRange()
    }

    private fun open(station: String) = startActivity(intent(this, station))

    private fun pickStation(stations: List<String>) {
        AlertDialog.Builder(this)
            .setTitle(R.string.write_to)
            .setItems(stations.toTypedArray()) { _, i -> open(stations[i]) }
            .show()
    }

    private val rows = object : BaseAdapter() {
        override fun getCount() = messages.size
        override fun getItem(position: Int) = messages[position]
        override fun getItemId(position: Int) = messages[position].id
        override fun hasStableIds() = true
        override fun areAllItemsEnabled() = false
        override fun isEnabled(position: Int) = false

        override fun getView(position: Int, convertView: View?, parent: ViewGroup): View {
            val view = convertView ?: layoutInflater.inflate(R.layout.item_message, parent, false)
            val m = getItem(position)
            val own = m.sender == null
            val failed = m.status == Status.FAILED
            (view as LinearLayout).gravity = when {
                m.ping -> Gravity.CENTER_HORIZONTAL
                own -> Gravity.END
                else -> Gravity.START
            }
            val inset = resources.getDimensionPixelSize(R.dimen.bubble_inset)
            val edge = resources.getDimensionPixelSize(R.dimen.screen_edge)
            view.setPadding(if (own) inset else edge, view.paddingTop, if (own && !m.ping) edge else inset, view.paddingBottom)

            val onCq = m.peer == CQ && !own
            view.findViewById<TextView>(R.id.sender).apply {
                text = m.sender
                visibility = if (onCq) View.VISIBLE else View.GONE
            }
            view.findViewById<TextView>(R.id.text).text = if (m.ping) m.pingText(this@ChatActivity) else m.text
            view.findViewById<TextView>(R.id.details).apply {
                val time = fullTime(context, m.time)
                text = if (own && !m.ping) getString(R.string.time_and_status, time, m.statusText(context)) else time
                setTextColor(getColor(if (failed && !m.ping) R.color.error else R.color.muted))
            }
            view.findViewById<View>(R.id.bubble).apply {
                setBackgroundResource(
                    when {
                        m.ping -> R.drawable.bubble_ping
                        own -> R.drawable.bubble_own
                        else -> R.drawable.bubble_other
                    }
                )
                val stations = when {
                    onCq -> listOfNotNull(m.sender)
                    m.peer == CQ -> m.answers
                    else -> emptyList()
                }
                if (stations.isEmpty()) setOnClickListener(null) else setOnClickListener { pickStation(stations) }
                isClickable = stations.isNotEmpty()
            }
            view.findViewById<Button>(R.id.resend).apply {
                visibility = if (m.canResend) View.VISIBLE else View.GONE
                isEnabled = connected
                setOnClickListener { radio.resend(m.id) }
            }
            return view
        }
    }

    companion object {
        private const val ASK_LOCATION = 1

        fun intent(context: Context, peer: String): Intent =
            Intent(context, ChatActivity::class.java).setData(Uri.fromParts("station", peer, null))
    }
}
