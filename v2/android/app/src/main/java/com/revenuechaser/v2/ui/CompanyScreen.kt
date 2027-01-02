package com.revenuechaser.v2.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.ui.settings.RcChip

/*
 * The page of one company on the phone, the web's `v2/web/src/ticker/` in one column: who it is, its price and returns, the
 * valuation, and one card per board, each cut from what that board last stored. The page starts no job.
 */

private const val HEADLINES = 3

/** The way between the boards and the ticker page. [up]: the page stands over the boards, so their sheets wait under it.
 * [open] goes to a company's page; null where there is none. [asked]: the board and the company the page sent the reader to;
 * the board takes it with [took]. */
class CompanyWay(val up: Boolean = false, val open: ((String) -> Unit)? = null, val asked: Pair<String, String>? = null, val took: () -> Unit = {})
val LocalCompany = compositionLocalOf { CompanyWay() }

/** Opens the company the ticker page asked [board] for, once the board is [ready]; [open] says whether it is there. Gives
 * the sentence for a company that is not. */
@Composable
fun askedOf(board: String, ready: Boolean, open: (String) -> Boolean): String? {
    val way = LocalCompany.current
    val ticker = way.asked?.takeIf { it.first == board }?.second
    var away by remember(board) { mutableStateOf<String?>(null) }
    LaunchedEffect(board, ticker, ready) {
        if (ticker == null || !ready) return@LaunchedEffect
        away = if (open(ticker)) null else "$ticker is not on this board."
        way.took()
    }
    return away
}

/** What the page can open: another company, a board on this one, a watch list. */
class CompanyAsks(val back: () -> Unit = {}, val refresh: () -> Unit = {}, val company: (String) -> Unit = {}, val board: (String) -> Unit = {})

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CompanyScreen(
    page: CompanyPage,
    nowMs: Long,
    asks: CompanyAsks = CompanyAsks(),
    lists: List<WatchList>? = emptyList(),
    onTick: (String, String, Boolean, (Result<Boolean>) -> Unit) -> Unit = { _, _, _, _ -> },
) {
    val c = LocalRc.current
    val d = page.answer.d
    val trouble = page.answer.trouble
    var watchOpen by remember(page.ticker) { mutableStateOf(false) }
    var range by rememberSaveable(page.ticker) { mutableStateOf("1Y") }
    val on = lists.orEmpty().filter { page.ticker in it.tickers }
    // Drawn once per answer: a slice its reader cannot read says so on its own card.
    val drawn = remember(d, nowMs / 60_000) { d?.shown.orEmpty().filter { it.state == "data" }.associate { it.board to companyDrawn(it, page.ticker, nowMs) } }

    val trades = remember(d, nowMs / 60_000) { d?.insiders?.trades(nowMs).orEmpty() }

    Column(Modifier.fillMaxSize().background(c.bg)) {
        Row(Modifier.fillMaxWidth().height(36.dp).padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            RcButton("‹ Back", asks.back)
            Text("Ticker · ${page.ticker}", color = c.bright, fontSize = 16.sp, fontWeight = FontWeight.Bold, maxLines = 1)
            if (d != null && !d.unknown) Text("${d.holding} of ${d.cards.size} boards", color = c.muted, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            else Spacer(Modifier.weight(1f))
            RcButton(if (page.reading) "Reading…" else "Refresh", asks.refresh, enabled = !page.reading)
        }
        LazyColumn(Modifier.fillMaxSize().padding(horizontal = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (trouble != null && d != null) item { RcBanner("What stands below was read before; it could not be read again now ($trouble).", c.neg, c.negSoft) }
            if (d == null) {
                item {
                    if (trouble != null) RcNotice("The page did not load ($trouble). Press Refresh to try again.")
                    else CoPanel {
                        CoQuiet("Reading what the boards hold for ${page.ticker}…")
                        RcSkeletonRows(listOf(1.6f, 1f, 1f))
                    }
                }
                return@LazyColumn
            }
            if (d.unknown) {
                item { RcNotice("${d.ticker} is not in the ticker list.") }
                return@LazyColumn
            }
            d.words?.let { item { RcBanner(it, c.amber, c.amberSoft) } }
            item { Head(d, on.isNotEmpty(), nowMs, { watchOpen = true }) { asks.board("live") } }
            d.noPrice?.let { (words, failed) -> item { if (failed) RcBanner(words, c.neg, c.negSoft) else RcNotice(words) } }
            val p = d.price
            items(COMPANY_RETURNS.indices.chunked(2)) { pair ->
                Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    pair.forEach { i ->
                        val v = p?.returns?.get(i)?.second
                        RelTileCard(RelTile(COMPANY_RETURNS[i].second, movePct(v).ifEmpty { DASH }, emptyList()), Modifier.weight(1f).fillMaxHeight(), signColor(v))
                    }
                }
            }
            if (p != null) item {
                CoPanel {
                    RcSegmented(COMPANY_RANGES.keys.map { it to it }, range, Modifier) { range = it }
                    F13Chart(remember(p, range, trades) { p.chart(range, trades) }, 180.dp)
                    Foot(p.source, p.session, null, nowMs)
                }
            }
            item { Models(page, nowMs) { asks.board(FIN_BOARD) } }
            d.targets?.takeIf { it.state != "absent" }?.let { item { Targets(it, p, nowMs) } }
            d.insiders?.takeIf { it.state != "absent" }?.let { item { Insiders(it, trades, nowMs) } }
            d.months?.takeIf { it.state != "absent" }?.let { item { Months(it, nowMs) } }
            d.options?.takeIf { it.state != "absent" }?.let { item { Facts("Options", it, it.figures(nowMs), "Option chains, daily bars", nowMs, it.notes) } }
            d.short?.takeIf { it.state != "absent" }?.let { item { Facts("Short interest", it, it.figures(nowMs), "FINRA, IBKR, SEC", nowMs) } }
            val cards = d.shown.associateBy { it.board }
            // The cards stand in the menu's order; News and Watch lists are read beside the page's own answer.
            BAR_BOARDS.forEach { (board) ->
                if (board == NEWS_BOARD) item { Headlines(page, nowMs) { asks.board(NEWS_BOARD) } }
                else cards[board]?.let { card -> item { BoardCard(card, drawn[board], nowMs, asks) } }
            }
            d.ratings?.takeIf { it.state != "absent" }?.let { r ->
                item {
                    Card("Analyst ratings", r.drawn?.scope, null, { Foot(r.source.ifEmpty { "Finnhub, analyst rating counts" }, r.asof, null, nowMs) }) {
                        if (r.drawn == null) CoQuiet(r.words, c.neg) else Lines(r.drawn.lines, asks.company)
                    }
                }
            }
            item {
                Card("Watch lists", null, { asks.board("module_watchlists") }, { Foot("Your watch lists", null, null, nowMs) }) {
                    if (lists == null) CoQuiet("Reading the lists…")
                    else if (on.isEmpty()) CoQuiet("${page.ticker} is on none of your lists.")
                    else Lines(on.map { CompanyLine(it.name, coPlural(it.tickers.size, "name")) }, asks.company)
                    RcButton("Add or remove", { watchOpen = true })
                }
            }
            item { Rest(d, asks) }
        }
    }
    if (watchOpen) ModalBottomSheet(onDismissRequest = { watchOpen = false }, containerColor = c.card) {
        RcWatchListSheet(page.ticker, lists.orEmpty(), onTick) { watchOpen = false }
    }
}

@Composable
private fun signColor(v: Double?): Color = LocalRc.current.let { c -> if (v == null || v == 0.0) c.bright else if (v > 0) c.pos else c.neg }

@Composable
private fun toneColor(tone: String): Color = LocalRc.current.let { c -> when (tone) { "pos" -> c.pos; "neg" -> c.neg; "amber" -> c.amber; "sky" -> c.sky; else -> c.fg } }

/** Who it is, and the last close against the one before. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Head(d: CompanyAnswer, onList: Boolean, nowMs: Long, onLists: () -> Unit, onLive: () -> Unit) = CoPanel {
    val c = LocalRc.current
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        RcSymbolTile(d.ticker, d.etf, onList, onLists)
        Column(Modifier.weight(1f)) {
            Text(d.ticker, color = c.bright, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
            Text(d.name, color = c.muted, fontSize = 12.5.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
        }
        RcButton("Live chart", onLive)
    }
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        d.chips.forEach { RcChip(it) }
        if (d.etf) RcChip("ETF", tone = "q")
        d.reports?.let { RcChip("Reports $it", tone = "amber") }
    }
    d.whoUnread?.let { CoQuiet("Sector, indexes and themes: $it", c.neg) }
    if (d.themes.isNotEmpty()) CoQuiet("Themes: ${d.themes.joinToString(", ")}")
    d.price?.let { p ->
        fun money(v: Double?) = v?.let { priceText(it, "$", null) } ?: DASH
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), itemVerticalAlignment = Alignment.Bottom) {
            Text(money(p.last), color = c.bright, fontSize = 24.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
            Text("${p.move?.let { (if (it > 0) "+" else "") + fixed(it, 2) + "%" } ?: DASH} on the close before", color = signColor(p.move), fontSize = 12.5.sp, style = Tabular)
        }
        CoQuiet("Market cap ${fmtCompact(p.cap, "$")}${p.capSession?.takeIf { it != p.session }?.let { " of ${asofText(it, nowMs)}" } ?: ""} · close of ${asofText(p.session, nowMs)}")
        if (p.low != null && p.high != null) {
            CoQuiet("Range of ${p.rangeName}")
            RcRangeBar(p.low, p.high, p.last, money(p.low), money(p.high))
        }
    }
}

/** A board's card: its name, what it says, a way to the board where there is one, and where the figures come from. */
@Composable
private fun Card(name: String, scope: String?, onOpen: (() -> Unit)?, foot: @Composable () -> Unit, body: @Composable () -> Unit) = CoPanel {
    val c = LocalRc.current
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Column(Modifier.weight(1f)) {
            RcTitle(name)
            scope?.let { CoQuiet(it) }
        }
        onOpen?.let { RcButton("Open", it) }
    }
    body()
    foot()
}

@Composable
private fun Foot(source: String, asof: String?, run: String?, nowMs: Long) =
    CoQuiet(listOfNotNull(source.ifEmpty { null }, asof?.let { "as of ${asofText(it, nowMs)}" }, run?.let { "build ${it.take(8)}" } ?: "live read").joinToString(" · "))

@Composable
private fun Lines(lines: List<CompanyLine>, onCompany: (String) -> Unit) {
    val c = LocalRc.current
    Column(verticalArrangement = Arrangement.spacedBy(if (lines.any { it.ticker != null }) 6.dp else 0.dp)) {
        lines.forEach { l ->
            val go = l.ticker
            Row(
                (if (go == null) Modifier.padding(vertical = 4.dp) else Modifier.height(28.dp).clickable(onClickLabel = "Open $go") { onCompany(go) }).fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    if (go == null) l.label else "$go · ${l.label}", color = if (go == null) c.muted else c.accent, fontSize = 12.5.sp,
                    maxLines = if (go == null) Int.MAX_VALUE else 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f).padding(end = 8.dp),
                )
                Text(l.value, color = toneColor(l.tone), fontSize = 12.5.sp, style = Tabular, textAlign = TextAlign.End, modifier = Modifier.widthIn(max = 230.dp))
            }
        }
    }
}

@Composable
private fun BoardCard(card: CompanyCard, drawn: CompanyDrawn?, nowMs: Long, asks: CompanyAsks) =
    Card(card.name, drawn?.scope, { asks.board(card.board) }, { Foot(card.source, card.asof, card.runId, nowMs) }) {
        if (drawn == null) CoQuiet(card.words, if (card.state == "unread") LocalRc.current.neg else LocalRc.current.muted)
        else {
            Lines(drawn.lines, asks.company)
            drawn.notes.forEach { CoQuiet(it) }
        }
    }

/** A card of figures that each have a day of their own: the name, the value, and its day on the right. */
@Composable
private fun Facts(name: String, d: CompanyFacts, figures: List<CompanyFigure>, source: String, nowMs: Long, notes: List<String> = emptyList()) {
    val c = LocalRc.current
    Card(name, null, null, { Foot(d.source.ifEmpty { source }, d.asof, null, nowMs) }) {
        if (d.state != "data") return@Card CoQuiet(d.words, c.neg)
        Column {
            figures.forEachIndexed { i, f ->
                if (i > 0) HorizontalDivider(color = c.border)
                Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                    val weight = if (f.lead) FontWeight.SemiBold else FontWeight.Normal
                    Text(f.label, color = if (f.lead) c.bright else c.muted, fontSize = 12.5.sp, fontWeight = weight, modifier = Modifier.weight(1f).padding(end = 8.dp))
                    Text(f.value, color = c.bright, fontSize = 12.5.sp, fontWeight = weight, style = Tabular, textAlign = TextAlign.End)
                    Text(f.day, color = c.muted, fontSize = 11.sp, style = Tabular, textAlign = TextAlign.End, maxLines = 1, modifier = Modifier.width(72.dp))
                }
            }
        }
        notes.forEach { CoQuiet(it) }
    }
}

private const val TARGETS_FIRST = 6

/** The analysts' price targets: the average first, the year beside them, and the newest actions. */
@Composable
private fun Targets(d: CompanyTargets, price: CompanyPrice?, nowMs: Long) {
    val c = LocalRc.current
    var whole by rememberSaveable { mutableStateOf(false) }
    Card("Price targets", "last 12 months", null, { Foot(d.source.ifEmpty { "Yahoo Finance, analyst actions" }, d.asof, null, nowMs) }) {
        if (d.state != "data") return@Card CoQuiet(d.words, c.neg)
        val rows = remember(d, nowMs / 60_000) { d.lines(nowMs) }
        Column {
            d.tiles(price?.last).forEachIndexed { i, (name, value, note) ->
                if (i > 0) HorizontalDivider(color = c.border)
                Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                    val weight = if (i == 0) FontWeight.SemiBold else FontWeight.Normal
                    Column(Modifier.weight(1f).padding(end = 8.dp)) {
                        Text(name, color = if (i == 0) c.bright else c.muted, fontSize = 12.5.sp, fontWeight = weight)
                        if (note.isNotEmpty()) CoQuiet(note)
                    }
                    Text(value, color = c.bright, fontSize = if (i == 0) 16.sp else 12.5.sp, fontWeight = weight, style = Tabular)
                }
            }
        }
        if (price != null) F13Chart(remember(d, price) { d.chart(price) }, 180.dp)
        Column {
            rows.take(if (whole) rows.size else TARGETS_FIRST).forEachIndexed { i, r ->
                if (i > 0) HorizontalDivider(color = c.border)
                Row(Modifier.fillMaxWidth().padding(vertical = 6.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Column(Modifier.weight(1f)) {
                        Text(r.firm, color = c.fg, fontSize = 12.5.sp)
                        CoQuiet("${r.day} · ${r.grade}")
                        if (r.change.isNotEmpty()) CoQuiet(r.change, if (r.tone.isEmpty()) c.muted else toneColor(r.tone))
                    }
                    Column(horizontalAlignment = Alignment.End) {
                        Text(r.target, color = c.bright, fontSize = 12.5.sp, style = Tabular)
                        if (r.prior.isNotEmpty()) CoQuiet(r.prior)
                    }
                }
            }
        }
        if (rows.size > TARGETS_FIRST) RcButton(if (whole) "Show the newest $TARGETS_FIRST" else "Show all ${rows.size}", { whole = !whole })
        d.notes(nowMs).forEach { CoQuiet(it) }
    }
}

/** The twelve months one under the other: one year, which the buttons change, beside what the years say together. */
@Composable
private fun Months(d: CompanyMonths, nowMs: Long) {
    val c = LocalRc.current
    var at by rememberSaveable { mutableStateOf(0) }
    Card("Return by month", if (d.state == "data") "${d.years.last().year} to ${d.years.first().year}" else null, null, { Foot(d.source.ifEmpty { "Stored daily bars" }, d.asof, null, nowMs) }) {
        if (d.state != "data") return@Card CoQuiet(d.words, c.neg)
        val year = d.years[at.coerceIn(d.years.indices)]
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("${year.year}: ${if (year.total == DASH) DASH else "${year.total.removeSuffix("*")}%${if (year.total.endsWith("*")) " so far" else ""}"}", color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, style = Tabular, modifier = Modifier.weight(1f))
            d.years.getOrNull(at + 1)?.let { RcButton("‹ ${it.year}", { at += 1 }) }
            d.years.getOrNull(at - 1)?.let { RcButton("${it.year} ›", { at -= 1 }) }
        }
        Column {
            Row(Modifier.fillMaxWidth().background(c.card2).padding(vertical = 6.dp)) {
                Text("Month", color = c.fg, fontSize = 11.sp, modifier = Modifier.weight(1f).padding(start = 8.dp))
                (listOf(year.year) + d.summary.map { it.first }).forEach { Text(it, color = c.fg, fontSize = 11.sp, textAlign = TextAlign.End, maxLines = 1, modifier = Modifier.weight(1.2f).padding(end = 8.dp)) }
            }
            COMPANY_MONTHS.forEachIndexed { m, name ->
                if (m > 0) HorizontalDivider(color = c.border)
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Text(name, color = c.fg, fontSize = 12.5.sp, modifier = Modifier.weight(1f).padding(start = 8.dp))
                    RcHeatCell(year.cells[m].text, year.cells[m].step, false, Modifier.weight(1.2f))
                    d.summary.forEach { (_, values) -> Text(values[m], color = c.fg, fontSize = 12.5.sp, style = Tabular, textAlign = TextAlign.End, maxLines = 1, modifier = Modifier.weight(1.2f).padding(end = 8.dp)) }
                }
            }
        }
        (listOf(d.rule) + d.notes).forEach { CoQuiet(it) }
    }
}

private const val TRADES_FIRST = 8

/** The insiders' own trades: what and how much on the right, who and when on the left. */
@Composable
private fun Insiders(d: CompanyInsiders, trades: List<InsiderTrade>, nowMs: Long) {
    val c = LocalRc.current
    var all by rememberSaveable { mutableStateOf(false) }
    var whole by rememberSaveable { mutableStateOf(false) }
    Card("Insider trades", if (d.state == "data") insiderScope(trades) else null, null, { Foot("SEC Form 4", d.asof, null, nowMs) }) {
        if (d.state != "data") return@Card CoQuiet(d.words, c.neg)
        RcSegmented(listOf("sided" to "Buys and sales", "all" to "All"), if (all) "all" else "sided", Modifier) { all = it == "all" }
        val rows = trades.filter { all || it.side.isNotEmpty() }
        if (rows.isEmpty()) CoQuiet("No buy or sale on the open market. All shows the other trades.")
        Column {
            rows.take(if (whole) rows.size else TRADES_FIRST).forEachIndexed { i, t ->
                if (i > 0) HorizontalDivider(color = c.border)
                Row(Modifier.fillMaxWidth().padding(vertical = 6.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Column(Modifier.weight(1f)) {
                        Text(t.who, color = c.fg, fontSize = 12.5.sp, lineHeight = 17.sp)
                        CoQuiet("${t.date} · ${t.role}")
                        if (t.notes.isNotEmpty()) CoQuiet(t.notes)
                    }
                    Column(horizontalAlignment = Alignment.End) {
                        Text(if (t.value == null) t.trade else "${t.trade} · ${t.worth}", color = when (t.side) { "buy" -> c.pos; "sale" -> c.neg; else -> c.fg }, fontSize = 12.5.sp, style = Tabular)
                        CoQuiet(if (t.price == DASH) "${t.shares} shares" else "${t.shares} at ${t.price}")
                    }
                }
            }
        }
        if (rows.size > TRADES_FIRST) RcButton(if (whole) "Show the newest $TRADES_FIRST" else "Show all ${rows.size}", { whole = !whole })
        CoQuiet("Shares and prices as filed, before any later split. The price is the average of the day.")
    }
}

@Composable
private fun Models(page: CompanyPage, nowMs: Long, onOpen: () -> Unit) {
    val c = LocalRc.current
    val (d, trouble) = page.models
    var warned by remember(page.ticker) { mutableStateOf(false) }
    Card("Financials", "valuation", onOpen, { Foot(if (d == null) "Statements and prices stores" else "SEC statements · prices store", d?.asOf, null, nowMs) }) {
        if (trouble != null) CoQuiet("The models could not be computed ($trouble).", c.neg)
        else if (d == null) CoQuiet("Computing the models of ${page.ticker}…")
        if (d != null) {
            if (d.warnings.isNotEmpty()) {
                RcButton("${coPlural(d.warnings.size, "warning")} on these figures", { warned = !warned })
                if (warned) d.warnings.forEach { CoQuiet(it, c.amber) }
            }
            val lines = remember(d) {
                d.facts.filter { it.label != "Sector" }.map { CompanyLine(it.label, it.value) } +
                    CompanyLine("Quick remarks", if (d.remarks.scored) d.remarks.score else "not scored yet") + companyValuation(d)
            }
            Lines(lines) {}
        }
    }
}

@Composable
private fun Headlines(page: CompanyPage, nowMs: Long, onOpen: () -> Unit) {
    val c = LocalRc.current
    val uri = LocalUriHandler.current
    val (d, trouble) = page.news
    Card("News", d?.let { "last 7 days, ${coPlural(it.rows.size, "headline")}" }, onOpen, { Foot("Stored headlines · earnings call reader", null, null, nowMs) }) {
        if (trouble != null) CoQuiet("The stored headlines could not be read ($trouble).", c.neg)
        else if (d == null) CoQuiet("Reading the stored headlines…")
        d?.state?.let { (bad, words) -> CoQuiet(if (!bad && d.askedAt == null) "No headline stored yet; the News board asks for them." else words, if (bad) c.neg else c.muted) }
        d?.rows.orEmpty().take(HEADLINES).forEach { r ->
            Column((r.url?.let { u -> Modifier.clickable(onClickLabel = "Open the headline") { runCatching { uri.openUri(u) } } } ?: Modifier).fillMaxWidth().padding(vertical = 4.dp)) {
                CoQuiet("${newsDay(r.at, nowMs / 1000.0)} ${newsTime(r.at)} · ${r.source}")
                Text(r.text, color = if (r.url == null) c.fg else c.accent, fontSize = 12.5.sp)
            }
        }
        val (call, why) = page.call
        if (why != null) CoQuiet("The earnings call could not be read ($why).", c.neg)
        else if (page.callRead) CoQuiet(if (call == null) "No earnings call read yet." else (listOf(call.title) + call.head.tags.map { it.text }).joinToString(" · "))
    }
}

/** The boards that have nothing of the company, and those that never do. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Rest(d: CompanyAnswer, asks: CompanyAsks) = Column(Modifier.fillMaxWidth().padding(4.dp, 0.dp, 4.dp, 16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
    if (d.absent.isNotEmpty()) CoQuiet("Not on: ${d.absent.joinToString("; ") { "${it.name} (${it.words})" }}")
    d.ratings?.takeIf { it.state == "absent" }?.let { CoQuiet(it.words) }
    d.options?.takeIf { it.state == "absent" }?.let { CoQuiet(it.words) }
    d.short?.takeIf { it.state == "absent" }?.let { CoQuiet(it.words) }
    d.insiders?.takeIf { it.state == "absent" }?.let { CoQuiet(it.words) }
    d.targets?.takeIf { it.state == "absent" }?.let { CoQuiet(it.words) }
    d.months?.takeIf { it.state == "absent" && d.price != null }?.let { CoQuiet(it.words) }
    CoQuiet("Implied Probability is fitted from the stored option chain when it opens.")
    RcButton("Open Implied Probability", { asks.board(OIPD_BOARD) })
    CoQuiet("No card on this page for ${companyless(d)}.")
}
