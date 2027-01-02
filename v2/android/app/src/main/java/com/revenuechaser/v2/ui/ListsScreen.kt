package com.revenuechaser.v2.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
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
import androidx.compose.foundation.lazy.rememberLazyListState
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
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.Snapshot
import kotlinx.serialization.json.JsonObject

/*
 * "On several boards" and "Volatility" on the phone: the web's `v2/web/src/lists/ListScreen.tsx` with a card for each company. One
 * screen draws both, because the server says every column, pick and word. Every rule is `Lists.kt`.
 */

/** A screen's working copy: kept by the caller, so the toolbar's saved views read and set it. */
class ListUiState {
    var place by mutableStateOf(ListPlace())
    /** Null is the list's own order. */
    var sort by mutableStateOf<Sort?>(null)
    /** Rows in the list, for the toolbar. */
    var count by mutableStateOf<Int?>(null)
    /** What this app does not know of the web's view on screen. */
    private var other = JsonObject(emptyMap())

    fun capture() = listView(place, sort, other)

    /** A saved view; null is RESET. */
    fun show(state: JsonObject?) {
        place = listPlace(state)
        sort = applyScreenerView(state).sort
        other = JsonObject(state.orEmpty() - LIST_VIEW_KEYS)
    }
}

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun ListScreen(
    snapshot: Snapshot?,
    d: ListAnswer?,
    nowMs: Long,
    ui: ListUiState = remember { ListUiState() },
    /** Null until they are read. */
    lists: List<WatchList>? = emptyList(),
    onTick: (String, String, Boolean, (Result<Boolean>) -> Unit) -> Unit = { _, _, _, _ -> },
    viewsNote: String? = null,
) {
    val c = LocalRc.current
    val rows = remember(d, ui.place, ui.sort, lists) { d?.let { listRows(it, ui.place, lists.orEmpty(), ui.sort) }.orEmpty() }
    LaunchedEffect(d, rows) { ui.count = d?.let { rows.size } }
    var sorting by remember { mutableStateOf(false) }
    var watchFor by remember { mutableStateOf<String?>(null) }
    var aboutOpen by rememberSaveable { mutableStateOf(false) }
    val company = LocalCompany.current.open
    val at = rememberLazyListState()
    // Another choice starts the list at its top.
    var shown by remember { mutableStateOf(ui.place.tab to ui.place.page) }
    LaunchedEffect(ui.place.tab, ui.place.page) {
        val now = ui.place.tab to ui.place.page
        if (shown != now) at.scrollToItem(0)
        shown = now
    }
    LazyColumn(state = at, modifier = Modifier.fillMaxSize().padding(horizontal = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Spacer(Modifier.height(0.dp)) }
        item {
            Column {
                viewsNote?.let { RcBanner(it, c.amber, c.amberSoft) }
                if (d != null) snapshot?.problem?.let { RcBanner(it.sentence, c.amber, c.amberSoft) }
            }
        }
        if (d == null) item {
            if (snapshot?.problem != null) RcNotice("The list did not load (${snapshot.said?.removeSuffix(".") ?: snapshot.detail ?: snapshot.problem.sentence}). Press Refresh to try again.")
            else CoPanel { RcSkeletonRows(listOf(1.6f, 1f, 1f)) }
        } else {
            item {
                CoPanel {
                    d.strip.forEach { Count(it) }
                    if (d.message == null) {
                        d.picks.filter { it.options.isNotEmpty() }.forEach { p ->
                            RcSegmented(p.options.map { it.key to it.label }, listOption(p, ui.place).key, Modifier) { ui.place = ui.place.with(p.key, it) }
                        }
                        RcField(ui.place.query, "Search a ticker or a name", { ui.place = ui.place.copy(query = it.take(LIST_QUERY_MAX)) }, Modifier.fillMaxWidth())
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            F13Menu(
                                listOf(Triple("", "All companies", true), Triple(LIST_ANY, "On any of my lists", true)) + lists.orEmpty().map { Triple(it.id, "${it.name} · ${it.tickers.size}", true) },
                                ui.place.list ?: "",
                            ) { ui.place = ui.place.copy(list = it.ifEmpty { null }) }
                            RcButton(sortLabel(d.columns, listSort(d, ui.sort)), { sorting = true })
                        }
                        CoQuiet(d.caution)
                    }
                }
            }
            if (d.message != null) item { RcNotice(d.message) }
            else if (rows.isEmpty()) item { RcNotice(if (ui.place.list != null && lists == null) "Reading your lists…" else "No company fits these choices.") }
            items(rows, key = { it.t }) { r ->
                ListRowCard(r, remember(d, r) { listCard(d, r) }, r.number(d.scale ?: ""), lists.orEmpty().any { r.t in it.tickers }, { watchFor = r.t }, company?.let { open -> { open(r.t) } })
            }
            item { RelAbout(d.help, aboutOpen) { aboutOpen = !aboutOpen } }
            item { RcFooter("${d.source}${d.asof?.let { " · ${asofText(it, nowMs)}" } ?: ""} · live read${snapshot?.savedAtMs?.let { " · checked ${age(nowMs - it)}" } ?: ""}") }
        }
    }
    if (sorting && d != null) ModalBottomSheet(onDismissRequest = { sorting = false }, containerColor = c.card) {
        SortSheet(d.columns, sortFor(ui.sort, d.columns)) { ui.sort = it }
    }
    watchFor?.let { ticker ->
        ModalBottomSheet(onDismissRequest = { watchFor = null }, containerColor = c.card) {
            RcWatchListSheet(ticker, lists.orEmpty(), onTick) { watchFor = null }
        }
    }
}

/** What a board or a count gave: its name and figure, then the day or the reason, amber where it is old or missing. */
@Composable
private fun Count(s: ListCount) {
    val c = LocalRc.current
    Row(Modifier.fillMaxWidth().semantics(mergeDescendants = true) {}, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(s.label, color = c.fg, fontSize = 12.sp, lineHeight = 15.sp)
        Text(s.value, color = c.bright, fontSize = 12.sp, lineHeight = 15.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
        Box(Modifier.weight(1f)) { s.note?.let { CoQuiet(it, if (s.warn) c.amber else c.muted) } }
    }
}

/** A company: who it is and the figure the list is ranked by, then each board's reason or the other figures. A press opens its page. */
@Composable
private fun ListRowCard(r: ListRow, card: ListCard, scale: Double?, onList: Boolean, onWatch: () -> Unit, onOpen: (() -> Unit)?) {
    val c = LocalRc.current
    CoPanel(if (onOpen == null) Modifier else Modifier.clickable(onClickLabel = "Open the page of ${r.t}", onClick = onOpen)) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            RcSymbolTile(r.t, etf = r.etf, onList = onList, onOpen = onWatch)
            Column(Modifier.weight(1f)) {
                Text(r.t, color = c.bright, fontSize = 14.sp, lineHeight = 18.sp, fontWeight = FontWeight.SemiBold)
                r.name?.let { Text(it, color = c.muted, fontSize = 11.5.sp, lineHeight = 15.sp, maxLines = 1, overflow = TextOverflow.Ellipsis) }
            }
            Column(horizontalAlignment = Alignment.End) {
                CoQuiet(card.lead.label)
                Text(card.lead.text, color = if (card.lead.text == DASH) c.muted else c.bright, fontSize = 16.sp, lineHeight = 20.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
            }
        }
        scale?.let { v ->
            Box(
                Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(3.dp)).background(c.card2)
                    .semantics { contentDescription = "${card.lead.label} ${card.lead.text} on a scale of 0 to 100" },
            ) { Box(Modifier.fillMaxWidth((v / 100).coerceIn(0.0, 1.0).toFloat()).fillMaxHeight().background(c.accent)) }
        }
        card.reasons.forEach { f ->
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(f.label, color = c.muted, fontSize = 12.sp, lineHeight = 16.sp, modifier = Modifier.width(124.dp))
                Text(f.text, color = c.fg, fontSize = 12.5.sp, lineHeight = 16.sp, modifier = Modifier.weight(1f))
            }
        }
        val n = if (card.figures.size == 2) 2 else 3
        card.figures.chunked(n).forEach { line -> F13Columns(n, line) { f -> F13Figure(f.label, f.text, "zero", f.under?.let { it to "zero" }) } }
    }
}
