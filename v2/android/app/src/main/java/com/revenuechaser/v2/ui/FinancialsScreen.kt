package com.revenuechaser.v2.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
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
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.ui.settings.RcChip
import kotlinx.serialization.json.JsonObject
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId

/*
 * Financials on the phone: the web's board (`v2/web/src/financials/`), one company at a time. Its models are computed when it is
 * opened: no job draws the board, and Refresh computes them again. Every figure is the server's (`Financials.kt`).
 */

/** The screen's working copy: kept by the caller, so the toolbar's saved views read and set it. */
class FinUiState {
    /** The company on screen, or on its way. */
    var ticker by mutableStateOf(FIN_FIRST)
    var filters by mutableStateOf(FilterState())
    var query by mutableStateOf("")
    /** The peers' order; null is v1's. */
    var sort by mutableStateOf<Sort?>(null)
    /** A saved view's company until the names are there, and the one it could not open. */
    var asks by mutableStateOf<String?>(null)
        private set
    var away by mutableStateOf<String?>(null)
        private set
    /** How many names the filters leave; null before the list is there. */
    var count by mutableStateOf<Int?>(null)
    /** What this app does not know of the web's view on screen. */
    private var other = JsonObject(emptyMap())

    fun pick(name: String) {
        ticker = name
        away = null
    }

    /** The names are there: a saved view's company opens if it is among the [visible], as on the web; else the open one stays. */
    fun listed(visible: List<FilterRow>) {
        count = visible.size
        val name = asks ?: away ?: return
        // The open company stays, also when the filters leave it out.
        if (name == ticker || visible.any { it.ticker == name }) { if (asks != null) pick(name) else away = null } else away = name
        asks = null
    }
    fun capture() = finView(filters, query, ticker, other)

    /** A saved view; null is RESET. */
    fun show(state: JsonObject?) {
        val view = applyScreenerView(state, REL_RULES)
        filters = view.filters.copy(q = "")
        query = view.query
        other = JsonObject(state.orEmpty() - FIN_VIEW_KEYS)
        away = null
        finFocal(state).let { if (count == null) pick(it) else asks = it }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun FinancialsScreen(
    read: FinRead?,
    names: FinNames?,
    unread: String?,
    nowMs: Long,
    ui: FinUiState = remember { FinUiState() },
    lists: List<WatchList> = emptyList(),
    onTick: (String, String, Boolean, (Result<Boolean>) -> Unit) -> Unit = { _, _, _, _ -> },
    viewsNote: String? = null,
) {
    val c = LocalRc.current
    val now = remember(nowMs / 60_000) { Instant.ofEpochMilli(nowMs).atZone(ZoneId.systemDefault()).toLocalDate() }
    val d = read?.takeIf { it.ticker == ui.ticker }?.answer
    val rows = remember(names, ui.ticker, d) { names?.let { finRows(it, ui.ticker, d?.company ?: ui.ticker) } }
    LaunchedEffect(rows, ui.filters, ui.query, now, ui.asks) { rows?.let { ui.listed(finVisible(it, ui.filters, ui.query, now).first) } }
    var filtersOpen by remember { mutableStateOf(false) }
    var sorting by remember { mutableStateOf(false) }
    var watchFor by remember { mutableStateOf<String?>(null) }
    var aboutOpen by rememberSaveable { mutableStateOf(false) }
    val onList = remember(lists) { lists.flatMap { it.tickers }.toSet() }

    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Spacer(Modifier.height(0.dp)) }
        item {
            Column {
                viewsNote?.let { RcBanner(it, c.amber, c.amberSoft) }
                unread?.let { RcBanner("The list of names could not be read ($it). Press Refresh to try again.", c.amber, c.amberSoft) }
                read?.snapshot?.problem?.takeIf { d != null }?.let { RcBanner(read.reason ?: it.sentence, c.amber, c.amberSoft) }
            }
        }
        if (d != null) item {
            CoPanel {
                RcTitle(if (d.company == d.ticker) d.ticker else "${d.company} ${d.ticker}")
                CoQuiet(listOfNotNull(d.sub, d.filed?.let { "Statements filed $it" }).joinToString("\n"))
            }
        }
        if (names != null && rows != null) item { Pick(names, rows, ui, now, ui.ticker in onList, { filtersOpen = true }) { watchFor = ui.ticker } }
        ui.away?.let { item { RcBanner("${finAway(it, names)} ${ui.ticker} stays open.", c.amber, c.amberSoft) } }
        if (d == null) {
            item {
                if (read == null || read.reading || read.ticker != ui.ticker) CoPanel {
                    CoQuiet("Computing the models of ${ui.ticker}…")
                    RcSkeletonRows(listOf(1.6f, 1f, 1f))
                }
                else RcNotice("The board did not load (${read.reason ?: read.snapshot?.detail ?: read.snapshot?.problem?.sentence ?: "no answer"}). Press Refresh to try again.")
            }
            return@LazyColumn
        }
        items(d.facts.chunked(2)) { pair ->
            Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                pair.forEach { RelTileCard(it, Modifier.weight(1f).fillMaxHeight()) }
            }
        }
        item { CoQuiet("Source: ${d.source}") }
        if (d.warnings.isNotEmpty()) item { Column { d.warnings.forEach { RcBanner(it, c.amber, c.amberSoft) } } }
        item { Remarks(d.remarks) }
        if (d.statements.isNotEmpty()) item { Statements(d) }
        items(d.sections) { Model(it, ui, onList, { sorting = true }) { ticker -> watchFor = ticker } }
        item { RelAbout(d.help, aboutOpen) { aboutOpen = !aboutOpen } }
        item { CoQuiet(d.disclaimer) }
        item { RcFooter("As of ${d.asOf ?: DASH} · live read${read.snapshot?.savedAtMs?.let { " · checked ${age(nowMs - it)}" } ?: ""}") }
    }

    if (filtersOpen && names != null && rows != null) {
        val sectors = remember(rows) { gicsNodes(rows) }
        val themes = remember(names) { themeNodes(names.meta.themes) }
        ModalBottomSheet(onDismissRequest = { filtersOpen = false }, containerColor = c.card) {
            FilterSheet(ui.filters, { ui.filters = it }, ui.query, { ui.query = it }, names.meta, now, sectors, themes, finVisible(rows, ui.filters, ui.query, now).first.size, chips = REL_RULES)
        }
    }
    if (sorting) d?.sections.orEmpty().flatMap { it.blocks }.filterIsInstance<FinBlock.Peers>().firstOrNull()?.let { peers ->
        ModalBottomSheet(onDismissRequest = { sorting = false }, containerColor = c.card) { SortSheet(finColumns(peers), ui.sort) { ui.sort = it } }
    }
    watchFor?.let { ticker ->
        ModalBottomSheet(onDismissRequest = { watchFor = null }, containerColor = c.card) {
            RcWatchListSheet(ticker, lists, onTick) { watchFor = null }
        }
    }
}

/** The filters and the names they leave to pick from; they never touch the statements, as in v1. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Pick(names: FinNames, rows: List<FilterRow>, ui: FinUiState, now: LocalDate, onList: Boolean, onFilters: () -> Unit, onWatch: () -> Unit) = CoPanel {
    val c = LocalRc.current
    val (visible, pass) = remember(rows, ui.filters, ui.query, now) { finVisible(rows, ui.filters, ui.query, now) }
    val bar = remember(names, ui.filters, ui.query, now) { barFilters(ui.filters.copy(q = ui.query), names.meta, now, chips = REL_RULES) }
    val on = bar.count { it.on }
    var typed by rememberSaveable { mutableStateOf("") }
    var picking by remember { mutableStateOf(false) }
    val focus = LocalFocusManager.current
    CoQuiet(filterContext("${coWhole(visible.size)} of ${coWhole(rows.size)} names", bar))
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        RcButton(if (on == 0) "Filters" else "Filters ($on)", onFilters)
        if (on > 0) RcButton("Clear", { ui.filters = FilterState(); ui.query = "" })
    }
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        RcSymbolTile(ui.ticker, onList = onList, onOpen = onWatch)
        RcField(typed, "Search ticker or name", { typed = it }, Modifier.weight(1f).onFocusChanged { picking = it.isFocused })
    }
    if (picking || typed.isNotBlank()) RcSuggestions(remember(rows, pass, typed) { relPicks(rows, visible, pass, typed) }, { it.name }) {
        ui.pick(it)
        typed = ""
        focus.clearFocus()
    }
}

/** Quick Remarks: the stored score, its tags and the three signal cards under each other. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Remarks(r: FinRemarks) = CoPanel {
    val c = LocalRc.current
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        RcTitle("Quick Remarks", Modifier.weight(1f))
        Text(r.score, color = c.bright, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
    }
    Box(Modifier.fillMaxWidth().height(4.dp).clip(RoundedCornerShape(2.dp)).background(c.card2)) {
        Box(Modifier.fillMaxWidth(r.share.coerceIn(0f, 1f)).height(4.dp).background(c.accent))
    }
    CoQuiet((listOf(r.name) + r.facts).joinToString(" · "))
    if (!r.scored) Text("This name was not scored by an Asymmetric Growth Fetch yet.", color = c.fg, fontSize = 12.5.sp)
    if (r.tags.isNotEmpty()) FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        r.tags.forEach { (text, tone) -> RcChip(text, tone = tone) }
    }
    r.signals.forEach { s ->
        Column {
            SheetTitle(s.title)
            s.lines.forEach { line ->
                val (mark, said, tone) = when (line.passed) { true -> Triple("✓", "met", c.pos); false -> Triple("✗", "not met", c.neg); null -> Triple("?", "unknown", c.muted) }
                Row(Modifier.fillMaxWidth().padding(vertical = 3.dp).semantics(mergeDescendants = true) {}, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(mark, color = tone, fontSize = 12.5.sp, modifier = Modifier.width(12.dp).semantics { contentDescription = said })
                    Text(line.label, color = c.muted, fontSize = 12.sp, modifier = Modifier.weight(1f))
                    Text(line.value, color = c.fg, fontSize = 12.sp, style = Tabular)
                }
            }
        }
    }
}

/** The stored statements as charts, by year or by quarter: four charts, and the newest period from its revenue down to its net income. */
@Composable
private fun Statements(d: FinAnswer) = CoPanel {
    val c = LocalRc.current
    var view by rememberSaveable(d.ticker) { mutableStateOf(d.statements.first().first) }
    val s = d.statements.firstOrNull { it.first == view }?.second ?: d.statements.first().second
    RcTitle("Statements")
    if (d.statements.size > 1) RcSegmented(d.statements.map { it.first to it.first }, view, Modifier) { view = it }
    s.lead?.let { Text(it, color = c.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold) }
    s.charts.forEach { p ->
        F13Chart(p, 150.dp)
    }
    s.bridgeTitle?.let { title ->
        Column {
            SheetTitle(title)
            s.bridge.forEach { r ->
                Column(Modifier.fillMaxWidth().padding(vertical = 4.dp).semantics(mergeDescendants = true) {}, verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    val weight = if (r.whole) FontWeight.SemiBold else FontWeight.Normal
                    Row(Modifier.fillMaxWidth()) {
                        Text(r.label, color = if (r.whole) c.bright else c.muted, fontSize = 12.5.sp, fontWeight = weight, modifier = Modifier.weight(1f))
                        Text("${r.text} · ${r.share}", color = if (r.whole) c.bright else c.muted, fontSize = 12.5.sp, fontWeight = weight, style = Tabular)
                    }
                    val (left, right) = minOf(r.from, r.to) to maxOf(r.from, r.to)
                    Row(Modifier.fillMaxWidth().height(8.dp)) {
                        Spacer(Modifier.weight(maxOf(left, 0.0001f)))
                        Box(Modifier.weight(maxOf(right - left, 0.004f)).height(8.dp).clip(RoundedCornerShape(2.dp)).background(if (r.whole) c.data1 else (if (r.to < r.from) c.neg else c.pos).copy(alpha = 0.55f)))
                        Spacer(Modifier.weight(maxOf(1f - right, 0.0001f)))
                    }
                }
            }
        }
    }
    s.notes.forEach { CoQuiet(it) }
}

@Composable
private fun Model(s: FinSection, ui: FinUiState, onList: Set<String>, onSort: () -> Unit, onWatch: (String) -> Unit) = CoPanel {
    val c = LocalRc.current
    RcTitle(s.title)
    s.note?.let { Text(it, color = c.fg, fontSize = 12.5.sp) }
    s.blocks.forEach { b ->
        when (b) {
            is FinBlock.Pairs -> Column {
                SheetTitle(b.title)
                RcPairs(b.rows)
                b.foot?.let { Box(Modifier.padding(top = 4.dp)) { CoQuiet(it) } }
            }
            is FinBlock.Table -> Years(b)
            is FinBlock.Check -> Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                RcChip(b.word, tone = if (b.ok) "pos" else "neg")
                CoQuiet(b.items.joinToString(" · "))
            }
            is FinBlock.Words -> CoQuiet(b.text)
            is FinBlock.Peers -> Peers(b, ui.sort, onList, onSort, onWatch)
            is FinBlock.Grid -> Grid(b)
        }
    }
}

/** The years of a projection stand across, its lines down the screen: a label and its figures under it. */
@Composable
private fun Years(t: FinBlock.Table) = Column {
    val c = LocalRc.current
    SheetTitle(t.title)
    Row(Modifier.fillMaxWidth()) { t.years.forEach { Text(it, color = c.muted, fontSize = 11.sp, textAlign = TextAlign.End, modifier = Modifier.weight(1f)) } }
    t.rows.forEach { (label, cells) ->
        Column(Modifier.fillMaxWidth().padding(vertical = 3.dp).semantics(mergeDescendants = true) {}) {
            Text(label, color = c.muted, fontSize = 11.sp)
            Row(Modifier.fillMaxWidth()) { cells.forEach { Text(it, color = c.fg, fontSize = 11.sp, style = Tabular, textAlign = TextAlign.End, modifier = Modifier.weight(1f)) } }
        }
        HorizontalDivider(color = c.border)
    }
}

/** A card a peer: its figures under the names v1's columns have, and its marks in words. */
@Composable
private fun Peers(b: FinBlock.Peers, sort: Sort?, onList: Set<String>, onSort: () -> Unit, onWatch: (String) -> Unit) = Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
    val c = LocalRc.current
    SheetTitle(b.title)
    if (b.rows.isNotEmpty()) RcButton(sortLabel(finColumns(b), sort), onSort)
    if (b.rows.isEmpty()) CoQuiet("No peers.")
    finPeers(b, sort).forEach { p ->
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                RcSymbolTile(p.ticker, onList = p.ticker in onList, onOpen = { onWatch(p.ticker) })
                Text(p.ticker, color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                p.marks.forEach { (text, _) -> RcChip(text, tone = "amber") }
            }
            p.marks.forEach { (text, about) -> CoQuiet("$text: $about") }
            F13Columns(4, b.head.drop(1).zip(p.cells)) { (label, value) -> F13Figure(label, value, "zero", null) }
            HorizontalDivider(color = c.border)
        }
    }
}

@Composable
private fun Grid(g: FinBlock.Grid) = Column {
    val c = LocalRc.current
    CoQuiet(g.title)
    Row(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
        Text("WACC \\ g", color = c.muted, fontSize = 11.sp, modifier = Modifier.width(64.letters))
        g.growth.forEach { Text(it, color = c.muted, fontSize = 11.sp, style = Tabular, textAlign = TextAlign.End, modifier = Modifier.weight(1f).padding(horizontal = 8.dp)) }
    }
    g.rows.forEachIndexed { i, (wacc, cells) ->
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text(wacc, color = c.muted, fontSize = 12.sp, style = Tabular, modifier = Modifier.width(64.letters))
            cells.forEachIndexed { j, cell -> RcHeatCell(cell.text, cell.step, base = g.base == i to j, Modifier.weight(1f)) }
        }
    }
    Box(Modifier.padding(top = 6.dp)) { CoQuiet(g.rule) }
}

/** `heat-cell`: a figure, "base" beside the base value, on a tint of four steps, green for [step] over 0 and red under it; the rule is printed beside the grid. */
@Composable
internal fun RcHeatCell(text: String, step: Int, base: Boolean, modifier: Modifier = Modifier) {
    val c = LocalRc.current
    val soft = if (step == 0) Color.Transparent else (if (step > 0) c.pos else c.neg).copy(alpha = 0.1f * kotlin.math.abs(step))
    Text(
        if (base) "base $text" else text, color = if (base) c.bright else c.fg, fontSize = 12.5.sp, fontWeight = if (base) FontWeight.SemiBold else FontWeight.Normal, style = Tabular, maxLines = 1, textAlign = TextAlign.End,
        modifier = modifier.background(soft).then(if (base) Modifier.border(1.5.dp, c.accent) else Modifier).padding(horizontal = 8.dp, vertical = 6.dp),
    )
}
