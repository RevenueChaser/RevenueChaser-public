package com.revenuechaser.v2.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.calculateCentroid
import androidx.compose.foundation.gestures.calculatePan
import androidx.compose.foundation.gestures.calculateZoom
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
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
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.saveable.listSaver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.clipRect
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.contract.RcColors
import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.Lane
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.repo.Snapshot
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.min
import kotlin.math.sin

/*
 * Sector Rotation on the phone: the web's board (`v2/web/src/rotation/`), one column. As v1's Refresh it reads the newest stored
 * snapshot; the nightly run computes the map. Every rule and figure is `Rotation.kt`.
 */

/** The weeks of the trail page: [trail] stays while another range is read, or when that [failed]. */
class RotTrailRead(val path: String, val trail: RotTrail?, val failed: String? = null, val reading: Boolean = false)
/** What stands under the open fund. */
class RotOpened(val ticker: String, val holdings: RotHoldings? = null, val failed: String? = null)

/** What the screen reads. The board, its slow parts and the heatmap are kept on the phone as the other boards are. */
class RotationState(private val door: Door, private val repo: Repository) {
    val board = Lane(::parseRotation)
    val extras = Lane(::parseRotExtras)
    val heat = Lane(::parseRotHeat)
    val trail = MutableStateFlow<RotTrailRead?>(null)
    val opened = MutableStateFlow<RotOpened?>(null)

    /** The board first: what comes after costs the server more than the board does, and a page without it is still the map. */
    suspend fun read() {
        board.run(repo, ROTATION_BOARD, ROTATION_PATH)
        if (board.parsed.value?.board == null) return
        coroutineScope {
            launch { extras.run(repo, "$ROTATION_BOARD.extras", ROTATION_EXTRAS_PATH) }
            launch { heat.run(repo, "$ROTATION_BOARD.heatmap", ROTATION_HEAT_PATH) }
            trail.value?.let { launch { readTrail(it.path) } }
            opened.value?.let { launch { open(it.ticker) } }
        }
    }

    suspend fun readTrail(path: String) {
        val asked = RotTrailRead(path, trail.value?.trail, reading = true)
        trail.value = asked
        val got = newsRead(door, path).mapCatching(::RotTrail)
        // Another range was picked meanwhile: that one reads its own.
        if (trail.value === asked) trail.value = got.fold({ RotTrailRead(path, it) }, { RotTrailRead(path, asked.trail, why(it)) })
    }

    fun close() {
        opened.value = null
    }

    suspend fun open(ticker: String) {
        val asked = opened.value?.takeIf { it.ticker == ticker && it.holdings != null } ?: RotOpened(ticker)
        opened.value = asked
        val got = newsRead(door, rotHoldingsPath(ticker)).mapCatching(::RotHoldings)
        if (opened.value === asked) opened.value = got.fold({ RotOpened(ticker, it) }, { RotOpened(ticker, asked.holdings, why(it)) })
    }
}

private fun why(e: Throwable) = (if (e is IllegalStateException) e.message else null) ?: e.javaClass.simpleName

/** One look at all of it. */
class RotRun(
    val snapshot: Snapshot?, val answer: RotAnswer?, val extras: RotExtras? = null, val extrasRead: Snapshot? = null, val heat: RotHeatAnswer? = null, val heatRead: Snapshot? = null,
    val trail: RotTrailRead? = null, val opened: RotOpened? = null,
) {
    fun money(ticker: String) = extras?.funds?.get(ticker) ?: RotMoney.missing(reading = extras == null && extrasRead?.checked != true)
}

/** The screen's working copy: kept by the caller, so the toolbar's saved views read and set it. */
class RotationUiState {
    var place by mutableStateOf(RotPlace())
    /** Null is v1's order. */
    var sort by mutableStateOf<Sort?>(null)
    var focus by mutableStateOf<String?>(null)
    /** What this app does not know of the web's view on screen. */
    private var other = JsonObject(emptyMap())
    fun capture() = rotView(place, sort, other)
    fun count(d: RotBoard?) = d?.rows?.count { rotShows(it.ticker, it.group, d, place) }
    /** A saved view; null is RESET. */
    fun show(state: JsonObject?) {
        place = rotPlace(state)
        sort = applyScreenerView(state).sort
        other = rotOther(state)
    }
}

/** What the page asks for: the trail's weeks, and what one fund holds. */
class RotAsks(val trail: (String) -> Unit = {}, val open: (String) -> Unit = {}, val close: () -> Unit = {})

private fun RcColors.quadrant(q: String): Color = when (q) { "LEADING" -> pos; "IMPROVING" -> sky; "WEAKENING" -> amber; "LAGGING" -> neg; else -> muted }
private fun RcColors.shade(v: Double?, stop: Double): Color = rotStrength(v, stop)?.let { (up, share) -> lerp(card2, if (up) heatPos else heatNeg, share / 100f) } ?: card2

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun RotationScreen(
    run: RotRun,
    nowMs: Long,
    ui: RotationUiState = remember { RotationUiState() },
    asks: RotAsks = remember { RotAsks() },
    lists: List<WatchList> = emptyList(),
    onTick: (String, String, Boolean, (Result<Boolean>) -> Unit) -> Unit = { _, _, _, _ -> },
    viewsNote: String? = null,
) {
    val c = LocalRc.current
    val d = run.answer?.board
    val p = ui.place
    val funds = remember(d, p, ui.sort, run.extras) { d?.let { rotList(it, p, ui.sort, run::money) }.orEmpty() }
    var sorting by remember { mutableStateOf(false) }
    var watchFor by remember { mutableStateOf<String?>(null) }
    var sheet by rememberSaveable { mutableStateOf<String?>(null) }
    var aboutOpen by rememberSaveable { mutableStateOf(false) }
    val go = { to: RotPlace.() -> RotPlace -> ui.place = ui.place.to() }
    val onList = { ticker: String -> lists.any { ticker in it.tickers } }
    /** A row or a card's name opens the fund and follows its path. */
    val open = { ticker: String ->
        sheet = ticker
        ui.focus = ticker
    }
    // Asked here and not at the press, so that a sheet the phone brought back after a pause asks too.
    val held = d?.byTicker?.get(sheet)?.takeIf { it.holds }?.ticker
    LaunchedEffect(held) { if (held != null && run.opened?.ticker != held) asks.open(held) }
    val trailPath = rotTrailPath(p)
    LaunchedEffect(p.page, trailPath, d == null) { if (p.page == "trail" && d != null && (run.trail?.path != trailPath || run.trail.failed != null)) asks.trail(trailPath) }

    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Spacer(Modifier.height(0.dp)) }
        item {
            Column {
                viewsNote?.let { RcBanner(it, c.amber, c.amberSoft) }
                if (d != null) {
                    run.snapshot?.problem?.let { RcBanner(it.sentence, c.amber, c.amberSoft) }
                    run.extrasRead?.problem?.let { RcBanner("The flows, the holders and the early-turn record could not be read${if (run.extras == null) "" else " now; the ones below were read before"} (${run.extrasRead.detail ?: it.sentence}).", c.amber, c.amberSoft) }
                }
            }
        }
        if (d == null) {
            item {
                if (run.answer != null) RcNotice(run.answer.message)
                else if (run.snapshot?.problem != null) RcNotice("The board did not load (${run.snapshot.detail ?: run.snapshot.problem.sentence}). Press Refresh to try again.")
                else CoPanel { RcSkeletonRows(listOf(1.6f, 1f, 1f)) }
            }
            return@LazyColumn
        }
        item { Counts(d, run, open) }
        item { Ranks("Strongest 4 · sectors by RS-Ratio", d.strongest, open) }
        item { Ranks("Weakest 4 · sectors by RS-Ratio", d.weakest, open) }
        item {
            CoPanel {
                RcSegmented(listOf("map" to "Map", "trail" to "Trail"), p.page, Modifier) { go { copy(page = it) } }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    F13Menu(d.groups.map { Triple(it, "Group: $it", true) } + if (p.theme == null) emptyList() else listOf(Triple("", "Group: $DASH", false)), if (p.theme == null) rotGroup(d, p) else "") { go { copy(group = it, theme = null) } }
                    F13Menu(listOf(Triple("", "All themes", true)) + (d.themes.keys + listOfNotNull(p.theme)).distinct().map { Triple(it, it, true) }, p.theme ?: "") { go { copy(theme = it.ifEmpty { null }) } }
                }
                CoQuiet("As of ${d.asOf}${if (d.fetched.isEmpty()) "" else " · fetched ${d.fetched}"}")
                CoQuiet(d.sub.replace(" | ", " · "))
            }
        }
        if (p.page == "trail") item(key = "trail") { TrailPanel(d, p, run.trail, go) }
        else {
            item(key = "map") {
                CoPanel {
                    RcSegmented(ROT_WEEKS.map { "$it" to "${it}w" }, "${p.weeks}", Modifier) { go { copy(weeks = it.toInt()) } }
                    val paths = remember(d, p) { rotPaths(d, p) }
                    RotMap(paths, ui.focus, trail = false, "Relative rotation graph: each ETF against its own history vs SPY") { ui.focus = if (ui.focus == it) null else it }
                    paths.firstOrNull { it.ticker == ui.focus }?.let { on ->
                        on.note.forEachIndexed { i, line -> if (i == 0) Name(line) else CoQuiet(line) }
                        RcButton("Open ${on.ticker}", { open(on.ticker) })
                    }
                    if (d.trailNote.isNotEmpty()) CoQuiet(d.trailNote)
                    d.notes.firstOrNull()?.let { CoQuiet(it) }
                }
            }
            item {
                CoPanel {
                    RcSegmented(listOf("rotation" to "Rotation", "flows" to "Flows, owners"), p.tab, Modifier) { go { copy(tab = it) } }
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Box(Modifier.weight(1f)) { CoQuiet(if (funds.isEmpty()) "No fund of this choice is in the snapshot." else "${funds.size} ETFs") }
                        RcButton(sortLabel(ROT_COLUMNS, ui.sort), { sorting = true })
                    }
                }
            }
            items(funds, key = { it.ticker }) { f ->
                CoPanel(Modifier.clickable(onClickLabel = "Open ${f.ticker}") { open(f.ticker) }) { FundRow(f, run.money(f.ticker), p.tab, f.ticker == ui.focus, onList(f.ticker)) { watchFor = f.ticker } }
            }
            heatmap(run, p, go, onList) { watchFor = it }
            if (d.macro.isNotEmpty()) item { MacroPanel(d) }
            item { UpVolumePanel(d.upVolume) }
        }
        item { RelAbout((d.help + d.notes.drop(1)).joinToString("\n\n"), aboutOpen) { aboutOpen = !aboutOpen } }
        item { RcFooter("Rotation Engine, stored prices · ${d.asOf} · live read${run.snapshot?.savedAtMs?.let { " · checked ${age(nowMs - it)}" } ?: ""}") }
    }
    if (sorting) ModalBottomSheet(onDismissRequest = { sorting = false }, containerColor = c.card) { SortSheet(ROT_COLUMNS, ui.sort) { ui.sort = it } }
    d?.byTicker?.get(sheet)?.takeIf { !LocalCompany.current.up }?.let { f ->
        ModalBottomSheet(onDismissRequest = { sheet = null; asks.close() }, containerColor = c.card) {
            RotFundSheet(f, run.money(f.ticker), run.opened?.takeIf { it.ticker == f.ticker }, onList) { watchFor = it }
        }
    }
    watchFor?.let { ticker ->
        ModalBottomSheet(onDismissRequest = { watchFor = null }, containerColor = c.card) { RcWatchListSheet(ticker, lists, onTick) { watchFor = null } }
    }
}

@Composable
private fun Name(text: String) = Text(text, color = LocalRc.current.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
@Composable
private fun Quadrant(q: String, more: String = "") = Text(rotTitle(q) + more, color = LocalRc.current.quadrant(q), fontSize = 12.sp, fontWeight = FontWeight.Medium)

// ── the cards ──

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Counts(d: RotBoard, run: RotRun, onOpen: (String) -> Unit) = CoPanel {
    val c = LocalRc.current
    RcTitle("Sector counts")
    F13Columns(4, listOf("LEADING", "IMPROVING", "WEAKENING", "LAGGING")) { q ->
        Quadrant(q)
        Text("${d.counts[q] ?: 0}", color = c.bright, fontSize = 16.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
    }
    listOf(
        Triple("⚡ Early turn", d.early, run.extras?.earlyNote ?: if (run.extrasRead?.checked == true) DASH else "…"),
        Triple("Breakdown", d.breakdowns, "Now Lagging or Weakening, another quadrant in the stored week before"),
    ).forEach { (title, names, note) ->
        SheetTitle(title)
        if (names.isEmpty()) CoQuiet("None")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) { names.forEach { n -> RcButton(rotLabel(n.ticker, n.name), { onOpen(n.ticker) }) } }
        if (note.isNotEmpty()) CoQuiet(note)
    }
}

@Composable
private fun Ranks(title: String, rows: List<RotRanked>, onOpen: (String) -> Unit) = CoPanel {
    val c = LocalRc.current
    RcTitle(title)
    if (rows.isEmpty()) CoQuiet("None")
    Column {
        rows.forEach { r ->
            Row(Modifier.fillMaxWidth().heightIn(min = 28.dp).clickable(onClickLabel = "Open ${r.ticker}") { onOpen(r.ticker) }, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(r.ticker, color = c.accent, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                Text(r.name, color = c.muted, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                Quadrant(r.quadrant, if (r.differs.isEmpty()) "" else " *")
                Text(r.ratio, color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
            }
        }
    }
    rows.filter { it.differs.isNotEmpty() }.forEach { CoQuiet("* ${it.ticker}: position in ${it.differs.lowercase()}, held by the band") }
}

// ── the map ──

/** The rotation graph. A pinch zooms and, once zoomed in, one finger moves it; whole, one finger scrolls the page, as in v1. */
@Composable
internal fun RotMap(paths: List<RotPath>, focus: String?, trail: Boolean, label: String, onFocus: (String) -> Unit) {
    val c = LocalRc.current
    var lens by rememberSaveable(stateSaver = LENS) { mutableStateOf(RotLens()) }
    val chosen = focus?.takeIf { f -> paths.any { it.ticker == f } }
    val ink = rememberTextMeasurer(cacheSize = 128)
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        Box(Modifier.weight(1f)) { CoQuiet("${paths.size} ETFs") }
        RcButton("+", { lens = rotZoom(lens, 1.5) }, Modifier.semantics { contentDescription = "Zoom in" })
        RcButton("−", { lens = rotZoom(lens, 1 / 1.5) }, Modifier.semantics { contentDescription = "Zoom out" })
        RcButton("Reset", { lens = RotLens() }, enabled = lens.z > 1)
    }
    BoxWithConstraints(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
        val side = min(maxWidth.value, 560f)
        val now by rememberUpdatedState(paths)
        val press by rememberUpdatedState(onFocus)
        fun frame() = RotFrame(now, lens, side.toDouble(), PAD)
        Canvas(
            Modifier.size(side.dp).semantics { contentDescription = "$label, ${paths.size} ETFs" + (chosen?.let { ", following $it" } ?: "") }
                .pointerInput(side) {
                    awaitEachGesture {
                        awaitFirstDown(requireUnconsumed = false)
                        var pulled = Offset.Zero
                        do {
                            val e = awaitPointerEvent()
                            val fingers = e.changes.count { it.pressed }
                            if (fingers >= 2 || fingers == 1 && lens.z > 1) {
                                val pan = e.calculatePan()
                                pulled += pan
                                // A tap that trembles is still a tap.
                                if (fingers >= 2 || pulled.getDistance() > viewConfiguration.touchSlop) {
                                    val f = frame()
                                    val to = lens.copy(cx = lens.cx - pan.x / density * f.perUnit, cy = lens.cy + pan.y / density * f.perUnit)
                                    val at = e.calculateCentroid()
                                    lens = if (fingers >= 2) rotZoom(to, e.calculateZoom().toDouble(), f.at(at.x / density.toDouble(), at.y / density.toDouble())) else to
                                    e.changes.forEach { if (it.positionChanged()) it.consume() }
                                }
                            }
                        } while (e.changes.any { it.pressed })
                    }
                }
                .pointerInput(side) {
                    detectTapGestures(onDoubleTap = { lens = RotLens() }) { at ->
                        val f = frame()
                        // The nearest dot within a finger's width: a trail is met anywhere along it, a path of the map at its name.
                        now.flatMap { p -> (if (trail) p.points else listOf(p.points.lastOrNull())).filterNotNull().map { q -> p.ticker to hypot(f.x(q.ratio) * density - at.x, f.y(q.momentum) * density - at.y) } }
                            .minByOrNull { it.second }?.takeIf { it.second <= REACH * density }?.let { press(it.first) }
                    }
                },
        ) {
            val f = frame()
            grid(f, side, c, ink)
            clipRect(px(PAD), px(PAD), px(f.far), px(f.far)) { paths.sortedBy { it.ticker == chosen }.forEach { trace(it, f, c, ink, on = it.ticker == chosen, dim = chosen != null && it.ticker != chosen, trail = trail) }; names(paths, f, c, ink, chosen, trail) }
        }
    }
}
/** The margin the numbers stand in, and how far from a dot a finger still means it; both in dp. */
private const val PAD = 34.0
private val LENS = listSaver<RotLens, Double>({ listOf(it.z, it.cx, it.cy) }, { (z, cx, cy) -> RotLens(z, cx, cy) })
private const val REACH = 24

private fun DrawScope.px(v: Double) = (v * density).toFloat()
private fun DrawScope.word(ink: TextMeasurer, text: String, x: Double, y: Double, color: Color, size: Int = 11, bold: Boolean = false, end: Boolean = false, middle: Boolean = false) {
    val said = ink.measure(text, TextStyle(color = color, fontSize = size.sp, fontWeight = if (bold) FontWeight.SemiBold else FontWeight.Normal, fontFamily = Tabular.fontFamily))
    drawText(said, topLeft = Offset(px(x) - if (end) said.size.width.toFloat() else if (middle) said.size.width / 2f else 0f, px(y) - said.size.height / 2f))
}

private fun DrawScope.grid(f: RotFrame, side: Float, c: RcColors, ink: TextMeasurer) {
    fun line(x1: Double, y1: Double, x2: Double, y2: Double, middle: Boolean) = drawLine(if (middle) c.muted else c.grid, Offset(px(x1), px(y1)), Offset(px(x2), px(y2)), 1.dp.toPx())
    f.fields.forEach { q ->
        drawRect(c.quadrant(q.quadrant).copy(alpha = if (q.quadrant == "LEADING" || q.quadrant == "LAGGING") 0.18f else 0.1f), Offset(px(q.x), px(q.y)), Size(px(q.w), px(q.h)))
        val (right, bottom) = (q.quadrant == "LEADING" || q.quadrant == "WEAKENING") to (q.quadrant == "LAGGING" || q.quadrant == "WEAKENING")
        word(ink, rotTitle(q.quadrant), if (right) f.far - 6 else f.pad + 6, if (bottom) f.far - 10 else f.pad + 10, c.quadrant(q.quadrant), 12, bold = true, end = right)
    }
    f.ticksX.forEach { v -> line(f.x(v), f.pad, f.x(v), f.far, v == 100.0); word(ink, rotTick(v), f.x(v), f.far + 8, c.muted, 10, middle = true) }
    f.ticksY.forEach { v -> line(f.pad, f.y(v), f.far, f.y(v), v == 100.0); word(ink, rotTick(v), f.pad - 3, f.y(v), c.muted, 10, end = true) }
    // Zoomed in, 100 can lie between two lines of the grid.
    if (100.0 !in f.ticksX && f.x(100.0) in f.pad..f.far) line(f.x(100.0), f.pad, f.x(100.0), f.far, true)
    if (100.0 !in f.ticksY && f.y(100.0) in f.pad..f.far) line(f.pad, f.y(100.0), f.far, f.y(100.0), true)
    word(ink, "RS-Ratio →", f.far, side - 5.0, c.muted, 10, end = true)
    word(ink, "↑ RS-Momentum", 2.0, f.pad - 14, c.muted, 10)
}

/** One fund: its path, the dots of the weeks behind, the newest dot with its name. */
private fun DrawScope.trace(p: RotPath, f: RotFrame, c: RcColors, ink: TextMeasurer, on: Boolean, dim: Boolean, trail: Boolean) {
    val at = p.points.mapIndexedNotNull { i, q -> q?.let { Triple(f.x(it.ratio), f.y(it.momentum), i) } }
    val head = at.lastOrNull() ?: return
    val tone = c.quadrant(p.quadrant)
    val line = if (on) c.bright else tone
    val faint = if (dim) 0.15f else 1f
    fun place(q: Triple<Double, Double, Int>) = Offset(px(q.first), px(q.second))
    at.zipWithNext().forEachIndexed { i, (a, b) ->
        val alpha = if (on) 1f else if (trail) 0.35f else (0.25f + 0.75f * (i + 1) / (at.size - 1)) * 0.8f
        val gap = if (rotSkipsAWeek(p.points[a.third]!!, p.points[b.third]!!)) PathEffect.dashPathEffect(floatArrayOf(3.dp.toPx(), 5.dp.toPx())) else null
        drawLine(line.copy(alpha = alpha * faint), place(a), place(b), (if (on) 2.5 else 1.6).dp.toPx(), StrokeCap.Round, gap)
    }
    // Newest first: a week whose date would lie over the one after it stays a dot; the sheet and the zoom tell them apart.
    var dated = head
    at.dropLast(1).asReversed().forEach { q ->
        val (r, alpha) = if (trail) rotFaded(p.points.size - 1 - q.third) else if (on) 3.5 to 0.9 else 2.2 to 0.5
        drawCircle(line.copy(alpha = alpha.toFloat() * faint), px(r), place(q))
        if (on && (abs(q.second - dated.second) >= 12 || abs(q.first - dated.first) >= 34)) p.points[q.third]?.let {
            word(ink, plainDays(it.week).dropLast(5), q.first + 5, q.second - 6, c.bright, 10)
            dated = q
        }
    }
    if (trail && at.size > 1) arrow(at[at.size - 2], head, tone.copy(alpha = faint))
    drawCircle(tone.copy(alpha = faint), (if (on) 8 else 6).dp.toPx(), place(head))
    drawCircle(c.card.copy(alpha = faint), (if (on) 8 else 6).dp.toPx(), place(head), style = Stroke(1.5.dp.toPx()))
    if (p.differs.isNotEmpty()) drawCircle(c.fg.copy(alpha = faint), (if (on) 12 else 10).dp.toPx(), place(head), style = Stroke(1.5.dp.toPx(), pathEffect = PathEffect.dashPathEffect(floatArrayOf(3.dp.toPx(), 2.dp.toPx()))))
}
/** The names beside the newest dots: right of the dot, else at the first free side. A name with no free side is left out (the picked one
 * never): the live map of 31 Dec 2026 had seven names on top of each other. A tap or a zoom tells it. */
private fun DrawScope.names(paths: List<RotPath>, f: RotFrame, c: RcColors, ink: TextMeasurer, chosen: String?, trail: Boolean) {
    val field = Rect(px(f.pad), px(f.pad), px(f.far), px(f.far))
    val heads = paths.mapNotNull { p -> p.points.lastOrNull { it != null }?.let { p to Offset(px(f.x(it.ratio)), px(f.y(it.momentum))) } }.filter { field.contains(it.second) }
    val taken = heads.map { Rect(it.second, 6.dp.toPx()) }.toMutableList()
    // The trail's arrow stands 13 dp before its dot; no name lies over it.
    if (trail) heads.forEach { (p, at) ->
        val before = p.points.filterNotNull().dropLast(1).lastOrNull() ?: return@forEach
        val turn = atan2(at.y - px(f.y(before.momentum)), at.x - px(f.x(before.ratio)))
        taken += Rect(Offset(at.x + 13.dp.toPx() * cos(turn), at.y + 13.dp.toPx() * sin(turn)), 4.dp.toPx())
    }
    heads.sortedByDescending { it.first.ticker == chosen }.forEach { (p, at) ->
        val faint = if (chosen == null || p.ticker == chosen) 1f else 0.15f
        val said = ink.measure(p.label, TextStyle(color = c.bright.copy(alpha = faint), fontSize = 11.sp, fontWeight = FontWeight.SemiBold, fontFamily = Tabular.fontFamily))
        val (w, h) = said.size.width.toFloat() to said.size.height.toFloat()
        val far = 10.dp.toPx()
        val spots = rotSides(at.x, at.y, w, h, far).map { (x, y) -> Rect(Offset(x, y), Size(w, h)) }
        val spot = spots.firstOrNull { s -> field.contains(s.topLeft) && field.contains(s.bottomRight) && taken.none(s::overlaps) } ?: spots[0].takeIf { p.ticker == chosen } ?: return@forEach
        taken += spot
        drawText(said, topLeft = spot.topLeft)
    }
}
/** Where a [w] by [h] name may stand round its dot, best first: right, left, above, below, then the corners. */
private fun rotSides(x: Float, y: Float, w: Float, h: Float, far: Float): List<Pair<Float, Float>> {
    val (right, left, middle) = Triple(x + far, x - far - w, x - w / 2)
    val (up, down, level) = Triple(y - far * 0.8f - h, y + far * 0.8f, y - h / 2)
    return listOf(right to level, left to level, middle to up, middle to down, right to up + h / 2, right to down - h / 2, left to up + h / 2, left to down - h / 2)
}
private fun DrawScope.arrow(from: Triple<Double, Double, Int>, to: Triple<Double, Double, Int>, color: Color) {
    val turn = atan2(to.second - from.second, to.first - from.first)
    fun at(x: Double, y: Double) = Offset(px(to.first + x * cos(turn) - y * sin(turn)), px(to.second + x * sin(turn) + y * cos(turn)))
    drawPath(Path().apply { at(9.0, -4.0).let { moveTo(it.x, it.y) }; at(17.0, 0.0).let { lineTo(it.x, it.y) }; at(9.0, 4.0).let { lineTo(it.x, it.y) }; close() }, color)
}

// ── the trail page ──

private val LEGEND = "Each line is one fund's path over the weeks chosen. The newest week is the largest dot, older ones shrink; the arrow points the way it went since the week before. Clockwise is the usual turn. Tap a path to see it alone, with each of its weeks."

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun TrailPanel(d: RotBoard, p: RotPlace, read: RotTrailRead?, go: (RotPlace.() -> RotPlace) -> Unit) = CoPanel {
    val c = LocalRc.current
    var hidden by rememberSaveable { mutableStateOf(emptyList<String>()) }
    var focus by rememberSaveable { mutableStateOf<String?>(null) }
    var picking by rememberSaveable { mutableStateOf(false) }
    read?.failed?.let { RcBanner("The trail could not be read ($it). Press Refresh to try again.", c.neg, c.negSoft) }
    val t = read?.trail ?: return@CoPanel run { if (read?.failed == null) CoQuiet("Reading the trail…") }
    if (t.weeks.isEmpty()) return@CoPanel RcNotice("No stored snapshots in range")
    val (start, end) = (p.start ?: t.start) to (p.end ?: t.end)
    // A start after the end takes the end with it, and the other way round.
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        F13Menu(t.weeks.map { Triple(it.week, "From ${it.label} · ${it.day}", true) }, start) { go { copy(start = it, end = maxOf(it, end)) } }
        F13Menu(t.weeks.map { Triple(it.week, "To ${it.label} · ${it.day}", true) }, end) { go { copy(start = minOf(it, start), end = it) } }
    }
    if (read.reading) CoQuiet("Reading the trail…")
    val paths = remember(t, d, p, hidden) { rotTrailPaths(t, d, p, hidden.toSet()) }
    RotMap(paths, focus, trail = true, "Rotation trail: each fund's path, a dot a week") { focus = if (focus == it) null else it }
    paths.firstOrNull { it.ticker == focus }?.let { on ->
        Name(on.stops.orEmpty().firstNotNullOfOrNull { it?.first() } ?: on.ticker)
        on.stops.orEmpty().filterNotNull().asReversed().forEach { stop -> Column { stop.drop(1).forEach { CoQuiet(it) } } }
    }
    val all = t.funds.filter { rotShows(it.ticker, it.group, d, p) }
    RcButton("Show tickers: ${all.count { it.ticker !in hidden }} of ${all.size} ${if (picking) "▴" else "▾"}", { picking = !picking })
    if (picking) FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        RcButton("All", { hidden = emptyList() })
        RcButton("None", { hidden = all.map { it.ticker } })
        all.forEach { e -> RcToggle(rotLabel(e.ticker, e.name), e.ticker !in hidden) { hidden = if (e.ticker in hidden) hidden - e.ticker else hidden + e.ticker } }
    }
    CoQuiet(LEGEND)
}

// ── a fund ──

@Composable
private fun FundRow(f: RotFund, m: RotMoney, tab: String, on: Boolean, onList: Boolean, onWatch: () -> Unit) {
    val c = LocalRc.current
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        if (f.watch) RcSymbolTile(f.ticker, etf = true, onList = onList, onOpen = onWatch)
        Text(f.ticker + if (f.early) " ⚡" else "", color = if (on) c.accent else c.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, modifier = if (f.early) Modifier.semantics { contentDescription = "${f.ticker}, early turn" } else Modifier)
        Text(f.name, color = c.muted, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
        Quadrant(f.quadrant)
    }
    // The dollars held with their change need half a line.
    val all = rotFigures(f, m, tab)
    (if (tab == "rotation") listOf(all) else listOf(all.take(3), all.drop(3))).forEach { line -> F13Columns(line.size, line) { (label, text, tone) -> F13Figure(label, text, tone, null) } }
}

/** v1's words over the money of a fund where its own cell has none. */
private const val FLOW = "Net creations: change in the fund's shares outstanding times its price, as a % of its size at the window's start (SSGA's own daily count for the 11 Select Sector SPDRs where it is stored, and an SSGA cell says so; otherwise Compustat's daily count, one session behind the issuer)."
private const val OWNERS = "Holders: institutions holding it in the newest settled 13F quarter, change on the quarter before. $ held: dollars those institutions hold, change on the quarter before; no % for an ETF, whose units change daily."

/** What the web's rail shows: the fund's place in v1's words, its money, and what it holds. */
@Composable
internal fun RotFundSheet(f: RotFund, m: RotMoney, opened: RotOpened?, onList: (String) -> Boolean, onWatch: (String) -> Unit) {
    val c = LocalRc.current
    Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 12.dp).padding(bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (f.watch) RcSymbolTile(f.ticker, etf = true, onList = onList(f.ticker), onOpen = { onWatch(f.ticker) })
            Text(f.ticker, color = c.bright, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
            Text(f.name, color = c.fg, fontSize = 13.sp, modifier = Modifier.weight(1f))
            Quadrant(f.quadrant)
        }
        if (f.byData.isNotEmpty()) CoQuiet("by holdings: ${f.byData}")
        if (f.points != null) rotDotWords(f).drop(1).forEach { CoQuiet(it) }
        Column {
            F13Line2("Price", f.price, "zero", "Total-return close of the last completed week the session stands for, the close the RS numbers are measured on")
            F13Line2("Net creations 1W", m.flow1w.text, rotTone(m.flow1w.n), m.flow1w.title)
            F13Line2("Net creations 4W", m.flow4w.text, rotTone(m.flow4w.n), m.flow4w.title)
            F13Line2("Holders", m.holders.text, "zero", "")
            F13Line2("$ held", m.held.text, "zero", m.ownersTitle)
        }
        CoQuiet(FLOW)
        CoQuiet(OWNERS)
        if (!f.holds) return@Column
        val h = opened?.holdings
        opened?.failed?.let { RcBanner("Failed to load holdings ($it).", c.neg, c.negSoft) }
        if (h == null) { if (opened?.failed == null) CoQuiet("Loading holdings…") } else Holdings(h, onList, onWatch)
    }
}

@Composable
private fun Holdings(h: RotHoldings, onList: (String) -> Boolean, onWatch: (String) -> Unit) {
    val c = LocalRc.current
    if (h.rows.isEmpty()) return CoQuiet(h.empty)
    SheetTitle(h.title)
    if (!h.industries) CoQuiet("${h.weightHead.replace("(", "of the rows below (")}, RS over 5, 21 and 63 sessions")
    h.rows.groupBy { it.industry }.forEach { (industry, rows) ->
        if (h.industries) Name(industry)
        rows.forEach { r ->
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (r.ticker.isNotEmpty()) RcSymbolTile(r.ticker, onList = onList(r.ticker), onOpen = { onWatch(r.ticker) })
                Column(Modifier.weight(1f)) {
                    Text(r.ticker.ifEmpty { r.name }, color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                    if (r.ticker.isNotEmpty() && r.name.isNotEmpty()) CoQuiet(r.name)
                }
                Text("${rotFixed(r.weight, 2)}%", color = c.bright, fontSize = 13.sp, style = Tabular)
            }
            if (!h.industries) F13Columns(4, listOf("RS 5D", "RS 21D", "RS 63D").zip(r.rs) + ("Price" to r.close)) { (label, v) ->
                if (label == "Price") F13Figure(label, v?.let { "$${rotFixed(it, 2)}" } ?: DASH, "zero", null) else F13Figure(label, rotSigned(v), rotTone(rotRead(v)), null)
            }
            HorizontalDivider(color = c.border)
        }
    }
    val uri = LocalUriHandler.current
    if (h.source.isNotEmpty()) CoQuiet(h.source)
    h.link?.let { (label, url, licence) -> RcButton("$label ↗ ($licence)", { runCatching { uri.openUri(url) } }) }
}

// ── the stock heatmap ──

/** v1's phone form: one tile a sector, and a press opens the sector alone, its stocks by industry; or the names as a list. */
@OptIn(ExperimentalLayoutApi::class)
private fun LazyListScope.heatmap(run: RotRun, p: RotPlace, go: (RotPlace.() -> RotPlace) -> Unit, onList: (String) -> Boolean, onWatch: (String) -> Unit) {
    val down = run.heatRead?.problem
    if (run.heat == null || run.heat.heat == null && down != null) return item {
        CoPanel {
            RcTitle("Stock heatmap")
            CoQuiet(if (down == null) "Reading the heatmap…" else "The heatmap could not be read (${run.heatRead.detail ?: down.sentence}). Press Refresh to try again.", if (down == null) LocalRc.current.muted else LocalRc.current.amber)
        }
    }
    val h = run.heat.heat ?: return
    item(key = "heat") { HeatPanel(h, p, if (down == null) null else "The heatmap could not be read now (${run.heatRead.detail ?: down.sentence}); this one was read before.", go, onList, onWatch) }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun HeatPanel(h: RotHeat, p: RotPlace, old: String?, go: (RotPlace.() -> RotPlace) -> Unit, onList: (String) -> Boolean, onWatch: (String) -> Unit) = CoPanel {
    val c = LocalRc.current
    var open by rememberSaveable { mutableStateOf<String?>(null) }
    var picked by rememberSaveable { mutableStateOf<String?>(null) }
    // A sector the universe has no name of is not a page: back to all of them.
    val v = remember(h, p, open) { RotHeatView(h, p, open).let { if (it.names.isEmpty() && open != null) RotHeatView(h, p, null) else it } }
    val universe = h.universe(p)
    RcTitle("Stock heatmap")
    old?.let { CoQuiet(it, c.amber) }
    CoQuiet("Area is the market cap of the share class, colour is the price change over the period (closes of ${h.asOf}). Tap a sector to open it alone, a tile to pick the stock.")
    RcSegmented(h.periods.map { it to it }, v.periodName, Modifier) { go { copy(period = it) } }
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        F13Menu(h.universes.map { Triple(it.id, "${it.name} · ${it.stocks.size}", true) }, universe?.id ?: "") { id -> open = null; go { copy(universe = id.takeIf { it != h.universes.first().id }) } }
        F13Menu(listOf(Triple("fixed", "Fixed colours", true), Triple("by-spread", "Colours by spread", true)), p.scale) { go { copy(scale = it) } }
        F13Menu(listOf(Triple("map", "As a map", true), Triple("list", "As a list", true)), p.look) { go { copy(look = it) } }
    }
    if (v.open == null) CoQuiet("All sectors · ${v.names.size} names")
    else Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        RcButton("‹ All sectors", { open = null })
        CoQuiet("${v.open} · grouped by industry")
    }
    h.stocks.firstOrNull { it.ticker == picked }?.let { s ->
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            RcSymbolTile(s.ticker, onList = onList(s.ticker), onOpen = { onWatch(s.ticker) })
            Column(Modifier.weight(1f)) {
                Name("${s.ticker} ${s.name}")
                CoQuiet("${s.sector} › ${s.industry} · ${rotCap(s.cap)}")
            }
            Text("${rotPct2(s.moves.getOrNull(v.period))} ${v.periodName}", color = c.of(rotTone(s.moves.getOrNull(v.period))), fontSize = 13.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
        }
    }
    if (p.look == "map") HeatTiles(v, picked, { picked = it }) { open = it } else HeatList(v, onList, onWatch) { open = it }
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(6.dp))) {
        v.steps.forEach { (at, text) -> Text(text, color = c.bright, fontSize = 11.sp, style = Tabular, textAlign = TextAlign.Center, modifier = Modifier.weight(1f).background(c.shade(at, v.stop)).padding(vertical = 3.dp)) }
    }
    CoQuiet(v.legend)
}

private fun Modifier.boxed(b: RotBox) = offset(b.x.dp, b.y.dp).size(b.w.dp, b.h.dp)

@Composable
private fun HeatTiles(v: RotHeatView, picked: String?, onPick: (String) -> Unit, onOpen: (String) -> Unit) = BoxWithConstraints(Modifier.fillMaxWidth()) {
    val c = LocalRc.current
    val all = RotBox(0.0, 0.0, maxWidth.value.toDouble(), maxWidth.value * if (v.open == null) 0.9 else 1.15)
    val groups = remember(v, all) {
        rotSquarify(v.groups, all) { it.cap }.map { (g, b) ->
            // Closed, a sector is one tile; open, each industry has its head and its stocks.
            val head = if (b.h > 40 && b.w > 60) 18.0 else 0.0
            Triple(g, b, if (v.open == null) null else head to rotSquarify(g.members, RotBox(b.x + 1, b.y + head, b.w - 2, b.h - head - 1)) { it.cap })
        }
    }
    Box(Modifier.size(all.w.dp, all.h.dp)) {
        groups.forEach { (g, b, inside) ->
            if (inside == null) Tile(b, g.name, rotPct2(g.move), "${g.name}, ${g.members.size} names, ${rotPct2(g.move)}", c.shade(g.move, v.stop), false, wide = true) { onOpen(g.name) }
            else {
                if (inside.first > 0) Text("${g.name} ${rotPct2(g.move)}", color = c.fg, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.boxed(b.copy(h = inside.first)).padding(horizontal = 3.dp))
                inside.second.forEach { (s, at) ->
                    val move = s.moves.getOrNull(v.period)
                    Tile(at, s.ticker, rotPct2(move), "${s.ticker} ${s.name}, ${rotPct2(move)}", c.shade(move, v.stop), s.ticker == picked, wide = false) { onPick(s.ticker) }
                }
            }
        }
    }
}

@Composable
private fun Tile(at: RotBox, name: String, move: String, say: String, color: Color, on: Boolean, wide: Boolean, onPress: () -> Unit) {
    val c = LocalRc.current
    // A sector's name is never broken inside a word ("Energ/y"): the letters go down to 9 until it stands whole on one line or two, and past that it is cut on one.
    val ink = rememberTextMeasurer()
    val near = LocalDensity.current
    val fits = remember(name, at, wide, ink, near) {
        val room = with(near) { (at.w - 5).dp.toPx() }
        listOf(12, 11, 10, 9).firstOrNull { s ->
            fun whole(text: String) = ink.measure(text, TextStyle(fontSize = s.sp, fontWeight = FontWeight.SemiBold, fontFamily = Tabular.fontFamily)).size.width <= room
            !wide || whole(name) || (at.h >= (2.3 * s + 12) * near.fontScale + 3 && name.split(' ').all(::whole))
        }
    }
    val size = if (wide) (fits ?: 9).toDouble() else (min(at.w, at.h) / 4.2).coerceIn(10.0, 24.0)
    Box(Modifier.boxed(at).padding(0.5.dp).background(if (on) c.accent else c.card).padding(if (on) 1.5.dp else 0.dp).background(color).clickable(onClick = onPress).clearAndSetSemantics { contentDescription = say; role = Role.Button }, contentAlignment = Alignment.Center) {
        Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.padding(1.dp)) {
            if (at.w >= 34 && at.h >= 22) Text(name, color = c.bright, fontSize = size.sp, lineHeight = (size * 1.15).sp, fontWeight = FontWeight.SemiBold, textAlign = TextAlign.Center, maxLines = if (wide && fits != null) 2 else 1, overflow = TextOverflow.Ellipsis)
            if (at.w >= 44 && at.h >= 38) Text(move, color = c.bright, fontSize = maxOf(10.0, size * 0.62).sp, lineHeight = maxOf(12.0, size * 0.75).sp, style = Tabular, maxLines = 1)
        }
    }
}

/** How many names of a sector the list shows before "Show all". */
private const val FIRST = 6

@Composable
private fun HeatList(v: RotHeatView, onList: (String) -> Boolean, onWatch: (String) -> Unit, onOpen: (String) -> Unit) = Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
    val c = LocalRc.current
    v.groups.forEach { g ->
        val rows = remember(g) { g.members.sortedByDescending { it.cap } }
        Row(Modifier.fillMaxWidth().heightIn(min = 28.dp).then(if (v.open == null) Modifier.clickable(onClickLabel = "Open ${g.name}") { onOpen(g.name) } else Modifier), verticalAlignment = Alignment.CenterVertically) {
            Text(g.name + if (v.open == null) " ›" else "", color = if (v.open == null) c.accent else c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
            Text(rotPct2(g.move), color = c.of(rotTone(g.move)), fontSize = 12.5.sp, style = Tabular)
        }
        (if (v.open == null) rows.take(FIRST) else rows).forEach { s ->
            val move = s.moves.getOrNull(v.period)
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                RcSymbolTile(s.ticker, onList = onList(s.ticker), onOpen = { onWatch(s.ticker) })
                Column(Modifier.weight(1f)) {
                    Text(s.ticker, color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                    CoQuiet("${s.name} · ${rotCap(s.cap)}")
                }
                Text(rotPct2(move), color = c.bright, fontSize = 12.5.sp, style = Tabular, modifier = Modifier.clip(RoundedCornerShape(4.dp)).background(c.shade(move, v.stop)).padding(horizontal = 6.dp, vertical = 3.dp))
            }
        }
        if (v.open == null && rows.size > FIRST) RcButton("Show all ${rows.size}", { onOpen(g.name) })
        HorizontalDivider(color = c.border)
    }
}

// ── the macro series and the up-volume share ──

@Composable
private fun MacroPanel(d: RotBoard) = CoPanel {
    val c = LocalRc.current
    RcTitle("Macro backdrop")
    CoQuiet(d.macroNote)
    d.macro.groupBy { it.block }.forEach { (block, rows) ->
        SheetTitle(block)
        rows.forEach { r ->
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Column(Modifier.weight(1f)) {
                    Name(r.ticker)
                    CoQuiet(r.name)
                }
                if (r.spark.size > 1) RcSparkline(r.spark)
                Column(horizontalAlignment = Alignment.End) {
                    Text(r.last, color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
                    CoQuiet(r.lastDate)
                }
            }
            F13Columns(4, r.changes.map { (label, text, n) -> Triple(label, text, rotTone(n)) } + Triple("1y pct", r.pct1y, "zero")) { (label, text, tone) -> F13Figure(label, text, tone, null) }
            HorizontalDivider(color = c.border)
        }
    }
}

@Composable
private fun UpVolumePanel(up: RotUpVolume) = CoPanel {
    val c = LocalRc.current
    var why by rememberSaveable { mutableStateOf(false) }
    RcTitle("Up-volume share, top and bottom, 21 days")
    CoQuiet(up.asof)
    if (up.partial.isNotEmpty()) CoQuiet(up.partial, c.amber)
    listOf("Most up-volume" to up.up, "Most down-volume" to up.down).forEach { (title, s) ->
        SheetTitle(title)
        if (s.empty.isNotEmpty()) CoQuiet(s.empty)
        s.rows.forEach { (n, score) ->
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(n.ticker, color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                Text(n.name, color = c.muted, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                Text("${if (score > 0) "+" else ""}${fixed(score, 1)}", color = c.of(rotTone(score)), fontSize = 13.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
            }
        }
    }
    RcButton("${if (why) "▾" else "▸"} What the score means", { why = !why })
    if (why) up.about.forEach { CoQuiet(it) }
}
