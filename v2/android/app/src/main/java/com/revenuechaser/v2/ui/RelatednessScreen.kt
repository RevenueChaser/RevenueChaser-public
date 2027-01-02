package com.revenuechaser.v2.ui

import androidx.activity.compose.ReportDrawnWhen
import androidx.compose.foundation.background
import androidx.compose.foundation.border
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
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.ExperimentalMaterial3Api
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.RefreshState
import com.revenuechaser.v2.repo.Snapshot
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import java.time.Instant
import java.time.ZoneId

/*
 * Relatedness on the phone (its plan, PR C): one company and the companies whose business is closest to it, a card each.
 * The reads are `RelState`; every rule and figure is `Relatedness.kt`.
 */

/** The screen's working copy: kept by the caller, so the toolbar's saved views read and set it. */
class RelUiState {
    var filters by mutableStateOf(FilterState())
    var query by mutableStateOf("")
    /** The company asked for; the filters may hide it, then [shown] is the first that passes. */
    var picked by mutableStateOf<String?>(null)
    var shown by mutableStateOf<String?>(null)
    /** The company whose list is open to the end: another one opens short. */
    var allFor by mutableStateOf<String?>(null)
    /** The web's sort of the view on screen: the phone draws none, and saves it back as it was. */
    private var sort: JsonElement = JsonNull

    fun capture() = relViewState(filters, query, shown, shown != null && allFor == shown, sort)

    /** A saved view; null is RESET. A view without a company leaves the open one. */
    fun show(state: JsonObject?) {
        val view = applyScreenerView(state, REL_RULES)
        filters = view.filters.copy(q = "")
        query = view.query
        val focal = state?.str("focal")
        if (focal != null || state == null) picked = focal
        allFor = (focal ?: shown).takeIf { state?.truthy("allPeers") == true }
        sort = state?.get("sort") ?: JsonNull
    }

    /** The company on screen now. The one that took a hidden one's place stays, and a new one opens short (v1). */
    fun opened(focal: String?) {
        shown = focal
        if (focal == null) return
        picked = focal
        if (allFor != focal) allFor = null
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun RelatednessScreen(
    snapshot: Snapshot?,
    run: RelRun?,
    headPart: RelHeadPart?,
    headNote: String?,
    peers: RelPeers?,
    refresh: RefreshState,
    nowMs: Long,
    ui: RelUiState = remember { RelUiState() },
    lists: List<WatchList> = emptyList(),
    onTick: (String, String, Boolean, (Result<Boolean>) -> Unit) -> Unit = { _, _, _, _ -> },
    /** The company on screen changed: its peers are asked for. */
    onFocal: (String?) -> Unit = {},
    onAgain: () -> Unit = {},
    viewsNote: String? = null,
) {
    val c = LocalRc.current
    ReportDrawnWhen { run != null }
    val head = headPart?.takeIf { it.runId == run?.runId }?.head
    val meta = remember(run, head) { head?.meta ?: FilterMeta(indexes = run?.indexes.orEmpty(), earningsMode = "filter") }
    val now = remember(nowMs / 60_000) { Instant.ofEpochMilli(nowMs).atZone(ZoneId.systemDefault()).toLocalDate() }
    val pass = remember(ui.filters, ui.query, now) { relPass(ui.filters, ui.query, now) }
    val visible = remember(run, pass) { run?.rows.orEmpty().filter(pass) }
    val focal = relFocal(visible, ui.picked)
    LaunchedEffect(run, focal) {
        if (run != null) {
            ui.opened(focal)
            onFocal(focal)
        }
    }
    var typed by rememberSaveable { mutableStateOf("") }
    var picking by remember { mutableStateOf(false) }
    val focus = LocalFocusManager.current
    var filtersOpen by remember { mutableStateOf(false) }
    var watchFor by remember { mutableStateOf<String?>(null) }
    var aboutOpen by rememberSaveable { mutableStateOf(false) }
    val marks = { ticker: String -> relMarks(run?.byTicker?.get(ticker), head?.writer ?: run?.writer, run?.allStale == true) }
    val onList = { ticker: String -> lists.any { ticker in it.tickers } }
    val shown = peers?.takeIf { it.run === run && it.ticker == focal }

    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Spacer(Modifier.height(0.dp)) }
        item {
            Column {
                viewsNote?.let { RcBanner(it, c.amber, c.amberSoft) }
                // Without a run the notice below says it.
                snapshot?.problem?.takeIf { it != Problem.NoEnvelope }?.let { RcBanner(it.sentence, c.amber, c.amberSoft) }
                (refresh as? RefreshState.Failed)?.let { RcBanner(it.sentence, c.neg, c.negSoft) }
                head?.health?.let { RcBanner(it, c.amber, c.amberSoft) }
                headNote?.let { RcBanner(it, c.amber, c.amberSoft) }
            }
        }
        if (run == null || run.names.isEmpty()) {
            item {
                when {
                    run != null || snapshot?.problem == Problem.NoEnvelope ->
                        RcNotice("No profiles yet. The weekly Sunday run (RC-Relatedness-OffPeak) copies them from the SEC service.")
                    snapshot?.problem != null -> RcNotice("Could not load the companies.")
                    else -> RelSkeleton()
                }
            }
            return@LazyColumn
        }
        if (head != null) {
            item { RelHeadCard(head) }
            items(head.tiles.chunked(2)) { pair ->
                Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    pair.forEach { RelTileCard(it, Modifier.weight(1f).fillMaxHeight()) }
                    if (pair.size == 1) Spacer(Modifier.weight(1f))
                }
            }
        }
        item {
            val bar = remember(ui.filters, ui.query, meta, now) {
                barFilters(ui.filters.copy(q = ui.query), meta, now, chips = REL_RULES).filter { it.id != "theme" }
            }
            RelFilters(filterContext("${coWhole(visible.size)} names", bar), bar.count { it.on }, { filtersOpen = true }) {
                ui.filters = FilterState()
                ui.query = ""
            }
        }
        item {
            CoPanel {
                RcField(typed, "Search ticker or name", { typed = it }, Modifier.fillMaxWidth().onFocusChanged { picking = it.isFocused })
                if (picking || typed.isNotBlank()) RcSuggestions(remember(run, pass, typed) { relPicks(run.rows, visible, pass, typed) }, { it.name }) {
                    ui.picked = it
                    typed = ""
                    focus.clearFocus()
                }
                run.byTicker[focal]?.let { RelFocal(it, marks(it.row.ticker), onList(it.row.ticker)) { watchFor = it.row.ticker } }
                if (run.allStale) CoQuiet(relAllStale(run.names.size))
            }
        }
        if (focal == null) {
            item { RcNotice("No companies match the current filters.") }
        } else if (shown == null) {
            item { RelSkeleton() }
        } else if (shown.list == null) {
            item { RcNotice("The peers did not load.", "Try again", onAgain) }
        } else if (shown.list.isEmpty()) {
            item { RcNotice("No peers.") }
        } else {
            val rows = if (ui.allFor == focal) shown.list else shown.list.take(head?.visiblePeers ?: REL_VISIBLE)
            item {
                Column(Modifier.padding(horizontal = 4.dp)) {
                    CoQuiet("${rows.size} of ${shown.list.size} related companies. 1d to 10d: how alike the two prices moved (correlation of moves over that many days).")
                }
            }
            items(rows, key = { it.ticker }) { p ->
                RelPeerCard(p, head?.beyondH ?: 1, marks(p.ticker), onList(p.ticker)) { watchFor = p.ticker }
            }
            if (rows.size < shown.list.size) item {
                RcButton(relMoreText(shown.list.size, rows.size), { ui.allFor = focal }, Modifier.fillMaxWidth())
            }
        }
        if (head != null) item { RelAbout(head.help, aboutOpen) { aboutOpen = !aboutOpen } }
        item {
            RcFooter(
                "SEC annual reports · Relatedness job · as of ${asofText(run.asof, nowMs)}${parseAsofMs(run.asof)?.let { ", ${age(nowMs - it)}" } ?: ""} · build ${run.runId.take(8)}" +
                    (snapshot?.savedAtMs?.let { " · checked ${age(nowMs - it)}" } ?: ""),
            )
        }
    }

    if (filtersOpen && run != null) {
        val sectors = remember(run) { gicsNodes(run.rows) }
        ModalBottomSheet(onDismissRequest = { filtersOpen = false }, containerColor = c.card) {
            FilterSheet(ui.filters, { ui.filters = it }, ui.query, { ui.query = it }, meta, now, sectors, emptyMap(), visible.size, chips = REL_RULES, theme = false)
        }
    }
    watchFor?.let { ticker ->
        ModalBottomSheet(onDismissRequest = { watchFor = null }, containerColor = c.card) {
            RcWatchListSheet(ticker, lists, onTick) { watchFor = null }
        }
    }
}

@Composable
private fun RelSkeleton() =
    Column(Modifier.clip(RoundedCornerShape(10.dp)).background(LocalRc.current.card)) { RcSkeletonRows(listOf(1.6f, 1f, 1f)) }

@Composable
private fun RelHeadCard(head: RelHead) = CoPanel {
    Text("Last sync: ${head.syncText}", color = LocalRc.current.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
    CoQuiet(head.sub)
}

/** One of v1's four tiles with every line of it. */
@Composable
internal fun RelTileCard(tile: RelTile, modifier: Modifier, tone: Color = LocalRc.current.bright) {
    val c = LocalRc.current
    Column(modifier.clip(RoundedCornerShape(10.dp)).background(c.card).border(1.dp, c.border, RoundedCornerShape(10.dp)).padding(12.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
        Text(tile.label, color = c.muted, fontSize = 11.sp)
        Text(tile.value, color = tone, fontSize = 20.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
        tile.lines.forEach { CoQuiet(it) }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun RelFilters(context: String, on: Int, onFilters: () -> Unit, onClear: () -> Unit) = CoPanel {
    Text(context, color = LocalRc.current.muted, fontSize = 12.sp)
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        RcButton(if (on == 0) "Filters" else "Filters ($on)", onFilters)
        if (on > 0) RcButton("Clear", onClear)
    }
}

/** The tile, the ticker and the name on as many lines as it needs; v1's badges under them, for a model's name can be long. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun RelTitle(ticker: String, name: String?, marks: List<String>, onList: Boolean, size: Int, onWatch: () -> Unit) {
    val c = LocalRc.current
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        RcSymbolTile(ticker, onList = onList, onOpen = onWatch)
        Text(ticker, color = c.bright, fontSize = size.sp, fontWeight = FontWeight.SemiBold)
        Text(name?.takeIf { it != ticker }.orEmpty(), color = c.muted, fontSize = 12.5.sp, modifier = Modifier.weight(1f))
    }
    if (marks.isNotEmpty()) FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        marks.forEach { if (it == REL_STALE) Chip(it, c.amber, c.amberSoft) else Chip(it, c.fg, c.card2) }
    }
}

@Composable
private fun RelFocal(n: RelName, marks: List<String>, onList: Boolean, onWatch: () -> Unit) {
    CoQuiet("Most related to")
    RelTitle(n.row.ticker, n.row.name, marks, onList, 16, onWatch)
    CoQuiet(relClassLine(n))
    marks.forEach { CoQuiet(relMarkWords(it, n)) }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun RelFigures(figures: List<Pair<String, String>>) = FlowRow(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
    val c = LocalRc.current
    figures.forEach { (label, value) ->
        Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(label, color = c.muted, fontSize = 12.sp, style = Tabular)
            Text(value, color = c.fg, fontSize = 12.sp, style = Tabular)
        }
    }
}

@Composable
private fun RelPeerCard(p: RelPeer, beyondH: Int, marks: List<String>, onList: Boolean, onWatch: () -> Unit) = CoPanel {
    RelTitle(p.ticker, p.name, marks, onList, 13, onWatch)
    RelFigures(relFigures(p))
    relMoves(p, beyondH).takeIf { it.isNotEmpty() }?.let { RelFigures(it) }
    if (p.shared.isNotEmpty()) CoQuiet(p.shared.joinToString(" · "))
}

/** v1's help: closed until asked for. */
@Composable
internal fun RelAbout(help: String, open: Boolean, onOpen: () -> Unit) {
    val c = LocalRc.current
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(c.card)) {
        Row(Modifier.fillMaxWidth().heightIn(min = 36.dp).clickable(onClick = onOpen).padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            Text("${if (open) "▾" else "▸"}  What am I looking at?", color = c.fg, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
        }
        if (open) Text(help, color = c.fg, fontSize = 12.sp, modifier = Modifier.padding(12.dp, 0.dp, 12.dp, 12.dp))
    }
}
