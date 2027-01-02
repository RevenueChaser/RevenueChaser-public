package com.revenuechaser.v2.ui

import androidx.activity.compose.ReportDrawnWhen
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.contract.RcColors
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.RefreshState
import com.revenuechaser.v2.repo.Snapshot
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import java.time.Instant
import java.time.ZoneId

/*
 * SEC 13F on the phone (its plan, section 5): the five tabs, and the Tickers tab: a card for each company, and a row's detail in a
 * sheet. The other tabs are `Sec13fTabsScreen.kt`.
 * The reads are `Sec13fState`; every rule and figure is `Sec13f.kt`.
 */


/** The screen's working copy: kept by the caller, so the toolbar's saved views read and set it. */
class F13UiState(private val kept: F13Kept? = null) {
    var filters by mutableStateOf(FilterState())
    var query by mutableStateOf("")
    /** Null is the board's own order. */
    var sort by mutableStateOf<Sort?>(null)
    var showEmpty by mutableStateOf(false)
    var pages by mutableIntStateOf(1)
    /** The list the pages are of: a new one starts at its first page. */
    private var paged: Any? = null
    /** What this app does not know of the web's view on screen. */
    private var other = JsonObject(emptyMap())
    var place by mutableStateOf(F13Place().withKept(kept))
    /** The board's own, once it is read. */
    var defaults by mutableStateOf(F13Defaults())
    var mark by mutableStateOf("*")

    fun capture() = f13ViewState(filters, query, sort, showEmpty, JsonObject(other + place.toView(defaults)))

    /** A saved view; null is RESET. */
    fun show(state: JsonObject?) {
        val view = applyScreenerView(state, F13_RULES)
        filters = view.filters.copy(q = "")
        query = view.query
        sort = view.sort
        showEmpty = state?.truthy("showEmpty") == true
        other = JsonObject(state.orEmpty() - F13_VIEW_KEYS)
        // RESET puts the picks back, not the reader.
        place = f13Place(state).let { if (state == null) it.withKept(kept).copy(tab = place.tab) else it }
    }

    /** An Earnings choice of a saved view does not filter here, so Clear leaves it in the view. */
    fun clear() {
        filters = FilterState(earn = filters.earn, earnFilter = filters.earnFilter)
        query = ""
    }

    /** A filer, an ETF or an investor type picked: it stands, and is what the tab opens on the next time. */
    fun pick(key: String, value: String) {
        place = when (key) {
            "filer" -> place.copy(filer = value)
            "type" -> place.copy(type = value)
            "etf" -> place.copy(etf = value, etfQuarter = null)
            else -> return
        }
        kept?.set(key, value)
    }

    fun listed(list: Any) {
        if (paged != list) pages = 1
        paged = list
    }
}

internal fun RcColors.of(tone: String): Color = when (tone) { "pos" -> pos; "neg" -> neg; "amber" -> amber; else -> fg }

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun Sec13fScreen(
    snapshot: Snapshot?,
    run: F13Run?,
    rows: F13Rows?,
    opened: F13Open?,
    beside: F13Beside?,
    live: F13Live?,
    refresh: RefreshState,
    nowMs: Long,
    ui: F13UiState = remember { F13UiState() },
    lists: List<WatchList> = emptyList(),
    onTick: (String, String, Boolean, (Result<Boolean>) -> Unit) -> Unit = { _, _, _, _ -> },
    /** The list needs the first so many index parts. */
    onWant: (Int) -> Unit = {},
    onOpen: (String?) -> Unit = {},
    onAgain: () -> Unit = {},
    viewsNote: String? = null,
    asks: F13Asks = F13Asks(),
) {
    val c = LocalRc.current
    ReportDrawnWhen { run != null }
    val head = run?.head
    val now = remember(nowMs / 60_000) { Instant.ofEpochMilli(nowMs).atZone(ZoneId.systemDefault()).toLocalDate() }
    val at = remember(run, rows) { run?.let { r -> rows?.takeIf { it.run === r } ?: F13Rows(r, r.first, 0) } }
    // v1: one filter pass per pause of 200 ms in typing.
    val query = settled(ui.query, 200)
    val filters = remember(ui.filters, query) { f13Filters(ui.filters, query) }
    val sort = head?.let { f13Sort(ui.sort, it) }
    val whole = run != null && f13Whole(run, filters, sort, ui.showEmpty)
    LaunchedEffect(filters, sort, ui.showEmpty) { ui.listed(Triple(filters, sort, ui.showEmpty)) }

    var filtersOpen by remember { mutableStateOf(false) }
    var sortOpen by remember { mutableStateOf(false) }
    var openFor by rememberSaveable { mutableStateOf<String?>(null) }
    var watchFor by remember { mutableStateOf<String?>(null) }
    var aboutOpen by rememberSaveable { mutableStateOf(false) }
    var congressRead by remember { mutableStateOf(false) }
    /** Which lists of the insiders' trades were opened, `true` for all. Two answers: all trades are cut to the newest, the buys and sales are not. */
    var insidersRead by remember { mutableStateOf(emptySet<Boolean>()) }
    // A company without a row says so in its own sheet.
    askedOf(F13_BOARD, run != null) { ui.place = ui.place.copy(tab = "Tickers"); openFor = it; true }
    LaunchedEffect(head) { head?.let { ui.defaults = it.defaults; ui.mark = it.mark } }
    val onList = { ticker: String -> lists.any { ticker in it.tickers } }
    // The Sector filter's tree is that of every row.
    val want = remember(at, whole, filtersOpen, ui.pages) { at?.let { f13Want(it.run, it.have, it.lines, whole || filtersOpen, ui.pages) } }
    LaunchedEffect(run, want) { want?.let(onWant) }
    // A sort ranks up to 25,000 rows: not on the thread that draws.
    val ranked by produceState<Triple<F13Run, FilterState, F13View>?>(null, at, filters, sort, ui.showEmpty, now) {
        value = at?.let { withContext(Dispatchers.Default) { Triple(it.run, filters, f13View(it.run, it.lines, it.complete, filters, sort, ui.showEmpty, now)) } }
    }
    val view = ranked?.takeIf { it.first === run }?.third
    /** The list before stays for the moment the next one is made; its count is not said of the new filters. */
    val counted = ranked?.takeIf { it.first === run && it.second == filters }?.third?.takeIf { it.ready }

    val banners: @Composable () -> Unit = {
        Column {
            viewsNote?.let { RcBanner(it, c.amber, c.amberSoft) }
            // Without a run the notice below says it.
            snapshot?.problem?.takeIf { it != Problem.NoEnvelope }?.let { RcBanner(it.sentence, c.amber, c.amberSoft) }
            (refresh as? RefreshState.Failed)?.let { RcBanner(it.sentence, c.neg, c.negSoft) }
            head?.health?.let { RcBanner(it, c.amber, c.amberSoft) }
            if (head != null && refresh != RefreshState.Running) {
                if (live?.drawing == true) RcBanner("The board is being drawn (about 5 minutes). This page reads it again when it is done.", c.accent, c.accentSoft)
                else f13Stale(head, live)?.let { RcBanner(it, c.amber, c.amberSoft) }
            }
        }
    }
    // Held here, so the Congress tab does not read its answer again when it is opened again.
    val congress = rememberAnswer(if (ui.place.tab == "Congress" || congressRead) now else null, { asks.lookup("congress") }) { F13Congress(it, now) }
    LaunchedEffect(ui.place.tab) { if (ui.place.tab == "Congress") congressRead = true }
    val sidedTrades = rememberAnswer(now.takeIf { false in insidersRead }, { asks.lookup("insiders") }) { F13Insiders(it, now) }
    val allTrades = rememberAnswer(now.takeIf { true in insidersRead }, { asks.lookup("insiders?trades=all") }) { F13Insiders(it, now) }
    val insiders = if (ui.place.insidersAll) allTrades else sidedTrades
    LaunchedEffect(ui.place.tab, ui.place.insidersAll) { if (ui.place.tab == "Insiders") insidersRead = insidersRead + ui.place.insidersAll }

    Column(Modifier.fillMaxSize()) {
        RcSegmented(F13_TABS.map { it to it }, ui.place.tab, Modifier.padding(start = 8.dp, end = 8.dp, top = 8.dp)) { ui.place = ui.place.copy(tab = it) }
        if (ui.place.tab != "Tickers") F13OtherTab(ui, run, congress, insiders, asks, onList, { watchFor = it }, run?.asof?.let { asofText(it, nowMs) }, onAgain, banners)
        else LazyColumn(Modifier.fillMaxSize().padding(horizontal = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            item { Spacer(Modifier.height(0.dp)) }
            item { banners() }
            if (run == null || head == null || at == null || run.names == 0) {
                item {
                    when {
                        run != null || snapshot?.problem == Problem.NoEnvelope ->
                            RcNotice("No SEC 13F data stored yet. The hourly builder reads the SEC Form 13F data sets; press Refresh when they are in.")
                        snapshot?.problem != null -> RcNotice("The board did not load.")
                        snapshot?.body != null -> RcNotice("The stored run is older than this screen. Press Refresh to build it again.")
                        else -> CoPanel { RcSkeletonRows(listOf(1.6f, 1f, 1f)) }
                    }
                }
                return@LazyColumn
            }
            item {
                CoPanel {
                    CoQuiet((listOf(head.sub) + head.status).joinToString(" · "))
                    head.notices.forEach { CoQuiet(it) }
                }
            }
            val shown = view?.takeIf { it.ready }
            item {
                val bar = remember(filters, head, now) { barFilters(filters, head.meta, now, chips = F13_RULES).filter { it.id != "earnings" } }
                val names = "${coWhole(run.names)} names"
                val scope = if (bar.any { it.on } && counted != null) "${coWhole(counted.total)} of $names" else names
                F13Bar(filterContext(scope, bar), bar.count { it.on && it.id != "search" }, sortLabel(head.columns, sort ?: head.order), ui.query, { ui.query = it }, { filtersOpen = true }, { sortOpen = true }) {
                    ui.clear()
                }
            }
            val drawn = shown?.lines.orEmpty().take(ui.pages * F13_PAGE)
            when {
                shown == null && at.failed != null -> Unit
                shown == null -> item {
                    CoPanel {
                        CoQuiet(if (whole) "Loading all rows (${at.have} of ${run.indexParts})…" else "Loading rows…")
                        RcSkeletonRows(listOf(1.6f, 1f, 1f))
                    }
                }
                shown.lines.isEmpty() -> item { RcNotice("No names match the filters.") }
                else -> items(drawn, key = { it.ticker }) { l ->
                    F13Card(l, head, onList(l.ticker), { watchFor = l.ticker }) { openFor = l.ticker }
                }
            }
            at.failed?.let { item { RcNotice("The rows could not be loaded ($it). Press Refresh to rebuild the board.", "Try again", onAgain) } }
            if (shown != null) item {
                Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    val left = shown.total - drawn.size
                    val coming = drawn.size < ui.pages * F13_PAGE
                    if (left > 0) RcButton(if (coming) "Loading rows…" else f13MoreText(left), { ui.pages++ }, Modifier.fillMaxWidth(), enabled = !coming)
                    if (ui.showEmpty || shown.empties > 0) RcButton(f13EmptiesText(ui.showEmpty, shown.empties), { ui.showEmpty = !ui.showEmpty }, Modifier.fillMaxWidth())
                }
            }
            item { RelAbout((listOf(head.help) + head.legend + F13_CORRECTED).joinToString("\n\n"), aboutOpen) { aboutOpen = !aboutOpen } }
            item {
                RcFooter(
                    "${head.source} · as of ${asofText(run.asof, nowMs)}${parseAsofMs(run.asof)?.let { ", ${age(nowMs - it)}" } ?: ""} · build ${run.runId.take(8)}" +
                        (snapshot?.savedAtMs?.let { " · checked ${age(nowMs - it)}" } ?: ""),
                )
            }
        }
    }

    if (filtersOpen && head != null && at != null) {
        val sectors by produceState(emptyMap<String, TreeNode>(), at) {
            value = if (at.complete) withContext(Dispatchers.Default) { gicsNodes(at.lines.map { it.row }) } else emptyMap()
        }
        val themes = remember(head) { themeNodes(head.meta.themes) }
        ModalBottomSheet(onDismissRequest = { filtersOpen = false }, containerColor = c.card) {
            if (!at.complete) Column(Modifier.padding(horizontal = 12.dp)) {
                CoQuiet(if (at.failed == null) "Loading the sectors (${at.have} of ${at.run.indexParts})…" else "The sectors did not load. Close this and try again.")
            }
            FilterSheet(
                ui.filters, { ui.filters = it }, ui.query, { ui.query = it }, head.meta, now, sectors, themes, counted?.total,
                chips = F13_RULES, search = false, earnings = false,
            )
        }
    }
    if (sortOpen && head != null) ModalBottomSheet(onDismissRequest = { sortOpen = false }, containerColor = c.card) {
        SortSheet(head.columns, sort ?: head.order) { ui.sort = it }
    }
    openFor?.takeIf { !LocalCompany.current.up }?.let { ticker ->
        // Here and not in the press: a sheet that the system brings back after the app was closed asks for its row too.
        LaunchedEffect(ticker, run != null) { if (run != null) onOpen(ticker) }
        ModalBottomSheet(onDismissRequest = { openFor = null; onOpen(null) }, containerColor = c.card) {
            if (head != null) F13DetailSheet(ticker, opened?.takeIf { it.run === run && it.ticker == ticker }, beside?.takeIf { it.ticker == ticker }, head, onList(ticker), onAgain) { watchFor = ticker }
        }
    }
    watchFor?.let { ticker ->
        ModalBottomSheet(onDismissRequest = { watchFor = null }, containerColor = c.card) {
            RcWatchListSheet(ticker, lists, onTick) { watchFor = null }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun F13Bar(context: String, on: Int, sort: String, query: String, onQuery: (String) -> Unit, onFilters: () -> Unit, onSort: () -> Unit, onClear: () -> Unit) = CoPanel {
    CoQuiet(context)
    RcField(query, "Search ticker or name", onQuery, Modifier.fillMaxWidth())
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        RcButton(if (on == 0) "Filters" else "Filters ($on)", onFilters)
        RcButton(sort, onSort)
        if (on > 0 || query.isNotEmpty()) RcButton("Clear", onClear)
    }
}

/** A company: who it is, its quarters four to a line (newest first), then the four figures of the snapshot. */
@Composable
private fun F13Card(l: F13Line, head: F13Head, onList: Boolean, onWatch: () -> Unit, onOpen: () -> Unit) {
    val c = LocalRc.current
    CoPanel(Modifier.clickable(onClickLabel = "Open ${l.ticker}", onClick = onOpen)) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            RcSymbolTile(l.ticker, onList = onList, onOpen = onWatch)
            Text(l.ticker, color = c.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
            if (l.mark) Text("⚠", color = c.amber, fontSize = 13.sp)
            Column(Modifier.weight(1f)) {
                Text(l.shown, color = c.fg, fontSize = 12.5.sp, lineHeight = 17.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                if (l.sector.isNotEmpty()) Text(l.sector, color = c.muted, fontSize = 11.5.sp, lineHeight = 15.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
        val quarters = head.quarters.reversed()
        quarters.chunked(4).forEach { line ->
            F13Columns(4, line) { q ->
                val change = "ch_${q.key}"
                // The first quarter shown has none before it to compare with.
                F13Figure(head.label(q), l.text("sh_${q.key}"), l.tone("sh_${q.key}"), if (q === quarters.last()) null else l.text(change) to l.tone(change), "sh_${q.key}" in l.fixed)
            }
        }
        val older = f13Older(l, head)
        head.stats.filter { it.table }.chunked(2).forEach { line ->
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                line.forEach { s ->
                    Row(Modifier.weight(1f), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text(s.label, color = c.muted, fontSize = 12.sp, modifier = Modifier.weight(1f).alignByBaseline(), maxLines = 1)
                        Text(l.text(s.key), color = if (older == null) c.of(l.tone(s.key)) else c.muted, fontSize = 12.sp, style = Tabular, modifier = Modifier.alignByBaseline().corrected(s.key in l.fixed, c.amber))
                    }
                }
                if (line.size == 1) Spacer(Modifier.weight(1f))
            }
        }
        older?.let { CoQuiet("These figures are of ${it.label}: no newer filing holds it.") }
    }
}

/** Up to [n] to a line, each as wide as the others. */
@Composable
internal fun <T> F13Columns(n: Int, line: List<T>, content: @Composable (T) -> Unit) = Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
    line.forEach { Column(Modifier.weight(1f)) { content(it) } }
    repeat(n - line.size) { Spacer(Modifier.weight(1f)) }
}

/** The dotted line under a number the build corrected, as wide as the number (#3167; avo, 29 Dec 2026). */
internal fun Modifier.corrected(on: Boolean, color: Color) = if (!on) this else drawBehind {
    val y = size.height - 0.5.dp.toPx()
    drawLine(color, Offset(0f, y), Offset(size.width, y), 1.dp.toPx(), pathEffect = PathEffect.dashPathEffect(floatArrayOf(1.dp.toPx(), 2.dp.toPx())))
}

/** A label, its figure, and the change beside it. */
@Composable
internal fun F13Figure(label: String, text: String, tone: String, change: Pair<String, String>?, fixed: Boolean = false) {
    val c = LocalRc.current
    Text(label, color = c.muted, fontSize = 11.sp, lineHeight = 15.sp, maxLines = 1)
    Text(text, color = c.of(tone), fontSize = 13.sp, fontWeight = FontWeight.Medium, style = Tabular, maxLines = 1, modifier = Modifier.corrected(fixed, c.amber))
    change?.let { (said, of) -> Text(said, color = if (of == "zero") c.muted else c.of(of), fontSize = 11.sp, lineHeight = if (fixed) 15.sp else TextUnit.Unspecified, style = Tabular, maxLines = if (fixed) 2 else 1) }
}
