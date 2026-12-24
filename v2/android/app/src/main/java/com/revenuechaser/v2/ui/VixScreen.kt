package com.revenuechaser.v2.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.Snapshot

private const val POSITIONING = "Positioning"
private const val TERM = "Term structure"

/** VIX on the phone: the web's two views, a card for each panel. A press on a chart says its figures there. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun VixScreen(snapshot: Snapshot?, run: VixRun?, nowMs: Long, start: String = POSITIONING) {
    val c = LocalRc.current
    var tab by rememberSaveable { mutableStateOf(start) }
    var picked by rememberSaveable { mutableStateOf<String?>(null) }
    val expiry = run?.expiries?.let { all -> all.firstOrNull { it.expiry == picked } ?: all.firstOrNull() }
    val panels = remember(run, expiry, tab) { if (run?.session == null) emptyList() else if (tab == TERM) vixTerm(run) else expiry?.let { vixPositioning(run, it) }.orEmpty() }
    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Spacer(Modifier.height(0.dp)) }
        snapshot?.problem?.takeIf { it != Problem.NoEnvelope }?.let { item { RcBanner(it.sentence, c.amber, c.amberSoft) } }
        if (run?.session == null) {
            item {
                if (run != null || snapshot?.problem == Problem.NoEnvelope) RcNotice("No VIX chain session is served yet.")
                else if (snapshot?.problem != null) RcNotice("Could not load the VIX board.")
                else CoPanel { RcSkeletonRows(listOf(1f, 1.3f, 1f)) }
            }
            return@LazyColumn
        }
        item {
            CoPanel {
                Text(vixHeadline(run), color = c.fg, fontSize = 12.5.sp, lineHeight = 17.sp, style = Tabular)
                RcSegmented(listOf(POSITIONING to POSITIONING, TERM to TERM), tab, Modifier) { tab = it }
                if (tab == POSITIONING && run.expiries.isNotEmpty()) FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    run.expiries.forEach { e -> RcToggle(vixExpiryLabel(e.expiry, e.dte), e === expiry) { picked = e.expiry } }
                }
            }
        }
        if (panels.isEmpty()) item { RcNotice(if (tab == TERM) "No term structure is served for this session." else "No positioning expiries are served for this session.") }
        items(panels, key = { it.title }) { p ->
            CoPanel {
                if (p.chart != null) F13Chart(p.chart, 160.dp)
                else {
                    SheetTitle(p.title)
                    p.none?.let { Text(it, color = c.fg, fontSize = 12.5.sp) }
                }
                p.says?.let { Text(it, color = c.fg, fontSize = 12.5.sp, lineHeight = 17.sp, fontWeight = FontWeight.Medium, style = Tabular) }
                CoQuiet(p.about)
            }
        }
        item { CoQuiet(run.greeks) }
        item { RcFooter("ThetaData VIX and VIXW chain · options build · as of ${asofText(run.asof, nowMs)} · build ${run.runId.take(8)}${snapshot?.savedAtMs?.let { " · checked ${age(nowMs - it)}" } ?: ""}") }
    }
}
