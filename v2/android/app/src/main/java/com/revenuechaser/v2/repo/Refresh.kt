package com.revenuechaser.v2.repo

import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import java.io.IOException

/** The REFRESH press's state (D7 = B): the top bar reads [Running] and disables the press; [Failed] is the notice. */
sealed interface RefreshState {
    data object Idle : RefreshState
    data object Running : RefreshState
    data class Failed(val sentence: String) : RefreshState
}

/** The board's own job route (plan 4.6: never hard-coded to Fundamentals). */
fun runPath(board: String) = "api/v1/proxy/run/$board"
const val JOB_PATH = "api/v1/proxy/api/job/"
private const val POLL_MS = 2_000L

private fun answer(body: String): JsonObject =
    runCatching { Json.parseToJsonElement(body).jsonObject }.getOrDefault(JsonObject(emptyMap()))

private fun JsonObject.text(key: String): String? = (this[key] as? JsonPrimitive)?.takeIf { it.isString }?.content

/** v1's job route through the door: `POST run/<board>` with `no_fetch=1` (model only, no network), then
 * `GET api/job/<id>` until it ends. Returns null when the job is done, else the dashboard's words for the notice, after
 * [word], the press's own name. [onStatus] hears the job's state at every poll. */
suspend fun runRefresh(
    door: Door, board: String = "module_fundamentals", pollMs: Long = POLL_MS, word: String = "Refresh", onStatus: (String) -> Unit = {},
): String? = runJob(door, board, mapOf("no_fetch" to "1"), word, pollMs, onStatus = onStatus).let { if (it.ok) null else it.said }

/** The jobs this app started and a screen still follows: that screen says how they end. */
val OWN_JOBS: MutableSet<String> = java.util.concurrent.ConcurrentHashMap.newKeySet()

/** Grows at every job this app starts, so that the jobs are looked at then and not at the next tick. */
val JOB_PRESSES = MutableStateFlow(0)

/** How a job ended: whether it is done, and what there is to say (a failure's sentence, or the job's own message). */
data class JobEnd(val ok: Boolean, val said: String?)

/** Starts the job of [route] with [form] and follows it to its end; with [join], one that already runs is followed. */
suspend fun runJob(
    door: Door, route: String, form: Map<String, String>, word: String, pollMs: Long = POLL_MS, join: Boolean = false,
    onStatus: (String) -> Unit = {},
): JobEnd = try {
    val (code, body) = door.send(runPath(route), form)
    val started = answer(body)
    val id = started.text("job_id")
    if (code !in 200..299 && !(join && code == 409) || id == null) JobEnd(false, "$word refused: ${started.text("error") ?: started.text("detail") ?: "HTTP $code"}")
    else {
        OWN_JOBS += id
        JOB_PRESSES.update { it + 1 }
        val end: JobEnd
        while (true) {
            delay(pollMs)
            val (pollCode, pollBody) = door.send(JOB_PATH + id)
            val poll = answer(pollBody)
            if (pollCode !in 200..299) { end = JobEnd(false, "$word failed: ${poll.text("error") ?: "HTTP $pollCode"}"); break }
            val job = poll["job"] as? JsonObject
            val status = job?.text("status")
            if (status == "done") { end = JobEnd(true, job.text("message")); break }
            status?.let(onStatus)
            if (status == "error" || status == "cancelled") { end = JobEnd(false, "$word failed: ${job?.text("error") ?: status}"); break }
        }
        end
    }
} catch (e: IOException) {
    JobEnd(false, "$word failed: ${e.javaClass.simpleName}")
}
