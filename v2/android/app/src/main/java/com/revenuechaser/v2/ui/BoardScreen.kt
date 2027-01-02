package com.revenuechaser.v2.ui

import android.content.Intent
import android.net.Uri
import androidx.activity.compose.ReportDrawnWhen
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.BuildConfig
import com.revenuechaser.v2.repo.Snapshot
import com.revenuechaser.v2.repo.slidersFrom
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.coroutines.delay
import java.time.Instant
import java.time.ZoneId

val json = Json { ignoreUnknownKeys = true }

/** The Screeners group. */
val SCREENERS = listOf(
    "module_asymmetric_growth" to "Asymmetric Growth",
    "module_swing_potential" to "Swing Potential",
    "module_fundamentals" to "Fundamentals",
    "module_lifecycle" to "Lifecycle",
)

/** Boards this app draws itself; any other shows "open on the web" (plan section 5, "Layout"). */
val NATIVE_BOARDS = SCREEN_KITS.keys

// W18 and W16: v1's sentences, as the web's `screener/fund.ts`.
const val NO_LAYOUT_TEXT = "This board has no layout yet."
const val NO_MATCH_TEXT = "No names matched the rules."
const val NO_TURN_TEXT = "No turnaround list yet: run a Fetch."
const val TURN_NOTE =
    "Fiscal year FY0 against FY-1, market cap $300M-$5B. Selected: at least 2 of the 3 signals, no one-off flag, " +
        "FY0 EBIT margin at or above -30%. Pool: enough signals, but flagged or under the floor. Momentum is not read."
// #61, the Long-term tab: the web's `LT_NOTE` and `NO_LT_TEXT`.
const val NO_LT_TEXT = "No long-term list yet: run a Fetch."
const val LT_NOTE =
    "Untested: no test has shown that this score says anything about returns. Score: the mean of three parts, each 0 to 100 " +
        "against all scanned names. Fundamentals: Rule of 40, ROIC, gross margin, leverage. Momentum: 6-month strength against SPY, " +
        "distance to the 52-week high. LEAPS: far calls opened minus far puts opened, by company size; who opened them is not known. " +
        "No LEAPS reading counts 50 and the score says 2/3. No banks or real estate."
fun poolButton(shown: Boolean, n: Int) = "${if (shown) "Hide" else "Show"} the pool ($n)"

/** The generic screener (Fundamentals plan step 7; what a board brings itself is its [ScreenKit]): the layout's
 * tables as one segmented control (W5) and row cards (P3); a tap opens the detail sheet (W14, W15). [detail] is the open row's detail part, asked for by [onOpenRow].
 * F11: the filter bar and sheet narrow the Quality-growth tab only, as v1 (W6); the sort sheet orders either tab
 * (W20); the SCAN panel with problems first (W2, W3) and the "About these figures" fold (W4) follow the rows. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun BoardScreen(
    board: String,
    snapshot: Snapshot?,
    parsed: ScreenerBoard?,
    head: JsonObject?,
    detail: JsonObject?,
    nowMs: Long,
    refreshing: Boolean,
    onRefresh: () -> Unit,
    onOpenRow: (ScreenTab, ScreenRow) -> Unit = { _, _ -> },
    ui: ScreenerUiState? = null,
    lists: List<WatchList> = emptyList(),
    onTick: (String, String, Boolean, (Result<Boolean>) -> Unit) -> Unit = { _, _, _, _ -> },
    onLoadScanSettings: (((Result<Pair<Int, String>>) -> Unit) -> Unit)? = null,
    onScanPress: (String, String, (Result<Pair<Int, String>>) -> Unit) -> Unit = { _, _, _ -> },
    viewsNote: String? = null,
    /** Fundamentals' scanned names ([FUND_MATRIX]) of the run on screen, whether their read has answered, and the ask for them. */
    matrix: FundMatrix? = null,
    matrixAnswered: Boolean = false,
    onWantMatrix: () -> Unit = {},
) {
    val c = LocalRc.current
    val context = LocalContext.current
    ReportDrawnWhen { parsed != null }   // A9: time to full display is the board drawn from disk
    Column(Modifier.fillMaxSize()) {
        val kit = SCREEN_KITS[board]
        if (kit == null) {
            RcNotice(
                "${SCREENERS.firstOrNull { it.first == board }?.second ?: board} is not drawn in the app yet.",
                "Open on the web",
            ) { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(BuildConfig.DOOR_BASE + "?view=board&board=" + board))) }
            return@Column
        }
        snapshot?.problem?.let { p ->
            if (snapshot.body != null) RcBanner(p.sentence, c.amber, c.amberSoft) else RcNotice(p.sentence + " (${snapshot.detail})")
        }
        // Nothing stored and nothing read: the notice is the screen, never a loading card under it.
        if (snapshot?.problem != null && snapshot.body == null) return@Column
        if (snapshot?.body != null && parsed == null) {
            RcNotice("This board's envelope is a version the app does not read.", "Open on the web") {
                context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(BuildConfig.DOOR_BASE + "?view=board&board=" + board)))
            }
            return@Column
        }
        if (parsed != null && parsed.tabs.isEmpty()) {
            RcNotice(NO_LAYOUT_TEXT)
            return@Column
        }
        val state = ui ?: remember { ScreenerUiState(kit.rules.start()) }
        var showPool by rememberSaveable { mutableStateOf(false) }
        var open by rememberSaveable { mutableStateOf<String?>(null) }
        var sheet by rememberSaveable { mutableStateOf<String?>(null) }   // "filters" or "sort"
        var watchFor by remember { mutableStateOf<String?>(null) }
        val filters = state.filters
        val query = state.query
        val sort = state.sort
        // v1: typing waits for a 150 ms pause before the rows are filtered again (`renderSoon`).
        LaunchedEffect(query) { delay(150); if (state.filters.q != query) state.filters = state.filters.copy(q = query) }
        val tab = parsed?.tabs?.firstOrNull { it.id == state.tabId } ?: parsed?.tabs?.firstOrNull()
        if (parsed != null && parsed.tabs.size > 1) {
            RcSegmented(parsed.tabs.map { it.id to tabLabel(it) }, tab!!.id) { id ->
                state.tabId = id
                open = null
                state.sort = sortFor(state.sort, parsed.tabs.first { it.id == id }.columns)   // a column the tab lacks sorts nothing
            }
        }
        val away = askedOf(board, parsed != null) { ticker ->
            fun at(t: ScreenTab) = (t.rows + t.pool).firstOrNull { it.ticker == ticker }
            val holds = parsed!!.tabs.firstOrNull { at(it) != null }
            if (holds != null) {
                state.tabId = holds.id
                state.sort = sortFor(state.sort, holds.columns)
                open = at(holds)!!.id
            }
            holds != null
        }
        away?.let { RcBanner(it, c.amber, c.amberSoft) }
        val onListSet = remember(lists) { lists.flatMap { it.tickers }.toSet() }
        val side = kit.sideLists[tab?.rowsFrom]
        val meta = remember(head) { filterMeta(head) }
        val now = remember(meta, nowMs) { meta.now ?: Instant.ofEpochMilli(nowMs).atZone(ZoneId.systemDefault()).toLocalDate() }
        val tuned = remember(tab, head, state.thresholds, matrix) { kit.tuning?.takeIf { side == null }?.count?.invoke(tab?.rows.orEmpty(), head, state.thresholds, matrix) }
        val all = tuned?.rows ?: tab?.rows.orEmpty()
        val facts = remember(tab) { tab?.rows.orEmpty().associate { it.id to factOf(it.payload, kit) } }
        // v1 filters only the main list; the Turnaround tab (no gates, index or theme) shows every row, as v1 does.
        val filtered = filtersApply(parsed, tab, kit.filterEveryTab)
        val mode = if (meta.earningsMode == "mark") "mark" else "filter"
        // Remembered: a keystroke in the search box recomposes before its 150 ms pause, and must not filter and sort again.
        val outdated = kit.outdated(head)
        val shown = remember(tab, tuned, filtered, facts, filters, now, mode, outdated) {
            // An old payload draws no rule filter, so none may hide a row (v1).
            val on = if (outdated == null) filters else filters.copy(rules = emptySet())
            if (tab == null) null
            else all.filter { r -> tuned?.shows?.invoke(r) != false && (!filtered || facts[r.id]?.let { passAll(it, on, now, mode) } ?: true) }
        }
        val rows = remember(tab, shown, showPool, sort) {
            if (tab == null || shown == null) null else sortRows(if (showPool) shown + tab.pool else shown, sort, kit)
        }
        val sectors = remember(facts) { gicsNodes(facts.values.toList()) }
        val themes = remember(meta) { themeNodes(meta.themes) }
        val bar = barFilters(filters, meta, now, rules = outdated == null, chips = kit.rules)
        val noData = kit.noData(head)
        PullToRefreshBox(isRefreshing = refreshing, onRefresh = onRefresh, modifier = Modifier.weight(1f)) {
            LazyColumn(Modifier.fillMaxSize().padding(horizontal = 8.dp)) {
                if (viewsNote != null) item { RcNotice(viewsNote) }
                if (outdated != null) item { RcBanner(outdated, c.amber, c.amberSoft) }
                kit.warning(head)?.let { item { RcBanner(it, c.amber, c.amberSoft) } }
                if (side != null) item { Text(side.note, color = c.muted, fontSize = 11.sp, modifier = Modifier.padding(4.dp, 0.dp, 4.dp, 8.dp)) }
                if (kit.tuning != null && tuned != null && shown != null && noData == null) item {
                    kit.tuning.controls(TuningAt(head, state.thresholds, all, shown.size, tuned, matrixAnswered, onWantMatrix) { state.thresholds = it })
                }
                if (tab != null && shown != null && tab.rows.isNotEmpty()) item {
                    FilterBarCard(
                        context = if (filtered) filterContext(scopeSentence(tab.rows.size, head?.num("universe_total")?.toInt()), bar) else null,
                        filtersOn = if (filtered) bar.count { it.on } else 0,
                        sortLabel = sortLabel(tab.columns, sort),
                        shown = shown.size,
                        onFilters = if (filtered) ({ sheet = "filters" }) else null,
                        onSort = { sheet = "sort" },
                        onClear = { state.filters = kit.rules.start(); state.query = "" },
                    )
                }
                item {
                    Column(Modifier.clip(RoundedCornerShape(topStart = 10.dp, topEnd = 10.dp)).background(c.card)) {
                        RcPanelHeader(parsed?.title ?: kit.name, tab?.title ?: "loading", tab?.rows?.size)
                        HorizontalDivider(color = c.border)
                    }
                }
                if (tab == null || rows == null || shown == null) {
                    item { Column(Modifier.background(c.card)) { RcSkeletonRows(listOf(1.6f, 1f, 1f)) } }
                } else if (noData != null) {
                    item { CardText(noData) }
                } else if (side != null && tab.rows.isEmpty() && tab.pool.isEmpty()) {
                    item { CardText(side.empty) }
                } else if (side == null && tab.rows.isEmpty()) {
                    item { CardText(kit.noMatch) }
                } else if (side == null && shown.isEmpty()) {
                    item { CardText(kit.noFilterMatch) }
                } else {
                    val shares = faceShares(rows)
                    items(rows, key = { it.id + it.muted }) { r ->
                        RcRowCard(
                            r,
                            onList = r.ticker != null && r.ticker in onListSet,
                            onWatch = r.ticker?.let { t -> { watchFor = t } },
                            shares = shares,
                        ) { open = r.id }
                    }
                }
                item {
                    Column(Modifier.clip(RoundedCornerShape(bottomStart = 10.dp, bottomEnd = 10.dp)).background(c.card)) {
                        if (tab != null && tab.pool.isNotEmpty()) {
                            RcButton(poolButton(showPool, tab.pool.size), { showPool = !showPool }, Modifier.padding(12.dp, 8.dp, 12.dp, 0.dp))
                        }
                        // #61: the Long-term footer also names the companies left out; at 1.15 the others lost their build at two lines.
                        RcFooter(footer(kit, parsed, tab, shown?.size, head, snapshot, nowMs), 6)
                    }
                    Spacer(Modifier.height(8.dp))
                }
                // At phone width the SCAN panel follows the table, so rows start on the first screen (web F9).
                if (parsed != null) {
                    item {
                        val scanStart = remember(head) { slidersFrom(head?.obj("thresholds")) }
                        ScanPanel(head, kit, tuned?.tiles ?: kit.tiles(head), settings = if (onLoadScanSettings != null) {{
                            ScanSettingsPanel(
                                at = state.thresholds ?: scanStart,
                                scan = scanStart,
                                overrides = head?.obj("setting_overrides")?.let { ran -> ran.keys.mapNotNull { k -> ran.num(k)?.let { k to it } }.toMap() },
                                onLoad = onLoadScanSettings,
                                onPress = onScanPress,
                            )
                        }} else null)
                    }
                    item { AboutFold(head, kit) }
                }
            }
        }
        if (sheet != null && tab != null) {
            ModalBottomSheet(onDismissRequest = { sheet = null }, containerColor = c.card) {
                if (sheet == "sort") SortSheet(tab.columns, sort) { state.sort = it }
                else FilterSheet(
                    filters, { state.filters = it }, query, { state.query = it }, meta, now,
                    sectors, themes, shown?.size ?: 0, rules = outdated == null, chips = kit.rules,
                )
            }
        }
        val row = tab?.let { t -> (all + t.pool).firstOrNull { it.id == open } }
        if (tab != null && row != null && !LocalCompany.current.up) {
            // Per run too: after a REFRESH the open row may stand in another part.
            LaunchedEffect(row.id, parsed?.runId) { onOpenRow(tab, row) }
            ModalBottomSheet(onDismissRequest = { open = null }, containerColor = c.card) {
                RcDetailSheet(
                    row, detail?.obj("tickers")?.obj(row.id), nowMs,
                    onList = row.ticker != null && row.ticker in onListSet,
                    onWatch = row.ticker?.let { t -> { watchFor = t } },
                    kit = kit,
                    head = head,
                )
            }
        }
        if (watchFor != null) {
            ModalBottomSheet(onDismissRequest = { watchFor = null }, containerColor = c.card) {
                RcWatchListSheet(
                    ticker = watchFor!!,
                    lists = lists,
                    onTick = onTick,
                    onClose = { watchFor = null },
                )
            }
        }
    }
}

private fun footer(kit: ScreenKit, parsed: ScreenerBoard?, tab: ScreenTab?, shown: Int?, head: JsonObject?, s: Snapshot?, nowMs: Long): String {
    if (parsed == null || tab == null) return "${kit.name} · loading"
    val checked = s?.savedAtMs?.let { " · checked ${age(nowMs - it)}" } ?: ""
    return kit.footer(tab.rowsFrom, shown ?: tab.rows.size, tab.rows.size, head, parsed.asof, nowMs, parsed.runId) + checked
}

@Composable
private fun CardText(text: String) {
    val c = LocalRc.current
    Text(text, color = c.fg, fontSize = 14.sp, modifier = Modifier.fillMaxWidth().background(c.card).padding(12.dp))
}

/** The phone's unit of a table row (contract §9 `RcRowCard`, P3): line 1 tile · ticker · name, line 2 three figures,
 * each a 36 dp row. */
@Composable
fun RcRowCard(
    r: ScreenRow,
    onList: Boolean = false,
    onWatch: (() -> Unit)? = null,
    /** Each face figure's share of line 2, see [faceShares]. */
    shares: List<Float> = faceShares(listOf(r)),
    onClick: () -> Unit,
) {
    val c = LocalRc.current
    Column(Modifier.background(c.card).clickable(onClick = onClick).alpha(if (r.muted) 0.55f else 1f)) {
        Row(Modifier.fillMaxWidth().height(36.dp).padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            RcSymbolTile(r.ticker ?: "?", etf = r.etf, onList = onList, onOpen = onWatch)
            Spacer(Modifier.width(8.dp))
            Text(r.ticker ?: r.id, color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
            Spacer(Modifier.width(8.dp))
            Text(r.name ?: "", color = c.muted, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            if (r.commodity) Chip(COMMODITY, c.amber, c.amberSoft)
            r.gates.forEach { g ->
                Spacer(Modifier.width(4.dp))
                StateChip(g.label, g.state)
            }
        }
        // Where the figures and their labels do not fit side by side, each label stands over its figure, on every card of the list.
        // 40 dp are the page's and the card's own edges.
        val over = shares.sum() * LocalDensity.current.fontScale > LocalConfiguration.current.screenWidthDp - 40
        Row(
            if (over) Modifier.fillMaxWidth().padding(horizontal = 12.dp).padding(bottom = 6.dp) else Modifier.fillMaxWidth().height(36.dp).padding(horizontal = 12.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            r.face.forEachIndexed { i, l ->
                val place = if (i == 0) Place.Left else if (i == r.face.lastIndex) Place.Right else Place.Middle
                if (over) Column(Modifier.weight(shares[i]), horizontalAlignment = if (place == Place.Right) Alignment.End else Alignment.Start) {
                    Text(l.label, color = c.muted, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(l.value.ifEmpty { DASH } + if (l.key == "score" && l.partial && l.detail != null) " ${l.detail}" else "", color = tone(l), fontSize = 13.sp, style = Tabular, maxLines = 1)
                } else Cell(shares[i], place) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        // A line too short for both cuts the label, never the figure.
                        Text(l.label, color = c.muted, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, fill = false))
                        Spacer(Modifier.width(4.dp))
                        Text(l.value.ifEmpty { DASH }, color = tone(l), fontSize = 13.sp, style = Tabular, maxLines = 1)
                        // #61: a marked figure says why ("2/3"), so the colour does not say it alone.
                        if (l.key == "score" && l.partial && l.detail != null) {
                            Spacer(Modifier.width(4.dp))
                            Text(l.detail, color = c.muted, fontSize = 11.sp, maxLines = 1)
                        }
                    }
                }
            }
        }
        HorizontalDivider(color = c.border)
    }
}

/** A printed change's colour by its sign; null for none and for a zero (web `signTone`). */
@Composable
private fun moveTone(text: String): Color? = when {
    text.startsWith("-") -> LocalRc.current.neg
    text.startsWith("+") && text.any { it in '1'..'9' } -> LocalRc.current.pos
    else -> null
}

/** `+3.1% | -4.6%`, each change in its own colour (Swing plan S5). */
@Composable
private fun toned(moves: String): AnnotatedString = buildAnnotatedString {
    moves.split(" | ").forEachIndexed { i, text ->
        if (i > 0) append(" | ")
        withStyle(SpanStyle(color = moveTone(text) ?: LocalRc.current.muted)) { append(text) }
    }
}

/** The figures the web prints red below zero: Turnaround's FY0 EBIT margin (W16) and Lifecycle's net income. */
private val RED_BELOW_ZERO = setOf("ebit_margin_fy0", "net_income")

/** [RED_BELOW_ZERO]; W17's amber where a figure is partial. */
@Composable
private fun tone(l: Line): Color {
    val c = LocalRc.current
    return when {
        l.partial -> c.amber
        l.key in RED_BELOW_ZERO && l.value.startsWith("-") -> c.neg
        l.key == "change_1m" -> moveTone(l.value) ?: c.fg
        else -> c.fg
    }
}

/** The detail sheet's content (contract `RcDetailSheet`): the row's figures, then the board's own sections in
 * one order; an empty section shows "—" (W14). */
@Composable
fun RcDetailSheet(
    r: ScreenRow,
    detail: JsonObject?,
    nowMs: Long,
    onList: Boolean = false,
    onWatch: (() -> Unit)? = null,
    kit: ScreenKit = FUND_KIT,
    head: JsonObject? = null,
) {
    val c = LocalRc.current
    Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 12.dp).padding(bottom = 16.dp)) {
        Row(Modifier.height(36.dp), verticalAlignment = Alignment.CenterVertically) {
            RcSymbolTile(r.ticker ?: "?", etf = r.etf, onList = onList, onOpen = onWatch)
            Spacer(Modifier.width(8.dp))
            Text(r.ticker ?: r.id, color = c.bright, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.width(8.dp))
            Text(r.name ?: "", color = c.muted, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        r.lines.forEach { l ->
            Row(Modifier.fillMaxWidth().heightIn(min = 36.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(l.label + if (l.partial) " *" else "", color = c.muted, fontSize = 12.sp, modifier = Modifier.weight(1f))
                Column(horizontalAlignment = Alignment.End) {
                    Text(l.value.ifEmpty { DASH }, color = tone(l), fontSize = 13.sp, style = Tabular)
                    if (l.key == "sector" && r.commodity) Chip(COMMODITY, c.amber, c.amberSoft)
                    l.detail?.let { Text(if (kit.tonedMoves && l.key == "price") toned(it) else AnnotatedString(it), color = c.muted, fontSize = 11.sp, style = Tabular) }
                }
            }
            HorizontalDivider(color = c.border)
        }
        kit.sections(r, detail, head, nowMs)
    }
}

/** Fundamentals' five sections of the sheet (W14, W15). */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun FundSections(r: ScreenRow, countries: JsonObject?, nowMs: Long) {
    val c = LocalRc.current
    // #61: a ranked row carries no gates, period or audit, so the Long-term tab has its own one section, as the web.
    if ("rank" in r.payload) {
        mergerDay(r.payload, nowMs)?.let {
            SheetTitle("Merger")
            SheetLine("Filed merger papers with the SEC on $it: the price may follow the offer.")
        }
        SheetTitle("LEAPS")
        SheetLine(leapsLine(r.payload))
        return
    }
    val rail = remember(r, countries) { railFor(r.payload, countries, nowMs) }
    // A Turnaround row carries no gates, period or audit at all: a line of "—" sections says nothing there.
    val empty = if ("gates" in r.payload) emptySet() else setOfNotNull(
        "Gates", "Period and statements".takeIf { rail.period.isEmpty() }, "Countries".takeIf { rail.countries == null },
        "Events and audit".takeIf { rail.event == null && rail.audit.isEmpty() }, "Badges".takeIf { rail.badges.isEmpty() },
    )
    (RAIL_SECTIONS - empty).forEach { title ->
        SheetTitle(title)
        when (title) {
            "Gates" -> if (rail.gates.isEmpty()) SheetLine(DASH) else rail.gates.forEach { GateBlock(it) }
            "Period and statements" -> if (rail.period.isEmpty()) SheetLine(DASH) else rail.period.forEach { SheetLine(it) }
            "Countries" -> rail.countries?.let { Countries(it) } ?: SheetLine(DASH)
            "Events and audit" -> if (rail.event == null && rail.audit.isEmpty()) SheetLine(DASH) else {
                rail.event?.let { SheetLine(it) }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) { rail.audit.forEach { Chip(it, c.amber, c.amberSoft) } }
                rail.events.forEach { SheetLine(it) }
            }
            else -> if (rail.badges.isEmpty()) SheetLine(DASH) else FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                rail.badges.forEach { b -> if (b == "Distorted" || b == "Old year") Chip(b, c.amber, c.amberSoft) else Chip(b, c.fg, c.card2) }
            }
        }
    }
}

@Composable
internal fun SheetLine(text: String) {
    // "≥" stays with its figure, not alone at the end of a line.
    Text(text.replace(Regex("([≥≤]) "), "$1\u00A0"), color = LocalRc.current.fg, fontSize = 12.5.sp, modifier = Modifier.fillMaxWidth().heightIn(min = 36.dp).padding(vertical = 8.dp))
}

@Composable
internal fun Chip(label: String, fg: Color, bg: Color) {
    Box(Modifier.padding(vertical = 4.dp).clip(RoundedCornerShape(999.dp)).background(bg).padding(horizontal = 8.dp, vertical = 3.dp)) {
        Text(label, color = fg, fontSize = 11.sp, maxLines = 1)
    }
}

/** A chip in the tone of a `pass`, `fail`, `off` (neutral) or unknown. */
@Composable
internal fun StateChip(label: String, state: String) {
    val c = LocalRc.current
    when (state) {
        "pass" -> Chip(label, c.pos, c.posSoft)
        "fail" -> Chip(label, c.neg, c.negSoft)
        "off" -> Chip(label, c.fg, c.card2)
        else -> Chip(label, c.amber, c.amberSoft)
    }
}

/** One gate (W15): the window verdict, the score and the period, then three rule lines and "Show all rules" (D5 = B). */
@Composable
internal fun GateBlock(g: GateView) {
    val c = LocalRc.current
    var all by remember(g) { mutableStateOf(false) }
    Row(Modifier.heightIn(min = 36.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(g.name, color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.width(8.dp))
        when (g.verdict) {
            "PASS" -> Chip(codeWord(g.verdict), c.pos, c.posSoft)
            "FAIL" -> Chip(codeWord(g.verdict), c.neg, c.negSoft)
            else -> Chip(codeWord(g.verdict), c.amber, c.amberSoft)
        }
        Spacer(Modifier.width(8.dp))
        Text(g.head, color = c.muted, fontSize = 12.sp, style = Tabular, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
    (if (all) g.rules else g.rules.take(RULE_LINES)).forEach { SheetLine(it) }
    if (!all && g.rules.size > RULE_LINES) RcButton(SHOW_ALL_RULES, { all = true }, Modifier.padding(bottom = 6.dp))
}

/** Countries (W12, W14): each row's own currency symbol, v1's mark, the sub-line and the note. */
@Composable
private fun Countries(v: CountriesView) {
    val c = LocalRc.current
    Text(v.sub, color = c.muted, fontSize = 11.sp, modifier = Modifier.padding(bottom = 4.dp))
    Row(Modifier.fillMaxWidth().height(28.dp), verticalAlignment = Alignment.CenterVertically) {
        listOf("Area", "Annual report", "Compustat", "Difference").forEachIndexed { i, h ->
            Cell(1f, if (i == 0) Place.Left else if (i == 3) Place.Right else Place.Middle) { Text(h, color = c.muted, fontSize = 11.sp) }
        }
    }
    v.rows.forEach { r ->
        Row(Modifier.fillMaxWidth().height(36.dp), verticalAlignment = Alignment.CenterVertically) {
            Cell(1f, Place.Left) { Text(r.label, color = c.fg, fontSize = 12.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis) }
            Cell(1f, Place.Middle) { Text(r.report, color = c.fg, fontSize = 12.5.sp, style = Tabular) }
            Cell(1f, Place.Middle) { Text(r.compustat, color = c.fg, fontSize = 12.5.sp, style = Tabular) }
            Cell(1f, Place.Right) {
                val tone = when (r.kind) { "agree" -> c.pos; "far" -> c.neg; "near" -> c.amber; else -> c.muted }
                Text(r.diff + if (r.weak) " weak" else "", color = tone, fontSize = 12.5.sp, style = Tabular)
            }
        }
        HorizontalDivider(color = c.border)
    }
    Text(COUNTRIES_NOTE, color = c.muted, fontSize = 11.sp, modifier = Modifier.padding(top = 4.dp))
}

/**
 * The widths of [RcSegmented]'s parts in [whole]: equal while every label fits its own; else each takes what its label needs and
 * an equal share of the rest ("Russell 1000Russell 2000"). Without room for all labels each gives up in proportion to its need:
 * an equal cut left the shortest at 0, where it is neither seen nor pressed (#3512).
 */
internal fun segmentWidths(needs: List<Int>, whole: Int): List<Int> {
    val sum = needs.sum()
    val room = whole.coerceAtLeast(0)
    return when {
        needs.all { it * needs.size <= room } -> needs.map { room / needs.size }
        sum > room -> needs.map { it * room / sum }
        else -> needs.map { it + (room - sum) / needs.size }
    }
}

/** Exclusive choices, never a dropdown at five or fewer (contract §7). */
@Composable
fun RcSegmented(
    options: List<Pair<String, String>>, selected: String, modifier: Modifier = Modifier.padding(8.dp),
    /** Choices that cannot be taken now: greyed; the screen says why beside them. */
    off: Set<String> = emptySet(), onSelect: (String) -> Unit,
) {
    val c = LocalRc.current
    Layout({
        options.forEach { (key, label) ->
            val on = key == selected
            Box(
                Modifier.fillMaxSize().clip(RoundedCornerShape(6.dp))
                    .background(if (on) c.accentSoft else c.card2).clickable(enabled = key !in off, role = Role.RadioButton) { onSelect(key) }.semantics { this.selected = on }
                    .alpha(if (key in off) 0.45f else 1f).padding(horizontal = 4.dp),
                contentAlignment = Alignment.Center,
            ) {
                // Five labels share 411 dp: the type steps down a size rather than cutting a word.
                Text(label, color = if (on) c.accent else c.fg, fontSize = if (options.size > 4) 11.sp else 12.5.sp, maxLines = 1,
                    softWrap = false)
            }
        }
    }, modifier.fillMaxWidth().height(28.dp).clip(RoundedCornerShape(6.dp)).background(c.card2)) { boxes, room ->
        val gap = 2.dp.roundToPx()
        val whole = room.maxWidth - gap * (boxes.size - 1)
        val needs = boxes.map { it.maxIntrinsicWidth(room.maxHeight) }
        val parts = segmentWidths(needs, whole)
        val placed = boxes.mapIndexed { i, box -> box.measure(Constraints.fixed(parts[i], room.maxHeight)) }
        layout(room.maxWidth, room.maxHeight) {
            var x = 0
            placed.forEach { it.placeRelative(x, 0); x += it.width + gap }
        }
    }
}
