package io.github.patrck269.chat5r

import java.text.Normalizer
import java.util.TimeZone

// Host line protocol, spec/PROTOCOL.md section 5, and the address and text rules it needs.

const val PROTOCOL_VERSION = 2
const val MAX_TEXT = 100
const val CQ = "CQ"
const val DAY_MS = 86_400_000L
const val LEGACY = "LEGACY"         // the speed every station understands (section 7)

private const val MAX_LINE = 160
private const val USB_PACKET = 64

/** Cuts the byte stream into lines. Bytes outside a line and over-long lines are dropped. */
class LineSplitter(private val onLine: (String) -> Unit) {
    private enum class State { OUTSIDE, LINE, SKIP }

    private val line = StringBuilder(MAX_LINE)
    private var state = State.OUTSIDE

    fun reset() {
        state = State.OUTSIDE
    }

    fun feed(data: ByteArray) {
        for (byte in data) {
            val c = byte.toInt() and 0xFF
            when {
                state == State.OUTSIDE -> if (c == '!'.code) {
                    line.setLength(0)
                    line.append('!')
                    state = State.LINE
                }
                c == '\r'.code -> {}
                c == '\n'.code -> {
                    val complete = state == State.LINE
                    state = State.OUTSIDE
                    if (complete) onLine(line.toString())
                }
                state == State.SKIP -> {}
                c !in 0x20..0x7E -> state = State.OUTSIDE
                line.length >= MAX_LINE -> state = State.SKIP
                else -> line.append(c.toChar())
            }
        }
    }
}

sealed interface Line {
    data class Info(val firmware: String, val protocol: Int, val radio: String, val address: String) : Line
    data class Queued(val id: Int) : Line
    data class Ack(val id: Int) : Line
    data class Sent(val id: Int) : Line
    data class Pong(val id: Int, val from: String) : Line
    data class Fail(val id: Int, val reason: String) : Line
    data class Err(val reason: String) : Line
    data class Msg(val from: String, val to: String, val id: Int, val text: String) : Line
    data class Repeater(val on: Boolean) : Line
    data class Clock(val ms: Long, val synced: Boolean) : Line

    /** [ms] null: not known. [source] is the device whose computer set it; null: none, or long ago. */
    data class TimeOfDay(val ms: Long?, val source: Int?) : Line
    data class Speed(val name: String) : Line
    data object Ok : Line
    data class Other(val text: String) : Line

    companion object {
        fun parse(line: String): Line {
            val p = line.split(' ', limit = 5)
            val id = p.getOrNull(1)?.toIntOrNull()
            return when (p[0]) {
                "!INFO" -> line.trimEnd().split(' ').let {
                    if (it.size >= 6) Info(it[1], it[2].toIntOrNull() ?: 0, it[3], it.last()) else null
                }
                "!QUEUED" -> id?.let(::Queued)
                "!ACK" -> id?.let(::Ack)
                "!SENT" -> id?.let(::Sent)
                "!PONG" -> if (id != null && p.size >= 3) Pong(id, p[2]) else null
                "!FAIL" -> if (id != null && p.size >= 3) Fail(id, p[2]) else null
                "!ERR" -> Err(p.getOrElse(1) { "" })
                "!SPEED" -> p.getOrNull(1)?.let(::Speed)
                "!OK" -> Ok
                "!MSG" -> p.getOrNull(3)?.toIntOrNull()?.let { Msg(p[1], p[2], it, p.getOrElse(4) { "" }) }
                "!RPT" -> id?.let { Repeater(it != 0) }
                "!CLOCK" -> if (p.getOrNull(1) == "TOD" && p.size >= 4) {
                    TimeOfDay(
                        p[2].toLongOrNull()?.takeIf { it in 0 until DAY_MS },
                        p.getOrNull(4)?.substringBefore(' ')?.toIntOrNull(),
                    )
                } else {
                    p.getOrNull(1)?.toLongOrNull()?.let { Clock(it, p.getOrNull(2) == "1") }
                }
                else -> null
            } ?: Other(line)
        }
    }
}

/**
 * The bytes for one line. A USB transfer that ends on a full packet does not end for the K1
 * until more bytes come, so such a line gets a second line end, which the radio ignores.
 */
fun encodeLine(line: String): ByteArray {
    val end = if ((line.length + 1) % USB_PACKET == 0) "\n\n" else "\n"
    return (line + end).toByteArray(Charsets.US_ASCII)
}

/** What a clock on the wall shows at [utc], in ms since midnight. */
fun timeOfDay(utc: Long, zone: TimeZone): Long = (utc + zone.getOffset(utc)).mod(DAY_MS)

/** `NAME-ssid` as radios show it (section 2.1.1), `CQ`, or null when it is not a station address. */
fun normalizeAddress(input: String): String? {
    val s = input.trim().uppercase()
    val m = Regex("(.+)-(\\d{1,2})").matchEntire(s)
    val name = m?.groupValues?.get(1) ?: s
    val ssid = m?.groupValues?.get(2)?.toInt() ?: 0
    if (!Regex("[A-Z0-9/.-]{1,10}").matches(name) || ssid > 14) return null
    return if (name == CQ) CQ else "$name-$ssid"
}

class CleanText(val text: String, val unsupported: String)

private val REPLACEMENTS = mapOf(
    '\u2018' to "'", '\u2019' to "'", '\u201A' to "'", '\u201B' to "'", '\u2032' to "'",
    '\u201C' to "\"", '\u201D' to "\"", '\u201E' to "\"", '\u2033' to "\"",
    '\u2010' to "-", '\u2011' to "-", '\u2012' to "-", '\u2013' to "-", '\u2014' to "-", '\u2212' to "-",
    '\n' to " ", '\r' to "", '\t' to " ", '\u2044' to "/",
)

/** Phone keyboards insert curly quotes, dashes and accents; the radio takes printable ASCII only. */
fun cleanText(input: CharSequence): CleanText {
    val text = StringBuilder()
    val unsupported = StringBuilder()
    Normalizer.normalize(input, Normalizer.Form.NFKD).codePoints().forEach { cp ->
        val replacement = if (cp <= 0xFFFF) REPLACEMENTS[cp.toChar()] else null
        when {
            replacement != null -> text.append(replacement)
            cp in 0x20..0x7E -> text.append(cp.toChar())
            Character.getType(cp) == Character.NON_SPACING_MARK.toInt() -> {}
            else -> unsupported.appendCodePoint(cp)
        }
    }
    return CleanText(text.trim().toString(), unsupported.toString())
}
