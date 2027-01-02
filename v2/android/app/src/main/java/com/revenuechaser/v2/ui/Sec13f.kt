package com.revenuechaser.v2.ui

import com.revenuechaser.v2.repo.fnv1a32
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.doubleOrNull
import java.text.CollationKey
import java.text.Collator
import java.util.Locale
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.min

/*
 * The SEC 13F board as pure functions, the twin of the web's `v2/web/src/sec13f/data.ts` and `Extras.tsx`
 * (claude-coordinator `repos/revenuechaser/board_sec_13f/plans/2026-12-23_2240_claude-a_v2-sec-13f-board-plan.md`,
 * section 5): what every 13F filer holds of each company, quarter by quarter. Every number on the screen is the server's
 * own text. `Sec13fTest` holds both twins against one invented run (`sec13f.sample.json`).
 */

const val F13_BOARD = "module_sec_13f"
/** The bar has no rule chips, as Co-movement's. */
val F13_RULES = CO_RULES
/** v1's paging. */
const val F13_PAGE = 100
const val F13_CORRECTED = "Dotted line = 5% or more of the number rests on lines the build corrected; the opened row lists them."

class F13Quarter(val key: String, val label: String, val arriving: Boolean)
class F13StatDef(val key: String, val label: String, val table: Boolean)

class F13Head(o: JsonObject) {
    val sub = o.str("sub") ?: ""
    val status = o.objects("status").mapNotNull { it.str("text") }
    val notices = o.texts("notices")
    val help = o.str("help") ?: ""
    val legend = o.texts("legend")
    val mark = o.str("arriving_mark") ?: "*"
    val quarters = o.objects("quarters").map { F13Quarter(it.str("key") ?: "", it.str("label") ?: "", it.truthy("arriving")) }
    val stats = o.objects("stats").map { F13StatDef(it.str("key") ?: "", it.str("label") ?: "", it.truthy("table")) }
    val source = o.str("source") ?: ""
    val stamp = o.str("stamp")
    val meta = filterMeta(o)
    val health = o.obj("provider_health")?.let(::providerHealth)
    /** v1's order: the newest settled quarter's shares, the most first. The server sends the rows in it. */
    val order = Sort(o.str("default_sort") ?: "", desc = true)
    /** The investor types of the Investors tab, and what its tabs open on. */
    val types = o.objects("types").map { F13Type(it.str("tag") ?: "", it.str("label") ?: "", it.num("filers")?.toInt()) }
    val defaults = o.obj("defaults").let { d -> F13Defaults().let { F13Defaults(d?.str("filer") ?: it.filer, d?.str("etf") ?: it.etf, d?.str("type") ?: it.type) } }
    /** The place of the newest quarter that is not still arriving; -1 without one. */
    val newest = quarters.indexOfLast { !it.arriving }

    fun label(q: F13Quarter) = q.label + if (q.arriving) mark else ""

    /** What the list can be sorted by, in the web's column order. */
    val columns: List<ScreenColumn> = buildList {
        add(column("ticker", "Ticker"))
        add(column("sector", "Sector"))
        quarters.forEachIndexed { i, q ->
            add(column("sh_${q.key}", label(q)))
            // The first quarter shown has none before it to compare with.
            if (i > 0) add(column("ch_${q.key}", "${label(q)} Δ%"))
        }
        stats.filter { it.table }.forEach { add(column(it.key, it.label)) }
    }
}

internal fun JsonObject.objects(key: String) = arr(key).mapNotNull { it as? JsonObject }
internal fun JsonObject.texts(key: String) = arr(key).map(::textOf)
internal fun textOf(e: JsonElement?) = (e as? JsonPrimitive)?.takeIf { it !is JsonNull }?.content ?: ""
internal fun numOf(e: JsonElement?) = (e as? JsonPrimitive)?.takeIf { !it.isString }?.doubleOrNull
/** One text for the many cells that have none: 25,000 rows hold some 400,000 cells. */
private fun cellText(e: JsonElement) = textOf(e).let { if (it == DASH) DASH else it }

// ── the rows ──

/** A column of a pack: the texts as v1 draws them, the values it sorts by (NaN for none) and its tones, null for all `zero`. */
class F13Cells(val texts: List<String>, val values: DoubleArray, val tones: List<String>?)

/** One row: what the filters read, and where its cells are. [shown] is the name v1 draws; the row's own name is the one it searches. */
class F13Line(
    val row: FilterRow, val shown: String, val sector: String, val last: Int?, val mark: Boolean, val empty: Boolean,
    private val cells: Map<String, F13Cells>, private val at: Int,
    /** The columns whose number stands for 5% or more on lines the build corrected (#3167). */
    val fixed: Set<String> = emptySet(),
) {
    val ticker get() = row.ticker
    fun text(key: String) = cells[key]?.texts?.getOrNull(at) ?: DASH
    fun value(key: String): Double? = cells[key]?.values?.getOrNull(at)?.takeIf { !it.isNaN() }
    fun tone(key: String) = cells[key]?.tones?.getOrNull(at) ?: "zero"
}

/** Rows column by column (`module_sec_13f/v2_split.pack`): the envelope's first ones and each `ix-<nnn>` part. */
fun f13Lines(pack: JsonObject): List<F13Line> {
    val cells = pack.obj("cells").orEmpty().mapValues { (_, c) ->
        val (texts, values, tones) = (c as JsonArray).let { Triple(it[0] as JsonArray, it[1] as JsonArray, it.getOrNull(2) as? JsonArray) }
        F13Cells(texts.map(::cellText), DoubleArray(values.size) { numOf(values[it]) ?: Double.NaN }, tones?.map(::textOf))
    }
    val shares = cells.filterKeys { it.startsWith("sh_") }.values
    val names = pack.texts("name")
    val sectors = pack.texts("sectors")
    val sector = pack.arr("sector")
    val last = pack.arr("last")
    val marks = pack.arr("mark").mapNotNull { numOf(it)?.toInt() }.toSet()
    val index = pack.arr("index")
    val cap = pack.arr("market_cap")
    val paths = pack.arr("gics_paths").map { p -> (p as JsonArray).map(::textOf) }
    val gics = pack.arr("gics")
    val themes = pack.arr("theme_ids")
    val searched = pack.obj("filter_name")
    // None in a run from before.
    val fixed = pack.obj("fixed").orEmpty().mapValues { (_, rows) -> (rows as JsonArray).mapNotNull { numOf(it)?.toInt() }.toSet() }
    return pack.texts("ticker").mapIndexed { i, ticker ->
        val name = names.getOrElse(i) { "" }
        F13Line(
            FilterRow(
                ticker = ticker, name = searched?.str("$i") ?: name,
                index = (index.getOrNull(i) as? JsonArray)?.map(::textOf).orEmpty(), marketCap = numOf(cap.getOrNull(i)),
                gics = numOf(gics.getOrNull(i))?.toInt()?.let(paths::getOrNull),
                themeIds = (themes.getOrNull(i) as? JsonArray)?.map(::textOf).orEmpty(), rules = emptyMap(),
            ),
            name, numOf(sector.getOrNull(i))?.toInt()?.let(sectors::getOrNull) ?: "", numOf(last.getOrNull(i))?.toInt(), i in marks,
            // v1 `isEmptyRow`: no 13F shares in any quarter shown.
            shares.none { c -> c.values.getOrNull(i).let { it != null && !it.isNaN() && it != 0.0 } },
            cells, i, fixed.filterValues { i in it }.keys,
        )
    }
}

/** The envelope: the head and the first rows of the board's order; [indexParts] more parts hold the rest. */
class F13Run(
    val runId: String, val asof: String?, val head: F13Head, val names: Int, val empties: Int, val first: List<F13Line>,
    val indexParts: Int, private val indexPrefix: String, private val rowsPrefix: String, private val buckets: Long, val cols: List<String>,
    val typePrefix: String,
) {
    fun indexKey(i: Int) = "$indexPrefix${"%03d".format(Locale.US, i)}"
    /** The server hashes a ticker as it is written (`v2_split.fnv1a32`). */
    fun detailKey(ticker: String) = "$rowsPrefix${"%03x".format(Locale.US, fnv1a32(ticker) % buckets)}"
}

/** Null for a run from before this screen, which held other rows and no head. */
fun parseF13(body: ByteArray): F13Run? {
    val o = json.parseToJsonElement(body.decodeToString()) as? JsonObject ?: return null
    val data = o.obj("data") ?: return null
    val head = data.obj("head")?.takeIf { it["quarters"] is JsonArray } ?: return null
    val first = data.obj("first") ?: return null
    val index = data.obj("parts")?.obj("index") ?: return null
    val detail = data.obj("parts")?.obj("detail") ?: return null
    return F13Run(
        o.str("run_id") ?: return null, o.str("data_asof"), F13Head(head), data.num("row_count")?.toInt() ?: 0, data.num("empty_count")?.toInt() ?: 0,
        f13Lines(first), index.num("count")?.toInt() ?: 0, index.str("prefix") ?: "ix-", detail.str("prefix") ?: "rows-", detail.num("buckets")?.toLong()?.coerceAtLeast(1) ?: 1, detail.texts("cols"),
        data.obj("parts")?.obj("type")?.str("prefix") ?: "type-",
    )
}

/** One table, one period (contract §11): the quarter a row's snapshot is of, where it is older than the newest settled one.
 * Such a figure is drawn muted with its quarter, and sorts as missing. */
fun f13Older(line: F13Line, head: F13Head): F13Quarter? = line.last?.takeIf { it < head.newest }?.let(head.quarters::getOrNull)

private fun ofQuarter(key: String) = key.startsWith("sh_") || key.startsWith("ch_")

fun f13Value(line: F13Line, key: String, head: F13Head): Double? = if (!ofQuarter(key) && f13Older(line, head) != null) null else line.value(key)

/** [sort] as the run can do it: null is the board's own order. A quarter leaves the board as new ones come. */
fun f13Sort(sort: Sort?, head: F13Head): Sort? = sort?.takeIf { it != head.order && head.columns.any { c -> c.key == it.key } }

/** The rows in [sort]'s order; a missing value is last either way. Each value is read once, for there are 25,000. */
fun f13Order(lines: List<F13Line>, sort: Sort?, head: F13Head): List<F13Line> {
    if (sort == null) return lines
    if (sort.key != "ticker" && sort.key != "sector") return ranked(lines, sort.desc, naturalOrder<Double>()) { f13Value(it, sort.key, head) }
    val collator = Collator.getInstance(Locale.US)
    val keys = HashMap<String, CollationKey>()
    return ranked(lines, sort.desc, naturalOrder<CollationKey>()) { l ->
        (if (sort.key == "ticker") l.ticker else l.sector).ifEmpty { null }?.let { keys.getOrPut(it) { collator.getCollationKey(it) } }
    }
}

internal fun <T, K : Any> ranked(lines: List<T>, desc: Boolean, order: Comparator<K>, key: (T) -> K?): List<T> {
    val (with, without) = lines.map { it to key(it) }.partition { it.second != null }
    return with.sortedWith { a, b -> order.compare(a.second!!, b.second!!).let { if (desc) -it else it } }.map { it.first } + without.map { it.first }
}

/** What the list shows of the rows at hand. [ready] is false while the rows it needs are not all here: a list ranked over a
 * part of the rows is never shown. */
class F13View(val lines: List<F13Line>, val total: Int, val empties: Int, val ready: Boolean)

/** v1's bar on this board has no Earnings: one in a saved view stays in it and does not filter here. */
fun f13Filters(f: FilterState, query: String) = f.copy(earn = "any", earnFilter = false, rules = emptySet(), q = query)

/** The list needs every row, not the first of the board's own order. */
fun f13Whole(run: F13Run, f: FilterState, sort: Sort?, showEmpty: Boolean) = showEmpty || f13Sort(sort, run.head) != null || f != FilterState(q = f.q) || f.q.isNotBlank()

/** How many index parts the view needs: all, or one more until the pages asked for are full. */
fun f13Want(run: F13Run, have: Int, loaded: List<F13Line>, whole: Boolean, pages: Int): Int = when {
    whole -> run.indexParts
    loaded.count { !it.empty } < min(pages * F13_PAGE, run.names - run.empties) -> min(have + 1, run.indexParts)
    else -> have
}

fun f13View(run: F13Run, loaded: List<F13Line>, complete: Boolean, f: FilterState, sort: Sort?, showEmpty: Boolean, now: java.time.LocalDate): F13View {
    if (!f13Whole(run, f, sort, showEmpty)) return F13View(loaded.filter { !it.empty }, run.names - run.empties, run.empties, true)
    if (!complete) return F13View(emptyList(), 0, run.empties, false)
    val passing = loaded.filter { passAll(it.row, f, now) }
    val shown = f13Order(passing.filter { showEmpty || !it.empty }, f13Sort(sort, run.head), run.head)
    return F13View(shown, shown.size, passing.count { it.empty }, true)
}

fun f13MoreText(left: Int) = "Show ${min(F13_PAGE, left)} more (${coWhole(left)} left)"
fun f13EmptiesText(showing: Boolean, n: Int) = if (showing) "Hide rows with no 13F shares" else "Show ${coWhole(n)} rows with no 13F shares"

// ── one row's detail ──

class F13Cell(val text: String, val tone: String, val title: String?)
/** A quarter whose filer flow breaks: its lines, each with the largest filers under it. */
class F13Break(val quarter: String, val lines: List<Pair<String, List<String>>>)
class F13Series(val labels: List<String>, val shares: List<Double?>, val price: List<Double?>?, val value: List<Double?>, val holders: List<Double?>)
/** One marked quarter's corrected lines, in the server's words: filer, as filed, "shares" or "value", as used (#3167). */
class F13Corrected(val title: String, val note: String, val rows: List<List<String>>)
class F13Detail(
    val ticker: String, val name: String, val sector: String, private val cells: List<F13Cell>, val breaks: List<F13Break>, val series: F13Series, private val cols: List<String>,
    val corrected: List<F13Corrected> = emptyList(),
) {
    fun cell(key: String): F13Cell? = cells.getOrNull(cols.indexOf(key))
}

/** The part's run and the row of [ticker], null when the part has none. */
fun parseF13Detail(data: JsonObject, ticker: String, cols: List<String>): F13Detail? {
    val row = data.obj("rows")?.get(ticker) as? JsonArray ?: return null
    val s = data.obj("series")?.obj(ticker) ?: return null
    fun numbers(key: String) = s.arr(key).map(::numOf)
    return F13Detail(
        ticker, textOf(row[1]), textOf(row[2]),
        (row[3] as JsonArray).map { e -> (e as JsonArray).let { F13Cell(textOf(it[0]), textOf(it[2]), it.getOrNull(3)?.let(::textOf)) } },
        (row[4] as JsonArray).map { b ->
            val (quarter, lines) = b as JsonArray
            F13Break(textOf(quarter), (lines as JsonArray).map { l -> (l as JsonArray).let { textOf(it[0]) to (it[1] as JsonArray).map(::textOf) } })
        },
        F13Series(s.texts("labels"), numbers("shares"), if (s["price"] is JsonArray) numbers("price") else null, numbers("value"), numbers("holders")), cols,
        data.obj("corrected")?.objects(ticker).orEmpty().map { c -> F13Corrected(c.str("title") ?: "", c.str("note") ?: "", c.arr("rows").map { r -> (r as JsonArray).map(::textOf) }) },
    )
}

class F13Stat(val key: String, val label: String, val text: String, val tone: String, val note: String)
private val PERIOD = Regex("^as of [^;]+")

/** The snapshot figures with v1's hover notes. What every note opens with, the quarter, is said once (the first of the pair). */
fun f13Stats(d: F13Detail, head: F13Head): Pair<String, List<F13Stat>> {
    val period = head.stats.firstNotNullOfOrNull { s -> PERIOD.find(d.cell(s.key)?.title ?: "")?.value } ?: ""
    return period to head.stats.mapNotNull { s ->
        val cell = d.cell(s.key) ?: return@mapNotNull null
        val title = cell.title ?: ""
        F13Stat(s.key, s.label, cell.text, cell.tone, if (period.isNotEmpty() && title.startsWith(period)) title.removePrefix(period).removePrefix("; ") else title)
    }
}

class F13QuarterLine(val label: String, val shares: String, val change: String, val tone: String)
/** The quarters shown, newest first, each with v1's hover: the exact count, and the one filed before a split. */
fun f13Quarters(d: F13Detail, head: F13Head): List<F13QuarterLine> = head.quarters.reversed().map { q ->
    val shares = d.cell("sh_${q.key}")
    val change = d.cell("ch_${q.key}")
    F13QuarterLine(head.label(q), shares?.title ?: shares?.text ?: DASH, change?.text ?: "", change?.tone ?: "zero")
}

// ── the charts ──

enum class F13Unit { Number, Percent, Money }
/** An axis that is not a row of quarters (VIX): where each point stands ([at], in its own unit; without it they stand side by
 * side), what is written under it, a [marker] at an index, bars that show calls above and puts below ([mirrored]: both are said
 * without a sign), and the [unit] said before a label. */
class F13Across(
    val at: List<Double>? = null, val ticks: List<String>? = null, val marker: Pair<Double, String>? = null, val mirrored: Boolean = false, val unit: String = "",
    /** The last point is only the end of the axis, not the newest: the legend then holds the names alone until a press. */
    val names: Boolean = false,
)
/** A range drawn pale behind the lines, in the first line's colour. */
class F13Band(val name: String, val low: List<Double?>, val high: List<Double?>)
/** One of v1's panels. From [partialFrom] on a quarter is still arriving: a line goes on dashed into it, a bar is drawn pale. */
class F13Panel(
    val title: String, val name: String, val bars: Boolean, val labels: List<String>, val values: List<Double?>, val partialFrom: Int?, val decimals: Int, val method: String,
    /** The other series on the same axis. */
    more: List<Pair<String, List<Double?>>> = emptyList(),
    /** The axis from zero to this, where charts share one scale. */
    val top: Double? = null, val unit: F13Unit = F13Unit.Number, val across: F13Across? = null,
    val bands: List<F13Band> = emptyList(),
    /** The series drawn as points, without a line. */
    val points: Set<String> = emptySet(),
    /** The series drawn as triangles with the tip on the value; true points up. */
    val wedges: Map<String, Boolean> = emptyMap(),
    /** The series drawn dashed from end to end. */
    val dashed: Set<String> = emptySet(),
    /** The series drawn as short level lines under the points: a point on the same value stands on its line and both are seen. */
    val levels: Set<String> = emptySet(),
    /** A line goes on over a place where it has no value. */
    val joined: Boolean = false,
    /** What the server says of a series' values, by its name; without it the phone writes the number. */
    val words: Map<String, List<String>> = emptyMap(),
    /** Bars of parts: each series stands on the one before it, the first at the base. */
    val stacked: Boolean = false,
    /** The values are powers of two: each step up the axis is a doubling, and its ends are said as what they stand for. */
    val doubling: Boolean = false,
) {
    val series = listOf(name to values) + more
    /** What is drawn of each series: its values, or in a stack the height it ends at; a gap there counts as nothing. */
    val drawn: List<List<Double?>> = if (!stacked) series.map { it.second } else series.indices.map { n -> labels.indices.map { i -> series.take(n + 1).sumOf { it.second.getOrNull(i) ?: 0.0 } } }
    /** A series at a place in words; null is its last known one. */
    fun saidAt(name: String, of: List<Double?>, i: Int?): String = (i ?: of.indexOfLast { it != null }).let { words[name]?.getOrNull(it) ?: said(of.getOrNull(it)) }
    fun said(v: Double?): String = when {
        v == null -> DASH
        across?.mirrored == true -> fixed(abs(v), decimals, grouped = true)
        unit == F13Unit.Money -> f13Money(v)
        else -> fixed(v, decimals, grouped = true) + if (unit == F13Unit.Percent) "%" else ""
    }
}
fun f13Short(labels: List<String>) = labels.map { it.replace(Regex("^20(\\d\\d) "), "$1 ") }

private fun panel(s: F13Series, mark: String, title: String, name: String, values: List<Double?>, bars: Boolean, method: String, filed: Boolean = true, decimals: Int = 0): F13Panel {
    val names = s.labels.filter { it.endsWith(mark) }.map { it.removeSuffix(mark) }
    // A price is not filed by anyone, so nothing of it is still arriving.
    val from = s.labels.indexOfFirst { it.endsWith(mark) }.takeIf { filed && it >= 0 }
    val late = if (from == null) "" else " $mark ${names.joinToString(", ")} still arriving: filed so far, not a drop."
    return F13Panel(title, name + if (from != null) " (filed so far)" else "", bars, f13Short(s.labels), values, from, decimals, method + late)
}

/** v1's four panels, one y-axis each; without a price there are three. The sheet opens with the first and the last. */
fun f13Panels(d: F13Detail, mark: String): List<F13Panel> = d.series.let { s ->
    listOfNotNull(
        panel(s, mark, "${d.ticker} — 13F shares (today's share basis)", "Shares", s.shares, bars = true, "Shares held by every 13F filer, each quarter on today's share basis."),
        s.price?.let { panel(s, mark, "Close (same basis)", "Price", it, bars = false, "The close at the quarter's end, on the same share basis.", filed = false, decimals = 2) },
        panel(s, mark, "Market value held ($)", "Value ($)", s.value, bars = true, "The value the filers reported."),
        panel(s, mark, "Holders", "Holders", s.holders, bars = false, "Filers that reported the name."),
    )
}

// ── v1's number forms of the row extras (`report.EXTRAS_JS`) ──

fun f13Money(v: Double?): String {
    if (v == null) return DASH
    val a = abs(v)
    return when {
        a >= 1e12 -> "$${fixed(v / 1e12, 2)}T"
        a >= 1e9 -> "$${fixed(v / 1e9, 1)}B"
        a >= 1e6 -> "$${fixed(v / 1e6, 0)}M"
        else -> "$${fixed(v / 1e3, 0)}K"
    }
}

fun f13Shares(v: Double?): String {
    if (v == null || v == 0.0) return ""
    val a = abs(v)
    return (if (a >= 1e6) "${fixed(v / 1e6, 1)}M" else if (a >= 1e3) "${fixed(v / 1e3, 0)}K" else fixed(v, 0)) + " sh"
}

fun f13QuarterOf(iso: String?): String = iso?.takeIf { it.length >= 7 }?.let { "${it.take(4)} Q${ceil(it.substring(5, 7).toInt() / 3.0).toInt()}" } ?: ""

// ── what v1 reads for an opened row beside its own numbers ──

/** A cell of v1's three-column list: the figure, a tag beside it, and under it what it is of. */
class F13Item(val main: String, val sub: String? = null, val tag: String? = null, val tone: String = "zero")
/** One quarter of a section's bars: its length is its part of the longest one, and an incomplete one is an outline. */
class F13Bar(val label: String, val text: String, val part: Double, val partial: Boolean)
class F13Section(
    val title: String, val note: String, val says: List<String>, val heads: List<String> = emptyList(),
    /** The list; more than one where v1 has a switch over it (Funds, Market makers and banks). */
    val lists: List<Pair<String, List<List<F13Item>>>> = emptyList(),
    val tag: String? = null, val figures: List<Triple<String, String, String>> = emptyList(),
    /** The market makers' share of the dollars, 0 to 100, drawn as a bar. */
    val share: Double? = null,
    /** Bars with what is said under them, and what is said under the list. */
    val bars: List<F13Bar> = emptyList(), val underBars: String? = null, val underList: String? = null,
)

private fun plural(n: Int, one: String) = "$n ${if (n == 1) one else "${one}s"}"
private fun JsonObject.count(key: String) = num(key)?.toInt() ?: 0
private fun whole(v: Double) = fixed(v, 0, grouped = true)

/** The answer of `/api/sec_13f/<ticker>/extras` in v1's order and words; a section without rows is left out. */
fun f13Extras(d: JsonObject): List<F13Section> = listOfNotNull(
    d.obj("owners")?.takeIf { it.arr("rows").isNotEmpty() }?.let(::owners),
    d.obj("pressure")?.takeIf { (it.obj("regsho")?.count("seen") ?: 0) > 0 || it.arr("halves").isNotEmpty() }?.let(::pressure),
    d.obj("swaps")?.takeIf { it.count("lines") > 0 }?.let(::swaps),
    d.obj("options")?.takeIf { it.count("filers") > 0 }?.let(::options),
    d.obj("prn")?.takeIf { it.arr("rows").isNotEmpty() }?.let(::notes),
    d.obj("lobbying")?.takeIf { it.arr("quarters").isNotEmpty() }?.let(::lobbying),
)

private fun owners(o: JsonObject): F13Section {
    val rows = o.objects("rows")
    val total = o.count("total")
    return F13Section(
        "5% owners (13D / 13G)",
        "A holder files within 10 days of crossing 5% (13D) or by the deadline of its type (13G), so this is earlier than 13F. A group files one line per member; the largest line, the group total, is shown. 13G → 13D: a passive holder now says it may seek to influence the company.",
        listOf("${plural(total, "holder")} of 5% or more by their newest filing in three years${if (total > rows.size) ", largest ${rows.size} shown." else "."}"),
        listOf("Holder", "Filed", "Share"),
        listOf("" to rows.map { r ->
            listOf(
                F13Item(r.str("filer_name") ?: "", tag = if (r.truthy("switched")) "13G → 13D" else null),
                F13Item(r.str("filed") ?: "", if (r.str("kind") == "D") "13D: may seek influence" else "13G: passive"),
                F13Item(r.num("percent")?.let { "${fixed(it, 1)}%" } ?: DASH, r.num("amount")?.takeIf { it != 0.0 }?.let { "${whole(it)} shares" }),
            )
        }),
    )
}

private fun pressure(s: JsonObject): F13Section {
    val g = s.obj("regsho") ?: JsonObject(emptyMap())
    val on = g.truthy("on")
    return F13Section(
        "Short pressure (Reg SHO, fails to deliver)",
        "Reg SHO threshold list: a security with persistent fails to deliver (5 settlement days in a row, 10,000+ shares and 0.5% of shares). Fails to deliver: the SEC publishes them twice a month, about two weeks late, so they support the list flag rather than stand alone. A spike is a half-month peak of 0.5% of the shares or more, the list’s own level; quarter-end and index days can cause one across large caps.",
        listOf(
            if (on) "On the Reg SHO threshold list, ${plural(g.count("days"), "list day")} in a row up to ${g.str("as_of")}."
            else if (g.count("seen") > 0) "Not on the newest Reg SHO list (${g.str("as_of")}); on it ${plural(g.count("seen"), "day")} in six months."
            else "Not on the Reg SHO threshold list in six months.",
        ),
        listOf("Half-month", "Peak fails to deliver", "Of shares"),
        listOf("" to s.objects("halves").take(12).map { h ->
            listOf(
                F13Item(h.str("half") ?: "", tag = if (h.truthy("spike")) "spike" else null), F13Item("${whole(h.num("shares") ?: 0.0)} shares"),
                F13Item(h.num("pct")?.let { "${fixed(it, 2)}%" } ?: DASH),
            )
        }),
        tag = if (on) "Reg SHO" else null,
    )
}

private fun swaps(w: JsonObject): F13Section {
    fun side(label: String, g: JsonObject?): String {
        val parts = listOf("long", "short").mapNotNull { k -> g?.num(k)?.takeIf { it != 0.0 }?.let { "${f13Money(it)} $k" } }
        val funds = g?.count("funds") ?: 0
        return "$label: ${parts.joinToString(", ").ifEmpty { "none" }}${if (funds > 0) " (${plural(funds, "fund")})" else ""}."
    }
    return F13Section(
        "Fund swaps (N-PORT)",
        "Total-return swaps of registered funds (mutual funds and ETFs, not hedge funds) on this one stock, from each fund’s newest N-PORT report in the quarter${w.str("report_date")?.let { " (newest $it)" } ?: ""}. Public about 60 days after the report date, so this is size and trend, not today’s position. Index swaps (SOXL, TQQQ) are not counted, because they name no single stock. A levered fund rebalances daily in the direction of the move.",
        listOf(side("Levered funds, swap at 50% of net assets or more", w.obj("levered")), side("Other funds", w.obj("other"))),
        listOf("Fund", "Swap notional", "Of net assets"),
        listOf("" to w.objects("rows").map { r ->
            val notional = r.num("notional") ?: 0.0
            listOf(
                F13Item(r.str("fund") ?: "", r.num("net_assets")?.takeIf { it != 0.0 }?.let { "net assets ${f13Money(it)}" }, if (r.truthy("levered")) "levered" else null),
                F13Item("${f13Money(abs(notional))} ${if (notional < 0) "short" else "long"}", r.str("report_date")),
                F13Item(r.num("share")?.let { "${fixed(100 * it, 1)}%" } ?: DASH),
            )
        }),
        tag = if ((w.obj("levered")?.count("funds") ?: 0) > 0) "levered" else null,
    )
}

private fun options(o: JsonObject): F13Section {
    fun side(value: Double?, held: Double?, tone: String) = if (value == null || value == 0.0) F13Item(DASH) else F13Item(f13Money(value), f13Shares(held), tone = tone)
    fun rows(key: String) = o.objects(key).map { r ->
        listOf(
            F13Item(r.str("filer_name") ?: r.str("cik") ?: "", tag = if (r.truthy("contracts_read")) "read in contracts" else null),
            side(r.num("call_value"), r.num("call_shares"), "pos"), side(r.num("put_value"), r.num("put_shares"), "neg"),
        )
    }
    val mm = o.num("mm_share")
    return F13Section(
        "Options held (put and call exposure)",
        "13F shows long options only: no written options, no premium, no strike or expiry, no trades. So this is exposure, not a put/call ratio, not volume and not leverage. A line written in contracts, not shares, is read times 100.",
        listOfNotNull(
            "Long puts and calls filers reported for ${f13QuarterOf(o.str("period"))}, in underlying shares and the stock’s dollars. Never added to holders, value or % Out.",
            mm?.let { "${fixed(it, 0)}% of these dollars are market makers and banks (grey), ${fixed(100 - it, 0)}% funds (blue)." },
        ),
        listOf("Filer", "Calls", "Puts"), listOf("Funds" to rows("funds"), "Market makers and banks" to rows("market_makers")),
        figures = listOf(Triple("Filers", "${o.count("filers")}", "zero"), Triple("Calls", f13Money(o.num("call_value")), "pos"), Triple("Puts", f13Money(o.num("put_value")), "neg")),
        share = mm,
    )
}

private fun notes(p: JsonObject) = F13Section(
    "Convertible notes held",
    "Principal (PRN), not shares. Convert holders often short the stock to hedge, so part of the short interest (Short% above) is not a bet on a fall. Shown beside it, never subtracted from it. The issuer is matched by the first six CUSIP characters; when share classes or preferreds share them, the notes go to the class managers hold most.",
    listOf("${f13Money(p.num("par"))} principal across ${plural(p.count("notes"), "note")}, ${plural(p.count("filers"), "filer")}, ${f13QuarterOf(p.str("period"))}."),
    listOf("Filer", "Note", "Principal"),
    listOf("" to p.objects("rows").map { r ->
        listOf(
            F13Item(r.str("filer_name") ?: ""), F13Item(r.str("title_of_class") ?: r.str("name_of_issuer") ?: "", r.str("cusip")),
            F13Item(f13Money(r.num("par")), "${f13Money(r.num("value"))} value"),
        )
    }),
)

/** v1's eight quarters, newest first and one a line, as on the web. */
private fun lobbying(l: JsonObject): F13Section {
    fun usd(v: Double) = if (v >= 1e6) "$${fixed(v / 1e6, 2)}M" else f13Money(v)
    fun quarter(q: JsonObject) = (q.str("quarter") ?: "").let { "${it.take(4)} Q${it.drop(5)}" }
    val quarters = l.objects("quarters")
    val top = quarters.maxOf { it.num("amount") ?: 0.0 }
    val filers = l.objects("filers")
    return F13Section(
        "Lobbying spend (LDA)",
        "A company’s own report already includes what it paid to outside firms, so the two are not added. Companies are matched by name: a subsidiary that files under another name can be missing. Source: LDA.gov, retrieved ${l.str("retrieved") ?: DASH}. Senate Office of Public Records cannot vouch for the data or analyses derived from these data after the data have been retrieved from LDA.gov.",
        listOfNotNull(l.obj("newest")?.let { n ->
            n.num("amount")?.let { "${usd(it)} in ${quarter(n)}${if (n.truthy("in_house")) ", from the company’s own report." else ", the income its outside firms report."}" }
        }),
        listOf("Filer", "For", "Amount"),
        if (filers.isEmpty()) emptyList() else listOf("" to filers.map { f ->
            listOf(
                F13Item(f.str("filer") ?: "", tag = if (f.truthy("in_house")) "in-house" else null), F13Item(f.str("client") ?: ""),
                F13Item(usd(f.num("amount") ?: 0.0), if (f.truthy("counted")) null else "not added"),
            )
        }),
        bars = quarters.asReversed().map { q ->
            val v = q.num("amount")
            F13Bar(quarter(q), (v?.let(::usd) ?: DASH) + if (q.truthy("partial")) "*" else "", if (v == null || top <= 0) 0.0 else v / top, q.truthy("partial"))
        },
        underBars = "* Not complete: not every report is filed or fetched yet, or the company’s own report is missing.".takeIf { quarters.any { it.truthy("partial") } },
        underList = "First ${filers.size} of ${l.count("total")} filers shown.".takeIf { l.count("total") > filers.size },
    )
}

// ── staleness and the saved view ──

class F13Live(val stamp: String?, val drawing: Boolean)

/** v1 draws itself again after a build or on a new day; v2 says so and leaves the press to the reader. */
fun f13Stale(head: F13Head, live: F13Live?): String? = when {
    live?.stamp == null || live.stamp == head.stamp -> null
    head.stamp == null -> "It is not known of which ownership build these rows are. Refresh redraws this page (about 5 minutes)."
    else -> "A newer ownership build (or a new day) is in the store. Refresh redraws this page (about 5 minutes)."
}

/** The state the web's SEC 13F screen saves. [other] is the tabs' picks, and what this app does not know: it goes back as it came. */
fun f13ViewState(filters: FilterState, query: String, sort: Sort?, showEmpty: Boolean, other: JsonObject) = JsonObject(
    other + mapOf(
        "filters" to filtersToJson(filters.copy(q = query), F13_RULES),
        "query" to JsonPrimitive(query),
        "sort" to (sort?.let { JsonObject(mapOf("key" to JsonPrimitive(it.key), "direction" to JsonPrimitive(if (it.desc) "desc" else "asc"))) } ?: JsonNull),
        "showEmpty" to JsonPrimitive(showEmpty),
    ),
)
val F13_VIEW_KEYS = setOf("filters", "query", "sort", "showEmpty", "tab", "mode", "filer", "window", "type", "etf", "etfQuarter", "congressQuery", "insiderQuery", "insiderTrades")
