package com.revenuechaser.v2.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.saveable.listSaver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.BiasAlignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.contract.RcColors
import com.revenuechaser.v2.repo.Feed
import com.revenuechaser.v2.repo.Quote
import com.revenuechaser.v2.repo.QuoteHub
import com.revenuechaser.v2.repo.TAILNET_OFF
import com.revenuechaser.v2.repo.TAILNET_SAID
import java.time.DayOfWeek
import java.time.Instant
import java.time.ZoneId
import kotlin.math.abs
import kotlin.math.roundToInt

private val NY = ZoneId.of("America/New_York")

/** US equity hours, 09:30-16:00 New York, Monday to Friday. The door names the holidays ([Feed.tradingDay]) and when
 * today ends ([Feed.closes]): 13:00 on a half day. */
fun marketOpen(ms: Long, closes: Long? = null): Boolean {
    if (closes != null && ms >= closes * 1000) return false
    val t = Instant.ofEpochMilli(ms).atZone(NY)
    if (t.dayOfWeek == DayOfWeek.SATURDAY || t.dayOfWeek == DayOfWeek.SUNDAY) return false
    val minutes = t.hour * 60 + t.minute
    return minutes >= 9 * 60 + 30 && minutes < 16 * 60
}

/** The one line above the table: what the feed is doing, in words a glance can take. */
fun feedLine(feed: Feed, reached: Boolean, open: Boolean, lastMs: Long?, nowMs: Long): Pair<String, String> {
    if (!reached) return "muted" to "Connecting to the live feed"
    if (feed.state == TAILNET_OFF) return "amber" to TAILNET_SAID
    if (feed.state == "down") {
        val since = feed.since.toDoubleOrNull() ?: 0.0
        // A clock time without its day, as the web says it.
        val text = "Feed down" + (if (since > 0) " since ${amsterdamClock((since * 1000).toLong())}" else "") + if (feed.lastError.isNotEmpty()) " · ${feed.lastError}" else ""
        return "amber" to text
    }
    if (feed.state == "stale") return "amber" to "Feed stale · the ingest stopped answering"
    if (!open) {
        return "muted" to if (lastMs == null) "Market closed"
        else "Market closed · last quote ${stamp(lastMs, nowMs)}"
    }
    return "pos" to "Live · ${feed.linesUsed.ifEmpty { "0" }} lines"
}

/** Why the opened ticker has no figures while the feed is not live. */
fun feedAway(feed: Feed): String =
    if (feed.state == TAILNET_OFF) "$TAILNET_SAID." else "the live feed is not running." + if (feed.lastError.isEmpty()) "" else " (${feed.lastError})"

/** The quote's age in seconds under a minute, else its Amsterdam time, with the day for an older session. */
fun quoteTime(tsSeconds: Double, nowMs: Long): String {
    val raw = nowMs / 1000.0 - tsSeconds
    val ageS = maxOf(0L, Math.floor(raw + 0.5).toLong())
    return if (ageS < 60) "${ageS}s" else stamp((tsSeconds * 1000).toLong(), nowMs)
}

/** The watch lists the Live page offers: only lists with tickers. */
fun liveLists(lists: List<WatchList>?): List<WatchList> =
    lists.orEmpty().filter { it.tickers.isNotEmpty() }

/** The picked list when it still has tickers, else the first one. */
fun liveListId(lists: List<WatchList>?, picked: String?): String? {
    val own = liveLists(lists)
    return own.firstOrNull { it.id == picked }?.id ?: own.firstOrNull()?.id
}

/** What the door accepts as a ticker (`v2/live/wants.py` `KEY`). */
private val TICKER = Regex("[A-Za-z0-9][A-Za-z0-9._-]{0,63}")

/** The ticker of a typed line, or null where it is none. */
fun typedTicker(text: String): String? = text.trim().takeIf { TICKER.matches(it) }?.uppercase()

/** Why a ticker has no live quote, in two lines, as a cell holds no more beside each other. What is not the ingest's own reason is IBKR's refusal. */
fun notLiveText(why: String): String = "not live\n" + (if (why.contains("cap")) "line cap" else if (why.contains("options flow")) "options flow" else "IBKR refused")

/** The opened ticker and what the ingest sent for it. A new ticker starts empty, so one name's bars never stand under another's title. */
class LiveUiState {
    var sym by mutableStateOf<String?>(null)
        private set
    var flowOn by mutableStateOf(false)
        private set
    var bars by mutableStateOf<Bars?>(null)
    var table by mutableStateOf<FlowTable?>(null)
    /** One bar size and one set of indicators for every ticker. */
    var choice by mutableStateOf(LiveChoice())
    /** What the door can calculate; null until it said so, and then the chart offers no choice. */
    var registry by mutableStateOf<IndicatorRegistry?>(null)
    /** Why the door does not take [choice]. */
    var refused by mutableStateOf<String?>(null)
    /** The stored daily prices could not be read. */
    var unread by mutableStateOf(false)
    /** The option flow stays chosen for the next ticker, as on the web. */
    fun open(ticker: String?) {
        if (ticker != sym) { bars = null; table = null }
        sym = ticker
    }

    /** What was said of the choice before goes, and its chart too when [next] is read elsewhere, which may have no answer:
     * days come from the prices store, minutes from the ingest. */
    fun follow(next: LiveChoice) {
        refused = null
        unread = false
        if (bars?.byDay != (next.tf == DAY_BAR)) bars = null
    }

    /** Switched off, its figures go: the server's sums start again with the next look. */
    fun showFlow(on: Boolean) {
        if (!on) table = null
        flowOn = on
    }

    companion object {
        /** What is open outlives a turn of the phone; its figures come with the next answer. */
        val Saver = listSaver<LiveUiState, Any?>({ listOf(it.sym, it.flowOn, it.choice.query) }) { (sym, flow, chart) ->
            LiveUiState().apply { open(sym as String?); showFlow(flow == true); choice = choiceOf(chart as String?) }
        }
    }
}

/** One watch list with its prices as the ingest sees them. A press on a row opens its chart, and from there
 * its option flow; the mark left of the ticker opens the lists it is on. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun LiveScreen(
    lists: List<WatchList>?,
    listId: String?,
    nowMs: Long,
    ui: LiveUiState = remember { LiveUiState() },
    onTick: (String, String, Boolean, (Result<Boolean>) -> Unit) -> Unit = { _, _, _, _ -> },
    onPick: (String) -> Unit,
) {
    val c = LocalRc.current
    val feed by QuoteHub.feed.collectAsState()
    val reached by QuoteHub.reached.collectAsState()
    val own = remember(lists) { liveLists(lists) }
    val current = own.firstOrNull { it.id == listId } ?: own.firstOrNull()
    val tickers = current?.tickers.orEmpty()
    val lastMs = tickers.mapNotNull { QuoteHub.currentQuote(it)?.ts }.maxOrNull()?.let { Math.floor(it * 1000.0).toLong() }
    val open = marketOpen(nowMs, feed.closes) && feed.tradingDay
    val live = open && feed.state == "live"   // a price is marked live only while the feed is
    val (tone, text) = feedLine(feed, reached, open, lastMs, nowMs)
    var watchFor by remember { mutableStateOf<String?>(null) }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Live", color = c.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
            if (own.isEmpty()) {
                Text("No watch lists", color = c.muted, fontSize = 12.sp)
            } else {
                var menu by remember { mutableStateOf(false) }
                Box {
                    RcButton("${current?.name ?: ""} ▾", { menu = true })
                    DropdownMenu(expanded = menu, onDismissRequest = { menu = false }, containerColor = c.card) {
                        own.forEach { l ->
                            DropdownMenuItem(
                                text = { Text(l.name, color = if (l.id == current?.id) c.accent else c.fg, fontSize = 12.5.sp) },
                                onClick = { menu = false; onPick(l.id) },
                            )
                        }
                    }
                }
            }
            var typed by remember { mutableStateOf("") }
            fun openTyped() { typedTicker(typed)?.let { ui.open(it); typed = "" } }
            RcInput(typed, "Open ticker", { typed = it }, Modifier.weight(1f), onDone = ::openTyped)
            RcButton("Open", ::openTyped, enabled = typedTicker(typed) != null)
        }
        Box(
            Modifier.clip(RoundedCornerShape(999.dp)).background(if (tone == "amber") c.amberSoft else c.card)
                .border(1.dp, c.border, RoundedCornerShape(999.dp)).padding(horizontal = 8.dp, vertical = 2.dp),
        ) {
            Text(text, color = when (tone) { "amber" -> c.amber; "pos" -> c.pos; else -> c.muted }, fontSize = 11.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }

        if (tickers.isEmpty() && lists != null) RcNotice("No watch list has a ticker yet. Any ticker opens from the box above.")
        else Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(c.card)) {
            Row(Modifier.fillMaxWidth().height(28.dp).padding(horizontal = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Cell(1.35f, Place.Left) { HeadCell("Ticker") }
                Cell(1.05f, Place.Middle) { HeadCell("Last $") }
                Cell(1f, Place.Middle) { HeadCell("Bid, ask") }
                Cell(1.15f, Place.Middle) { HeadCell("Vol") }
                Cell(1.35f, Place.Right) { HeadCell("Quote") }
            }
            HorizontalDivider(color = c.border)
            tickers.forEach { sym ->
                key(sym) {
                    LiveRow(sym, feed.notLive[sym], nowMs, live, sym == ui.sym, onOpen = { ui.open(sym) }, onLists = { watchFor = sym })
                    HorizontalDivider(color = c.border)
                }
            }
        }

        Text(
            "Prices from IBKR snapshots, about one a second. A board price carries its own as-of date. Press a row for its chart.",
            color = c.muted, fontSize = 11.sp, modifier = Modifier.padding(horizontal = 4.dp),
        )
    }

    ui.sym?.let { sym ->
        ModalBottomSheet(onDismissRequest = { ui.open(null) }, containerColor = c.card) { LivePane(sym, ui, feed, reached, live, nowMs) }
    }
    watchFor?.let { sym ->
        ModalBottomSheet(onDismissRequest = { watchFor = null }, containerColor = c.card) {
            RcWatchListSheet(sym, lists.orEmpty(), onTick, onClose = { watchFor = null })
        }
    }
}

@Composable
private fun HeadCell(label: String) {
    Text(label, color = LocalRc.current.muted, fontSize = 11.sp, maxLines = 1)
}

/** The quote's own mark: live with its age, the time of the last one, or why the ticker has none: in short in a row, in
 * full ([whole]) at the opened ticker. */
@Composable
private fun QuoteMark(q: Quote?, why: String?, nowMs: Long, live: Boolean, whole: Boolean = false) {
    val c = LocalRc.current
    val now = live && q != null && sameSession((q.ts * 1000).toLong(), nowMs)
    val short = why != null && !whole
    Text(
        if (why != null) (if (whole) "not live: $why" else notLiveText(why)) else if (q == null) DASH else (if (now) "live · " else "") + quoteTime(q.ts, nowMs),
        color = if (now && why == null) c.pos else c.muted, fontSize = if (short) 11.sp else 11.5.sp, lineHeight = if (short) 14.sp else TextUnit.Unspecified, textAlign = if (whole) null else TextAlign.End,
        style = Tabular, maxLines = if (whole) 3 else if (short) 2 else 1, overflow = TextOverflow.Ellipsis,
    )
}

@Composable
private fun LiveRow(sym: String, why: String?, nowMs: Long, live: Boolean, chosen: Boolean, onOpen: () -> Unit, onLists: () -> Unit) {
    val c = LocalRc.current
    val flow = remember(sym) { QuoteHub.quote(sym) }
    val q by flow.collectAsState()
    fun figure(v: Double?) = v?.let { priceText(it, "", null) } ?: DASH
    Row(
        Modifier.fillMaxWidth().height(36.dp).background(if (chosen) c.accentSoft else c.card).clickable(onClickLabel = "Open the chart", onClick = onOpen).padding(horizontal = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Cell(1.35f, Place.Left) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                RcSymbolTile(sym, onList = true, onOpen = onLists)
                Text(sym, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, style = Tabular, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
        Cell(1.05f, Place.Middle) { Text(figure(q?.last), color = c.fg, fontSize = 12.5.sp, style = Tabular, maxLines = 1) }
        Cell(1f, Place.Middle) {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Text(figure(q?.bid), color = c.fg, fontSize = 11.sp, lineHeight = 14.sp, style = Tabular, maxLines = 1)
                Text(figure(q?.ask), color = c.fg, fontSize = 11.sp, lineHeight = 14.sp, style = Tabular, maxLines = 1)
            }
        }
        Cell(1.15f, Place.Middle) { Text(q?.vol?.let { fixed(it, 0, grouped = true) } ?: DASH, color = c.fg, fontSize = 11.5.sp, style = Tabular, maxLines = 1) }
        Cell(1.35f, Place.Right) { QuoteMark(q, why, nowMs, live) }
    }
}

// ── the opened ticker ──

private const val COMPACT = "Compact"
private const val EXPANDED = "Expanded"

/** The opened ticker: its price, its candles with the indicators chosen, and under them its option flow once asked for. */
@Composable
fun LivePane(sym: String, ui: LiveUiState, feed: Feed, reached: Boolean, live: Boolean, nowMs: Long) {
    val c = LocalRc.current
    val quotes = remember(sym) { QuoteHub.quote(sym) }
    val q by quotes.collectAsState()
    var size by rememberSaveable { mutableStateOf(COMPACT) }
    val bars = ui.bars
    // The words follow the chart that is drawn, which may still be the bar size before.
    val byDay = bars?.byDay ?: (ui.choice.tf == DAY_BAR)
    val why = if (byDay) bars?.error else feed.notLive[sym] ?: bars?.error
    val feedOff = reached && feed.state != "live"
    Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 12.dp).padding(bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(sym, color = c.bright, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
            Text(q?.last?.let { priceText(it, "$", null) } ?: DASH, color = c.fg, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
            Box(Modifier.weight(1f)) { QuoteMark(q, feed.notLive[sym], nowMs, live, whole = true) }
            RcToggle("Options flow", ui.flowOn) { ui.showFlow(!ui.flowOn) }
        }
        CoQuiet(if (byDay) "The sessions of the stored daily prices, a day a candle. A session is stored about 13:00 the day after." else "Trades, ${bars?.tf?.takeIf { it > 1 }?.let { "$it minutes a candle" } ?: "minute by minute"}, as IBKR streams them. Up to four tickers are charted at once.")
        RcSegmented(listOf(COMPACT to COMPACT, EXPANDED to EXPANDED), size, Modifier) { size = it }
        ui.registry?.let { registry ->
            var menu by rememberSaveable { mutableStateOf(false) }
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                RcSegmented(registry.sizes.map { "$it" to sizeName(it) }, "${ui.choice.tf}", Modifier.weight(1f)) { ui.choice = ui.choice.copy(tf = it.toInt()) }
                RcToggle("Indicators" + if (ui.choice.ind.isEmpty()) "" else " ${ui.choice.ind.size}", menu) { menu = !menu }
            }
            if (menu) IndicatorMenu(registry, ui.choice.ind) { ui.choice = ui.choice.copy(ind = it) }
        }
        ui.refused?.let { RcBanner("The door does not take this choice, so the chart does not follow it: $it", c.amber, c.amberSoft) }
        if (ui.unread) RcBanner("The stored daily prices could not be read. They are asked for again each minute.", c.amber, c.amberSoft)
        bars?.newest?.takeIf { bars.t.isNotEmpty() && bars.t.last() < it }?.let {
            RcBanner("The stored prices of $sym end on ${sessionDay(bars.t.last())}; those of other tickers go on to ${sessionDay(it)}.", c.amber, c.amberSoft)
        }
        when {
            bars != null && bars.t.isNotEmpty() -> CandleChart(sym, bars, bars.forming(nowMs), if (size == EXPANDED) 420.dp else 240.dp, ui.registry)
            why != null -> RcNotice(if (byDay) "No daily candles for $sym: $why" else "IBKR gives no minute bars for $sym: $why")
            byDay -> if (!ui.unread && ui.refused == null) { CoQuiet("Reading the daily prices of $sym"); RcSkeletonRows(listOf(1f), 4) }
            feedOff -> RcNotice("No minute bars for $sym yet: ${feedAway(feed)}")
            ui.refused != null -> Unit // the banner says it: nothing is on its way
            else -> { CoQuiet("Waiting for the first bars of $sym"); RcSkeletonRows(listOf(1f), 4) }
        }
        if (byDay) CoQuiet("Stored daily prices · ${bars?.t?.lastOrNull()?.let { "as of ${sessionDay(it)}" } ?: "no candles yet"} · split-adjusted")
        else CoQuiet("IBKR · ${bars?.takeIf { it.t.isNotEmpty() }?.let { "as of ${stamp((it.ts * 1000).toLong(), nowMs)}" } ?: "no bars yet"} · live, unsettled")
        if (ui.flowOn) FlowPanel(sym, ui.table, feed, feedOff, nowMs)
    }
}

/** A candle's share of the width: its body and wick are apart from here on; the minutes before are a drag away. */
private val BAR = 4.dp
/** Fewer candles than fit (ten days of 60 minutes are 70) widen up to this. */
private val WIDEST_BAR = 14.dp

/** An indicator's own pane adds this to the chart, so the candles keep their height (contract §10). */
private val OWN_PANE = 72.dp

/** An indicator's lines over the bars [shown], [bar] px each. What is not settled yet, and the running candle's point, is
 * muted; a histogram stands on zero, green over it and red under it. */
private fun DrawScope.drawIndicator(x: Indicator, tone: Color, c: RcColors, shown: IntRange, bar: Float, running: Int?, y: (Double) -> Float) {
    x.lines.forEach { line ->
        val settled = Path()
        val grey = Path()
        var on: Path? = null
        var before = Offset.Zero
        shown.forEachIndexed { n, i ->
            val v = line.v.getOrNull(i)
            val muted = i < x.from || i == running
            val at = Offset((n + 0.5f) * bar, if (v == null) 0f else y(v))
            when {
                v == null -> on = null
                line.kind == "hist" -> drawRect(if (muted) c.muted else if (v >= 0) c.pos else c.neg, Offset(n * bar + bar * 0.1f, minOf(at.y, y(0.0))), Size(bar * 0.8f, maxOf(abs(at.y - y(0.0)), 1f)))
                else -> {
                    val path = if (muted) grey else settled
                    // One path as long as the colour holds, so a dash runs on; another colour goes on from the last point.
                    if (on !== path) (if (on == null) at else before).let { path.moveTo(it.x, it.y) }
                    path.lineTo(at.x, at.y)
                    on = path
                    before = at
                }
            }
        }
        val stroke = Stroke(1.2.dp.toPx(), pathEffect = if (line.kind == "dashed") PathEffect.dashPathEffect(floatArrayOf(4.dp.toPx(), 3.dp.toPx())) else null)
        drawPath(settled, tone, style = stroke)
        drawPath(grey, c.muted, style = stroke)
    }
}

/** Candles over their volume, the indicators over them and in panes of their own under them, on one time axis. Drag for the
 * earlier ones, press for one candle's figures. */
@Composable
private fun CandleChart(sym: String, b: Bars, forming: Boolean, height: Dp, registry: IndicatorRegistry?) {
    val c = LocalRc.current
    // The candle at the right edge; null follows the newest. Another bar size starts at its newest again.
    var end by remember(sym, b.tf) { mutableStateOf<Long?>(null) }
    var pressed by remember(sym, b.tf) { mutableStateOf<Long?>(null) }
    val over = b.ind.withIndex().filter { !it.value.own }
    val under = b.ind.withIndex().filter { it.value.own }
    val one = if (b.tf == 1) "minute" else if (b.byDay) "day" else "candle"
    val newest by rememberUpdatedState(b)
    val at = pressed?.let { b.t.indexOf(it) }?.takeIf { it >= 0 }
    BoxWithConstraints(Modifier.fillMaxWidth()) {
        val plot = maxWidth - 50.dp
        val fit = (plot / BAR).toInt().coerceAtLeast(10)
        val shown = barsShown(b, end, fit)
        val wide = if (shown.count() < fit) minOf(plot / shown.count(), WIDEST_BAR) else BAR
        // The scale takes the lines in: a Bollinger band lies outside the candles.
        val lines = over.flatMap { x -> x.value.lines.flatMap { line -> shown.mapNotNull { line.v.getOrNull(it) } } }
        val high = maxOf(shown.maxOf { b.h[it] }, lines.maxOrNull() ?: Double.NEGATIVE_INFINITY)
        val low = minOf(shown.minOf { b.l[it] }, lines.minOrNull() ?: Double.POSITIVE_INFINITY)
        val most = shown.maxOf { b.v[it] }
        fun move(from: IntRange, by: Int) {
            val t = newest.t
            val to = (from.last + by).coerceIn(minOf(fit, t.size) - 1, t.lastIndex)
            end = if (to == t.lastIndex) null else t[to]
        }
        fun step(by: Int): Boolean { pressed = b.t[((at ?: if (by > 0) shown.first - 1 else shown.last + 1) + by).coerceIn(shown)]; return true }
        Column {
            Row(Modifier.fillMaxWidth().height(height + OWN_PANE * under.size), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Canvas(
                    Modifier.weight(1f).fillMaxHeight().clipToBounds().semantics {
                        contentDescription = "$sym, ${if (b.byDay) "daily" else if (b.tf == 1) "one-minute" else "${b.tf}-minute"} candles and volume, ${barTime(b, shown.first)} to ${barTime(b, shown.last)}"
                        at?.let { stateDescription = listOf(barSaid(b, it, forming)).plus(b.ind.map { x -> "${x.label}: ${indicatorSaid(x, it)}." }).joinToString(" ") }
                        customActions = listOf(
                            CustomAccessibilityAction("Next $one") { step(1) }, CustomAccessibilityAction("Previous $one") { step(-1) },
                            CustomAccessibilityAction("Earlier ${one}s") { move(shown, -fit / 2); true }, CustomAccessibilityAction("Later ${one}s") { move(shown, fit / 2); true },
                        )
                    }.pointerInput(sym, fit, b.tf, wide) {
                        val bar = wide.toPx()
                        var from = shown
                        var gone = 0f
                        detectHorizontalDragGestures(onDragStart = { from = barsShown(newest, end, fit); gone = 0f }) { change, by ->
                            change.consume()
                            gone += by
                            move(from, -(gone / bar).roundToInt())
                        }
                    }.pointerInput(sym, fit, b.tf, wide) {
                        val bar = wide.toPx()
                        detectTapGestures { tap ->
                            val seen = barsShown(newest, end, fit)
                            val t = newest.t.getOrNull(seen.first + (tap.x / bar).toInt())?.takeIf { it <= newest.t[seen.last] }
                            pressed = t.takeIf { it != pressed }
                        }
                    },
                ) {
                    val bar = wide.toPx()
                    val pane = OWN_PANE.toPx()
                    val floor = size.height - pane * under.size
                    val prices = floor * 0.74f
                    val running = b.t.lastIndex.takeIf { forming }
                    val span = (high - low).takeIf { it > 0 } ?: 1.0
                    fun y(v: Double) = ((high - v) / span * prices).toFloat()
                    for (i in 0..2) drawLine(c.border, Offset(0f, prices * i / 2), Offset(size.width, prices * i / 2), 1f)
                    shown.forEachIndexed { n, i ->
                        val x = n * bar
                        val tone = if (i == b.t.lastIndex && forming) c.muted else if (b.c[i] >= b.o[i]) c.pos else c.neg
                        drawRect(tone, Offset(x + bar * 0.4f, y(b.h[i])), Size(bar * 0.2f, maxOf(y(b.l[i]) - y(b.h[i]), 1f)))
                        val top = y(maxOf(b.o[i], b.c[i]))
                        drawRect(tone, Offset(x + bar * 0.1f, top), Size(bar * 0.8f, maxOf(y(minOf(b.o[i], b.c[i])) - top, 1f)))
                        val tall = if (most > 0) (b.v[i] / most * floor * 0.22f).toFloat() else 0f
                        drawRect(tone, Offset(x + bar * 0.1f, floor - tall), Size(bar * 0.8f, tall))
                    }
                    over.forEach { (place, x) -> drawIndicator(x, c.line(place), c, shown, bar, running, ::y) }
                    under.forEachIndexed { n, (place, x) ->
                        val top = floor + pane * n + 4.dp.toPx()
                        val tall = pane - 8.dp.toPx()
                        val (from, to) = paneScale(x, shown)
                        fun at(v: Double) = top + ((to - v) / ((to - from).takeIf { it > 0 } ?: 1.0) * tall).toFloat()
                        drawLine(c.border, Offset(0f, floor + pane * n), Offset(size.width, floor + pane * n), 1f)
                        x.guides.filter { it in from..to }.forEach { drawLine(c.border, Offset(0f, at(it)), Offset(size.width, at(it)), 1f) }
                        drawIndicator(x, c.line(place), c, shown, bar, running, ::at)
                    }
                    at?.takeIf { it in shown }?.let { i -> ((i - shown.first + 0.5f) * bar).let { x -> drawLine(c.muted, Offset(x, 0f), Offset(x, size.height), 1.dp.toPx()) } }
                }
                Column(Modifier.width(44.dp).fillMaxHeight()) {
                    Column(Modifier.height(height * 0.74f), verticalArrangement = Arrangement.SpaceBetween) {
                        listOf(high, (high + low) / 2, low).distinct().forEach { AxisText(priceText(it, "", null)) }
                    }
                    Box(Modifier.height(height * 0.26f), contentAlignment = Alignment.TopStart) { AxisText(contracts(most)) }
                    under.forEach { (_, x) ->
                        val (from, to) = paneScale(x, shown)
                        Column(Modifier.height(OWN_PANE).padding(vertical = 4.dp), verticalArrangement = Arrangement.SpaceBetween) {
                            listOf(to, from).distinct().forEach { AxisText(threeDigits(it)) }
                        }
                    }
                }
            }
            // As wide as the candles, so a time stands under its own; under a few candles only the first has room.
            val across = if (shown.count() < fit) wide * shown.count() else plot
            Row(Modifier.width(maxOf(across, 80.dp)), horizontalArrangement = Arrangement.SpaceBetween) {
                barTicks(b, shown).take(if (across < 160.dp) 1 else 3).forEach { Text(it, color = c.muted, fontSize = 11.sp, style = Tabular) }
            }
        }
    }
    if (end != null) RcButton("To the newest $one", { end = null })
    Text(barSaid(b, at ?: b.t.lastIndex, forming), color = c.fg, fontSize = 12.sp, lineHeight = 16.sp, style = Tabular)
    // The legend: every indicator's numbers at the pressed candle, else at the last one.
    b.ind.forEachIndexed { place, x ->
        Row(Modifier.fillMaxWidth().semantics(mergeDescendants = true) {}, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Swatch(c.line(place))
            Text(x.label, color = c.muted, fontSize = 12.sp, lineHeight = 16.sp, maxLines = 1)
            Text(indicatorSaid(x, at ?: b.t.lastIndex), Modifier.weight(1f), color = c.fg, fontSize = 12.sp, lineHeight = 16.sp, style = Tabular)
        }
    }
    CoQuiet("Green closed at or over its open, red under it${if (forming) ", grey is still running" else ""}. " + if (b.byDay) "Adjusted for splits and not for dividends, at most the last 800 sessions (drag for the earlier ones); volume below. The session of today is not in it." else "${if (b.tf == 1) "" else "${b.tf}-minute candles, made at the door from one-minute trades. "}Regular hours, ${if (b.tf == 1) "the last 800 minutes" else "ten days"} (drag for the earlier ones), Amsterdam time; volume below. A finished minute can still differ from IBKR's settled figure until the chart is opened again.")
    if (b.ind.isNotEmpty()) {
        val rules = b.ind.mapNotNull { registry?.row(it.key) }.distinct().joinToString(" ") { "${it.label}: ${it.rule}." }
        CoQuiet("$rules Grey: not settled yet${if (b.byDay) "" else ", or the candle still running"}.".trim())
    }
}

@Composable
private fun AxisText(text: String) = Text(text, color = LocalRc.current.muted, fontSize = 11.sp, style = Tabular, maxLines = 1)

/** The option flow of the opened ticker: one expiry at a time, calls left and puts right. */
@Composable
private fun FlowPanel(sym: String, table: FlowTable?, feed: Feed, feedOff: Boolean, nowMs: Long) {
    val c = LocalRc.current
    val flow = table?.flow
    var picked by remember(sym) { mutableStateOf<String?>(null) }
    val days = remember(flow) { flow?.let(::expiries).orEmpty() }
    val exp = picked?.takeIf { it in days } ?: days.firstOrNull()
    SheetTitle("Options flow${flow?.let { " · ${it.contracts.size}" } ?: ""}")
    if (flow != null && exp != null) flowBanner(flow, feedOff, nowMs, feed.state == TAILNET_OFF)?.let { (said, old) -> RcBanner(said, if (old) c.amber else c.sky, if (old) c.amberSoft else c.card2) }
    flow?.error?.let { RcNotice("IBKR gives no option figures for $sym now: $it") }
    when {
        flow != null && exp != null -> {
            flowGaps(flow).takeIf { it.isNotEmpty() }?.let { RcNotice(it) }
            if (days.size > 1) RcSegmented(days.map { it to expiryDay(it) }, exp, Modifier) { picked = it }
            else Text("Expiry ${expiryDay(exp)}", color = c.fg, fontSize = 12.sp)
            val five = fiveLabel(table, exp)
            FlowLine("Calls and puts in dollars: the last five minutes ($five), then today", { FlowText("Calls $", five, it, true) }, { FlowText("Calls $", "today", it, true) }, { FlowText("Strike", "", it, true) }, { FlowText("Puts $", "today", it, true) }, { FlowText("Puts $", five, it, true) })
            remember(flow, exp) { strikes(flow, exp) }.forEach { row ->
                HorizontalDivider(color = c.border)
                val strike = fixed(row.strike, if (row.strike == Math.rint(row.strike)) 0 else 2, grouped = true)
                val cells = listOf(lastFive(row.call), wholeDay(row.call), wholeDay(row.put), lastFive(row.put))
                val said = cells.map { if (it.figure == DASH) "none" else "${it.figure} ${it.detail}".trim() }
                FlowLine(
                    "Strike $strike. Calls: $five ${said[0]}, today ${said[1]}. Puts: today ${said[2]}, $five ${said[3]}",
                    { FlowText(cells[0], it) }, { FlowText(cells[1], it) }, { FlowText(strike, "", it, bold = true) }, { FlowText(cells[2], it) }, { FlowText(cells[3], it) },
                )
            }
        }
        flow?.error != null -> Unit
        flow != null && !flow.open -> RcNotice("Options are closed. The figures start when the US option market opens.")
        feedOff -> RcNotice("No option figures for $sym yet: ${feedAway(feed)}")
        else -> { CoQuiet("Waiting for the first option figures of $sym"); RcSkeletonRows(listOf(1f, 1f, 0.7f, 1f, 1f), 5) }
    }
    CoQuiet("The 10 strikes nearest the price in the 4 nearest expiries, not the whole chain. The day's premium is volume times the average price; \"partial\" is only what traded while this was open. No single prints, sweeps or blocks. Ask or bid is an estimate: above or below the midpoint. Under today, a dash above a number of contracts fills at that contract's next trade. Most watch list prices pause while this is on screen; they return soon after.")
    CoQuiet("IBKR · ${flow?.let { "as of ${stamp((it.ts * 1000).toLong(), nowMs)}" } ?: "no figures yet"} · live, batched")
}

@Composable
private fun FlowLine(said: String, vararg cells: @Composable (Alignment.Horizontal) -> Unit) = Row(Modifier.fillMaxWidth().heightIn(min = 36.dp).semantics(mergeDescendants = true) { contentDescription = said }, verticalAlignment = Alignment.CenterVertically) {
    cells.forEachIndexed { i, cell ->
        val side = if (i == 0) Alignment.Start else if (i == cells.lastIndex) Alignment.End else Alignment.CenterHorizontally
        Box(Modifier.weight(if (i == 2) 0.7f else if (side == Alignment.CenterHorizontally) 0.9f else 1.25f), contentAlignment = BiasAlignment(if (i == 0) -1f else if (i == cells.lastIndex) 1f else 0f, 0f)) { cell(side) }
    }
}

@Composable
private fun FlowText(cell: FlowCell, side: Alignment.Horizontal) = FlowText(cell.figure, cell.detail, side)

@Composable
private fun FlowText(figure: String, detail: String, side: Alignment.Horizontal, head: Boolean = false, bold: Boolean = false) {
    val c = LocalRc.current
    Column(horizontalAlignment = side) {
        Text(figure, color = if (head) c.muted else c.fg, fontSize = if (head) 11.sp else 12.5.sp, lineHeight = 15.sp, fontWeight = if (bold) FontWeight.SemiBold else FontWeight.Normal, style = Tabular, maxLines = 1)
        if (detail.isNotEmpty()) Text(detail, color = c.muted, fontSize = 10.5.sp, lineHeight = 13.sp, style = Tabular, maxLines = 1)
    }
}
