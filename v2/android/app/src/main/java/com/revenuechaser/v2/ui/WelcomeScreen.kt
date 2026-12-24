package com.revenuechaser.v2.ui

import androidx.activity.compose.ReportDrawnWhen
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.Snapshot

/** One Welcome panel's live state: the parsed body (when read), its last read, and its envelope metadata. */
data class PanelState(
    val body: WBody?,
    val snapshot: Snapshot?,
    val asof: String?,
    val runId: String?,
)

/** Footer age, as `age()` in format.ts: negative or under a minute is "just now". */
private fun asofAge(asof: String?, nowMs: Long): String {
    val ms = parseAsofMs(asof) ?: return "as-of unknown"
    val delta = nowMs - ms
    return when {
        delta < 60_000 -> "just now"
        delta < 3_600_000 -> "${delta / 60_000}m ago"
        delta < 86_400_000 -> "${delta / 3_600_000}h ago"
        else -> "${delta / 86_400_000}d ago"
    }
}

/** Contract §7 footer: `source · as of <date or HH:MM> · <age> · build <run id, 8>`. */
private fun panelFooter(def: WidgetDef, state: PanelState, nowMs: Long): String {
    val build = state.runId?.take(8)?.ifEmpty { null } ?: DASH
    return "${def.title} · as of ${asofText(state.asof, nowMs)} · ${asofAge(state.asof, nowMs)} · build $build"
}

/** Contract §7 panel: header strip, body, footer line, all on one card. */
@Composable
private fun RcPanel(
    title: String,
    scope: String?,
    count: Int?,
    footer: String,
    content: @Composable () -> Unit,
) {
    val c = LocalRc.current
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(c.card)) {
        Row(
            Modifier.fillMaxWidth().heightIn(min = 36.dp).padding(horizontal = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(Modifier.width(3.dp).height(14.dp).background(c.accent))
            Spacer(Modifier.width(8.dp))
            Text(
                title.uppercase(), color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold,
                letterSpacing = 0.6.sp, maxLines = if (scope == null) 2 else 1, modifier = if (scope == null) Modifier.weight(1f) else Modifier,
            )
            if (scope != null) Text(
                " · ${scope.uppercase()}", color = c.muted, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold,
                letterSpacing = 0.6.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            )
            if (count != null) {
                Box(
                    Modifier.clip(RoundedCornerShape(999.dp)).background(c.accentSoft)
                        .padding(horizontal = 8.dp, vertical = 2.dp),
                ) {
                    Text("$count", color = c.accent, fontSize = 11.sp, style = Tabular)
                }
            }
        }
        HorizontalDivider(color = c.border)
        content()
        HorizontalDivider(color = c.border)
        RcFooter(footer)
    }
}

private fun toneColor(c: com.revenuechaser.v2.contract.RcColors, tone: Int): Color =
    when (tone) {
        1 -> c.pos
        -1 -> c.neg
        else -> c.fg
    }

/** A tile sparkline in the same 64×20 dp box as a table row's line. */
@Composable
internal fun RcSparkline(points: List<Double>, modifier: Modifier = Modifier, color: Color = LocalRc.current.accent) {
    Canvas(modifier.size(width = 64.dp, height = 20.dp)) {
        if (points.size < 2) return@Canvas
        val lo = points.min()
        val hi = points.max()
        val span = (hi - lo).takeIf { it > 0.0 } ?: 1.0
        val w = size.width
        val h = size.height
        val path = Path()
        points.forEachIndexed { i, v ->
            val x = w * i / (points.size - 1)
            val y = if (hi == lo) h / 2f else (h - ((v - lo) / span * h)).toFloat()
            if (i == 0) path.moveTo(x, y) else path.lineTo(x, y)
        }
        drawPath(
            path, color,
            style = Stroke(width = 1.5.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round),
        )
    }
}

/** Tiles two across, 8 dp apart, in the job's fixed order. */
@Composable
internal fun TileGrid(tiles: List<WTile>) {
    val c = LocalRc.current
    Column(Modifier.fillMaxWidth().padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        tiles.chunked(2).forEach { pair ->
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                pair.forEach { tile -> TileCard(tile, Modifier.weight(1f)) }
                if (pair.size == 1) Spacer(Modifier.weight(1f))
            }
        }
    }
}

@Composable
private fun TileCard(tile: WTile, modifier: Modifier = Modifier) {
    val c = LocalRc.current
    Column(
        modifier.clip(RoundedCornerShape(10.dp)).background(c.card2).padding(12.dp),
    ) {
        Text(tile.label, color = c.muted, fontSize = 11.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
        Spacer(Modifier.height(4.dp))
        Text(
            // A level (a yield, a share of names) is not good or bad: the colour goes on the change line under it.
            tile.value, color = c.bright,
            fontSize = 20.sp, fontWeight = FontWeight.SemiBold, style = Tabular, maxLines = 1,
        )
        tile.sub?.let { sub ->
            Spacer(Modifier.height(2.dp))
            Text(sub, color = if (tile.tone == 0) c.muted else toneColor(c, tile.tone), fontSize = 11.sp, style = Tabular,
                maxLines = 3, overflow = TextOverflow.Ellipsis)
        }
        tile.line?.let { points ->
            Spacer(Modifier.height(4.dp))
            // v1's tiles print these words; a line without them says them to a screen reader.
            val say = "Last ${points.size} values: lowest ${fmtNum(points.min(), 2)}, highest ${fmtNum(points.max(), 2)}"
            RcSparkline(points, if (tile.lineSay == null) Modifier.semantics { contentDescription = say } else Modifier, color = c.muted)
        }
        tile.lineSay?.let { CoQuiet(it) }
        tile.note?.let { CoQuiet(it) }
    }
}

/** One table row (36 dp): first column left, last right, the rest centred (contract §11). A row with a detail is
 * lower (28 dp) and carries it on a muted line under the figures, whole width, so a reason is never cut. */
@Composable
private fun TableRowView(row: WRow, cols: List<Col>, withSparkline: Boolean) {
    val c = LocalRc.current
    Row(
        Modifier.fillMaxWidth().height(if (row.detail == null) 36.dp else 28.dp).padding(horizontal = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        cols.forEachIndexed { i, col ->
            val place = when {
                i == 0 -> Place.Left
                i == cols.lastIndex -> Place.Right
                else -> Place.Middle
            }
            val weight = if (cols.size == 1) 1f else if (i == 0) 1.3f else 1f
            Cell(weight, place) {
                // As the web: only a change (a percent cell) takes pos/neg; a level such as P/S or a price stays plain.
                val tone = if (col.kind == "percent") row.tones[col.key] ?: 0 else 0
                val color = if (tone != 0) toneColor(c, tone) else if (i == 0) c.bright else c.fg
                Text(
                    row.cells[col.key] ?: DASH, color = color, fontSize = 12.5.sp,
                    style = if (col.kind == "text") TextStyle(fontFamily = Inter) else Tabular,
                    maxLines = 1, overflow = TextOverflow.Ellipsis,
                )
            }
        }
        if (withSparkline && row.line != null) {
            Spacer(Modifier.width(8.dp))
            RcSparkline(row.line)
        }
    }
    row.detail?.let {
        Text(it, color = c.muted, fontSize = 11.sp, lineHeight = 14.sp, modifier = Modifier.padding(start = 12.dp, end = 12.dp, bottom = 6.dp))
    }
}

@Composable
private fun TableView(body: WBody, withSparkline: Boolean) {
    val c = LocalRc.current
    Column(Modifier.fillMaxWidth()) {
        Row(
            Modifier.fillMaxWidth().height(28.dp).padding(horizontal = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            body.cols.forEachIndexed { i, col ->
                val place = when {
                    i == 0 -> Place.Left
                    i == body.cols.lastIndex -> Place.Right
                    else -> Place.Middle
                }
                val weight = if (body.cols.size == 1) 1f else if (i == 0) 1.3f else 1f
                Cell(weight, place) {
                    Text(col.label, color = c.muted, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
            if (withSparkline && body.rows.any { it.line != null }) Spacer(Modifier.width(72.dp))
        }
        HorizontalDivider(color = c.border)
        body.rows.forEachIndexed { index, r ->
            TableRowView(r, body.cols, withSparkline)
            if (index < body.rows.lastIndex) HorizontalDivider(color = c.border)
        }
    }
}

/** The yield curve: native Canvas line chart, 120 dp tall, with maturity labels under it. */
@Composable
private fun CurveChart(body: WBody) {
    val c = LocalRc.current
    val points = body.rows.mapNotNull { r -> r.line?.takeIf { it.size >= 2 }?.let { it[0] to it[1] } }
    Column(Modifier.fillMaxWidth().padding(12.dp)) {
        Canvas(Modifier.fillMaxWidth().height(120.dp)) {
            if (points.size < 2) return@Canvas
            val xs = points.map { it.first }
            val ys = points.map { it.second }
            val xLo = xs.min()
            val xHi = xs.max()
            val yLo = ys.min()
            val yHi = ys.max()
            val xSpan = (xHi - xLo).takeIf { it > 0.0 } ?: 1.0
            val yPad = ((yHi - yLo) * 0.08).takeIf { it > 0.0 } ?: 0.25
            val yMin = yLo - yPad
            val yMax = yHi + yPad
            val ySpan = (yMax - yMin).takeIf { it > 0.0 } ?: 1.0
            val w = size.width
            val h = size.height
            // Two faint guides keep the curve readable without a chart library.
            listOf(0.25f, 0.5f, 0.75f).forEach { f ->
                drawLine(c.grid, Offset(0f, h * f), Offset(w, h * f), 1f)
            }
            val path = Path()
            points.forEachIndexed { i, (x, y) ->
                val px = ((x - xLo) / xSpan * w).toFloat()
                val py = (h - ((y - yMin) / ySpan * h)).toFloat()
                if (i == 0) path.moveTo(px, py) else path.lineTo(px, py)
            }
            drawPath(
                path, c.accent,
                style = Stroke(width = 1.5.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round),
            )
        }
        if (points.isNotEmpty()) {
            val rows = body.rows.filter { it.line != null && it.line.size >= 2 }
            val indices = if (rows.size <= 5) rows.indices.toList() else listOf(0, rows.size / 4, rows.size / 2, 3 * rows.size / 4, rows.size - 1)
            val chosen = indices.distinct().map { rows[it] }
            Spacer(Modifier.height(4.dp))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                chosen.forEach { r ->
                    Text(r.cells["tenor"] ?: r.id, color = c.muted, fontSize = 11.sp)
                }
            }
        }
        body.note?.let { note ->
            Spacer(Modifier.height(6.dp))
            Text(note, color = c.muted, fontSize = 11.sp)
        }
    }
}

/** The week's releases, each whole on its own line (VD4). */
@Composable
private fun EventList(rows: List<WRow>) {
    val c = LocalRc.current
    rows.forEachIndexed { i, r ->
        Column(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 6.dp)) {
            Text(r.cells["event"] ?: DASH, color = c.bright, fontSize = 12.5.sp)
            CoQuiet(r.detail ?: "")
        }
        if (i < rows.lastIndex) HorizontalDivider(color = c.border)
    }
}

@Composable
private fun BodyView(def: WidgetDef, body: WBody) {
    val c = LocalRc.current
    when {
        body.tiles.isNotEmpty() -> TileGrid(body.tiles)
        def.id == "macro-curve" -> CurveChart(body)
        def.id == "macro-calendar" && body.rows.isNotEmpty() -> EventList(body.rows)
        body.rows.isNotEmpty() -> TableView(body, withSparkline = true)
        body.note != null -> Text(body.note, color = c.muted, fontSize = 11.sp, modifier = Modifier.padding(12.dp))
        else -> Text(DASH, color = c.muted, fontSize = 12.5.sp, modifier = Modifier.padding(12.dp))
    }
}

/** What the panel body reads in its three states (contract §8, phone layout). */
@Composable
private fun PanelContent(def: WidgetDef, state: PanelState) {
    val body = state.body
    val problem = state.snapshot?.problem
    when {
        body == null && problem != null -> RcNotice(problem.sentence)
        body == null -> RcSkeletonRows(listOf(1.6f, 1f, 1f), rows = 6)
        else -> Column(Modifier.fillMaxWidth()) {
            if (problem != null) {
                // A stored copy with a failed check keeps its rows and says why in one amber line.
                Box(Modifier.fillMaxWidth().background(LocalRc.current.amberSoft).padding(horizontal = 12.dp, vertical = 4.dp)) {
                    Text(
                        problem.sentence, color = LocalRc.current.amber, fontSize = 11.sp,
                        maxLines = 1, overflow = TextOverflow.Ellipsis,
                    )
                }
            }
            BodyView(def, body)
        }
    }
}

/** The closed "About these figures" fold: every panel's sentence and honest scope. */
@Composable
private fun AboutFold(panels: List<Pair<WidgetDef, PanelState>>) {
    val c = LocalRc.current
    var open by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(c.card)) {
        Row(
            Modifier.fillMaxWidth().height(36.dp).clickable { open = !open }.padding(horizontal = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("About these figures", color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.weight(1f))
            Text(if (open) "▾" else "▸", color = c.muted, fontSize = 12.5.sp)
        }
        if (open) {
            HorizontalDivider(color = c.border)
            Column(Modifier.fillMaxWidth().padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                panels.forEach { (def, _) ->
                    Column {
                        Text(def.title, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                        Text(def.description, color = c.fg, fontSize = 12.5.sp)
                        Text(def.honestScope, color = c.muted, fontSize = 11.sp)
                    }
                }
            }
        }
    }
}

/** The Welcome tab: v1's page of the day, then one vertical list of panels in DashboardScreen's default order (#1792). */
@Composable
fun WelcomeScreen(panels: List<Pair<WidgetDef, PanelState>>, nowMs: Long, day: TodayState = TodayState(), onOpen: (String) -> Unit = {}) {
    val today = day.today
    ReportDrawnWhen { today != null }   // A9: the app opens here; its day is drawn from disk, as a board is
    // The web's two sentences: the shared ones speak of the door and of a board's envelope, and this is a live read.
    val problem = day.snapshot?.problem?.let {
        val said = if (it == Problem.TailnetOff) it.sentence else if (today == null) "The dashboard did not answer." else "The last read failed; the day below is the one read before it."
        listOfNotNull(said, day.snapshot.said, day.snapshot.detail).joinToString(" ")
    }
    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = androidx.compose.foundation.layout.PaddingValues(start = 8.dp, end = 8.dp, top = 8.dp, bottom = 8.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        if (today == null) item(key = "today") { RcPanel("Today", "the day", null, "Welcome") { if (problem == null) RcSkeletonRows(listOf(1f, 2f), rows = 6) else RcNotice(problem) } }
        else {
            item(key = "today") {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    TodayHeader(today, nowMs)
                    if (problem != null) RcBanner(problem, LocalRc.current.amber, LocalRc.current.amberSoft)
                }
            }
            val iso = java.time.Instant.ofEpochMilli((today.at * 1000).toLong()).toString()
            items(TodayCard.entries, key = { it.name }) { card ->
                RcPanel(card.title, null, null, "Welcome · as of ${asofText(iso, nowMs)} · ${asofAge(iso, nowMs)} · ${if (problem == null) "read live" else "last copy"}") { TodayBody(card, today, onOpen) }
            }
        }
        items(panels, key = { it.first.id }) { (def, state) ->
            val body = state.body
            val count = body?.let { b ->
                if (b.rows.isNotEmpty()) b.rows.size else b.tiles.size.takeIf { it > 0 }
            }
            RcPanel(
                title = def.title,
                scope = def.scope,
                count = count,
                footer = panelFooter(def, state, nowMs),
            ) {
                PanelContent(def, state)
            }
        }
        item(key = "about") { AboutFold(panels) }
        if (today != null) item(key = "foot") { TodayFoot(today) }
    }
}
