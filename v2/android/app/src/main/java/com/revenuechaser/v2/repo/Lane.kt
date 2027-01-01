package com.revenuechaser.v2.repo

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withContext

/** One stored-then-checked read and its parsed form. Parses only when the bytes changed, or when someone else put
 * another value (or null) in [parsed]: the same bytes read from disk again keep the same object on screen. */
class Lane<T>(private val parse: (ByteArray) -> T?) {
    val snapshot = MutableStateFlow<Snapshot?>(null)
    val parsed = MutableStateFlow<T?>(null)
    val refreshing = MutableStateFlow(false)
    private var parsedFrom: ByteArray? = null
    private var parsedTo: T? = null

    /** Never throws but for cancellation (#2352 F3): a parse or disk failure inside viewModelScope would end the app,
     * so it becomes [Problem.Unreadable] on the last snapshot and the last parsed copy stays on screen. */
    suspend fun run(repo: Repository, key: String, path: String) {
        refreshing.value = true
        try {
            repo.load(key, path).collect { s ->
                if (s.body != null && !(parsedTo != null && parsed.value === parsedTo && parsedFrom.contentEquals(s.body))) {
                    // A body that does not parse (the cached one, say) leaves the read going for the checked one (main 4c4bd196).
                    try {
                        val out = withContext(Dispatchers.Default) { parse(s.body) }
                        parsedTo = out
                        parsed.value = out
                    } catch (e: CancellationException) {
                        throw e
                    } catch (e: Exception) {
                        snapshot.value = s.copy(problem = Problem.Unreadable, detail = why(e), checked = true)
                        return@collect
                    }
                }
                // The same bytes read again: the older copy goes.
                if (s.body != null) parsedFrom = s.body
                snapshot.value = s
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            snapshot.value = (snapshot.value ?: Snapshot(null, null))
                .copy(problem = Problem.Unreadable, detail = why(e), checked = true)
        } finally {
            refreshing.value = false
        }
    }

    /** The answer's own reason where the parse gave one (`check(ok) { reason }`), else the fault's name. */
    private fun why(e: Exception): String = (e as? IllegalStateException)?.message ?: e.javaClass.simpleName
}
