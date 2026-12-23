package com.revenuechaser.v2.ui

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.Lane
import com.revenuechaser.v2.repo.RefreshState
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.repo.runRefresh
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import java.net.URLEncoder
import kotlin.math.min

/** The rows of [run] read so far: whole parts, in the board's order. */
class F13Rows(val run: F13Run, val lines: List<F13Line>, val have: Int, val failed: String? = null) {
    val complete get() = have >= run.indexParts
}

/** The opened row: [detail] is null when the board has no such ticker, or when it did not load ([failed] says why). */
class F13Open(val run: F13Run, val ticker: String, val detail: F13Detail?, val failed: String? = null)

/** What is read live beside it; [sections] is null when it did not load. */
class F13Beside(val ticker: String, val sections: List<F13Section>?)

/** Whether the rows of [run] are the live ones, as the dashboard says it. */
class F13Now(val run: F13Run, val live: F13Live)

private sealed interface Part {
    class Here(val data: JsonObject) : Part
    class Other(val run: String) : Part
    class Failed(val detail: String) : Part
}

private const val DRAWN_AGAIN = "the board is being drawn again"
/** Parts read at once: some 25 hold the board. */
private const val AT_ONCE = 4

/** What the SEC 13F screen reads (`load.ts`): the envelope, the `ix-` parts as the view needs them, one row's detail and its
 * live extras. Every part is of one run: a part of another one means that the board was drawn again, and the envelope is
 * read again, once for each such run. */
class Sec13fState(private val door: Door, private val repo: Repository, private val pollMs: Long = 2_000L) {
    val board = Lane(::parseF13)
    val rows = MutableStateFlow<F13Rows?>(null)
    val opened = MutableStateFlow<F13Open?>(null)
    val beside = MutableStateFlow<F13Beside?>(null)
    val now = MutableStateFlow<F13Now?>(null)
    val refresh = MutableStateFlow<RefreshState>(RefreshState.Idle)
    private var want = 0
    private var ticker: String? = null
    private var reading = false
    /** The run of a part that was not on screen, for which the board was read again once. */
    private var followed: String? = null

    suspend fun read() {
        board.run(repo, F13_BOARD, "api/v1/boards/$F13_BOARD")
        // The regular check also asks again for the rows that did not load.
        rows.value?.let { if (it.failed != null) rows.value = F13Rows(it.run, it.lines, it.have) }
        readNow()
        settle()
    }

    /** The view needs the first [parts] index parts. */
    suspend fun want(parts: Int) {
        want = parts
        settleRows()
    }

    /** The row on screen, or none; its extras are read each time it is opened. */
    suspend fun open(name: String?) {
        ticker = name
        if (name == null) return
        coroutineScope {
            launch { settleOpened() }
            launch { readBeside(name) }
        }
    }

    /** "Try again": a newer run may be whole by now. */
    suspend fun again() {
        followed = null
        opened.value = null
        rows.value?.let { rows.value = F13Rows(it.run, it.lines, it.have) }
        settle()
    }

    /** The opened row does not wait for the parts of the list. */
    private suspend fun settle() = coroutineScope {
        launch { settleRows() }
        launch { settleOpened() }
    }

    /** Refresh: v1's own draw of the page from the store, then the board again. */
    suspend fun press() {
        if (refresh.value == RefreshState.Running) return
        refresh.value = RefreshState.Running
        val note = withContext(Dispatchers.IO) { runRefresh(door, F13_BOARD, pollMs) }
        if (note == null) read()
        refresh.value = note?.let { RefreshState.Failed(it) } ?: RefreshState.Idle
    }

    private suspend fun settleRows() {
        if (reading) return
        reading = true
        try {
            while (true) {
                val run = board.parsed.value ?: return
                val at = rows.value?.takeIf { it.run === run } ?: F13Rows(run, run.first, 0).also { rows.value = it }
                val to = min(want, run.indexParts)
                if (at.failed != null || at.have >= to) return
                val asked = (at.have until min(to, at.have + AT_ONCE)).map { run.indexKey(it) }
                val got = coroutineScope { asked.map { async(Dispatchers.IO) { part(run, it) } }.awaitAll() }
                val more = withContext(Dispatchers.Default) { runCatching { got.takeWhile { it is Part.Here }.map { f13Lines((it as Part.Here).data) } } }
                val packs = more.getOrDefault(emptyList())
                if (board.parsed.value !== run) continue
                val next = F13Rows(run, at.lines + packs.flatten(), at.have + packs.size)
                rows.value = when (val stop = got.getOrNull(packs.size)) {
                    null -> next
                    is Part.Here -> F13Rows(run, next.lines, next.have, "a part of the rows is not readable")
                    is Part.Failed -> F13Rows(run, next.lines, next.have, stop.detail)
                    is Part.Other -> if (follow(stop.run)) next else F13Rows(run, next.lines, next.have, DRAWN_AGAIN)
                }
            }
        } finally {
            reading = false
        }
    }

    private suspend fun settleOpened() {
        val run = board.parsed.value ?: return
        val name = ticker ?: return
        if (opened.value.let { it != null && it.run === run && it.ticker == name && it.failed == null }) return
        val got = withContext(Dispatchers.IO) { part(run, run.detailKey(name)) }
        val found = runCatching { (got as? Part.Here)?.let { parseF13Detail(it.data, name, run.cols) } }
        // Another row, or another run, was opened meanwhile: that one reads its own.
        if (ticker != name || board.parsed.value !== run) return
        opened.value = when (got) {
            is Part.Here -> F13Open(run, name, found.getOrNull(), if (found.isFailure) "it is not readable" else null)
            is Part.Failed -> F13Open(run, name, null, got.detail)
            is Part.Other -> {
                if (follow(got.run)) return settleOpened()
                F13Open(run, name, null, DRAWN_AGAIN)
            }
        }
    }

    /** Reads the board again for a run met for the first time; false for one met before. */
    private suspend fun follow(run: String): Boolean {
        if (followed == run) return false
        followed = run
        board.run(repo, F13_BOARD, "api/v1/boards/$F13_BOARD")
        return true
    }

    private fun part(run: F13Run, key: String): Part = try {
        val (code, body) = door.getText("api/v1/boards/$F13_BOARD/part/$key")
        if (code !in 200..299) Part.Failed("HTTP $code")
        else {
            val o = json.parseToJsonElement(body) as JsonObject
            val of = o.str("run_id") ?: ""
            if (of != run.runId) Part.Other(of) else Part.Here(o.obj("data")!!)
        }
    } catch (e: Exception) {
        Part.Failed(e.javaClass.simpleName)
    }

    private suspend fun readBeside(name: String) {
        beside.value = null
        val sections = withContext(Dispatchers.IO) {
            runCatching { lookup("${URLEncoder.encode(name, "UTF-8")}/extras")?.let(::f13Extras) }.getOrNull()
        }
        if (ticker == name) beside.value = F13Beside(name, sections)
    }

    /** No answer says nothing about the rows. */
    private suspend fun readNow() {
        val run = board.parsed.value ?: return
        val o = withContext(Dispatchers.IO) { runCatching { lookup("v2/state") }.getOrNull() } ?: return
        now.value = F13Now(run, F13Live(o.str("stamp"), o.truthy("drawing")))
    }

    /** One of the dashboard's own answers, through the door's proxy; null when it is not one. */
    private fun lookup(path: String): JsonObject? {
        val (code, body) = door.getText("api/v1/proxy/api/sec_13f/$path")
        return if (code in 200..299) (json.parseToJsonElement(body) as? JsonObject)?.takeIf { it.truthy("ok") } else null
    }
}
