package com.revenuechaser.v2.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlin.math.abs
import kotlin.math.pow

/** One row of the SEC 13F board opened (`Detail.tsx`): v1's figures, charts, quarters, filer breaks and live extras. */
@Composable
fun F13DetailSheet(ticker: String, opened: F13Open?, beside: F13Beside?, head: F13Head, onList: Boolean, onAgain: () -> Unit, onWatch: () -> Unit) {
    val c = LocalRc.current
    val d = opened?.detail
    Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 12.dp).padding(bottom = 16.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            RcSymbolTile(ticker, onList = onList, onOpen = onWatch)
            Text(ticker, color = c.bright, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
            Column(Modifier.weight(1f)) {
                Text(d?.name.orEmpty(), color = c.fg, fontSize = 12.5.sp)
                CoQuiet(d?.sector.orEmpty())
            }
        }
        when {
            opened == null -> CoQuiet("Loading $ticker…")
            opened.failed != null -> RcNotice("$ticker did not load (${opened.failed}).", "Try again", onAgain)
            d == null -> RcNotice("$ticker is not on this board: no 13F filer reported it.")
            else -> F13Detail(d, head)
        }
        if (d != null) when {
            beside == null -> CoQuiet("Loading owners, short pressure, swaps and options…")
            beside.sections == null -> RcNotice("Owners, short pressure, swaps and options did not load. Open the row again.")
            else -> beside.sections.forEach { F13Extra(it) }
        }
    }
}

@Composable
private fun F13Detail(d: F13Detail, head: F13Head) {
    val c = LocalRc.current
    val (period, stats) = remember(d, head) { f13Stats(d, head) }
    SheetTitle(if (period.isEmpty()) "Snapshot" else "Snapshot $period")
    stats.forEach { F13Line2(it.label, it.text, it.tone, it.note) }
    d.corrected.forEach { k ->
        SheetTitle(k.title)
        F13List(listOf("Filer", "As filed", "Used"), k.rows.map { (filer, filed, of, used) -> listOf(F13Item(filer), F13Item(filed, of), F13Item(used)) })
        CoQuiet(k.note)
    }
    val panels = remember(d, head) { f13Panels(d, head.mark) }
    var all by remember(d.ticker) { mutableStateOf(false) }
    if (d.series.labels.isEmpty()) CoQuiet("No series data.")
    else {
        (if (all) panels else listOf(panels.first(), panels.last())).forEach { F13Chart(it) }
        RcButton(if (all) "Show two charts" else "Show all ${panels.size} charts", { all = !all }, Modifier.padding(top = 8.dp))
    }
    SheetTitle("Shares per quarter")
    remember(d, head) { f13Quarters(d, head) }.forEach { F13Line2(it.label, it.change, it.tone, it.shares) }
    if (d.breaks.isNotEmpty()) {
        SheetTitle("⚠ Where the filer flow breaks")
        d.breaks.forEach { b ->
            Text(b.quarter, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 4.dp))
            b.lines.forEach { (line, filers) ->
                Text(line, color = c.fg, fontSize = 12.5.sp)
                filers.forEach { Text(it, color = c.muted, fontSize = 12.sp, modifier = Modifier.padding(start = 12.dp)) }
            }
        }
        CoQuiet("These filers are left out of the flow. Newest first; shares on today's basis.")
    }
}

/** A label, its figure, and under both what the figure is of. */
@Composable
internal fun F13Line2(label: String, text: String, tone: String, note: String) {
    val c = LocalRc.current
    Column(Modifier.fillMaxWidth().heightIn(min = 36.dp).padding(vertical = 6.dp), verticalArrangement = Arrangement.Center) {
        Row {
            Text(label, color = c.muted, fontSize = 12.sp, modifier = Modifier.weight(1f).alignByBaseline())
            Text(text, color = c.of(tone), fontSize = 13.sp, style = Tabular, modifier = Modifier.alignByBaseline())
        }
        if (note.isNotEmpty()) CoQuiet(note)
    }
    HorizontalDivider(color = c.border)
}

// ── a chart ──

private fun compact(v: Double): String {
    val (size, suffix) = listOf(1e12 to "T", 1e9 to "B", 1e6 to "M", 1e3 to "K").firstOrNull { abs(v) >= it.first } ?: (1.0 to "")
    val scaled = v / size
    return fixed(scaled, if (scaled == Math.rint(scaled) || abs(scaled) >= 100) 0 else 1) + suffix
}

/** Over a drawing, or the first line of a card that has its title: no band, because two drawings can stand beside each other. */
@Composable
internal fun ChartTitle(text: String) = Text(text, color = LocalRc.current.bright, fontSize = 14.sp, lineHeight = 18.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(top = 4.dp).semantics { heading() })

/** One of v1's panels: the newest number of each series, the drawing with the ends of its axis, and how it is counted. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun F13Chart(p: F13Panel, height: Dp = 110.dp) {
    val c = LocalRc.current
    val known = p.drawn.flatMap { it.filterNotNull() } + p.bands.flatMap { (it.low + it.high).filterNotNull() }
    ChartTitle(p.title)
    if (known.isEmpty()) return CoQuiet("No series data.")
    val colors = if (p.series.size <= 2) listOf(c.data1, c.data2) else listOf(c.c1, c.c2, c.c3, c.c4, c.c5, c.c6)
    // A press says the figures there; before it the last known one stands, as in the web's legend, where the axis has a newest.
    var pressed by remember(p) { mutableStateOf<Int?>(null) }
    /** What stands at a place, in words: each series, then each range. */
    fun figures(i: Int?): String {
        fun at(of: List<Double?>) = p.said(if (i == null) of.lastKnown() else of.getOrNull(i))
        return (p.series.map { (name, v) -> "$name ${p.saidAt(name, v, i)}" } + p.bands.map { "${it.name} ${at(it.low)} to ${at(it.high)}" }).joinToString()
    }
    val newest = p.across == null || p.across.at != null && !p.across.names
    FlowRow(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
        p.series.forEachIndexed { i, (name, values) ->
            val v = p.saidAt(name, values, pressed)
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                if (p.series.size > 1) Box(Modifier.size(8.dp).clip(RoundedCornerShape(2.dp)).background(colors[i % colors.size]))
                Text(if (pressed == null && !newest) name else if (name == p.title) v else "$name: $v", color = c.fg, fontSize = 12.sp, style = Tabular)
            }
        }
        p.bands.forEachIndexed { n, b ->
            fun at(of: List<Double?>) = p.said(pressed.let { if (it == null) of.lastKnown() else of.getOrNull(it) })
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                Box(Modifier.size(8.dp).clip(RoundedCornerShape(2.dp)).background(colors[0].copy(alpha = bandAlpha(n))))
                Text("${b.name}: ${at(b.low)} – ${at(b.high)}", color = c.fg, fontSize = 12.sp, style = Tabular)
            }
        }
    }
    // A bar's length is its number, so its axis starts at zero.
    // A line that never moves stands in the middle of its own.
    val flat = if (known.min() == known.max()) (abs(known.max()) * 0.05).takeIf { it > 0 } ?: 1.0 else 0.0
    // Calls above and puts below share one scale, and so do gains and losses per strike, so that zero is the middle line.
    val far = if (p.across?.mirrored == true || p.across != null && p.bars && known.min() < 0) known.maxOf(::abs).takeIf { it > 0 } ?: 1.0 else null
    // Points at the edge of the drawing would be cut in half.
    val room = if (p.points.isEmpty() && p.wedges.isEmpty()) flat else maxOf(flat, (known.max() - known.min()) * 0.05)
    val low = if (far != null) -far else if (p.bars || p.top != null) minOf(0.0, known.min()) else known.min() - room
    val high = far ?: p.top ?: if (!p.bars) known.max() + room else maxOf(0.0, known.max()).takeIf { it > low } ?: 1.0
    val about = "${p.title}, ${p.labels.first()} to ${p.labels.last()}" + if (newest) ", newest ${figures(null)}" else ""
    fun label(i: Int) = "${p.across?.unit ?: ""}${p.labels[i]}"
    fun move(by: Int): Boolean { pressed = ((pressed ?: if (by > 0) -1 else p.labels.size) + by).coerceIn(p.labels.indices); return true }
    Row(Modifier.fillMaxWidth().height(height).padding(top = 6.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        Canvas(
            Modifier.weight(1f).fillMaxHeight().clipToBounds().semantics {
                contentDescription = about
                pressed?.let { i -> stateDescription = "${label(i)}, ${figures(i)}" }
                customActions = listOf(CustomAccessibilityAction("Next point") { move(1) }, CustomAccessibilityAction("Previous point") { move(-1) })
            }.pointerInput(p) {
                detectTapGestures { at -> pressed = nearest(placesOf(p, size.width.toFloat()), at.x).takeIf { it != pressed } }
            },
        ) {
            val xs = placesOf(p, size.width)
            for (i in 0..2) drawLine(c.border, Offset(0f, size.height * i / 2), Offset(size.width, size.height * i / 2), 1f)
            if (low < 0 && high > 0) (size.height * high / (high - low)).toFloat().let { y -> drawLine(c.muted, Offset(0f, y), Offset(size.width, y), 1f) }
            p.bands.forEachIndexed { n, b -> band(b, xs, colors[0].copy(alpha = bandAlpha(n)), low, high) }
            // Bars of one place stand side by side, but for a mirrored pair: one is above the line and the other below.
            val beside = if (p.bars && !p.stacked && p.across?.mirrored == false) p.series.size else 1
            // A stack is drawn from its top part down, so that each lower one covers what it stands under.
            p.series.indices.let { if (p.stacked) it.reversed() else it.sortedBy { i -> p.series[i].first !in p.levels } }.forEach { i ->
                val name = p.series[i].first
                val values = p.drawn[i]
                fun top(v: Double) = (size.height * (1 - (v - low) / (high - low))).toFloat()
                if (name in p.levels) values.forEachIndexed { at, v -> if (v != null) drawLine(colors[i % colors.size], Offset(xs[at] - 7.dp.toPx(), top(v)), Offset(xs[at] + 7.dp.toPx(), top(v)), 2.5.dp.toPx()) }
                else if (name in p.points) values.forEachIndexed { at, v -> if (v != null) drawCircle(colors[i % colors.size], 2.5.dp.toPx(), Offset(xs[at], top(v))) }
                else if (name in p.wedges) values.forEachIndexed { at, v -> if (v != null) wedge(Offset(xs[at], top(v)), p.wedges.getValue(name), colors[i % colors.size]) }
                else if (name in p.dashed) dashedLine(values, xs, colors[i % colors.size], ::top)
                else series(values, xs, colors[i % colors.size], p.bars, p.partialFrom, low, high, if (beside == 1) 0 else i, beside, p.joined, parted = p.dashed.isNotEmpty())
            }
            p.across?.marker?.let { (at, _) -> ((at + 0.5) * size.width / p.labels.size).toFloat().let { x -> drawLine(c.amber, Offset(x, 0f), Offset(x, size.height), 1.5.dp.toPx()) } }
            pressed?.let { drawLine(c.muted, Offset(xs[it], 0f), Offset(xs[it], size.height), 1.dp.toPx()) }
        }
        Column(Modifier.width(44.letters).fillMaxHeight(), verticalArrangement = Arrangement.SpaceBetween) {
            // Below a tenth the short form would say 0.0 three times.
            val small = maxOf(abs(high), abs(low)) < 0.1
            listOf(high, (high + low) / 2, low).forEach { Text((if (p.doubling) fixed(2.0.pow(it), 1) else if (small) fixed(it, p.decimals) else compact(if (p.across?.mirrored == true) abs(it) else it)) + if (p.unit == F13Unit.Percent) "%" else "", color = c.muted, fontSize = 11.sp, style = Tabular, maxLines = 1) }
        }
    }
    // The pressed place stands between the ends of the axis, so that the chart does not move under the finger.
    Row(Modifier.fillMaxWidth().padding(end = 50.dp, bottom = 4.dp), horizontalArrangement = Arrangement.SpaceBetween) {
        val ticks = p.across?.ticks ?: listOf(0, p.labels.size / 2, p.labels.size - 1).distinct().map { p.labels[it] }
        val said = pressed?.let(::label)
        (if (said == null) ticks else listOf(ticks.first(), said, ticks.last())).forEachIndexed { i, tick ->
            val on = said != null && i == 1
            Text(tick, color = if (on) c.bright else c.muted, fontSize = 11.sp, fontWeight = if (on) FontWeight.SemiBold else FontWeight.Normal, style = Tabular)
        }
    }
    p.across?.marker?.let { (_, said) -> CoQuiet("▏$said", c.amber) }
    if (p.method.isNotEmpty()) CoQuiet(p.method)
}

/** Where each point stands across [width]: in the middle of its own share, or by its value on an axis of numbers. */
internal fun placesOf(p: F13Panel, width: Float): List<Float> {
    val at = p.across?.at ?: return p.labels.indices.map { width / p.labels.size * (it + 0.5f) }
    val span = (at.last() - at.first()).takeIf { it > 0 } ?: 1.0
    // The first and the last point stand a little inside, so that their dots are whole.
    return at.map { (width * (0.02 + 0.96 * (it - at.first()) / span)).toFloat() }
}

internal fun nearest(places: List<Float>, x: Float): Int? = places.indices.minByOrNull { abs(places[it] - x) }
private fun List<Double?>.lastKnown() = lastOrNull { it != null }

/** The widest range is the faintest. */
private fun bandAlpha(n: Int) = if (n == 0) 0.18f else 0.34f

private fun DrawScope.band(b: F13Band, xs: List<Float>, color: Color, low: Double, high: Double) {
    fun y(v: Double) = (size.height * (1 - (v - low) / (high - low))).toFloat()
    val at = xs.indices.filter { b.low.getOrNull(it) != null && b.high.getOrNull(it) != null }
    // One place alone has no width: its range stands as a bar.
    if (at.size == 1) return drawLine(color, Offset(xs[at[0]], y(b.high[at[0]]!!)), Offset(xs[at[0]], y(b.low[at[0]]!!)), 8.dp.toPx())
    if (at.isEmpty()) return
    drawPath(Path().apply {
        at.forEachIndexed { n, i -> if (n == 0) moveTo(xs[i], y(b.high[i]!!)) else lineTo(xs[i], y(b.high[i]!!)) }
        at.asReversed().forEach { lineTo(xs[it], y(b.low[it]!!)) }
        close()
    }, color)
}

private fun DrawScope.wedge(tip: Offset, up: Boolean, color: Color) {
    val wide = 4.5.dp.toPx()
    val base = tip.y + (if (up) 8 else -8).dp.toPx()
    // The first and the last day stand on the edge of the drawing: their marks move in, so that they are whole.
    val x = tip.x.coerceIn(wide, maxOf(wide, size.width - wide))
    drawPath(Path().apply { moveTo(x, tip.y); lineTo(x - wide, base); lineTo(x + wide, base); close() }, color)
}

/** One path, not a line per step: a dash that starts anew at every close point looks solid. */
private fun DrawScope.dashedLine(values: List<Double?>, xs: List<Float>, color: Color, y: (Double) -> Float) {
    val path = Path()
    values.forEachIndexed { i, v -> if (v != null) { if (values.getOrNull(i - 1) == null) path.moveTo(xs[i], y(v)) else path.lineTo(xs[i], y(v)) } }
    drawPath(path, color, style = Stroke(2.dp.toPx(), pathEffect = PathEffect.dashPathEffect(floatArrayOf(4.dp.toPx(), 4.dp.toPx()))))
}

private fun DrawScope.series(values: List<Double?>, xs: List<Float>, color: Color, bars: Boolean, partialFrom: Int?, low: Double, high: Double, nth: Int, beside: Int, joined: Boolean = false, parted: Boolean = false) {
    val step = size.width / values.size
    val stroke = 2.dp.toPx()
    fun y(v: Double) = (size.height * (1 - (v - low) / (high - low))).toFloat()
    values.forEachIndexed { i, v ->
        if (v == null) return@forEachIndexed
        val arriving = partialFrom != null && i >= partialFrom
        val x = xs.getOrNull(i) ?: return@forEachIndexed
        val from = if (joined) (i - 1 downTo 0).firstOrNull { values[it] != null } ?: -1 else i - 1
        val before = values.getOrNull(from)
        if (bars) {
            val top = y(maxOf(v, 0.0))
            drawRect(color.copy(alpha = if (arriving) 0.4f else 1f), Offset(x - step * 0.36f + step * 0.72f / beside * nth, top), Size(step * 0.72f / beside, y(minOf(v, 0.0)) - top))
        } else if (before == null) {
            // A line parted into a solid and a dashed series starts where the other ends: no dot marks that place.
            if (!parted || values.getOrNull(i + 1) == null) drawCircle(color, stroke, Offset(x, y(v)))
        } else drawLine(color, Offset(xs[from], y(before)), Offset(x, y(v)), stroke, StrokeCap.Round, pathEffect = if (arriving) PathEffect.dashPathEffect(floatArrayOf(4.dp.toPx(), 4.dp.toPx())) else null)
    }
}

// ── what is read live beside the row ──

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun F13Extra(s: F13Section) {
    val c = LocalRc.current
    SheetTitle(s.title)
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        if (s.figures.isNotEmpty()) FlowRow(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            s.figures.forEach { (label, value, tone) ->
                Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(label, color = c.muted, fontSize = 12.5.sp, modifier = Modifier.alignByBaseline())
                    Text(value, color = c.of(tone), fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, style = Tabular, modifier = Modifier.alignByBaseline())
                }
            }
        }
        s.says.forEach { Text(it, color = c.fg, fontSize = 12.5.sp, lineHeight = 17.sp) }
        s.share?.toFloat()?.coerceIn(0f, 100f)?.let { mm ->
            Row(Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(3.dp))) {
                if (mm > 0) Box(Modifier.weight(mm).fillMaxHeight().background(c.muted))
                if (mm < 100) Box(Modifier.weight(100 - mm).fillMaxHeight().background(c.accent))
            }
        }
        if (s.bars.isNotEmpty()) F13Bars(s.bars)
        s.underBars?.let { Text(it, color = c.fg, fontSize = 12.5.sp, lineHeight = 17.sp) }
        s.tag?.let { Chip(it, c.amber, c.amberSoft) }
        var pick by remember(s) { mutableStateOf((s.lists.firstOrNull { it.second.isNotEmpty() } ?: s.lists.lastOrNull())?.first) }
        if (s.lists.size > 1) RcSegmented(s.lists.map { it.first to it.first }, pick ?: "", Modifier) { pick = it }
        val rows = s.lists.firstOrNull { it.first == pick }?.second.orEmpty()
        if (rows.isNotEmpty()) F13List(s.heads, rows) else if (s.lists.size > 1) Text("None in this quarter.", color = c.fg, fontSize = 12.5.sp)
        s.underList?.let { Text(it, color = c.fg, fontSize = 12.5.sp) }
        CoQuiet(s.note)
    }
}

/** One line a quarter: its name, its bar and its amount; an incomplete one is an outline, and its star says so in words. */
@Composable
private fun F13Bars(bars: List<F13Bar>) {
    val c = LocalRc.current
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        bars.forEach { b ->
            Row(Modifier.fillMaxWidth().semantics(mergeDescendants = true) {}, horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(b.label, color = c.fg, fontSize = 12.sp, style = Tabular, modifier = Modifier.width(56.letters))
                Box(Modifier.weight(1f)) {
                    val shape = RoundedCornerShape(2.dp)
                    if (b.part > 0) Box(Modifier.fillMaxWidth(b.part.toFloat().coerceIn(0.01f, 1f)).height(10.dp).clip(shape).then(if (b.partial) Modifier.border(1.dp, c.data1, shape) else Modifier.background(c.data1)))
                }
                Text(b.text, color = c.fg, fontSize = 12.sp, style = Tabular, textAlign = TextAlign.End, modifier = Modifier.width(64.letters))
            }
        }
    }
}

/** v1's three-column list: the figure, and under it what it is of. Only the words of the first column wrap. */
@Composable
internal fun F13List(heads: List<String>, rows: List<List<F13Item>>) {
    val c = LocalRc.current
    val widths = listOf(1.4f, 1.1f, 1f)
    Column {
        Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            heads.forEachIndexed { i, h -> Text(h, color = c.muted, fontSize = 11.sp, textAlign = if (i == 0) TextAlign.Start else TextAlign.End, modifier = Modifier.weight(widths[i])) }
        }
        rows.forEach { cells ->
            HorizontalDivider(color = c.border)
            Row(Modifier.fillMaxWidth().heightIn(min = 36.dp).padding(vertical = 4.dp), horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                cells.forEachIndexed { i, cell ->
                    Column(Modifier.weight(widths[i]), horizontalAlignment = if (i == 0) Alignment.Start else Alignment.End) {
                        val side = if (i == 0) TextAlign.Start else TextAlign.End
                        Text(cell.main, color = c.of(cell.tone), fontSize = 12.5.sp, style = Tabular, textAlign = side)
                        cell.sub?.takeIf { it.isNotEmpty() }?.let { Text(it, color = c.muted, fontSize = 11.sp, style = Tabular, textAlign = side) }
                        cell.tag?.let { Chip(it, c.amber, c.amberSoft) }
                    }
                }
            }
        }
    }
}
