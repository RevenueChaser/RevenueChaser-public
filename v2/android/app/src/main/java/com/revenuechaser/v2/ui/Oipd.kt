package com.revenuechaser.v2.ui

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.time.LocalDate

/*
 * The Implied Probability board as the phone draws it, the twin of the web's `v2/web/src/oipd/data.ts`: what `/api/oipd/v2` answers
 * (v1's payload with v1's words, `module_oipd/v2_split.py`), v1's figures and the charts made of it. Pure. `OipdTest` reads the
 * web's own invented names.
 */

const val OIPD_BOARD = "module_oipd"
/** The name v1 opens on (`module_oipd/config.py` `DEFAULT_TICKER`). */
const val OIPD_FIRST = "SPY"
const val OIPD_THIN = "no fittable expiry"
private const val ROUTE = "api/v1/proxy/api/oipd/v2"
private val TICKER = Regex("^[A-Z0-9][A-Z0-9.-]{0,9}$")
/** [again] fits the chain anew, where the dashboard would give the answer it kept. */
fun oipdPath(ticker: String?, again: Boolean = false) =
    ROUTE + listOfNotNull(ticker?.let { "ticker=$it" }, "refresh=1".takeIf { again }).joinToString("&").let { if (it.isEmpty()) "" else "?$it" }

private fun JsonObject.reals(key: String) = arr(key).map { numOf(it) ?: Double.NaN }

class OipdExpiry(o: JsonObject) {
    val date = o.str("date") ?: ""
    val dte = o.num("dte")?.toInt() ?: 0
    val forward = o.num("forward")
    val n = o.num("n")?.toInt() ?: 0
    val mean = o.num("mean")
    val atmIv = o.num("atm_iv")
    /** The lowest and the highest strike of the fit; null in an answer kept from an older server. */
    val quoted = o.reals("quoted").takeIf { q -> q.size == 2 && q.all { it.isFinite() } }?.let { it[0]..it[1] }
    /** The server's sentence where the 5 % or 95 % point lies outside them. */
    val pastQuotes = o.str("past_quotes")
    /** The fitted density dips below zero: its statistics are not to be relied on. */
    val flagged = o.truthy("density_flag")
    val note = o.str("density_note") ?: ""
    val gMin = o.num("density_g_min_shown")
    val below = o.num("prob_below_spot")
    val above = o.num("prob_above_spot")
    val up = o.num("p_up10")
    val down = o.num("p_down10")
    private val q = o.obj("quantiles") ?: JsonObject(emptyMap())
    fun quantile(key: String) = q.num(key)
    private val g = o.obj("greeks") ?: JsonObject(emptyMap())
    fun greek(key: String) = g.num(key)
    private val curve = o.obj("curve") ?: JsonObject(emptyMap())
    /** A point without a price has no place on the curve; one without its value is a gap in it. */
    private val at = curve.reals("S").let { all -> all.indices.filter { all[it].isFinite() } }
    val prices = curve.reals("S").let { all -> at.map(all::get) }
    val pdf = curve.reals("pdf").let { all -> at.map { all.getOrElse(it) { Double.NaN } } }
    val cdf = curve.reals("cdf").let { all -> at.map { all.getOrElse(it) { Double.NaN } } }
    private val smile = o.obj("smile") ?: JsonObject(emptyMap())
    val market = smile.reals("k_mkt").zip(smile.reals("iv_mkt"))
    val fit = smile.reals("k_fit").zip(smile.reals("iv_fit"))
}
class OipdFan(o: JsonObject) {
    val days = o.reals("dte")
    private val q = o.obj("quantiles") ?: JsonObject(emptyMap())
    fun line(key: String) = q.reals(key)
}
/** The text, the tint (0 to 4, negative for red) and whether the strike leads its expiry. */
class OipdCell(val text: String, val step: Int, val lead: Boolean)
class OipdMeasure(o: JsonObject) {
    val key = o.str("key") ?: ""
    val label = o.str("label") ?: ""
    val caption = o.str("caption") ?: ""
    val low = o.truthy("low")
    val shown = o.str("shown") ?: ""
    val gaps = o.str("gaps") ?: ""
    val spot = o.str("spot") ?: ""
    val spotAt = o.num("spot_at")?.toInt() ?: 0
    val tiles = o.objects("tiles").map { RelTile(it.str("label") ?: "", it.str("value") ?: "", listOfNotNull(it.str("lines"))) }
    val expiries = o.objects("expiries").map { (it.str("day") ?: "") to (it.num("dte")?.toInt() ?: 0) }
    val rows = o.objects("rows").map { r ->
        (r.str("strike") ?: "") to r.arr("cells").mapNotNull { it as? JsonArray }.map { OipdCell(textOf(it[0]), numOf(it[1])?.toInt() ?: 0, textOf(it[2]) == "true") }
    }
    val totals = o.texts("totals")
}
/** What the straddle of a fitted expiry prices, in percent, and that range around the close. */
class OipdMove(o: JsonObject) {
    val date = o.str("date") ?: ""
    val move = o.num("move")
    val low = o.num("low")
    val high = o.num("high")
}
/** The figures above the charts (`app/option_figures.py` `beside_a_fit`); [words] says why some could not be read. */
class OipdOptions(private val o: JsonObject) {
    val words = o.str("words")
    /** The reads that failed, `move` or `volatility`. */
    private val parts = o.texts("unread")
    fun unread(part: String) = part in parts
    val moves = o.objects("moves").map(::OipdMove)
    fun figure(key: String) = o.obj(key)?.num("value")
    fun day(key: String) = o.obj(key)?.str("as_of")
}
/** Put and call volatility at 25 delta of a fitted expiry, and the first less the second. */
class OipdSkew(o: JsonObject) {
    val date = o.str("date") ?: ""
    val put = o.num("put")
    val call = o.num("call")
    val gap = o.num("skew")
}
class OipdAnswer(o: JsonObject) {
    val ticker = o.str("ticker") ?: ""
    val asof = o.str("asof")
    val spot = o.num("spot")
    val source = o.str("source") ?: ""
    val sub = o.str("sub") ?: ""
    val sync = o.str("sync") ?: ""
    val sharePrice = o.str("share_price") ?: DASH
    val disclaimer = o.str("disclaimer") ?: ""
    val help = o.str("help") ?: ""
    val error = o.str("error")
    val warnings = o.texts("warnings")
    val boxes = o.objects("boxes").map { RelTile(it.str("label") ?: "", it.str("value") ?: "", listOfNotNull(it.str("line"))) }
    /** Null in an answer kept from an older server: the [boxes] stand in its place. */
    val options = o.obj("options")?.let(::OipdOptions)
    val skew = o.objects("skew").map(::OipdSkew)
    val expiries = o.objects("expiries").map(::OipdExpiry)
    val fan = o.obj("fan")?.let(::OipdFan)
    val mapNote = o.obj("map")?.str("note") ?: ""
    val measures = o.obj("map")?.objects("measures").orEmpty().map(::OipdMeasure)
    val meta = filterMeta(o)
    /** The names with no fittable expiry; they come last and can still be picked (avo 10 Dec 2026). */
    val thin = o.objects("universe").filter { it.truthy("dim") }.mapNotNull { it.str("ticker") }.toSet()
    /** Empty where the option list could not be read; [error] says so. */
    val names = o.objects("universe").map { factOf(it) }.sortedBy { it.ticker in thin }
}

private val OPEN_INTEREST = Regex("""\bOI\b""")
/** As the web's: `OI` is open interest, `EOD` the close. On the page of the company OI (O-I Glass) the letters are its name and stay. */
private fun oipdWords(text: String) = if (text.endsWith(" EOD")) text.dropLast(4) + ", at the close" else text
fun parseOipd(body: ByteArray): OipdAnswer {
    val o = json.parseToJsonElement(body.decodeToString()) as JsonObject
    check(o.truthy("ok") && "ticker" in o) { leapsReason(o) ?: "the answer is not readable" }
    return OipdAnswer(wordsOf(o, setOf("ticker", "asof", "generated_at", "date", "key", "universe", "filters")) { if (textOf(o["ticker"]) == "OI") oipdWords(it) else OPEN_INTEREST.replace(oipdWords(it), "open interest") })
}

/** The names the filters and the search leave; the open one stays, as in v1. */
fun oipdVisible(d: OipdAnswer, f: FilterState, query: String, now: LocalDate): Pair<List<FilterRow>, (FilterRow) -> Boolean> {
    val on = f.copy(rules = emptySet(), q = query)
    val pass = { row: FilterRow -> passAll(row, on, now) }
    return d.names.filter(pass) to pass
}
fun oipdAbout(d: OipdAnswer, row: FilterRow) = if (row.ticker in d.thin) "${row.name} · $OIPD_THIN" else row.name

/** Why a saved view's name was not opened, in the web's words. */
fun oipdAway(ticker: String, d: OipdAnswer?) =
    if (d?.names.orEmpty().any { it.ticker == ticker }) "$ticker is hidden by your filters."
    else "$ticker is not on the option list nor in the newest served chain. Add it on the Watch lists board; its chain comes with the next session's build."

// ── v1's forms: `pct`, `num`, and its figures ──

fun oipdPct(x: Double?) = x?.takeIf { it.isFinite() }?.let { "${fixed(it * 100, 1)}%" } ?: DASH
fun oipdNum(x: Double?, digits: Int = 2) = x?.takeIf { it.isFinite() }?.let { fixed(it, digits) } ?: DASH

// ── above the charts, the web's `expects`, `tiles`, `fitLine` and `skewRows` ──

private fun signed(x: Double, digits: Int) = "${if (x > 0) "+" else ""}${fixed(x, digits)}"
/** An expiry without a move keeps the line; only a store that could not be read has none, and its notice says so. */
fun oipdExpects(d: OipdAnswer, e: OipdExpiry): String? {
    val options = d.options ?: return null
    val m = options.moves.firstOrNull { it.date == e.date }
    return m?.move?.let { "Options price a move of about ±${fixed(it, 1)}% by ${plainDays(e.date)}, from $${oipdNum(m.low)} to $${oipdNum(m.high)}." }
        ?: if (!options.unread("move")) "No expected move by ${plainDays(e.date)}: no two quotes at the money." else null
}
/** The move of the expiry picked, then the name's 30-day volatility; each says the close it is of. */
fun oipdTiles(d: OipdAnswer, e: OipdExpiry): List<RelTile> {
    val options = d.options ?: return d.boxes
    val move = options.moves.firstOrNull { it.date == e.date }?.move
    fun of(day: String?, missing: String, part: String = "volatility") = if (day != null) "close of ${plainDays(day)}" else if (options.unread(part)) "could not be read" else missing
    fun tile(key: String, label: String, missing: String, say: (Double) -> String) = RelTile(label, options.figure(key)?.let(say) ?: DASH, listOf(of(options.day(key), missing)))
    return listOf(
        RelTile("Expected move", move?.let { "±${fixed(it, 1)}%" } ?: DASH, listOf(if (move == null) of(null, "no two quotes at the money", "move") else "by ${plainDays(e.date)} · ${of(d.asof, "")}")),
        tile("iv30", "IV30", "not stored") { "${fixed(it, 1)}%" },
        tile("iv_rank", "IV rank", "needs a year of history") { fixed(it, 0) },
        tile("iv_rv", "IV30 less realized", "not stored") { "${signed(it, 1)} pts" },
    )
}
/** What v1's boxes said beside the ticker and the price; null where the boxes themselves are drawn. */
fun oipdFitLine(d: OipdAnswer): String? {
    val (fitted, horizon) = d.boxes.takeIf { d.options != null && it.size == 4 }?.drop(2) ?: return null
    return "Fitted: ${fitted.value} ${if (fitted.value == "1") "expiry" else "expiries"} ${fitted.lines.joinToString("")}, up to ${horizon.value} days ahead · ${horizon.lines.joinToString("")}"
}
/** By expiry: its day, the put, the call and the gap in points; empty where no expiry has both sides. */
fun oipdSkewRows(d: OipdAnswer): List<Pair<String, List<String>>> = if (d.skew.all { it.gap == null }) emptyList()
    else d.skew.map { s -> s.date to listOf(plainDays(s.date), oipdPct(s.put), oipdPct(s.call), s.gap?.let { signed(it * 100, 1) } ?: DASH) }

class OipdFigure(val label: String, val value: String, val line: String, val tone: String)

/** v1 `kpis`, its codes in the web's words. A chance is neither good nor bad, so only the two moves carry a colour; the
 * numbers of a flagged density carry none: they are not to be relied on. */
fun oipdFigures(e: OipdExpiry, spot: Double?): List<OipdFigure> {
    val rows = listOf(
        OipdFigure("Median", oipdNum(e.quantile("median")), "50th percentile", "accent"),
        OipdFigure("9 in 10 outcomes", "${oipdNum(e.quantile("p05"), 0)} – ${oipdNum(e.quantile("p95"), 0)}", "5–95% band", "zero"),
        OipdFigure("Ends lower", oipdPct(e.below), "below ${oipdNum(spot)}", "zero"),
        OipdFigure("Ends higher", oipdPct(e.above), "above ${oipdNum(spot)}", "zero"),
        OipdFigure("Up 10% or more", oipdPct(e.up), "from the share price", "pos"),
        OipdFigure("Down 10% or more", oipdPct(e.down), "from the share price", "neg"),
        OipdFigure("Implied volatility", oipdPct(e.atmIv), "at the forward", "zero"),
        OipdFigure("Fit check (g-min)", oipdNum(e.gMin, 3), e.note, "pos"),
    )
    return if (e.flagged) rows.mapIndexed { i, f -> OipdFigure(f.label, f.value, f.line, if (i == rows.lastIndex) "neg" else "zero") } else rows
}

/** v1 `quantTable`: the price at each quantile, the forward and the mean. */
fun oipdQuantiles(e: OipdExpiry): List<Pair<String, String>> =
    listOf("5%" to "p05", "10%" to "p10", "25%" to "p25", "50% (median)" to "median", "75%" to "p75", "90%" to "p90", "95%" to "p95").map { (name, key) -> name to oipdNum(e.quantile(key)) } +
        listOf("Forward" to oipdNum(e.forward), "Mean (RND)" to oipdNum(e.mean))
fun oipdUnreliable(e: OipdExpiry) = if (e.flagged) "${e.note}: statistics unreliable" else null

/** v1 `greeksTable`; null where v1 says "No ATM Greeks." */
fun oipdGreeks(e: OipdExpiry): List<Pair<String, String>>? = if ((e.greek("iv") ?: 0.0) == 0.0) null else listOf(
    "IV (ATM)" to oipdPct(e.greek("iv")), "Delta (call)" to oipdNum(e.greek("delta"), 3), "Gamma" to oipdNum(e.greek("gamma"), 4),
    "Vega /1%" to oipdNum(e.greek("vega"), 4), "Theta /day" to oipdNum(e.greek("theta"), 4),
)

/** v1 `interp`: a straight line between two points of the curve, and its ends past them. */
fun oipdBelow(e: OipdExpiry, x: Double): Double? {
    val curve = e.prices.zip(e.cdf).filter { it.second.isFinite() }
    if (curve.isEmpty()) return null
    val i = curve.indexOfFirst { x <= it.first }
    if (i <= 0) return (if (i == 0) curve.first() else curve.last()).second
    val (from, to) = curve[i - 1] to curve[i]
    return from.second + (x - from.first) / (to.first - from.first) * (to.second - from.second)
}
/** v1 `query`: the odds of ending below and above a typed price. */
fun oipdOdds(e: OipdExpiry, typed: String): String {
    val x = typed.trim().replace(',', '.').toDoubleOrNull()?.takeIf { it.isFinite() } ?: return "Enter a price to read the implied odds."
    val below = oipdBelow(e, x) ?: return DASH
    val at = jsString(JsonPrimitive(x))
    // Beyond the curve only its end is known: the odds lie past that value (#3064).
    val (from, to) = e.prices.zip(e.cdf).filter { it.second.isFinite() }.let { it.first().first to it.last().first }
    val (under, over) = if (x < from) "under " to "over " else if (x > to) "over " to "under " else "" to ""
    return "Below $at: $under${oipdPct(below)} · above $at: $over${oipdPct(1 - below)}"
}

fun oipdTab(e: OipdExpiry) = "${plainDays(e.date).dropLast(5)} · ${e.dte}d"
fun oipdTitle(e: OipdExpiry) = "${e.date} · ${e.dte}${if (e.dte == 1) " day" else " days"} · forward ${oipdNum(e.forward)} · ${e.n} strikes"

// ── the charts: v1's traces, one y-axis each (design contract §10) ──

private fun known(v: List<Double>): List<Double?> = v.map { x -> x.takeIf { it.isFinite() } }
private fun ends(at: List<Double>, text: (Double) -> String) = listOf(at.first(), (at.first() + at.last()) / 2, at.last()).distinct().map(text)

/** v1 `fanChart`: the two bands around the median over the expiries, and the share price. */
fun oipdFanChart(fan: OipdFan, spot: Double?): F13Panel? {
    val median = known(fan.line("0.50"))
    if (fan.days.isEmpty() || fan.days.any { !it.isFinite() } || median.size != fan.days.size) return null
    val days = fan.days.last()
    fun at(key: String) = oipdNum(known(fan.line(key)).lastOrNull())
    return F13Panel(
        "Probability fan", "median", false, fan.days.map { "${fixed(it, 0)}d" }, median, null, 2,
        "Price at expiry by days to expiry, read from each fitted distribution. At ${fixed(days, 0)} days the median is ${at("0.50")} and nine in ten outcomes lie between ${at("0.05")} and ${at("0.95")}.",
        listOfNotNull(spot?.let { s -> "spot" to fan.days.map { s } }),
        across = F13Across(at = fan.days, ticks = ends(fan.days) { "${fixed(it, 0)}d" }),
        bands = listOf(F13Band("5–95%", known(fan.line("0.05")), known(fan.line("0.95"))), F13Band("25–75%", known(fan.line("0.25")), known(fan.line("0.75")))),
    )
}

/** v1 `distChart` draws the first two on two y-axes in one box, here they stand under each other; then v1's `smileChart`. */
fun oipdCharts(e: OipdExpiry): List<F13Panel> {
    // The parts of a curve past the quoted strikes are a dashed series of their own: no quote holds them (#2773).
    val past = e.prices.map { e.quoted != null && it !in e.quoted }
    fun byPrice(title: String, name: String, values: List<Double>, digits: Int, method: String): F13Panel? {
        if (e.prices.isEmpty()) return null
        val outside = "$name past the quotes"
        // It starts on the last quoted point, so the line has no hole.
        val more = if (true !in past) emptyList() else listOf(outside to known(values).mapIndexed { i, v -> v.takeIf { (i - 1..i + 1).any { past.getOrElse(it) { false } } } })
        val note = e.quoted?.takeIf { more.isNotEmpty() }?.let { " Dashed: outside the quoted strikes used, ${jsString(JsonPrimitive(it.start))} to ${jsString(JsonPrimitive(it.endInclusive))}, where the curve is an estimate." } ?: ""
        return F13Panel(
            title, name, false, e.prices.map { fixed(it, 2) }, known(values).mapIndexed { i, v -> v.takeIf { !past[i] } }, null, digits, method + note, more,
            across = F13Across(at = e.prices, ticks = ends(e.prices) { fixed(it, 0) }, unit = "Price ", names = true), dashed = more.map { it.first }.toSet(),
        )
    }
    val ks = (e.market + e.fit).map { it.first }.filter { it.isFinite() }.distinct().sorted()
    fun iv(of: List<Pair<Double, Double>>) = of.toMap().let { by -> ks.map { k -> by[k]?.takeIf { it.isFinite() }?.times(100) } }
    return listOfNotNull(
        byPrice("Risk-neutral distribution", "PDF", e.pdf, 4, "How the implied probability is spread over the price at expiry. Half of it lies between ${oipdNum(e.quantile("p25"))} and ${oipdNum(e.quantile("p75"))}."),
        byPrice("Cumulative probability", "CDF", e.cdf, 3, "The probability of ending below each price. It reaches one half at ${oipdNum(e.quantile("median"))}."),
        if (ks.isEmpty()) null else F13Panel(
            "SVI volatility smile", "SVI fit", false, ks.map { fixed(it, 3) }, iv(e.fit), null, 1,
            "Implied volatility by log(K / F), the strike against the forward: ${e.market.size} quotes and the curve fitted to them.",
            listOf("Market IV" to iv(e.market)), unit = F13Unit.Percent, across = F13Across(at = ks, ticks = ends(ks) { fixed(it, 2) }, unit = "log(K / F) ", names = true), points = setOf("Market IV"), joined = true,
        ),
    )
}

// ── the saved view: the web's keys; never the expiry, which is a day and not a way to look ──

/** [tab] is the web's: `prob`, `map`, or `odds` for the "Fed & CPI" view. */
data class OipdPlace(val tab: String = "prob", val measure: String? = null)
val OIPD_VIEW_KEYS = setOf("filters", "query", "focal", "tab", "measure")

fun oipdPlace(state: JsonObject?) = OipdPlace(state?.str("tab")?.takeIf { it == "map" || it == "odds" } ?: "prob", state?.str("measure"))
fun oipdView(place: OipdPlace, filters: FilterState, query: String, focal: String?, other: Map<String, JsonElement> = emptyMap()) = JsonObject(
    other + mapOf(
        "filters" to filtersToJson(filters.copy(q = query), REL_RULES), "query" to JsonPrimitive(query), "focal" to (focal?.let(::JsonPrimitive) ?: JsonNull),
        "tab" to JsonPrimitive(place.tab),
    ) + (place.measure?.let { mapOf("measure" to JsonPrimitive(it)) } ?: emptyMap()),
)
fun oipdTicker(typed: String?): String? = typed?.trim()?.uppercase()?.takeIf(TICKER::matches)
