package com.revenuechaser.v2.ui.settings

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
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
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.RcViewModel
import com.revenuechaser.v2.repo.LLM_RESET_PATH
import com.revenuechaser.v2.repo.LLM_SAVE_PATH
import com.revenuechaser.v2.repo.LlmAnswer
import com.revenuechaser.v2.repo.LlmJob
import com.revenuechaser.v2.repo.LlmWriter
import com.revenuechaser.v2.repo.NO_BACKUP
import com.revenuechaser.v2.repo.Pick
import com.revenuechaser.v2.repo.backupChoices
import com.revenuechaser.v2.repo.changesFor
import com.revenuechaser.v2.repo.llmSaveBody
import com.revenuechaser.v2.repo.parseLlmAnswerText
import com.revenuechaser.v2.repo.pickBackup
import com.revenuechaser.v2.repo.pickOf
import com.revenuechaser.v2.repo.pickProvider
import com.revenuechaser.v2.repo.picksOf
import com.revenuechaser.v2.repo.writerGreyed
import com.revenuechaser.v2.ui.LocalRc
import com.revenuechaser.v2.ui.RcButton
import com.revenuechaser.v2.ui.RcNotice
import com.revenuechaser.v2.ui.RcSkeletonRows
import com.revenuechaser.v2.ui.letters

/** The picks as a flat [job, provider, model, backup, backup model, ...] list, so unsaved choices survive a rotation. */
internal val PicksSaver = Saver<Map<String, Pick>?, ArrayList<String>>(
    save = { m -> m?.flatMapTo(ArrayList()) { (job, p) -> listOf(job, p.provider, p.model, p.backup, p.backupModel) } },
    restore = { l -> l.chunked(5).associate { (job, provider, model, backup, backupModel) -> job to Pick(provider, model, backup, backupModel) } },
)

/** Posts [path] with a JSON body and answers with the HTTP code and text; a screenshot test answers by itself. */
internal typealias LlmPress = (path: String, body: String, done: (Result<Pair<Int, String>>) -> Unit) -> Unit

@Composable
internal fun LlmSection(
    vm: RcViewModel,
    press: LlmPress = { path, body, done -> vm.settingsPress(path, body, "v2", plain = false, done = done) },
    onLeave: () -> Unit,
) {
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
    val pending = jobs.count { job -> job.writerKey in changes.keys || job.backupWriterKey in changes.keys }
    val dirty = pending > 0
    /** The confirm is about a backup alone when no job's main pair moved. */
    val onlyBackup = jobs.none { it.writerKey in changes.keys }

    val go = { reset: Boolean, confirm: Boolean ->
        busy = true
        note = null
        ask = null
        val body = if (reset) "{}" else llmSaveBody(changes, confirm).toString()
        val path = if (reset) LLM_RESET_PATH else LLM_SAVE_PATH
        press(path, body) { res ->
            busy = false
            res.onSuccess { (code, text) ->
                when (val a = parseLlmAnswerText(code, text, confirm)) {
                    is LlmAnswer.Saved -> {
                        vm.settings.llm.parsed.value = vm.settings.llm.parsed.value?.copy(jobs = a.jobs)
                        picks = picksOf(a.jobs); seededFrom = a.jobs
                        note = "Saved: each job uses its models the next time it starts."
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
            "One main and one backup model per job, used from the next time the job starts. The backup starts when the main one is busy or " +
                "fails; SEC reads wait while it is busy and use the backup only when it fails. Every paid backup stops at the " +
                "day cap and the DeepSeek API runs off-peak only; then the job waits for its main model.",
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
        jobs.forEach { job ->
            val pick = effective[job.job] ?: pickOf(job)
            val chosen = job.writers.firstOrNull { it.provider == pick.provider }
            val second = job.writers.firstOrNull { it.provider == pick.backup }
            val put = { p: Pick -> picks = effective + (job.job to p) }
            SettingsCard {
                Text(job.label, color = c.bright, fontSize = 12.5.sp)
                PairRow("Main") {
                    LlmMenu(chosen?.let(::shortName) ?: pick.provider, "${job.label}: provider", Modifier.width(88.letters), !busy && job.writers.isNotEmpty(),
                        job.writers.map { w ->
                            val grey = writerGreyed(w, job)
                            val why = w.missing?.let { " (needs $it)" } ?: if (grey) " (not for this job)" else ""
                            Choice(w.label + why, !grey) { put(pickProvider(job, w.provider, pick)) }
                        })
                    LlmMenu(pick.model, "${job.label}: model", Modifier.weight(1f), !busy && chosen != null,
                        chosen?.models.orEmpty().map { m -> Choice(m) { put(pick.copy(model = m)) } }, small = true)
                }
                PairRow("Backup") {
                    if (job.noBackup.isNotEmpty() || job.backupWriterKey == null) {
                        Text("none" + if (job.noBackup.isEmpty()) "" else " · ${job.noBackup}", color = c.muted, fontSize = 12.5.sp)
                    } else {
                        LlmMenu(second?.let(::shortName) ?: "None", "${job.label}: backup provider", Modifier.width(88.letters), !busy,
                            listOf(Choice("None") { put(pickBackup(job, NO_BACKUP, pick)) }) +
                                backupChoices(job, pick).map { w -> Choice(w.label) { put(pickBackup(job, w.provider, pick)) } })
                        if (second != null) {
                            LlmMenu(pick.backupModel, "${job.label}: backup model", Modifier.weight(1f), !busy,
                                second.models.map { m -> Choice(m) { put(pick.copy(backupModel = m)) } }, small = true)
                        }
                    }
                }
            }
        }
        SettingsCard {
            Text(
                if (pending == 0) "Every job runs on the models shown"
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
            description = if (onlyBackup) "Use a paid backup?" else "Move to a paid writer?",
            pricePerCall = paidText,
            calls = null,
            confirmLabel = if (onlyBackup) "Save, paid backup" else "Save, paid",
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

/** The writer's name in a menu 88 dp wide: "DeepSeek API (paid, off-peak)" is DeepSeek there; the open menu has the whole label. */
private fun shortName(w: LlmWriter): String = w.label.substringBefore(' ').ifEmpty { w.provider }

private class Choice(val label: String, val enabled: Boolean = true, val onPick: () -> Unit)

/** One pair of a job: its name, then its menus. */
@Composable
private fun PairRow(name: String, content: @Composable RowScope.() -> Unit) {
    Row(Modifier.fillMaxWidth().heightIn(min = 28.dp), horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(name, color = LocalRc.current.muted, fontSize = 12.5.sp, modifier = Modifier.width(52.letters))
        content()
    }
}

/** A 28 dp field that opens a menu; what is chosen stands in it. */
@Composable
private fun LlmMenu(shown: String, about: String, modifier: Modifier, enabled: Boolean, choices: List<Choice>, small: Boolean = false) {
    val c = LocalRc.current
    var open by remember { mutableStateOf(false) }
    val shape = RoundedCornerShape(6.dp)
    Box(modifier) {
        Row(
            Modifier.fillMaxWidth().height(28.dp).clip(shape).border(1.dp, c.inputBorder, shape).background(c.inputBg)
                .clickable(enabled = enabled, onClickLabel = about, role = Role.DropdownList) { open = true }
                .alpha(if (enabled) 1f else 0.55f).padding(horizontal = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(shown, color = c.fg, fontSize = if (small) 11.5.sp else 12.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            Text("▾", color = c.muted, fontSize = 11.sp)
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }, containerColor = c.card) {
            choices.forEach { choice ->
                DropdownMenuItem(
                    text = { Text(choice.label, color = if (choice.enabled) c.fg else c.muted, fontSize = 12.5.sp) },
                    enabled = choice.enabled,
                    onClick = { open = false; choice.onPick() },
                )
            }
        }
    }
}
