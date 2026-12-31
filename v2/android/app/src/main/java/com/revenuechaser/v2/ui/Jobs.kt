package com.revenuechaser.v2.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.HorizontalDivider
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.JobRow
import com.revenuechaser.v2.repo.OWN_JOBS
import com.revenuechaser.v2.repo.whenWords
import com.revenuechaser.v2.ui.settings.ConfirmDialog
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import java.time.LocalDate
import java.time.OffsetDateTime

/*
 * The dashboard's jobs over every board, the twin of the web's `components/jobs.tsx`: one line that names the running job, a word
 * beside each board a job writes, what the end of a job had to say, and the open board's data date with its timer's last run.
 */

const val JOBS_BUSY_MS = 2_000L
const val JOBS_IDLE_MS = 15_000L

/** v1's badge words for a board a job writes. */
fun jobWord(job: JobRow): String = when {
    job.status == "queued" -> "queued"
    job.cancelRequested -> "stopping…"
    else -> "running…"
}

/** v1's overlay sentence: the running job first, else the first one that waits, and how many more there are. */
fun runLine(jobs: List<JobRow>, nowMs: Long): String {
    val job = jobs.firstOrNull { it.status == "running" } ?: jobs.firstOrNull() ?: return ""
    val more = if (jobs.size > 1) " · +${jobs.size - 1} more" else ""
    if (job.status == "queued") return "Queued behind another job…$more"
    val what = if (!job.phase.isNullOrEmpty() && job.phase != job.module) "${boardName(job.module)} · ${job.phase}" else boardName(job.module)
    val s = job.startedAt?.let(::stampMs)?.let { (nowMs - it) / 1000 }?.takeIf { it >= 0 }
    val since = if (s == null) "" else if (s < 90) " · ${s}s" else " · ${s / 60}m ${s % 60}s"
    return "Running $what$since${if (job.cancelRequested) " · stopping at the next safe point" else ""}$more"
}

private fun stampMs(iso: String): Long? = runCatching { OffsetDateTime.parse(iso).toInstant().toEpochMilli() }.getOrNull()

data class JobSaid(val ok: Boolean, val text: String)

/** The jobs that wait or run, and what the last end had to say. [take] is given each answer of `/api/jobs`. */
class JobsLane {
    val jobs = MutableStateFlow<List<JobRow>>(emptyList())
    val said = MutableStateFlow<JobSaid?>(null)

    /** The jobs that are done since the last answer, with a number that grows, so that the same job is told once. */
    val done = MutableStateFlow<Pair<Int, List<JobRow>>>(0 to emptyList())

    private var open: String? = null
    private var told = 0

    /** The board on screen. A job this app started is its own screen's to tell, until that screen is left. */
    fun opened(tab: String) {
        if (open != null && open != tab) OWN_JOBS.clear()
        open = tab
    }

    /** Whether [tab] is to be read again for the newest ends; asked twice about the same ends, it says so once. */
    fun rereads(tab: String): Boolean {
        val (turn, ended) = done.value
        if (turn == told) return false
        told = turn
        return ended.any { tab in it.produces && it.id !in OWN_JOBS }
    }

    /** Jobs that ended before the app looked are old news; null until the first answer. */
    private var seen: Set<String>? = null

    fun take(list: List<JobRow>) {
        val over = list.filterNot { it.active }
        // The list keeps the last 50 jobs: one that fell off it while the app was away has ended too.
        val gone = jobs.value.filter { ran -> list.none { it.id == ran.id } }.map { it.copy(status = "done") }
        val ended = (gone + (seen?.let { old -> over.filter { it.id !in old } } ?: emptyList())).filter { it.status != "cancelled" }
        ended.filter { it.id !in OWN_JOBS }.forEach { job ->
            if (job.status != "done") said.value = JobSaid(false, "${boardName(job.module)}: run failed: ${job.error ?: "unknown"}")
            else job.message?.takeIf { it.isNotEmpty() }?.let { said.value = JobSaid(true, it) }
        }
        ended.filter { it.status == "done" }.takeIf { it.isNotEmpty() }?.let { done.value = done.value.first + 1 to it }
        seen = over.map { it.id }.toSet()
        jobs.value = list.filter { it.active }
    }
}

/** v1's header facts of one board (`/api/data_asof/<board>?timer=1`): [timer] when a timer Fetches it. */
data class BoardFacts(val board: String, val dataAsOf: String?, val lastRun: String?, val timer: TimedRun?)
data class TimedRun(val lastRun: String, val kind: String, val text: String)

fun factsPath(board: String) = "api/v1/proxy/api/data_asof/$board?timer=1"

fun parseFacts(board: String, code: Int, text: String): BoardFacts? {
    val o = if (code in 200..299) runCatching { Json.parseToJsonElement(text) as? JsonObject }.getOrNull() else null
    if (o == null) return null
    val timer = o.obj("timer")?.let { t -> t.str("last_run")?.let { TimedRun(it, t.str("kind") ?: "", t.str("text") ?: "") } }
    return BoardFacts(board, o.str("data_as_of"), o.str("last_run"), timer)
}

/** What follows "Door · checked" in the line at the foot. The data's day has its year only when it is
 * over ten months old: with it, the time of the last run is cut. */
fun BoardFacts.words(nowMs: Long = System.currentTimeMillis()): String {
    val old = runCatching { nowMs / 86_400_000 - LocalDate.parse(dataAsOf ?: "").toEpochDay() > 300 }.getOrDefault(true)
    val day = dataAsOf?.let { if (old) plainDays(it) else plainDays(it).dropLast(5) } ?: "n/a"
    return "Data: $day" + (whenWords(lastRun)?.let { " · Last run: $it" } ?: "")
}

/** The timed run in words where it is news: one that ended well, or still runs, says nothing on the phone. */
fun BoardFacts.timedWords(): JobSaid? = timer?.takeIf { it.kind != "ok" && it.kind != "running" }
    ?.let { JobSaid(it.kind != "red", "Last timed run: ${whenWords(it.lastRun)} · ${it.text}") }

/** The strip over the line at the foot; nothing stands there while no job runs and nothing has to be said. */
@Composable
fun JobStrip(jobs: List<JobRow>, said: JobSaid?, timed: JobSaid?, clock: () -> Long, onCancel: (JobRow) -> Unit, onHush: () -> Unit) {
    if (jobs.isEmpty() && said == null && timed == null) return
    val c = LocalRc.current
    var asked by remember { mutableStateOf<JobRow?>(null) }
    var nowMs by remember { mutableLongStateOf(clock()) }
    LaunchedEffect(jobs.isEmpty()) {
        while (jobs.isNotEmpty()) {
            nowMs = clock()
            delay(1_000L)
        }
    }
    val stop = jobs.firstOrNull { it.canCancel && it.status == "running" } ?: jobs.firstOrNull { it.canCancel }
    Column(Modifier.fillMaxWidth().background(c.bg)) {
        HorizontalDivider(color = c.border)
        if (jobs.isNotEmpty()) StripLine(runLine(jobs, nowMs), c.accent) { if (stop != null) RcButton("Cancel", { asked = stop }) }
        said?.let { StripLine(it.text, if (it.ok) c.amber else c.neg) { RcButton("Close", onHush) } }
        timed?.let { StripLine(it.text, if (it.ok) c.amber else c.neg) {} }
    }
    // A job that ended meanwhile takes its question with it.
    asked?.takeIf { job -> jobs.any { it.id == job.id } }?.let { job ->
        ConfirmDialog(
            title = if (job.status == "running") "Cancel this running job?" else "Cancel this queued job?",
            text = job.module + if (job.status == "running") ": it stops at the next safe point; work already written stays." else "",
            confirmLabel = "Cancel the job",
            dismissLabel = "Keep it",
            onConfirm = { asked = null; onCancel(job) },
            onDismiss = { asked = null },
        )
    }
}

@Composable
private fun StripLine(text: String, tone: Color, action: @Composable () -> Unit) {
    Row(
        Modifier.fillMaxWidth().heightIn(min = 36.dp).padding(horizontal = 12.dp, vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Text(text, color = tone, fontSize = 12.5.sp, style = Tabular, maxLines = 3, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
        action()
    }
}
