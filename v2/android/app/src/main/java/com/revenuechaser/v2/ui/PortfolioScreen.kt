package com.revenuechaser.v2.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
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
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.Snapshot
import kotlin.math.abs

/** What the reader picked. It holds no figure and no name, and is not saved with the app's state. */
class PortfolioUiState {
    var range by mutableStateOf("1Y")
    /** Null is the board's own order, the largest first. */
    var sort by mutableStateOf<Sort?>(null)
}

/** Why the board could not be read. The door's shared sentences speak of a last copy, and this board keeps none. */
private fun reason(s: Snapshot): String = s.said?.removeSuffix(".") ?: when (s.problem) {
    Problem.TailnetOff -> "Tailscale is off on this phone"
    Problem.ServerDown -> "The door on homesrv did not answer"
    Problem.Unreadable -> "The server's answer could not be read"
    else -> "The door refused the read"
}

/**
 * Portfolio on the phone (#1818): the web's board (`v2/web/src/portfolio/`), a card for each position with its options in it. For
 * the owner's login only, read-only, and nothing of it is written on the phone (`repo/PrivateLane.kt`).
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PortfolioScreen(
    snapshot: Snapshot?,
    answer: PfAnswer?,
    nowMs: Long,
    ui: PortfolioUiState = remember { PortfolioUiState() },
    lists: List<WatchList> = emptyList(),
    onTick: (String, String, Boolean, (Result<Boolean>) -> Unit) -> Unit = { _, _, _, _ -> },
    onAccount: (Int) -> Unit = {},
) {
    val c = LocalRc.current
    val r = answer?.report
    val sort = ui.sort ?: PF_LARGEST
    val groups = remember(r, sort) { r?.let { pfGroups(it, sort) }.orEmpty() }
    var sorting by remember { mutableStateOf(false) }
    var watchFor by remember { mutableStateOf<String?>(null) }
    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item {
            Column(Modifier.padding(top = 8.dp)) {
                if (r != null && snapshot?.problem != null) RcBanner("The figures below were read before; the board could not be read now (${reason(snapshot)}).", c.amber, c.amberSoft)
                if (r?.sample == true) RcBanner("Sample data: every figure below is invented.", c.amber, c.amberSoft)
                answer?.warnings?.takeIf { it.isNotEmpty() }?.let { RcBanner(it.joinToString(" "), c.amber, c.amberSoft) }
            }
        }
        if (r == null) {
            item {
                if (snapshot?.problem != null) RcNotice("${reason(snapshot)}.") else if (answer != null) RcNotice(answer.message) else CoPanel { RcSkeletonRows(listOf(1.6f, 1f, 1f)) }
            }
            return@LazyColumn
        }
        if (answer.accounts.size > 1) item { RcSegmented(answer.accounts.mapIndexed { i, name -> "$i" to name }, "${r.account}", Modifier) { onAccount(it.toInt()) } }
        items(pfTiles(r, nowMs).chunked(2)) { pair ->
            Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                pair.forEach { RelTileCard(it, Modifier.weight(1f).fillMaxHeight()) }
            }
        }
        item {
            CoPanel {
                RcSegmented(PF_RANGES.map { it to it }, ui.range, Modifier) { ui.range = it }
                val chart = remember(r, ui.range, nowMs / DAY_MS) { pfChart(r, ui.range, nowMs) }
                if (chart != null) F13Chart(chart, 160.dp) else CoQuiet("Too few days to draw yet.")
            }
        }
        if (groups.isEmpty()) item { RcNotice("The report has no open position.") }
        else item { Row { RcButton(sortLabel(PF_COLUMNS, sort), { sorting = true }) } }
        items(groups, key = { it[0].id }) { of ->
            CoPanel {
                of.forEachIndexed { i, p ->
                    if (i > 0) HorizontalDivider(color = c.border)
                    PositionLines(pfRow(r, p, i > 0, nowMs), i > 0, p.ticker != null && lists.any { p.ticker in it.tickers }) { watchFor = p.ticker }
                }
            }
        }
        item { Parts("By sector", r.sectors.map { it to pfMoney(it.amount, r.symbol(r.base)) }) }
        item { Parts("Cash by currency", r.currencies.map { it to pfMoney(it.amount, r.symbol(it.name), 2) }) }
        item { RcFooter(pfFooter(r, nowMs)) }
    }
    if (sorting) ModalBottomSheet(onDismissRequest = { sorting = false }, containerColor = c.card) { SortSheet(PF_COLUMNS, ui.sort) { ui.sort = it } }
    watchFor?.let { ticker ->
        ModalBottomSheet(onDismissRequest = { watchFor = null }, containerColor = c.card) { RcWatchListSheet(ticker, lists, onTick) { watchFor = null } }
    }
}

private const val DAY_MS = 86_400_000L

@Composable
private fun PositionLines(row: PfRow, under: Boolean, onList: Boolean, onWatch: () -> Unit) {
    val c = LocalRc.current
    Row(verticalAlignment = Alignment.CenterVertically) {
        if (!under) row.p.ticker?.let {
            RcSymbolTile(it, row.p.etf, onList, onWatch)
            Spacer(Modifier.width(8.dp))
        }
        val page = LocalCompany.current.open.takeIf { !under }
        val name = Modifier.weight(1f).padding(end = 8.dp)
        Column(row.p.ticker?.takeIf { page != null && row.title == it }?.let { t -> name.clickable(onClickLabel = "Open the ticker page") { page?.invoke(t) } } ?: name) {
            Text(row.title, color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
            CoQuiet(row.about)
        }
        Column(horizontalAlignment = Alignment.End) {
            Text(row.value, color = c.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
            CoQuiet(row.share)
        }
    }
    row.figures.chunked(3).forEach { line ->
        F13Columns(3, line) { f ->
            CoQuiet(f.label)
            Text(f.text, color = c.of(f.tone), fontSize = 13.sp, fontWeight = FontWeight.Medium, style = Tabular)
            f.note?.let { CoQuiet(it, if (f.noteTone == "sky") c.sky else c.of(f.noteTone)) }
        }
    }
    row.boards?.let { CoQuiet(it) }
}

/** A name, how much of the account it is as a bar, and the amount. A short is a bar of the other colour. */
@Composable
private fun Parts(title: String, parts: List<Pair<PfPart, String>>) = CoPanel {
    val c = LocalRc.current
    SheetTitle(title)
    if (parts.isEmpty()) CoQuiet("None.")
    parts.forEach { (part, amount) ->
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row {
                Text(part.name, color = c.fg, fontSize = 12.5.sp, modifier = Modifier.weight(1f).alignByBaseline())
                part.share?.let { Text(pfShare(it), color = c.muted, fontSize = 12.5.sp, style = Tabular, modifier = Modifier.padding(end = 12.dp).alignByBaseline()) }
                Text(amount, color = c.bright, fontSize = 12.5.sp, style = Tabular, modifier = Modifier.alignByBaseline())
            }
            part.share?.let { share ->
                Box(Modifier.fillMaxWidth().height(4.dp).clip(CircleShape).background(c.card2)) {
                    Box(Modifier.fillMaxWidth(abs(share).coerceAtMost(1.0).toFloat()).height(4.dp).clip(CircleShape).background(if (share < 0) c.data2 else c.data1))
                }
            }
        }
    }
}
