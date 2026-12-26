package com.revenuechaser.v2.ui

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
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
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
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.Lane
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.repo.Snapshot
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject

/*
 * The Credit Report on the phone: the web's board (`v2/web/src/credit/`) with a card for each row. As v1 it is a live read of the
 * store: no job draws it, Refresh reads it again, and no press here starts the reading of a report. Every word is the dashboard's.
 */

/** The older [week] the reader picked. [report] is what the screen shows: the one before until that week is read, or when it [failed]. */
class CreditPicked(val week: String, val report: CreditReport?, val failed: String? = null) {
    val reading get() = failed == null && report?.shown != week
}

/** The newest report and the two debt sections, kept on the phone as the other boards are, and an older report when it is picked. */
class CreditState(private val door: Door, private val repo: Repository) {
    val board = Lane(::parseCredit)
    val debts = Lane(::parseCreditDebts)
    val picked = MutableStateFlow<CreditPicked?>(null)

    suspend fun read() {
        coroutineScope {
            async { debts.run(repo, CREDIT_DEBTS, CREDIT_DEBTS_PATH) }
            board.run(repo, CREDIT_BOARD, creditPath())
        }
        picked.value?.let { pick(it.week) }
    }

    /** Null, or the newest week: the newest report. The debts are not read again: they are not of a week. */
    suspend fun pick(week: String?) {
        if (week.isNullOrEmpty() || week == board.parsed.value?.shown) {
            picked.value = null
            return
        }
        val asked = CreditPicked(week, picked.value?.report)
        picked.value = asked
        val got = withContext(Dispatchers.IO) {
            runCatching {
                val (code, body) = door.getText(creditPath(week))
                check(code in 200..299) { runCatching { leapsReason(json.parseToJsonElement(body) as JsonObject) }.getOrNull() ?: "HTTP $code" }
                parseCredit(body.encodeToByteArray()).takeIf { it.shown == week } ?: error("it is not stored")
            }
        }
        // Another week was picked meanwhile: that one reads its own.
        if (picked.value !== asked) return
        picked.value = got.fold({ CreditPicked(week, it) }, { CreditPicked(week, asked.report, if (it is IllegalStateException) it.message else it.javaClass.simpleName) })
    }
}

/** What is open on the screen, by the web's own names, so a saved view reads the same on both. */
class CreditUiState {
    var folds by mutableStateOf(emptySet<String>())
    /** What this app does not know of the web's view on screen. */
    private var other = JsonObject(emptyMap())

    fun flip(id: String) { folds = if (id in folds) folds - id else folds + id }
    fun capture() = spxView(folds, other)

    /** A saved view; null is RESET. */
    fun show(state: JsonObject?) {
        folds = spxFolds(state)
        other = JsonObject(state.orEmpty() - "folds")
    }
}

@Composable
fun CreditScreen(
    snapshot: Snapshot?,
    answer: CreditReport?,
    picked: CreditPicked?,
    debts: CreditDebts?,
    debtsSnapshot: Snapshot?,
    nowMs: Long,
    ui: CreditUiState = remember { CreditUiState() },
    onWeek: (String?) -> Unit = {},
    viewsNote: String? = null,
) {
    val c = LocalRc.current
    val r = picked?.report ?: answer
    LazyColumn(modifier = Modifier.fillMaxSize().padding(horizontal = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Spacer(Modifier.height(0.dp)) }
        item {
            Column {
                viewsNote?.let { RcBanner(it, c.amber, c.amberSoft) }
                if (answer != null) snapshot?.problem?.let { RcBanner(it.sentence, c.amber, c.amberSoft) }
                if (picked?.reading == true) RcBanner("Reading the report of ${picked.week}…", c.accent, c.accentSoft)
                picked?.failed?.let { RcBanner("The report of ${picked.week} could not be read ($it). Pick it again.", c.neg, c.negSoft) }
            }
        }
        if (r == null) item {
            if (snapshot?.problem != null) RcNotice("The report did not load (${snapshot.detail ?: snapshot.problem.sentence}). Press Refresh to try again.")
            else CoPanel { RcSkeletonRows(listOf(1.6f, 1f, 1f)) }
        } else {
            item {
                CoPanel {
                    CoQuiet(r.sub)
                    Text(r.age, color = if (r.late) c.amber else c.fg, fontSize = 12.5.sp)
                    r.skipped.forEach { Text(it, color = c.amber, fontSize = 12.sp, lineHeight = 16.sp) }
                    if (r.weeks.isNotEmpty()) Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        CoQuiet("Report week")
                        F13Menu(r.weeks.map { Triple(it.date, it.label, true) }, picked?.week ?: r.shown ?: "", onWeek)
                    }
                }
            }
            if (r.levels.isNotEmpty()) item { Weeks(r) }
            items(r.sections, key = { it.title }) { Section(it) }
            if (r.files.isNotEmpty()) item {
                CoPanel {
                    FoldLine("${r.files.size} report files", "files" in ui.folds) { ui.flip("files") }
                    if ("files" in ui.folds) r.files.forEach { CoQuiet(it) }
                }
            }
        }
        if (debts == null) item {
            if (debtsSnapshot?.problem != null) RcNotice("The two debt sections did not load (${debtsSnapshot.detail ?: debtsSnapshot.problem.sentence}). Press Refresh to try again.")
            else CoPanel { RcSkeletonRows(listOf(1.6f, 1f, 1f), 4) }
        } else {
            debtsSnapshot?.problem?.let { p -> item { RcBanner("The debt sections: ${p.sentence}", c.amber, c.amberSoft) } }
            debt(debts.ai, open = true, onOpen = null)
            debt(debts.own, "companies" in ui.folds) { ui.flip("companies") }
        }
        if (r != null) {
            item { RelAbout(r.help, "help" in ui.folds) { ui.flip("help") } }
            item { RcFooter("weekly report, SEC N-PORT, TickerInside${r.shown?.let { " · report of $it" } ?: ""} · live read${snapshot?.savedAtMs?.takeIf { picked == null }?.let { " · checked ${age(nowMs - it)}" } ?: ""}") }
        }
    }
}

@Composable
private fun Head(text: String) = Text(text, color = LocalRc.current.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)

@Composable
private fun FoldLine(text: String, open: Boolean, onOpen: () -> Unit) = Row(
    Modifier.fillMaxWidth().heightIn(min = 28.dp).clickable(onClick = onOpen).semantics { stateDescription = if (open) "Open" else "Closed" }, verticalAlignment = Alignment.CenterVertically,
) { Text("${if (open) "▾" else "▸"}  $text", color = LocalRc.current.fg, fontSize = 12.5.sp) }

private const val NAME = 1.9f

/** The levels of four weeks side by side; a press on a level opens all of its weeks, each with what v1 says of it on hover. */
@Composable
private fun Weeks(r: CreditReport) = CoPanel {
    val c = LocalRc.current
    Head(r.trendTitle)
    val near = r.near
    Row(Modifier.fillMaxWidth()) {
        Text("By report date", color = c.muted, fontSize = 11.sp, modifier = Modifier.weight(NAME))
        near.forEach { i -> r.trendWeeks[i].let { w -> Text(w.label, color = if (w.shown) c.accent else c.muted, fontSize = 11.sp, fontWeight = if (w.shown) FontWeight.SemiBold else FontWeight.Normal, textAlign = TextAlign.End, modifier = Modifier.weight(1f)) } }
    }
    r.levels.forEach { l ->
        var open by rememberSaveable(l.name) { mutableStateOf(false) }
        HorizontalDivider(color = c.border)
        Row(
            Modifier.fillMaxWidth().heightIn(min = 28.dp).clickable(onClickLabel = if (open) "Less" else "All weeks") { open = !open }.semantics { stateDescription = if (open) "Open" else "Closed" },
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("${l.name} ${l.unit}", color = c.fg, fontSize = 12.sp, lineHeight = 15.sp, modifier = Modifier.weight(NAME))
            near.forEach { i -> Level(l.cells.getOrNull(i), Modifier.weight(1f), r.trendWeeks[i].shown) }
        }
        if (open) r.trendWeeks.indices.reversed().forEach { i ->
            val cell = l.cells.getOrNull(i)
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(r.trendWeeks[i].label, color = if (r.trendWeeks[i].shown) c.accent else c.muted, fontSize = 12.sp, style = Tabular, modifier = Modifier.width(52.dp))
                Level(cell, Modifier.width(64.dp), r.trendWeeks[i].shown)
                Box(Modifier.weight(1f)) { if (cell != null) CoQuiet(cell.title) }
            }
        }
    }
}

@Composable
private fun Level(cell: CreditCell?, modifier: Modifier, shown: Boolean) {
    val c = LocalRc.current
    Text(
        cell?.value ?: DASH, color = if (cell?.bad == true) c.amber else if (shown) c.bright else c.fg, fontSize = if (cell?.bad == true) 10.sp else 12.sp, lineHeight = 13.sp,
        fontWeight = if (shown) FontWeight.SemiBold else FontWeight.Normal, style = Tabular, textAlign = TextAlign.End, modifier = modifier,
    )
}

/** One of the report's sections: the item and its column, the value or why it is not shown, and where it stands in the report. */
@Composable
private fun Section(s: CreditSection) = CoPanel {
    val c = LocalRc.current
    Head(s.title)
    if (s.empty.isNotEmpty()) RcNotice(s.empty)
    s.rows.forEachIndexed { i, row ->
        if (i > 0) HorizontalDivider(color = c.border)
        var open by rememberSaveable(s.title, i, row.item) { mutableStateOf(false) }
        Row(
            if (row.cell.title.isEmpty()) Modifier.fillMaxWidth() else Modifier.fillMaxWidth().clickable(onClickLabel = "As printed") { open = !open },
            horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(Modifier.weight(1f)) {
                Text(row.item, color = c.fg, fontSize = 12.5.sp)
                CoQuiet(listOf(row.col, row.asof, row.page).filter { it.isNotEmpty() }.joinToString(" · "))
                if (open) CoQuiet(row.cell.title)
            }
            Text(
                if (row.unit.isEmpty() || row.cell.bad) row.cell.value else "${row.cell.value} ${row.unit}",
                color = if (row.cell.bad) c.amber else c.bright, fontSize = 13.sp, style = Tabular, textAlign = TextAlign.End, modifier = Modifier.weight(if (row.cell.value.length > 14) 1f else 0.6f),
            )
        }
    }
}

/** A debt section: its head with tiles and bars, then a card for each holder. */
private fun LazyListScope.debt(d: CreditDebt, open: Boolean, onOpen: (() -> Unit)?) {
    item {
        val uri = LocalUriHandler.current
        CoPanel {
            Head(d.title)
            if (d.message.isNotEmpty()) RcNotice(d.message)
            if (d.line.isNotEmpty()) CoQuiet(d.line)
            Tiles(d.tiles)
            d.chart?.let { F13Chart(it) }
            Tiles(d.kinds)
            d.source?.let { (before, url, after) ->
                CoQuiet("${before}TickerInside$after")
                RcButton("TickerInside ↗ (CC BY 4.0)", { runCatching { uri.openUri(url) } })
            }
        }
    }
    itemsIndexed(if (open) d.rows else d.rows.take(d.open), key = { i, _ -> "${d.title}:$i" }) { _, h -> Holder(h) }
    if (onOpen != null && d.rows.size > d.open) item {
        RcButton(if (open) "Show the first ${d.open}" else "Show ${d.rows.size - d.open} more, by value held", onOpen, Modifier.fillMaxWidth())
    }
    val under = listOf(d.noDebts, d.more, d.note).filter { it.isNotEmpty() }
    if (under.isNotEmpty()) item { Column(verticalArrangement = Arrangement.spacedBy(6.dp)) { under.forEach { CoQuiet(it) } } }
}

@Composable
private fun Tiles(tiles: List<CreditWords>) {
    val c = LocalRc.current
    tiles.chunked(2).forEach { line ->
        F13Columns(2, line) { t ->
            Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(c.card2).padding(10.dp, 8.dp)) {
                CoQuiet(t.label)
                Text(t.value, color = c.bright, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
                CoQuiet(t.note.ifEmpty { " " })
            }
        }
    }
}

@Composable
private fun Holder(h: CreditHolder) = CoPanel {
    val c = LocalRc.current
    Column {
        Text(h.name, color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
        if (h.beside.isNotEmpty()) CoQuiet(h.beside)
    }
    h.figures.chunked(3).forEach { line ->
        F13Columns(3, line) { f ->
            CoQuiet(f.label)
            Text(f.value, color = c.fg, fontSize = 13.sp, fontWeight = FontWeight.Medium, style = Tabular)
            if (f.note.isNotEmpty()) CoQuiet(f.note, if (f.tone == "zero") c.muted else c.of(f.tone))
        }
    }
    if (h.why.isNotEmpty()) CoQuiet(h.why)
}
