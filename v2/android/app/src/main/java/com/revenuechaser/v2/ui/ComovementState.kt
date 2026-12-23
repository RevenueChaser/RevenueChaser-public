package com.revenuechaser.v2.ui

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.Lane
import com.revenuechaser.v2.repo.RefreshState
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.repo.runRefresh
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.withContext
import java.io.IOException

/** A press that computes [setting]: the job may stand behind another one in the queue. */
data class CoJob(val setting: CoSetting, val status: String, val since: Long)

/** Which setting is asked for ([wanted]; null is the board's own) and what came of it. */
data class CoPick(
    val wanted: CoSetting? = null,
    /** The last part read, with the setting it was read for: on screen only with the run it was written for. */
    val part: Pair<CoSetting, CoRun>? = null,
    /** The setting and run for which there is no part: only a press computes it. */
    val missing: Pair<CoSetting, String>? = null,
    val job: CoJob? = null,
    val note: String? = null,
    val unread: String? = null,
) {
    fun shown(board: CoRun?): CoView? {
        val own = board?.view ?: return null
        val part = part?.takeIf { (setting, run) -> setting == wanted && run.runId == board.runId }
        return part?.second?.view ?: own
    }
}

/** The board's lane and the web's setting flow (`ComovementScreen.tsx`): the envelope is the board's own setting, another
 * one is a part of the same run, and only a press starts the job that writes a part. */
class CoState(private val door: Door, private val repo: Repository, private val pollMs: Long = 2_000L) {
    val board = Lane(::parseCo)
    val pick = MutableStateFlow(CoPick())
    val refresh = MutableStateFlow<RefreshState>(RefreshState.Idle)
    /** The run of a part that was not on screen, for which the envelope was read again once. */
    private var followed: String? = null
    /** Counts the settings picked from a view, so a job's answer never replaces a later choice. */
    private var picks = 0

    suspend fun read() {
        board.run(repo, CO_BOARD, "api/v1/boards/$CO_BOARD")
        settle()
    }

    /** A setting from a saved view; null is the board's own. */
    suspend fun want(setting: CoSetting?) {
        picks += 1
        pick.update { it.copy(wanted = setting, note = null) }
        settle()
    }

    /** The part of the setting asked for, when this run has one. A part of a newer run brings that run in. */
    private suspend fun settle() {
        val run = board.parsed.value ?: return
        val at = pick.value
        val setting = at.wanted
        if (setting == null || setting == run.view?.head?.setting) return pick.update { it.copy(missing = null, unread = null) }
        if (at.part?.first == setting && at.part.second.runId == run.runId) return pick.update { it.copy(missing = null, unread = null) }
        if (at.missing == setting to run.runId) return
        val found = try {
            part(setting)
        } catch (e: IOException) {
            if (pick.value.wanted != setting) return
            val words = coWords(setting, run.view?.head?.controls.orEmpty())
            return pick.update { it.copy(missing = null, unread = "Could not read $words (${e.message}); the board's own setting is shown.") }
        }
        if (pick.value.wanted != setting) return
        if (found != null && found.runId != run.runId && followed != found.runId) {
            followed = found.runId
            return read()
        }
        pick.update {
            if (found?.runId == run.runId) it.copy(part = setting to found, missing = null, unread = null)
            else it.copy(missing = setting to run.runId, unread = null)
        }
    }

    /** A press: the setting's part when the run has it, else the job that writes it, then the part. */
    suspend fun compute(setting: CoSetting) {
        val run = board.parsed.value
        val own = run?.view?.head?.setting ?: return
        if (pick.value.job != null) return
        if (setting == own) return want(null)
        val before = picks
        fun step(status: String) = pick.update { it.copy(job = CoJob(setting, status, it.job?.since ?: System.currentTimeMillis()), note = null) }
        step("asking")
        var refused: String? = null
        try {
            var found = part(setting)
            // No part, or an old run's that `settle` has already looked up.
            if (found == null || (found.runId != run.runId && followed == found.runId)) {
                step("queued")
                refused = withContext(Dispatchers.IO) { runRefresh(door, coRoute(setting), pollMs, "Compute", ::step) }
                found = if (refused == null) part(setting) else null
                if (refused == null && found == null) refused = "The board was built again meanwhile. Press the setting once more."
            }
            // A view picked meanwhile stays: it is the later choice.
            if (found != null && picks == before) {
                pick.update { it.copy(wanted = setting, part = setting to found, missing = null, unread = null) }
                settle()
            }
        } catch (e: IOException) {
            refused = "Compute failed: ${e.message}"
        } finally {
            pick.update { it.copy(job = null, note = refused) }
        }
    }

    /** REFRESH: v1's store-only run, then the board again. Its parts went with the old run. */
    suspend fun press() {
        if (refresh.value == RefreshState.Running) return
        refresh.value = RefreshState.Running
        val note = withContext(Dispatchers.IO) { runRefresh(door, "$CO_BOARD/refresh", pollMs) }
        if (note == null) read()
        refresh.value = note?.let { RefreshState.Failed(it) } ?: RefreshState.Idle
    }

    /** A setting's part with the run it was written for; null when there is none. */
    private suspend fun part(setting: CoSetting): CoRun? = withContext(Dispatchers.IO) {
        val (code, body) = door.getText(coPartPath(setting))
        when {
            code == 404 -> null
            // A part older than this screen has no head: like a missing one, a press writes it again.
            code in 200..299 -> (runCatching { parseCo(body.encodeToByteArray()) }.getOrNull() ?: throw IOException("not readable")).takeIf { it.view != null }
            else -> throw IOException("HTTP $code")
        }
    }
}
