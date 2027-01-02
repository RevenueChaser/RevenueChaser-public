package com.revenuechaser.v2.ui

import androidx.compose.foundation.background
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
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.repo.Snapshot
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId

/*
 * Implied Probability on the phone: the web's board (`v2/web/src/oipd/`), one name and one expiry at a time. As in v1 the stored
 * chain is fitted when a name is opened: no job draws the board, and Refresh fits it again. Every figure is `Oipd.kt`.
 */

/** What is on screen: the [answer] of [ticker], or the name being fitted ([reading]). A failed read keeps the same name's numbers. */
data class OipdRead(val ticker: String, val answer: OipdAnswer? = null, val reading: Boolean = true, val snapshot: Snapshot? = null, val reason: String? = null)

class OipdState(private val door: Door, private val repo: Repository) {
    val read = MutableStateFlow<OipdRead?>(null)
    /** The names to pick from: any answer brings the same list, so they stay while the next name is fitted. */
    val names = MutableStateFlow<OipdAnswer?>(null)
    private var turn = 0

    /** The copy the phone keeps is of the last name that was read; another name's copy is never shown for this one. */
    suspend fun open(ticker: String, again: Boolean = false) {
        // Coming back to the page while this name is still being fitted: that answer is the one to wait for.
        if (!again && read.value?.let { it.ticker == ticker && it.reading } == true) return
        val mine = ++turn
        read.value = read.value?.takeIf { it.ticker == ticker }?.copy(reading = true) ?: OipdRead(ticker)
        try {
            repo.load(OIPD_BOARD, oipdPath(ticker, again)).collect { s ->
                val got = s.body?.let { body -> withContext(Dispatchers.Default) { runCatching { parseOipd(body) } } }
                // Another name was opened meanwhile: that one reads its own.
                if (mine != turn) return@collect
                val why = if (s.problem == Problem.ServerDown) why(ticker, s) else null
                if (mine != turn) return@collect
                val answer = got?.getOrNull()
                // An answer whose option list could not be read says so; the names that were read before still pick.
                if (answer != null && answer.names.isNotEmpty() && (names.value == null || s.checked)) names.value = answer
                val was = read.value ?: return@collect
                val unread = got?.exceptionOrNull()?.takeIf { s.checked }
                val snapshot = if (unread != null) s.copy(problem = Problem.Unreadable, detail = unread.message) else s
                read.value = was.copy(answer = answer?.takeIf { it.ticker == ticker } ?: was.answer, reading = !s.checked, snapshot = snapshot, reason = why)
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (mine == turn) read.value = read.value?.copy(reading = false, snapshot = Snapshot(null, null, Problem.Unreadable, e.javaClass.simpleName, checked = true))
        }
    }

    /** A locked store answers with its reason (`app/dashboard.py` `_store_locked`), which the plain read of the door leaves out. */
    private suspend fun why(ticker: String, s: Snapshot): String? = if (s.detail != "HTTP 503") null else withContext(Dispatchers.IO) {
        runCatching { door.getText(oipdPath(ticker)).second.let { leapsReason(json.parseToJsonElement(it) as JsonObject) } }.getOrNull()
    }
}

/** The screen's working copy: kept by the caller, so the toolbar's saved views read and set it. */
class OipdUiState {
    /** The name on screen, or on its way. */
    var ticker by mutableStateOf(OIPD_FIRST)
    var filters by mutableStateOf(FilterState())
    var query by mutableStateOf("")
    var place by mutableStateOf(OipdPlace())
    var expiry by mutableStateOf<String?>(null)
    /** A saved view's name until the option list answers, and the one it could not open. */
    var asks by mutableStateOf<String?>(null)
        private set
    var away by mutableStateOf<String?>(null)
        private set
    /** How many names the filters leave; null before the list is there. */
    var count by mutableStateOf<Int?>(null)
    /** What this app does not know of the web's view on screen. */
    private var other = JsonObject(emptyMap())

    fun pick(name: String) {
        if (name != ticker) expiry = null
        ticker = name
        away = null
    }

    /** The names are there: a saved view's name opens if it is among the [visible], as on the web; else the open one stays. */
    fun listed(visible: List<FilterRow>) {
        count = visible.size
        val name = asks ?: away ?: return
        if (visible.any { it.ticker == name }) { if (asks != null) pick(name) else away = null } else away = name
        asks = null
    }
    fun capture() = oipdView(place, filters, query, ticker, other)

    /** A saved view; null is RESET. */
    fun show(state: JsonObject?) {
        val view = applyScreenerView(state, REL_RULES)
        filters = view.filters.copy(q = "")
        query = view.query
        place = oipdPlace(state)
        other = JsonObject(state.orEmpty() - OIPD_VIEW_KEYS)
        val focal = oipdTicker(state?.str("focal")) ?: OIPD_FIRST
        away = null
        if (count == null) pick(focal) else asks = focal
    }
}

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun OipdScreen(
    read: OipdRead?,
    names: OipdAnswer?,
    nowMs: Long,
    ui: OipdUiState = remember { OipdUiState() },
    lists: List<WatchList> = emptyList(),
    onTick: (String, String, Boolean, (Result<Boolean>) -> Unit) -> Unit = { _, _, _, _ -> },
    viewsNote: String? = null,
    odds: OipdOddsRead? = null,
) {
    val c = LocalRc.current
    val now = remember(nowMs / 60_000) { Instant.ofEpochMilli(nowMs).atZone(ZoneId.systemDefault()).toLocalDate() }
    val d = read?.takeIf { it.ticker == ui.ticker }?.answer
    val from = d?.takeIf { it.names.isNotEmpty() } ?: names
    LaunchedEffect(from, ui.filters, ui.query, now, ui.asks) { from?.let { ui.listed(oipdVisible(it, ui.filters, ui.query, now).first) } }
    var filtersOpen by remember { mutableStateOf(false) }
    var watchFor by remember { mutableStateOf<String?>(null) }
    var aboutOpen by rememberSaveable { mutableStateOf(false) }
    val expiry = d?.expiries?.let { all -> all.firstOrNull { it.date == ui.expiry } ?: all.firstOrNull() }
    val measure = d?.measures?.let { all -> all.firstOrNull { it.key == ui.place.measure } ?: all.firstOrNull() }
    // The odds are about no ticker, so they show whatever became of the chain; a chain with no fit has its map alone.
    val tab = if (d == null || ui.place.tab == "odds") ui.place.tab else if (measure == null) "prob" else if (d.error != null) "map" else ui.place.tab
    val onMap = measure != null && tab == "map"

    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Spacer(Modifier.height(0.dp)) }
        item {
            val off = setOfNotNull("map".takeIf { d != null && measure == null }, "prob".takeIf { measure != null && d?.error != null })
            RcSegmented(listOf("prob" to "Probability", "map" to "Expiry map", "odds" to "Fed & CPI"), tab, Modifier, off) { ui.place = ui.place.copy(tab = it) }
        }
        if (tab == "odds") {
            viewsNote?.let { item { RcBanner(it, c.amber, c.amberSoft) } }
            oipdOdds(odds)
            return@LazyColumn
        }
        item {
            Column {
                viewsNote?.let { RcBanner(it, c.amber, c.amberSoft) }
                read?.snapshot?.problem?.takeIf { d != null }?.let { RcBanner(read.reason ?: it.sentence, c.amber, c.amberSoft) }
            }
        }
        if (d != null) item {
            CoPanel {
                Text(d.sub, color = c.fg, fontSize = 12.5.sp)
                CoQuiet("Last sync: ${d.sync}")
            }
        }
        if (from != null && from.names.isNotEmpty()) item { Pick(from, d, ui, now, lists.any { ui.ticker in it.tickers }, { filtersOpen = true }) { watchFor = ui.ticker } }
        // Under the box: with a few warnings over it, a phone opened on nothing else.
        if (d != null && d.error == null && d.warnings.isNotEmpty()) item { Column { d.warnings.forEach { RcBanner(it, c.amber, c.amberSoft) } } }
        ui.away?.let { item { RcBanner("${oipdAway(it, from)} ${ui.ticker} stays open.", c.amber, c.amberSoft) } }
        if (d == null) {
            item {
                val problem = read?.snapshot?.problem
                if (read == null || read.reading) CoPanel {
                    CoQuiet("Fitting the stored chain of ${ui.ticker}…")
                    RcSkeletonRows(listOf(1.6f, 1f, 1f))
                }
                else RcNotice("The board did not load (${read.reason ?: read.snapshot?.detail ?: problem?.sentence ?: "no answer"}). Press Refresh to try again.")
            }
            return@LazyColumn
        }
        d.error?.let { item { RcNotice(it) } }
        if (d.error != null && measure == null) item { CoQuiet("Nothing to show yet.") }
        if (d.error == null && expiry != null) {
            oipdExpects(d, expiry)?.let { item { Text(it, color = c.bright, fontSize = 15.sp, lineHeight = 20.sp, fontWeight = FontWeight.SemiBold, style = Tabular) } }
            items(oipdTiles(d, expiry).chunked(2)) { Tiles(it) }
            d.options?.words?.let { item { RcNotice(it) } }
        }
        if (onMap) expiryMap(d, measure!!, ui)
        else if (d.error == null && expiry != null) probability(d, expiry, ui)
        item { RelAbout(d.help, aboutOpen) { aboutOpen = !aboutOpen } }
        item { CoQuiet(d.source) }
        item { RcFooter("As of ${d.asof ?: DASH} · live read${read.snapshot?.savedAtMs?.let { " · checked ${age(nowMs - it)}" } ?: ""}") }
    }

    if (filtersOpen && from != null) {
        val sectors = remember(from) { gicsNodes(from.names) }
        val themes = remember(from) { themeNodes(from.meta.themes) }
        ModalBottomSheet(onDismissRequest = { filtersOpen = false }, containerColor = c.card) {
            FilterSheet(ui.filters, { ui.filters = it }, ui.query, { ui.query = it }, from.meta, now, sectors, themes, oipdVisible(from, ui.filters, ui.query, now).first.size, chips = REL_RULES)
        }
    }
    watchFor?.let { ticker ->
        ModalBottomSheet(onDismissRequest = { watchFor = null }, containerColor = c.card) {
            RcWatchListSheet(ticker, lists, onTick) { watchFor = null }
        }
    }
}

/** The filters and the names they leave to pick from; the open name stays, as in v1. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Pick(from: OipdAnswer, d: OipdAnswer?, ui: OipdUiState, now: LocalDate, onList: Boolean, onFilters: () -> Unit, onWatch: () -> Unit) = CoPanel {
    val c = LocalRc.current
    val (visible, pass) = remember(from, ui.filters, ui.query, now) { oipdVisible(from, ui.filters, ui.query, now) }
    val bar = remember(from, ui.filters, ui.query, now) { barFilters(ui.filters.copy(q = ui.query), from.meta, now, chips = REL_RULES) }
    val on = bar.count { it.on }
    var typed by rememberSaveable { mutableStateOf("") }
    var picking by remember { mutableStateOf(false) }
    val focus = LocalFocusManager.current
    CoQuiet(filterContext("${coWhole(visible.size)} names", bar))
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        RcButton(if (on == 0) "Filters" else "Filters ($on)", onFilters)
        if (on > 0) RcButton("Clear", { ui.filters = FilterState(); ui.query = "" })
    }
    RcField(typed, "Search ticker or name", { typed = it }, Modifier.fillMaxWidth().onFocusChanged { picking = it.isFocused })
    if (picking || typed.isNotBlank()) RcSuggestions(remember(from, pass, typed) { relPicks(from.names, visible, pass, typed) }, { oipdAbout(from, it) }) {
        ui.pick(it)
        typed = ""
        focus.clearFocus()
    }
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        RcSymbolTile(ui.ticker, onList = onList, onOpen = onWatch)
        Text(ui.ticker, color = c.bright, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
        Text(from.names.firstOrNull { it.ticker == ui.ticker }?.name?.takeIf { it != ui.ticker }.orEmpty(), color = c.muted, fontSize = 12.5.sp, modifier = Modifier.weight(1f))
        if (d != null) Column(horizontalAlignment = Alignment.End) {
            Text(d.sharePrice, color = c.bright, fontSize = 16.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
            CoQuiet("Share price")
        }
    }
}

@Composable
private fun Tiles(pair: List<RelTile>) = Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
    pair.forEach { RelTileCard(it, Modifier.weight(1f).fillMaxHeight()) }
    if (pair.size == 1) Spacer(Modifier.weight(1f))
}

/** The fan, then one expiry: its eight figures, its three charts, the odds of a typed price, the quantiles and the Greeks. */
@OptIn(ExperimentalLayoutApi::class)
private fun LazyListScope.probability(d: OipdAnswer, e: OipdExpiry, ui: OipdUiState) {
    item {
        CoPanel {
            val fan = remember(d) { d.fan?.let { oipdFanChart(it, d.spot) } }
            if (fan != null) F13Chart(fan, 180.dp)
            else {
                ChartTitle("Probability fan")
                CoQuiet("Every fitted expiry is flagged, so no fan is drawn.")
            }
            oipdFitLine(d)?.let { CoQuiet(it) }
        }
    }
    val skew = oipdSkewRows(d)
    if (skew.isNotEmpty()) item {
        CoPanel {
            SheetTitle("Put minus call volatility")
            Column {
                SkewLine(listOf("Expiry", "Put", "Call", "Gap, pts"), head = true)
                skew.forEach { (date, cells) -> SkewLine(cells, picked = date == e.date) }
            }
            CoQuiet("The put and the call nearest 25 delta, close of ${d.asof?.let(::plainDays) ?: DASH}. Above zero the put is the dearer one.")
        }
    }
    item {
        CoPanel {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                d.expiries.forEach { x -> RcToggle(oipdTab(x), x === e, muted = x.flagged) { ui.expiry = x.date } }
            }
            Text(oipdTitle(e), color = LocalRc.current.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
            oipdFigures(e, d.spot).chunked(2).forEach { line -> F13Columns(2, line) { f -> F13Figure(f.label, f.value, f.tone, f.line to "zero") } }
            e.pastQuotes?.let { CoQuiet(it) }
        }
    }
    item {
        CoPanel { remember(e) { oipdCharts(e) }.forEach { F13Chart(it, 150.dp) } }
    }
    item {
        CoPanel {
            // The box opens on the share price, as v1's, and keeps what is typed while the expiry changes.
            var typed by rememberSaveable(d.ticker, d.spot) { mutableStateOf(d.spot?.let { fixed(it, 2) } ?: "") }
            SheetTitle("Chance of ending below")
            RcField(typed, "price", { typed = it }, Modifier.fillMaxWidth(), number = true)
            Text(oipdOdds(e, typed), color = LocalRc.current.fg, fontSize = 12.5.sp, style = Tabular)
        }
    }
    item {
        CoPanel {
            SheetTitle("Quantiles")
            RcPairs(oipdQuantiles(e).map { (name, value) -> RcPair(name, value) })
            oipdUnreliable(e)?.let { CoQuiet(it) }
            SheetTitle("ATM Greeks (Black-76)")
            oipdGreeks(e)?.let { RcPairs(it.map { (name, value) -> RcPair(name, value) }) } ?: CoQuiet("No ATM Greeks.")
        }
    }
    item { CoQuiet(d.disclaimer) }
}

/** A line of the put minus call table: the expiry, then three numbers under each other; the picked expiry is marked. */
@Composable
private fun SkewLine(cells: List<String>, head: Boolean = false, picked: Boolean = false) {
    val c = LocalRc.current
    Row(Modifier.fillMaxWidth().heightIn(min = 28.dp).background(if (picked) c.accentSoft else Color.Transparent).semantics(mergeDescendants = true) {}, verticalAlignment = Alignment.CenterVertically) {
        cells.forEachIndexed { i, text ->
            Text(
                text, color = if (head) c.muted else if (i == 0 && picked) c.accent else if (i == 3) c.bright else c.fg, fontSize = if (head) 11.sp else 12.5.sp,
                fontWeight = if (i == 3 && !head) FontWeight.SemiBold else FontWeight.Normal, style = Tabular,
                textAlign = if (i == 0) TextAlign.Start else TextAlign.End, modifier = Modifier.weight(if (i == 0) 1.5f else 1f).padding(horizontal = 6.dp),
            )
        }
    }
    HorizontalDivider(color = c.border)
}

/** v1's map holds an expiry in each column; a phone holds one at a time, and its strikes go down the screen. */
@OptIn(ExperimentalLayoutApi::class)
private fun LazyListScope.expiryMap(d: OipdAnswer, m: OipdMeasure, ui: OipdUiState) {
    item {
        CoPanel {
            RcSegmented(d.measures.map { it.key to it.label }, m.key, Modifier) { ui.place = ui.place.copy(measure = it) }
            CoQuiet(d.mapNote)
        }
    }
    items(m.tiles) { RelTileCard(it, Modifier.fillMaxWidth()) }
    item {
        val c = LocalRc.current
        // A day of the map has no year when it is this one's, so the place in the list is what is kept.
        var at by rememberSaveable(d.ticker, d.asof) { mutableStateOf(0) }
        val i = at.coerceIn(0, (m.expiries.size - 1).coerceAtLeast(0))
        CoPanel {
            Text(m.caption, color = c.fg, fontSize = 12.5.sp)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                m.expiries.forEachIndexed { n, (day, dte) -> RcToggle("$day · ${dte}d", n == i) { at = n } }
            }
            Column {
                MapRow("Strike $", m.expiries.getOrNull(i)?.first ?: "", c.muted)
                m.rows.forEachIndexed { n, (strike, cells) ->
                    if (n == m.spotAt) SpotRow(m.spot)
                    cells.getOrNull(i)?.let { MapRow(strike, it.text, if (it.lead) c.bright else c.fg, it) }
                }
                if (m.spotAt >= m.rows.size) SpotRow(m.spot)
                MapRow("All strikes", m.totals.getOrNull(i) ?: DASH, c.bright)
            }
            CoQuiet(m.shown)
            CoQuiet(m.gaps, if (m.low) c.amber else c.muted)
        }
    }
}

@Composable
internal fun SpotRow(text: String) {
    val c = LocalRc.current
    Text(text, color = c.accent, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, style = Tabular, modifier = Modifier.fillMaxWidth().background(c.accentSoft).padding(horizontal = 8.dp, vertical = 5.dp))
}

/** A strike and its exposure in this expiry: the tint grows with it, and the largest has a star. */
@Composable
internal fun MapRow(name: String, value: String, tone: Color, cell: OipdCell? = null) {
    val c = LocalRc.current
    val step = cell?.step ?: 0
    val soft = if (step == 0) Color.Transparent else (if (step > 0) c.pos else c.neg).copy(alpha = 0.1f * kotlin.math.abs(step))
    Row(Modifier.fillMaxWidth().heightIn(min = 26.dp).semantics(mergeDescendants = true) {}, verticalAlignment = Alignment.CenterVertically) {
        Text(name, color = c.muted, fontSize = 12.5.sp, style = Tabular, modifier = Modifier.weight(1f).padding(start = 8.dp))
        val said = if (cell?.lead == true) Modifier.semantics { contentDescription = "$value, largest of its expiry" } else Modifier
        Text(
            if (cell?.lead == true) "★ $value" else value, color = tone, fontSize = 12.5.sp, fontWeight = if (cell == null || cell.lead) FontWeight.SemiBold else FontWeight.Normal, style = Tabular,
            textAlign = TextAlign.End, modifier = said.width(130.letters).background(soft).padding(horizontal = 8.dp, vertical = 5.dp),
        )
    }
    HorizontalDivider(color = c.border)
}
