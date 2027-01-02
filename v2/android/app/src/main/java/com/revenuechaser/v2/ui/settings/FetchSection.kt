package com.revenuechaser.v2.ui.settings

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.MutableState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.RcViewModel
import com.revenuechaser.v2.repo.Applied
import com.revenuechaser.v2.repo.BuildDataset
import com.revenuechaser.v2.repo.BuildQueue
import com.revenuechaser.v2.repo.CalCell
import com.revenuechaser.v2.repo.CalRange
import com.revenuechaser.v2.repo.CalendarInfo
import com.revenuechaser.v2.repo.FetchDataset
import com.revenuechaser.v2.repo.FetchExtras
import com.revenuechaser.v2.repo.FetchFile
import com.revenuechaser.v2.repo.Level
import com.revenuechaser.v2.repo.PressState
import com.revenuechaser.v2.repo.Universe
import com.revenuechaser.v2.repo.activeJobsFirst
import com.revenuechaser.v2.repo.addNames
import com.revenuechaser.v2.repo.autoActions
import com.revenuechaser.v2.repo.automationConfirmText
import com.revenuechaser.v2.repo.automationPath
import com.revenuechaser.v2.repo.buildRequestPath
import com.revenuechaser.v2.repo.buildSchedulePath
import com.revenuechaser.v2.repo.calKey
import com.revenuechaser.v2.repo.cancelJobPath
import com.revenuechaser.v2.repo.calendarRule
import com.revenuechaser.v2.repo.cells
import com.revenuechaser.v2.repo.countRange
import com.revenuechaser.v2.repo.dayState
import com.revenuechaser.v2.repo.defaultApplied
import com.revenuechaser.v2.repo.errorText
import com.revenuechaser.v2.repo.estimate
import com.revenuechaser.v2.repo.fmtNum
import com.revenuechaser.v2.repo.hd
import com.revenuechaser.v2.repo.isDefault
import com.revenuechaser.v2.repo.isoDay
import com.revenuechaser.v2.repo.nights
import com.revenuechaser.v2.repo.offered
import com.revenuechaser.v2.repo.periodState
import com.revenuechaser.v2.repo.pct
import com.revenuechaser.v2.repo.pickCell
import com.revenuechaser.v2.repo.queueState
import com.revenuechaser.v2.repo.rangeBody
import com.revenuechaser.v2.repo.rangeOf
import com.revenuechaser.v2.repo.sameApplied
import com.revenuechaser.v2.repo.scopeOf
import com.revenuechaser.v2.repo.sumWords
import com.revenuechaser.v2.repo.uniN
import com.revenuechaser.v2.repo.whenWords
import com.revenuechaser.v2.repo.yesterday
import com.revenuechaser.v2.ui.LocalRc
import com.revenuechaser.v2.ui.RcBanner
import com.revenuechaser.v2.ui.RcButton
import com.revenuechaser.v2.ui.RcNotice
import com.revenuechaser.v2.ui.RcRawError
import com.revenuechaser.v2.ui.RcSkeletonRows
import com.revenuechaser.v2.ui.Tabular
import com.revenuechaser.v2.ui.Text
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.doubleOrNull

/** One queued request the phone follows through the build queue read. */
data class PressTrack(val id: String?, val state: PressState)

private fun trackState(track: PressTrack?, queue: BuildQueue?): PressState? {
    if (track == null) return null
    val id = track.id ?: return track.state
    return queue?.let { queueState(it, id) } ?: track.state
}

private fun sendTrack(vm: RcViewModel, dataset: String, body: JsonObject?, track: MutableState<PressTrack?>) {
    track.value = PressTrack(null, PressState("q", "sending…", false))
    vm.settingsPress(buildRequestPath(dataset), body?.toString(), "v2", plain = false) { res ->
        res.onSuccess { (code, text) ->
            val obj = runCatching { Json.parseToJsonElement(text) as? JsonObject }.getOrNull()
            val id = (obj?.get("id") as? JsonPrimitive)?.content?.takeIf { it != "null" && it.isNotEmpty() }
            if (code == 202 && id != null) {
                track.value = PressTrack(id, PressState("q", "queued · request $id", true))
            } else {
                val err = errorText(text.toByteArray())
                    ?: (obj?.get("error") as? JsonPrimitive)?.content
                    ?: "refused · HTTP $code"
                track.value = PressTrack(null, PressState("f", err, false))
            }
        }.onFailure {
            track.value = PressTrack(null, PressState("f", "could not reach the dashboard", false))
        }
    }
}

@Composable
private fun PressNote(state: PressState?) {
    if (state == null) return
    RcChip(state.text, tone = when (state.tone) {
        "d" -> "pos"; "f" -> "neg"; "r", "p" -> "amber"; else -> "q"
    })
}

@Composable
fun FetchSection(vm: RcViewModel, nowMs: Long) {
    val c = LocalRc.current
    val jobsUi = laneUi(vm.settings.jobs)
    val queueUi = laneUi(vm.settings.queue)
    val stateUi = laneUi(vm.settings.buildState)
    val datasetsUi = laneUi(vm.settings.datasets)
    val autosUi = laneUi(vm.settings.automations)
    val extrasUi = laneUi(vm.settings.fetch)
    val jobs = jobsUi.parsed.orEmpty()
    val queue = queueUi.parsed
    val datasets = datasetsUi.parsed.orEmpty()
    val autos = autosUi.parsed
    var note by remember { mutableStateOf<String?>(null) }
    var confirm by remember { mutableStateOf<Pair<String, () -> Unit>?>(null) }
    var scheduleAction by remember { mutableStateOf<Pair<String, String>?>(null) }
    var requestAsk by remember { mutableStateOf<Pair<String, MutableState<PressTrack?>>?>(null) }

    val control = laneUi(vm.settings.control)
    val presses = remember(vm) { vm.partPresses() }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(8.dp)) {
        ReadLine(control.parsed?.age?.seenIn(control.snapshot), nowMs, FETCH_HELP, presses.reread)
        note?.let { RcNotice(it, "Dismiss") { note = null } }
        confirm?.let { (text, action) ->
            ConfirmDialog(
                title = "Confirm action", text = text,
                onConfirm = { confirm = null; action() },
                onDismiss = { confirm = null },
            )
        }
        requestAsk?.let { (dataset, track) ->
            ConfirmDialog(
                title = "Request a build",
                text = "Queue a build request for $dataset? It may call its provider.",
                onConfirm = { requestAsk = null; sendTrack(vm, dataset, null, track) },
                onDismiss = { requestAsk = null },
            )
        }
        scheduleAction?.let { (dataset, action) ->
            ConfirmDialog(
                title = if (action == "pause") "Pause schedule" else "Resume schedule",
                text = "${if (action == "pause") "Pause" else "Resume"} the build schedule of $dataset?",
                onConfirm = {
                    val d = dataset
                    scheduleAction = null
                    vm.settingsPress(buildSchedulePath(d, action), "{}", "v2", plain = false) { res ->
                        res.onSuccess { (code, text) ->
                            note = if (code in 200..299) "Schedule of $d: $action sent."
                            else errorText(text.toByteArray()) ?: "Refused · HTTP $code"
                        }.onFailure { note = "Could not reach the dashboard." }
                    }
                },
                onDismiss = { scheduleAction = null },
            )
        }

        // ── Running and queued jobs ──────────────────────────────────────────────────────────────────────────
        SettingsCard {
            SettingHead("Jobs", "Running and queued jobs first, then the last 8 finished; cancel is behind a confirm.")
            if (jobsUi.snapshot?.problem != null && jobsUi.parsed == null) RcNotice(jobsUi.snapshot!!.problem!!.sentence)
            else if (jobsUi.busy && jobsUi.parsed == null) RcSkeletonRows(listOf(16f, 20f, 20f), rows = 4)
            else if (jobs.isEmpty()) RcNotice("No jobs right now.")
            else activeJobsFirst(jobs).let { all -> all.filter { it.active } + all.filterNot { it.active }.take(8) }.forEach { job ->
                Column(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        RcChip(job.status, tone = when (job.status) {
                            "running" -> "amber"; "done" -> "pos"; "failed", "error" -> "neg"; else -> "q"
                        })
                        Spacer(Modifier.width(8.dp))
                        Text(job.module, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.Medium, modifier = Modifier.weight(1f))
                        if (job.canCancel) RcButton("Cancel", {
                            confirm = "Cancel the job ${job.module} (${job.id})?" to {
                                vm.settingsPress(cancelJobPath(job.id), null, "dashboard", plain = true) { res ->
                                    res.onSuccess { (code, text) ->
                                        note = if (code in 200..299) "Cancel requested for ${job.id}."
                                        else errorText(text.toByteArray()) ?: "Refused · HTTP $code"
                                    }.onFailure { note = "Could not reach the dashboard." }
                                }
                            }
                        })
                    }
                    val bits = buildList {
                        add(job.id)
                        if (job.phase != null) add("phase ${job.phase}")
                        job.queuedAt?.let { add("queued ${whenWords(it) ?: it}") }
                        job.startedAt?.let { add("started ${whenWords(it) ?: it}") }
                        job.finishedAt?.let { add("finished ${whenWords(it) ?: it}") }
                    }
                    Text(bits.joinToString(" · "), color = c.muted, fontSize = 11.sp, style = Tabular)
                    job.message?.let { Text(it, color = c.fg, fontSize = 11.sp) }
                    job.error?.let { RcRawError("The run stopped on an error", it, c.neg) }
                    job.notes.take(2).forEach { Text("• $it", color = c.muted, fontSize = 11.sp, maxLines = 2, overflow = TextOverflow.Ellipsis) }
                }
                HorizontalDivider(color = c.border)
            }
        }

        // ── Build queue, state and datasets ──────────────────────────────────────────────────────────────────
        SettingsCard {
            SettingHead("Build queue", "Requests waiting, running and finished.")
            if (queue == null) {
                if (queueUi.snapshot?.problem != null) RcNotice(queueUi.snapshot!!.problem!!.sentence)
                else if (queueUi.busy) RcSkeletonRows(listOf(20f, 30f, 20f), rows = 3)
                else RcNotice("The build queue could not be read.")
            } else BuildQueueRows(queue)
        }

        SettingsCard {
            SettingHead("Build state", "Each dataset kind's build state.")
            val states = stateUi.parsed
            when {
                states == null && stateUi.snapshot?.problem != null -> RcNotice(stateUi.snapshot!!.problem!!.sentence)
                states == null && stateUi.busy -> RcSkeletonRows(listOf(20f, 20f, 20f), rows = 3)
                states == null -> RcNotice("The build state could not be read.")
                states.isEmpty() -> RcNotice("No build state yet.")
                else -> states.forEach { k ->
                    Column(Modifier.fillMaxWidth().padding(vertical = 3.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text(k.kind, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.Medium, modifier = Modifier.weight(1f))
                            RcChip(if (k.built) "built" else "not built", tone = if (k.built) "pos" else "amber")
                        }
                        val bits = buildList {
                            k.mode?.let { add("mode $it") }
                            k.builtAt?.let { add("at ${whatTimeMs((it * 1000).toLong())}") }
                            k.parquetFiles?.let { add("${fmtNum(it)} parquet") }
                            k.auditDirty?.let { add("${fmtNum(it)} audit dirty") }
                            k.incremental?.let { add(if (it) "incremental" else "full") }
                            if (k.datasets.isNotEmpty()) add(k.datasets.joinToString(", "))
                        }
                        Text(bits.joinToString(" · "), color = c.muted, fontSize = 11.sp, style = Tabular)
                        k.error?.let { RcRawError("Its build state could not be read in full", it, c.neg) }
                    }
                }
            }
        }

        SettingsCard {
            SettingHead("Datasets", "Queue a build request, or pause / resume its schedule (both behind a confirm).")
            if (datasets.isEmpty()) {
                if (datasetsUi.snapshot?.problem != null) RcNotice(datasetsUi.snapshot!!.problem!!.sentence)
                else if (datasetsUi.busy) RcSkeletonRows(listOf(20f, 20f), rows = 4)
                else RcNotice("No datasets.")
            } else datasets.forEach { d ->
                DatasetRequestRow(d, queue, { track ->
                    requestAsk = d.name to track
                }, { action -> scheduleAction = d.name to action })
                HorizontalDivider(color = c.border)
            }
        }

        // ── Automations ──────────────────────────────────────────────────────────────────────────────────────
        SettingsCard {
            SettingHead("Automations", "The scheduler's tasks: only the actions v1 offers per state; every press asks first.")
            when {
                autos == null && autosUi.snapshot?.problem != null -> RcNotice(autosUi.snapshot!!.problem!!.sentence)
                autos == null && autosUi.busy -> RcSkeletonRows(listOf(20f, 20f, 20f), rows = 3)
                autos == null -> RcNotice("The automations could not be read.")
                !autos.available -> RcNotice("Scheduler unavailable.")
                autos.rows.isEmpty() -> RcNotice("No scheduled tasks.")
                else -> autos.rows.forEach { a ->
                    Column(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text(a.label.ifEmpty { a.name }, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.Medium, modifier = Modifier.weight(1f))
                            RcChip(a.state, tone = when (a.state) {
                                "enabled", "running" -> "pos"; "disabled", "not_installed" -> "amber"; else -> "neg"
                            })
                        }
                        a.description?.let { Text(it, color = c.muted, fontSize = 11.sp) }
                        val bits = buildList {
                            a.schedule?.let { add("schedule $it") }
                            a.lastRun?.let { add("last ${whenWords(it) ?: it}") }
                            a.nextRun?.let { add("next ${whenWords(it) ?: it}") }
                            a.resultText?.let { add(it) }
                            a.managed?.let { add("managed by $it") }
                        }
                        if (bits.isNotEmpty()) Text(bits.joinToString(" · "), color = c.muted, fontSize = 11.sp, style = Tabular)
                        Fold("${a.name}: command and log", "") {
                            a.command?.let { Dim("command $it", c.fg) }
                            a.conditions?.let { Dim("run conditions $it", c.fg) }
                            if (a.managed != null && a.unit != null) Dim("run by the server timer ${a.unit}.timer; switch it on the Grafana Jobs board", c.fg)
                            if (a.offpeak) Dim("off-peak only: it defers itself outside the peak hours", c.fg)
                            if (a.tables.isNotEmpty()) Dim("store tables it writes ${a.tables.joinToString(", ")}", c.fg)
                            Dim("missed runs ${a.missedRuns} · last success ${a.lastSuccessAge ?: "—"}", c.fg)
                            a.logPath?.let { Dim("log file $it", c.fg) }
                            a.logTail.forEach { Dim(it) }
                        }
                        val acts = autoActions(a)
                        if (acts.isNotEmpty()) {
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                acts.forEach { (act, label) ->
                                    RcButton(label, {
                                        val text = automationConfirmText(act, a.name)
                                            ?: "${label} the scheduled task ${a.name} on this PC?"
                                        confirm = text to {
                                            vm.settingsPress(automationPath(a.name, act), null, "automations", plain = true) { res ->
                                                res.onSuccess { (code, text2) ->
                                                    val ok = runCatching {
                                                        (Json.parseToJsonElement(text2) as? JsonObject)?.get("ok") as? JsonPrimitive
                                                    }.getOrNull()?.content == "true"
                                                    note = if (ok || code in 200..299 && text2.isBlank()) "Sent."
                                                    else errorText(text2.toByteArray()) ?: "failed"
                                                }.onFailure { note = "request failed" }
                                            }
                                        }
                                    })
                                }
                            }
                        }
                    }
                    HorizontalDivider(color = c.border)
                }
            }
        }

        ControlParts(control.parsed, control.snapshot, control.busy, presses)

        // ── Fetch extras: universe and fills ─────────────────────────────────────────────────────────────────
        val extras = extrasUi.parsed
        SettingsCard {
            SettingHead("Universe and fills", "The universe the next presses use, and the Fill and Backfill of the datasets that have one.")
            when {
                extras == null && extrasUi.snapshot?.problem != null -> RcNotice(extrasUi.snapshot!!.problem!!.sentence)
                extras == null && extrasUi.busy -> RcSkeletonRows(listOf(40f, 30f, 20f), rows = 4)
                extras == null -> RcNotice("The universe and the fills could not be read.")
                else -> FetchExtrasBody(vm, extras, queue)
            }
        }
    }
}

private fun whatTimeMs(ms: Long): String = try {
    java.time.format.DateTimeFormatter.ofPattern("d MMM HH:mm")
        .withZone(java.time.ZoneId.of("Europe/Amsterdam"))
        .format(java.time.Instant.ofEpochMilli(ms))
} catch (e: Exception) { "—" }

/** The queue's requests: the active ones, then the newest eight finished. */
@Composable
internal fun BuildQueueRows(queue: BuildQueue) {
    val c = LocalRc.current
    if (queue.active.isEmpty() && queue.finished.isEmpty()) RcNotice("The build queue is empty.")
    (queue.active + queue.finished.take(8)).forEach { r ->
        val st = queueState(queue, r.id)
        Row(Modifier.fillMaxWidth().height(36.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(r.dataset, color = c.fg, fontSize = 12.5.sp, modifier = Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
            // A finished request's words end in its note, which stands under the row.
            RcChip(if (st.again) st.text else r.status, tone = when (st.tone) { "d" -> "pos"; "f" -> "neg"; "r" -> "amber"; else -> "q" })
        }
        if (r.note != null) { if (st.tone == "f") RcRawError("The build did not finish", r.note) else Text(r.note, color = c.muted, fontSize = 11.sp) }
        HorizontalDivider(color = c.border)
    }
}

@Composable
private fun DatasetRequestRow(
    d: BuildDataset,
    queue: BuildQueue?,
    onRequest: (MutableState<PressTrack?>) -> Unit,
    onSchedule: (String) -> Unit,
) {
    val c = LocalRc.current
    val track = remember(d.name) { mutableStateOf<PressTrack?>(null) }
    val st = trackState(track.value, queue)
    Column(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(d.name, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.Medium, modifier = Modifier.weight(1f))
            RcButton("Request", { onRequest(track) })
        }
        val bits = buildList {
            if (d.kind.isNotEmpty()) add(d.kind)
            if (d.providers.isNotEmpty()) add(d.providers.joinToString(", "))
            add(if (d.attended) "attended" else "scheduled")
        }
        Text(bits.joinToString(" · "), color = c.muted, fontSize = 11.sp)
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
            RcButton("Pause", { onSchedule("pause") })
            RcButton("Resume", { onSchedule("resume") })
            PressNote(st)
        }
    }
}

// ── Fetch extras body ─────────────────────────────────────────────────────────────────────────────────────────

@Composable
private fun FetchExtrasBody(vm: RcViewModel, x: FetchExtras, queue: BuildQueue?) {
    val c = LocalRc.current
    var applied by remember { mutableStateOf<Applied?>(null) }
    LaunchedEffect(x.universe) { if (applied == null) applied = defaultApplied(x.universe) }
    val a = applied ?: return
    if (!x.fillEnabled) RcBanner("Fill is off: ${x.fillOffWhy ?: "the server's switch is off"}", c.amber, c.amberSoft)
    UniverseBox(vm, x, a, queue) { next -> applied = next }
    if (!isDefault(x.universe, a)) {
        Text("The universe applied on this phone is not the daily run's: a Fill sends its scope.", color = c.muted, fontSize = 11.sp)
    }
    x.files.forEach { f -> FileGroup(vm, x, f, a, queue) }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun UniverseBox(
    vm: RcViewModel,
    x: FetchExtras,
    applied: Applied,
    queue: BuildQueue?,
    onApply: (Applied) -> Unit,
) {
    val c = LocalRc.current
    val u = x.universe
    var draft by remember { mutableStateOf(applied) }
    var typed by remember { mutableStateOf("") }
    val track = remember { mutableStateOf<PressTrack?>(null) }
    val d = sumWords(u, draft.on, draft.hand)
    val now = sumWords(u, applied.on, applied.hand)
    val dn = d.first + draft.hand.size
    val changed = !sameApplied(draft, applied)
    val anySet = offered(u).any { draft.on[it.key] == true }
    val st = trackState(track.value, queue)

    SettingsCard {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Universe", color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
            PressNote(st)
        }
        Text("runs on ${now.second}", color = c.muted, fontSize = 11.sp, style = Tabular)
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
            RcButton("Fetch the universe", { sendTrack(vm, "spine/security", null, track) })
            Text(
                "spine/security" + (x.spine?.let { " · ${it.cadence ?: ""} · last check ${whenWords(it.checkedOn) ?: "—"}" } ?: ""),
                color = c.muted, fontSize = 11.sp,
            )
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            u.sets.forEach { s ->
                if (s.offered) {
                    RcChip(
                        "${s.label} ${fmtNum(s.n)} · ${s.words}",
                        on = draft.on[s.key] == true,
                        tone = if (draft.on[s.key] == true) "q" else null,
                        onClick = { draft = draft.copy(on = draft.on + (s.key to !(draft.on[s.key] == true))) },
                    )
                } else {
                    RcChip("${s.label} ${fmtNum(s.n)} · not offered")
                }
            }
        }
        Text(
            (if (u.filled == null) "No session in prices yet." else "${fmtNum(u.filled)} names have a bar on the newest session.") +
                " C and D are shown for the whole picture, not offered. All tiers: ${fmtNum(u.total)} tickers on the spine" +
                (whenWords(u.asOf)?.let { " of $it" } ?: ""),
            color = c.muted, fontSize = 11.sp,
        )
        Text("A Fetch of only some tier sets also brings each group whose chip is on:", color = c.muted, fontSize = 11.sp)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            u.include.forEach { g ->
                val on = g.key in draft.include
                RcChip(g.words, on = on, onClick = {
                    draft = draft.copy(include = if (on) draft.include - g.key else draft.include + g.key)
                })
            }
        }
        if (changed) {
            Text(
                if (dn == 0) "No names in this draft. A universe needs at least one tier set or one name; Apply stays off."
                else "Draft: ${d.second}. Apply makes it the universe: the next fetches and fills use ${if (dn == 1) "this" else "these"} ${fmtNum(dn)} ${if (dn == 1) "name" else "names"}. Nothing stored is deleted; names already filled stay. The daily run is not changed by it.",
                color = c.fg, fontSize = 12.5.sp,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                RcButton("Apply", { onApply(draft) }, enabled = dn > 0 && anySet)
                RcButton("Undo", { draft = applied })
                if (!anySet) Text("at least one tier set stays in the universe", color = c.muted, fontSize = 11.sp)
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
            RcInput(typed, { typed = it }, "e.g. TSM, ASML", Modifier.weight(1f))
            RcButton("Add", {
                draft = draft.copy(hand = addNames(draft.hand, typed))
                typed = ""
            })
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            draft.hand.forEach { t ->
                RcChip("$t ×", onClick = { draft = draft.copy(hand = draft.hand - t) })
            }
            if (draft.hand.isNotEmpty()) RcChip("clear", onClick = { draft = draft.copy(hand = emptyList()) })
            else Text("no names added", color = c.muted, fontSize = 11.sp)
        }
        Text(
            "Apply keeps the tier sets, the groups and the names typed by hand in this app, and every later press sends them; they are not saved on the server.",
            color = c.muted, fontSize = 11.sp,
        )
    }

    x.identity?.let { IdentityCard(it) }
    x.myUniverse?.let { MyUniverseCard(it) }
    u.funnel?.let { f ->
        SettingsCard {
            val ns = f.stocks.lastOrNull()?.n
            val ne = f.etfs.lastOrNull()?.n
            SettingHead("How the list comes down to ${ns?.let(::fmtNum) ?: "not counted"} stocks and ${ne?.let(::fmtNum) ?: "not counted"} ETFs")
            listOf("Stocks" to f.stocks, "ETFs" to f.etfs).forEach { (title, steps) ->
                Text(title, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                steps.forEach { s ->
                    Row(Modifier.fillMaxWidth().height(24.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text((s.step ?: "") + (s.drops ?: ""), color = c.fg, fontSize = 11.sp, modifier = Modifier.weight(1f))
                        Text(s.n?.let(::fmtNum) ?: "not counted", color = c.fg, fontSize = 11.sp, style = Tabular)
                    }
                }
            }
            f.added?.let { Text("added by hand: $it", color = c.muted, fontSize = 11.sp) }
        }
    }
}

internal fun jsonText(e: JsonElement?): String = when {
    e == null || e is JsonNull -> "—"
    e is JsonPrimitive -> if (e.isString) whenWords(e.content) ?: e.content else e.content
    else -> e.toString()
}

@Composable
private fun JsonCard(title: String, about: String?, obj: JsonObject) {
    val c = LocalRc.current
    SettingsCard {
        SettingHead(title, about)
        obj.forEach { (k, v) ->
            if (v is JsonPrimitive || v is JsonNull) KVLine(k.replace('_', ' '), jsonText(v))
            else if (v is JsonObject) {
                Text(k.replace('_', ' '), color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                v.forEach { (k2, v2) ->
                    if (v2 is JsonPrimitive || v2 is JsonNull) KVLine(k2.replace('_', ' '), jsonText(v2))
                }
            }
        }
    }
}

@Composable
private fun IdentityCard(f: JsonObject) {
    JsonCard("Identity", "From the SEC file to the names the boards screen.", f)
}

@Composable
private fun MyUniverseCard(u: JsonObject) {
    JsonCard("Our universe", "The rules the next build applies and what is on the list.", u)
}

// ── Files, datasets, fills and the backfill calendar ──────────────────────────────────────────────────────────

@Composable
private fun FileGroup(vm: RcViewModel, x: FetchExtras, f: FetchFile, applied: Applied, queue: BuildQueue?) {
    val c = LocalRc.current
    var open by remember(f.name) { mutableStateOf(false) }
    val fills = f.datasets.count { it.fillCells.isNotEmpty() || it.fillCalendar || it.calendar }
    Column(Modifier.fillMaxWidth()) {
        Row(
            Modifier.fillMaxWidth().height(36.dp).clickable { open = !open },
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(if (open) "▾ ${f.name}" else "▸ ${f.name}", color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.Medium)
            Spacer(Modifier.width(8.dp))
            Text("${f.datasets.size} dataset${if (f.datasets.size == 1) "" else "s"} · $fills with a Fill or a Backfill",
                color = c.muted, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        if (open) f.datasets.forEach { d -> DatasetBox(vm, x, d, applied, queue) }
        HorizontalDivider(color = c.border)
    }
}

@Composable
private fun DatasetBox(vm: RcViewModel, x: FetchExtras, d: FetchDataset, applied: Applied, queue: BuildQueue?) {
    val c = LocalRc.current
    var calOpen by remember(d.dataset) { mutableStateOf(false) }
    var startSet by remember(d.dataset) { mutableStateOf<String?>(null) }
    val cal = x.calendars[calKey(d.dataset)]
    val off = if (x.fillEnabled) "" else " · off: ${x.fillOffWhy ?: ""}"
    Column(Modifier.fillMaxWidth().padding(start = 8.dp, top = 4.dp, bottom = 6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(d.dataset, color = c.fg, fontSize = 12.5.sp, fontWeight = FontWeight.Medium)
            if (d.providers.isNotEmpty()) {
                Spacer(Modifier.width(6.dp))
                Text("· ${d.providers.joinToString(", ")}", color = c.muted, fontSize = 11.sp)
            }
        }
        if (d.fillCells.isNotEmpty()) {
            Text(
                (if (d.fillCalendar) "Fill by tier set: a press opens the Backfill calendar with that set ticked." else "Fill by tier set: a press fills that set of names.") + off,
                color = c.muted, fontSize = 11.sp,
            )
            d.fillCells.forEach { cell ->
                FillCellButton(vm, x, d, cell, applied, queue) { set ->
                    startSet = set
                    calOpen = true
                }
            }
        } else if (d.fillWhy != null) {
            Text("No tier choice: ${d.fillWhy}", color = c.muted, fontSize = 11.sp)
        }
        if (d.calendar && cal != null) {
            RcButton(if (calOpen) "Close calendar" else "Backfill…", onClick = {
                calOpen = !calOpen
                if (!calOpen) startSet = null
            })
        }
        if (calOpen && cal != null && d.calendar) {
            CalendarBox(vm, x, cal, applied, startSet, queue) { calOpen = false; startSet = null }
        }
    }
}

@Composable
private fun FillCellButton(
    vm: RcViewModel,
    x: FetchExtras,
    d: FetchDataset,
    cell: com.revenuechaser.v2.repo.FillCell,
    applied: Applied,
    queue: BuildQueue?,
    onOpen: (String) -> Unit,
) {
    val c = LocalRc.current
    val track = remember(d.dataset, cell.key) { mutableStateOf<PressTrack?>(null) }
    var ask by remember { mutableStateOf(false) }
    val words = if (applied.on[cell.key] == true) "in the universe" else "not in the universe"
    val st = trackState(track.value, queue)
    if (d.fillCalendar) {
        Row(
            Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(c.card2).clickable { onOpen(cell.key) }.padding(8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(Modifier.weight(1f)) {
                Text(cell.label, color = c.bright, fontSize = 12.5.sp)
                Text("$words · ${fmtNum(cell.n)} names", color = c.muted, fontSize = 11.sp, style = Tabular)
            }
            Text("Pick days ▸", color = c.accent, fontSize = 11.sp)
        }
    } else {
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(c.card2).padding(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(cell.label, color = c.bright, fontSize = 12.5.sp)
                    Text("$words · ${fmtNum(cell.n)} names", color = c.muted, fontSize = 11.sp, style = Tabular)
                }
                RcButton("Fill", { ask = true }, enabled = x.fillEnabled)
            }
            if (ask) {
                ConfirmDialog(
                    title = "Fill this set",
                    text = "Fill ${cell.label} of ${d.dataset} (${fmtNum(cell.n)} names)?",
                    confirmLabel = "Fill",
                    onConfirm = {
                        ask = false
                        sendTrack(vm, d.dataset, scopeOf(x.universe, mapOf(cell.key to true), applied).toJson(), track)
                    },
                    onDismiss = { ask = false },
                )
            }
            PressNote(st)
        }
    }
}

private val WORDS = mapOf(
    "filled" to "filled", "partly" to "partly filled", "missing" to "missing",
    "notoff" to "not offered by the provider", "nosess" to "no session", "future" to "not yet",
)

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun CalendarBox(
    vm: RcViewModel,
    x: FetchExtras,
    cal: CalendarInfo,
    applied: Applied,
    startSet: String?,
    queue: BuildQueue?,
    onClose: () -> Unit,
) {
    val c = LocalRc.current
    val u = x.universe
    val today = x.today
    var level by remember(cal.dataset) { mutableStateOf<Level>(Level.Years) }
    var range by remember(cal.dataset) { mutableStateOf(CalRange(null, null, null)) }
    var groups by remember(cal.dataset, startSet) {
        mutableStateOf(cal.sets.associate { s -> s.k to (if (startSet != null) s.k == startSet else applied.on[s.k] == true) })
    }
    val track = remember(cal.dataset) { mutableStateOf<PressTrack?>(null) }
    var pendingFill by remember { mutableStateOf<Pair<JsonObject, Int>?>(null) }
    val names = uniN(u, applied.on)
    val yest = yesterday(today)
    val target = countRange(cal, today, cal.from, yest, applied.on, names)
    val rg = rangeOf(cal, today, range)
    val picked = if (rg.lo <= rg.hi) countRange(cal, today, rg.lo, rg.hi, applied.on, names)
        else com.revenuechaser.v2.repo.Counts(0, 0, 0, 0, 0)
    val todo = picked.missing + picked.partly
    val sets = cal.sets.filter { groups[it.k] == true }
    val ready = x.fillEnabled && rg.picked && rg.done && todo > 0 && (!cal.groups || sets.isNotEmpty())
    val st = trackState(track.value, queue)

    Column(Modifier.fillMaxWidth().padding(top = 4.dp).clip(RoundedCornerShape(10.dp)).background(c.card2).padding(10.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Backfill calendar · ${cal.dataset} · ${cal.provider}", color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
            RcButton("Close", onClose)
        }
        Text(cal.first + ". Press a cell to pick the start of the range, another to pick its end; ▸ on a cell opens its months or days.", color = c.muted, fontSize = 11.sp)
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
            RcChip("All years", on = level is Level.Years, onClick = { level = Level.Years })
            (level as? Level.Months)?.let { lv -> RcChip("${lv.y}", on = true, onClick = { level = Level.Years }) }
            (level as? Level.Days)?.let { lv ->
                RcChip("${lv.y}", onClick = { level = Level.Months(lv.y) })
                RcChip(com.revenuechaser.v2.repo.MONL[lv.m], on = true)
            }
            if (range.a != null) RcChip("Clear the range", onClick = { range = CalRange(null, null, null) })
        }
        if (cal.groups) {
            Text("Which names (C and D are not offered · the universe's sets are ticked at first)", color = c.muted, fontSize = 11.sp)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                cal.sets.forEach { s ->
                    RcChip("${s.label} ${fmtNum(s.n)}", on = groups[s.k] == true, onClick = {
                        groups = groups + (s.k to !(groups[s.k] == true))
                    })
                }
            }
        }
        CalendarGrid(cal, today, level, range, applied, names, { range = pickCell(range, it.a, it.b) }) { level = it }
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            listOf("filled", "partly", "missing", "notoff", "nosess").forEach { s -> RcChip(WORDS[s] ?: s, tone = stateTone(s)) }
        }
        Text(calendarRule(cal), color = c.muted, fontSize = 11.sp)
        Text(
            "Target ${hd(cal.from)} → ${hd(yest)} · ${fmtNum(target.offered)} weekdays · ${pct(target.filled, target.offered)}% filled · ${pct(target.partly, target.offered)}% partly · ${pct(target.missing, target.offered)}% missing",
            color = c.fg, fontSize = 11.sp, style = Tabular,
        )
        if (cal.groups) {
            Text(
                "What a fill would fetch · " + (if (rg.picked) "${hd(rg.lo)} → ${hd(rg.hi)}${if (rg.done) "" else " · press another cell to set the end"}"
                else "no range picked: the whole history, ${hd(rg.lo)} → ${hd(rg.hi)}") +
                    " · ${fmtNum(picked.offered)} weekdays a name, ${fmtNum(todo)} of them not filled",
                color = c.fg, fontSize = 11.sp,
            )
            if (sets.isEmpty()) Text("tick at least one set above", color = c.muted, fontSize = 11.sp)
            else sets.forEach { s ->
                val e = estimate(cal, picked.offered, s.n)
                Text("• ${s.label} · ${fmtNum(s.n)} names · ≈${fmtNum(e.calls)} ${cal.provider} calls · ${nights(cal, e.calls)}",
                    color = c.fg, fontSize = 11.sp, style = Tabular)
            }
        } else {
            if (rg.picked) Text("Picked ${hd(rg.lo)} → ${hd(rg.hi)}${if (rg.done) "" else " · press another cell to set the end"}", color = c.fg, fontSize = 11.sp)
            if (todo > 0) {
                val e = estimate(cal, todo, 0)
                Text("${fmtNum(todo)} sessions to fetch · ≈ ${fmtNum(e.calls)} calls: ${e.how} · ${nights(cal, e.calls)}", color = c.fg, fontSize = 11.sp, style = Tabular)
            } else Text("nothing to fetch in this range", color = c.muted, fontSize = 11.sp)
        }
        Text("an estimate, not a measurement", color = c.muted, fontSize = 11.sp)
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
            RcButton("Fill this range" + (if (cal.groups) " · ${sets.size} of ${cal.sets.size} sets" else ""), {
                if (!ready) return@RcButton
                val body = rangeBody(u, cal, applied, groups, rg.lo, rg.hi)
                val calls = if (cal.groups) sets.sumOf { estimate(cal, picked.offered, it.n).calls }
                else estimate(cal, todo, 0).calls
                pendingFill = body to calls
            }, enabled = ready)
            PressNote(st)
        }
        Text(if (x.fillEnabled) "puts one request in the queue for the range and the sets" else (x.fillOffWhy ?: ""), color = c.muted, fontSize = 11.sp)
    }

    pendingFill?.let { (body, calls) ->
        val detail = if (cal.groups) sets.joinToString("; ") { s ->
            val e = estimate(cal, picked.offered, s.n)
            "${s.label}: ≈${fmtNum(e.calls)} ${cal.provider} calls (${nights(cal, e.calls)})"
        } else {
            val e = estimate(cal, todo, 0)
            "${e.how} · ${nights(cal, e.calls)}"
        }
        RcEstimateDialog(
            description = "Fill ${hd(rg.lo)} → ${hd(rg.hi)} of ${cal.dataset}.",
            pricePerCall = detail,
            calls = calls,
            confirmLabel = "Queue it",
            onConfirm = {
                pendingFill = null
                sendTrack(vm, cal.dataset, body, track)
            },
            onDismiss = { pendingFill = null },
        )
    }
}

/** The cells of the open level: the years, a year's months, or a month's days under their weekdays. */
@Composable
fun CalendarGrid(
    cal: CalendarInfo, today: String, level: Level, range: CalRange, applied: Applied, names: Int, onPick: (CalCell) -> Unit, onLevel: (Level) -> Unit,
) {
    val c = LocalRc.current
    val end = range.b ?: range.aEnd
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        val dayCells = cells(cal, today, level)
        val cols = if (level is Level.Days) 7 else 4
        if (level is Level.Days) {
            Row(Modifier.fillMaxWidth()) {
                listOf("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun").forEach {
                    Text(it, color = c.muted, fontSize = 11.sp, modifier = Modifier.weight(1f))
                }
            }
        }
        dayCells.chunked(cols).forEach { row ->
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(2.dp)) {
                row.forEach { cell -> Box(Modifier.weight(1f)) { if (!cell.blank) CalCellView(c, cal, today, level, cell, range, end, applied, names, { onPick(cell) }, onLevel) } }
                repeat(cols - row.size) { Spacer(Modifier.weight(1f)) }
            }
        }
    }
}

private fun stateTone(s: String): String? = when (s) {
    "filled" -> "pos"; "partly" -> "amber"; "missing" -> "neg"; else -> null
}

@Composable
private fun CalCellView(
    c: com.revenuechaser.v2.contract.RcColors,
    cal: CalendarInfo,
    today: String,
    level: Level,
    cell: CalCell,
    range: CalRange,
    end: String?,
    applied: Applied,
    names: Int,
    onPick: () -> Unit,
    onLevel: (Level) -> Unit,
) {
    val st: String
    var sub = ""
    if (cell.kind == "d") st = dayState(cal, today, cell.a, applied.on, names)
    else {
        val n = countRange(cal, today, cell.a, cell.b, applied.on, names)
        st = periodState(n)
        if (n.offered > 0) sub = "${kotlin.math.floor(pct(n.filled, n.offered)).toInt()}%"
        else if (st == "notoff") sub = "not offered"
    }
    val inRange = range.a != null && end != null && cell.b >= range.a && cell.a <= end
    val disabled = cell.kind == "d" && (st == "nosess" || st == "future")
    val bg = when (st) {
        "filled" -> c.posSoft
        "partly" -> c.amberSoft
        "missing" -> c.negSoft
        else -> c.card
    }
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Column(
            Modifier.fillMaxWidth().height(44.dp).clip(RoundedCornerShape(6.dp))
                .background(if (inRange) c.accentSoft else bg)
                .then(if (!disabled) Modifier.clickable(onClick = onPick) else Modifier)
                .padding(2.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center,
        ) {
            Text(cell.lab, color = if (disabled) c.muted else c.fg, fontSize = 11.sp, style = Tabular)
            if (sub.isNotEmpty()) Text(sub, color = c.muted, fontSize = 11.sp, style = Tabular, maxLines = 1)
        }
        if (cell.kind != "d") {
            Text(
                "▸",
                color = c.accent,
                fontSize = 11.sp,
                modifier = Modifier.clickable {
                    if (cell.kind == "y") onLevel(Level.Months(cell.y ?: 0))
                    else onLevel(Level.Days((level as? Level.Months)?.y ?: 0, cell.m ?: 0))
                },
            )
        }
    }
}
