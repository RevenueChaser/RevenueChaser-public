package com.revenuechaser.v2.repo

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withContext

/**
 * One read of the owner's own data (#1818). Unlike a [Lane] it knows no [FileStore]: what it reads stands in the memory of
 * the running app alone, never on the phone's disk, so a start without the door has nothing to show.
 */
class PrivateLane<T>(private val door: Door, private val parse: (ByteArray) -> T, private val now: () -> Long = System::currentTimeMillis) {
    val parsed = MutableStateFlow<T?>(null)
    /** Its body is always null: the bytes are not kept beside what was made of them. */
    val snapshot = MutableStateFlow<Snapshot?>(null)
    val refreshing = MutableStateFlow(false)
    private var turn = 0

    /** A failed read leaves the last answer where it is and says why beside it, but a refused one takes it off the screen. Of two
     * reads at once the one asked for last counts. Never throws but for cancellation. */
    suspend fun run(path: String) {
        val mine = ++turn
        refreshing.value = true
        try {
            val got = withContext(Dispatchers.IO) { door.get(path, null) }
            if (mine != turn) return
            snapshot.value = when (got) {
                is Fetch.Fresh -> try {
                    val made = withContext(Dispatchers.Default) { parse(got.body) }
                    if (mine != turn) return
                    parsed.value = made
                    Snapshot(null, now(), checked = true)
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    // The fault's name only: a parser's own message can quote the answer.
                    failed(Problem.Unreadable, e.javaClass.simpleName)
                }
                is Fetch.Failed -> {
                    if (got.problem == Problem.Refused) parsed.value = null
                    failed(got.problem, got.detail, got.said)
                }
                Fetch.NotModified -> failed(Problem.Unreadable, "HTTP 304")
            }
        } finally {
            if (mine == turn) refreshing.value = false
        }
    }

    private fun failed(problem: Problem, detail: String, said: String? = null) =
        Snapshot(null, snapshot.value?.savedAtMs, problem, detail, checked = true, said = said)
}
