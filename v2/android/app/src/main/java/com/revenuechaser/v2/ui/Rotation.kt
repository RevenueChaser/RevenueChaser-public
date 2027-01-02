package com.revenuechaser.v2.ui

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.sign

/*
 * Sector Rotation as the phone draws it, the twin of the web's `v2/web/src/rotation/data.ts` and `geometry.ts`: what `/api/rotation/v2`
 * and the reads beside it answer (`module_sector_rotation/v2_split.py`), and v1's page script as plain functions. Pure.
 */

const val ROTATION_BOARD = "module_sector_rotation"
const val ROTATION_PATH = "api/v1/proxy/api/rotation/v2"
const val ROTATION_EXTRAS_PATH = "$ROTATION_PATH/extras"
const val ROTATION_HEAT_PATH = "$ROTATION_PATH/heatmap"
fun rotTrailPath(p: RotPlace) = "$ROTATION_PATH/trail" + if (p.start == null || p.end == null) "" else "?start=${p.start}&end=${p.end}"
fun rotHoldingsPath(ticker: String) = "$ROTATION_PATH/holdings?ticker=$ticker"

// ── the answers ──

/** RS-Ratio and RS-Momentum, 100 in the middle, and the Sunday that ends the week. */
class RotPoint(val ratio: Double, val momentum: Double, val week: String)
class RotName(val ticker: String, val name: String) {
    constructor(o: JsonObject) : this(o.str("ticker") ?: "", o.str("name") ?: "")
}
class RotRanked(o: JsonObject) {
    val ticker = o.str("ticker") ?: ""
    val name = o.str("name") ?: ""
    val quadrant = o.str("quadrant") ?: ""
    val ratio = o.str("ratio") ?: DASH
    val differs = o.str("differs") ?: ""
}
class RotFund(o: JsonObject) {
    val ticker = o.str("ticker") ?: ""
    val name = o.str("name") ?: ""
    val group = o.str("group") ?: ""
    val byData = o.str("by_data") ?: ""
    val quadrant = o.str("quadrant") ?: ""
    val early = o.truthy("early")
    val watch = o.truthy("watch")
    val holds = o.truthy("holds")
    val rs = listOf(o.num("rs_1w"), o.num("rs_1m"), o.num("rs_3m"))
    val ratio = o.num("ratio")
    val momentum = o.num("momentum")
    val close = o.num("close")
    val price = o.str("price") ?: DASH
    /** Null for a fund that is not on the map: a rate, or one without a place this week. */
    val points = if (o["points"] is JsonNull) null else o.arr("points").map(::pointOf)
    val weeksInQuadrant = o.num("weeks_in_quadrant")?.toInt()
    /** The count stopped at a week that is not stored: the run may be longer. */
    val weeksAtLeast = o.truthy("weeks_at_least")
    val differs = o.str("differs") ?: ""
}
private fun pointOf(e: JsonElement): RotPoint? = (e as? JsonArray)?.let { p ->
    RotPoint(numOf(p[0]) ?: return null, numOf(p[1]) ?: return null, textOf(p[2]))
}
class RotMacro(o: JsonObject) {
    val ticker = o.str("ticker") ?: ""
    val block = o.str("block") ?: ""
    val name = o.str("name") ?: ""
    val last = o.str("last") ?: DASH
    val lastDate = o.str("last_date") ?: ""
    val changes = listOf("1w" to "chg_1w", "4w" to "chg_4w", "13w" to "chg_13w").map { (label, key) -> Triple(label, o.obj(key)?.str("text") ?: DASH, o.obj(key)?.num("n")) }
    val pct1y = o.num("pct_1y")?.toInt()?.toString() ?: DASH
    val spark = o.arr("spark").mapNotNull(::numOf)
}
class RotSide(o: JsonObject?) {
    val rows = o?.objects("rows").orEmpty().map { RotName(it) to (it.num("score") ?: 0.0) }
    val empty = o?.str("empty") ?: ""
}
class RotUpVolume(o: JsonObject?) {
    val asof = o?.str("asof") ?: ""
    val up = RotSide(o?.obj("up"))
    val down = RotSide(o?.obj("down"))
    val partial = o?.str("partial") ?: ""
    val about = o?.texts("about").orEmpty()
}
class RotBoard(o: JsonObject) {
    val asOf = o.str("as_of") ?: ""
    val fetched = o.str("fetched") ?: ""
    val sub = o.str("sub") ?: ""
    val help = o.texts("help")
    val notes = o.texts("notes")
    val counts = o.obj("counts").orEmpty().mapValues { numOf(it.value)?.toInt() ?: 0 }
    val early = o.objects("early").map(::RotName)
    val breakdowns = o.objects("breakdowns").map(::RotName)
    val strongest = o.objects("strongest").map(::RotRanked)
    val weakest = o.objects("weakest").map(::RotRanked)
    val groups = o.texts("groups")
    val industry = o.texts("industry").toSet()
    val themes = o.obj("themes").orEmpty().mapValues { (_, v) -> (v as? JsonArray).orEmpty().map(::textOf).toSet() }
    val rows = o.objects("rows").map(::RotFund)
    val byTicker = rows.associateBy { it.ticker }
    val macroNote = o.obj("macro")?.str("note") ?: ""
    val macro = o.obj("macro")?.objects("rows").orEmpty().map(::RotMacro)
    val upVolume = RotUpVolume(o.obj("up_volume"))
    /** The weeks the trail cannot draw because they are not stored; empty when all are. */
    val trailNote = o.str("trail_note") ?: ""
}
/** The board, or v1's sentence for a store without a snapshot. */
class RotAnswer(val board: RotBoard?, val message: String)

private fun answered(body: ByteArray): JsonObject {
    val o = json.parseToJsonElement(body.decodeToString()) as JsonObject
    check(o.truthy("ok")) { leapsReason(o) ?: "the answer is not readable" }
    return o
}
fun parseRotation(body: ByteArray): RotAnswer = answered(body).let { o ->
    check("as_of" in o) { "the answer is not readable" }
    RotAnswer(if (o.str("as_of") == null) null else RotBoard(o), o.str("message") ?: "")
}

/** A fund's money, read after the page: [n] is what a sort reads, [text] what stands there. */
class RotFigure(val n: Double?, val text: String, val title: String = "")
class RotMoney(val flow1w: RotFigure, val flow4w: RotFigure, val holders: RotFigure, val held: RotFigure, val ownersTitle: String) {
    constructor(o: JsonObject) : this(flow(o, "flow_1w"), flow(o, "flow_4w"), words(o, "holders"), words(o, "held"), o.str("owners_title") ?: "")
    companion object {
        private fun flow(o: JsonObject, key: String) = o.obj(key).let { RotFigure(it?.num("pct"), it?.str("text") ?: DASH, it?.str("title") ?: "") }
        private fun words(o: JsonObject, key: String) = o.obj(key).let { RotFigure(it?.num("n"), it?.str("text") ?: DASH) }
        /** "…" while they are read, a dash when they could not be. */
        fun missing(reading: Boolean) = RotFigure(null, if (reading) "…" else DASH).let { RotMoney(it, it, it, it, "") }
    }
}
class RotExtras(o: JsonObject) {
    val earlyNote = o.str("early_note") ?: ""
    val funds = o.obj("funds").orEmpty().mapValues { RotMoney(it.value as JsonObject) }
}
fun parseRotExtras(body: ByteArray) = RotExtras(answered(body))

class RotHolding(o: JsonObject) {
    val ticker = o.str("ticker") ?: ""
    val name = o.str("name") ?: ""
    val industry = o.str("industry") ?: ""
    val weight = o.num("weight") ?: 0.0
    val rs = listOf(o.num("rs_1w"), o.num("rs_1m"), o.num("rs_3m"))
    val close = o.num("close")
}
class RotHoldings(o: JsonObject) {
    val industries = o.str("kind") == "industries"
    val title = o.str("title") ?: ""
    val rows = o.objects("rows").map(::RotHolding)
    val source = o.str("source") ?: ""
    /** The source's label, its address and its licence: a list of TickerInside may not stand without them. */
    val link = o.obj("link")?.let { Triple(it.str("label") ?: "", it.str("url") ?: "", it.str("licence") ?: "") }
    val empty = o.str("empty") ?: ""
    /** v1 says over the weights how much of the fund the list holds. */
    val weightHead = if (industries) "Weight" else "Weight (${rotFixed(rows.sumOf { it.weight }, 1)}%)"
}

class RotStop(o: JsonObject) {
    val ratio = o.num("ratio") ?: 100.0
    val momentum = o.num("momentum") ?: 100.0
    val quadrant = o.str("quadrant") ?: ""
    val rs = listOf(o.num("rs_1w"), o.num("rs_1m"), o.num("rs_3m"))
}
class RotWeek(val week: String, val day: String, val label: String)
class RotTrailFund(o: JsonObject) {
    val ticker = o.str("ticker") ?: ""
    val name = o.str("name") ?: ""
    val group = o.str("group") ?: ""
    val stops = o.arr("points").map { (it as? JsonObject)?.let(::RotStop) }
}
class RotTrail(o: JsonObject) {
    val weeks = o.objects("weeks").map { RotWeek(it.str("week") ?: "", it.str("day") ?: "", it.str("label") ?: "") }
    val start = o.str("start") ?: ""
    val end = o.str("end") ?: ""
    val funds = o.objects("etfs").map(::RotTrailFund)
}

// ── v1's number forms ──

/** A number as v1's server writes it: an exact half goes to the even digit, where the script's `toFixed` ([fixed]) rounds it up. */
fun rotFixed(v: Double, digits: Int): String {
    if ((abs(v) * 2.0.pow(digits + 1)) % 2 != 1.0) return fixed(v, digits)
    val down = floor(abs(v) * 10.0.pow(digits))
    return fixed(sign(v) * (down + down % 2) / 10.0.pow(digits), digits)
}
/** What a move reads as with one digit: -0.03 is no move, so it takes no sign and no tone. */
fun rotRead(v: Double?): Double? = v?.let { rotFixed(it, 1).toDouble().let { shown -> if (shown == 0.0) 0.0 else shown } }
fun rotSigned(v: Double?) = if (v == null) DASH else if (rotRead(v) == 0.0) "0.0%" else "${if (v < 0) "" else "+"}${rotFixed(v, 1)}%"
fun rotTitle(word: String) = word.take(1) + word.drop(1).lowercase()
fun rotLabel(ticker: String, name: String) = if (name.isEmpty()) ticker else "$ticker — $name"
/** The tone of a figure by its sign. */
fun rotTone(v: Double?) = if (v == null || v == 0.0) "zero" else if (v > 0) "pos" else "neg"

// ── where the reader is ──

/** Every choice of the page, in the words an address and a saved view keep (`data.ts` `Place`). */
data class RotPlace(
    val page: String = "map", val group: String = "sector", val theme: String? = null, val weeks: Int = 8, val tab: String = "rotation",
    val universe: String? = null, val period: String = "1D", val scale: String = "fixed", val look: String = "map", val start: String? = null, val end: String? = null,
)
val ROT_WEEKS = listOf(4, 8, 13)
private val DAY = Regex("^\\d{4}-\\d\\d-\\d\\d$")
private val ROT_KEYS = setOf("page", "group", "theme", "weeks", "tab", "universe", "period", "scale", "look", "start", "end", "sort")
fun rotPlace(view: JsonObject?): RotPlace {
    fun said(key: String) = (view?.get(key) as? JsonPrimitive)?.contentOrNull?.ifEmpty { null }
    val range = listOf(said("start"), said("end")).takeIf { r -> r.all { it != null && DAY.matches(it) } }
    return RotPlace(
        page = if (said("page") == "trail") "trail" else "map", group = said("group") ?: "sector", theme = said("theme"),
        weeks = (view?.get("weeks") as? JsonPrimitive)?.intOrNull?.takeIf { it in ROT_WEEKS } ?: 8, tab = if (said("tab") == "flows") "flows" else "rotation",
        universe = said("universe"), period = said("period") ?: "1D", scale = if (said("scale") == "by-spread") "by-spread" else "fixed",
        look = if (said("look") == "list") "list" else "map", start = range?.get(0), end = range?.get(1),
    )
}
/** Only what differs from how the page opens, as on the web; what this app does not know of a web view is kept in [other]. */
fun rotView(p: RotPlace, sort: Sort?, other: Map<String, JsonElement> = emptyMap()): JsonObject {
    fun of(p: RotPlace) = mapOf(
        "page" to p.page, "group" to p.group, "theme" to p.theme, "weeks" to p.weeks, "tab" to p.tab, "universe" to p.universe, "period" to p.period,
        "scale" to p.scale, "look" to p.look, "start" to p.start, "end" to p.end,
    )
    val home = of(RotPlace())
    val kept = of(p).filter { (key, v) -> v != null && v != home[key] }.mapValues { (_, v) -> if (v is Int) JsonPrimitive(v) else JsonPrimitive(v as String) }
    return JsonObject(other + kept + ("sort" to (sort?.let { JsonObject(mapOf("key" to JsonPrimitive(it.key), "direction" to JsonPrimitive(if (it.desc) "desc" else "asc"))) } ?: JsonNull)))
}
fun rotOther(view: JsonObject?) = JsonObject(view.orEmpty() - ROT_KEYS)

/** A group the snapshot does not hold (an old view) shows the first one it does. */
fun rotGroup(d: RotBoard, p: RotPlace) = p.group.takeIf { it in d.groups } ?: "sector".takeIf { it in d.groups } ?: d.groups.firstOrNull() ?: "sector"
/** v1 `rowVisible`: a theme shows its own funds whatever their group; the industry layer holds rows of other groups too. */
fun rotShows(ticker: String, group: String, d: RotBoard, p: RotPlace): Boolean {
    if (p.theme != null) return ticker in d.themes[p.theme].orEmpty()
    val at = rotGroup(d, p)
    return group == at || (at == "industry" && ticker in d.industry)
}

// ── the paths ──

/** One fund's path; [note] is what v1 says of its newest dot, [stops] of each dot of a trail. */
class RotPath(val ticker: String, val label: String, val quadrant: String, val differs: String, val points: List<RotPoint?>, val note: List<String>, val stops: List<List<String>?>? = null)

/** More than seven days between two points: a week between them is not stored, and the line is dashed there. */
fun rotSkipsAWeek(a: RotPoint, b: RotPoint): Boolean {
    val from = toDay(JsonPrimitive(a.week)) ?: return false
    return toDay(JsonPrimitive(b.week))?.isAfter(from.plusDays(7)) == true
}

/** v1 `drawRRG`: funds with a place this week, the last [RotPlace.weeks] weeks of each. */
fun rotPaths(d: RotBoard, p: RotPlace): List<RotPath> = d.rows
    .filter { rotShows(it.ticker, it.group, d, p) && it.points?.lastOrNull() != null }
    .map { RotPath(it.ticker, it.ticker, it.quadrant, it.differs, it.points!!.takeLast(p.weeks), rotDotWords(it)) }

/** What v1's tooltip says of a dot (`rrgTip`); written by its script, so an exact half goes up. A move that reads as zero takes no sign, as in the table. */
fun rotDotWords(f: RotFund): List<String> {
    fun move(v: Double?) = if (v == null) DASH else if (fixed(v, 1).toDouble() == 0.0) "0.0%" else "${if (v > 0) "+" else ""}${fixed(v, 1)}%"
    val last = f.points?.lastOrNull()
    return listOfNotNull(
        "${f.ticker} ${f.name}",
        last?.let { "Ratio ${fixed(it.ratio, 1)} · Momentum ${fixed(it.momentum, 1)}" },
        "${rotTitle(f.quadrant)} for ${if (f.weeksAtLeast) "at least " else ""}${f.weeksInQuadrant} wk · vs SPY 4w ${move(f.rs[1])} · 12w ${move(f.rs[2])}",
        if (f.differs.isEmpty()) null else "position in ${f.differs.lowercase()}, held by the band",
    )
}

/** The trail page's paths: a dot a week, each with v1's words. */
fun rotTrailPaths(t: RotTrail, d: RotBoard, p: RotPlace, hidden: Set<String>): List<RotPath> {
    val weeks = t.weeks.filter { it.week >= t.start && it.week <= t.end }
    return t.funds.filter { rotShows(it.ticker, it.group, d, p) && it.ticker !in hidden }.map { e ->
        val stops = e.stops.mapIndexed { i, s ->
            s?.let {
                listOf(
                    rotLabel(e.ticker, e.name), "${plainDays(weeks[i].day)} (${weeks[i].label}) · ${rotTitle(it.quadrant)}", "RS-Ratio ${fixed(it.ratio, 2)} · RS-Momentum ${fixed(it.momentum, 2)}",
                    "RS 1W ${rotSigned(it.rs[0])} · 1M ${rotSigned(it.rs[1])} · 3M ${rotSigned(it.rs[2])}",
                )
            }
        }
        val last = e.stops.indexOfLast { it != null }.coerceAtLeast(0)
        RotPath(
            // The web names the whole fund here; on this width nine names lie over each other.
            e.ticker, e.ticker, e.stops.getOrNull(last)?.quadrant ?: "", "", e.stops.mapIndexed { i, s -> s?.let { RotPoint(it.ratio, it.momentum, weeks[i].week) } },
            stops.getOrNull(last) ?: listOf(rotLabel(e.ticker, e.name)), stops,
        )
    }
}

// ── the list ──

val ROT_COLUMNS = listOf(
    "ticker" to "Ticker", "name" to "Name", "quadrant" to "Quadrant", "rs_1w" to "RS 1W", "rs_1m" to "RS 1M", "rs_3m" to "RS 3M", "ratio" to "RS-Ratio", "momentum" to "RS-Momentum",
    "close" to "Price", "flow_1w" to "Flow 1W", "flow_4w" to "Flow 4W", "holders" to "Holders", "held" to "$ held",
).map { (key, label) -> column(key, label) }

/** The funds of the pick, in v1's order (Leading, Improving, Weakening, Lagging, the strongest momentum first) or sorted; a missing value is last. */
fun rotList(d: RotBoard, p: RotPlace, sort: Sort?, money: (String) -> RotMoney): List<RotFund> {
    val rows = d.rows.filter { rotShows(it.ticker, it.group, d, p) }
    val by = sortFor(sort, ROT_COLUMNS) ?: return rows
    val order = rows.withIndex().associate { (i, f) -> f.ticker to i.toDouble() }
    fun value(f: RotFund): Any? = when (by.key) {
        "ticker" -> f.ticker
        "name" -> f.name
        "quadrant" -> order[f.ticker]
        "rs_1w" -> f.rs[0]
        "rs_1m" -> f.rs[1]
        "rs_3m" -> f.rs[2]
        "ratio" -> f.ratio
        "momentum" -> f.momentum
        "close" -> f.close
        "flow_1w" -> money(f.ticker).flow1w.n
        "flow_4w" -> money(f.ticker).flow4w.n
        "holders" -> money(f.ticker).holders.n
        else -> money(f.ticker).held.n
    }
    return rows.sortedWith { a, b -> compareValues(value(a), value(b), by.desc) }
}
/** The figures of a row, in the web's two sets of columns: label, text, tone. */
fun rotFigures(f: RotFund, m: RotMoney, tab: String): List<Triple<String, String, String>> {
    fun axis(label: String, v: Double?) = Triple(label, v?.let { rotFixed(it, 1) } ?: DASH, rotTone(rotRead(v?.minus(100))))
    if (tab == "rotation") return listOf("RS 1W", "RS 1M", "RS 3M").mapIndexed { i, label -> Triple(label, rotSigned(f.rs[i]), rotTone(rotRead(f.rs[i]))) } + axis("RS-Ratio", f.ratio) + axis("RS-Mom.", f.momentum)
    return listOf(
        Triple("Price", f.price, "zero"), Triple("Flow 1W", m.flow1w.text, rotTone(m.flow1w.n)), Triple("Flow 4W", m.flow4w.text, rotTone(m.flow4w.n)),
        Triple("Holders", m.holders.text, "zero"), Triple("$ held", m.held.text, "zero"),
    )
}

// ── the map's arithmetic (v1 `drawRRG`, `zoomBy`) ──

/** The zoom and the middle of what is seen, in RS units. */
data class RotLens(val z: Double = 1.0, val cx: Double = 100.0, val cy: Double = 100.0)
/** Zooms round a point of the map; all the way out the middle is 100 again. */
fun rotZoom(lens: RotLens, by: Double, at: Pair<Double, Double>? = null): RotLens {
    val z = (lens.z * by).coerceIn(1.0, 12.0)
    if (z == 1.0) return RotLens()
    if (at == null) return lens.copy(z = z)
    return RotLens(z, at.first + (lens.cx - at.first) * lens.z / z, at.second + (lens.cy - at.second) * lens.z / z)
}
class RotField(val quadrant: String, val x: Double, val y: Double, val w: Double, val h: Double)
/** The scale that holds every path with a little room, the same both ways; [pad] is the margin its numbers stand in. */
class RotFrame(paths: List<RotPath>, private val lens: RotLens, private val side: Double, val pad: Double = 34.0) {
    private val reach = paths.flatMap { it.points }.filterNotNull().fold(1.5) { most, q -> max(most, max(abs(q.ratio - 100), abs(q.momentum - 100))) }
    private val half = (ceil(reach * 2) / 2 + 0.25) / lens.z
    private val s = (side - 2 * pad) / (2 * half)
    val far = side - pad
    /** RS units to a unit of the square. */
    val perUnit = 1 / s
    fun x(v: Double) = pad + (v - lens.cx + half) * s
    fun y(v: Double) = side - pad - (v - lens.cy + half) * s
    /** The value under a place of the square. */
    fun at(px: Double, py: Double) = (lens.cx - half + (px - pad) / s) to (lens.cy + half - (py - pad) / s)
    val fields = run {
        val (x0, y0) = x(100.0).coerceIn(pad, far) to y(100.0).coerceIn(pad, far)
        listOf(
            RotField("LEADING", x0, pad, far - x0, y0 - pad), RotField("WEAKENING", x0, y0, far - x0, far - y0),
            RotField("LAGGING", pad, y0, x0 - pad, far - y0), RotField("IMPROVING", pad, pad, x0 - pad, y0 - pad),
        ).filter { it.w > 0 && it.h > 0 }
    }
    private val step = if (half > 4) 2.0 else if (half > 1.6) 1.0 else if (half > 0.7) 0.5 else 0.25
    private fun along(middle: Double) = generateSequence(ceil((middle - half) / step) * step) { it + step }.takeWhile { it <= middle + half + 1e-9 }.map { fixed(it, 2).toDouble() }.toList()
    val ticksX = along(lens.cx)
    val ticksY = along(lens.cy)
}
/** A grid number as the web prints it: 100, 100.5, 100.25. */
fun rotTick(v: Double) = fixed(v, 2).trimEnd('0').trimEnd('.')
/** The size and the strength of a trail's dot, [age] weeks before the newest. */
fun rotFaded(age: Int) = max(1.2, 6 * 0.55.pow(age)) to max(0.15, 0.9 * 0.55.pow(age))

// ── the stock heatmap (v1 `heatmap.py` `PANEL_JS`) ──

class RotStock(val ticker: String, val name: String, val sector: String, val industry: String, val cap: Double, val moves: List<Double?>)
class RotUniverse(val id: String, val name: String, val stocks: List<RotStock>)
class RotHeat(o: JsonObject) {
    val asOf = o.str("as_of") ?: ""
    val periods = o.texts("periods")
    val stops = o.arr("stops").map { numOf(it) ?: 1.0 }
    /** A universe names its stocks by their place in this list. */
    private val all = o.arr("stocks").map { e -> (e as? JsonArray)?.let { s -> RotStock(textOf(s[0]), textOf(s[1]), textOf(s[2]), textOf(s[3]), numOf(s[4]) ?: 0.0, s.drop(5).map(::numOf)) } }
    val stocks = all.filterNotNull()
    val universes = o.objects("universes").map { u -> RotUniverse(u.str("id") ?: "", u.str("name") ?: "", u.arr("idx").mapNotNull { i -> numOf(i)?.let { all.getOrNull(it.toInt()) } }) }
    fun universe(p: RotPlace) = universes.firstOrNull { it.id == p.universe } ?: universes.firstOrNull()
}
/** [heat] is null when the stores have nothing to draw; then the panel stays away, as in v1. */
class RotHeatAnswer(val heat: RotHeat?)
fun parseRotHeat(body: ByteArray) = RotHeatAnswer(answered(body).obj("map")?.let(::RotHeat))

fun rotPct2(v: Double?) = if (v == null) DASH else "${if (v > 0) "+" else if (v < 0) "−" else ""}${fixed(abs(v), 2)}%"
fun rotCap(b: Double) = if (b >= 1000) "$${fixed(b / 1000, 2)}T" else if (b >= 1) "$${Math.round(b)}B" else "$${Math.round(b * 1000)}M"

class RotHeatGroup(val name: String, val members: List<RotStock>, period: Int) {
    val cap = members.sumOf { it.cap }
    /** The cap-weighted move of the members that have one. */
    val move = members.filter { it.moves.getOrNull(period) != null }.let { known -> known.sumOf { it.cap }.takeIf { it > 0 }?.let { w -> known.sumOf { it.cap * it.moves[period]!! } / w } }
}
/** One universe, one period, and a sector opened alone or none. */
class RotHeatView(h: RotHeat, p: RotPlace, val open: String?) {
    val period = max(0, h.periods.indexOf(p.period))
    val periodName = h.periods.getOrElse(period) { "" }
    val names = h.universe(p)?.stocks.orEmpty().filter { open == null || it.sector == open }
    /** Where a colour is full. By spread it is the 90th percentile of the moves shown, so a quiet day has colours too. */
    val stop: Double
    /** Sectors, or the industries of the open one; the largest first. */
    val groups = names.groupBy { if (open == null) it.sector else it.industry }.map { (name, of) -> RotHeatGroup(name, of, period) }.sortedByDescending { it.cap }
    val legend: String
    val steps: List<Pair<Double, String>>
    init {
        val moves = names.mapNotNull { it.moves.getOrNull(period) }.map(::abs).sorted()
        val plain = h.stops.getOrElse(period) { 1.0 }
        val fixedScale = p.scale == "fixed"
        stop = if (fixedScale || moves.isEmpty()) plain else max(0.5, moves[((moves.size - 1) * 0.9).toInt()])
        legend = (if (fixedScale) "Colour scale fixed at ±${rotTick(plain)}% for $periodName" else "Colour scale ±${fixed(stop, 1)}%: 90 % of the names shown moved less over $periodName") + " (a move past it is full colour)."
        steps = listOf(-1.0, -2 / 3.0, -1 / 3.0, 0.0, 1 / 3.0, 2 / 3.0, 1.0).map { f -> (f * stop).let { v -> v to if (v == 0.0) "0" else "${if (v > 0) "+" else "−"}${fixed(abs(v), if (stop < 4) 1 else 0)}" } }
    }
}
/** How strongly a move colours its tile: up or down, and its share of the full tone; null keeps the plain surface. */
fun rotStrength(v: Double?, stop: Double): Pair<Boolean, Int>? {
    if (v == null) return null
    val t = (v / stop).coerceIn(-1.0, 1.0)
    return (t >= 0) to Math.round(abs(t).pow(0.75) * 78).toInt() + 6
}

data class RotBox(val x: Double, val y: Double, val w: Double, val h: Double)
/** v1's squarified treemap: each item's box in [r], its area its share of the whole; the largest first. */
fun <T> rotSquarify(all: List<T>, r: RotBox, size: (T) -> Double): List<Pair<T, RotBox>> {
    val items = all.filter { size(it) > 0 }.sortedByDescending(size)
    val total = items.sumOf(size)
    if (total == 0.0 || r.w <= 0 || r.h <= 0) return emptyList()
    val k = r.w * r.h / total
    val out = mutableListOf<Pair<T, RotBox>>()
    var free = r
    fun worst(row: List<T>, side: Double): Double {
        val sizes = row.map { size(it) * k }
        val s = sizes.sum()
        return max(side * side * sizes.max() / (s * s), s * s / (side * side * sizes.min()))
    }
    fun lay(row: List<T>) {
        val s = row.sumOf { size(it) * k }
        if (free.w >= free.h) {
            val w = s / free.h
            var y = free.y
            row.forEach { i -> (size(i) * k / w).let { h -> out += i to RotBox(free.x, y, w, h); y += h } }
            free = free.copy(x = free.x + w, w = free.w - w)
        } else {
            val h = s / free.w
            var x = free.x
            row.forEach { i -> (size(i) * k / h).let { w -> out += i to RotBox(x, free.y, w, h); x += w } }
            free = free.copy(y = free.y + h, h = free.h - h)
        }
    }
    var row = emptyList<T>()
    items.forEach { i ->
        val side = min(free.w, free.h)
        if (row.isEmpty() || worst(row + i, side) <= worst(row, side)) row = row + i else { lay(row); row = listOf(i) }
    }
    if (row.isNotEmpty()) lay(row)
    return out
}
