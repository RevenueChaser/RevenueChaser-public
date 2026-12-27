package com.revenuechaser.v2.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.contract.RcColors
import kotlin.math.roundToInt

/** The price from four weeks before to four weeks after each of the last reports, their average, the coming report's own line and
 * the move the options price for it (C47): the web's part (`v2/web/src/earnings/Around.tsx`), its table stacked. [read] is null
 * while the answer is on its way. */
@Composable
internal fun EarnAround(read: EaRead?, window: Int) = Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
    SheetTitle("Moves around earnings")
    val a = read?.answer
    when {
        read == null -> CoQuiet("Reading the stored prices…")
        a == null -> CoQuiet("Moves around earnings could not be read: ${read.failed}.")
        a.reports.isEmpty() -> CoQuiet(a.none)
        else -> Panel(a, window)
    }
}

@Composable
private fun Panel(a: EaAnswer, window: Int) {
    val c = LocalRc.current
    var sector by rememberSaveable { mutableStateOf(false) }
    var split by rememberSaveable { mutableStateOf(false) }
    val p = remember(a, window, sector, split) { EaPanel(a, window, sector, split) }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        RcSegmented(listOf("own" to "Own", "rel" to "vs sector"), if (p.sector) "rel" else "own", Modifier.weight(1f), off = if (a.sector == null) setOf("rel") else emptySet()) { sector = it == "rel" }
        RcSegmented(listOf("all" to "All", "split" to "Beat or not"), if (split) "split" else "all", Modifier.weight(1f)) { split = it == "split" }
    }
    if (a.sector == null) CoQuiet("No sector fund can be read for this company.")
    Chart(p)
    Names(p)
    if (p.amber.isNotEmpty()) CoQuiet(p.amber, c.amber)
    if (p.sentence.isNotEmpty()) Text(p.sentence, color = c.fg, fontSize = 12.5.sp, lineHeight = 17.sp)
    p.short.forEach { CoQuiet(it) }
    if (a.why.isNotEmpty()) CoQuiet(a.why)
    Table(p)
    CoQuiet(p.foot)
    CoQuiet("Past moves only. No weight in the score.")
}

private fun RcColors.strong(s: EaStrong) = if (s.tone.isEmpty()) data1 else of(s.tone)

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Names(p: EaPanel) = FlowRow(horizontalArrangement = Arrangement.spacedBy(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
    val c = LocalRc.current
    p.strong.filter { it.mean.line != null }.forEach { NameOf(it.name, c.strong(it), 2.5.dp, p.valueOf(it)) }
    if (p.lead != null) NameOf(p.leadName, c.bright, 2.dp)
    if (p.others.isNotEmpty()) NameOf("Each past report", c.muted.copy(alpha = 0.5f), 1.dp)
    if (p.priced != null) NameOf(p.pricedName, c.data2.copy(alpha = 0.3f), 8.dp)
}

@Composable
private fun NameOf(name: String, color: Color, thick: Dp, value: String = "") = Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(5.dp)) {
    val c = LocalRc.current
    Canvas(Modifier.width(14.dp).height(8.dp)) { drawLine(color, Offset(0f, size.height / 2), Offset(size.width, size.height / 2), thick.toPx()) }
    Text(buildAnnotatedString {
        append(name)
        if (value.isNotEmpty()) withStyle(SpanStyle(color = c.bright, fontWeight = FontWeight.SemiBold)) { append("  $value") }
    }, color = c.muted, fontSize = 11.5.sp, style = Tabular)
}

private val LEFT = 42.dp
private val RIGHT = 48.dp

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Chart(p: EaPanel) = Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
    val c = LocalRc.current
    val ink = rememberTextMeasurer(cacheSize = 32)
    var at by remember(p) { mutableStateOf<Int?>(null) }
    val days = p.a.days
    val end = days.lastIndex
    val zero = days.indexOf(0)
    val lines = buildList { addAll(p.others); p.lead?.let(::add); p.strong.forEach { s -> s.mean.line?.let(::add) } }
    if (lines.isEmpty() || zero < 0) return@Column CoQuiet("No line can be drawn: the stored prices do not reach four weeks before a report.")
    val priced = p.priced
    val scale = remember(p) { eaScale(lines.flatten().filterNotNull() + listOfNotNull(priced?.up, priced?.down)) }
    val said = "Price from four weeks before to four weeks after ${p.past.size} reports. " +
        p.strong.joinToString(". ", postfix = ".") { "${it.name}: ${it.mean.line?.let { l -> eaPercent(l.getOrNull(end)) } ?: "no average"}" }
    Canvas(
        Modifier.fillMaxWidth().height(210.dp).semantics { contentDescription = said }
            // A tap or a sideways drag reads one day; an up or down drag still moves the sheet.
            .pointerInput(p) { detectTapGestures { on -> at = dayAt(on.x, size.width, LEFT.toPx(), RIGHT.toPx(), end).takeIf { it != at } } }
            .pointerInput(p) { detectHorizontalDragGestures { change, _ -> at = dayAt(change.position.x, size.width, LEFT.toPx(), RIGHT.toPx(), end) } },
    ) {
        val (left, right) = LEFT.toPx() to size.width - RIGHT.toPx()
        val (top, foot) = 12.dp.toPx() to size.height - 20.dp.toPx()
        fun x(i: Int) = left + i * (right - left) / end
        fun y(v: Double) = (top + (scale.hi - v) / (scale.hi - scale.lo) * (foot - top)).toFloat()
        fun line(of: List<Double?>, color: Color, wide: Dp, from: Int = 0, to: Int = of.lastIndex, dashed: Boolean = false) {
            val path = Path()
            var pen = false
            for (i in maxOf(0, from)..to) {
                val v = of[i]
                if (v != null) { if (pen) path.lineTo(x(i), y(v)) else path.moveTo(x(i), y(v)) }
                pen = v != null
            }
            drawPath(path, color, style = Stroke(wide.toPx(), join = StrokeJoin.Round, pathEffect = if (dashed) PathEffect.dashPathEffect(floatArrayOf(4.dp.toPx(), 3.dp.toPx())) else null))
        }
        val dash = PathEffect.dashPathEffect(floatArrayOf(3.dp.toPx(), 3.dp.toPx()))
        scale.ticks.forEach { v ->
            drawLine(if (v == 0.0) c.muted else c.grid, Offset(left, y(v)), Offset(right, y(v)), 1.dp.toPx())
            word(ink, "${if (v > 0) "+" else ""}${fixed(v * 100, 1).removeSuffix(".0")}%", left - 5.dp.toPx(), y(v), c.muted, end = true)
        }
        listOf(-20, -10, 10, 20).filter { it in days }.forEach { word(ink, eaColumn(it), x(days.indexOf(it)), size.height - 8.dp.toPx(), c.muted, middle = true) }
        word(ink, "Report", x(zero), size.height - 8.dp.toPx(), c.muted, middle = true)
        if (priced != null && zero < end) {
            // The priced move is told from the last untouched close, or the newest one while the report is still to come.
            val level = (1 + priced.up) / (1 + priced.pct) - 1
            val (start, one) = Offset(x(zero), y(level)) to x(zero + 1)
            drawPath(Path().apply {
                moveTo(start.x, start.y); lineTo(one, y(priced.up)); lineTo(right, y(priced.up)); lineTo(right, y(priced.down)); lineTo(one, y(priced.down)); close()
            }, c.data2.copy(alpha = 0.1f))
            listOf(priced.up, priced.down).forEach { v ->
                drawPath(Path().apply { moveTo(start.x, start.y); lineTo(one, y(v)); lineTo(right, y(v)) }, c.data2, style = Stroke(1.2.dp.toPx(), pathEffect = dash))
            }
        }
        drawLine(c.muted, Offset(x(zero), top), Offset(x(zero), foot), 1.dp.toPx(), pathEffect = dash)
        p.others.forEach { line(it, c.muted.copy(alpha = 0.5f), 1.dp) }
        p.strong.forEach { s ->
            val of = s.mean.line ?: return@forEach
            line(of, c.strong(s), 2.5.dp, to = s.mean.partial?.let { it - 1 } ?: of.lastIndex)
            s.mean.partial?.let { line(of, c.strong(s), 2.5.dp, from = it - 1, dashed = true) }
        }
        p.lead?.let { line(it, c.bright, 1.8.dp) }
        val ends = p.strong.mapNotNull { s -> s.mean.line?.let { l -> l.indexOfLast { it != null }.takeIf { it >= 0 }?.let { it to l[it]!! } } }
        eaApart(ends.map { (_, v) -> y(v) }, 12.dp.toPx()).forEachIndexed { i, on -> word(ink, eaPercent(ends[i].second), x(ends[i].first) + 4.dp.toPx(), on, c.fg, bold = true) }
        at?.let { drawLine(c.accent, Offset(x(it), top), Offset(x(it), foot), 1.dp.toPx()) }
    }
    val shown = at ?: end
    val read = buildList { p.strong.forEach { s -> s.mean.line?.let { add(s.name to it) } }; p.lead?.let { add(p.leadName.substringBefore(",") to it) } }
    FlowRow(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        Text("Since the start · ${eaWhen(days[shown])}", color = c.bright, fontSize = 11.5.sp, fontWeight = FontWeight.SemiBold)
        read.forEach { (name, line) -> line.getOrNull(shown)?.let { Text("$name ${eaPercent(it)}", color = c.fg, fontSize = 11.5.sp, style = Tabular) } }
    }
}

private fun dayAt(x: Float, wide: Int, left: Float, right: Float, end: Int) = ((x - left) / ((wide - left - right) / end)).roundToInt().coerceIn(0, end)

/** Each report a block under one head of columns: its day and EPS, then its seven moves. */
@Composable
private fun Table(p: EaPanel) = Column(Modifier.fillMaxWidth()) {
    val c = LocalRc.current
    val a = p.a
    if (p.past.indices.any(p::cutUnder)) CoQuiet("Below the amber line the EPS numbers are of another kind than above it.")
    Row(Modifier.fillMaxWidth().padding(top = 6.dp)) {
        Text("% to the report", color = c.muted, fontSize = 11.sp, modifier = Modifier.weight(a.before.size.coerceAtLeast(1).toFloat()))
        Text("% since the report", color = c.muted, fontSize = 11.sp, textAlign = TextAlign.End, modifier = Modifier.weight(a.after.size.coerceAtLeast(1).toFloat()))
    }
    Cells((a.before + a.after).map { eaColumn(it) to c.muted }, 11f)
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(6.dp)).background(c.card2).padding(vertical = 5.dp).semantics(mergeDescendants = true) {}, verticalArrangement = Arrangement.spacedBy(2.dp)) {
        Text(p.sumHead, color = c.bright, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(horizontal = 4.dp))
        Moves(p.averages.mean)
        Cells(p.averages.rose.map { (up, n) -> (if (n == 0) "—" else "$up of $n") to c.muted }, 11f)
    }
    p.past.forEachIndexed { i, r ->
        Column(Modifier.fillMaxWidth().padding(vertical = 5.dp).semantics(mergeDescendants = true) {}, verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Text(buildAnnotatedString {
                append("${eaDay(r.day)} · ")
                withStyle(SpanStyle(color = c.of(eaEpsTone(r)), fontWeight = FontWeight.Normal)) { append(eaEps(r)) }
            }, color = c.bright, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
            eaNotes(r).forEach { CoQuiet(it) }
            Moves(r.view(p.sector)?.moves ?: List(a.before.size + a.after.size) { null })
        }
        if (p.cutUnder(i)) HorizontalDivider(color = c.amber, thickness = 2.dp) else HorizontalDivider(color = c.border)
    }
}

@Composable
private fun Moves(moves: List<Double?>) {
    val c = LocalRc.current
    Cells(moves.map { eaPoints(it) to if (eaTone(it).isEmpty()) c.muted else c.of(eaTone(it)) }, 12f)
}

@Composable
private fun Cells(cells: List<Pair<String, Color>>, size: Float) = Row(Modifier.fillMaxWidth()) {
    cells.forEach { (text, color) -> Text(text, color = color, fontSize = size.sp, textAlign = TextAlign.End, maxLines = 1, softWrap = false, style = Tabular, modifier = Modifier.weight(1f).padding(end = 4.dp)) }
}
