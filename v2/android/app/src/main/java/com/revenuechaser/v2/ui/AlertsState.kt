package com.revenuechaser.v2.ui

import com.revenuechaser.v2.alerts.KEPT_PATH
import com.revenuechaser.v2.alerts.Kept
import com.revenuechaser.v2.alerts.Pressed
import com.revenuechaser.v2.alerts.WATCH_PATH
import com.revenuechaser.v2.alerts.Watch
import com.revenuechaser.v2.alerts.parseKept
import com.revenuechaser.v2.alerts.parseWatch
import com.revenuechaser.v2.alerts.pressed
import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.SettingsRoutes
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import java.io.IOException

/** A press that was asked about: [path] and [body] go again with the yes. */
data class AlertAsk(val path: String, val body: JsonObject, val question: String)

/** What the Alerts screen draws. [keptWhy] and [watchWhy] say why the last read of each half failed. */
data class AlertsView(
    val kept: Kept? = null, val keptWhy: String? = null, val watch: Watch? = null, val watchWhy: String? = null,
    val readAtMs: Long? = null, val reading: Boolean = false, val busy: Boolean = false, val note: String? = null, val ask: AlertAsk? = null,
)

/** The Alerts screen's reads and presses (#1238 step 17). Nothing is kept on disk: an old list of alerts would look armed. */
class AlertsState(private val door: Door) {
    val view = MutableStateFlow(AlertsView())
    val names = MutableStateFlow<List<FilterRow>>(emptyList())
    /** Counts the presses: a read that began before one would put the list from before it back. */
    private var presses = 0

    suspend fun read() {
        val before = presses
        view.update { it.copy(reading = true) }
        val kept = get(KEPT_PATH, ::parseKept)
        val watch = get(WATCH_PATH, ::parseWatch)
        view.update {
            it.copy(
                kept = if (before == presses) kept.getOrNull() ?: it.kept else it.kept, keptWhy = kept.exceptionOrNull()?.message,
                watch = watch.getOrNull(), watchWhy = watch.exceptionOrNull()?.message,
                readAtMs = if (kept.isSuccess) System.currentTimeMillis() else it.readAtMs, reading = false,
            )
        }
    }

    private suspend fun <T> get(path: String, parse: (String) -> T?): Result<T> = withContext(Dispatchers.IO) {
        try {
            val (code, body) = door.getText(path)
            (if (code in 200..299) parse(body) else null)?.let { Result.success(it) } ?: Result.failure(IllegalStateException(reason(code, body)))
        } catch (e: IOException) {
            Result.failure(IllegalStateException(unreached(e)))
        }
    }

    private fun reason(code: Int, body: String): String =
        (runCatching { Json.parseToJsonElement(body).jsonObject["detail"] }.getOrNull() as? JsonPrimitive)?.contentOrNull ?: "HTTP $code"

    private fun unreached(e: IOException) = if (door.tailnetOff(e)) "Tailscale is off on this phone" else Problem.ServerDown.sentence.substringBefore('.').replaceFirstChar(Char::lowercase)

    /** One press: `save`, `arm` or `delete`. True when it was done; an alert that is already true asks first. */
    suspend fun press(path: String, body: JsonObject): Boolean {
        presses += 1
        view.update { it.copy(busy = true, note = null, ask = null) }
        val answer = withContext(Dispatchers.IO) {
            try {
                door.postJson("$KEPT_PATH/$path", body.toString(), "v2").let { (code, text) -> pressed(code, text) }
            } catch (e: IOException) {
                Pressed.Refused("${unreached(e)}. Look at the list before you try again")
            }
        }
        presses += 1
        view.update {
            when (answer) {
                is Pressed.Done -> it.copy(kept = answer.kept, busy = false)
                is Pressed.Ask -> it.copy(busy = false, ask = AlertAsk(path, body, answer.question))
                is Pressed.Refused -> it.copy(busy = false, note = "Not done: ${answer.why}.")
            }
        }
        return answer is Pressed.Done
    }

    suspend fun yes(ask: AlertAsk): Boolean = press(ask.path, JsonObject(ask.body + ("sure" to JsonPrimitive(true))))

    fun say(note: String?) = view.update { it.copy(note = note) }
    fun no() = view.update { it.copy(ask = null) }

    /** The tickers for the box, read once; a failed read is tried again at the next touch. */
    suspend fun readNames() {
        if (names.value.isNotEmpty()) return
        names.value = withContext(Dispatchers.IO) {
            runCatching {
                (Json.parseToJsonElement(door.getText(SettingsRoutes.TICKERS).second).jsonObject["tickers"] as JsonArray).mapNotNull { row ->
                    fun word(key: String) = ((row as? JsonObject)?.get(key) as? JsonPrimitive)?.contentOrNull
                    word("ticker")?.let { FilterRow(it, word("name").orEmpty()) }
                }
            }.getOrDefault(emptyList())
        }
    }
}
