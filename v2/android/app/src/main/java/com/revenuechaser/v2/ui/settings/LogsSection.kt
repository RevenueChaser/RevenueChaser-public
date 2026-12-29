package com.revenuechaser.v2.ui.settings

import androidx.lifecycle.repeatOnLifecycle
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.HorizontalDivider
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.RcViewModel
import com.revenuechaser.v2.repo.LogTail
import com.revenuechaser.v2.repo.RunRow
import com.revenuechaser.v2.repo.fmtNum
import com.revenuechaser.v2.repo.isBadRun
import com.revenuechaser.v2.repo.logLevel
import com.revenuechaser.v2.repo.shortNote
import com.revenuechaser.v2.ui.DASH
import com.revenuechaser.v2.ui.LocalRc
import com.revenuechaser.v2.ui.RcNotice
import com.revenuechaser.v2.ui.RcSkeletonRows
import com.revenuechaser.v2.ui.RcSegmented
import com.revenuechaser.v2.ui.Tabular
import com.revenuechaser.v2.ui.Text
import com.revenuechaser.v2.ui.jsString
import kotlinx.coroutines.delay
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

private fun stamp(ts: Double?): String {
    if (ts == null) return DASH
    return try {
        DateTimeFormatter.ofPattern("d MMM HH:mm").withZone(ZoneId.of("Europe/Amsterdam"))
            .format(Instant.ofEpochMilli((ts * 1000).toLong()))
    } catch (e: Exception) {
        DASH
    }
}

@Composable
fun LogsSection(vm: RcViewModel) {
    val c = LocalRc.current
    var src by rememberSaveable { mutableStateOf("server") }
    var run by rememberSaveable { mutableStateOf("current") }
    var onlyErrors by rememberSaveable { mutableStateOf(false) }
    var expanded by remember { mutableStateOf<Set<String>>(emptySet()) }
    val logsUi = laneUi(vm.settings.logs)
    val runsUi = laneUi(vm.settings.runs)
    val tail: LogTail? = logsUi.parsed
    val runs: List<RunRow> = runsUi.parsed.orEmpty().sortedByDescending { it.startedAt ?: 0.0 }

    val lifecycle = androidx.lifecycle.compose.LocalLifecycleOwner.current.lifecycle
    LaunchedEffect(src, run) {
        lifecycle.repeatOnLifecycle(androidx.lifecycle.Lifecycle.State.STARTED) {
            while (true) {
                vm.refreshLogs(src, run).join()
                delay(15_000L)
            }
        }
    }

    Column(Modifier.fillMaxSize()) {
        Column(Modifier.padding(8.dp)) {
            SettingHead("Logs", "Read-only tails of the server and output logs, and the job runs. Newest first.")
            RcSegmented(listOf("server" to "Server", "output" to "Output"), src) { src = it }
            Spacer(Modifier.height(4.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                RcChip("All", on = !onlyErrors, onClick = { onlyErrors = false })
                RcChip("Errors", on = onlyErrors, tone = if (onlyErrors) "neg" else null, onClick = { onlyErrors = true })
                Spacer(Modifier.weight(1f))
                RcSegmented(listOf("current" to "Current", "prev" to "Previous"), run) { run = it }
            }
        }
        LazyColumn(Modifier.weight(1f)) {
            item {
                if (logsUi.snapshot?.problem != null && tail == null) {
                    RcNotice(logsUi.snapshot!!.problem!!.sentence)
                } else if (logsUi.busy && tail == null) {
                    RcSkeletonRows(listOf(10f, 60f, 20f), rows = 10)
                } else if (tail != null) {
                    if (!tail.exists) RcNotice("No log file at ${tail.file.ifEmpty { DASH }} yet.")
                    else {
                        Text(
                            "${tail.file} · ${fmtNum(tail.size)} bytes${tail.modified?.let { " · $it" } ?: ""}",
                            color = c.muted, fontSize = 11.sp, style = Tabular,
                            modifier = Modifier.padding(horizontal = 12.dp, vertical = 4.dp),
                        )
                    }
                }
            }
            val lines = tail?.lines.orEmpty().asReversed()
                .filter { !onlyErrors || logLevel(it) == "error" }
            items(lines.withIndex().toList()) { indexed ->
                val line = indexed.value
                val tone = when (logLevel(line)) {
                    "error" -> "neg"
                    "warn" -> "amber"
                    else -> null
                }
                Row(
                    Modifier.fillMaxWidth().height(36.dp).padding(horizontal = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    RcChip(logLevel(line), tone = tone)   // the line itself stays as the log wrote it, days too
                    Spacer(Modifier.width(8.dp))
                    Text(
                        AnnotatedString(line), color = c.fg, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                }
                HorizontalDivider(color = c.border)
            }
            if (tail != null && lines.isEmpty() && tail.exists) {
                item { RcNotice(if (onlyErrors) "No error lines in this tail." else "This log is empty.") }
            }
            item {
                Spacer(Modifier.height(12.dp))
                Column(Modifier.padding(horizontal = 8.dp)) {
                    SettingHead("Job runs", "${runs.size} run${if (runs.size == 1) "" else "s"} · tap a run to expand its lines")
                }
            }
            if (runsUi.snapshot?.problem != null && runsUi.parsed == null) {
                item { RcNotice(runsUi.snapshot!!.problem!!.sentence) }
            }
            val shownRuns = if (onlyErrors) runs.filter { isBadRun(it.status) || it.error != null } else runs
            items(shownRuns, key = { it.runId }) { r ->
                val open = r.runId in expanded
                val tone = when {
                    isBadRun(r.status) || r.error != null -> "neg"
                    r.status == "running" -> "amber"
                    r.status == "done" || r.status == "ok" -> "pos"
                    else -> null
                }
                Column(Modifier.fillMaxWidth().clickable {
                    expanded = if (open) expanded - r.runId else expanded + r.runId
                }.padding(horizontal = 12.dp, vertical = 4.dp)) {
                    Row(Modifier.fillMaxWidth().height(36.dp), verticalAlignment = Alignment.CenterVertically) {
                        RcChip(r.status.ifEmpty { "unknown" }, tone = tone)
                        Spacer(Modifier.width(8.dp))
                        Text(
                            r.module.ifEmpty { r.dataset ?: r.runId }, color = c.fg, fontSize = 12.5.sp,
                            fontWeight = FontWeight.Medium, maxLines = 1, overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.weight(1f),
                        )
                        Text(
                            "${stamp(r.startedAt)} · ${r.durationS?.let { "${"%.1f".format(it)}s" } ?: DASH}",
                            color = c.muted, fontSize = 11.sp, style = Tabular,
                        )
                    }
                    if (open) {
                        Column(Modifier.padding(bottom = 6.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            KVLine("Run", r.runId)
                            if (r.kind.isNotEmpty()) KVLine("Kind", r.kind)
                            if (r.dataset != null) KVLine("Dataset", r.dataset)
                            if (r.job != null) KVLine("Job", r.job)
                            if (r.trigger != null) KVLine("Trigger", r.trigger)
                            if (r.chain != null) KVLine("Chain", r.chain)
                            if (r.error != null) Text(r.error, color = c.neg, fontSize = 12.5.sp)
                            r.steps.forEach { step ->
                                Row(Modifier.fillMaxWidth().height(24.dp), verticalAlignment = Alignment.CenterVertically) {
                                    Text(step.name, color = c.muted, fontSize = 11.sp, modifier = Modifier.weight(1f))
                                    Text("${"%.1f".format(step.seconds)}s", color = c.fg, fontSize = 11.sp, style = Tabular)
                                }
                            }
                            r.counts?.let { counts ->
                                counts.forEach { (k, v) ->
                                    KVLine(k, jsString(v)?.let(::shortNote) ?: DASH)
                                }
                            }
                        }
                    }
                }
                HorizontalDivider(color = c.border)
            }
        }
    }
}
