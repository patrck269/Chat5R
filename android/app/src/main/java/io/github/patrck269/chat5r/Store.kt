package io.github.patrck269.chat5r

import android.content.ContentValues
import android.content.Context
import android.database.Cursor
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper

/** One line of a conversation. A ping keeps the stations that answered in [text]. */
data class Message(
    val id: Long,
    val peer: String,           // the conversation: a station address or CQ
    val sender: String?,        // who wrote it; null = this phone
    val ping: Boolean,
    val text: String,
    val time: Long,
    val status: Status?,        // null for received messages
    val failure: Failure?,
) {
    val answers get() = if (ping && text.isNotEmpty()) text.split(' ') else emptyList()
    val canResend get() = status == Status.FAILED && !ping && !isRangeText(text)
}

data class Conversation(val last: Message, val unread: Int)

class Store(context: Context) : SQLiteOpenHelper(context, "chat5r.db", null, 1) {
    init {
        setWriteAheadLoggingEnabled(true)
    }

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            "CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, peer TEXT NOT NULL, sender TEXT, " +
                "ping INTEGER NOT NULL, text TEXT NOT NULL, time INTEGER NOT NULL, status TEXT, failure TEXT, " +
                "unread INTEGER NOT NULL)"
        )
        db.execSQL("CREATE INDEX messages_peer ON messages (peer, time, id)")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) = Unit

    /** What the last run of the app left unfinished will not get a result any more. */
    fun failUnfinished() {
        val v = ContentValues().apply {
            put("status", Status.FAILED.name)
            put("failure", Failure.APP_CLOSED.name)
        }
        writableDatabase.update("messages", v, "status IN (?, ?)", arrayOf(Status.QUEUED.name, Status.SENDING.name))
    }

    fun addReceived(peer: String, sender: String, text: String, time: Long): Long =
        insert(peer, sender, false, text, time, null, true)

    fun addOutgoing(peer: String, text: String?, time: Long): Long =
        insert(peer, null, text == null, text ?: "", time, Status.QUEUED, false)

    private fun insert(
        peer: String, sender: String?, ping: Boolean, text: String, time: Long, status: Status?, unread: Boolean,
    ): Long = writableDatabase.insertOrThrow("messages", null, ContentValues().apply {
        put("peer", peer)
        put("sender", sender)
        put("ping", ping)
        put("text", text)
        put("time", time)
        put("status", status?.name)
        put("unread", unread)
    })

    fun setStatus(id: Long, status: Status, failure: Failure?) {
        val v = ContentValues().apply {
            put("status", status.name)
            put("failure", failure?.name)
        }
        writableDatabase.update("messages", v, "id = ?", arrayOf(id.toString()))
    }

    fun setText(id: Long, text: String) {
        val v = ContentValues().apply { put("text", text) }
        writableDatabase.update("messages", v, "id = ?", arrayOf(id.toString()))
    }

    /** Makes a failed message a new one at the end of its conversation; false if it is not failed. */
    fun requeue(id: Long, time: Long): Boolean {
        val v = ContentValues().apply {
            put("status", Status.QUEUED.name)
            putNull("failure")
            put("time", time)
        }
        val args = arrayOf(id.toString(), Status.FAILED.name)
        return writableDatabase.update("messages", v, "id = ? AND status = ?", args) == 1
    }

    fun addAnswer(id: Long, from: String) =
        writableDatabase.execSQL("UPDATE messages SET text = trim(text || ' ' || ?) WHERE id = ?", arrayOf(from, id))

    fun message(id: Long): Message? = query("WHERE id = ?", id.toString()).firstOrNull()

    /** The newest [LIMIT] messages, oldest first. */
    fun messages(peer: String): List<Message> =
        query("WHERE peer = ? ORDER BY time DESC, id DESC LIMIT $LIMIT", peer).asReversed()

    fun unread(peer: String): List<Message> = query("WHERE peer = ? AND unread = 1 ORDER BY time, id", peer)

    /** True if there was anything unread. */
    fun markRead(peer: String): Boolean {
        val v = ContentValues().apply { put("unread", false) }
        return writableDatabase.update("messages", v, "peer = ? AND unread = 1", arrayOf(peer)) > 0
    }

    /** Newest first. */
    fun conversations(): List<Conversation> = readableDatabase.rawQuery(
        "SELECT $COLUMNS, (SELECT COUNT(*) FROM messages u WHERE u.peer = m.peer AND u.unread = 1) FROM messages m " +
            "WHERE id = (SELECT id FROM messages l WHERE l.peer = m.peer ORDER BY time DESC, id DESC LIMIT 1) " +
            "ORDER BY time DESC, id DESC",
        null,
    ).use { c -> c.map { Conversation(read(it), it.getInt(8)) } }

    private fun query(rest: String, vararg args: String): List<Message> =
        readableDatabase.rawQuery("SELECT $COLUMNS FROM messages $rest", args).use { c -> c.map(::read) }

    private fun <T> Cursor.map(row: (Cursor) -> T): List<T> =
        ArrayList<T>(count).also { while (moveToNext()) it += row(this) }

    private fun read(c: Cursor) = Message(
        id = c.getLong(0),
        peer = c.getString(1),
        sender = c.getString(2),
        ping = c.getInt(3) != 0,
        text = c.getString(4),
        time = c.getLong(5),
        status = c.getString(6)?.let(Status::valueOf),
        failure = c.getString(7)?.let(Failure::valueOf),
    )

    private companion object {
        const val COLUMNS = "id, peer, sender, ping, text, time, status, failure"
        const val LIMIT = 500
    }
}
