package com.revenuechaser.v2.repo

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withContext

/** One stored-then-checked read and its parsed form. Parses only when the bytes changed. */
class Lane<T>(private val parse: (ByteArray) -> T?) {
    val snapshot = MutableStateFlow<Snapshot?>(null)
    val parsed = MutableStateFlow<T?>(null)
    val refreshing = MutableStateFlow(false)
    private var parsedFrom: ByteArray? = null

    /** Never throws but for cancellation (#2352 F3): a parse or disk failure inside viewModelScope would end the app,
     * so it becomes [Problem.Unreadable] on the last snapshot and the last parsed copy stays on screen. */
    suspend fun run(repo: Repository, key: String, path: String) {
        refreshing.value = true
        try {
            repo.load(key, path).collect { s ->
                if (s.body != null && s.body !== parsedFrom) {
                    parsedFrom = s.body
                    // A body that does not parse (the cached one, say) leaves the read going for the checked one (main 4c4bd196).
                    try {
                        parsed.value = withContext(Dispatchers.Default) { parse(s.body) }
                    } catch (e: CancellationException) {
                        throw e
                    } catch (e: Exception) {
                        snapshot.value = s.copy(problem = Problem.Unreadable, detail = e.javaClass.simpleName, checked = true)
                        return@collect
                    }
                }
                snapshot.value = s
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            snapshot.value = (snapshot.value ?: Snapshot(null, null))
                .copy(problem = Problem.Unreadable, detail = e.javaClass.simpleName, checked = true)
        } finally {
            refreshing.value = false
        }
    }
}
