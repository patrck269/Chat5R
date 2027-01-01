package io.github.patrck269.chat5r

import android.content.Context
import android.text.format.DateUtils

fun Radio.State.title(context: Context): String = when (phase) {
    Phase.NO_RADIO -> context.getString(R.string.no_radio)
    Phase.DISCONNECTED -> context.getString(R.string.disconnected)
    Phase.STOCK_FIRMWARE -> context.getString(R.string.stock_firmware)
    Phase.NEEDS_PERMISSION -> context.getString(R.string.needs_permission)
    Phase.PERMISSION_REFUSED -> context.getString(R.string.permission_refused)
    Phase.CONNECTING -> context.getString(R.string.connecting)
    Phase.CONNECTED -> context.getString(R.string.connected, address)
    Phase.NOT_ANSWERING -> context.getString(R.string.not_answering)
    Phase.WRONG_VERSION -> context.getString(R.string.wrong_version)
}

/** Whose time of day the radio has; null when nobody's. */
fun Radio.State.time(context: Context): String? = when {
    timeFrom == null -> null
    address?.endsWith("-$timeFrom") == true -> context.getString(R.string.time_from_phone)
    else -> context.getString(R.string.time_from_device, timeFrom)
}

/** What to do about it; null when there is nothing to do. */
fun Radio.State.help(context: Context): String? = when (phase) {
    Phase.NO_RADIO -> R.string.no_radio_help
    Phase.DISCONNECTED -> R.string.disconnected_help
    Phase.STOCK_FIRMWARE -> R.string.stock_firmware_help
    Phase.NEEDS_PERMISSION, Phase.PERMISSION_REFUSED -> R.string.permission_help
    Phase.NOT_ANSWERING -> R.string.not_answering_help
    Phase.WRONG_VERSION -> R.string.wrong_version_help
    Phase.CONNECTING, Phase.CONNECTED -> null
}?.let(context::getString)

fun peerTitle(context: Context, peer: String): String =
    if (peer == CQ) context.getString(R.string.cq_title) else peer

fun Failure.describe(context: Context): String = context.getString(
    when (this) {
        Failure.NOACK -> R.string.fail_noack
        Failure.BUSY -> R.string.fail_busy
        Failure.BADCALL -> R.string.fail_badcall
        Failure.TOOLONG -> R.string.fail_toolong
        Failure.REFUSED -> R.string.fail_refused
        Failure.RADIO_BUSY -> R.string.fail_radio_busy
        Failure.NO_REPLY -> R.string.fail_no_reply
        Failure.NO_RESULT -> R.string.fail_no_result
        Failure.DISCONNECTED -> R.string.fail_disconnected
        Failure.DISCONNECTED_SENT -> R.string.fail_disconnected_sent
        Failure.OTHER_RADIO -> R.string.fail_other_radio
        Failure.WITHDRAWN -> R.string.fail_withdrawn
        Failure.APP_CLOSED -> R.string.fail_app_closed
    }
)

fun RangeStop.describe(context: Context): String = context.getString(
    when (this) {
        RangeStop.RADIO_GONE -> R.string.range_radio_gone
        RangeStop.OTHER_RADIO -> R.string.range_other_radio
        RangeStop.NO_LEGACY -> R.string.range_no_legacy
        RangeStop.PERMISSION -> R.string.range_no_permission
        RangeStop.LOCATION_OFF -> R.string.range_location_off
        RangeStop.NOT_ALLOWED -> R.string.range_not_allowed
        RangeStop.APP_CLOSED -> R.string.range_app_closed
    }
)

/** Null for received messages. */
fun Message.statusText(context: Context): String? = when (status) {
    null -> null
    Status.QUEUED -> context.getString(R.string.queued)
    Status.SENDING -> context.getString(if (ping && peer == CQ) R.string.listening else R.string.sending)
    Status.SENT -> context.getString(R.string.sent)
    Status.DELIVERED -> context.getString(R.string.delivered)
    Status.FAILED -> failure?.describe(context) ?: context.getString(R.string.fail_refused)
}

/** The whole outcome of a ping in one text. */
fun Message.pingText(context: Context): String {
    val result = when {
        answers.isNotEmpty() && peer != CQ -> context.getString(R.string.ping_answered, peer)
        answers.isNotEmpty() -> context.resources.getQuantityString(R.plurals.ping_answers, answers.size, answers.size) +
            answers.joinToString("") { "\n$it" } +
            if (status == Status.SENT) "" else "\n${statusText(context)}"
        status == Status.SENT -> context.getString(R.string.ping_nobody)
        failure == Failure.NOACK -> context.getString(R.string.ping_no_answer, peer)
        else -> statusText(context)
    }
    return context.getString(R.string.ping_line, result)
}

fun shortTime(context: Context, time: Long): String =
    if (DateUtils.isToday(time)) DateUtils.formatDateTime(context, time, DateUtils.FORMAT_SHOW_TIME)
    else DateUtils.formatDateTime(context, time, DateUtils.FORMAT_SHOW_DATE or DateUtils.FORMAT_ABBREV_MONTH)

fun fullTime(context: Context, time: Long): String =
    if (DateUtils.isToday(time)) shortTime(context, time)
    else DateUtils.formatDateTime(
        context, time, DateUtils.FORMAT_SHOW_DATE or DateUtils.FORMAT_ABBREV_MONTH or DateUtils.FORMAT_SHOW_TIME,
    )
