package io.github.patrck269.chat5r

import android.Manifest
import android.app.AlertDialog
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.text.InputFilter
import android.text.InputType
import android.view.View
import android.view.ViewGroup
import android.widget.BaseAdapter
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.ListView
import android.widget.TextView

/** The list of conversations, CQ first. */
class MainActivity : RadioActivity() {
    private class Row(val peer: String, val conversation: Conversation?)

    private var rows = emptyList<Row>()

    override val showsTime = true

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        findViewById<ListView>(R.id.conversations).apply {
            adapter = conversations
            setOnItemClickListener { _, _, position, _ -> open(rows[position].peer) }
        }
        findViewById<Button>(R.id.new_conversation).setOnClickListener { askForStation() }
        if (Build.VERSION.SDK_INT >= 33 && savedInstanceState == null &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 0)
        }
    }

    override fun show() {
        val (cq, stations) = app.store.conversations().partition { it.last.peer == CQ }
        rows = listOf(Row(CQ, cq.firstOrNull())) + stations.map { Row(it.last.peer, it) }
        conversations.notifyDataSetChanged()
    }

    private fun open(peer: String) = startActivity(ChatActivity.intent(this, peer))

    private fun askForStation() {
        val input = EditText(this).apply {
            hint = getString(R.string.address_hint)
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS or
                InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            filters = arrayOf(InputFilter.AllCaps())
        }
        val margin = resources.getDimensionPixelSize(R.dimen.dialog_margin)
        val frame = FrameLayout(this).apply {
            setPadding(margin, 0, margin, 0)
            addView(input)
        }
        val dialog = AlertDialog.Builder(this)
            .setTitle(R.string.new_conversation)
            .setMessage(R.string.address_help)
            .setView(frame)
            .setPositiveButton(R.string.open, null)
            .setNegativeButton(android.R.string.cancel, null)
            .show()
        input.requestFocus()
        // Set here so that a wrong address leaves the dialog open.
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
            val address = normalizeAddress(input.text.toString())
            when (address) {
                null -> input.error = getString(R.string.address_wrong)
                radio.state.address -> input.error = getString(R.string.address_own)
                else -> {
                    dialog.dismiss()
                    open(address)
                }
            }
        }
    }

    private val conversations = object : BaseAdapter() {
        override fun getCount() = rows.size
        override fun getItem(position: Int) = rows[position]
        override fun getItemId(position: Int) = position.toLong()

        override fun getView(position: Int, convertView: View?, parent: ViewGroup): View {
            val view = convertView ?: layoutInflater.inflate(R.layout.item_conversation, parent, false)
            val row = getItem(position)
            val last = row.conversation?.last
            val unread = row.conversation?.unread ?: 0
            view.findViewById<TextView>(R.id.peer).text = peerTitle(this@MainActivity, row.peer)
            view.findViewById<TextView>(R.id.time).text = last?.let { shortTime(this@MainActivity, it.time) }
            view.findViewById<TextView>(R.id.last).text = last?.let(::preview) ?: getString(R.string.cq_help)
            view.findViewById<TextView>(R.id.unread).apply {
                text = unread.toString()
                visibility = if (unread > 0) View.VISIBLE else View.GONE
            }
            return view
        }
    }

    private fun preview(m: Message): String = when {
        m.ping -> m.pingText(this).lineSequence().first()
        m.status == Status.FAILED -> getString(R.string.preview_failed, m.text)
        m.sender == null -> getString(R.string.preview_own, m.text)
        m.peer == CQ -> "${m.sender}: ${m.text}"
        else -> m.text
    }
}
