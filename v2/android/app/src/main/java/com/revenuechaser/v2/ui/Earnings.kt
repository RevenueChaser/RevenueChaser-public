package com.revenuechaser.v2.ui

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.time.LocalDate
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.log10
import kotlin.math.pow

/*
 * The Earnings Radar as the phone draws it, the twin of the web's `v2/web/src/earnings/data.ts`: what `/api/earnings/v2` answers,
 * the page v1's last run wrote (`module_earnings_radar/v2_split.py`). Every figure is v1's, its words are made plain in `EarnWords.kt`;
 * only the drawings are laid out here. `EarningsTest` reads the web's own invented page.
 */

const val EARN_BOARD = "module_earnings_radar"
private const val ROUTE = "api/v1/proxy/api/earnings/v2"
/** [again] has the server read the written page anew, where it would send what it kept. */
fun earnPath(again: Boolean = false) = if (again) "$ROUTE?refresh=1" else ROUTE

/** v1's five chips over the table; what each keeps is worked out with the page (`passes`). */
val EARN_RULES = RuleChips("Show", linkedMapOf("score6" to "Score ≥ 6", "accel" to "Accelerating", "bull" to "Bullish lean", "liq" to "Liquid", "wl" to "Watchlist"))
/** The views this app draws; their names are the page's ([ErPage.tabs]). */
val EARN_TABS = listOf("scan", "earnings", "gex", "full")

private fun JsonObject.txt(key: String) = textOf(this[key])
private fun JsonObject.real(key: String) = num(key) ?: 0.0
private fun pairsOf(e: JsonElement?) = (e as? JsonArray).orEmpty().map { p -> (p as? JsonArray).orEmpty().map(::textOf) }.map { it.firstOrNull().orEmpty() to it.getOrElse(1) { "" } }

/** A word in v1's tone ("pos", "neg", "amber", "sky", "muted" or "") with what v1 shows under the pointer. */
open class ErSaid(o: JsonObject) {
    val text = o.txt("t")
    val tone = o.txt("tone")
    val tip = o.txt("tip")
}
class ErBar(o: JsonObject) : ErSaid(o) { val high = o.real("h") }
/** `cut`: the EPS numbers change basis between the quarter before and this one. */
class ErChip(o: JsonObject) : ErSaid(o) { val cut = o.truthy("cut") }
/** [tick] is where the level stands on its scale and [at] where its letter does, held clear of its neighbours; both in %. */
class ErLevel(o: JsonObject) {
    val key = o.txt("key"); val kind = o.txt("kind"); val name = o.txt("name"); val strike = o.txt("strike"); val tip = o.txt("tip")
    val tick = o.real("tick"); val at = o.real("at")
}
/** The closes since the last report on v1's 80 by 33 field, whose top is at 6. */
class ErLine(o: JsonObject) {
    val points = o.arr("points").map { p -> (p as? JsonArray).orEmpty().map { numOf(it) ?: 0.0 } }.filter { it.size == 2 }.map { it[0] to it[1] }
    val base = o.real("base")
    val from = "${o.txt("from")} ${o.txt("at")}"
    val now = "${o.txt("now")} ${o.txt("to")}".trim()
}
class ErCell(o: JsonObject) : ErSaid(o) {
    val sub = o.txt("sub")
    /** A trade call, and the tone it is filled with: the only filled thing on the board. */
    val call = o.txt("call")
    val badge = o.truthy("badge")
    val marks = o.objects("marks").map(::ErSaid)
    val fill = o.num("fill")
    val pips = o.num("pips")?.toInt()
    val of = o.num("of")?.toInt() ?: 0
    val lit = o.txt("lit")
    val bars = o.objects("bars").map(::ErBar)
    val chips = o.objects("chips").map(::ErChip)
    val tag = o.txt("tag")
    val line = o.obj("line")?.let(::ErLine)
    val levels = o.objects("levels").map(::ErLevel)
    /** It needs the width of the screen: a drawing. */
    val drawn = bars.isNotEmpty() || chips.isNotEmpty() || line != null || levels.isNotEmpty()
    /** What v1 shows under the pointer on the cell and on its parts, once each. */
    val tips = (listOf(tip) + (marks + bars + chips).map { it.tip } + levels.map { it.tip }).filter { it.isNotEmpty() }.distinct()
}

class ErQuarter(o: JsonObject) {
    val q = o.txt("q"); val date = o.txt("date")
    val implied = o.num("implied"); val actual = o.num("actual")
    val eps = o.num("eps_actual"); val epsEst = o.num("eps_est")
    val revenue = o.num("revenue_actual"); val revenueEst = o.num("revenue_est")
    private val words = o.obj("words") ?: JsonObject(emptyMap())
    fun said(key: String) = words.txt(key)
    val moveTone = toneOf(actual)
    val epsTone = if (eps == null || epsEst == null) "" else toneOf(eps - epsEst)
    /** The move was larger than the options implied. */
    val over = actual != null && implied != null && abs(actual) > abs(implied)
}
private fun toneOf(v: Double?) = if (v == null || v == 0.0) "" else if (v > 0) "pos" else "neg"
class ErFigures(o: JsonObject) { val move = pairsOf(o["move"]); val eps = pairsOf(o["eps"]); val revenue = pairsOf(o["revenue"]) }
class ErTile(o: JsonObject) { val label = o.txt("label"); val value = o.txt("value"); val tone = o.txt("tone"); val note = o.txt("note") }
class ErRule(o: JsonObject) { val rule = o.txt("rule"); val role = o.txt("role"); val tone = o.txt("tone"); val why = o.txt("why") }
/** v1's drawer of one name. */
class ErCard(o: JsonObject) {
    val tiles = o.objects("tiles").map(::ErTile)
    val rules = o.objects("rules").map(::ErRule)
    /** An axis per rule that returned data, from -1 to 1. */
    val radar = o.objects("radar").map { it.txt("label") to it.real("v") }
    val structure = o.objects("structure").map { Triple(it.txt("k"), it.txt("v"), it.txt("tone")) }
    val quarters = o.objects("quarters").map(::ErQuarter)
    /** Why no revenue is shown; empty on a page written before 27 Dec 2026. */
    val noRevenue = o.txt("noRevenue")
    /** By the number of quarters shown; empty with no quarter. */
    val figures = o.obj("figures").orEmpty().mapValues { (_, f) -> ErFigures(f as? JsonObject ?: JsonObject(emptyMap())) }
}
class ErName(o: JsonObject, fact: JsonObject?) {
    val ticker = o.txt("ticker"); val name = o.txt("name"); val session = o.txt("session")
    val passes = o.texts("passes").toSet()
    /** What each column sorts by: a number, a word, or nothing. */
    val sort = o.obj("sort").orEmpty().mapValues { (_, v) -> numOf(v) ?: textOf(v).ifEmpty { null } }
    val cells = o.obj("cells").orEmpty().mapValues { (_, v) -> ErCell(v as? JsonObject ?: JsonObject(emptyMap())) }
    val card = ErCard(o.obj("card") ?: JsonObject(emptyMap()))
    /** What the filters read; a name the filter fields do not know has only its ticker and its name. */
    val fact = factOf(fact ?: JsonObject(mapOf("ticker" to JsonPrimitive(ticker), "name" to JsonPrimitive(name))))
        .copy(earnings = null, rules = EARN_RULES.chips.keys.associateWith { if (it in passes) "pass" else "fail" })
}
class ErColumn(o: JsonObject) { val id = o.txt("id"); val label = o.txt("label"); val group = o.txt("group"); val sort = o.txt("sort"); val tip = o.txt("tip") }
/** [closed]: v1 opens the page with this section folded. */
class ErSection(val title: String, val names: List<ErName>, val closed: Boolean)
class ErPart(o: JsonObject) { val text = o.txt("t"); val tone = o.txt("tone"); val strong = o.truthy("strong") }

/** The page of the last run; a run with no event or no card has no section, and then it may have no boxes either. */
class ErPage(o: JsonObject) {
    val sub = o.txt("sub")
    val notices = o.texts("notices")
    val gates = o.arr("gates").map { line -> (line as? JsonArray).orEmpty().mapNotNull { (it as? JsonObject)?.let(::ErPart) } }
    val columns = o.objects("columns").map(::ErColumn)
    /** v1's help, and what it shows under the pointer on the heads of its table. */
    val help = (listOf(o.txt("help")) + columns.filter { it.tip.isNotEmpty() }.map { "${it.label}: ${it.tip}" }).filter { it.isNotEmpty() }.joinToString("\n\n")
    val groups = o.obj("groups").orEmpty().mapValues { (_, v) -> textOf(v) }
    val views = o.objects("views").associate { it.txt("key") to it.texts("columns") }
    val tabs = o.objects("views").map { it.txt("key") to it.txt("name") }.filter { it.first in EARN_TABS }
    private val kit = o.obj("kit") ?: JsonObject(emptyMap())
    val meta = filterMeta(JsonObject(mapOf("filters" to (kit.obj("meta") ?: JsonObject(emptyMap())))))
    val sections = kit.objects("rows").associateBy { it.txt("ticker") }.let { facts ->
        o.objects("sections").map { s -> ErSection(s.txt("title"), s.objects("rows").map { ErName(it, facts[it.txt("ticker")]) }, s.truthy("closed")) }
    }
    val names = sections.flatMap { it.names }
    /** v1's closed boxes under the table, in the form the shared fold draws. */
    val folds = o.objects("folds").map { f -> f.txt("title") to f.objects("blocks").mapNotNull(::foldBlock) }
}
/** A kind this app does not know yet is left out. */
private fun foldBlock(o: JsonObject): SpxBlock? = when (o.txt("kind")) {
    "head" -> SpxBlock.Head(o.txt("text"))
    "note" -> SpxBlock.Note(o.texts("lines").joinToString("\n"), foot = false)
    "table" -> SpxBlock.Table(o.texts("head"), o.arr("rows").map { row -> (row as? JsonArray).orEmpty().map { SpxText(textOf(it)) } }, "")
    else -> null
}

/** [page] is null where no page is written, or another version of the board wrote it: [message] says which and [hint] what comes next. */
class ErAnswer(val page: ErPage?, val message: String, val hint: String, val lastSync: String, val asof: String?)
/** The page without events prints its time as the clock's own code. */
private val STAMP = Regex("""(\d{4}-\d\d-\d\d)T(\d\d:\d\d):[\d.]+\+00:00""")
fun parseEarnings(body: ByteArray): ErAnswer {
    val o = json.parseToJsonElement(body.decodeToString()) as JsonObject
    check(o.truthy("ok") && o.str("state") != null) { leapsReason(o) ?: "the answer is not readable" }
    return ErAnswer(if (o.txt("state") in setOf("page", "empty")) ErPage(plainPage(o)) else null, o.txt("message"), o.txt("hint"), STAMP.replace(o.txt("last_sync"), "$1 $2 UTC"), o.str("asof"))
}

// ── which names, in which order ──

/** This board has no filter on the earnings week, as v1: one that came with a saved view is not read here. */
fun earnPasses(n: ErName, f: FilterState, now: LocalDate) = passAll(n.fact, f.copy(earn = "any"), now)
fun earnBar(p: ErPage, f: FilterState, now: LocalDate) = barFilters(f, p.meta, now, chips = EARN_RULES).filter { it.id != "earnings" }

/** A section with the names the filters leave, sorted within it; [count] reads "3/12" while something is filtered. [closed] until it is
 * pressed; a search unfolds the ones it finds a name in, as v1. */
class ErShown(val title: String, val count: String, val names: List<ErName>, val closed: Boolean)
fun earnShown(p: ErPage, f: FilterState, sort: Sort?, now: LocalDate): List<ErShown> {
    val filtered = earnBar(p, f, now).any { it.on }
    val key = p.columns.firstOrNull { it.id == sort?.key }?.sort
    return p.sections.map { s ->
        val left = s.names.filter { earnPasses(it, f, now) }
        val names = if (sort?.key == "ticker") left.sortedWith { a, b -> compareValues(a.ticker, b.ticker, sort.desc) }
        else if (sort == null || key.isNullOrEmpty()) left else left.sortedWith { a, b -> compareValues(a.sort[key], b.sort[key], sort.desc) }
        ErShown(s.title, if (filtered) "${left.size}/${s.names.size}" else "${s.names.size}", names, s.closed && (f.q.isBlank() || names.isEmpty()))
    }
}
fun earnColumns(p: ErPage) = p.columns.filter { it.sort.isNotEmpty() || it.id == "ticker" }.map { ScreenColumn(it.id, it.label, "number", null, "", null) }

/** What every card has in its head, so a view does not say it again. */
val EARN_HEAD = setOf("ticker", "name", "price", "bias", "action", "datetime", "tradeBy")
/** The columns of a view under the head of a card, in v1's order. */
fun earnBody(p: ErPage, tab: String): List<ErColumn> = p.views[tab].orEmpty().filter { it !in EARN_HEAD }.mapNotNull { id -> p.columns.firstOrNull { it.id == id } }

// ── the drawings ──

/** v1's scale of the report move: 0 in the middle, the largest move or implied move on it and 15% over. */
fun earnReach(quarters: List<ErQuarter>): Double = 1.15 * maxOf(1.0, quarters.maxOfOrNull { maxOf(abs(it.implied ?: 0.0), abs(it.actual ?: 0.0)) } ?: 1.0)
/** v1's `yAxisLabels`: round steps of 1, 2, 5 or 10, about five over the scale. */
fun earnTicks(max: Double): List<Double> {
    val raw = 2 * max / 5
    val size = 10.0.pow(floor(log10(raw)))
    val by = size * when { raw / size <= 1 -> 1; raw / size <= 2 -> 2; raw / size <= 5 -> 5; else -> 10 }
    return generateSequence(ceil(-max / by)) { it + 1 }.map { it * by }.takeWhile { it <= max + 1e-9 }.map { if (it == 0.0) 0.0 else it }.toList()
}
fun earnRevenue(quarters: List<ErQuarter>) = F13Panel(
    "Revenue ($)", "Actual", bars = true, labels = quarters.map { it.q }, values = quarters.map { it.revenue }, partialFrom = null, decimals = 0, method = "Reported revenue of each quarter.",
    more = if (quarters.any { it.revenueEst != null }) listOf("Consensus" to quarters.map { it.revenueEst }) else emptyList(), unit = F13Unit.Money, across = F13Across(),
    words = mapOf("Actual" to quarters.map { it.said("revenue") }),
)
fun earnEps(quarters: List<ErQuarter>) = F13Panel(
    "EPS ($)", "Actual", bars = false, labels = quarters.map { it.q }, values = quarters.map { it.eps }, partialFrom = null, decimals = 2, method = "Reported EPS of each quarter against the consensus before it.",
    more = listOf("Consensus" to quarters.map { it.epsEst }), points = setOf("Actual"), levels = setOf("Consensus"), across = F13Across(),
    words = mapOf("Actual" to quarters.map { it.said("eps") }, "Consensus" to quarters.map { it.said("est") }),
)

// ── the saved view: the web's keys ──

val EARN_VIEW_KEYS = setOf("tab", "window", "sort", "filters")
/** The web's column set of Full and its hidden columns are not this app's: they stay as they came, in [other]. */
fun earnView(tab: String, window: Int, sort: Sort?, filters: FilterState, other: Map<String, JsonElement> = emptyMap()) = JsonObject(
    other + mapOf(
        "tab" to JsonPrimitive(tab), "window" to JsonPrimitive("$window"), "filters" to filtersToJson(filters, EARN_RULES),
        "sort" to (sort?.let { JsonObject(mapOf("key" to JsonPrimitive(it.key), "direction" to JsonPrimitive(if (it.desc) "desc" else "asc"))) } ?: JsonNull),
    ),
)
fun earnTab(state: JsonObject?) = state?.str("tab")?.takeIf { t -> t in EARN_TABS } ?: EARN_TABS.first()
fun earnWindow(state: JsonObject?) = if (state?.str("window") == "4") 4 else 8
