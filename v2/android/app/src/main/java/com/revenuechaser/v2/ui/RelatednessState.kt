package com.revenuechaser.v2.ui

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.Lane
import com.revenuechaser.v2.repo.RefreshState
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.repo.runRefresh
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withContext
import java.io.IOException

/** A company's peers, for the run they were scored in; [list] is null when they did not load. */
class RelPeers(val run: RelRun, val ticker: String, val list: List<RelPeer>?)

/** The board's lanes and the peers of the company on screen (`RelatednessScreen.tsx`): each is drawn only with its run. */
class RelState(private val door: Door, private val repo: Repository, private val pollMs: Long = 2_000L) {
    val board = Lane(::parseRel)
    val head = Lane(::parseRelHead)
    /** The run for which the totals were asked: until then a missing one is only not here yet. */
    val headAsked = MutableStateFlow<String?>(null)
    val peers = MutableStateFlow<RelPeers?>(null)
    val refresh = MutableStateFlow<RefreshState>(RefreshState.Idle)
    private var focal: String? = null
    /** The run of a part that was not on screen, for which the board was read again once. */
    private var followed: String? = null

    suspend fun read() {
        board.run(repo, REL_BOARD, "api/v1/boards/$REL_BOARD")
        head.run(repo, "$REL_BOARD.rel-head", "api/v1/boards/$REL_BOARD/part/rel-head")
        headAsked.value = board.parsed.value?.runId
        settle()
    }

    /** The company on screen; its peers follow. */
    suspend fun open(ticker: String?) {
        focal = ticker
        settle()
    }

    /** "Try again": a newer run may be whole by now. */
    suspend fun again() {
        followed = null
        peers.value = null
        settle()
    }

    private suspend fun settle() {
        val run = board.parsed.value ?: return
        val ticker = focal ?: return
        if (peers.value.let { it != null && it.run === run && it.ticker == ticker && it.list != null }) return
        val found = withContext(Dispatchers.IO) { runCatching { part(ticker, run) } }
        // Another company, or another run, was opened meanwhile: that one reads its own.
        if (focal != ticker || board.parsed.value !== run) return
        val (of, list) = found.getOrNull() ?: (null to null)
        if (of != null && of != run.runId && followed != of) {
            followed = of
            return read()
        }
        peers.value = RelPeers(run, ticker, list.takeIf { of == run.runId })
    }

    /** The run of the part and the company's peers; without a part (404) the company has none in this run. */
    private fun part(ticker: String, run: RelRun): Pair<String?, List<RelPeer>> {
        val (code, body) = door.getText(relPartPath(ticker, run.shards))
        return when (code) {
            404 -> run.runId to emptyList()
            in 200..299 -> parseRelPeers(body, ticker)
            else -> throw IOException("HTTP $code")
        }
    }

    /** REFRESH: the store-only run, then the board again. The weekly Fetch has no press here. */
    suspend fun press() {
        if (refresh.value == RefreshState.Running) return
        refresh.value = RefreshState.Running
        val note = withContext(Dispatchers.IO) { runRefresh(door, "$REL_BOARD/refresh", pollMs) }
        if (note == null) read()
        refresh.value = note?.let { RefreshState.Failed(it) } ?: RefreshState.Idle
    }
}
