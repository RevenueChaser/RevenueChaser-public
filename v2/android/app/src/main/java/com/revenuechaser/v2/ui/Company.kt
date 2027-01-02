package com.revenuechaser.v2.ui

import com.revenuechaser.v2.alerts.ALERTS_SCREEN
import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.filingLine
import com.revenuechaser.v2.repo.focalRelation
import com.revenuechaser.v2.repo.graphIn
import com.revenuechaser.v2.repo.parseCompany
import com.revenuechaser.v2.repo.rankLinks
import com.revenuechaser.v2.repo.unnamedNote
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale

/*
 * The ticker page as pure functions, the twin of the web's `v2/web/src/ticker/data.ts` (#1238 step 10): what
 * `/api/company/v2` answers (`app/company.py`), and each board's card as lines of text. A card's slice is a piece of the
 * board's own file in that file's shape, so every figure goes through the board's own reader. `CompanyTest` holds both
 * twins to `ticker.drawn.json`.
 */

fun companyPath(ticker: String, again: Boolean = false) = "api/v1/proxy/api/company/v2?ticker=$ticker${if (again) "&refresh=1" else ""}"

/** One board of the page; [slice] is there only when [state] is `data`, else [words] say why it is not. */
class CompanyCard(o: JsonObject) {
    val board = o.str("board") ?: ""
    val name = o.str("name") ?: board
    val source = o.str("source") ?: ""
    val asof = o.str("as_of")
    val runId = o.str("run_id")
    val state = o.str("state") ?: "unread"
    val words = o.str("words") ?: ""
    val slice = o.obj("slice")
}

/** The return tiles in the web's order: the answer's key, and the tile's name. */
val COMPANY_RETURNS = listOf("p1W" to "1W", "p1M" to "1M", "p3M" to "3M", "p6M" to "6M", "pYTD" to "YTD", "p1Y" to "1Y", "p3Y" to "3Y", "p5Y" to "5Y")
/** The sessions of each range of the chart, as the return tiles count them. */
val COMPANY_RANGES = linkedMapOf("1M" to 21, "3M" to 63, "6M" to 126, "1Y" to 252, "5Y" to 1260)
private const val FULL_YEAR = 252

class CompanyPrice(o: JsonObject) {
    val last = o.num("last")
    val prev = o.num("prev")
    val session = o.str("session") ?: ""
    val cap = o.num("market_cap")
    val capSession = o.str("cap_session")
    val source = o.str("source") ?: ""
    val returns = o.obj("returns").let { r -> COMPANY_RETURNS.map { (key, label) -> label to r?.num(key) } }
    val low = o.obj("range52")?.num("low")
    val high = o.obj("range52")?.num("high")
    private val sessions = o.obj("range52")?.num("sessions")?.toInt() ?: 0
    val rangeName = if (sessions < FULL_YEAR) "$sessions sessions" else "52 weeks"
    /** The move of the last close on the one before, in percent. */
    val move = if (last == null || prev == null || prev == 0.0) null else (last / prev - 1) * 100
    val days = o.obj("closes")?.texts("days").orEmpty()
    val closes = o.obj("closes")?.arr("values").orEmpty().map(::numOf)

    /** The closes of one range: the line starts at the close its return tile is measured from. An insider's buy or sale stands
     * on the close of its day (of the session before it, on a day without one); the legend says what the newest one, or the
     * pressed day's, was worth. */
    fun chart(range: String, trades: List<InsiderTrade> = emptyList()): F13Panel {
        val n = COMPANY_RANGES.getValue(range)
        val shown = closes.takeLast(n + 1)
        val said = if (closes.size <= n) "all ${shown.size} sessions there are" else "the last ${shown.size} sessions"
        val labels = days.takeLast(n + 1)
        val sided = trades.filter { it.side.isNotEmpty() }
        val at = sided.filter { it.day <= labels.last() }.groupBy { t -> t.side to labels.indexOfLast { it <= t.day } }
        // Both kinds or neither, whatever the range shows of them: the line keeps its colour when the range changes.
        val marks = if (sided.isEmpty()) emptyList() else MARKS
        return F13Panel(
            "Daily closes", "Close", bars = false, labels, shown, null, 2,
            "The stored daily closes, on today's share basis: $said.${if (sided.isEmpty()) "" else " ▲ ▼ mark the days insiders bought or sold on the open market in the last 12 months."}",
            more = marks.map { (side, name) -> name to shown.mapIndexed { i, v -> v.takeIf { side to i in at } } },
            wedges = marks.associate { (side, name) -> name to (side == "buy") },
            words = marks.associate { (side, name) ->
                name to labels.indices.map { i -> at[side to i]?.let { day -> day.mapNotNull { it.value }.takeIf { it.isNotEmpty() }?.let { fmtCompact(it.sum(), "$") } ?: "no usable price" } ?: DASH }
            },
        )
    }
}

/** The companies opened one after the other, and where Back leads: a board opened from the page covers it and Back
 * uncovers it; after the first company Back goes to the board the reader came from. Any other way to a board, a swipe
 * too, leaves the page. */
data class CompanyTrail(
    val companies: List<String> = emptyList(),
    /** The destination of the board that covers the page, and whether the pager has come to rest on it. */
    val cover: Int? = null,
    val arrived: Boolean = false,
    /** Where the first company was opened: the destination, and the board of each group. */
    val from: Pair<Int, Map<String, String>>? = null,
) : java.io.Serializable {
    val shown get() = companies.lastOrNull()?.takeIf { cover == null }

    /** What Back restores when it leaves the page. */
    val home get() = from?.takeIf { cover == null && companies.size == 1 }

    fun open(ticker: String, page: Int, groups: Map<String, String>) = when {
        companies.isEmpty() || cover != null -> CompanyTrail(listOf(ticker), from = page to groups)
        companies.last() == ticker -> this
        else -> copy(companies = companies + ticker)
    }
    fun cover(page: Int) = copy(cover = page, arrived = false)
    fun settled(page: Int) = when {
        cover == null -> this
        page == cover -> copy(arrived = true)
        arrived -> CompanyTrail()
        else -> this
    }
    fun back() = when {
        cover != null -> copy(cover = null, arrived = false)
        companies.size > 1 -> copy(companies = companies.dropLast(1))
        else -> CompanyTrail()
    }
}

/** The five counts of the newest stored month, from the best to the worst. */
private val RATINGS = listOf("strong_buy" to "Strong buy", "buy" to "Buy", "hold" to "Hold", "sell" to "Sell", "strong_sell" to "Strong sell")
private val MONTH = DateTimeFormatter.ofPattern("MMMM yyyy", Locale.UK)
class CompanyRatings(o: JsonObject) {
    val state = o.str("state") ?: "unread"
    val words = o.str("words") ?: ""
    val asof = o.str("as_of")
    val source = o.str("source") ?: ""
    /** Null when there are none. The month is said, because the newest stored one may be an old one. */
    val drawn = o.str("month")?.takeIf { state == "data" }?.let { month ->
        val counts = RATINGS.map { (key, label) -> label to (o.obj("counts")?.num(key)?.toInt() ?: 0) }
        CompanyDrawn(counts.map { (label, n) -> CompanyLine(label, "$n") }, "${runCatching { LocalDate.parse(month).format(MONTH) }.getOrDefault(month)}, ${coPlural(counts.sumOf { it.second }, "rating")}")
    }
}

/** The sales first: the third colour of the ramp is the green one. */
private val MARKS = listOf("sale" to "Insider sale ▼", "buy" to "Insider buy ▲")

/** One insider's trades of one kind on one day; [side] is "buy" or "sale" on the open market, else "". */
class InsiderTrade(o: JsonObject, nowMs: Long) {
    val side = o.str("side") ?: ""
    val day = o.str("day") ?: ""
    val value = o.num("value")
    val date = asofText(day, nowMs)
    val who = (o.str("name") ?: "") + ((o.num("others")?.toInt() ?: 0).let { if (it == 0) "" else " and $it more" })
    val role = o.str("role") ?: ""
    val trade = o.str("trade") ?: ""
    val notes = o.texts("notes").joinToString(" · ")
    val shares = o.num("shares")?.let { fixed(it, 0, grouped = true) } ?: DASH
    val price = o.num("price")?.let { priceText(it, "$", null) } ?: DASH
    val worth = fmtCompact(value, "$")
}
class CompanyInsiders(private val o: JsonObject) {
    val state = o.str("state") ?: "unread"
    val words = o.str("words") ?: ""
    val asof = o.str("as_of")
    /** Newest first; the days are said as of [nowMs]. */
    fun trades(nowMs: Long) = o.objects("rows").map { InsiderTrade(it, nowMs) }
}
fun insiderScope(trades: List<InsiderTrade>): String {
    fun count(side: String, word: String) = coPlural(trades.count { it.side == side }, word)
    return "Last 12 months: ${count("buy", "buy")} and ${count("sale", "sale")} on the open market, ${count("", "other trade")}"
}

/** One figure of a card whose figures each have a day of their own; [lead] is the one to read first. */
data class CompanyFigure(val label: String, val value: String, val day: String, val lead: Boolean = false)
private fun figure(o: JsonObject?, label: String, nowMs: Long, lead: Boolean = false, say: (Double) -> String) =
    CompanyFigure(label, o?.num("value")?.let(say) ?: DASH, o?.str("as_of")?.let { asofText(it, nowMs) } ?: "", lead)

/** A part of the page that is one card of such figures. */
open class CompanyFacts(private val o: JsonObject) {
    val state = o.str("state") ?: "unread"
    val words = o.str("words") ?: ""
    val asof = o.str("as_of")
    val source = o.str("source") ?: ""
    protected fun of(key: String) = o.obj("figures")?.obj(key)
}
/** What is sold short, the web's `shortOf`: FINRA's settlement, IBKR's loan desk, the SEC's fails. */
class CompanyShort(o: JsonObject) : CompanyFacts(o) {
    fun figures(nowMs: Long): List<CompanyFigure> = listOf(
        figure(of("percent"), if (of("percent")?.str("of") == "outstanding") "Short % of shares outstanding" else "Short % of float", nowMs, lead = true) { "${fixed(it, 1)}%" },
        figure(of("shares"), "Shares short", nowMs) { fmtCompact(it) },
        figure(of("change"), "Change on the settlement before", nowMs) { "${if (it > 0) "+" else ""}${fixed(it, 1)}%" },
        figure(of("days_to_cover"), "Days to cover", nowMs) { fixed(it, 1) },
        figure(of("borrow_fee"), "Borrow fee, a year", nowMs) { "${fixed(it, 2)}%" },
        figure(of("available"), "Shares to borrow", nowMs) { (if (of("available")?.truthy("capped") == true) "over " else "") + fmtCompact(it) },
        figure(of("fails"), "Fails to deliver", nowMs) { fixed(it, 0, grouped = true) },
    )
}

/** What the stored option chains say, the web's `optionsOf`, and what has to be said of its levels. */
class CompanyOptions(o: JsonObject) : CompanyFacts(o) {
    private val walls = listOf("put_wall" to "Put wall", "gamma_flip" to "Gamma flip", "call_wall" to "Call wall")
    private val held = walls.mapNotNull { (key, _) -> of(key)?.takeIf { it.num("value") != null } }
    val notes = listOfNotNull(
        "Walls and flip are not tested as price levels.".takeIf { held.isNotEmpty() },
        "* Part of the open interest has no gamma, so this can be off.".takeIf { held.any { it.truthy("partial") } },
    )
    fun figures(nowMs: Long): List<CompanyFigure> = listOf(
        figure(of("move"), "Expected move", nowMs, lead = true) { "±${fixed(it, 1)}%${of("move")?.str("expiry")?.let { day -> " by ${asofText(day, nowMs)}" } ?: ""}" },
        figure(of("iv30"), "IV30", nowMs) { "${fixed(it, 1)}%" },
        figure(of("iv_rank"), "IV rank", nowMs) { fixed(it, 0) },
        figure(of("iv_rv"), "IV30 less realized", nowMs) { "${if (it > 0) "+" else ""}${fixed(it, 1)} pts" },
        figure(of("put_call"), "Put/call volume", nowMs) { fixed(it, 2) },
    ) + walls.map { (key, name) -> figure(of(key), if (of(key)?.let { it in held && it.truthy("partial") } == true) "$name *" else name, nowMs) { priceText(it, "$", null) } }
}

/** One analyst action; [tone] is "pos", "neg" or "". */
data class TargetLine(val day: String, val firm: String, val grade: String, val change: String, val tone: String, val target: String, val prior: String)

/** The analysts' price targets of 12 months, the web's `targetsOf` in `ticker/history.ts` (#3542). */
class CompanyTargets(o: JsonObject) {
    val state = o.str("state") ?: "unread"
    val words = o.str("words") ?: ""
    val asof = o.str("as_of")
    val source = o.str("source") ?: ""
    private val firms = o.num("firms")?.toInt() ?: 0
    private val sides = listOf("Average target" to o.num("average"), "Highest" to o.num("high"), "Lowest" to o.num("low"))
    private val split = o.str("split")
    private val rows = o.objects("rows")
    private val old = rows.count { it.truthy("old") }

    /** The figures, each a name, a value and what it is of; [last] is the last close. */
    fun tiles(last: Double?): List<Triple<String, String, String>> = sides.map { (name, v) ->
        val by = if (v == null || last == null || last == 0.0) null else (v / last - 1) * 100
        Triple(name, v?.let { priceText(it, "$", null) } ?: DASH, by?.let { "${fixed(kotlin.math.abs(it), 1)}% ${if (it < 0) "below" else "above"} the last close" } ?: "")
    } + Triple("Firms with a target", "$firms", "the newest of each, 12 months")

    fun lines(nowMs: Long): List<TargetLine> = rows.map { r ->
        val move = r.str("move")
        val before = r.str("before")
        val target = r.num("target")
        val prior = r.num("prior")
        TargetLine(
            asofText(r.str("day") ?: "", nowMs), r.str("firm") ?: "", r.str("grade") ?: DASH,
            if (move == "new") "new coverage" else if (move == null || before == null) "" else "$move from $before",
            when (move) { "up" -> "pos"; "down" -> "neg"; else -> "" },
            target?.let { priceText(it, "$", null) } ?: DASH,
            if (r.truthy("old")) "before the split" else if (prior == null || prior == target) "" else "from ${priceText(prior, "$", null)}",
        )
    }
    fun notes(nowMs: Long) = listOfNotNull(
        "A target is the firm's own opinion of the price a year on. It is not tested here as a signal.",
        split?.takeIf { old > 0 }?.let { "The shares were split on ${asofText(it, nowMs)}: ${coPlural(old, "target")} from before it ${if (old == 1) "is" else "are"} in the list and in no figure." },
    )

    /** A year of closes, and each target as a dot on the day it was published, with the last close then beside it. */
    fun chart(p: CompanyPrice): F13Panel {
        val n = COMPANY_RANGES.getValue("1Y") + 1
        val days = p.days.takeLast(n)
        val closes = p.closes.takeLast(n)
        val dots = rows.filter { it.num("target") != null && !it.truthy("old") && (it.str("day") ?: "") >= days.first() }.reversed()
            .map { Triple(it.str("day")!!, closes[days.indexOfLast { d -> d <= it.str("day")!! }], it.num("target")) }
        val all = (days.zip(closes) { d, v -> Triple(d, v, null as Double?) } + dots).sortedBy { it.first }
        val at = all.mapIndexed { i, x -> LocalDate.parse(x.first).toEpochDay() + (i - all.indexOfFirst { it.first == x.first }) * 0.01 }
        return F13Panel(
            "Price targets and the close", "Close", bars = false, all.map { it.first }, all.map { it.second }, null, 2,
            "The stored daily closes of a year, and each price target on the day it was published.",
            more = listOf("Price target" to all.map { it.third }), points = setOf("Price target"), across = F13Across(at = at),
        )
    }
}

val COMPANY_MONTHS = listOf("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
/** One month's return; [step] is its tint: 1 to 4 up, -1 to -4 down, 0 without one. */
data class MonthCell(val text: String, val step: Int)
class MonthYear(val year: String, val cells: List<MonthCell>, val total: String)

/** The return of each calendar month, the web's `monthsOf` in `ticker/history.ts` (#3547). */
class CompanyMonths(o: JsonObject) {
    val state = o.str("state") ?: "unread"
    val words = o.str("words") ?: ""
    val asof = o.str("as_of")
    val source = o.str("source") ?: ""
    private val running = o.num("running")?.toInt()
    private val kinds = o.objects("by_month")
    private fun count(m: JsonObject, key: String) = m.num(key)?.toInt() ?: 0
    private fun signed(v: Double?) = v?.let { "${if (it > 0) "+" else ""}${fixed(it, 1)}" } ?: DASH
    private fun step(v: Double?) = if (v == null || v == 0.0) 0 else (1 + listOf(5, 10, 20).count { kotlin.math.abs(v) >= it }) * (if (v > 0) 1 else -1)

    /** A name, and its twelve values. */
    val summary = listOf(
        "Average" to kinds.map { signed(it.num("average")) },
        "Median" to kinds.map { signed(it.num("median")) },
        "Years up" to kinds.map { if (count(it, "n") == 0) DASH else "${count(it, "up")} of ${count(it, "n")}" },
    )
    /** Newest first. */
    val years = o.objects("years").mapIndexed { i, y ->
        fun star(text: String, on: Boolean) = if (on) "$text*" else text
        MonthYear(
            "${count(y, "year")}",
            y.arr("months").map(::numOf).mapIndexed { m, v -> MonthCell(star(signed(v), i == 0 && m + 1 == running), step(v)) },
            star(signed(y.num("total")), i == 0 && running != null),
        )
    }
    val rule = "Percent, prices only, without dividends. Green: the month rose. Red: it fell. The colour grows at 5%, 10% and 20%."
    val notes = if (years.isEmpty()) emptyList() else listOfNotNull(
        running?.let { "* ${COMPANY_MONTHS[it - 1]} ${years.first().year} still runs and counts in no average." },
        "At most ${coPlural(kinds.maxOfOrNull { count(it, "n") } ?: 0, "value")} a month, since ${years.last().year}: too few to expect the same again. Not tested as a signal.",
    )
}

/** What the page draws or links itself, and what is no board; every other board without a card is named at the foot, as on the web. */
private val OWN = setOf(NEWS_BOARD, FIN_BOARD, OIPD_BOARD, "module_watchlists", "live", ALERTS_SCREEN, "module_settings")
fun companyless(d: CompanyAnswer) = DESTS.flatMap { (it as? Dest.Group)?.boards ?: listOf((it as Dest.Single).board) }
    .filter { b -> b.key !in OWN && d.cards.none { it.board == b.key } }.joinToString { it.name }

class CompanyAnswer(o: JsonObject) {
    val ticker = o.str("ticker") ?: ""
    val name = o.str("name") ?: ticker
    val etf = o.truthy("etf")
    /** The ticker list is there and has nobody by this ticker. */
    val unknown = textOf(o["known"]) == "false"
    val words = o.str("words")
    private val who = o.obj("identity")
    val chips = listOfNotNull(who?.str("exchange"), who?.str("sector"), who?.str("industry")) + who?.texts("index").orEmpty()
    val themes = who?.texts("themes").orEmpty()
    val whoUnread = who?.takeIf { it.str("state") == "unread" }?.str("words")
    val price = o.obj("price")?.takeIf { it.str("state") == "data" }?.let(::CompanyPrice)
    /** Why there is no price, and whether that is a failure. */
    val noPrice = if (price != null) null else o.obj("price")?.let { (it.str("words") ?: "") to (it.str("state") == "unread") }
    val ratings = o.obj("analysts")?.let(::CompanyRatings)
    val insiders = o.obj("insiders")?.let(::CompanyInsiders)
    /** These four are null too in an answer kept from an older server. */
    val targets = o.obj("targets")?.let(::CompanyTargets)
    val months = o.obj("months")?.let(::CompanyMonths)
    val options = o.obj("options")?.let(::CompanyOptions)
    val short = o.obj("short")?.let(::CompanyShort)
    val cards = o.objects("cards").map(::CompanyCard)
    val shown = cards.filter { it.state != "absent" }
    val absent = cards.filter { it.state == "absent" }
    val holding = cards.count { it.state == "data" }
    /** The day the company reports, from its Earnings Radar card. */
    val reports = cards.firstOrNull { it.board == EARN_BOARD }?.slice?.takeIf { it.obj("name") != null }?.let(::plainOne)?.objects("rows")?.firstOrNull()?.obj("cells")?.obj("datetime")?.str("t")
}

// ── the cards ──

/** [tone] is "pos", "neg", "amber", "sky" or ""; [ticker] is another company, whose page the line opens. */
data class CompanyLine(val label: String, val value: String, val tone: String = "", val ticker: String? = null)
data class CompanyDrawn(val lines: List<CompanyLine>, val scope: String? = null, val notes: List<String> = emptyList())

private val TONES = setOf("pos", "neg", "amber", "sky")
private fun toned(tone: String) = tone.takeIf { it in TONES } ?: ""
private fun orDash(text: String) = text.ifEmpty { DASH }

/** The one company of the slice in the board's own plain words, as its page's only section. */
private fun plainOne(s: JsonObject): JsonObject {
    val section = JsonObject(mapOf("title" to JsonPrimitive(s.str("section") ?: ""), "rows" to JsonArray(listOf(s.obj("name")!!))))
    return plainPage(JsonObject(mapOf("sections" to JsonArray(listOf(section))))).objects("sections").first()
}
private fun earnings(s: JsonObject): CompanyDrawn {
    val told = plainOne(s)
    val name = ErName(told.objects("rows").first(), null)
    fun cell(id: String, label: String) = name.cells[id]?.let { CompanyLine(label, it.text) }
    return CompanyDrawn(
        listOfNotNull(cell("datetime", "Reports")) + name.card.tiles.map { CompanyLine(it.label, it.value, toned(it.tone)) } + listOfNotNull(cell("expMove", "Expected move")),
        told.str("title"),
    )
}

private fun comovement(s: JsonObject, ticker: String): CompanyDrawn {
    val head = CoHead(s.obj("head")!!)
    val groups = s.obj("groups")!!.values.mapNotNull { it as? JsonObject }
    val co = s.arr("co").map { it as JsonArray }.map { textOf(it[0]) to (numOf(it[1]) ?: 0.0) }
    val view = CoView(head, emptyList(), emptyList(), if (!s.truthy("co_run")) null else if (co.isEmpty()) emptyMap() else mapOf(ticker to co))
    return CompanyDrawn(
        head.cuts.flatMapIndexed { i, cut ->
            groups.filter { it.str("cut") == cut }.map { g ->
                CompanyLine(
                    head.cutWords.getOrNull(i) ?: cut,
                    if (g.truthy("no_shared")) "No shared move"
                    else "${g.str("cluster_label")} · r ${g.num("mean_corr")?.let { fixed(it, 2) } ?: DASH} · ${coPlural(g.num("cluster_n")?.toInt() ?: 0, "name")}",
                )
            }
        },
        notes = listOf(coMovesWith(view, ticker)),
    )
}

private const val NAMED = 3
private fun chain(s: JsonObject, ticker: String): CompanyDrawn {
    val company = s.obj("company")?.let(::parseCompany)
    val near = rankLinks(graphIn(s, ticker).links).filter { it.hop == 1 }
    fun side(label: String, relation: String): CompanyLine {
        val names = near.filter { focalRelation(it) == relation }.map { if (it.src == ticker) it.dst else it.src }.distinct()
        return CompanyLine(label, if (names.isEmpty()) "none found" else "${names.size}: ${names.take(NAMED).joinToString(", ")}${if (names.size > NAMED) "…" else ""}")
    }
    val (filing, warn) = filingLine(company)
    return CompanyDrawn(
        listOf(side("Suppliers", "supplier"), side("Customers", "customer")),
        notes = listOf(filing, warn ?: "", unnamedNote(company)).filter { it.isNotEmpty() },
    )
}

private const val CLOSEST = 5
private fun related(s: JsonObject, ticker: String): CompanyDrawn {
    val peers = relPeersIn(s.obj("data"), ticker)
    val near = peers.take(CLOSEST)
    return CompanyDrawn(
        near.map { CompanyLine(it.name ?: it.ticker, fixed(it.score, 2), ticker = it.ticker) },
        "closest ${near.size} of ${peers.size}, by score",
    )
}

/** One payload row through the board's own row maker, as its card has it; the gate columns say their rule and its score. */
private fun screened(columns: List<JsonElement>, list: String, row: JsonObject, kit: ScreenKit, nowMs: Long): List<CompanyLine> {
    // `rowsFor` keeps the first column, the name, out of the lines.
    val all = listOf(ScreenColumn("ticker", "Ticker", "text", null, "", null)) + columns.mapNotNull { (it as? JsonObject)?.let { o -> parseColumn(o, kit) } }
    return rowsFor(all, JsonObject(mapOf(list to JsonArray(listOf(row)))), list, nowMs, kit).single().lines.zip(all.drop(1)) { l, column ->
        val gate = kit.gateColumns[l.key]?.takeIf { kit === FUND_KIT }
        if (gate == null) CompanyLine(column.short, orDash(l.value))   // the layout's own label, as the web's page
        else CompanyLine(RULE_LABEL[gate] ?: column.short, orDash(l.value), when (kit.gateState(row, gate)) { "pass" -> "pos"; "fail" -> "neg"; else -> "amber" })
    }
}
private fun JsonObject.columns(key: String, but: Collection<String>) = arr(key).filter { (it as? JsonObject)?.str("key") !in but }

private fun growth(s: JsonObject, nowMs: Long): CompanyDrawn {
    val row = unpackAg(s).objects("rows").single()
    val points = s.columns("columns_shown", SIGNAL_KEYS)
    val names = points.map { (it as JsonObject).str("key") }
    return CompanyDrawn(
        screened(points, "rows", row, AG_KIT, nowMs).mapIndexed { i, l -> if (names[i] == "total_points") l.copy(label = "Points") else l } +
            signalLines(agScore(row, null), s.obj("head")).map { (on, said) -> CompanyLine(said.drop(2).substringBeforeLast(" · "), said.substringAfterLast(" · "), if (on) "pos" else "") },
        notes = listOf("At the scan's thresholds."),
    )
}

private fun swing(s: JsonObject, nowMs: Long): CompanyDrawn {
    val list = s.str("list")!!
    val row = s.obj("row")!!
    return CompanyDrawn(
        screened(s.columns("columns", METHOD_NAMES.keys), list, row, SWING_KIT, nowMs) +
            swingRail(row, null, s.obj("head")).gates.map { CompanyLine(it.name, it.head, if (it.verdict == "PASS") "pos" else "neg") },
        "50-day reclaim".takeIf { list == RECLAIMS },
    )
}

private val LISTS = mapOf("turnaround" to "Turnaround", "turnaround_pool" to "Turnaround pool")
private fun fundamentals(s: JsonObject, nowMs: Long): CompanyDrawn = s.str("list")!!.let { list ->
    CompanyDrawn(screened(s.arr("columns"), list, s.obj("row")!!, FUND_KIT, nowMs), LISTS[list])
}

private val HELD = setOf("value", "pct_out", "holders", "netflow", "insider_buys")
private fun held(s: JsonObject, ticker: String): CompanyDrawn {
    val d = s.obj("data")?.let { parseF13Detail(it, ticker, s.texts("cols")) } ?: return CompanyDrawn(emptyList(), notes = listOf("No 13F figures of this company in the board’s file."))
    val head = F13Head(s.obj("head")!!)
    val (period, stats) = f13Stats(d, head)
    val settled = head.quarters.getOrNull(head.newest)
    val quarter = f13Quarters(d, head).firstOrNull { it.label == settled?.label }
    return CompanyDrawn(
        (if (quarter == null) emptyList() else listOf(CompanyLine("Shares, ${quarter.label}", quarter.shares), CompanyLine("Change on the quarter", orDash(quarter.change), toned(quarter.tone)))) +
            stats.filter { it.key in HELD }.map { CompanyLine(it.label, it.text, toned(it.tone)) },
        period.ifEmpty { null },
    )
}

private fun options(s: JsonObject): CompanyDrawn {
    val keys = s.texts("keys")
    val contracts = s.arr("rows").map { r -> LeapsContract(JsonObject(keys.zip(r as JsonArray).toMap())) }
    val prints = s.num("prints")?.toInt() ?: 0
    // Only Unusual Whales gave a premium.
    val premium = s.str("source") == "uw"
    fun whole(v: Double) = fixed(v, 0, grouped = true)
    val of = contracts.takeIf { it.isNotEmpty() }?.let(::LeapsName)
    return CompanyDrawn(
        listOfNotNull(
            of?.let { CompanyLine("Contracts", coWhole(it.n)) },
            of?.let { CompanyLine("Volume", whole(it.vol)) },
            of?.takeIf { premium }?.let { CompanyLine("Premium", leapsMoney(it.prem)) },
            of?.let {
                CompanyLine(
                    "Calls · puts, ${if (premium) "premium" else "volume"}",
                    if (premium) "${leapsMoney(it.prems.first)} · ${leapsMoney(it.prems.second)}" else "${whole(it.vols.first)} · ${whole(it.vols.second)}",
                )
            },
            of?.let { CompanyLine("Open interest change", "${it.chg?.let(::leapsSigned) ?: DASH} (${it.reads} of ${it.n} read)") },
            of?.let { CompanyLine(if (premium) "Largest by premium" else "Largest by volume", s.str("largest") ?: DASH) },
            if (prints == 0) null else CompanyLine("Large prints", coWhole(prints)),
        ),
    )
}

/** One board's card; a slice its reader cannot read is that card's fault alone. */
fun companyDrawn(card: CompanyCard, ticker: String, nowMs: Long): CompanyDrawn = runCatching {
    val s = card.slice!!
    when (card.board) {
        EARN_BOARD -> earnings(s)
        CO_BOARD -> comovement(s, ticker)
        "module_value_chain" -> chain(s, ticker)
        REL_BOARD -> related(s, ticker)
        "module_asymmetric_growth" -> growth(s, nowMs)
        "module_swing_potential" -> swing(s, nowMs)
        "module_fundamentals" -> fundamentals(s, nowMs)
        F13_BOARD -> held(s, ticker)
        LEAPS_BOARD -> options(s)
        else -> CompanyDrawn(emptyList(), notes = listOf("This app does not know how to draw this board yet."))
    }
}.getOrElse { CompanyDrawn(emptyList(), notes = listOf("${card.name} could not be drawn from its file.")) }

// ── the valuation, from the Financials board's own answer ──

private val GRADES = mapOf("healthy" to "pos", "moderate" to "amber", "stressed" to "neg")

/** What a share is worth by each model, and the credit grades. */
fun companyValuation(d: FinAnswer): List<CompanyLine> {
    fun pairs(key: String) = d.sections.firstOrNull { it.key == key }?.blocks.orEmpty().filterIsInstance<FinBlock.Pairs>().flatMap { it.rows }
    fun worth(key: String, from: String) = pairs(key).filter { it.strong || it.label.startsWith("Per Share") }.map { CompanyLine("$from · ${it.label}", it.value) }
    return worth("dcf", "DCF") + worth("comps", "Peers") + pairs("credit").mapNotNull { r -> r.grade?.let { CompanyLine(r.label, "${r.value} · $it", GRADES[it] ?: "") } }
}

// ── the reads ──

/** One read of the page: what came, or why it did not. A failed one keeps what stood before it. */
data class CompanyRead<T>(val d: T? = null, val trouble: String? = null)

data class CompanyPage(
    val ticker: String, val reading: Boolean = true, val answer: CompanyRead<CompanyAnswer> = CompanyRead(), val models: CompanyRead<FinAnswer> = CompanyRead(),
    val news: CompanyRead<StoredNews> = CompanyRead(),
    /** [callRead]: the answer is in; [call] is then null for a company whose call was not read yet. */
    val call: CompanyRead<NewsCall> = CompanyRead(), val callRead: Boolean = false,
)

/** The page is read from the store when it opens and on Refresh; nothing is kept on the phone, so it never shows another day's. */
class CompanyState(private val door: Door) {
    val page = MutableStateFlow<CompanyPage?>(null)
    private var turn = 0

    suspend fun open(ticker: String, again: Boolean = false) {
        val mine = ++turn
        page.value = page.value?.takeIf { it.ticker == ticker }?.copy(reading = true) ?: CompanyPage(ticker)
        fun put(change: (CompanyPage) -> CompanyPage) = page.update { p -> if (mine != turn || p == null) p else change(p) }
        suspend fun <T> read(path: String, was: (CompanyPage) -> CompanyRead<T>, parse: (JsonObject) -> T?, set: CompanyPage.(CompanyRead<T>) -> CompanyPage) {
            val got = newsRead(door, path).mapCatching(parse)
            put { p -> p.set(if (got.isSuccess) CompanyRead(got.getOrNull()) else CompanyRead(was(p).d, got.exceptionOrNull()?.message ?: "no answer")) }
        }
        coroutineScope {
            launch { read(companyPath(ticker, again), { it.answer }, ::CompanyAnswer) { copy(answer = it, reading = false) } }
            launch { read(finPath(ticker, again), { it.models }, ::FinAnswer) { copy(models = it) } }
            launch { read(newsStockPath(ticker), { it.news }, ::StoredNews) { copy(news = it) } }
            launch { read(newsCallPath(ticker), { it.call }, { o -> o.obj("card")?.let(::NewsCall) }) { copy(call = it, callRead = it.trouble == null) } }
        }
    }
}
