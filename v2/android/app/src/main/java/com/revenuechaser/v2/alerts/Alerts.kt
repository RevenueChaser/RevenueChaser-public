package com.revenuechaser.v2.alerts

import com.revenuechaser.v2.ui.stamp
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.jsonObject
import java.time.DayOfWeek
import java.time.Instant
import java.time.LocalTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.math.abs

/**
 * avo's alerts on the phone (#1238 step 17): what the dashboard keeps ([Kept]), what the door says of the watch
 * ([Watch]) and the words for both. Pure; `AlertsTest` holds it to the web's own answers (`v2/web/src/alerts/data.ts`).
 */

/** Every row under More has a key; this one is a screen, no board. */
const val ALERTS_SCREEN = "alerts"
const val WATCH_PATH = "api/v1/alerts"
const val KEPT_PATH = "api/v1/proxy/api/settings/alerts"

/** One message: an alert that fired, or that prices are not watched. [atS] is epoch seconds. */
data class AlertMessage(
    val key: String, val title: String, val text: String, val atS: Double, val ticker: String?, val note: String,
    /** The price a price alert fired at; null for any other message. */
    val price: Double? = null, val ofBoard: Boolean = false,
) {
    /** With the price in it: a notification's first line has to do on its own. */
    val headline: String get() = if (price == null) title else "$title, now ${money(price)}"
}

data class PriceAlert(val id: String, val ticker: String, val above: Boolean, val price: Double, val note: String, val armed: Boolean, val firedKey: String?)

/** An alert on a board's own result. [trueNow] names met it at the board's last run, or when it was set ([day] is then empty). */
data class BoardAlert(val id: String, val name: String, val ticker: String, val words: String, val note: String, val trueNow: Int, val day: String) {
    val who: String get() = ticker.ifEmpty { "Any ticker" }
}

/** What can be asked of one board; [Condition.level] asks for a number of points too. */
data class BoardOption(val board: String, val name: String, val conditions: List<Condition>)
data class Condition(val cond: String, val words: String, val level: Boolean)

data class Kept(
    val alerts: List<PriceAlert>, val fired: List<AlertMessage>, val armedMax: Int,
    val boards: List<BoardAlert> = emptyList(), val options: List<BoardOption> = emptyList(), val pointsMax: Int = 0,
) {
    val armed: List<PriceAlert> get() = alerts.filter { it.armed }
}

/** The door's answer. Times are epoch seconds; [open] and [close] are the New York session that is on or comes next. */
data class Watch(
    val at: Double, val armed: Int, val tickers: List<String>, val version: String, val open: Double, val close: Double,
    val watched: Boolean, val why: String, val quotes: Map<String, AlertQuote>, val notLive: Map<String, String>,
    val phoneAsked: Double?, val events: List<AlertMessage>,
)

data class AlertQuote(val last: Double, val ts: Double)

private fun JsonObject.text(key: String): String? = (this[key] as? JsonPrimitive)?.contentOrNull
private fun JsonObject.number(key: String): Double? = (this[key] as? JsonPrimitive)?.takeIf { !it.isString }?.doubleOrNull
private fun JsonObject.flag(key: String): Boolean = (this[key] as? JsonPrimitive)?.booleanOrNull == true
private fun JsonObject.rows(key: String): List<JsonObject> = (this[key] as? JsonArray).orEmpty().mapNotNull { it as? JsonObject }

private fun message(o: JsonObject): AlertMessage? {
    return AlertMessage(o.text("key") ?: return null, o.text("title") ?: return null, o.text("text").orEmpty(), o.number("at") ?: return null, o.text("ticker"), o.text("note").orEmpty(), o.number("price"), o.text("board") != null)
}

private fun alert(o: JsonObject): PriceAlert? {
    return PriceAlert(
        o.text("id") ?: return null, o.text("ticker") ?: return null, o.text("op") == "above", o.number("price") ?: return null, o.text("note").orEmpty(),
        o.flag("armed"), (o["fired"] as? JsonObject)?.text("key"),
    )
}

private fun boardAlert(o: JsonObject): BoardAlert? {
    return BoardAlert(
        o.text("id") ?: return null, o.text("name") ?: return null, o.text("ticker").orEmpty(), o.text("words") ?: return null, o.text("note").orEmpty(),
        o.number("true_now")?.toInt() ?: 0, o.text("day").orEmpty(),
    )
}

private fun option(o: JsonObject): BoardOption? {
    val conditions = o.rows("conditions").mapNotNull { c -> Condition(c.text("cond") ?: return@mapNotNull null, c.text("words") ?: return@mapNotNull null, c.flag("level")) }
    return BoardOption(o.text("board") ?: return null, o.text("name") ?: return null, conditions.ifEmpty { return null })
}

private fun root(body: String): JsonObject? = runCatching { Json.parseToJsonElement(body).jsonObject }.getOrNull()

fun parseKept(body: String): Kept? = root(body)?.takeIf { it.flag("ok") }?.let { o ->
    Kept(
        o.rows("alerts").mapNotNull(::alert), o.rows("fired").mapNotNull(::message), o.number("armed_max")?.toInt() ?: 0,
        o.rows("boards").mapNotNull(::boardAlert), o.rows("board_options").mapNotNull(::option), o.number("points_max")?.toInt() ?: 0,
    )
}

fun parseWatch(body: String): Watch? {
    val o = root(body) ?: return null
    val quotes = (o["quotes"] as? JsonObject).orEmpty().mapNotNull { (sym, q) ->
        val last = (q as? JsonObject)?.number("last") ?: return@mapNotNull null
        sym to AlertQuote(last, q.number("ts") ?: 0.0)
    }.toMap()
    return Watch(
        at = o.number("at") ?: return null, armed = o.number("armed")?.toInt() ?: 0,
        tickers = (o["tickers"] as? JsonArray).orEmpty().mapNotNull { (it as? JsonPrimitive)?.contentOrNull },
        version = o.text("version") ?: return null, open = o.number("open") ?: return null, close = o.number("close") ?: return null,
        watched = o.flag("watched"), why = o.text("why").orEmpty(), quotes = quotes,
        notLive = (o["not_live"] as? JsonObject).orEmpty().mapValues { (it.value as? JsonPrimitive)?.contentOrNull.orEmpty() },
        phoneAsked = o.number("phone_asked"), events = o.rows("events").mapNotNull(::message),
    )
}

/** What a press was answered: the list, a question that needs a yes ("already true"), or a refusal in its own words. */
sealed interface Pressed {
    data class Done(val kept: Kept) : Pressed
    data class Ask(val question: String) : Pressed
    data class Refused(val why: String) : Pressed
}

fun pressed(code: Int, body: String): Pressed {
    if (code in 200..299) parseKept(body)?.let { return Pressed.Done(it) }
    val o = root(body)
    if (code == 409) o?.text("ask")?.let { return Pressed.Ask(it) }
    val errors = (o?.get("errors") as? JsonArray).orEmpty().mapNotNull { (it as? JsonPrimitive)?.contentOrNull }
    return Pressed.Refused(errors.joinToString("; ").ifEmpty { o?.text("error") ?: o?.text("detail") ?: "HTTP $code" })
}

// ── words ──

fun fires(above: Boolean): String = if (above) "at or above" else "at or below"

/** Two decimals, up to four when the price has them, as the messages write it (`core/alert_store.money`). */
fun money(v: Double): String {
    val two = String.format(Locale.US, "%,.2f", v)
    val four = String.format(Locale.US, "%,.4f", v)
    return if (four == two + "00") two else four.trimEnd('0')
}

/** How far the price still has to go, from the last price; null without one. */
fun distance(alert: PriceAlert, last: Double?): String? = when {
    last == null || last <= 0 -> null
    if (alert.above) last >= alert.price else last <= alert.price -> "reached"
    else -> String.format(Locale.US, "%.1f%% to go", abs(alert.price / last - 1) * 100)
}

/** Whom a board alert held for: a count for any ticker, true or not true for one. */
fun atLastRun(a: BoardAlert): String {
    val held = if (a.ticker.isNotEmpty()) (if (a.trueNow > 0) "true" else "not true") else "${a.trueNow} ticker${if (a.trueNow == 1) "" else "s"}"
    return if (a.day.isEmpty()) "$held, when set" else "$held, data of ${a.day}"
}

/** The typed points, or null when they are no whole number from 1 to [max]. */
fun pointsFrom(text: String, max: Int): Int? = text.trim().toIntOrNull()?.takeIf { it in 1..max }

enum class Tone { Neutral, Pos, Amber }
data class AlertLine(val tone: Tone, val text: String)

private const val LATE_S = 60
private const val PHONE_LATE_S = 20 * 60
private fun many(n: Int) = "$n alert${if (n == 1) "" else "s"}"
private fun at(s: Double, nowMs: Long) = stamp((s * 1000).toLong(), nowMs)

/** Whether the armed alerts are watched now. [watch] is null when the door has no word from the live lane. */
fun watchLine(armed: List<PriceAlert>, watch: Watch?, why: String?, nowMs: Long): AlertLine {
    if (armed.isEmpty()) return AlertLine(Tone.Neutral, "No price alert is armed.")
    val all = many(armed.size)
    if (watch == null) return AlertLine(Tone.Amber, "$all armed, but nothing watches them now: ${why ?: "no answer from the live prices"}.")
    val now = nowMs / 1000.0
    if (now - watch.at > LATE_S) return AlertLine(Tone.Amber, "$all armed, but nothing watches them now: they were last read at ${at(watch.at, nowMs)}.")
    if (now < watch.open) return AlertLine(Tone.Neutral, "$all armed. New York is closed; watching starts ${at(watch.open, nowMs)}.")
    if (now >= watch.close) return AlertLine(Tone.Neutral, "$all armed. New York is closed.")
    if (!watch.watched) return AlertLine(Tone.Amber, "$all armed, not watched now: ${watch.why.ifEmpty { "live prices are late" }}.")
    val until = "watched live until ${at(watch.close, nowMs)}"
    val seen = armed.count { it.ticker in watch.tickers && it.ticker !in watch.notLive }
    return if (seen == armed.size) AlertLine(Tone.Pos, "$all $until.") else AlertLine(Tone.Amber, "$seen of $all $until, ${armed.size - seen} not.")
}

/** Whether a message would reach this phone: amber while an alert is armed and its look for messages is late. */
fun phoneLine(armed: Int, watch: Watch?, nowMs: Long): AlertLine? {
    if (watch == null) return null
    val asked = watch.phoneAsked ?: return if (armed == 0) AlertLine(Tone.Neutral, "The phone app has not asked for messages yet.")
        else AlertLine(Tone.Amber, "No message reaches your phone: its app has not asked for any yet.")
    val now = nowMs / 1000.0
    val late = armed > 0 && now - asked > PHONE_LATE_S && now >= watch.open && now < watch.close
    return AlertLine(if (late) Tone.Amber else Tone.Neutral, "The phone last asked for messages at ${at(asked, nowMs)}${if (late) ", so a message would come late" else ""}.")
}

private val COMMA_EITHER = Regex("""\d{1,3},\d{3}""")
private val THOUSANDS = Regex("""\d{1,3}(,\d{3})+(\.\d+)?""")
private val PLAIN = Regex("""\d+\.?\d*|\.\d+""")

/** The typed price, or null when it is no price. A comma is a decimal point when it can be nothing else; "1,234" can be
 * both, so it is refused. */
fun priceFrom(text: String): Double? {
    val t = text.trim().replaceFirst("$", "")
    if (COMMA_EITHER.matches(t)) return null
    val plain = if (THOUSANDS.matches(t)) t.replace(",", "") else t.replaceFirst(',', '.')
    return plain.takeIf { PLAIN.matches(it) }?.toDoubleOrNull()?.takeIf { it > 0 }
}

// ── the held line ──

/** When this phone holds a line to the door: now, from a time on (epoch ms), or not at all. */
sealed interface Hold {
    data object Now : Hold
    data class From(val ms: Long) : Hold
    data object No : Hold
}

/** A little before the open, so that the line stands when trading starts. */
private const val LEAD_S = 30

/** Only while New York trades and an alert is armed. A session that is over says nothing yet of the next one. */
fun hold(armed: Int, open: Double, close: Double, nowMs: Long): Hold {
    val now = nowMs / 1000.0
    return when {
        armed == 0 || now >= close -> Hold.No
        now >= open - LEAD_S -> Hold.Now
        else -> Hold.From(((open - LEAD_S) * 1000).toLong())
    }
}

/** What the phone last knew: price alerts armed, and the session that was on or came next (epoch seconds). */
data class Known(val armed: Int, val open: Double, val close: Double)

/** Two looks before the open, both in [CUT_LEAD_S]: the second can still say that Tailscale is off. */
private const val LOOK_LEAD_S = 25 * 60
private const val LOOK_EVERY_S = 15 * 60
private const val LOOK_NIGHT_S = 3600

/** When the closed app looks next (epoch ms): 25 minutes before the open, then every 15 minutes, armed or not, because an
 * alert can be set on the web. The first look after the close learns the next session; until one does, every hour. */
fun nextLook(k: Known, nowMs: Long): Long {
    val now = nowMs / 1000.0
    val first = k.open - LOOK_LEAD_S
    return if (now < first) (first * 1000).toLong() else nowMs + 1000L * (if (now < k.close) LOOK_EVERY_S else LOOK_NIGHT_S)
}

private const val NOTES_EACH = 4

/** One more line for the door's log: what asked, when by this phone's clock, and what became of it. The last few of
 * each are kept, so that the line's many misses do not push out the alarm's. */
fun addNote(notes: String?, by: String, what: String, nowMs: Long): String {
    val at = Instant.ofEpochMilli(nowMs).atZone(ZoneId.systemDefault()).format(DateTimeFormatter.ofPattern("ddHHmmss"))
    return (notes?.split(',').orEmpty() + "$by-$at-$what").groupBy { it.substringBefore('-') }.values.flatMap { it.takeLast(NOTES_EACH) }.joinToString(",")
}

/** The line's pause after a miss: at most a minute, or 15 minutes with no VPN network, when only Tailscale's return
 * helps and that ends the pause by itself. Not past the [close], and never under 5 seconds. */
fun pauseMs(misses: Int, vpn: Boolean, close: Double, nowMs: Long): Long =
    (5_000L shl misses.coerceAtMost(8)).coerceAtMost(if (vpn) 60_000L else 900_000L).coerceAtMost((close * 1000).toLong() - nowMs).coerceAtLeast(5_000L)

/** The first two tickers, and how many more. */
private fun named(tickers: List<String>): String = tickers.take(2).joinToString(", ") + if (tickers.size > 2) " +${tickers.size - 2}" else ""

/** The quiet line's words. [lostMs] is when the door last answered, once it has been silent for a while. */
fun holdWords(watch: Watch?, lostMs: Long?, nowMs: Long): String = when {
    lostMs != null -> "No answer from homesrv since ${stamp(lostMs, nowMs)}. A message may come late."
    watch == null || watch.armed == 0 -> "Connecting…"
    !watch.watched && nowMs / 1000.0 >= watch.open -> "Not watched now: ${watch.why.ifEmpty { "live prices are late" }}."
    else -> {
        val (not, live) = watch.tickers.sorted().partition { it in watch.notLive }
        listOfNotNull("${named(live)} watched until ${at(watch.close, nowMs)}".takeIf { live.isNotEmpty() }, "not watched: ${named(not)}".takeIf { not.isNotEmpty() })
            .joinToString("; ").replaceFirstChar { it.uppercase() } + "."
    }
}

// ── a phone that cannot reach the door ──

/** Early enough to turn Tailscale on before the open. */
private const val CUT_LEAD_S = 30 * 60
private val NEW_YORK = ZoneId.of("America/New_York")
private val CUT_HOURS = LocalTime.of(9, 0)..<LocalTime.of(16, 0)

/** Whether a phone without an answer has to say so. [armed], [open] and [close] are the door's last answer. The session
 * after [close] is not known here, so from then on every weekday of New York counts: a holiday may be said for nothing. */
fun cutOff(armed: Int, open: Double, close: Double, nowMs: Long): Boolean {
    val now = nowMs / 1000.0
    if (armed == 0 || now < open - CUT_LEAD_S) return false
    if (now < close) return true
    if (cutDay(nowMs) == cutDay((close * 1000).toLong())) return false // half a day: it is over
    val there = Instant.ofEpochMilli(nowMs).atZone(NEW_YORK)
    return there.dayOfWeek < DayOfWeek.SATURDAY && there.toLocalTime() in CUT_HOURS
}

/** New York's day. */
fun cutDay(nowMs: Long): String = Instant.ofEpochMilli(nowMs).atZone(NEW_YORK).toLocalDate().toString()

fun cutWords(armed: Int, tailnetOff: Boolean): String =
    if (tailnetOff) "Tailscale is off on this phone. Turn it on: ${many(armed)} armed." else "No answer from homesrv: check this phone's connection and Tailscale. ${many(armed)} armed; a message may come late."

// ── what this phone has shown ──

const val SHOWN_MAX = 200

/** The messages to show now, oldest first. The first look ever ([shown] null) shows none: those are history. */
fun fresh(events: List<AlertMessage>, shown: List<String>?): List<AlertMessage> =
    if (shown == null) emptyList() else events.filter { it.key !in shown }.sortedBy { it.atS }

/** The keys to remember after a look. An answer that left earlier than the last one may lack its newest key, so the
 * older keys stay. */
fun remember(events: List<AlertMessage>, shown: List<String>?): List<String> = (events.map { it.key } + shown.orEmpty()).distinct().take(SHOWN_MAX)
