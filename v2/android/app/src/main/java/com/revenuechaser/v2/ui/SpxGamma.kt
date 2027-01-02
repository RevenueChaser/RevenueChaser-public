package com.revenuechaser.v2.ui

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.Lane
import com.revenuechaser.v2.repo.Repository
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.floor
import java.text.DecimalFormat
import java.text.DecimalFormatSymbols
import java.util.Locale

/*
 * The SPX Gamma board as the phone draws it, the twin of the web's `v2/web/src/spxgamma/data.ts`: what `/api/spxgamma/v2` answers,
 * v1's page of one day as groups of blocks (`module_spx_gamma/v2_split.py`). Every sentence and figure is the server's; only the
 * drawings are laid out here. `SpxGammaTest` reads the web's own invented days.
 */

const val SPX_BOARD = "module_spx_gamma"
private const val ROUTE = "api/v1/proxy/api/spxgamma/v2"
const val SPX_DAYS_PATH = "$ROUTE/days"
/** Null is the newest day. [rebuild] builds the day again from the store, where the server would send what it kept. */
fun spxPath(day: String? = null, rebuild: Boolean = false): String {
    val asks = listOfNotNull(day?.let { "day=$it" }, "rebuild=1".takeIf { rebuild })
    return ROUTE + if (asks.isEmpty()) "" else asks.joinToString("&", "?")
}

/** The single-stock view (`module_spx_gamma/v2_stock.py`, #62); "" asks for the names alone. */
fun spxStockPath(ticker: String = "") = "$ROUTE/stock" + if (ticker.isEmpty()) "" else "?ticker=$ticker"

/** What stands under a key, "" where nothing does. */
private fun JsonObject.txt(key: String) = textOf(this[key])
private fun JsonObject.real(key: String) = num(key) ?: 0.0
private fun JsonObject.reals(key: String) = arr(key).map { numOf(it) ?: 0.0 }

/** A text and v1's colour for it: "pos", "neg", "amber", "spot", "flip" or "". */
data class SpxText(val text: String, val tone: String = "")
private fun cell(e: JsonElement?) = if (e is JsonObject) SpxText(e.txt("t"), e.txt("tone")) else SpxText(textOf(e))
data class SpxLevel(val label: String, val value: Double)
private fun levels(o: JsonObject) = o.objects("levels").map { SpxLevel(it.txt("label"), it.real("value")) }

class SpxPair(val label: String, val value: SpxText, val more: String)
/** [badges] with what the web says under the pointer. */
class SpxCard(val title: String, val tag: String, val badges: List<Pair<SpxText, String>>, val legs: List<SpxText>, val blocks: List<SpxBlock>)
class SpxStep(val n: String, val step: String, val reading: String, val state: SpxText, val on: Boolean)
class SpxTile(val tile: RelTile, val tone: String)
/** [mark] stands on the expiry that goes next. */
class SpxExpiry(val name: String, val value: Double, val text: String, val mark: String)
/** A level of the price ladder; spot is a rung of its own. */
class SpxRung(val label: String, val value: String, val note: String, val at: Double?, val spot: Boolean = false)
/** A column of the strikes by expiry; [note] is how many days away it is. */
class SpxColumn(val name: String, val note: String)
/** [outside]: what lies past the strikes shown. */
class SpxStrike(val strike: String, val cells: List<OipdCell>, val outside: Boolean)
class SpxOdds(val name: SpxText, val share: String, val text: String, val hourly: String) {
    val part = (share.removeSuffix("%").toFloatOrNull() ?: 0f) / 100
}
class SpxZone(val name: SpxText, val range: String, val gamma: String, val note: String)
class SpxBand(val title: SpxText, val tag: String, val value: String, val text: String)

sealed interface SpxBlock {
    class Note(val text: String, val foot: Boolean) : SpxBlock
    class Head(val text: String) : SpxBlock
    class Pairs(val rows: List<SpxPair>) : SpxBlock
    class Table(val head: List<String>, val rows: List<List<SpxText>>, val note: String) : SpxBlock
    class Cards(val cards: List<SpxCard>) : SpxBlock
    class Items(val items: List<String>) : SpxBlock
    class Fold(val title: String, val blocks: List<SpxBlock>) : SpxBlock
    class Steps(val rows: List<SpxStep>) : SpxBlock
    /** One value that stands out, between its name and what is said about it. */
    class Big(val label: String, val value: String, val note: String) : SpxBlock
    /** v1's level tiles with the price each stands at, null for a level the day has not. */
    class Levels(val spot: Double?, val rows: List<SpxRung>) : SpxBlock
    /** Net GEX by expiry; [total] is what the bars add up to. */
    class Expiries(val rows: List<SpxExpiry>, val total: String) : SpxBlock {
        val low = minOf(0.0, rows.minOfOrNull { it.value } ?: 0.0)
        val span = (maxOf(0.0, rows.maxOfOrNull { it.value } ?: 0.0) - low).takeIf { it > 0 } ?: 1.0
        /** Where a value stands between the lowest and the highest bar, 0 to 1. */
        fun at(v: Double) = ((v - low) / span).toFloat()
    }
    /** Net GEX by strike and expiry, the highest strike on top; spot stands before the row [spotAt]. */
    class Grid(val columns: List<SpxColumn>, val rows: List<SpxStrike>, val totals: List<String>, val spot: String, val spotAt: Int) : SpxBlock
    class Tiles(val tiles: List<SpxTile>) : SpxBlock
    /** A bold line and what follows from it. */
    class Rules(val rows: List<Pair<String, String>>) : SpxBlock
    class Odds(val rows: List<SpxOdds>) : SpxBlock
    class Legend(val rows: List<SpxText>) : SpxBlock
    class Zones(val rows: List<SpxZone>) : SpxBlock
    class Bands(val rows: List<SpxBand>) : SpxBlock
    /** v1's chain of causes: a mark, its name, what happens. */
    class Chain(val rows: List<Triple<String, String, String>>) : SpxBlock
    class Bias(val text: SpxText, val facts: List<Pair<String, String>>) : SpxBlock
    class Week(o: JsonObject) : SpxBlock {
        class Bar(val x: Double, val y: Double, val w: Double, val h: Double, val tone: String, val title: String)
        val w = o.real("w"); val h = o.real("h"); val left = o.real("left"); val right = o.real("right"); val top = o.real("top"); val bottom = o.real("bottom")
        val label = o.txt("label")
        val bars = o.objects("bars").map { Bar(it.real("x"), it.real("y"), it.real("w"), it.real("h"), it.txt("tone"), it.txt("title")) }
        val grid = o.objects("grid").map { it.real("y") to it.txt("label") }
        val ticks = o.objects("ticks").map { it.real("x") to it.txt("label") }
        val spot = o.obj("spot")?.let { it.real("x") to it.txt("label") }
        val flip = o.obj("flip")?.let { it.real("x") to it.txt("label") }
    }
    class Map(o: JsonObject) : SpxBlock {
        /** [back]: the zone covers only the last so many sessions; null is the whole window. [said]: its ends in the legend. */
        class Zone(val name: String, val low: Double, val high: Double, val tone: String, val back: Int?, val said: String)
        val title = o.txt("title")
        val lines = o.texts("lines")
        val low = o.real("lo"); val high = o.real("hi")
        val dates = o.texts("dates")
        val closes = o.arr("closes").map(::numOf)
        val levels = levels(o)
        val zones = o.objects("zones").map { Zone(it.txt("name"), it.real("lo"), it.real("hi"), it.txt("tone"), it.num("back")?.toInt(), it.txt("said")) }
    }
    class Tornado(o: JsonObject) : SpxBlock {
        val title = o.txt("title")
        val range = o.real("range")
        val strikes = o.reals("strikes"); val values = o.reals("values"); val texts = o.texts("texts")
        val levels = levels(o)
        /** Only a single stock's chart has one: its strikes and levels keep their cents, and nothing is said of its dealers. */
        val unit = o.str("unit")
        val spot = levels.firstOrNull { it.label == if (unit == null) "Spot" else "Close" }?.value
    }
    class Cumulative(o: JsonObject) : SpxBlock {
        val title = o.txt("title")
        val strikes = o.reals("strikes"); val values = o.reals("values")
        val levels = levels(o)
    }
}

/** A kind this app does not know yet is left out. */
private fun blocks(o: JsonObject): List<SpxBlock> = o.objects("blocks").mapNotNull(::block)
private fun block(o: JsonObject): SpxBlock? = when (o.txt("kind")) {
    "note" -> SpxBlock.Note(o.txt("text"), o.txt("tone") == "foot")
    "head" -> SpxBlock.Head(o.txt("text"))
    "pairs" -> SpxBlock.Pairs(o.objects("rows").map { SpxPair(it.txt("k"), SpxText(it.txt("v"), it.txt("tone")), it.txt("more")) })
    "table" -> SpxBlock.Table(o.texts("head"), o.arr("rows").map { row -> (row as? JsonArray).orEmpty().map(::cell) }, o.txt("note"))
    "cards" -> SpxBlock.Cards(o.objects("cards").map { SpxCard(it.txt("title"), it.txt("tag"), it.objects("badges").map { b -> SpxText(b.txt("t"), b.txt("tone")) to b.txt("title") }, it.arr("legs").map(::cell), blocks(it)) })
    "list" -> SpxBlock.Items(o.texts("items"))
    "fold" -> SpxBlock.Fold(o.txt("title"), blocks(o))
    "steps" -> SpxBlock.Steps(o.objects("rows").map { SpxStep(it.txt("n"), it.txt("step"), it.txt("reading"), SpxText(it.txt("state"), it.txt("tone")), it.truthy("on")) })
    "verdict", "hero" -> SpxBlock.Big(o.txt("label"), o.txt("value"), o.txt("note"))
    "levels" -> SpxBlock.Levels(o.num("spot"), o.objects("rows").map { SpxRung(it.txt("label"), it.txt("value"), it.txt("note"), it.num("at")) })
    "expiries" -> SpxBlock.Expiries(o.objects("rows").map { SpxExpiry(it.txt("name"), it.real("value"), it.txt("text"), it.txt("mark")) }, o.txt("total"))
    "grid" -> SpxBlock.Grid(
        o.objects("columns").map { SpxColumn(it.txt("name"), it.txt("note")) },
        o.objects("rows").map { r -> SpxStrike(r.txt("strike"), r.objects("cells").map { OipdCell(it.txt("t"), it.num("step")?.toInt() ?: 0, it.truthy("lead")) }, r.truthy("outside")) },
        o.texts("totals"), o.txt("spot"), o.num("spot_at")?.toInt() ?: 0,
    )
    "tiles" -> SpxBlock.Tiles(o.objects("tiles").map { SpxTile(RelTile(it.txt("label"), it.txt("value"), listOfNotNull(it.str("note"))), it.txt("tone")) })
    "rules" -> SpxBlock.Rules(o.objects("rows").map { it.txt("k") to it.txt("v") })
    "odds" -> SpxBlock.Odds(o.objects("rows").map { SpxOdds(SpxText(it.txt("name"), it.txt("tone")), it.txt("pct"), it.txt("text"), it.txt("hourly")) })
    "legend" -> SpxBlock.Legend(o.arr("rows").map(::cell))
    "zones" -> SpxBlock.Zones(o.objects("rows").map { SpxZone(SpxText(it.txt("name"), it.txt("tone")), it.txt("range"), it.txt("gamma"), it.txt("note")) })
    "bands" -> SpxBlock.Bands(o.objects("rows").map { SpxBand(SpxText(it.txt("title"), it.txt("tone")), it.txt("tag"), it.txt("value"), it.txt("text")) })
    "chain" -> SpxBlock.Chain(o.objects("rows").map { Triple(it.txt("icon"), it.txt("label"), it.txt("text")) })
    "scale" -> SpxBlock.Rules(o.arr("rows").map { row -> (row as? JsonArray).orEmpty().map(::textOf) }.map { it.firstOrNull().orEmpty() to it.drop(1).joinToString(" → ") })
    "bias" -> SpxBlock.Bias(SpxText(o.txt("text"), o.txt("tone")), o.objects("facts").map { it.txt("label") to it.txt("value") })
    "week" -> SpxBlock.Week(o)
    "map" -> SpxBlock.Map(o)
    "tornado" -> SpxBlock.Tornado(o)
    "cumulative" -> SpxBlock.Cumulative(o)
    else -> null
}

class SpxGroup(o: JsonObject) {
    val id = o.txt("id")
    val title = o.txt("title")
    val label = o.txt("label")
    /** Closed until it is opened, as in v1. */
    val fold = o.truthy("fold")
    val blocks = blocks(o)
}
class SpxPage(o: JsonObject) {
    val day = o.txt("day")
    val newest = o.str("newest")
    val builtFrom = o.txt("built_from")
    val banners = o.texts("banners")
    val builder = o.txt("builder")
    val title = o.txt("title")
    val chips = o.arr("chips").map(::cell)
    val line = o.txt("line")
    val help = o.texts("help")
    val groups = o.objects("groups").map(::SpxGroup).distinctBy { it.id }
    val footer = o.txt("footer")
    val source = o.txt("source")
}
/** [page] is null while no day is stored; [message] then says so. */
class SpxAnswer(val page: SpxPage?, val message: String)
fun parseSpxGamma(body: ByteArray): SpxAnswer {
    val o = json.parseToJsonElement(body.decodeToString()) as JsonObject
    check(o.truthy("ok") && "day" in o) { leapsReason(o) ?: "the answer is not readable" }
    return SpxAnswer(if (o.str("day") == null) null else SpxPage(o), o.txt("message"))
}

/** A day of v1's calendar: [weekday] 0 is Monday; one that is not [stored] is fetched, not opened. */
class SpxDay(o: JsonObject) {
    val day = o.txt("day")
    val weekday = o.num("weekday")?.toInt() ?: 0
    val stored = o.truthy("stored")
    val tone = o.txt("tone")
    val title = o.txt("title").ifEmpty { day }
}
/** The calendar as months of Monday-to-Friday weeks, as v1 draws it. */
fun spxMonths(days: List<SpxDay>): List<Pair<String, List<List<SpxDay?>>>> = days.groupBy { it.day.take(7) }.map { (name, all) ->
    val weeks = mutableListOf<MutableList<SpxDay?>>()
    all.forEach { d ->
        if (weeks.isEmpty() || d.weekday == 0) weeks += MutableList(5) { null }
        if (d.weekday in 0..4) weeks.last()[d.weekday] = d
    }
    name to weeks
}

/** `2026-12-11`, `1d` is `11 Dec · 1d`: the days beside it say which year. */
fun spxColumnName(c: SpxColumn): String = if (c.note.isEmpty()) c.name else "${plainDays(c.name).dropLast(5)} · ${c.note}"

// ── a table on a phone: a row under its first cell ──

/** Which columns stand beside each other as figures, how many to a line, and which are said in a line of their own. */
class SpxColumns(val beside: List<Int>, val perLine: Int, val under: List<Int>)
/** [narrow]: the table stands in a card, where a line has room for two. */
fun spxColumns(t: SpxBlock.Table, narrow: Boolean = false): SpxColumns {
    val columns = 1 until maxOf(t.head.size, t.rows.maxOfOrNull { it.size } ?: 0)
    fun longest(i: Int) = t.rows.maxOfOrNull { it.getOrNull(i)?.text?.length ?: 0 } ?: 0
    fun name(i: Int) = t.head.getOrNull(i).orEmpty().length
    val (beside, under) = columns.partition { longest(it) <= 20 && name(it) <= 26 }
    return SpxColumns(beside, if (!narrow && beside.size != 4 && beside.all { longest(it) <= 12 && name(it) <= 15 }) 3 else 2, under)
}

// ── the drawings ──

private fun whole(v: Double) = fixed(v, 0, grouped = true)
fun spxLevel(l: SpxLevel) = "${l.label} ${whole(l.value)}"
/** A strike or a level of [t]: 392.5 stays 392.5 on a stock. */
fun spxAt(t: SpxBlock.Tornado, v: Double): String = if (t.unit == null) whole(v) else DecimalFormat("#,##0.##", DecimalFormatSymbols(Locale.US)).format(v)
fun spxSaid(t: SpxBlock.Tornado, levels: List<SpxLevel>) = levels.joinToString(" · ") { "${it.label} ${spxAt(t, it.value)}" }

/** The levels from the highest price down with spot among them (#3265); the ones that print one price are one rung, a level
 * without a price stands last. */
fun spxLadder(b: SpxBlock.Levels): List<SpxRung> {
    val rungs = b.rows.groupBy { if (it.at == null) it.label else it.value }.values.map { same ->
        SpxRung(same.joinToString(" · ") { it.label }, same[0].value, same.map { it.note }.filter { it.isNotEmpty() }.joinToString(" · "), same[0].at)
    }
    return (rungs + listOfNotNull(b.spot?.let { SpxRung("Spot", whole(it), "", it, spot = true) })).sortedByDescending { it.at ?: Double.NEGATIVE_INFINITY }
}

/** The strikes the tornado opens with; all of them on a press. */
const val SPX_NEAREST = 15
/** A line of the tornado, from the highest strike down: a strike with its bar, or the levels that stand above it. */
sealed interface SpxBar {
    class Strike(val strike: Double, val value: Double, val text: String) : SpxBar
    class Mark(val levels: List<SpxLevel>, val text: String) : SpxBar
}
/** The [SPX_NEAREST] strikes nearest spot, or [all], and the levels among them. A level on a strike stands right above it. */
fun spxBars(t: SpxBlock.Tornado, all: Boolean): List<SpxBar> {
    val spot = t.spot ?: t.strikes.getOrNull(t.strikes.size / 2) ?: return emptyList()
    val shown = t.strikes.indices.sortedBy { abs(t.strikes[it] - spot) }.take(if (all) t.strikes.size else SPX_NEAREST).sortedByDescending { t.strikes[it] }
    if (shown.isEmpty()) return emptyList()
    val range = t.strikes[shown.last()]..t.strikes[shown.first()]
    val waiting = t.levels.filter { all || it.value in range }.sortedByDescending { it.value }.toMutableList()
    fun marks(over: Double?): List<SpxBar> {
        val here = waiting.filter { over == null || it.value >= over }
        waiting -= here
        return if (here.isEmpty()) emptyList() else listOf(SpxBar.Mark(here, spxSaid(t, here)))
    }
    return shown.flatMap { i -> marks(t.strikes[i]) + SpxBar.Strike(t.strikes[i], t.values.getOrElse(i) { 0.0 }, t.texts.getOrElse(i) { DASH }) } + marks(null)
}
/** The levels that stand at none of the [bars]: they are said under them. */
fun spxOutside(t: SpxBlock.Tornado, bars: List<SpxBar>): List<SpxLevel> {
    val said = bars.filterIsInstance<SpxBar.Mark>().flatMap { it.levels }
    return t.levels.filter { it !in said }
}
/** What a bar's full length stands for: v1's 95th percentile, or the longest of the [bars]. */
fun spxScale(t: SpxBlock.Tornado, bars: List<SpxBar>, fit: Boolean): Double {
    val longest = bars.filterIsInstance<SpxBar.Strike>().maxOfOrNull { abs(it.value) } ?: 0.0
    return (if (fit) longest else t.range).takeIf { it > 0 } ?: longest.takeIf { it > 0 } ?: 1.0
}

/** Where a level stands on an axis of strikes that are not evenly apart: between its two neighbours, by its distance. */
fun spxBetween(strikes: List<Double>, value: Double): Double {
    val after = strikes.indexOfFirst { it >= value }
    if (after == -1) return strikes.size - 1.0
    if (after == 0) return 0.0
    return after - 1 + (value - strikes[after - 1]) / (strikes[after] - strikes[after - 1])
}
/** The liquidity layer in the 13F charts' form. Its bands are said under it; the zero crossing is its mark. */
fun spxLayer(c: SpxBlock.Cumulative) = F13Panel(
    c.title, "Cumulative Net GEX", bars = false, labels = c.strikes.map(::whole), values = c.values, partialFrom = null,
    decimals = if (c.values.any { abs(it) >= 1000 }) 0 else 1,
    method = "The running sum of Net GEX over the strikes within 5% of spot, from the lowest up.",
    across = F13Across(marker = c.levels.firstOrNull { it.label == "Zero crossing" }?.let { spxBetween(c.strikes, it.value) to spxLevel(it) }, names = true),
)

/** Moves labels apart that would stand on each other, keeping their order and staying inside [low]..[high]. */
fun spxSpread(at: List<Double>, gap: Double, low: Double, high: Double): List<Double> {
    val order = at.indices.sortedBy { at[it] }
    val out = at.toMutableList()
    var last = low - gap
    order.forEach { last = maxOf(out[it], last + gap); out[it] = last }
    last = high + gap
    order.asReversed().forEach { last = minOf(out[it], last - gap); out[it] = last }
    return out
}
/** Round values between [low] and [high], at most eight of them. */
fun spxRound(low: Double, high: Double): List<Double> {
    val step = listOf(5.0, 10.0, 25.0, 50.0, 100.0, 250.0, 500.0).firstOrNull { (high - low) / it <= 8 } ?: 1000.0
    val first = ceil(low / step).toInt()
    return (first..floor(high / step).toInt()).map { it * step }
}

// ── the saved view: the web's keys ──

/** Which groups stand open. The day is not kept: a view opened next week must not show last week's. */
fun spxView(folds: Set<String>, other: Map<String, JsonElement> = emptyMap()) = JsonObject(other + ("folds" to JsonArray(folds.map(::JsonPrimitive))))
fun spxFolds(state: JsonObject?) = state?.arr("folds").orEmpty().mapNotNull { e -> (e as? JsonPrimitive)?.takeIf { it.isString }?.content }.toSet()

// ── the reads ──

/** A name of the option watch list; [day] is null for one without a recent chain. */
class SpxName(val ticker: String, val day: String?)
/** What a typed text finds: the names that start with it first. */
fun spxFound(names: List<SpxName>, typed: String): List<SpxName> = typed.trim().uppercase().let { t -> names.filter { t in it.ticker }.sortedByDescending { it.ticker.startsWith(t) } }

/** The single-stock view with [ticker] asked for, "" with none. [page] is what it shows: the name before until that one is read, or
 * when it [failed]; without one [message] says why. */
class SpxStock(val ticker: String, val page: SpxPage?, val message: String, val names: List<SpxName>, val reading: Boolean = false, val failed: String? = null)
fun spxStock(ticker: String, o: JsonObject) = SpxStock(
    ticker, if (o.str("day") == null) null else SpxPage(o), o.txt("message"), o.objects("names").map { SpxName(it.txt("t"), it.str("day")) },
)

/** The older [day] the reader picked. [page] is what the screen shows: the one before until that day is read, or when it [failed]. */
class SpxPicked(val day: String, val page: SpxPage?, val reading: Boolean = true, val failed: String? = null)

/** The newest day, kept on the phone as the other boards are, and an older one when it is picked. */
class SpxState(private val door: Door, private val repo: Repository) {
    val board = Lane(::parseSpxGamma)
    val days = MutableStateFlow<List<SpxDay>?>(null)
    /** Why the calendar could not be read; null while it stands. */
    val unread = MutableStateFlow<String?>(null)
    val picked = MutableStateFlow<SpxPicked?>(null)
    val fetch = BoardFetch(door, "spxgamma", "date")
    /** The single-stock view; null is the SPX view. */
    val stock = MutableStateFlow<SpxStock?>(null)

    /** [again] is a press of Refresh: the open day is built again from the store; with no day open it only asks again. */
    suspend fun read(again: Boolean = false) {
        // The stock view reads its own name, and like an older day only on a press or after a failure.
        stock.value?.let { if (again || it.failed != null) openStock(it.ticker); return }
        readIndex(again)
    }

    private suspend fun readIndex(again: Boolean = false) {
        val older = picked.value
        board.run(repo, SPX_BOARD, spxPath(rebuild = again && older == null && board.parsed.value?.page != null))
        newsRead(door, SPX_DAYS_PATH).onSuccess { o ->
            days.value = o.objects("days").map(::SpxDay)
            unread.value = null
        }.onFailure { unread.value = it.message ?: "no answer" }
        // A day already on screen is not read again on its own: only a press, or a failure before, asks for it.
        if (older != null && picked.value === older && (again || older.failed != null)) pick(older.day, again)
    }

    /** "" opens the single-stock view with no name, null goes back to SPX. */
    suspend fun openStock(ticker: String?) {
        val before = stock.value
        val asked = ticker?.let { SpxStock(it, before?.page, "", before?.names.orEmpty(), reading = true) }
        stock.value = asked
        if (asked == null) return
        val got = newsRead(door, spxStockPath(asked.ticker)).mapCatching { o ->
            withContext(Dispatchers.Default) { runCatching { spxStock(asked.ticker, o) }.getOrNull() } ?: error("the answer is not readable")
        }
        // Another name or the SPX view was opened meanwhile.
        if (stock.value !== asked) return
        stock.value = got.getOrElse { SpxStock(asked.ticker, asked.page, "", asked.names, failed = it.message ?: "no answer") }
    }

    /** v1's Fetch of one day. The chain can hold no session for it: the run then builds the last one before it. */
    suspend fun fetchDay(day: String, pollMs: Long = 2_000L) {
        if (!fetch.run(listOf(day), pollMs)) return
        // Also while the stock view is open: the sentence below is about the calendar as it stands now.
        readIndex()
        val built = days.value.orEmpty().lastOrNull { it.stored && it.day <= day }?.day.takeIf { unread.value == null }
        if (built != day && unread.value == null) fetch.say("The stored option chain has no session of $day, so the Fetch built the last one before it.")
        pick(built)
    }

    /** Null, or the newest day: the newest day. */
    suspend fun pick(day: String?, rebuild: Boolean = false) {
        if (day == null || day == board.parsed.value?.page?.day) {
            picked.value = null
            return
        }
        val asked = SpxPicked(day, picked.value?.page ?: board.parsed.value?.page)
        picked.value = asked
        val got = newsRead(door, spxPath(day, rebuild)).mapCatching { o ->
            if (o.str("day") == null) error(o.str("message") ?: "it is not stored")
            withContext(Dispatchers.Default) { runCatching { SpxPage(o) }.getOrNull() }?.takeIf { it.day == day } ?: error("the answer is not readable")
        }
        // Another day was picked meanwhile: that one reads its own.
        if (picked.value !== asked) return
        picked.value = got.fold({ SpxPicked(day, it, reading = false) }, { SpxPicked(day, asked.page, reading = false, failed = it.message) })
    }
}
