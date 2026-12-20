package com.revenuechaser.v2.ui.settings

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.Saver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.RcViewModel
import com.revenuechaser.v2.repo.LLM_RESET_PATH
import com.revenuechaser.v2.repo.LLM_SAVE_PATH
import com.revenuechaser.v2.repo.LlmAnswer
import com.revenuechaser.v2.repo.LlmJob
import com.revenuechaser.v2.repo.Pick
import com.revenuechaser.v2.repo.changesFor
import com.revenuechaser.v2.repo.llmSaveBody
import com.revenuechaser.v2.repo.parseLlmAnswerText
import com.revenuechaser.v2.repo.pickProvider
import com.revenuechaser.v2.repo.picksOf
import com.revenuechaser.v2.repo.writerGreyed
import com.revenuechaser.v2.ui.LocalRc
import com.revenuechaser.v2.ui.RcButton
import com.revenuechaser.v2.ui.RcNotice
import com.revenuechaser.v2.ui.RcSkeletonRows
import com.revenuechaser.v2.ui.Tabular
import com.revenuechaser.v2.ui.age

/** The picks as a flat [job, provider, model, ...] list, so unsaved choices survive a rotation. */
internal val PicksSaver = Saver<Map<String, Pick>?, ArrayList<String>>(
    save = { m -> m?.flatMapTo(ArrayList()) { (job, p) -> listOf(job, p.provider, p.model) } },
    restore = { l -> l.chunked(3).associate { (job, provider, model) -> job to Pick(provider, model) } },
)

@Composable
fun LlmSection(vm: RcViewModel, onLeave: () -> Unit) {
    val c = LocalRc.current
    val ui = laneUi(vm.settings.llm)
    val card = ui.parsed
    val jobs = card?.jobs.orEmpty()
    var picks by rememberSaveable(stateSaver = PicksSaver) { mutableStateOf<Map<String, Pick>?>(null) }
    var busy by remember { mutableStateOf(false) }
    var note by remember { mutableStateOf<String?>(null) }
    var ask by remember { mutableStateOf<String?>(null) }
    var resetAsk by remember { mutableStateOf(false) }
    var unsavedAsk by remember { mutableStateOf(false) }
    var askLeave by remember { mutableStateOf(false) }

    var seededFrom by remember { mutableStateOf<List<LlmJob>?>(null) }
    // Re-seed from the server when nothing is pending, so a change made on the web is not shown as a phone edit.
    LaunchedEffect(jobs) {
        if (card == null) return@LaunchedEffect
        val p = picks
        // After a rotation the picks come back but the seed does not: the jobs held by the view model are that seed.
        val seed = seededFrom ?: jobs
        if (p == null || changesFor(seed, p).isEmpty()) {
            picks = picksOf(jobs); seededFrom = jobs
        } else {
            seededFrom = seed
        }
    }
    val effective = picks ?: picksOf(jobs)
    val changes = changesFor(jobs, effective)
    val pending = jobs.count { job -> job.writerKey != null && job.writerKey in changes }
    val dirty = pending > 0
    val paid = jobs.filter { it.paid }

    val go = { reset: Boolean, confirm: Boolean ->
        busy = true
        note = null
        ask = null
        val body = if (reset) "{}" else llmSaveBody(changes, confirm).toString()
        val path = if (reset) LLM_RESET_PATH else LLM_SAVE_PATH
        vm.settingsPress(path, body, "v2", plain = false) { res ->
            busy = false
            res.onSuccess { (code, text) ->
                when (val a = parseLlmAnswerText(code, text, confirm)) {
                    is LlmAnswer.Saved -> {
                        vm.settings.llm.parsed.value = vm.settings.llm.parsed.value?.copy(jobs = a.jobs)
                        picks = picksOf(a.jobs); seededFrom = a.jobs
                        note = "Saved: each job uses its pair the next time it starts."
                    }
                    is LlmAnswer.Confirm -> ask = a.paid
                    is LlmAnswer.Refused -> note = a.detail
                }
            }.onFailure { note = "Not saved: ${it.message ?: "could not reach the dashboard"}" }
        }
    }

    BackHandler(enabled = dirty) { unsavedAsk = true }
    if (unsavedAsk) {
        RcUnsavedDialog(
            listOf("LLM writers: $pending job${if (pending == 1) "" else "s"} moved, not saved"),
            onDiscard = { unsavedAsk = false; onLeave() },
            onCancel = { unsavedAsk = false },
        )
    }
    if (askLeave) {
        RcUnsavedDialog(listOf("LLM writers: $pending job${if (pending == 1) "" else "s"} moved, not saved"),
            onDiscard = { askLeave = false; onLeave() }, onCancel = { askLeave = false })
    }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(8.dp)) {
        SettingHead(
            "LLM writers",
            "One writer per job. A saved pair is used the next time the job starts; a run already going keeps its pair.",
        )
        if (ui.snapshot?.problem != null && card == null) {
            RcNotice(ui.snapshot!!.problem!!.sentence)
            return@Column
        }
        if (ui.busy && card == null) {
            RcSkeletonRows(listOf(24f, 20f, 16f, 20f, 10f), rows = 6)
            return@Column
        }
        if (card == null) {
            RcNotice("The LLM writers could not be read.")
            return@Column
        }
        if (paid.isEmpty()) RcChip("Paid writers: none")
        else RcChip("${paid.size} on a paid writer: ${paid.joinToString(", ") { it.label }}", tone = "amber")
        jobs.forEach { job ->
            val pick = effective[job.job] ?: Pick(job.provider, job.model)
            val chosen = job.writers.firstOrNull { it.provider == pick.provider }
            val moved = pick.provider != job.provider || pick.model != job.model
            SettingsCard {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(job.label, color = c.bright, fontSize = 12.5.sp, modifier = Modifier.weight(1f))
                    if (moved) RcChip("moved", tone = "amber")
                    else RcChip(if ((chosen?.paid ?: job.paid)) "paid · off-peak" else "no fee",
                        tone = if ((chosen?.paid ?: job.paid)) "amber" else null)
                }
                Text(job.where, color = c.muted, fontSize = 11.sp)
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                    Box {
                        RcButton(pick.provider, {}, enabled = !busy && job.writers.isNotEmpty())
                        var open by remember { mutableStateOf(false) }
                        // The click above opens the menu by recomposition of the state below.
                        Box(Modifier.matchParentSize().clickable(enabled = !busy && job.writers.isNotEmpty()) { open = true })
                        DropdownMenu(expanded = open, onDismissRequest = { open = false }, containerColor = c.card) {
                            job.writers.forEach { w ->
                                val grey = writerGreyed(w, job)
                                val label = w.label + (w.missing?.let { " (needs $it)" }
                                    ?: if (w.selectable == false) " (not for this job)" else "")
                                DropdownMenuItem(
                                    text = { Text(label, color = if (grey) c.muted else c.fg, fontSize = 12.5.sp) },
                                    enabled = !grey,
                                    onClick = {
                                        open = false
                                        picks = effective + (job.job to pickProvider(job, w.provider, pick))
                                    },
                                )
                            }
                        }
                    }
                    Box {
                        RcButton(pick.model, {}, enabled = !busy && chosen != null)
                        var open by remember { mutableStateOf(false) }
                        Box(Modifier.matchParentSize().clickable(enabled = !busy && chosen != null) { open = true })
                        DropdownMenu(expanded = open, onDismissRequest = { open = false }, containerColor = c.card) {
                            (chosen?.models ?: listOf(pick.model)).forEach { m ->
                                DropdownMenuItem(
                                    text = { Text(m, color = c.fg, fontSize = 12.5.sp, style = Tabular) },
                                    onClick = { open = false; picks = effective + (job.job to Pick(pick.provider, m)) },
                                )
                            }
                        }
                    }
                }
            }
        }
        SettingsCard {
            Text(
                if (pending == 0) "Every job runs on the pair shown"
                else "$pending job${if (pending == 1) "" else "s"} moved, not saved",
                color = if (pending == 0) c.muted else c.amber, fontSize = 11.sp,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                RcButton("Save", { if (pending > 0) go(false, false) }, enabled = !busy && pending > 0)
                RcButton("Undo", { picks = picksOf(jobs); seededFrom = jobs }, enabled = !busy && pending > 0)
                RcButton("Reset to defaults", { resetAsk = true }, enabled = !busy)
            }
            note?.let { RcNotice(it) }
        }
    }

    ask?.let { paidText ->
        RcEstimateDialog(
            description = "Move to a paid writer?",
            pricePerCall = paidText,
            calls = null,
            confirmLabel = "Save, paid",
            onConfirm = { go(false, true) },
            onDismiss = { ask = null },
        )
    }
    if (resetAsk) {
        ConfirmDialog(
            title = "Reset to defaults",
            text = "Put every LLM job back on its default writer and model?",
            confirmLabel = "Reset",
            onConfirm = { resetAsk = false; go(true, false) },
            onDismiss = { resetAsk = false },
        )
    }
}
