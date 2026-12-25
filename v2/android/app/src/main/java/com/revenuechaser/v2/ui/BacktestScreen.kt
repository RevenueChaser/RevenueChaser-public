package com.revenuechaser.v2.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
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
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject

/*
 * Backtest on the phone: every rule that was run, newest first, and the result of the one that is pressed. A rule is picked and
 * run on the web; every word here is the dashboard's.
 */

/** The rule the reader opened: its [result] once it is read, or why it [failed]. */
class BacktestOpened(val key: String, val result: BacktestResult? = null, val failed: String? = null, val reading: Boolean = false)

class BacktestState(private val door: Door, private val repo: Repository) {
    val board = Lane(::parseBacktest)
    val opened = MutableStateFlow<BacktestOpened?>(null)

    suspend fun read() {
        board.run(repo, BACKTEST_BOARD, backtestPath())
        opened.value?.let { open(it.key) }
    }

    /** Null closes the open one. The result on screen stays while the same rule is read again. */
    suspend fun open(key: String?) {
        if (key == null) {
            opened.value = null
            return
        }
        val asked = BacktestOpened(key, opened.value?.takeIf { it.key == key }?.result, reading = true)
        opened.value = asked
        val got = withContext(Dispatchers.IO) {
            runCatching {
                val (code, body) = door.getText(backtestPath(key))
                check(code in 200..299) { runCatching { leapsReason(json.parseToJsonElement(body) as JsonObject) }.getOrNull() ?: "HTTP $code" }
                parseBacktestResult(body.encodeToByteArray())
            }
        }
        // Another rule was opened meanwhile, or this one closed.
        if (opened.value !== asked) return
        opened.value = got.fold({ BacktestOpened(key, it) }, { BacktestOpened(key, asked.result, if (it is IllegalStateException) it.message else it.javaClass.simpleName) })
    }
}

class BacktestUiState {
    var help by mutableStateOf(false)
}

@Composable
fun BacktestScreen(
    snapshot: Snapshot?,
    answer: BacktestAnswer?,
    opened: BacktestOpened?,
    nowMs: Long,
    ui: BacktestUiState = remember { BacktestUiState() },
    onOpen: (String?) -> Unit = {},
) {
    val c = LocalRc.current
    LazyColumn(modifier = Modifier.fillMaxSize().padding(horizontal = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Spacer(Modifier.height(0.dp)) }
        if (answer == null) item {
            if (snapshot?.problem != null) RcNotice("The board did not load (${snapshot.detail ?: snapshot.problem.sentence}). Press Refresh to try again.")
            else CoPanel { RcSkeletonRows(listOf(1.6f, 1f, 1f)) }
        } else {
            snapshot?.problem?.let { p -> item { RcBanner(p.sentence, c.amber, c.amberSoft) } }
            item {
                CoPanel {
                    CoQuiet(answer.sub)
                    CoQuiet("Rules are picked and run on the web.${answer.why?.let { " No rule can be run yet: $it" } ?: ""}")
                }
            }
            if (answer.tries.isEmpty()) item { RcNotice("No rule was run yet.") }
            items(answer.tries, key = { it.key }) { Try(it, opened?.takeIf { o -> o.key == it.key }, onOpen) }
            item { RelAbout(answer.help, ui.help) { ui.help = !ui.help } }
            item { RcFooter("${answer.foot}${snapshot?.savedAtMs?.let { " · checked ${age(nowMs - it)}" } ?: ""}") }
        }
    }
}

/** One rule: its sentence, the word and the figures; pressed, its result stands under them. */
@Composable
private fun Try(row: BacktestTry, opened: BacktestOpened?, onOpen: (String?) -> Unit) = CoPanel {
    val c = LocalRc.current
    Column(
        Modifier.fillMaxWidth().heightIn(min = 28.dp).clickable(onClickLabel = if (opened == null) "Open its result" else "Close") { onOpen(if (opened == null) row.key else null) }
            .semantics { stateDescription = if (opened == null) "Closed" else "Open" },
        verticalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        Text(row.word, color = if (row.tone == "zero") c.bright else c.of(row.tone), fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
        Text(row.sentence, color = c.fg, fontSize = 12.5.sp, lineHeight = 17.sp)
        CoQuiet(listOfNotNull(row.gap?.let { "$it a month" }, row.t?.let { "t $it" }, "run ${row.ran}").joinToString(" · "))
        row.was?.let { CoQuiet(it) }
    }
    if (opened != null) {
        HorizontalDivider(color = c.border)
        CoQuiet(row.why, c.fg)
        opened.failed?.let { RcNotice("The result could not be read ($it). Press Refresh to try again.") }
        val r = opened.result
        if (r == null) { if (opened.failed == null) RcSkeletonRows(listOf(1.6f, 1f), 3) } else Result(r)
    }
}

@Composable
private fun Result(r: BacktestResult) {
    r.summary?.let { Text(it, color = LocalRc.current.bright, fontSize = 12.5.sp, lineHeight = 17.sp) }
    r.chart?.let { F13Chart(it) }
    Lines(r.numbers)
    Lines(r.counts)
    CoQuiet(r.foot)
}

@Composable
private fun Lines(rows: List<BacktestLine>) {
    val c = LocalRc.current
    rows.forEach { row ->
        HorizontalDivider(color = c.border)
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(row.label, color = c.fg, fontSize = 12.5.sp)
                if (row.note.isNotEmpty()) CoQuiet(row.note)
            }
            Text(row.value, color = c.bright, fontSize = 13.sp, style = Tabular, textAlign = TextAlign.End)
        }
    }
}
