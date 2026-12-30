package io.github.patrck269.chat5r

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Person
import android.app.TaskStackBuilder
import android.content.Context
import android.content.Intent

class Notifications(private val context: Context) {
    private val manager = context.getSystemService(NotificationManager::class.java)

    init {
        manager.createNotificationChannels(
            listOf(
                NotificationChannel(MESSAGES, context.getString(R.string.channel_messages), NotificationManager.IMPORTANCE_HIGH),
                NotificationChannel(RADIO, context.getString(R.string.channel_radio), NotificationManager.IMPORTANCE_LOW),
            )
        )
    }

    fun showMessages(peer: String, unread: List<Message>) {
        val style = Notification.MessagingStyle(Person.Builder().setName(context.getString(R.string.me)).build())
        if (peer == CQ) {
            style.setGroupConversation(true)
            style.conversationTitle = context.getString(R.string.cq_title)
        }
        for (m in unread) style.addMessage(m.text, m.time, Person.Builder().setName(m.sender).build())
        val open = TaskStackBuilder.create(context)
            .addNextIntent(Intent(context, MainActivity::class.java))
            .addNextIntent(ChatActivity.intent(context, peer))
            .getPendingIntent(peer.hashCode(), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val notification = Notification.Builder(context, MESSAGES)
            .setSmallIcon(R.drawable.ic_notification)
            .setStyle(style)
            .setCategory(Notification.CATEGORY_MESSAGE)
            .setContentIntent(open)
            .setAutoCancel(true)
            .setGroup(peer)     // else Android bundles them, and a tap no longer opens the conversation
            .build()
        manager.notify(peer, MESSAGE_ID, notification)
    }

    fun cancelMessages(peer: String) = manager.cancel(peer, MESSAGE_ID)

    fun radio(state: Radio.State): Notification {
        val open = PendingIntent.getActivity(
            context, 0, context.packageManager.getLaunchIntentForPackage(context.packageName), PendingIntent.FLAG_IMMUTABLE,
        )
        return Notification.Builder(context, RADIO)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(state.title(context))
            .setContentIntent(open)
            .setOngoing(true)
            .setGroup(RADIO)
            .build()
    }

    fun updateRadio(state: Radio.State) = manager.notify(RADIO_ID, radio(state))

    companion object {
        const val RADIO_ID = 1
        private const val MESSAGE_ID = 2        // with the conversation as tag
        private const val MESSAGES = "messages"
        private const val RADIO = "radio"
    }
}
