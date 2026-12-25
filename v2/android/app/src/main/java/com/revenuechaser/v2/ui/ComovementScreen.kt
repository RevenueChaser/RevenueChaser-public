package com.revenuechaser.v2.ui

import androidx.activity.compose.ReportDrawnWhen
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
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.RefreshState
import com.revenuechaser.v2.repo.Snapshot
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId

/*
 * Co-movement on the phone (its plan, PR C): one card a group, v1's own card in the sheet a tap opens, the four settings
 * behind their own line so the groups start on the first screen. The setting flow is `CoState`; every text is
 * `Comovement.kt`.
 */

/** v1 shows this many names; the rest are under "show all N names". */
private const val FIRST_CHIPS = 18
private const val FIRST_NAMES = 6
/** And then this many a press: a catch-all group can hold thousands. */
private const val MORE_CHIPS = 200
/** The row of the names that share no move: not a group, so its id is no group's. */
private const val LOOSE = ":loose"

/** The screen's working copy: kept by the caller, so the toolbar's saved views read and set it. */
class CoUiState {
    var filters by mutableStateOf(FilterState())
    var level by mutableStateOf(0)
    var only by mutableStateOf(false)
}

/** What every part of an open group reads. */
private class CoContext(
    val head: CoHead, val filters: FilterState, val pass: ((FilterRow) -> Boolean)?, val only: Boolean,
    val themes: Map<String, ThemeMeta>, val now: LocalDate, val found: String?,
)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ComovementScreen(
    snapshot: Snapshot?,
    run: CoRun?,
    pick: CoPick,
    refresh: RefreshState,
    nowMs: Long,
    ui: CoUiState = remember { CoUiState() },
    lists: List<WatchList> = emptyList(),
    onTick: (String, String, Boolean, (Result<Boolean>) -> Unit) -> Unit = { _, _, _, _ -> },
    /** A press on a setting; null goes back to the board's own. */
    onSetting: (CoSetting?) -> Unit = {},
    viewsNote: String? = null,
) {
    val c = LocalRc.current
    ReportDrawnWhen { run != null }
    val view = remember(run, pick) { pick.shown(run) }
    val head = view?.head
    val meta = remember(run) { filterMeta(run?.view?.head?.filters) }
    val now = remember(nowMs / 60_000) { Instant.ofEpochMilli(nowMs).atZone(ZoneId.systemDefault()).toLocalDate() }
    val pass = remember(ui.filters, now) { coPass(ui.filters, now) }
    val at = ui.level.takeIf { it in head?.cuts.orEmpty().indices } ?: 0
    val cut = head?.cuts?.getOrNull(at) ?: ""
    val level = remember(view, cut, pass) { view?.let { coLevel(it, cut, pass) } }
    val counts = remember(view) { view?.groups?.groupingBy { it.cut }?.eachCount().orEmpty() }
    val busy = pick.job != null || refresh == RefreshState.Running
    var settingsOpen by rememberSaveable { mutableStateOf(false) }
    var typed by rememberSaveable { mutableStateOf("") }
    var found by rememberSaveable { mutableStateOf<String?>(null) }
    // The view it was opened on goes with the id: another clustering gives the same ids to other groups.
    var open by remember(view, cut) { mutableStateOf<String?>(null) }
    val away = askedOf(CO_BOARD, view != null) { t -> view!!.names.any { it.ticker == t }.also { if (it) { found = t; typed = t } } }
    var filtersOpen by remember { mutableStateOf(false) }
    var watchFor by remember { mutableStateOf<String?>(null) }
    var aboutOpen by rememberSaveable { mutableStateOf(false) }
    val list = rememberLazyListState()
    val scope = rememberCoroutineScope()

    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 8.dp), list, verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Spacer(Modifier.height(0.dp)) }
        item {
            Column {
                viewsNote?.let { RcBanner(it, c.amber, c.amberSoft) }
                away?.let { RcBanner(it, c.amber, c.amberSoft) }
                snapshot?.problem?.let { RcBanner(it.sentence, c.amber, c.amberSoft) }
                (refresh as? RefreshState.Failed)?.let { RcBanner(it.sentence, c.neg, c.negSoft) }
                pick.note?.let { RcBanner(it, c.neg, c.negSoft) }
                pick.unread?.let { RcBanner(it, c.neg, c.negSoft) }
                head?.health?.let { RcBanner(it, c.amber, c.amberSoft) }
                head?.alerts?.forEach { RcBanner(it, c.amber, c.amberSoft) }
                if (head != null) pick.missing?.takeIf { it.second == run?.runId }?.let { (setting, _) ->
                    CoMissing(coWords(setting, head.controls), busy, { onSetting(setting) }, { onSetting(null) })
                }
            }
        }
        if (view == null || head == null || level == null) {
            item {
                when {
                    run != null -> RcNotice("The stored run is older than this screen. Press Refresh to build it again.")
                    snapshot?.problem == Problem.NoEnvelope -> RcNotice("No clusters yet. Press Refresh to cluster the stored prices.")
                    snapshot?.problem != null -> RcNotice("Could not load the groups.")
                    else -> Column(Modifier.clip(RoundedCornerShape(10.dp)).background(c.card)) { RcSkeletonRows(listOf(1.6f, 1f, 1f)) }
                }
            }
            return@LazyColumn
        }
        item {
            CoHeadCard(head, if (pass == null) null else level.names) {
                aboutOpen = true
                // "About this data" stands before the footer, the last item.
                scope.launch { list.animateScrollToItem(list.layoutInfo.totalItemsCount - 2) }
            }
        }
        item {
            CoSettings(head, busy, settingsOpen, { settingsOpen = !settingsOpen }) { key, value ->
                onSetting(coPressed(head.setting, key, value, head.shortWindow))
            }
        }
        pick.job?.let { job -> item { CoComputing(coWords(job.setting, head.controls), job) } }
        if (view.names.isEmpty()) {
            item { RcNotice(head.emptyText) }
        } else {
            item {
                CoPanel {
                    RcSegmented(head.cuts.mapIndexed { i, key -> "$i" to "${head.cutWords.getOrElse(i) { key }} ${coWhole(counts[key] ?: 0)}" }, "$at", Modifier) {
                        ui.level = it.toInt()
                    }
                    RcField(typed, "Find a ticker or company", { typed = it; if (it.isEmpty()) found = null }, Modifier.fillMaxWidth())
                    if (typed.isNotEmpty() && typed != found) RcSuggestions(
                        remember(view, pass, typed) { coFind(view, pass, typed) }, { "${it.name} · ${coGroupOf(view, cut, it.ticker)?.label.orEmpty()}" },
                    ) { found = it; typed = it }
                    found?.let { ticker ->
                        val row = view.names.firstOrNull { it.ticker == ticker }
                        val group = coGroupOf(view, cut, ticker)
                        if (row != null && group != null) CoFound(
                            row, coFoundText(row, group, head.cutWords.getOrElse(at) { cut }), coMovesWith(view, ticker),
                            onList = lists.any { ticker in it.tickers }, onWatch = { watchFor = ticker },
                        ) { open = if (group.noShared && head.residual) LOOSE else group.id }
                    }
                }
            }
            item {
                val bar = remember(ui.filters, meta, now) { barFilters(ui.filters, meta, now, chips = CO_RULES).filter { it.id != "search" } }
                CoFilters(filterContext(coCount(level), bar), bar.count { it.on }, ui.only, { ui.only = !ui.only }, { filtersOpen = true }) { ui.filters = FilterState() }
            }
            item {
                Column(Modifier.padding(horizontal = 4.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    coOosText(head, cut)?.let { CoQuiet(it) }
                    head.oosNote?.let { CoQuiet(it) }
                    coBetaWarning(level.shown, head)?.let { RcBanner(it, c.amber, c.amberSoft) }
                }
            }
            if (level.groups == 0) item { RcNotice(CO_NO_MATCH) }
            items(level.shown, key = { it.id }) { g -> CoCard(g, head, pass, Modifier.alpha(if (busy) 0.5f else 1f)) { open = g.id } }
            if (level.loose.isNotEmpty()) item(key = LOOSE) {
                CoPanel(Modifier.alpha(if (busy) 0.5f else 1f).clickable { open = LOOSE }) {
                    Text(coLooseText(level.loose.size, head.etf), color = c.muted, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                    CoMix(remember(level) { coComposition(level.loose) })
                }
            }
        }
        item { CoAboutFold(head, aboutOpen) { aboutOpen = !aboutOpen } }
        item {
            RcFooter(
                "Daily closes · Co-movement job · as of ${asofText((if (view === run?.view) null else pick.part?.second?.asof) ?: run?.asof, nowMs)}" +
                    " · build ${run?.runId?.take(8)}" + (snapshot?.savedAtMs?.let { " · checked ${age(nowMs - it)}" } ?: ""),
            )
        }
    }

    if (view == null || head == null || level == null) return
    val context = CoContext(head, ui.filters, pass, ui.only, meta.themes, now, found)
    val group = level.shown.firstOrNull { it.id == open }
    if (group != null || (open == LOOSE && level.loose.isNotEmpty())) {
        ModalBottomSheet(onDismissRequest = { open = null }, containerColor = c.card) {
            if (group == null) CoLooseSheet(level.loose, context)
            else CoGroupSheet(group, context) { row ->
                val keys = gicsKeys(row)
                val to = minOf(2, keys.size)
                ui.filters = ui.filters.copy(gics = Choice(keys[to - 1], keys[to - 1].substringAfterLast('›'), to))
                open = null
            }
        }
    }
    if (filtersOpen) {
        val sectors = remember(view) { gicsNodes(view.names) }
        val themes = remember(meta) { themeNodes(meta.themes) }
        ModalBottomSheet(onDismissRequest = { filtersOpen = false }, containerColor = c.card) {
            FilterSheet(ui.filters, { ui.filters = it }, "", {}, meta, now, sectors, themes, level.names, chips = CO_RULES, search = false)
        }
    }
    watchFor?.let { ticker ->
        ModalBottomSheet(onDismissRequest = { watchFor = null }, containerColor = c.card) {
            RcWatchListSheet(ticker, lists, onTick) { watchFor = null }
        }
    }
}

// ── the parts of the page ──

@Composable
internal fun CoPanel(modifier: Modifier = Modifier, content: @Composable () -> Unit) {
    Column(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(LocalRc.current.card).then(modifier).padding(12.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) { content() }
}

@Composable
internal fun CoQuiet(text: String, color: Color = LocalRc.current.muted) = Text(text, color = color, fontSize = 11.5.sp, lineHeight = 15.sp)

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun CoHeadCard(head: CoHead, showing: Int?, onWhy: () -> Unit) {
    val c = LocalRc.current
    CoPanel {
        Text(head.syncText, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            head.funnelLine.forEach { f ->
                Text("${f.label} ${f.n?.let(::coWhole) ?: DASH}${f.after?.let { " · $it" } ?: ""}", color = c.muted, fontSize = 11.5.sp, style = Tabular)
            }
            showing?.let { Text("showing ${coWhole(it)}", color = c.fg, fontSize = 11.5.sp, style = Tabular) }
        }
        head.clustered?.let { RcButton("why ${coWhole(it)}?", onWhy) }
        CoQuiet(head.sub)
        if (head.limits.isNotEmpty()) CoQuiet(head.limits)
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun CoMissing(words: String, busy: Boolean, onCompute: () -> Unit, onOwn: () -> Unit) {
    val c = LocalRc.current
    Column(
        Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp).clip(RoundedCornerShape(6.dp)).background(c.amberSoft).padding(10.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Text("$words is not computed for this run; the board's own setting is shown.", color = c.fg, fontSize = 12.5.sp)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            RcButton("Compute this setting", onCompute, enabled = !busy)
            RcButton("Stay on the board's own setting", onOwn, enabled = !busy)
        }
    }
}

@Composable
private fun CoChipOf(label: String, state: String) =
    if (state == "new") Chip(label, LocalRc.current.sky, LocalRc.current.accentSoft) else StateChip(label, state)

/** The setting in one line; its four controls open under it. A press computes, so nothing here is a plain filter. */
@Composable
private fun CoSettings(head: CoHead, busy: Boolean, open: Boolean, onOpen: () -> Unit, onPick: (String, String) -> Unit) {
    val c = LocalRc.current
    CoPanel {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(coWords(head.setting, head.controls), color = c.fg, fontSize = 12.5.sp, modifier = Modifier.weight(1f))
            RcButton(if (open) "Close" else "Change", onOpen)
        }
        if (open) head.controls.filter { it.options.isNotEmpty() && it.key != "cut" }.forEach { control ->
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(control.label, color = c.muted, fontSize = 11.sp)
                RcSegmented(
                    control.options.map { it.value to it.label }, control.selected ?: "", Modifier,
                    off = control.options.filter { busy || it.disabled }.map { it.value }.toSet(),
                ) { if (it != control.selected) onPick(control.key, it) }
                if (control.key == "horizon" && head.lockReason != null) CoQuiet(head.lockReason)
            }
        }
        if (open) CoQuiet("Another setting is computed from the stored prices; the board's own stays as it is. What each one means: About this data.")
    }
}

/** What a press is doing, with the time since it: the job may stand behind another one in the queue. */
@Composable
private fun CoComputing(words: String, job: CoJob) {
    val c = LocalRc.current
    var now by remember { mutableLongStateOf(job.since) }
    LaunchedEffect(job.since) {
        while (true) {
            now = System.currentTimeMillis()
            delay(1_000L)
        }
    }
    Text(
        "$words · ${job.status} · ${((now - job.since) / 1000).coerceAtLeast(0)} s. The groups below are the last setting's.",
        color = c.fg, fontSize = 12.5.sp, style = Tabular,
        modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(6.dp)).background(c.accentSoft).padding(10.dp),
    )
}

@Composable
internal fun RcSuggestions(found: Pair<List<FilterRow>, List<String>>, about: (FilterRow) -> String, onPick: (String) -> Unit) {
    val c = LocalRc.current
    val (rows, foot) = found
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(c.card2)) {
        rows.forEach { row ->
            Row(
                Modifier.fillMaxWidth().height(36.dp).clickable { onPick(row.ticker) }.padding(horizontal = 10.dp),
                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(row.ticker, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                Text(about(row), color = c.muted, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
        foot.forEach { Text(it, color = c.muted, fontSize = 11.5.sp, modifier = Modifier.padding(horizontal = 10.dp, vertical = 8.dp)) }
    }
}

@Composable
private fun CoFound(row: FilterRow, text: String, moves: String, onList: Boolean, onWatch: () -> Unit, onOpen: () -> Unit) {
    val c = LocalRc.current
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        RcSymbolTile(row.ticker, onList = onList, onOpen = onWatch)
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(text, color = c.fg, fontSize = 12.5.sp)
            CoQuiet(moves)
            RcButton("Open its group", onOpen)
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun CoFilters(context: String, on: Int, only: Boolean, onOnly: () -> Unit, onFilters: () -> Unit, onClear: () -> Unit) {
    CoPanel {
        Text(context, color = LocalRc.current.muted, fontSize = 12.sp)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            RcButton(if (on == 0) "Filters" else "Filters ($on)", onFilters)
            RcToggle("Only matching names", only, onClick = onOnly)
            if (on > 0) RcButton("Clear", onClear)
        }
    }
}

// ── a group ──

/** r on its 0 to 1 bar; the amber tick is the noise level of a board with the market removed. */
@Composable
private fun CoTightness(g: CoGroup, residual: Boolean, width: Dp) {
    val c = LocalRc.current
    val tick = coTick(g, residual)
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(coR(g), color = c.fg, fontSize = 12.5.sp, style = Tabular)
        Canvas(Modifier.size(width, 12.dp).semantics { contentDescription = "Correlation ${coR(g)} on a 0 to 1 scale" }) {
            val h = 6.dp.toPx()
            val top = (size.height - h) / 2
            val round = CornerRadius(h / 2)
            drawRoundRect(c.card2, Offset(0f, top), Size(size.width, h), round)
            drawRoundRect(c.sky, Offset(0f, top), Size(size.width * coBar(g.mean), h), round)
            tick?.let { drawRect(c.amber, Offset(size.width * it, 0f), Size(2.dp.toPx(), size.height)) }
        }
    }
}

@Composable
private fun segmentTone(key: String?): Color {
    val c = LocalRc.current
    return when (key) { "s0" -> c.data1; "s1" -> c.data2; "none" -> c.scrollThumb; else -> c.muted }
}

@Composable
private fun CoMix(segments: List<CoSegment>) {
    Row(
        Modifier.fillMaxWidth().height(8.dp).clip(CircleShape).semantics { contentDescription = segments.joinToString(", ") { it.text } },
        horizontalArrangement = Arrangement.spacedBy(1.dp),
    ) { segments.forEach { Box(Modifier.weight(it.n.toFloat()).fillMaxHeight().background(segmentTone(it.key))) } }
}

@Composable
private fun CoMoveText(last: Double) =
    Text(coMove(last), color = if (last >= 0) LocalRc.current.pos else LocalRc.current.neg, fontSize = 12.5.sp, style = Tabular)

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun CoCard(g: CoGroup, head: CoHead, pass: ((FilterRow) -> Boolean)?, modifier: Modifier, onOpen: () -> Unit) {
    val c = LocalRc.current
    val residual = head.residual
    val chips = remember(g, pass) { coChips(g, pass, only = false) }
    val s = coStability(g.persist, head.lockReason != null)
    CoPanel(modifier.clickable(onClick = onOpen)) {
        Row(Modifier.height(IntrinsicSize.Min), verticalAlignment = Alignment.CenterVertically) {
            if (residual && g.mean != null && g.mean >= head.tightR) {
                Box(Modifier.width(3.dp).fillMaxHeight().background(c.accent))
                Spacer(Modifier.width(8.dp))
            }
            Text(g.label, color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
            Spacer(Modifier.width(8.dp))
            Text(coPlural(g.members.size, "name"), color = c.muted, fontSize = 12.sp, style = Tabular)
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(12.dp), itemVerticalAlignment = Alignment.CenterVertically) {
            CoTightness(g, residual, 84.dp)
            if (residual) CoQuiet(if (g.noise == null) "noise not evaluated" else coNoise(g, true))
            g.last?.let { last ->
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    CoQuiet("Last ${head.setting.horizon}d")
                    CoMoveText(last)
                }
            }
        }
        if (residual) FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), itemVerticalAlignment = Alignment.CenterVertically) {
            s.badge?.let { CoChipOf(it, s.state) }
            if (s.badge == null) CoQuiet(s.text.substringBefore(" — "))
            if (g.catchPct != null) CoQuiet(coCatch(g), c.amber)
        }
        if (pass != null) CoQuiet("${chips.count { !it.dim }} of ${chips.size} match filters", c.fg)
        CoMix(remember(chips) { coComposition(chips.map { it.member }) })
        val more = chips.size - FIRST_NAMES
        Text(
            chips.take(FIRST_NAMES).joinToString(" ") { it.member.row.ticker } + if (more > 0) " +$more" else "",
            color = c.muted, fontSize = 11.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
        )
    }
}

/** The sheet's content by itself, as the screenshots draw it. */
@Composable
fun CoGroupSheet(g: CoGroup, view: CoView, filters: FilterState, nowMs: Long) {
    val now = Instant.ofEpochMilli(nowMs).atZone(ZoneId.systemDefault()).toLocalDate()
    CoGroupSheet(g, CoContext(view.head, filters, coPass(filters, now), false, filterMeta(view.head.filters).themes, now, null)) {}
}

/** v1's card for one group, in v1's order. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun CoGroupSheet(g: CoGroup, at: CoContext, onIndustry: (FilterRow) -> Unit) {
    val c = LocalRc.current
    val head = at.head
    val residual = head.residual
    val segments = remember(g) { coComposition(g.members) }
    var shown by remember(g) { mutableStateOf<String?>(null) }
    CoSheet(g.label) {
        CoQuiet(coPlural(g.members.size, "name") + (at.pass?.let { p -> " · ${g.members.count { p(it.row) }} of ${g.members.size} match filters" } ?: ""))
        CoQuiet(coWhy(g.label))
        SheetTitle("Composition")
        CoMix(segments)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            segments.forEach { s -> CoSegmentButton(s, s.key == shown) { shown = if (shown == s.key) null else s.key } }
        }
        segments.firstOrNull { it.key == shown }?.let { CoSegmentNames(it, onIndustry) }
        SheetTitle("Tightness")
        CoTightness(g, residual, 160.dp)
        CoQuiet(coNoise(g, residual))
        coTightAbout(g, head)?.let { CoQuiet(it) }
        if (residual && g.catchPct != null) {
            SheetTitle("Catch-all")
            Text(coCatch(g) + CO_CATCH_TAIL, color = c.fg, fontSize = 12.5.sp)
        }
        if (residual) {
            val s = coStability(g.persist, head.lockReason != null)
            SheetTitle("Stability")
            s.badge?.let { CoChipOf(it, s.state) }
            CoQuiet(s.text)
        }
        g.last?.let { last ->
            SheetTitle("Last ${head.setting.horizon}d")
            Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                CoMoveText(last)
                Text(coMoveAgainst(head), color = c.fg, fontSize = 12.5.sp)
            }
        }
        SheetTitle("Names")
        CoNames(remember(g, at.pass, at.only) { coChips(g, at.pass, at.only) }, segments, g, at)
        coFoot(g, at.filters, residual).filter { it.isNotEmpty() }.forEach { CoQuiet(it) }
    }
}

@Composable
private fun CoLooseSheet(members: List<CoMember>, at: CoContext) = CoSheet(coLooseText(members.size, at.head.etf)) {
    CoQuiet(CO_LOOSE_NOTE)
    SheetTitle("Names")
    CoNames(remember(members) { members.map { CoChip(it, false) } }, remember(members) { coComposition(members) }, null, at)
}

@Composable
private fun CoSheet(title: String, content: @Composable () -> Unit) {
    Column(
        Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 12.dp).padding(bottom = 16.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Text(title, color = LocalRc.current.bright, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
        content()
    }
}

@Composable
private fun CoSegmentButton(s: CoSegment, open: Boolean, onClick: () -> Unit) {
    val c = LocalRc.current
    Row(
        Modifier.height(28.dp).clip(RoundedCornerShape(6.dp)).border(1.dp, if (open) c.accent else c.border, RoundedCornerShape(6.dp))
            .background(if (open) c.accentSoft else c.card).clickable(onClick = onClick).padding(horizontal = 8.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Box(Modifier.size(8.dp).clip(RoundedCornerShape(2.dp)).background(segmentTone(s.key)))
        Text(s.text, color = c.fg, fontSize = 11.5.sp, maxLines = 1)
    }
}

@Composable
private fun CoSegmentNames(s: CoSegment, onIndustry: (FilterRow) -> Unit) {
    val c = LocalRc.current
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(6.dp)).background(c.card2).padding(10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Text(s.title, color = c.fg, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
        s.industries.forEach { i ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("${i.name} · ${i.rows.size}", color = c.muted, fontSize = 12.sp, modifier = Modifier.weight(1f))
                if (s.key != "none") RcButton("Filter to this industry", { onIndustry(i.rows.first()) })
            }
            // One text, not one a name: "other" can hold thousands.
            Text(remember(i) { i.rows.joinToString("\n") { "${it.ticker} ${it.name}" } }, color = c.fg, fontSize = 12.sp)
        }
    }
}

/** The names of a group ([group] null: the last card's), in the colours of its composition. A tap says who one is. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun CoNames(chips: List<CoChip>, segments: List<CoSegment>, group: CoGroup?, at: CoContext) {
    val c = LocalRc.current
    val tone = remember(segments) { segments.flatMap { s -> s.industries.flatMap { i -> i.rows.map { it.ticker to s.key } } }.toMap() }
    var most by remember(group) { mutableIntStateOf(FIRST_CHIPS) }
    val found = chips.indexOfFirst { it.member.row.ticker == at.found }
    val shown = if (found < most) most else (found / MORE_CHIPS + 1) * MORE_CHIPS
    var about by remember(group) { mutableStateOf<String?>(null) }
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        chips.take(shown).forEach { chip ->
            val row = chip.member.row
            CoNameChip(
                row.ticker, segmentTone(tone[row.ticker]), dim = chip.dim, found = row.ticker == at.found,
                joined = group != null && coJoined(chip.member, group, at.head.residual), earnings = group != null && coMarked(row, at.filters, at.now),
            ) { about = if (about == row.ticker) null else row.ticker }
        }
    }
    if (chips.size > shown) RcButton(
        if (chips.size <= shown + MORE_CHIPS) "show all ${chips.size} ${if (group == null) "members" else "names"}"
        else "show $MORE_CHIPS more of ${coWhole(chips.size)}",
        { most = shown + MORE_CHIPS },
    )
    chips.firstOrNull { it.member.row.ticker == about }?.let { chip ->
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(6.dp)).background(c.card2).padding(10.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            coNameLines(chip.member, at.themes, at.now).forEachIndexed { i, line -> Text(line, color = if (i == 0) c.bright else c.muted, fontSize = 12.sp) }
        }
    }
}

@Composable
private fun CoNameChip(ticker: String, tone: Color, dim: Boolean, found: Boolean, joined: Boolean, earnings: Boolean, onClick: () -> Unit) {
    val c = LocalRc.current
    val edge = if (found) c.accent else if (joined) c.muted else c.border
    Row(
        Modifier.height(28.dp).alpha(if (dim) 0.5f else 1f).clip(RoundedCornerShape(6.dp)).background(c.card2).drawBehind {
            val line = (if (found) 2 else 1).dp.toPx()
            drawRoundRect(
                edge, Offset(line / 2, line / 2), Size(size.width - line, size.height - line), CornerRadius(6.dp.toPx()),
                style = Stroke(line, pathEffect = if (joined && !found) PathEffect.dashPathEffect(floatArrayOf(4.dp.toPx(), 3.dp.toPx())) else null),
            )
            drawRect(tone, size = Size(3.dp.toPx(), size.height))
        }.clickable(onClick = onClick).padding(start = 10.dp, end = 8.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        Text(ticker, color = c.fg, fontSize = 11.5.sp, maxLines = 1)
        if (earnings) Box(Modifier.size(6.dp).clip(CircleShape).background(c.amber).semantics { contentDescription = "earnings in the chosen week" })
    }
}

/** v1's help, its five blocks, and what each control means: closed until asked for. */
@Composable
private fun CoAboutFold(head: CoHead, open: Boolean, onOpen: () -> Unit) {
    val c = LocalRc.current
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(c.card)) {
        Row(Modifier.fillMaxWidth().heightIn(min = 36.dp).clickable(onClick = onOpen).padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            Text("${if (open) "▾" else "▸"}  About this data", color = c.fg, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
        }
        if (open) Column(Modifier.padding(12.dp, 0.dp, 12.dp, 12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(head.help, color = c.fg, fontSize = 12.sp)
            head.about.forEach { block ->
                SheetTitle(block.title)
                block.text?.let { Text(it, color = c.fg, fontSize = 12.sp) }
                block.funnel.forEach { f ->
                    Row {
                        Text(f.label, color = c.muted, fontSize = 12.sp, modifier = Modifier.weight(1f))
                        Text(f.n?.let(::coWhole) ?: DASH, color = c.fg, fontSize = 12.sp, style = Tabular)
                    }
                    HorizontalDivider(color = c.border)
                }
            }
            head.controls.forEach { control ->
                SheetTitle(control.label)
                Text(listOfNotNull(control.info, control.now).joinToString(" "), color = c.fg, fontSize = 12.sp)
            }
            SheetTitle("Out-of-sample test")
            Text(head.oosInfo, color = c.fg, fontSize = 12.sp)
        }
    }
}
