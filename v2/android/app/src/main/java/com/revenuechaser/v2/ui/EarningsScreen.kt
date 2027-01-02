package com.revenuechaser.v2.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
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
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.contract.RcColors
import com.revenuechaser.v2.repo.Snapshot
import com.revenuechaser.v2.ui.settings.RcChip
import kotlinx.serialization.json.JsonObject
import java.time.Instant
import java.time.ZoneId
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.sin

/*
 * Earnings Radar on the phone: the web's board (`v2/web/src/earnings/`), the page the last Fetch wrote. Refresh reads the
 * written page again and scores nothing.
 */

/** The screen's working copy: kept by the caller, so the toolbar's saved views read and set it. */
class EarningsUiState {
    var tab by mutableStateOf(earnTab(null))
    /** Quarters in the charts of an open name. */
    var window by mutableStateOf(earnWindow(null))
    var filters by mutableStateOf(FilterState())
    /** Null is v1's order. */
    var sort by mutableStateOf<Sort?>(null)
    /** Names in the list, for the toolbar. */
    var count by mutableStateOf<Int?>(null)
    /** What this app does not know of the web's view on screen. */
    private var other = JsonObject(emptyMap())

    fun capture() = earnView(tab, window, sort, filters, other)

    /** A saved view; null is RESET. */
    fun show(state: JsonObject?) {
        tab = earnTab(state)
        window = earnWindow(state)
        filters = filtersFromJson(state?.get("filters"), EARN_RULES)
        sort = applyScreenerView(state).sort
        other = JsonObject(state.orEmpty() - EARN_VIEW_KEYS)
    }
}

private fun RcColors.said(tone: String): Color = when (tone) { "sky" -> accent; "muted" -> muted; else -> of(tone) }
private fun chipTone(tone: String) = if (tone == "sky") "q" else tone

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun EarningsScreen(
    snapshot: Snapshot?,
    answer: ErAnswer?,
    nowMs: Long,
    ui: EarningsUiState = remember { EarningsUiState() },
    lists: List<WatchList> = emptyList(),
    onTick: (String, String, Boolean, (Result<Boolean>) -> Unit) -> Unit = { _, _, _, _ -> },
    viewsNote: String? = null,
    fetch: FetchNow = FetchNow(),
    onFetch: (List<String>) -> Unit = {},
    beforeFetch: suspend (List<String>) -> EarnBefore? = { null },
    onPutBack: (String) -> Unit = {},
    /** "Moves around earnings" of a name, read when it opens; without it the part is not drawn. */
    around: (suspend (String) -> EaRead)? = null,
) {
    val c = LocalRc.current
    val now = remember(nowMs / 60_000) { Instant.ofEpochMilli(nowMs).atZone(ZoneId.systemDefault()).toLocalDate() }
    val p = answer?.page
    val shown = remember(p, ui.filters, ui.sort, now) { p?.let { earnShown(it, ui.filters, ui.sort, now) }.orEmpty() }
    val left = shown.sumOf { it.names.size }
    LaunchedEffect(p, left) { ui.count = p?.let { left } }
    val onList = remember(lists) { lists.flatMap { it.tickers }.toSet() }
    var fetching by remember { mutableStateOf(false) }
    var filtering by remember { mutableStateOf(false) }
    var sorting by remember { mutableStateOf(false) }
    var openName by remember { mutableStateOf<String?>(null) }
    var watchFor by remember { mutableStateOf<String?>(null) }
    // A name that left the page does not open by itself when it comes back.
    LaunchedEffect(p) { if (p?.names.orEmpty().none { it.ticker == openName }) openName = null }
    val away = askedOf(EARN_BOARD, p != null) { t -> p!!.names.any { it.ticker == t }.also { if (it) openName = t } }
    // The sections pressed open or shut on this page.
    var pressed by remember(p) { mutableStateOf(emptyMap<Int, Boolean>()) }
    var aboutOpen by rememberSaveable { mutableStateOf(false) }
    var gatesOpen by rememberSaveable { mutableStateOf(false) }

    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Spacer(Modifier.height(0.dp)) }
        item {
            Column {
                viewsNote?.let { RcBanner(it, c.amber, c.amberSoft) }
                if (answer != null) snapshot?.problem?.let { RcBanner(it.sentence, c.amber, c.amberSoft) }
                away?.let { RcBanner(it, c.amber, c.amberSoft) }
                FetchLine(fetch)
                p?.notices?.forEach { RcBanner(it, c.amber, c.amberSoft) }
            }
        }
        if (answer == null) {
            item {
                if (snapshot?.problem != null) RcNotice("The board did not load (${snapshot.detail ?: snapshot.problem.sentence}). Press Refresh to try again.")
                else CoPanel { RcSkeletonRows(listOf(1.6f, 1f, 1f)) }
            }
            return@LazyColumn
        }
        item {
            CoPanel {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    RcTitle(if (p == null) "" else if (p.names.isEmpty()) p.sub else earnLead(p.names), Modifier.weight(1f))
                    RcButton(if (fetch.running == null) "Fetch…" else "Fetching…", { fetching = true }, enabled = fetch.running == null)
                }
                if (p != null && p.names.isNotEmpty()) CoQuiet(earnUnderLead(p))
                if (p?.gates.orEmpty().isNotEmpty()) {
                    FoldLine("Limits and names", gatesOpen) { gatesOpen = !gatesOpen }
                    if (gatesOpen) p?.gates?.forEach { Gate(it) }
                }
            }
        }
        if (answer.message.isNotEmpty()) item { RcNotice(listOf(answer.message, answer.hint).filter { it.isNotEmpty() }.joinToString(" ")) }
        if (p != null && p.names.isNotEmpty()) {
            item { RcSegmented(p.tabs, ui.tab, Modifier) { ui.tab = it } }
            item {
                val bar = earnBar(p, ui.filters, now)
                Column {
                    FlowRow(Modifier.padding(bottom = 8.dp), horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        EARN_RULES.chips.forEach { (key, label) ->
                            val on = key in ui.filters.rules
                            RcToggle(label, on) { ui.filters = ui.filters.copy(rules = if (on) ui.filters.rules - key else ui.filters.rules + key) }
                        }
                    }
                    FilterBarCard(
                        filterContext("$left of ${p.names.size} names", bar), bar.count { it.on }, sortLabel(earnColumns(p), ui.sort), left,
                        onFilters = { filtering = true }, onSort = { sorting = true }, onClear = { ui.filters = FilterState(earn = ui.filters.earn, earnFilter = ui.filters.earnFilter) },
                    )
                }
            }
            shown.forEachIndexed { i, s ->
                val closed = s.closed && pressed[i] != false
                item(key = "s$i") {
                    // Only a section v1 folds is a press; the others stay as they are.
                    val fold = if (p.sections[i].closed) Modifier.clickable { pressed = pressed + (i to !closed) }.heightIn(min = 28.dp) else Modifier
                    Row(fold.padding(horizontal = 4.dp).padding(top = 8.dp)) {
                        if (p.sections[i].closed) Text(if (closed) "▸ " else "▾ ", color = c.muted, fontSize = 14.sp, modifier = Modifier.alignByBaseline())
                        RcTitle(s.title, Modifier.weight(1f).alignByBaseline())
                        Text("(${s.count})", color = c.muted, fontSize = 12.sp, style = Tabular, modifier = Modifier.alignByBaseline())
                    }
                }
                if (!closed) itemsIndexed(s.names, key = { j, n -> "$i $j ${n.ticker}" }) { _, n -> NameCard(p, n, ui.tab, n.ticker in onList, { watchFor = n.ticker }) { openName = n.ticker } }
            }
        }
        if (p != null && p.help.isNotEmpty()) item { RelAbout(p.help, aboutOpen) { aboutOpen = !aboutOpen } }
        items(p?.folds.orEmpty()) { (title, blocks) -> RcFoldPanel(title, blocks) }
        item { RcFooter(listOfNotNull(answer.lastSync.ifEmpty { null }, snapshot?.savedAtMs?.let { "checked ${age(nowMs - it)}" }).joinToString(" · ")) }
    }

    if (fetching) ModalBottomSheet(onDismissRequest = { fetching = false }, containerColor = c.card) {
        EarningsFetchSheet(now, read = beforeFetch, onPutBack = { fetching = false; onPutBack(it) }) { fetching = false; onFetch(it) }
    }
    if (p == null) return
    if (filtering) {
        val sectors = remember(p) { gicsNodes(p.names.map { it.fact }) }
        val themes = remember(p) { themeNodes(p.meta.themes) }
        ModalBottomSheet(onDismissRequest = { filtering = false }, containerColor = c.card) {
            FilterSheet(ui.filters, { ui.filters = it.copy(q = ui.filters.q) }, ui.filters.q, { ui.filters = ui.filters.copy(q = it) }, p.meta, now, sectors, themes, left, chips = EARN_RULES, earnings = false)
        }
    }
    if (sorting) ModalBottomSheet(onDismissRequest = { sorting = false }, containerColor = c.card) { SortSheet(earnColumns(p), ui.sort) { ui.sort = it } }
    openName?.takeIf { !LocalCompany.current.up }?.let { ticker -> p.names.firstOrNull { it.ticker == ticker } }?.let { n ->
        ModalBottomSheet(onDismissRequest = { openName = null }, containerColor = c.card) {
            EarningsNameSheet(p, n, ui.window, { ui.window = it }, n.ticker in onList, around) { watchFor = n.ticker }
        }
    }
    watchFor?.let { ticker ->
        ModalBottomSheet(onDismissRequest = { watchFor = null }, containerColor = c.card) { RcWatchListSheet(ticker, lists, onTick) { watchFor = null } }
    }
}

/** A line that opens what stands under it. */
@Composable
private fun FoldLine(label: String, open: Boolean, onOpen: () -> Unit) = Text(
    "${if (open) "▾" else "▸"}  $label", color = LocalRc.current.fg, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold,
    modifier = Modifier.fillMaxWidth().heightIn(min = 28.dp).semantics { stateDescription = if (open) "open" else "closed" }.clickable(role = Role.Button, onClick = onOpen).padding(vertical = 5.dp),
)

/** A line of v1's gates box: how many names came in, and why the others did not. */
@Composable
private fun Gate(parts: List<ErPart>) {
    val c = LocalRc.current
    Text(
        buildAnnotatedString { parts.forEach { withStyle(SpanStyle(color = if (it.tone.isEmpty()) c.fg else c.said(it.tone), fontWeight = if (it.strong) FontWeight.SemiBold else null)) { append(it.text) } } },
        fontSize = 12.sp, lineHeight = 16.sp,
    )
}

/** Its tile opens the watch lists; the rest of the head opens the name. */
@Composable
private fun NameHead(n: ErName, onList: Boolean, onWatch: () -> Unit) = Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
    val c = LocalRc.current
    RcSymbolTile(n.ticker, onList = onList, onOpen = onWatch)
    Column(Modifier.weight(1f)) {
        Text(buildAnnotatedString {
            append(n.ticker)
            n.cells["ticker"]?.marks?.forEach { withStyle(SpanStyle(color = c.said(it.tone))) { append(" ${it.text}") } }
        }, color = c.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
        CoQuiet(n.name)
    }
    Column(horizontalAlignment = Alignment.End) {
        Text(n.cells["price"]?.text ?: DASH, color = c.fg, fontSize = 13.sp, style = Tabular)
        n.cells["price"]?.sub?.ifEmpty { null }?.let { CoQuiet(it) }          // the day of an old close
        CoQuiet(n.cells["datetime"]?.text ?: n.session)
        n.cells["tradeBy"]?.let { CoQuiet("trade by ${it.text}") }            // the last day to trade before the report (#2383)
    }
}

/** One name: v1's row under its ticker, the open view's columns with each label over its value. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun NameCard(p: ErPage, n: ErName, tab: String, onList: Boolean, onWatch: () -> Unit, onOpen: () -> Unit) = CoPanel(Modifier.clickable(onClickLabel = "Open ${n.ticker}", role = Role.Button, onClick = onOpen)) {
    NameHead(n, onList, onWatch)
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        n.cells["action"]?.let { CallWord(it) }
        n.cells["bias"]?.let { Text(it.text, color = LocalRc.current.said(it.tone), fontSize = 13.sp, lineHeight = 22.sp, fontWeight = FontWeight.SemiBold) }
    }
    n.cells["action"]?.sub?.ifEmpty { null }?.let { CoQuiet(it) }
    val (drawn, plain) = remember(p, n, tab) { earnBody(p, tab).mapNotNull { col -> n.cells[col.id]?.let { col.label to it } }.partition { it.second.drawn } }
    plain.chunked(2).forEach { pair -> F13Columns(2, pair) { (label, cell) -> Labelled(label) { CellView(cell) } } }
    drawn.forEach { (label, cell) -> Labelled(label) { CellView(cell) } }
}

/** The call of a name; only a trade call is filled with colour. */
@Composable
private fun CallWord(cell: ErCell) {
    val c = LocalRc.current
    val filled = if (cell.call.isEmpty()) Modifier else Modifier.clip(RoundedCornerShape(4.dp)).background(c.said(cell.call)).padding(horizontal = 8.dp)
    Text(cell.text, color = if (cell.call.isEmpty()) c.bright else c.card, fontSize = 13.sp, lineHeight = 22.sp, fontWeight = FontWeight.SemiBold, modifier = filled)
}

@Composable
private fun Labelled(label: String, content: @Composable () -> Unit) = Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
    Text(label, color = LocalRc.current.muted, fontSize = 11.sp, lineHeight = 15.sp, maxLines = 1)
    content()
}

// ── a cell in v1's words; the drawn ones keep v1's own geometry ──

@Composable
private fun CellView(cell: ErCell) {
    val c = LocalRc.current
    when {
        cell.bars.isNotEmpty() -> Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
            PrintBars(cell.bars)
            if (cell.sub.isNotEmpty()) CoQuiet(cell.sub)
        }
        cell.chips.isNotEmpty() -> Beats(cell)
        cell.line != null -> Since(cell, cell.line)
        cell.levels.isNotEmpty() -> GexTrack(cell)
        else -> Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
            if (cell.badge) RcChip(cell.text, tone = chipTone(cell.tone))
            else Text(buildAnnotatedString {
                append(cell.text)
                cell.marks.forEach { withStyle(SpanStyle(color = c.said(it.tone))) { append(" ${it.text}") } }
            }, color = c.said(cell.tone), fontSize = 13.sp, fontWeight = FontWeight.Medium, style = Tabular)
            cell.fill?.let { share ->
                Box(Modifier.width(64.dp).height(4.dp).clip(RoundedCornerShape(2.dp)).background(c.card2)) {
                    Box(Modifier.fillMaxWidth((share / 100).toFloat().coerceIn(0f, 1f)).height(4.dp).background(c.said(cell.tone)))
                }
            }
            cell.pips?.let { on ->
                Row(horizontalArrangement = Arrangement.spacedBy(2.dp)) {
                    repeat(cell.of) { i -> Box(Modifier.width(6.dp).height(4.dp).clip(RoundedCornerShape(1.dp)).background(if (i < on) c.said(cell.lit) else c.card2)) }
                }
            }
            if (cell.sub.isNotEmpty()) CoQuiet(cell.sub)
        }
    }
}

/** Four bars, the oldest print left, the % under each: the return from that print to the last close. */
@Composable
private fun PrintBars(bars: List<ErBar>) = Row(verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
    val c = LocalRc.current
    bars.forEach { b ->
        Column(Modifier.width(44.dp).semantics(mergeDescendants = true) {}, horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Box(Modifier.width(18.dp).height(b.high.dp).clip(RoundedCornerShape(topStart = 2.dp, topEnd = 2.dp)).background(c.said(b.tone)))
            Text(b.text, color = c.said(b.tone), fontSize = 11.5.sp, style = Tabular, maxLines = 1)
        }
    }
}

@Composable
private fun Beats(cell: ErCell) = Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
    val c = LocalRc.current
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
        cell.chips.forEach {
            if (it.cut) Box(Modifier.width(2.dp).height(20.dp).background(c.said("amber")))
            Text(it.text, color = c.said(it.tone), fontSize = 11.5.sp, style = Tabular, textAlign = TextAlign.Center, maxLines = 1, modifier = Modifier.weight(1f).clip(RoundedCornerShape(3.dp)).background(c.said(it.tone).copy(alpha = 0.14f)).padding(vertical = 3.dp))
        }
    }
    CoQuiet("${cell.sub} ${cell.tag}".trim())
}

/** The closes since the last report against the close it is measured from (the dashed line). */
@Composable
private fun Since(cell: ErCell, line: ErLine) = Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
    val c = LocalRc.current
    val tone = c.said(cell.tone)
    Canvas(Modifier.width(120.dp).height(44.dp).semantics { contentDescription = "Closes since the last report, ${cell.text}" }) {
        fun at(x: Double, y: Double) = Offset((x / 80 * size.width).toFloat(), ((y - 6) / 33 * size.height).toFloat())
        drawLine(c.muted, at(4.0, line.base), at(76.0, line.base), 1.dp.toPx(), pathEffect = PathEffect.dashPathEffect(floatArrayOf(3.dp.toPx(), 3.dp.toPx())))
        line.points.zipWithNext().forEach { (a, b) -> drawLine(tone, at(a.first, a.second), at(b.first, b.second), 1.8.dp.toPx()) }
    }
    Column {
        Text(cell.text, color = tone, fontSize = 13.sp, fontWeight = FontWeight.Medium, style = Tabular)
        CoQuiet("${line.from} → ${line.now}")
    }
}

private fun RcColors.level(kind: String) = when (kind) { "put" -> pos; "magnet" -> accent; "flip" -> amber; "call" -> neg; else -> bright }

/** v1's levels on their true scale, each letter over its strike and held clear of its neighbour. */
@Composable
private fun GexTrack(cell: ErCell) {
    val c = LocalRc.current
    val ink = rememberTextMeasurer(cacheSize = 32)
    Text(cell.text, color = c.said(cell.tone), fontSize = 12.sp, style = Tabular)
    Canvas(Modifier.fillMaxWidth().height(62.dp).semantics { contentDescription = cell.levels.joinToString { "${it.name} ${it.strike}" } }) {
        val inset = 22.dp.toPx()
        fun x(share: Double) = (inset + (size.width - 2 * inset) * share / 100).toFloat()
        val y = 8.dp.toPx()
        drawLine(c.border, Offset(x(0.0), y), Offset(x(100.0), y), 3.dp.toPx())
        cell.levels.forEach { l ->
            drawLine(c.level(l.kind), Offset(x(l.tick), y - 6.dp.toPx()), Offset(x(l.tick), y + 6.dp.toPx()), (if (l.kind == "spot") 3 else 2).dp.toPx())
            word(ink, l.key, x(l.at), 24.dp.toPx(), c.level(l.kind), middle = true, bold = true)
            word(ink, l.strike, x(l.at), 39.dp.toPx(), c.fg, middle = true)
            word(ink, l.name, x(l.at), 53.dp.toPx(), c.muted, middle = true)
        }
    }
}

// ── an open name: v1's drawer ──

@Composable
internal fun EarningsNameSheet(p: ErPage, n: ErName, window: Int, onWindow: (Int) -> Unit, onList: Boolean = false, around: (suspend (String) -> EaRead)? = null, onWatch: () -> Unit = {}) = Column(
    Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 12.dp).padding(bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp),
) {
    val c = LocalRc.current
    NameHead(n, onList, onWatch)
    SheetTitle("Decision — which rule produced this action")
    n.card.tiles.chunked(2).forEach { pair ->
        Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            pair.forEach { t ->
                Column(Modifier.weight(1f).fillMaxHeight().clip(RoundedCornerShape(10.dp)).background(c.card).border(1.dp, c.border, RoundedCornerShape(10.dp)).padding(12.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    CoQuiet(t.label)
                    Text(t.value, color = c.said(t.tone), fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                    CoQuiet(t.note)
                }
            }
        }
    }
    Column { n.card.rules.forEach { Rule(it) } }
    Radar(n.card.radar)
    SheetTitle("Market structure")
    if (n.card.structure.isEmpty()) CoQuiet("No structure data.")
    Column { n.card.structure.forEach { (k, v, tone) -> Under(k) { Text(v, color = c.said(tone), fontSize = 12.5.sp, lineHeight = 17.sp) } } }
    SheetTitle("Charts")
    RcSegmented(listOf("4" to "4 quarters", "8" to "8 quarters"), "$window", Modifier) { onWindow(it.toInt()) }
    Charts(n.card, window)
    if (around != null) {
        var read by remember(n.ticker) { mutableStateOf<EaRead?>(null) }
        LaunchedEffect(n.ticker, p) { read = around(n.ticker) }
        EarnAround(read, window)
    }
    SheetTitle("All columns")
    p.groups.forEach { (group, title) ->
        Text(title, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
        Column {
            p.columns.filter { it.group == group }.forEach { col ->
                n.cells[col.id]?.let { cell ->
                    Under(col.label) {
                        CellView(cell)
                        cell.tips.forEach { CoQuiet(it) }
                    }
                }
            }
        }
    }
}

@Composable
private fun Under(label: String, content: @Composable () -> Unit) {
    Column(Modifier.fillMaxWidth().padding(vertical = 6.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
        Text(label, color = LocalRc.current.muted, fontSize = 11.sp)
        content()
    }
    HorizontalDivider(color = LocalRc.current.border)
}

@Composable
private fun Rule(r: ErRule) {
    val c = LocalRc.current
    Row(Modifier.fillMaxWidth().padding(vertical = 5.dp).semantics(mergeDescendants = true) {}, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(r.rule, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.width(80.letters))
        Column(Modifier.weight(1f)) {
            Text(buildAnnotatedString {
                if (r.tone.isNotEmpty()) withStyle(SpanStyle(color = c.of(r.tone))) { append(if (r.tone == "pos") "✓ " else "✗ ") }
                append(r.why)
            }, color = c.fg, fontSize = 12.5.sp, lineHeight = 17.sp)
            if (r.role.isNotEmpty()) CoQuiet(r.role)
        }
    }
    HorizontalDivider(color = c.border)
}

/** An axis per rule that returned data: the middle is -100, the ring half way out 0, the edge +100. The rules above it carry the
 * same numbers as text. */
@Composable
private fun Radar(axes: List<Pair<String, Double>>) {
    val c = LocalRc.current
    var open by rememberSaveable { mutableStateOf(false) }
    FoldLine("Show radar", open) { open = !open }
    if (!open) return
    if (axes.isEmpty()) return CoQuiet("no rule data")
    val ink = rememberTextMeasurer(cacheSize = 32)
    Canvas(Modifier.fillMaxWidth().height(220.dp).semantics { contentDescription = axes.joinToString { it.first } }) {
        val middle = Offset(size.width / 2, size.height / 2)
        val far = 66.dp.toPx()
        fun at(i: Int, v: Double): Offset {
            val angle = -PI / 2 + i * 2 * PI / axes.size
            return middle + Offset((far * (0.5 + 0.5 * v) * cos(angle)).toFloat(), (far * (0.5 + 0.5 * v) * sin(angle)).toFloat())
        }
        listOf(0.25f, 0.5f, 0.75f, 1f).forEach { drawCircle(if (it == 0.5f) c.muted else c.grid, far * it, middle, style = Stroke(1.dp.toPx())) }
        axes.indices.forEach { drawLine(c.grid, middle, at(it, 1.0), 1.dp.toPx()) }
        val shape = Path().apply {
            axes.forEachIndexed { i, (_, v) -> at(i, v).let { if (i == 0) moveTo(it.x, it.y) else lineTo(it.x, it.y) } }
            close()
        }
        drawPath(shape, c.data1.copy(alpha = 0.18f))
        drawPath(shape, c.data1, style = Stroke(1.5.dp.toPx()))
        axes.forEachIndexed { i, (label, v) ->
            drawCircle(if (v > 0) c.pos else if (v < 0) c.neg else c.muted, 3.5.dp.toPx(), at(i, v))
            val on = at(i, 1.25)
            val aside = abs(on.x - middle.x) > 8.dp.toPx()
            word(ink, label, on.x, on.y, c.fg, end = aside && on.x < middle.x, middle = !aside)
        }
    }
    CoQuiet("center = negative · middle ring = neutral · outer = positive")
}

@Composable
private fun Charts(card: ErCard, window: Int) {
    val figures = card.figures["$window"] ?: return CoQuiet("No completed earnings history.")
    val quarters = remember(card, window) { card.quarters.takeLast(window) }
    if (figures.revenue.isEmpty()) {
        ChartTitle("Revenue ($)")
        CoQuiet(card.noRevenue.ifEmpty { "No revenue data available." } + " Actual revenue only — no consensus data available.")
    } else Column {
        if (quarters.count { it.revenue != null } == 1 && quarters.none { it.revenueEst != null }) { ChartTitle("Revenue ($)"); CoQuiet("Revenue is stored for one quarter only: no chart.") }
        else F13Chart(remember(quarters) { earnRevenue(quarters) }, 130.dp)
        Figures(figures.revenue)
    }
    Column {
        if (quarters.isNotEmpty()) F13Chart(remember(quarters) { earnEps(quarters) }, 130.dp)
        else { ChartTitle("EPS ($)"); CoQuiet("No completed earnings history.") }
        Figures(figures.eps)
    }
    if (quarters.isNotEmpty()) MoveChart(quarters)
    else { ChartTitle("Report move (%)"); CoQuiet("No completed earnings history.") }
    Figures(figures.move)
    Column { quarters.asReversed().forEach { Quarter(it) } }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Figures(rows: List<Pair<String, String>>) = FlowRow(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
    val c = LocalRc.current
    rows.forEach { (k, v) -> Text(buildAnnotatedString { append("$k: "); withStyle(SpanStyle(color = c.bright, fontWeight = FontWeight.SemiBold)) { append(v) } }, color = c.muted, fontSize = 12.sp, style = Tabular) }
}

/** The move on the report's day against the move the options implied before it: a dot on a dashed ± band, ringed where the move was larger. */
@Composable
private fun MoveChart(quarters: List<ErQuarter>) = Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
    val c = LocalRc.current
    val ink = rememberTextMeasurer(cacheSize = 32)
    val max = earnReach(quarters)
    ChartTitle("Report move (%)")
    Canvas(Modifier.fillMaxWidth().height(170.dp).semantics { contentDescription = quarters.joinToString("; ") { "${it.q}: actual ${it.said("actual")}, implied ${it.said("implied")}" } }) {
        val (left, top, bottom) = Triple(40.dp.toPx(), 8.dp.toPx(), size.height - 20.dp.toPx())
        fun y(v: Double) = ((top + bottom) / 2 - v / max * (bottom - top) / 2).toFloat()
        earnTicks(max).forEach { v ->
            drawLine(if (v == 0.0) c.muted else c.grid, Offset(left, y(v)), Offset(size.width, y(v)), 1.dp.toPx())
            word(ink, "${if (v > 0) "+" else ""}${fixed(v, 0)}%", left - 6.dp.toPx(), y(v), c.muted, end = true)
        }
        val wide = (size.width - left) / quarters.size
        quarters.forEachIndexed { i, q ->
            val x = left + (i + 0.5f) * wide
            q.implied?.let { abs(it) }?.let { v ->
                val half = 8.dp.toPx()
                drawRoundRect(c.muted, Offset(x - half, y(v)), Size(2 * half, y(-v) - y(v)), CornerRadius(half), style = Stroke(1.2.dp.toPx(), pathEffect = PathEffect.dashPathEffect(floatArrayOf(3.dp.toPx(), 3.dp.toPx()))))
            }
            q.actual?.let { v ->
                val tone = if (q.moveTone.isEmpty()) c.muted else c.of(q.moveTone)
                drawCircle(tone, 4.dp.toPx(), Offset(x, y(v)))
                if (q.over) drawCircle(tone, 7.dp.toPx(), Offset(x, y(v)), style = Stroke(1.5.dp.toPx()))
            }
            if (quarters.size <= 4 || i % 2 == 0) word(ink, q.q, x, size.height - 7.dp.toPx(), c.muted, middle = true)
        }
    }
    CoQuiet("A dot: the actual move, green up and red down. The dashed band: the implied ± move. A ring: the actual move exceeded the implied one.")
}

/** What v1 shows under the pointer on its three charts. */
@Composable
private fun Quarter(q: ErQuarter) {
    val c = LocalRc.current
    Column(Modifier.fillMaxWidth().padding(vertical = 6.dp).semantics(mergeDescendants = true) {}, verticalArrangement = Arrangement.spacedBy(3.dp)) {
        Text(buildAnnotatedString { append(q.q); withStyle(SpanStyle(color = c.muted, fontWeight = FontWeight.Normal)) { append("  ${told(q.date)}") } }, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
        F13Columns(2, listOf(Triple("EPS / est", "${q.said("eps")} / ${q.said("est")}", ""), Triple("Surprise", q.said("surprise"), q.epsTone))) { (label, text, tone) -> F13Figure(label, text, tone, null) }
        F13Columns(2, listOf(Triple("Move / implied", "${q.said("actual")} / ${q.said("implied")}", q.moveTone), Triple("Revenue", q.said("revenue"), ""))) { (label, text, tone) -> F13Figure(label, text, tone, null) }
    }
    HorizontalDivider(color = c.border)
}
