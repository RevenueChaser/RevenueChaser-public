package com.revenuechaser.v2.ui

import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.text.Collator
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.math.abs

/*
 * The Investors, ETFs, Congress and Insiders tabs of SEC 13F as pure functions, the twin of the web's `v2/web/src/sec13f/tabs.ts`:
 * what the dashboard answers, and v1's words for it. `Sec13fTabsTest` holds both twins against `tabs.sample.json`.
 */

// ── where the reader is ──

val F13_TABS = listOf("Tickers", "Investors", "ETFs", "Congress", "Insiders")
val F13_WINDOWS = listOf("12" to "3 years", "20" to "5 years", "all" to "All quarters")

/** What the tabs open on; v1's own, for a board that is not there to say them. */
data class F13Defaults(val filer: String = "1067983", val etf: String = "VTI", val type: String = "value_investor")
class F13Type(val tag: String, val label: String, val filers: Int?)

/** The open tab and the picks of the four beside Tickers. Null: the default, or the last one picked on this phone. */
data class F13Place(
    val tab: String = "Tickers", val group: Boolean = false, val filer: String? = null, val window: String = "20", val type: String? = null,
    val etf: String? = null, val etfQuarter: String? = null, val congressQuery: String = "",
    val insiderQuery: String = "", val insidersAll: Boolean = false,
)

private val SEGMENT = Regex("^[A-Za-z0-9_:+-]+(\\.[A-Za-z0-9_:+-]+)*$") // the door's own rule for a piece of a path
/** `core/view_store.py` keeps no longer text in a saved view. */
const val F13_TEXT_MAX = 60
private fun idOf(v: String?) = v?.takeIf { it.length <= F13_TEXT_MAX && SEGMENT.matches(it) }

/** The place of a saved view; what does not fit is left at its default. */
fun f13Place(view: JsonObject?): F13Place = F13Place(
    tab = F13_TABS.firstOrNull { it.lowercase() == view?.str("tab") } ?: "Tickers",
    group = view?.str("mode") == "group",
    filer = idOf(view?.str("filer")),
    window = F13_WINDOWS.firstOrNull { it.first == view?.str("window") }?.first ?: "20",
    type = idOf(view?.str("type")),
    etf = idOf(view?.str("etf")),
    etfQuarter = idOf(view?.str("etfQuarter")),
    congressQuery = view?.str("congressQuery")?.take(F13_TEXT_MAX) ?: "",
    insiderQuery = view?.str("insiderQuery")?.take(F13_TEXT_MAX) ?: "",
    insidersAll = view?.str("insiderTrades") == "all",
)

/** A place as a saved view keeps it: with the picks on the screen, so that a default stays that pick when another one is
 * remembered later. */
fun F13Place.toView(defaults: F13Defaults): Map<String, JsonPrimitive> = mapOf(
    "tab" to tab.lowercase(), "mode" to if (group) "group" else "filer", "filer" to (filer ?: defaults.filer), "window" to window,
    "type" to (type ?: defaults.type), "etf" to (etf ?: defaults.etf), "etfQuarter" to etfQuarter, "congressQuery" to congressQuery,
    "insiderQuery" to insiderQuery, "insiderTrades" to if (insidersAll) "all" else "sided",
).mapValues { (_, v) -> v?.let(::JsonPrimitive) ?: JsonNull }

/** The last filer, ETF and investor type picked on this phone, under v1's names. */
interface F13Kept {
    fun get(key: String): String?
    fun set(key: String, value: String)
}
fun F13Place.withKept(kept: F13Kept?) = if (kept == null) this else copy(filer = filer ?: idOf(kept.get("filer")), etf = etf ?: idOf(kept.get("etf")), type = type ?: idOf(kept.get("type")))

// ── the charts ──

/** The numbers of one of v1's figures (`module_sec_13f/v2_split.lines_of`). */
class F13Lines(val x: List<String>, val lines: List<Pair<String, List<Double?>>>)
private fun JsonObject.lines(key: String): F13Lines? = obj(key)?.let { o -> F13Lines(o.texts("x"), o.objects("lines").map { l -> (l.str("name") ?: "") to l.arr("y").map(::numOf) }) }

private const val OTHER = "Other"
private fun percent(v: Double?, digits: Int = 1) = v?.let { "${fixed(it, digits)}%" } ?: DASH
private fun share(v: Double?) = percent(v?.times(100))
private fun count(v: Double?) = v?.let { fixed(it, 0, grouped = true) } ?: DASH

/** The quarters that every filer has closed: a line ends there, for a quarter still arriving is a part of itself. With it the
 * sentence that names what is left out. */
private fun closed(all: F13Lines, mark: String): Pair<F13Lines, String> {
    val n = all.x.count { !it.endsWith(mark) }
    val left = all.x.drop(n).joinToString(", ") { it.removeSuffix(mark) }
    return F13Lines(all.x.take(n), all.lines.map { (name, y) -> name to y.take(n) }) to if (left.isEmpty()) "" else " The lines end before $left."
}

/** The named holdings as lines. v1 stacks them with "Other" on top; a chart here has at most six lines, so what is left is said. */
fun f13Holdings(all: F13Lines, title: String, note: String, mark: String): F13Panel? {
    val (upTo, left) = closed(all, mark)
    val other = upTo.lines.firstOrNull { it.first == OTHER }?.second
    val rest = if (other.isNullOrEmpty()) "" else " $OTHER is not drawn: ${percent(other.last())} in ${upTo.x.last()}."
    val named = upTo.lines.filter { it.first != OTHER }.ifEmpty { return null }
    return F13Panel(title, named.first().first, false, f13Short(upTo.x), named.first().second, null, 1, note + rest + left, named.drop(1), unit = F13Unit.Percent)
}

/** One small chart a sector, all on one scale. */
fun f13Sectors(all: F13Lines, mark: String): List<F13Panel> {
    val upTo = closed(all, mark).first
    val top = upTo.lines.maxOfOrNull { (_, y) -> y.maxOfOrNull { it ?: 0.0 } ?: 0.0 }?.takeIf { it > 0 } ?: 1.0
    return upTo.lines.map { (name, y) -> F13Panel(name, name, false, f13Short(upTo.x), y, null, 1, "", top = top * 1.08, unit = F13Unit.Percent) }
}

/** Bought and sold on one axis, and the net below on its own. "Sold" comes negative. */
fun f13Flow(all: F13Lines, label: String, mark: String): List<F13Panel> {
    val last = all.x.lastOrNull() ?: return emptyList()
    val of = "The numbers are those of ${if (last.endsWith(mark)) "${last.removeSuffix(mark)}, filed so far" else last}."
    val from = all.x.indexOfFirst { it.endsWith(mark) }.takeIf { it >= 0 }
    fun bars(title: String, names: List<String>, method: String): F13Panel? = all.lines.filter { it.first in names }.ifEmpty { null }?.let { l ->
        F13Panel(title, l.first().first, true, f13Short(all.x), l.first().second, from, 0, "$method $of", l.drop(1), unit = F13Unit.Money)
    }
    return listOfNotNull(
        bars("$label: bought and sold ($)", listOf("Bought", "Sold"), "Dollars that filers in both quarters bought (up) and sold (down)."),
        bars("Net ($)", listOf("Net"), "Bought less sold."),
    )
}

// ── a list ──

/** [filed] is what the filing had, where the build corrected the figure (#3167); [under] is a second figure below it. */
class F13Figured(val label: String, val text: String, val tone: String = "zero", val filed: String? = null, val under: String? = null)
/** One row of a tab's list: who it is, its figures, and what stands under them. [values] is what a sort reads. */
class F13Drawn(
    val id: Int, val symbol: String?, val title: String, val tag: String?, val sub: String, val figures: List<F13Figured>, private val values: Map<String, Any?>,
    val foot: String = "", val link: Pair<String, String?>? = null, val after: String = "",
) {
    fun value(key: String): Any? = values[key]
    fun named(name: String) = F13Drawn(id, symbol, title, tag, name, figures, values, foot, link, after)
}

internal fun column(key: String, label: String) = ScreenColumn(key, label, "number", null, "", null)
val F13_FILER_COLUMNS = listOf(column("ticker", "Ticker"), column("weight", "Weight"), column("value", "Value"), column("change", "Shares vs prior"))
val F13_ETF_COLUMNS = listOf(column("holding", "Holding"), column("weight", "Weight"), column("value", "Value"), column("shares", "Shares"), column("change", "Change in shares"))
val F13_SOLD_COLUMNS = listOf(column("holding", "Holding"), column("value", "Value before"))
val F13_CONGRESS_COLUMNS = listOf(column("ticker", "Ticker"), column("member", "Member"), column("trade", "Trade"), column("traded", "Traded"), column("filed", "Filed"), column("since", "Price since"), column("spy", "SPY since"))
val F13_INSIDER_COLUMNS = listOf(
    column("ticker", "Ticker"), column("insider", "Insider"), column("trade", "Trade"), column("traded", "Traded"), column("filed", "Filed"),
    column("shares", "Shares"), column("price", "Price"), column("value", "Value"),
)
private val DATES = setOf("filed", "traded")

/** The whole list in [sort]'s order, a missing value last either way. */
fun f13Ranked(rows: List<F13Drawn>, sort: Sort): List<F13Drawn> {
    if (rows.none { it.value(sort.key) is String }) return ranked(rows, sort.desc, naturalOrder<Double>()) { it.value(sort.key) as? Double }
    if (sort.key in DATES) return ranked(rows, sort.desc, naturalOrder<String>()) { it.value(sort.key) as? String }
    val collator = Collator.getInstance(Locale.US)
    return ranked(rows, sort.desc, naturalOrder()) { r -> (r.value(sort.key) as? String)?.ifEmpty { null }?.let(collator::getCollationKey) }
}

private fun toneOf(v: Double) = if (v > 0) "pos" else if (v < 0) "neg" else "zero"
private fun movedOf(change: Double) = if (abs(change) < 0.05) "unchanged" else "${if (change > 0) "+" else ""}${fixed(change, 1)}%"

// ── one filer ──

class F13Filer(o: JsonObject) {
    val name = o.str("name") ?: ""
    val note = o.str("note") ?: ""
    val period = o.str("period")
    val tags = o.texts("tags")
    val series = o.lines("series")
    val rows = o.objects("holdings").mapIndexed { i, h ->
        val ticker = h.str("ticker") ?: ""
        val change = h.num("change")
        val (said, tone) = if (change == null) DASH to "zero" else movedOf(change) to toneOf(change)
        val moved = F13Figured("Shares vs prior", said, tone, h.num("filed_shares")?.let { "${f13Shares(h.num("shares"))}, filed ${f13Shares(it)}" })
        F13Drawn(
            i, ticker, ticker, null, "", listOf(F13Figured("Weight", percent(h.num("weight"))), F13Figured("Value", f13Money(h.num("value")), filed = h.num("filed_value")?.let { "filed ${f13Money(it)}" }), moved),
            mapOf("ticker" to ticker, "weight" to h.num("weight"), "value" to h.num("value"), "change" to change),
        )
    }
    private val s = o.obj("style")
    private val names = s?.num("names")?.let { fixed(it, 0) }
    private val turnover = s?.num("turnover").let { "${share(it)} / q" }
    private val top10 = share(s?.num("top10_share"))

    val tiles = listOf(
        "13F book${s?.str("period")?.let { ", ${f13QuarterOf(it)}" } ?: ""}" to f13Money(s?.num("value")), "Names held" to (names ?: DASH), "Top-10 weight" to top10, "Turnover" to if (s?.num("turnover") == null) DASH else turnover,
    )
    /** v1's four measures, each with what it is; none for a filer without a style row. */
    val style: List<Triple<String, String, String>> = if (s == null) emptyList() else {
        val quarters = s.num("quarters")?.toInt()
        listOf(
            Triple("Turnover", turnover, "Half the summed change of the names' weights, median over the last $quarters quarters"),
            Triple("Holding period", share(s.num("held_share")), "of the book in names held in every one of those $quarters quarters"),
            Triple("Concentration", top10, "the ten largest names' share of the book"),
            Triple("Breadth", "${names ?: DASH} names", "in ${f13QuarterOf(s.str("period"))}"),
        )
    }
}

/** One investor type: a part of the board's own run. */
class F13Group(o: JsonObject) {
    val label = o.str("label") ?: ""
    val note = o.str("note") ?: ""
    val holdings = o.lines("holdings")
    val sectors = o.lines("sectors")
    val flow = o.lines("flow")
}

// ── one ETF ──

class F13Etf(o: JsonObject) {
    val etf = o.str("etf") ?: ""
    val name = o.str("name")
    val quarters = o.objects("quarters").map { (it.str("quarter") ?: "") to (it.str("report_date") ?: DASH) }
    val quarter = o.str("quarter") ?: ""
    private val view = o.obj("view") ?: JsonObject(emptyMap())
    val positions = count(view.num("positions"))
    val noTicker = count(view.num("no_ticker"))
    /** False for the first quarter held: nothing to compare. */
    val compared = view.num("new") != null
    val tiles = listOf(
        "Report date" to (quarters.firstOrNull { it.first == quarter }?.second ?: DASH), "Stock positions" to positions, "Stock value" to f13Money(view.num("value")),
        "New / sold out vs ${o.str("prev_quarter") ?: "quarter before"}" to if (compared) "+${count(view.num("new"))} / −${count(view.num("exits"))}" else DASH,
    )
    val holdings = view.objects("holdings").mapIndexed { i, h -> holding(i, h, sold = false) }
    val sold = view.objects("exited").mapIndexed { i, h -> holding(i, h, sold = true) }

    private fun holding(i: Int, h: JsonObject, sold: Boolean): F13Drawn {
        val ticker = h.str("ticker")
        val title = ticker ?: h.str("name") ?: h.str("isin") ?: DASH
        val said = h.str("change")
        val change = h.num("change")
        val shares = h.num("shares")
        // `new` ranks by all its shares, because that is what was bought; a new CUSIP and no quarter before rank last.
        val drawn = when {
            said == "new" -> F13Figured("Change in shares", "new", "pos")
            said == "changed" -> F13Figured("Change in shares", "new CUSIP")
            change == null -> F13Figured("Change in shares", DASH)
            else -> F13Figured("Change in shares", "${if (change > 0) "+" else if (change < 0) "−" else ""}${count(abs(change))}", toneOf(change))
        }
        return F13Drawn(
            i, ticker, title, if (ticker == null) "no ticker" else null,
            if (ticker == null) listOfNotNull(h.str("isin"), h.str("country")).joinToString(" · ") else h.str("name") ?: "",
            if (sold) listOf(F13Figured("Value before", f13Money(h.num("value"))))
            else listOf(F13Figured("Weight", percent(h.num("weight"), 2)), F13Figured("Value", f13Money(h.num("value"))), F13Figured("Shares", count(shares)), drawn),
            mapOf("holding" to title, "weight" to h.num("weight"), "value" to h.num("value"), "shares" to shares, "change" to if (said == "new") shares else change),
        )
    }
}

// ── Congress ──

private val TRADES = mapOf("buy" to ("Buy" to "pos"), "sell" to ("Sell" to "neg"), "sell_partial" to ("Sell (partial)" to "neg"), "exchange" to ("Exchange" to "zero"))
private val DAY = DateTimeFormatter.ofPattern("MMM d", Locale.US)
private val DAY_OF_YEAR = DateTimeFormatter.ofPattern("MMM d, yyyy", Locale.US)

fun f13Day(iso: String?, now: LocalDate): String {
    val day = iso?.let { runCatching { LocalDate.parse(it) }.getOrNull() } ?: return DASH
    return day.format(if (day.year == now.year) DAY else DAY_OF_YEAR)
}

class F13Congress(o: JsonObject, private val now: LocalDate) {
    private val days = o.num("days")?.toInt() ?: 0
    private val noTicker = o.num("no_ticker") ?: 0.0
    private val repeats = o.num("repeats") ?: 0.0
    private val newest = o.objects("rows").firstOrNull()?.str("filed")
    private val priced = o.str("priced_to")
    /** An answer from before #3268 has no such key, and says nothing of prices. */
    private val asked = "priced_to" in o
    val rows = o.objects("rows").mapIndexed(::trade)
    /** Reports that no program read: who, and the report. */
    val paper: List<Pair<String, Pair<String, String?>>> = o.objects("paper").map { p ->
        "${p.str("member") ?: "Unnamed"} (${p.str("office") ?: ""})" to ("filed ${f13Day(p.str("filed"), now)}" to p.str("url"))
    }

    /** Only a bought share has a tone: a price that rose is no gain to one who sold, and an option is not the share. */
    private fun since(s: JsonObject?, bought: Boolean): F13Figured {
        val own = s?.num("pct")
        if (s == null || own == null) return F13Figured("Price since", DASH)
        val said = movedOf(own)
        val under = listOfNotNull(s.num("spy")?.let { "SPY ${movedOf(it)}" }, s.str("to")?.let { "to ${f13Day(it, now)}" }).joinToString(" · ")
        return F13Figured("Price since", said, if (bought && said != "unchanged") toneOf(own) else "zero", under = under.ifEmpty { null })
    }

    private fun trade(i: Int, t: JsonObject): F13Drawn {
        val (text, side) = TRADES[t.str("type")] ?: ((t.str("type_raw") ?: DASH) to "zero")
        // A bought put is no bet on a rise, so an option has no tone.
        val tone = if (t.str("tag") == "option") "zero" else side
        val since = t.obj("since")
        val ticker = t.str("ticker") ?: ""
        return F13Drawn(
            i, ticker, ticker, t.str("tag"), t.str("asset") ?: "",
            listOf(F13Figured("Trade", text, tone), F13Figured("Amount", t.str("amount") ?: DASH), F13Figured("Traded", if (t.truthy("date_bad")) "unreadable" else f13Day(t.str("traded"), now)), since(since, tone == "pos")),
            mapOf("ticker" to ticker, "member" to t.str("member"), "trade" to text, "traded" to t.str("traded"), "filed" to t.str("filed"), "asset" to t.str("asset"), "since" to since?.num("pct"), "spy" to since?.num("spy")),
            foot = listOfNotNull(t.str("member") ?: DASH, t.str("office"), t.str("owner")).joinToString(" · "),
            link = "filed ${f13Day(t.str("filed"), now)}" to t.str("url"),
            after = t.num("lag")?.let { " · ${fixed(it, 0)} d" } ?: "",
        )
    }

    /** The trades of a ticker, a company or a member. */
    fun matching(query: String): List<F13Drawn> {
        val q = query.trim().lowercase()
        return if (q.isEmpty()) rows else rows.filter { r -> listOf("ticker", "asset", "member").any { (r.value(it) as? String)?.lowercase()?.contains(q) == true } }
    }

    fun caption(hits: Int, query: String): String = when {
        rows.isEmpty() -> "No trade to list."
        hits == 0 -> "No trade matches."
        else -> (if (query.isBlank()) "" else "${coWhole(hits)} of ") + "${coWhole(rows.size)} trades reported in the last $days days, newest report first (${f13Day(newest, now)})." +
            (if (noTicker > 0) " Not listed: ${count(noTicker)} whose asset we could not match to a US ticker (such as municipal and Treasury bonds)." else "") +
            (if (repeats > 0) " ${count(repeats)} repeated on a later report, shown once." else "") + when {
                priced != null -> " Price since: the share's move from the close of the trade day to ${f13Day(priced, now)}, without dividends, and SPY's over the same days."
                asked -> " The prices could not be read, so Price since is empty."
                else -> ""
            }
    }
}

// ── Insiders ──

/** The insiders' trades of every name we keep (#3259), one company's rows as the ticker page has them ([InsiderTrade]). */
class F13Insiders(o: JsonObject, private val now: LocalDate) {
    private val days = o.num("days")?.toInt() ?: 0
    private val nowMs = now.toEpochDay() * 86_400_000L
    private val newest = o.objects("rows").firstOrNull()?.str("filed")
    val rows = o.objects("rows").mapIndexed(::trade)
    /** Of all trades filed in those days the newest are sent; empty when that is all of them. */
    private val cut = o.num("total")?.toInt()?.takeIf { it > rows.size }?.let { "the newest ${coWhole(rows.size)} of ${coWhole(it)} trades" } ?: ""

    private fun trade(i: Int, o: JsonObject): F13Drawn {
        val t = InsiderTrade(o, nowMs)
        val ticker = o.str("ticker") ?: ""
        val filed = o.str("filed")
        return F13Drawn(
            i, ticker, ticker, null, "",
            listOf(
                F13Figured("Trade", t.trade, when (t.side) { "buy" -> "pos"; "sale" -> "neg"; else -> "zero" }), F13Figured("Value", t.worth),
                F13Figured("Shares", if (t.price == DASH) t.shares else "${t.shares} at ${t.price}"), F13Figured("Traded", f13Day(t.day, now)),
            ),
            mapOf("ticker" to ticker, "insider" to t.who, "trade" to t.trade, "traded" to t.day, "filed" to filed, "shares" to o.num("shares"), "price" to o.num("price"), "value" to t.value, "side" to t.side.ifEmpty { null }),
            foot = listOf(t.who, t.role).filter { it.isNotEmpty() }.joinToString(" · "),
            link = "filed ${f13Day(filed, now)}" to null,
            after = if (t.notes.isEmpty()) "" else " · ${t.notes}",
        )
    }

    /** The trades of a ticker, a company or an insider: the buys and sales on the open market, or [all]. */
    fun matching(query: String, all: Boolean, names: Map<String, String> = emptyMap()): List<F13Drawn> {
        val q = query.trim().lowercase()
        return rows.filter { r -> (all || r.value("side") != null) && (q.isEmpty() || listOf(r.title, names[r.title], r.value("insider") as? String).any { it?.lowercase()?.contains(q) == true }) }
    }

    fun caption(shown: List<F13Drawn>, query: String): String {
        fun count(side: String?, word: String) = shown.count { it.value("side") == side }.let { "${coWhole(it)} $word${if (it == 1) "" else "s"}" }
        if (shown.isEmpty()) return if (query.isBlank()) "No trade filed in the last $days days." else "No trade matches${if (cut.isEmpty()) "" else " among $cut"}."
        val other = if (shown.any { it.value("side") == null }) ", ${count(null, "other trade")}" else ""
        return "Filed in the last $days days, newest first (${f13Day(newest, now)}): ${count("buy", "buy")} and ${count("sale", "sale")} on the open market$other.${if (cut.isEmpty()) "" else " Listed: $cut."}"
    }
}

// ── the two cards under Investors, and the pickers ──

class F13Reported(o: JsonObject) {
    private val total = o.num("total")?.toInt() ?: 0
    private val period = o.objects("filers").firstOrNull()?.str("period")
    val rows: List<List<F13Item>> = o.objects("filers").map { f ->
        listOf(F13Item(f.str("filer_name") ?: f.str("cik") ?: "", tag = if (f.truthy("partial")) "partial" else null), F13Item(f13Managers(f.texts("managers"))))
    }

    fun caption(query: String): String =
        if (rows.isEmpty()) if (query.isEmpty()) "Nothing stored yet." else "No filer or manager matches."
        else "$total${if (total == 1) " filer" else " filers"} in ${f13QuarterOf(period)}${if (query.isEmpty()) " file a combination report or name other managers." else " match."}"
}
fun f13Managers(m: List<String>) = if (m.isEmpty()) "not named" else m.take(3).joinToString(", ") + if (m.size > 3) " +${m.size - 3} more" else ""

fun f13Reveals(o: JsonObject): List<List<F13Item>> = o.objects("reveals").map { r ->
    val names = r.num("names")?.toInt() ?: 0
    listOf(
        F13Item(r.str("filer_name") ?: r.str("cik") ?: "", r.str("top_issuer")?.let { "Biggest: $it" }),
        F13Item(f13QuarterOf(r.str("period")), "${r.str("filed") ?: DASH} · ${count(r.num("days_late"))} days late"),
        F13Item(f13Money(r.num("value")), "$names ${if (names == 1) "name" else "names"}"),
    )
}

/** What a picker's search found: the id to pick, its label and its size. */
fun f13FoundFilers(o: JsonObject) = o.objects("filers").mapNotNull { f -> Triple(f.str("cik") ?: return@mapNotNull null, f.str("name") ?: "CIK ${f.str("cik")}", f13Money(f.num("value"))) }
fun f13FoundEtfs(o: JsonObject) = o.objects("etfs").mapNotNull { e -> e.str("ticker")?.let { Triple(it, f13EtfName(it, e.str("name")), f13Money(e.num("aum"))) } }
fun f13EtfName(ticker: String, name: String?) = ticker + (name?.let { " — $it" } ?: "")
