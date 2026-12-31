package com.revenuechaser.v2.ui

import com.revenuechaser.v2.repo.TAILNET_SAID
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.double
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.jsonObject
import java.math.BigDecimal
import java.math.MathContext
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.math.abs
import kotlin.math.roundToInt

/** What the phone shows of one opened ticker: its bars and the indicators the door calculated (`v2/web/src/live/bars.ts`) and its option flow
 * (`flow.ts`). The ingest holds both only while the quotes request names the ticker. Pure, so that the test holds it
 * to the web's own answers (`flow.sample.json`). */

private val AMS = ZoneId.of("Europe/Amsterdam")
private val NEW_YORK = ZoneId.of("America/New_York")
private val CLOCK = DateTimeFormatter.ofPattern("HH:mm")
private val DAY_CLOCK = DateTimeFormatter.ofPattern("d MMM HH:mm", Locale.UK)
private val DAY = DateTimeFormatter.ofPattern("d MMM", Locale.UK)
private val SESSION = DateTimeFormatter.ofPattern("d MMM yyyy", Locale.US)

private fun at(ms: Long, format: DateTimeFormatter) = Instant.ofEpochMilli(ms).atZone(AMS).format(format)

/** True for two times of one New York day: an older session's price is never live. */
fun sameSession(a: Long, b: Long): Boolean = Instant.ofEpochMilli(a).atZone(NEW_YORK).toLocalDate() == Instant.ofEpochMilli(b).atZone(NEW_YORK).toLocalDate()

/** `19:00` for a time of today's New York day, `23 Dec 19:00` for an older one (`format.ts` `stamp`). */
fun stamp(ms: Long, nowMs: Long): String = at(ms, if (sameSession(ms, nowMs)) CLOCK else DAY_CLOCK)

private fun JsonObject.number(key: String): Double? = (this[key] as? JsonPrimitive)?.takeIf { !it.isString }?.doubleOrNull
private fun JsonObject.text(key: String): String? = (this[key] as? JsonPrimitive)?.contentOrNull

// ── the chart ──

/** One bar's length in seconds: the ingest streams minutes. */
private const val BAR_S = 60

/** One line of an indicator, aligned with the bars; [kind] is `line`, `dashed` or `hist`. */
class IndicatorLine(val name: String, val kind: String, val v: List<Double?>)

/** One indicator as the door calculated it. Before index [from] it is not settled: its seed still weighs. [note] says why it
 * has no numbers on these candles. */
class Indicator(
    val key: String, val label: String, val own: Boolean, val from: Int, val range: Pair<Double, Double>?, val guides: List<Double>, val lines: List<IndicatorLine>,
    val note: String? = null,
)

/** The columns are aligned: [t] is a bar's start in seconds, [ts] when the ingest wrote them. With a choice
 * ([LiveChoice]) a bar is [tf] minutes long and the last one ends at [end], which the door knows from its calendar. Daily
 * candles start at midnight UTC of their session; [newest] is the newest one the store holds of any ticker. */
class Bars(
    val t: List<Long>, val o: List<Double>, val h: List<Double>, val l: List<Double>, val c: List<Double>, val v: List<Double>, val ts: Double, val error: String?,
    val tf: Int = 1, private val end: Long? = null, val ind: List<Indicator> = emptyList(), val newest: Long? = null,
) {
    val byDay: Boolean get() = tf == DAY_BAR

    /** The last bar runs, by its writing and, with 5 s of grace for its last trades, by this phone's clock: after the close nothing is written any more. */
    fun forming(nowMs: Long): Boolean = t.isNotEmpty() && (end ?: (t.last() + BAR_S)).let { ts < it && nowMs < (it + 5) * 1000 }
}

private fun parseIndicator(o: JsonObject, size: Int): Indicator {
    fun numbers(key: String) = (o[key] as? JsonArray).orEmpty().map { (it as JsonPrimitive).double }
    return Indicator(
        o.text("key")!!, o.text("label")!!, o.text("pane") == "own", o.number("from")!!.toInt(), numbers("range").takeIf { it.size == 2 }?.let { it[0] to it[1] }, numbers("guides"),
        (o["series"] as JsonArray).map { el ->
            val s = el.jsonObject
            IndicatorLine(s.text("name")!!, s.text("kind")!!, (s["v"] as JsonArray).map { (it as JsonPrimitive).doubleOrNull }.also { require(it.size == size) })
        },
        o.text("note"),
    )
}

fun parseBars(body: String): Bars? = runCatching {
    val o = Json.parseToJsonElement(body).jsonObject
    fun column(key: String) = (o[key] as? JsonArray).orEmpty().map { (it as JsonPrimitive).content.toDouble() }
    val t = column("t").map { it.toLong() }
    val rest = listOf("o", "h", "l", "c", "v").map(::column)
    require(rest.all { it.size == t.size })
    Bars(
        t, rest[0], rest[1], rest[2], rest[3], rest[4], o.number("ts") ?: 0.0, o.text("error"),
        o.number("tf")?.toInt() ?: 1, o.number("end")?.toLong(), (o["ind"] as? JsonArray).orEmpty().map { parseIndicator(it.jsonObject, t.size) }, o.number("newest")?.toLong(),
    )
}.getOrNull()

/** The bars on screen: [fit] of them, up to the one at [end] seconds, or to the newest. */
fun barsShown(b: Bars, end: Long?, fit: Int): IntRange {
    val last = if (end == null) b.t.lastIndex else b.t.indexOfLast { it <= end }
    val to = last.coerceIn(minOf(fit, b.t.size) - 1, b.t.lastIndex)
    return maxOf(0, to - fit + 1)..to
}

internal fun amsterdamClock(ms: Long): String = at(ms, CLOCK)

/** A daily candle is a date and has no clock time. */
fun sessionDay(t: Long): String = Instant.ofEpochSecond(t).atZone(ZoneOffset.UTC).format(SESSION)

fun barTime(b: Bars, i: Int): String = if (b.byDay) sessionDay(b.t[i]) else at(b.t[i] * 1000, DAY_CLOCK)

/** The clock alone where the label before it already said the day. */
fun barTicks(b: Bars, shown: IntRange): List<String> {
    var day = ""
    return listOf(shown.first, (shown.first + shown.last) / 2, shown.last).distinct().map { i ->
        val ms = b.t[i] * 1000
        val said = at(ms, DAY)
        if (said == day && !b.byDay) at(ms, CLOCK) else barTime(b, i).also { day = said }
    }
}

fun barSaid(b: Bars, i: Int, forming: Boolean): String {
    val one = if (b.tf == 1) "minute" else if (b.byDay) "day" else "${b.tf}-minute candle"
    val which = if (i < b.t.lastIndex) one.replaceFirstChar(Char::uppercase) else if (forming) "Running $one" else "Last $one"
    fun p(v: Double) = priceText(v, "", null)
    return "$which ${barTime(b, i)}: open ${p(b.o[i])}, high ${p(b.h[i])}, low ${p(b.l[i])}, close ${p(b.c[i])}, volume ${fixed(b.v[i], 0, grouped = true)}."
}

/** Three digits that say something, also for a MACD of 0.00042. */
internal fun threeDigits(v: Double): String = if (v == 0.0) "0" else BigDecimal(v).round(MathContext(3)).stripTrailingZeros().toPlainString()

/** An indicator's numbers at bar [i], each with its line's name where it has more than one. */
fun indicatorSaid(x: Indicator, i: Int): String {
    x.note?.let { return it }
    fun figure(v: Double) = if (abs(v) >= 1) fixed(v, 2, grouped = true) else threeDigits(v)
    val said = x.lines.joinToString(" · ") { "${it.name} ${it.v.getOrNull(i)?.let(::figure) ?: DASH}".trim() }
    return if (i < x.from) "$said (not settled yet)" else said
}

/** The scale of an indicator's own pane over the bars [shown]: its fixed range, else its own numbers; a histogram stands on zero. */
fun paneScale(x: Indicator, shown: IntRange): Pair<Double, Double> {
    x.range?.let { return it }
    val seen = x.lines.flatMap { line -> shown.mapNotNull { line.v.getOrNull(it) } } + if (x.lines.any { it.kind == "hist" }) listOf(0.0) else emptyList()
    return if (seen.isEmpty()) 0.0 to 0.0 else seen.min() to seen.max()
}

// ── the option flow ──

/** One contract. Money is in dollars; the `5` figures are this minute's and the four before it. */
class Contract(
    val id: Long, val exp: String, val strike: Double, val call: Boolean, val vol: Double?,
    /** The day's premium, volume times the average price; null where IBKR sent no average. */
    val prem: Double?,
    /** The premium that traded since the panel was opened. */
    val seen: Double,
    val vol5: Double, val prem5: Double, val above5: Double, val below5: Double,
)

class Flow(
    val ts: Double, val since: Double?,
    /** The option market's own hours. */
    val open: Boolean,
    val contracts: List<Contract>, val refused: Int, val delayed: Int, val error: String?,
)

fun parseLiveFlow(body: String): Flow? = runCatching { parseLiveFlow(Json.parseToJsonElement(body).jsonObject) }.getOrNull()

internal fun parseLiveFlow(o: JsonObject) = Flow(
    o.number("ts") ?: 0.0, o.number("since"), (o["open"] as? JsonPrimitive)?.booleanOrNull == true,
    (o["contracts"] as? JsonArray).orEmpty().map { el ->
        val c = el.jsonObject
        fun sum(key: String) = c.number(key) ?: 0.0
        Contract(
            c.number("id")!!.toLong(), c.text("exp")!!, c.number("strike")!!, c.text("right") == "C", c.number("vol"), c.number("prem"),
            sum("seen"), sum("vol5"), sum("prem5"), sum("above5"), sum("below5"),
        )
    },
    o.number("refused")?.toInt() ?: 0, o.number("delayed")?.toInt() ?: 0, o.text("error"),
)

/** The ingest writes once a second while the market is open, so figures older than this are not live. */
private const val OLD_S = 10

fun isOld(f: Flow, nowMs: Long): Boolean = f.open && nowMs / 1000.0 - f.ts > OLD_S

fun expiries(f: Flow): List<String> = f.contracts.map { it.exp }.distinct().sorted()

/** `20261224` as `24 Dec`. */
fun expiryDay(exp: String): String = runCatching { LocalDate.parse(exp, DateTimeFormatter.BASIC_ISO_DATE).format(DAY) }.getOrDefault(exp)

class StrikeRow(val strike: Double, val call: Contract?, val put: Contract?)

/** One expiry's strikes, ascending; a strike with only one side keeps its row. */
fun strikes(f: Flow, exp: String): List<StrikeRow> = f.contracts.filter { it.exp == exp }.groupBy { it.strike }.toSortedMap()
    .map { (strike, both) -> StrikeRow(strike, both.lastOrNull { it.call }, both.lastOrNull { !it.call }) }

/** Which side of the midpoint the last five minutes' premium leaned to, as a share of what had a side. */
fun lean(c: Contract): String {
    val sided = c.above5 + c.below5
    if (sided <= 0) return ""
    if (abs(c.above5 - c.below5) / c.prem5 < 0.02) return "balanced"   // of all the premium (avo's rule)
    val (share, side) = if (c.above5 > c.below5) c.above5 to "ask" else c.below5 to "bid"
    return "${(share / sided * 100).roundToInt()}% $side"
}

/** What is missing from the table and why, or an empty line. */
fun flowGaps(f: Flow): String {
    val total = f.contracts.size + f.refused
    return listOfNotNull(
        if (f.refused > 0) "IBKR refused ${f.refused} of $total contracts." else null,
        if (f.delayed > 0) "${f.delayed} of $total contracts have only delayed prices; their figures stay empty." else null,
    ).joinToString(" ")
}

/** The last answer, and when each contract joined: the server counts one from zero when the price moves and its strike comes in. */
class FlowTable(val flow: Flow, val joined: Map<Long, Double>)

/** The next answer beside what is drawn. Opened again after the close, the server has no contracts: the last table stays. */
fun take(before: FlowTable?, next: Flow): FlowTable {
    if (before != null && before.flow.contracts.isNotEmpty() && !next.open && next.contracts.isEmpty())
        return FlowTable(before.flow.let { Flow(it.ts, it.since, false, it.contracts, it.refused, it.delayed, it.error) }, before.joined)
    val known = before?.takeIf { it.flow.since == next.since }?.joined
    val first = next.since ?: next.ts
    return FlowTable(next, next.contracts.associate { it.id to if (known == null) first else known[it.id] ?: next.ts })
}

/** What the last-five-minutes columns really hold for the expiry on screen. */
fun fiveLabel(table: FlowTable, exp: String?): String {
    val f = table.flow
    val started = f.since ?: 0.0
    val late = f.contracts.any { c -> (table.joined[c.id] ?: started).let { c.exp == exp && it > started && f.ts - it < 300 } }
    if (late) return "up to 5 min"
    return if (f.since == null || f.ts - f.since >= 300) "5 min" else "since ${at((f.since * 1000).toLong(), CLOCK)}"
}

/** A number of shares or contracts. */
internal fun contracts(v: Double) = if (v < 1_000) fixed(v, 0) else fmtCompact(v)

/** A cell: the premium, and the small line under it. */
data class FlowCell(val figure: String, val detail: String)

fun lastFive(c: Contract?): FlowCell =
    if (c == null || c.vol5 <= 0) FlowCell(DASH, "") else FlowCell(fmtCompact(c.prem5), listOf(contracts(c.vol5), lean(c)).filter { it.isNotEmpty() }.joinToString(" · "))

/** The day so far. Without an average price the premium is only what was seen while the panel was open, and it says "partial". */
fun wholeDay(c: Contract?): FlowCell = when {
    c == null || c.vol == null || c.vol == 0.0 -> FlowCell(DASH, "")
    c.prem != null -> FlowCell(fmtCompact(c.prem), contracts(c.vol))
    c.seen > 0 -> FlowCell(fmtCompact(c.seen), "partial")
    else -> FlowCell(DASH, contracts(c.vol))
}

/** The line over the table: the feed is off, the figures are old, or the market is closed. The flag is amber's. */
fun flowBanner(f: Flow, feedOff: Boolean, nowMs: Long, tailnetOff: Boolean = false): Pair<String, Boolean>? {
    val ms = (f.ts * 1000).toLong()
    val last = stamp(ms, nowMs)
    val behind = ((nowMs - ms) / 1000.0).roundToInt()
    return when {
        tailnetOff -> "$TAILNET_SAID. These are the last figures, from $last." to true
        feedOff -> "The live feed is not running. These are the last figures, from $last." to true
        isOld(f, nowMs) -> "Old figures: the last update came at $last, ${if (behind < 60) "${behind}s ago" else age(nowMs - ms)}." to true
        !f.open -> "Options are closed. These are the last figures, from $last." to false
        else -> null
    }
}
