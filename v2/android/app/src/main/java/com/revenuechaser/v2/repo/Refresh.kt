package com.revenuechaser.v2.repo

import kotlinx.coroutines.delay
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
): String? = try {
    val (code, body) = door.send(runPath(board), mapOf("no_fetch" to "1"))
    val started = answer(body)
    val id = started.text("job_id")
    if (code !in 200..299 || id == null) "$word refused: ${started.text("error") ?: "HTTP $code"}"
    else {
        var result: String? = null
        while (true) {
            delay(pollMs)
            val (pollCode, pollBody) = door.send(JOB_PATH + id)
            val poll = answer(pollBody)
            if (pollCode !in 200..299) { result = "$word failed: ${poll.text("error") ?: "HTTP $pollCode"}"; break }
            val job = poll["job"] as? JsonObject
            val status = job?.text("status")
            if (status == "done") break
            status?.let(onStatus)
            if (status == "error" || status == "cancelled") { result = "$word failed: ${job?.text("error") ?: status}"; break }
        }
        result
    }
} catch (e: IOException) {
    "$word failed: ${e.javaClass.simpleName}"
}
