package com.revenuechaser.v2.repo

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import java.text.DecimalFormat
import java.text.DecimalFormatSymbols
import java.time.DayOfWeek
import java.time.Instant
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.math.ceil
import kotlin.math.floor

/*
 * The Settings screen's data, ports of v2/web/src/settings (`more.ts`, `lookup.ts`, `flow.ts`, `fetchx.ts` and
 * `LlmWriters.tsx`) plus parsers for the dashboard's own JSON. Pure Kotlin so the phone draws the same words and
 * sends the same presses as the web, pinned by `SettingsDataTest`.
 */

// ── JSON helpers ───────────────────────────────────────────────────────────────────────────────────────────────

private fun parseObj(bytes: ByteArray): JsonObject? = try {
    Json.parseToJsonElement(bytes.toString(Charsets.UTF_8)) as? JsonObject
} catch (e: Exception) {
    null
}

private fun JsonElement?.obj(): JsonObject? = this as? JsonObject
private fun JsonElement?.arr(): JsonArray? = this as? JsonArray

private fun JsonObject.sStr(key: String): String? {
    val p = this[key] as? JsonPrimitive ?: return null
    return if (p is JsonNull) null else p.content
}

private fun JsonObject.sNum(key: String): Double? {
    val p = this[key] as? JsonPrimitive ?: return null
    return if (p is JsonNull) null else p.doubleOrNull
}

private fun JsonObject.sInt(key: String): Int? {
    val p = this[key] as? JsonPrimitive ?: return null
    return if (p is JsonNull) null else p.intOrNull ?: p.doubleOrNull?.toInt()
}

private fun JsonObject.sBool(key: String): Boolean = (this[key] as? JsonPrimitive)?.booleanOrNull == true

private fun JsonObject.sArr(key: String): List<JsonElement> = (this[key] as? JsonArray) ?: emptyList()
private fun JsonObject.sObj(key: String): JsonObject? = this[key] as? JsonObject

private fun JsonElement.textOrNull(): String? {
    if (this is JsonNull) return null
    val p = this as? JsonPrimitive ?: return null
    return p.content
}

internal fun JsonObject.stringOrNull(key: String): String? = sStr(key)

/** The dashboard's own error line on a non-ok body, if it sent one. */
fun errorText(bytes: ByteArray?): String? = bytes?.let(::parseObj)?.sStr("error")

fun fmtNum(n: Number?): String =
    DecimalFormat("#,##0", DecimalFormatSymbols(Locale.US)).format(n ?: 0)

// ── The press table (the no-GUARDED-path test reads this) ─────────────────────────────────────────────────────

/** One press the phone can make: its path template, the panel header the web sends for it, and whether it is JSON. */
data class PressSpec(val method: String, val path: String, val panel: String, val json: Boolean)

val SETTINGS_PRESSES: List<PressSpec> = listOf(
    PressSpec("POST", "api/v1/proxy/api/build/request/{dataset}", "v2", json = true),
    PressSpec("POST", "api/v1/proxy/api/build/schedule/{dataset}/{action}", "v2", json = true),
    PressSpec("POST", "api/v1/proxy/api/job/{job_id}/cancel", "dashboard", json = false),
    PressSpec("POST", "api/v1/proxy/api/automations/{name}/{action}", "automations", json = false),
    PressSpec("POST", "api/v1/proxy/api/settings/llm-writers/save", "v2", json = true),
    PressSpec("POST", "api/v1/proxy/api/settings/llm-writers/reset", "v2", json = true),
)

fun buildRequestPath(dataset: String): String = "api/v1/proxy/api/build/request/$dataset"
fun buildSchedulePath(dataset: String, action: String): String = "api/v1/proxy/api/build/schedule/$dataset/$action"
fun cancelJobPath(id: String): String = "api/v1/proxy/api/job/$id/cancel"
fun automationPath(name: String, action: String): String = "api/v1/proxy/api/automations/$name/$action"
const val LLM_WRITERS_PATH = "api/v1/proxy/api/settings/llm-writers"
const val LLM_SAVE_PATH = "$LLM_WRITERS_PATH/save"
const val LLM_RESET_PATH = "$LLM_WRITERS_PATH/reset"

// ── Read paths and cache keys (`settings.<route>`) ─────────────────────────────────────────────────────────────

object SettingsRoutes {
    const val FLOW = "api/v1/proxy/api/settings/flow"
    const val NEEDS = "api/v1/proxy/api/settings/needs"
    const val BOARD_INPUTS = "api/v1/proxy/api/settings/board-inputs"
    const val FETCH_EXTRAS = "api/v1/proxy/api/settings/fetch-extras"
    const val TICKERS = "api/v1/proxy/api/settings/tickers"
    const val LLM_WRITERS = LLM_WRITERS_PATH
    const val JOBS = "api/v1/proxy/api/jobs"
    const val QUEUE = "api/v1/proxy/api/build/queue"
    const val BUILD_STATE = "api/v1/proxy/api/build/state"
    const val DATASETS = "api/v1/proxy/api/build/datasets"
    const val AUTOMATIONS = "api/v1/proxy/api/automations"
    const val LOGS = "api/v1/proxy/api/logs"
    const val RUNS = "api/v1/proxy/api/runs"
    const val SOURCE_TEST = "api/v1/proxy/api/source-test"
    fun lookup(ticker: String) = "api/v1/proxy/api/settings/lookup/$ticker"
    /** `app/logview.py` SOURCES / RUNS: `?src=server|output&run=current|prev&tail=N`. */
    fun logs(src: String, run: String, tail: Int) = "$LOGS?src=$src&run=$run&tail=$tail"
}

// ── Jobs (`app/jobs.py` job dict) ──────────────────────────────────────────────────────────────────────────────

data class JobRow(
    val id: String,
    val module: String,
    val status: String,
    val message: String?,
    val error: String?,
    val notes: List<String>,
    val queuedAt: String?,
    val startedAt: String?,
    val finishedAt: String?,
    val phase: String?,
    val cancellable: Boolean,
    val cancelRequested: Boolean,
    /** The boards the job writes, by their v1 tab. */
    val produces: List<String> = emptyList(),
) {
    val active: Boolean get() = status == "queued" || status == "running"
    val canCancel: Boolean get() = status == "queued" || (status == "running" && cancellable && !cancelRequested)
}

fun parseJobs(bytes: ByteArray): List<JobRow>? {
    val root = parseObj(bytes) ?: return null
    val arr = root["jobs"] as? JsonArray ?: return null
    return arr.mapNotNull { el ->
        val o = el as? JsonObject ?: return@mapNotNull null
        JobRow(
            id = o.sStr("id") ?: return@mapNotNull null,
            module = o.sStr("module") ?: "",
            status = o.sStr("status") ?: "",
            message = o.sStr("message"),
            error = o.sStr("error"),
            notes = o.sArr("notes").mapNotNull { it.textOrNull() },
            queuedAt = o.sStr("queued_at"),
            startedAt = o.sStr("started_at"),
            finishedAt = o.sStr("finished_at"),
            phase = o.sStr("phase"),
            cancellable = o.sBool("cancellable"),
            cancelRequested = o.sBool("cancel_requested"),
            produces = o.sArr("produces").mapNotNull { it.textOrNull() },
        )
    }
}

/** Running jobs, then queued ones, then the rest; newest first within each. */
fun activeJobsFirst(rows: List<JobRow>): List<JobRow> =
    rows.sortedWith(
        compareBy<JobRow> { if (it.status == "running") 0 else if (it.active) 1 else 2 }.thenByDescending { it.queuedAt ?: "" },
    )

// ── Build queue (`rcdata/ops.py` `queue_view`) ────────────────────────────────────────────────────────────────

data class BuildRequest(
    val id: String,
    val dataset: String,
    val status: String,
    val note: String?,
    val requestedAt: Double?,
    val requestedBy: String?,
    val params: JsonObject?,
)

data class BuildQueue(val active: List<BuildRequest>, val finished: List<BuildRequest>)

/** What names one provider key among many: the number in "alphavantage-17", and its proxy's port. */
private val KEY_NUMBER = Regex("(?<=[a-z]-)\\d+|:\\d{4,5}\\b")

/** A run adds one part per key, so one cause can fill hundreds: parts that differ only in the key are said once. */
fun shortNote(note: String): String =
    note.split("; ").groupBy { it.replace(KEY_NUMBER, "#") }.values
        .joinToString("; ") { if (it.size == 1) it[0] else "${it[0]} (and ${it.size - 1} more like it)" }

private fun parseRequest(el: JsonElement): BuildRequest? {
    val o = el as? JsonObject ?: return null
    return BuildRequest(
        id = o.sStr("id") ?: return null,
        dataset = o.sStr("dataset") ?: "",
        status = o.sStr("status") ?: "",
        note = o.sStr("note")?.let(::shortNote),
        requestedAt = o.sNum("requested_at"),
        requestedBy = o.sStr("requested_by"),
        params = o.sObj("params"),
    )
}

fun parseQueue(bytes: ByteArray): BuildQueue? {
    val root = parseObj(bytes) ?: return null
    if (root["active"] !is JsonArray && root["finished"] !is JsonArray) return null
    return BuildQueue(
        active = root.sArr("active").mapNotNull(::parseRequest),
        finished = root.sArr("finished").mapNotNull(::parseRequest),
    )
}

/** One read of the queue for a request: its state words, and whether to read again (port of `queueState`). */
data class PressState(val tone: String, val text: String, val again: Boolean)

private fun nth(n: Int): String = when (n) {
    1 -> "1st"
    2 -> "2nd"
    3 -> "3rd"
    else -> "${n}th"
}

fun queueState(q: BuildQueue, id: String): PressState {
    val pos = q.active.indexOfFirst { it.id == id }
    val row = if (pos >= 0) q.active[pos] else q.finished.firstOrNull { it.id == id }
    if (row == null) return PressState("q", "queued · the queue no longer lists it", false)
    return when (row.status) {
        "queued" -> PressState("q", "queued · ${nth(pos + 1)} in line", true)
        "running" -> PressState("r", "running", true)
        "done" -> PressState("d", "done · ${row.note?.ifEmpty { null } ?: "see the queue in the board above"}", false)
        "skipped" -> PressState("p", "skipped · ${row.note?.ifEmpty { null } ?: "see the queue in the board above"}", false)
        else -> PressState("f", "${row.status} · ${if (row.note.isNullOrEmpty()) "see the open problems of its file" else "its error stands in the build queue"}", false)
    }
}

// ── Logs and runs ──────────────────────────────────────────────────────────────────────────────────────────────

data class LogTail(
    val src: String,
    val run: String,
    val file: String,
    val exists: Boolean,
    val size: Long,
    val modified: String?,
    val lines: List<String>,
)

fun parseLogs(bytes: ByteArray): LogTail? {
    val root = parseObj(bytes) ?: return null
    val lines = root["lines"] as? JsonArray ?: return null
    return LogTail(
        src = root.sStr("src") ?: "",
        run = root.sStr("run") ?: "current",
        file = root.sStr("file") ?: "",
        exists = root.sBool("exists"),
        size = root.sInt("size")?.toLong() ?: 0L,
        modified = root.sStr("modified"),
        lines = lines.mapNotNull { it.textOrNull() },
    )
}

data class RunStep(val name: String, val seconds: Double)
data class RunRow(
    val runId: String,
    val module: String,
    val kind: String,
    val dataset: String?,
    val job: String?,
    val trigger: String?,
    val status: String,
    val startedAt: Double?,
    val finishedAt: Double?,
    val durationS: Double?,
    val error: String?,
    val chain: String?,
    val steps: List<RunStep>,
    val counts: JsonObject?,
    val params: JsonObject?,
)

fun parseRuns(bytes: ByteArray): List<RunRow>? {
    val root = parseObj(bytes) ?: return null
    if (root["ok"] == JsonPrimitive(false)) return null
    val rows = root["rows"] as? JsonArray ?: return null
    return rows.mapNotNull { el ->
        val o = el as? JsonObject ?: return@mapNotNull null
        val steps = o.sArr("steps").mapNotNull { s ->
            val so = s as? JsonObject ?: return@mapNotNull null
            val name = so.sStr("name") ?: return@mapNotNull null
            RunStep(name, so.sNum("seconds") ?: 0.0)
        }
        RunRow(
            runId = o.sStr("run_id") ?: return@mapNotNull null,
            module = o.sStr("module") ?: o.sStr("job") ?: o.sStr("dataset") ?: "",
            kind = o.sStr("kind") ?: "",
            dataset = o.sStr("dataset"),
            job = o.sStr("job"),
            trigger = o.sStr("trigger"),
            status = o.sStr("status") ?: "",
            startedAt = o.sNum("started_at"),
            finishedAt = o.sNum("finished_at"),
            durationS = o.sNum("duration_s"),
            error = o.sStr("error"),
            chain = o.sStr("chain"),
            steps = steps,
            counts = o.sObj("counts"),
            params = o.sObj("params"),
        )
    }
}

/** The run states the dashboards count as problems (`app/runview.py` `BAD`). */
val BAD_RUN_STATUS = setOf("failed", "error", "cancelled", "lost")
fun isBadRun(status: String): Boolean = status in BAD_RUN_STATUS

/** A log line's level, read the way the Logs page colours it. */
fun logLevel(line: String): String {
    val u = line.uppercase(Locale.ROOT)
    return when {
        "ERROR" in u || "CRITICAL" in u || "TRACEBACK" in u || "EXCEPTION" in u -> "error"
        "WARNING" in u || "WARN" in u -> "warn"
        else -> "info"
    }
}

// ── LLM writers (`LlmWriters.tsx` + `module_settings/boards.py` `llm_writers_card`) ──────────────────────────

data class LlmWriter(
    val provider: String,
    val label: String,
    val models: List<String>,
    val paid: Boolean,
    val available: Boolean,
    val missing: String?,
    val selectable: Boolean?,
)

data class LlmJob(
    val job: String,
    val label: String,
    val where: String,
    val provider: String,
    val model: String,
    val paid: Boolean,
    val writers: List<LlmWriter>,
    val writerKey: String?,
    val modelKey: String?,
    /** The second pair, asked while the main one is busy or fails; [NO_BACKUP] twice without one. */
    val backup: String = NO_BACKUP,
    val backupModel: String = NO_BACKUP,
    /** The writers this job's backup may be. */
    val backupWriters: List<String> = emptyList(),
    val backupWriterKey: String? = null,
    val backupModelKey: String? = null,
    /** Why the job takes no backup; empty when it takes one. */
    val noBackup: String = "",
)

/** The dashboard's word for no backup, as the provider and as the model (`core/llm_jobs.py`). */
const val NO_BACKUP = "none"

data class LlmCard(val jobs: List<LlmJob>, val paid: List<String>, val board: String?)

private fun parseLlmWriter(el: JsonElement): LlmWriter? {
    val o = el as? JsonObject ?: return null
    return LlmWriter(
        provider = o.sStr("provider") ?: return null,
        label = o.sStr("label") ?: o.sStr("provider") ?: "",
        models = o.sArr("models").mapNotNull { it.textOrNull() },
        paid = o.sBool("paid"),
        available = o.sBool("available"),
        missing = o.sStr("missing"),
        selectable = if ("selectable" in o) o.sBool("selectable") else null,
    )
}

private fun parseLlmJob(el: JsonElement): LlmJob? {
    val o = el as? JsonObject ?: return null
    return LlmJob(
        job = o.sStr("job") ?: return null,
        label = o.sStr("label") ?: o.sStr("job") ?: "",
        where = o.sStr("where") ?: "",
        provider = o.sStr("provider") ?: "",
        model = o.sStr("model") ?: "",
        paid = o.sBool("paid"),
        writers = o.sArr("writers").mapNotNull(::parseLlmWriter),
        writerKey = o.sStr("writer_key"),
        modelKey = o.sStr("model_key"),
        backup = o.sStr("backup_provider") ?: NO_BACKUP,
        backupModel = o.sStr("backup_model") ?: NO_BACKUP,
        backupWriters = o.sArr("backup_writers").mapNotNull { it.textOrNull() },
        backupWriterKey = o.sStr("backup_writer_key"),
        backupModelKey = o.sStr("backup_model_key"),
        noBackup = o.sStr("no_backup") ?: "",
    )
}

fun parseLlmWriters(bytes: ByteArray): LlmCard? {
    val root = parseObj(bytes) ?: return null
    if (root["ok"] == JsonPrimitive(false)) return null
    val jobs = root["jobs"] as? JsonArray ?: return null
    return LlmCard(
        jobs = jobs.mapNotNull(::parseLlmJob),
        paid = root.sArr("paid").mapNotNull { it.textOrNull() },
        board = root.sStr("board"),
    )
}

data class Pick(val provider: String, val model: String, val backup: String = NO_BACKUP, val backupModel: String = NO_BACKUP)

/** The two pairs the job runs with now. */
fun pickOf(job: LlmJob): Pick = Pick(job.provider, job.model, job.backup, job.backupModel)

fun picksOf(jobs: List<LlmJob>): Map<String, Pick> = jobs.associate { it.job to pickOf(it) }

/**
 * A job moved to [provider]: its model becomes that writer's first, or stays when that writer has it. A backup on that
 * same provider goes, because a writer cannot stand in for itself.
 */
fun pickProvider(job: LlmJob, provider: String, now: Pick): Pick {
    val models = job.writers.firstOrNull { it.provider == provider }?.models.orEmpty()
    val main = now.copy(provider = provider, model = if (now.model in models) now.model else models.firstOrNull() ?: now.model)
    return if (now.backup == provider) main.copy(backup = NO_BACKUP, backupModel = NO_BACKUP) else main
}

/** A job given [provider] as its backup (with that writer's first model), or none. */
fun pickBackup(job: LlmJob, provider: String, now: Pick): Pick {
    val model = job.writers.firstOrNull { it.provider == provider }?.models?.firstOrNull()
    return if (model == null) now.copy(backup = NO_BACKUP, backupModel = NO_BACKUP) else now.copy(backup = provider, backupModel = model)
}

/** The backup menu's writers: those the dashboard offers for this job, without the one that is its main writer here. */
fun backupChoices(job: LlmJob, pick: Pick): List<LlmWriter> =
    job.writers.filter { it.provider != pick.provider && (it.provider in job.backupWriters || it.provider == job.backup) }

/** What a Save sends: each moved pair's writer and model together, by the keys the dashboard named. */
fun changesFor(jobs: List<LlmJob>, picks: Map<String, Pick>): Map<String, String> {
    val out = LinkedHashMap<String, String>()
    for (job in jobs) {
        val pick = picks[job.job] ?: continue
        if (job.writerKey != null && job.modelKey != null && (pick.provider != job.provider || pick.model != job.model)) {
            out[job.writerKey] = pick.provider
            out[job.modelKey] = pick.model
        }
        if (job.backupWriterKey != null && job.backupModelKey != null && (pick.backup != job.backup || pick.backupModel != job.backupModel)) {
            out[job.backupWriterKey] = pick.backup
            out[job.backupModelKey] = pick.backupModel
        }
    }
    return out
}

/** Greyed in the picker: no key here, or a writer the job refuses; the pair it runs with now stays offered. */
fun writerGreyed(w: LlmWriter, job: LlmJob): Boolean =
    !(w.selectable ?: w.available) && w.provider != job.provider

fun llmSaveBody(changes: Map<String, String>, confirmPaid: Boolean): JsonObject =
    JsonObject(
        mapOf(
            "changes" to JsonObject(changes.mapValues { JsonPrimitive(it.value) }),
            "confirm_paid" to JsonPrimitive(confirmPaid),
        ),
    )

const val LLM_CONFIRM_PREFIX = "confirm the paid writer first"

sealed interface LlmAnswer {
    data class Saved(val jobs: List<LlmJob>) : LlmAnswer
    data class Confirm(val paid: String) : LlmAnswer
    data class Refused(val detail: String) : LlmAnswer
}

/** Save (`changes != null`) or Reset (`changes == null`) answer, in the web's own rules. */
fun parseLlmAnswer(code: Int, body: ByteArray, confirm: Boolean): LlmAnswer {
    val root = parseObj(body) ?: JsonObject(emptyMap())
    val ok = code in 200..299
    val jobsArr = root["jobs"] as? JsonArray
    if (ok && root.sBool("ok") && jobsArr != null) {
        return LlmAnswer.Saved(jobsArr.mapNotNull(::parseLlmJob))
    }
    val errors = root.sArr("errors").mapNotNull { it.textOrNull() }
    val paid = root.sStr("paid")
    if (!confirm && !paid.isNullOrEmpty() && errors.isNotEmpty() && errors.all { it.startsWith(LLM_CONFIRM_PREFIX) }) {
        return LlmAnswer.Confirm(paid)
    }
    val detail = errors.joinToString("; ").ifEmpty { root.sStr("error") ?: "HTTP $code" }
    return LlmAnswer.Refused("Not saved: $detail")
}

fun parseLlmAnswerText(code: Int, body: String, confirm: Boolean): LlmAnswer =
    parseLlmAnswer(code, body.toByteArray(Charsets.UTF_8), confirm)

fun parseLlmSaveAnswer(body: ByteArray): List<LlmJob>? {
    val root = parseObj(body) ?: return null
    if (!root.sBool("ok")) return null
    return (root["jobs"] as? JsonArray)?.mapNotNull(::parseLlmJob)
}

// ── Ticker lookup (`lookup.ts`, `TickerLookup.tsx`) ───────────────────────────────────────────────────────────

data class TickerName(val ticker: String, val name: String)

fun parseTickers(bytes: ByteArray): List<TickerName>? {
    val root = parseObj(bytes) ?: return null
    if (root["ok"] == JsonPrimitive(false)) return null
    val arr = root["tickers"] as? JsonArray ?: return null
    return arr.mapNotNull { el ->
        val o = el as? JsonObject ?: return@mapNotNull null
        val t = o.sStr("ticker") ?: return@mapNotNull null
        TickerName(t, o.sStr("name") ?: "")
    }
}

data class LookupTable(
    val table: String,
    val rows: Int?,
    val first: String?,
    val last: String?,
    val error: String?,
    val note: String? = null,
)
data class LookupFile(
    val kind: String,
    val name: String,
    val title: String,
    val tables: List<LookupTable>,
    val lookedAt: Int?,
    val error: String?,
)
data class Lookup(
    val ticker: String,
    val name: String,
    val cik: String?,
    val securityId: String?,
    val figi: String?,
    val cusip: String?,
    val isin: String?,
    val sector: String?,
    val industry: String?,
    val sic: String?,
    val files: List<LookupFile>,
    val errors: List<String>,
)

fun parseLookup(bytes: ByteArray): Lookup? {
    val root = parseObj(bytes) ?: return null
    if (root["ok"] == JsonPrimitive(false)) return null
    val files = root["files"] as? JsonArray ?: return null
    return Lookup(
        ticker = root.sStr("ticker") ?: "",
        name = root.sStr("name") ?: "",
        cik = root.sStr("cik"),
        securityId = root.sStr("security_id"),
        figi = root.sStr("figi"),
        cusip = root.sStr("cusip"),
        isin = root.sStr("isin"),
        sector = root.sStr("sector"),
        industry = root.sStr("industry"),
        sic = root.sStr("sic"),
        files = files.mapNotNull { el ->
            val o = el as? JsonObject ?: return@mapNotNull null
            LookupFile(
                kind = o.sStr("kind") ?: "",
                name = o.sStr("name") ?: "",
                title = o.sStr("title") ?: o.sStr("name") ?: "",
                tables = o.sArr("tables").mapNotNull { t ->
                    val to = t as? JsonObject ?: return@mapNotNull null
                    LookupTable(
                        table = to.sStr("table") ?: return@mapNotNull null,
                        rows = to.sInt("rows"),
                        first = to.sStr("first"),
                        last = to.sStr("last"),
                        error = if ("error" in to) to.sStr("error") ?: "" else null,
                        note = to.sStr("note"),
                    )
                },
                lookedAt = o.sInt("looked_at"),
                error = o.sStr("error"),
            )
        },
        errors = root.sArr("errors").mapNotNull { it.textOrNull() },
    )
}

/** A ticker as the dashboard takes it: upper case, only what the door forwards as one path segment. */
fun cleanTicker(typed: String): String? {
    val t = typed.trim().uppercase(Locale.ROOT)
    return if (Regex("^[A-Z0-9]+(?:[.-][A-Z0-9]+)*$").matches(t) && t.length <= 12) t else null
}

/** A table's row count, and under it its first and last day with the note. */
fun lookupSince(table: LookupTable): Pair<String, String> {
    if (table.error != null) return "could not read — ${table.error}" to ""
    val n = table.rows ?: 0
    val count = "$n ${if (n == 1) "row" else "rows"}"
    val since = if (!table.first.isNullOrEmpty() || !table.last.isNullOrEmpty()) {
        "${table.first ?: "?"} → ${table.last ?: "?"}"
    } else "no date kept"
    return count to if (table.note.isNullOrEmpty()) since else "$since · ${table.note}"
}

fun splitLookupFiles(data: Lookup): Pair<List<LookupFile>, List<LookupFile>> {
    val held = data.files.filter { it.tables.isNotEmpty() && it.error == null }
    val empty = data.files.filter { it !in held }
    return held to empty
}

fun emptyLine(file: LookupFile): String =
    if (file.error != null) "could not read — ${file.error}"
    else "nothing stored · ${file.lookedAt ?: 0} tables asked"

/** Match names for the lookup box: exact ticker, prefix, contains, name prefix, name contains; top 8. */
fun matchTickerNames(rows: List<TickerName>, typed: String, limit: Int = 8): List<TickerName> {
    val q = typed.trim().lowercase(Locale.ROOT)
    if (q.isEmpty()) return emptyList()
    fun rank(r: TickerName): Int {
        val t = r.ticker.lowercase(Locale.ROOT)
        val n = r.name.lowercase(Locale.ROOT)
        return when {
            t == q -> 0
            t.startsWith(q) -> 1
            t.indexOf(q) > 0 -> 2
            n.startsWith(q) -> 3
            n.contains(" $q") -> 4
            n.contains(q) -> 5
            else -> 9
        }
    }
    return rows.map { it to rank(it) }.filter { it.second < 9 }
        .sortedWith(compareBy<Pair<TickerName, Int>> { it.second }.thenBy { it.first.ticker })
        .take(limit).map { it.first }
}

// ── Database more (`more.ts`) ──────────────────────────────────────────────────────────────────────────────────

data class NeedRow(
    val need: String,
    val kind: String?,
    val table: String?,
    val dataset: String?,
    val dayColumn: String?,
    val maxLag: Int?,
    val unit: String?,
    val askParam: String?,
    val askRequired: Boolean,
    val declared: List<String>,
    val planned: List<String>,
    val state: String,
    val newestDay: String?,
    val lag: Int?,
    val rows: Int?,
    val keys: Int?,
    val error: String?,
)

data class NeedRoute(val method: String, val path: String, val what: String, val example: String?)
data class Needs(
    val readAt: String?,
    val catalog: List<NeedRow>,
    val counts: Map<String, Int>,
    val readersError: String?,
    val routes: List<NeedRoute>,
)

fun parseNeeds(bytes: ByteArray): Needs? {
    val root = parseObj(bytes) ?: return null
    if (root["ok"] == JsonPrimitive(false)) return null
    val catalog = root["catalog"] as? JsonArray ?: return null
    val routes = root["routes"] as? JsonArray ?: return null
    val counts = root.sObj("counts")?.mapValues { (_, v) -> (v as? JsonPrimitive)?.intOrNull ?: 0 } ?: emptyMap()
    return Needs(
        readAt = root.sStr("read_at"),
        catalog = catalog.mapNotNull { el ->
            val o = el as? JsonObject ?: return@mapNotNull null
            NeedRow(
                need = o.sStr("need") ?: return@mapNotNull null,
                kind = o.sStr("kind"),
                table = o.sStr("table"),
                dataset = o.sStr("dataset"),
                dayColumn = if ("day_column" in o) o.sStr("day_column") else null,
                maxLag = o.sInt("max_lag"),
                unit = o.sStr("unit"),
                askParam = o.sStr("ask_param"),
                askRequired = o.sBool("ask_required"),
                declared = o.sArr("declared").mapNotNull { it.textOrNull() },
                planned = o.sArr("planned").mapNotNull { it.textOrNull() },
                state = o.sStr("state") ?: "",
                newestDay = o.sStr("newest_day"),
                lag = o.sInt("lag"),
                rows = o.sInt("rows"),
                keys = o.sInt("keys"),
                error = o.sStr("error"),
            )
        },
        counts = counts,
        readersError = oStr(root, "readers_error"),
        routes = routes.mapNotNull { el ->
            val o = el as? JsonObject ?: return@mapNotNull null
            NeedRoute(o.sStr("method") ?: "", o.sStr("path") ?: "", o.sStr("what") ?: "", o.sStr("example"))
        },
    )
}

private fun oStr(o: JsonObject, key: String): String? = o.stringOrNull(key)

data class BoardRead(
    val from: String,
    val name: String?,
    val table: String?,
    val to: String?,
    val planned: Boolean,
    val note: String?,
)
data class SettingField(
    val key: String,
    val label: String?,
    val kind: String?,
    val value: JsonElement?,
    val defaultValue: JsonElement?,
    val overridden: Boolean,
    val range: String?,
    val choices: List<Pair<String, String>>?,
)
data class FunnelStep(val key: String?, val label: String?, val count: Int?, val kind: String?, val byDesign: Boolean)
data class BoardSettings(val inputs: List<SettingField>, val fine: List<SettingField>, val derivedLabel: String?, val derivedValue: String?)
data class BoardCard(
    val key: String,
    val label: String,
    val state: String,
    val error: String?,
    val asOf: String?,
    val priceBasis: String?,
    val params: List<String>,
    val window: Map<String, String>,
    val funnelSteps: List<FunnelStep>,
    val reads: List<BoardRead>,
    val settings: BoardSettings?,
)

private fun parseSettingField(el: JsonElement): SettingField? {
    val o = el as? JsonObject ?: return null
    val choices = (o["choices"] as? JsonArray)?.mapNotNull { c ->
        val a = c as? JsonArray ?: return@mapNotNull null
        if (a.size < 2) return@mapNotNull null
        (a[0].textOrNull() ?: "") to (a[1].textOrNull() ?: "")
    }
    return SettingField(
        key = o.sStr("key") ?: return null,
        label = o.sStr("label"),
        kind = o.sStr("kind"),
        value = o["value"],
        defaultValue = o["default"],
        overridden = o.sBool("overridden"),
        range = o.sStr("range"),
        choices = choices,
    )
}

private fun parseStep(el: JsonElement): FunnelStep? {
    val o = el as? JsonObject ?: return null
    return FunnelStep(
        key = o.sStr("key"),
        label = o.sStr("label"),
        count = o.sInt("count"),
        kind = o.sStr("kind"),
        byDesign = o.sBool("by_design"),
    )
}

fun parseBoardInputs(bytes: ByteArray): List<BoardCard>? {
    val root = parseObj(bytes) ?: return null
    if (root["ok"] == JsonPrimitive(false)) return null
    val boards = root["boards"] as? JsonArray ?: return null
    return boards.mapNotNull { el ->
        val o = el as? JsonObject ?: return@mapNotNull null
        val settings = o.sObj("settings")?.let { s ->
            BoardSettings(
                inputs = s.sArr("inputs").mapNotNull(::parseSettingField),
                fine = s.sArr("fine").mapNotNull(::parseSettingField),
                derivedLabel = s.sObj("derived")?.sStr("label"),
                derivedValue = s.sObj("derived")?.get("value")?.textOrNull(),
            )
        }
        BoardCard(
            key = o.sStr("key") ?: return@mapNotNull null,
            label = o.sStr("label") ?: o.sStr("key") ?: "",
            state = o.sStr("state") ?: "",
            error = o.sStr("error"),
            asOf = o.sStr("as_of"),
            priceBasis = o.sStr("price_basis"),
            params = o.sArr("params").mapNotNull { it.textOrNull() },
            window = o.sObj("window")?.mapNotNull { (k, v) -> v.textOrNull()?.takeIf { it.isNotEmpty() }?.let { k to it } }?.toMap() ?: emptyMap(),
            funnelSteps = o.sArr("funnel_steps").mapNotNull(::parseStep),
            reads = o.sArr("reads").mapNotNull { r ->
                val ro = r as? JsonObject ?: return@mapNotNull null
                BoardRead(
                    from = ro.sStr("from") ?: "",
                    name = ro.sStr("name"),
                    table = ro.sStr("table"),
                    to = ro.sStr("to"),
                    planned = ro.sBool("planned"),
                    note = ro.sStr("note"),
                )
            },
            settings = settings,
        )
    }
}

val NEED_STATES = listOf("fresh", "stale", "missing", "unreadable")
val SERVED_FILES = listOf("spine", "prices", "delisted", "fundamentals", "sec_forms", "sec_reads", "ownership", "options", "market")
private val PROBLEM_STATES = listOf("unreadable", "missing", "stale")

fun isProblemNeed(row: NeedRow): Boolean = row.state in PROBLEM_STATES || row.state !in NEED_STATES

data class CatalogGroup(val file: String, val rows: List<NeedRow>, val open: Boolean)

fun catalogGroups(rows: List<NeedRow>): List<CatalogGroup> {
    fun fileOf(r: NeedRow) = if (r.kind != null && r.kind in SERVED_FILES) r.kind else "other"
    fun rank(r: NeedRow): Int {
        val i = PROBLEM_STATES.indexOf(r.state)
        return if (i < 0) PROBLEM_STATES.size else i
    }
    val groups = (SERVED_FILES + "other").map { file ->
        CatalogGroup(file, rows.filter { fileOf(it) == file }.sortedBy(::rank), false)
    }.filter { it.rows.isNotEmpty() }.map { it.copy(open = it.rows.any(::isProblemNeed)) }
    return groups.filter { it.open } + groups.filter { !it.open }
}

fun freshRule(row: NeedRow): String {
    if (row.dayColumn == null) return "no date: present or absent"
    val unit = if (row.unit == "sessions") "session" else "day"
    val lag = row.maxLag
    return "≤ ${lag ?: "—"} $unit${if (lag == 1) "" else "s"}"
}

fun lagWords(row: NeedRow): String? {
    val lag = row.lag ?: return null
    if (lag == 0 || row.state !in listOf("fresh", "stale")) return null
    val unit = if (row.unit == "sessions") "session" else "day"
    return "$lag $unit${if (lag == 1) "" else "s"} behind"
}

fun countWords(rows: List<NeedRow>): String {
    fun n(s: String) = rows.count { it.state == s }
    val extra = listOf("missing", "unreadable").filter { n(it) > 0 }.joinToString("") { " · $it ${n(it)}" }
    return "${rows.size} need${if (rows.size == 1) "" else "s"} · fresh ${n("fresh")} · stale ${n("stale")}$extra"
}

fun fieldValue(field: SettingField, value: JsonElement? = field.value): String {
    val raw = value?.textOrNull()
    if (raw == null || raw.isEmpty() || value is JsonNull) return "—"
    val choice = field.choices?.firstOrNull { it.first == raw }
    if (choice != null) return choice.second
    val p = value as? JsonPrimitive
    if (p != null && !p.isString) {
        val d = p.doubleOrNull
        if (d != null) {
            val f = DecimalFormat("#,##0.######", DecimalFormatSymbols(Locale.US))
            return f.format(d)
        }
    }
    return raw
}

data class StateNote(val negative: Boolean, val text: String)

fun stateNote(card: BoardCard): StateNote? = when (card.state) {
    "not_rendered" -> StateNote(false, "${card.label} has not been rendered yet.")
    "no_funnel" -> StateNote(false, "Rendered before funnel reporting.")
    "invalid", "error" -> StateNote(true, "${card.label}: ${card.error ?: card.state}")
    else -> null
}

/** A run time as avo reads it: day, month and Amsterdam clock; a bare day is "24 Dec", with the year in another year. */
fun whenWords(iso: String?, nowMs: Long = System.currentTimeMillis()): String? {
    if (iso.isNullOrEmpty()) return null
    val ams = ZoneId.of("Europe/Amsterdam")
    runCatching { LocalDate.parse(iso) }.getOrNull()?.let { day ->
        val thisYear = Instant.ofEpochMilli(nowMs).atZone(ams).year
        return day.format(DateTimeFormatter.ofPattern(if (day.year == thisYear) "d MMM" else "d MMM yyyy", Locale.ENGLISH))
    }
    val ms = try {
        OffsetDateTime.parse(iso).toInstant().toEpochMilli()
    } catch (e: Exception) {
        try {
            Instant.parse(iso).toEpochMilli()
        } catch (e2: Exception) {
            return iso
        }
    }
    val f = DateTimeFormatter.ofPattern("d MMM, HH:mm", Locale.ENGLISH).withZone(ams)
    return f.format(Instant.ofEpochMilli(ms))
}

/** Automations: the v1 card's state words and buttons (`module_settings/report.py`). */
data class AutomationRow(
    val name: String,
    val label: String,
    val state: String,
    val schedule: String?,
    val description: String?,
    val command: String?,
    val tables: List<String>,
    val logPath: String?,
    val logTail: List<String>,
    val conditions: String?,
    val unit: String?,
    val offpeak: Boolean,
    val missedRuns: Int,
    val lastRun: String?,
    val nextRun: String?,
    val resultKind: String?,
    val resultText: String?,
    val lastSuccessAge: String?,
    val managed: String?,
    val stopCan: Boolean,
    val stopJobId: String?,
)
data class Automations(val available: Boolean, val rows: List<AutomationRow>)

fun parseAutomations(bytes: ByteArray): Automations? {
    val root = parseObj(bytes) ?: return null
    if (root["ok"] == JsonPrimitive(false)) return null
    val rows = root["rows"] as? JsonArray ?: return null
    return Automations(
        available = root.sBool("available"),
        rows = rows.mapNotNull { el ->
            val o = el as? JsonObject ?: return@mapNotNull null
            val stop = o.sObj("stop")
            AutomationRow(
                name = o.sStr("name") ?: return@mapNotNull null,
                label = o.sStr("label") ?: o.sStr("name") ?: "",
                state = o.sStr("state") ?: "",
                schedule = o.sStr("schedule"),
                description = o.sStr("description"),
                command = o.sStr("command"),
                tables = o.sArr("tables_written").mapNotNull { it.textOrNull() },
                logPath = o.sStr("log_path"),
                logTail = o.sArr("log_tail").mapNotNull { it.textOrNull() },
                conditions = o.sStr("settings"),
                unit = o.sStr("unit"),
                offpeak = o.sBool("offpeak_gated"),
                missedRuns = o.sInt("missed_runs") ?: 0,
                lastRun = o.sStr("last_run"),
                nextRun = o.sStr("next_run"),
                resultKind = o.sStr("result_kind"),
                resultText = o.sStr("result_text"),
                lastSuccessAge = o.sStr("last_success_age"),
                managed = o.sStr("managed"),
                stopCan = stop?.sBool("can_stop") == true,
                stopJobId = stop?.sStr("job_id"),
            )
        },
    )
}

val AUTO_STATE = mapOf(
    "not_installed" to "Not installed",
    "disabled" to "Disabled",
    "enabled" to "Enabled",
    "running" to "Running",
    "unavailable" to "Scheduler unavailable",
    "error" to "Scheduler error",
)
val AUTO_BUTTONS: Map<String, List<Pair<String, String>>> = mapOf(
    "not_installed" to listOf("install" to "Install"),
    // No Remove on the phone (avo 19 Dec 2026, card 1A): it deletes the task; Disable is enough here, Remove stays on the web.
    "enabled" to listOf("disable" to "Disable", "run" to "Run now"),
    "disabled" to listOf("enable" to "Enable"),
)
val AUTO_CONFIRM = setOf("install", "run")

/** The actions the phone offers for a row: none for a row the server timer manages or a state with no button. */
fun autoActions(row: AutomationRow): List<Pair<String, String>> {
    if (row.managed != null) return emptyList()
    return AUTO_BUTTONS[row.state].orEmpty()
}

fun automationConfirmText(action: String, name: String): String? {
    val word = when (action) {
        "install" -> "Install"
        "run" -> "Run now"
        else -> return null
    }
    return "$word the scheduled task $name on this PC?"
}

data class BuildDataset(val name: String, val kind: String, val attended: Boolean, val providers: List<String>)

fun parseDatasets(bytes: ByteArray): List<BuildDataset>? {
    val root = parseObj(bytes) ?: return null
    if (root["ok"] == JsonPrimitive(false)) return null
    val arr = root["datasets"] as? JsonArray ?: return null
    return arr.mapNotNull { el ->
        val o = el as? JsonObject ?: return@mapNotNull null
        BuildDataset(
            name = o.sStr("name") ?: return@mapNotNull null,
            kind = o.sStr("kind") ?: "",
            attended = o.sBool("attended"),
            providers = o.sArr("providers").mapNotNull { it.textOrNull() },
        )
    }
}

data class BuildKindState(
    val kind: String,
    val built: Boolean,
    val mode: String?,
    val builtAt: Double?,
    val parquetFiles: Int?,
    val auditDirty: Int?,
    val incremental: Boolean?,
    val byHand: List<String>,
    val datasets: List<String>,
    val error: String?,
)

fun parseBuildState(bytes: ByteArray): List<BuildKindState>? {
    val root = parseObj(bytes) ?: return null
    if (root["ok"] == JsonPrimitive(false)) return null
    val arr = root["kinds"] as? JsonArray ?: return null
    return arr.mapNotNull { el ->
        val o = el as? JsonObject ?: return@mapNotNull null
        BuildKindState(
            kind = o.sStr("kind") ?: return@mapNotNull null,
            built = o.sBool("built"),
            mode = o.sStr("mode"),
            builtAt = o.sNum("built_at"),
            parquetFiles = o.sInt("parquet_files"),
            auditDirty = o.sInt("audit_dirty"),
            incremental = if ("incremental" in o) o.sBool("incremental") else null,
            byHand = o.sArr("by_hand").mapNotNull { it.textOrNull() },
            datasets = o.sArr("datasets").mapNotNull { it.textOrNull() },
            error = o.sStr("error"),
        )
    }
}

// ── Data flow (`flow.ts` + `PhoneFlow.tsx`) ────────────────────────────────────────────────────────────────────

data class SlideBoard(val name: String, val own: String?)
data class PhoneSlide(val name: String, val colour: String?, val sources: List<String>, val boards: List<SlideBoard>)
data class FlowModel(val files: List<FlowFile>, val srcTab: List<Pair<String, String>>, val tabBoard: List<Triple<String, String, String?>>, val fileBoard: List<Pair<String, String>>, val boardOwn: List<Pair<String, String>>, val builtAt: String?, val staleError: String?)
data class FlowFile(val name: String, val tables: List<String>, val line: String?)

fun parseFlow(bytes: ByteArray): FlowModel? {
    val root = parseObj(bytes) ?: return null
    if (root["ok"] == JsonPrimitive(false)) return null
    val flow = root.sObj("flow") ?: return null
    val filesArr = flow["files"] as? JsonArray ?: return null
    val edges = flow.sObj("edges") ?: JsonObject(emptyMap())
    val files = filesArr.mapNotNull { el ->
        val o = el as? JsonObject ?: return@mapNotNull null
        FlowFile(
            name = o.sStr("name") ?: return@mapNotNull null,
            tables = o.sArr("tables").mapNotNull { it.textOrNull() },
            line = o.sStr("line"),
        )
    }
    val srcTab = edges.sArr("srcTab").mapNotNull { e ->
        val a = e as? JsonArray ?: return@mapNotNull null
        if (a.size < 2) return@mapNotNull null
        (a[0].textOrNull() ?: "") to (a[1].textOrNull() ?: "")
    }
    val tabBoard = edges.sArr("tabBoard").mapNotNull { e ->
        val a = e as? JsonArray ?: return@mapNotNull null
        if (a.size < 2) return@mapNotNull null
        Triple(a[0].textOrNull() ?: "", a[1].textOrNull() ?: "", a.getOrNull(2)?.textOrNull())
    }
    val fileBoard = edges.sArr("fileBoard").mapNotNull { e ->
        val a = e as? JsonArray ?: return@mapNotNull null
        if (a.size < 2) return@mapNotNull null
        (a[0].textOrNull() ?: "") to (a[1].textOrNull() ?: "")
    }
    val boardOwn = edges.sArr("boardOwn").mapNotNull { e ->
        val a = e as? JsonArray ?: return@mapNotNull null
        if (a.size < 2) return@mapNotNull null
        (a[0].textOrNull() ?: "") to (a[1].textOrNull() ?: "")
    }
    val stale = root.sBool("stale")
    return FlowModel(
        files = files,
        srcTab = srcTab,
        tabBoard = tabBoard,
        fileBoard = fileBoard,
        boardOwn = boardOwn,
        builtAt = root.sStr("built_at"),
        staleError = if (stale) root.sStr("error") ?: "unknown error" else null,
    )
}

fun phoneSlides(flow: FlowModel): List<PhoneSlide> {
    val own = flow.boardOwn.toMap()
    return flow.files.map { f ->
        val tables = f.tables.toSet()
        val sources = flow.srcTab.filter { it.second in tables }
            .map { it.first.substringAfter('|', it.first) }.distinct().sorted()
        val readers = linkedSetOf<String>()
        for (e in flow.tabBoard) if (e.first in tables) readers.add(e.second)
        for (e in flow.fileBoard) if (e.first == f.name) readers.add(e.second)
        PhoneSlide(f.name, f.line, sources, readers.sorted().map { SlideBoard(it, own[it]) })
    }
}

/** SVG text does not wrap: at most `lines` lines of about `n` characters, the last cut with an ellipsis. */
fun wrapLabel(text: String, n: Int, lines: Int = 2): List<String> {
    val out = ArrayList<String>()
    var cur = ""
    for (w in text.split(Regex("\\s+")).filter { it.isNotEmpty() }) {
        if (cur.isNotEmpty() && cur.length + 1 + w.length > n) {
            out.add(cur)
            cur = w
        } else cur = if (cur.isNotEmpty()) "$cur $w" else w
    }
    if (cur.isNotEmpty()) out.add(cur)
    if (out.isEmpty()) return listOf("")
    if (out.size > lines) {
        while (out.size > lines) out.removeAt(out.size - 1)
        out[lines - 1] = out[lines - 1].take(n - 1).trimEnd() + "\u2026"
    }
    return out
}

// ── Fetch extras (`fetchx.ts`) ─────────────────────────────────────────────────────────────────────────────────

data class USet(val key: String, val label: String, val tier: String, val words: String, val offered: Boolean, val n: Int?, val on: Boolean)
data class UGroup(val key: String, val words: String, val on: Boolean)
data class FunnelStepU(val step: String?, val n: Int?, val drops: String?)
data class UniverseFunnel(val stocks: List<FunnelStepU>, val etfs: List<FunnelStepU>, val added: String?)
data class Universe(
    val sets: List<USet>,
    val include: List<UGroup>,
    val size: Int?,
    val total: Int?,
    val asOf: String?,
    val filled: Int?,
    val funnel: UniverseFunnel?,
    val tickers: Map<String, List<String>>,
)
data class FillCell(val key: String, val label: String, val n: Int?, val picked: Boolean)
data class FetchDataset(
    val dataset: String,
    val providers: List<String>,
    val calendar: Boolean,
    val fillCells: List<FillCell>,
    val fillWhy: String?,
    val fillCalendar: Boolean,
)
data class FetchFile(val name: String, val datasets: List<FetchDataset>)
data class CalSet(val k: String, val label: String, val n: Int)
data class CalendarInfo(
    val dataset: String,
    val provider: String,
    val first: String,
    val from: String,
    val namesPerSession: Map<String, Map<String, Int>>?,
    val missing: List<String>,
    val groups: Boolean,
    val page: Int?,
    val callsPerSession: Int?,
    val cap: Int?,
    val used: Int?,
    val sets: List<CalSet>,
    /** The names with a stored bar on or before each session: what a day is held against (#3064). */
    val namesPossible: Map<String, Map<String, Int>>? = null,
    /** The market's full holidays: no session. */
    val holidays: Set<String> = emptySet(),
)
data class SpineInfo(val cadence: String?, val checkedOn: String?)
data class FetchExtras(
    val readAt: String?,
    val today: String,
    val fillEnabled: Boolean,
    val fillOffWhy: String?,
    val universe: Universe,
    val spine: SpineInfo?,
    val identity: JsonObject?,
    val myUniverse: JsonObject?,
    val files: List<FetchFile>,
    val calendars: Map<String, CalendarInfo>,
)

private fun parseUniverse(o: JsonObject): Universe {
    val sets = o.sArr("sets").mapNotNull { el ->
        val s = el as? JsonObject ?: return@mapNotNull null
        USet(
            key = s.sStr("key") ?: return@mapNotNull null,
            label = s.sStr("label") ?: "",
            tier = s.sStr("tier") ?: "",
            words = s.sStr("words") ?: "",
            offered = s.sBool("offered"),
            n = s.sInt("n"),
            on = s.sBool("on"),
        )
    }
    val include = o.sArr("include").mapNotNull { el ->
        val s = el as? JsonObject ?: return@mapNotNull null
        UGroup(s.sStr("key") ?: return@mapNotNull null, s.sStr("words") ?: "", s.sBool("on"))
    }
    val tickers = o.sObj("tickers")?.mapValues { (_, v) -> (v as? JsonArray)?.mapNotNull { it.textOrNull() } ?: emptyList() } ?: emptyMap()
    fun steps(key: String): List<FunnelStepU> = o.sObj("funnel")?.sArr(key)?.mapNotNull { el ->
        val s = el as? JsonObject ?: return@mapNotNull null
        FunnelStepU(s.sStr("step"), s.sInt("n"), s.sStr("drops"))
    } ?: emptyList()
    val addedEl = o.sObj("funnel")?.get("added")
    val funnel = o.sObj("funnel")?.let {
        val addedNum = (addedEl as? JsonPrimitive)?.let { p -> if (!p.isString) p.doubleOrNull?.let(::fmtNum) ?: p.content else p.content }
        UniverseFunnel(steps("stocks"), steps("etfs"), addedNum)
    }
    return Universe(
        sets = sets,
        include = include,
        size = o.sInt("size"),
        total = o.sInt("total"),
        asOf = o.sStr("as_of"),
        filled = o.sInt("filled"),
        funnel = funnel,
        tickers = tickers,
    )
}

fun parseFetchExtras(bytes: ByteArray): FetchExtras? {
    val root = parseObj(bytes) ?: return null
    if (root["ok"] == JsonPrimitive(false)) return null
    val uObj = root.sObj("universe") ?: return null
    val filesArr = root["files"] as? JsonArray ?: return null
    if (root["calendars"] !is JsonObject) return null
    val files = filesArr.mapNotNull { el ->
        val o = el as? JsonObject ?: return@mapNotNull null
        FetchFile(
            name = o.sStr("name") ?: return@mapNotNull null,
            datasets = o.sArr("datasets").mapNotNull { d ->
                val doo = d as? JsonObject ?: return@mapNotNull null
                val fill = doo.sObj("fill")
                FetchDataset(
                    dataset = doo.sStr("dataset") ?: return@mapNotNull null,
                    providers = doo.sArr("providers").mapNotNull { it.textOrNull() },
                    calendar = doo.sBool("calendar"),
                    fillCells = fill?.sArr("cells")?.mapNotNull { c ->
                        val co = c as? JsonObject ?: return@mapNotNull null
                        FillCell(co.sStr("key") ?: return@mapNotNull null, co.sStr("label") ?: "", co.sInt("n"), co.sBool("picked"))
                    } ?: emptyList(),
                    fillWhy = fill?.sStr("why"),
                    fillCalendar = fill?.sBool("calendar") ?: false,
                )
            },
        )
    }
    val calendars = LinkedHashMap<String, CalendarInfo>()
    for ((key, v) in root.sObj("calendars") ?: emptyMap()) {
        val o = v as? JsonObject ?: continue
        fun counts(key: String) = o.sObj(key)?.mapValues { (_, m) ->
            (m as? JsonObject)?.mapValues { (_, n) -> (n as? JsonPrimitive)?.doubleOrNull?.toInt() ?: 0 } ?: emptyMap()
        }
        calendars[key] = CalendarInfo(
            dataset = o.sStr("dataset") ?: key.replace('-', '/'),
            provider = o.sStr("provider") ?: "",
            first = o.sStr("first") ?: "",
            from = o.sStr("from") ?: "",
            namesPerSession = counts("names_per_session"),
            missing = o.sArr("missing").mapNotNull { it.textOrNull() },
            groups = o.sBool("groups"),
            page = o.sInt("page"),
            callsPerSession = o.sInt("calls_per_session"),
            cap = o.sInt("cap"),
            used = o.sInt("used"),
            sets = o.sArr("sets").mapNotNull { s ->
                val so = s as? JsonObject ?: return@mapNotNull null
                CalSet(so.sStr("k") ?: return@mapNotNull null, so.sStr("label") ?: "", so.sInt("n") ?: 0)
            },
            namesPossible = counts("names_possible"),
            holidays = o.sArr("holidays").mapNotNull { it.textOrNull() }.toSet(),
        )
    }
    val spine = root.sObj("spine")?.let { SpineInfo(it.sStr("cadence"), it.sStr("checked_on")) }
    return FetchExtras(
        readAt = root.sStr("read_at"),
        today = root.sStr("today") ?: "",
        fillEnabled = root.sBool("fill_enabled"),
        fillOffWhy = root.sStr("fill_off_why"),
        universe = parseUniverse(uObj),
        spine = spine,
        identity = root.sObj("identity"),
        myUniverse = root.sObj("my_universe"),
        files = files,
        calendars = calendars,
    )
}

/** The applied universe: the offered tier sets that are on, the groups, the names typed by hand. */
data class Applied(val on: Map<String, Boolean>, val include: List<String>, val hand: List<String>)

val TICKER_RE = Regex("^[A-Z0-9.\\-/]{1,12}$")

fun offered(u: Universe): List<USet> = u.sets.filter { it.offered }

/** The server's defaults; on the phone nothing is kept across restarts (no browser storage), so no restored copy. */
fun defaultApplied(u: Universe): Applied = Applied(
    on = offered(u).associate { it.key to it.on },
    include = u.include.filter { it.on }.map { it.key },
    hand = emptyList(),
)

fun restoreApplied(u: Universe, keptSets: List<String>?, keptInclude: List<String>?, keptHand: List<String>?): Applied {
    val base = defaultApplied(u)
    val hand = keptHand.orEmpty().filter { TICKER_RE.matches(it) }
    if (keptSets != null && keptInclude != null && offered(u).any { it.key in keptSets }) {
        return Applied(
            on = offered(u).associate { it.key to (it.key in keptSets) },
            include = u.include.filter { it.key in keptInclude }.map { it.key },
            hand = hand,
        )
    }
    return base.copy(hand = hand)
}

fun isDefault(u: Universe, a: Applied): Boolean =
    offered(u).all { a.on[it.key] == true } && a.include.size == u.include.size && a.hand.isEmpty()

data class Scope(val tiers: List<String>, val names: List<String>, val include: List<String>) {
    fun toJson(): JsonObject = JsonObject(
        mapOf(
            "tiers" to JsonArray(tiers.map { JsonPrimitive(it) }),
            "names" to JsonArray(names.map { JsonPrimitive(it) }),
            "include" to JsonArray(include.map { JsonPrimitive(it) }),
        ),
    )
}

fun scopeOf(u: Universe, on: Map<String, Boolean>, a: Applied): Scope {
    val tiers = ArrayList<String>()
    var names = a.hand.toList()
    if (on["A"] == true) tiers.add("A")
    if (on["E"] == true && on["R"] == true) tiers.add("B")
    else for (k in listOf("E", "R")) if (on[k] == true) names = names + (u.tickers[k] ?: emptyList())
    return Scope(tiers, names, a.include.toList())
}

/** "A · operating + B · ETF + CEF · 6,073 names + 2 by hand" */
fun sumWords(u: Universe, on: Map<String, Boolean>, hand: List<String>): Pair<Int, String> {
    val sets = offered(u).filter { on[it.key] == true }
    val n = sets.sumOf { it.n ?: 0 }
    val label = if (sets.isEmpty()) "no tier set" else sets.joinToString(" + ") { it.label }
    return n to "$label · ${fmtNum(n)} names${if (hand.isNotEmpty()) " + ${hand.size} by hand" else ""}"
}

fun sameApplied(a: Applied, b: Applied): Boolean {
    val keys = a.on.keys + b.on.keys
    return keys.all { (a.on[it] == true) == (b.on[it] == true) } &&
        a.include.sorted() == b.include.sorted() && a.hand == b.hand
}

fun addNames(hand: List<String>, typed: String): List<String> {
    val out = hand.toMutableList()
    for (raw in typed.split(Regex("[\\s,;]+"))) {
        val x = raw.trim().uppercase(Locale.ROOT)
        if (x.isNotEmpty() && TICKER_RE.matches(x) && x !in out) out.add(x)
    }
    return out
}

fun calKey(dataset: String): String = dataset.replace('/', '-')

// Calendar arithmetic on ISO day strings, as `fetchx.ts` does with UTC dates.
private val ISO_DAY = DateTimeFormatter.ISO_LOCAL_DATE
fun isoDay(d: LocalDate): String = d.format(ISO_DAY)
fun parseDay(s: String): LocalDate? = try { LocalDate.parse(s) } catch (e: Exception) { null }
fun yesterday(today: String): String = parseDay(today)?.minusDays(1)?.let(::isoDay) ?: today

val MON = listOf("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
val MONL = listOf("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")

fun hd(s: String): String {
    val d = parseDay(s) ?: return s
    return "${d.dayOfMonth} ${MON[d.monthValue - 1]} ${d.year}"
}

fun pct(a: Int, b: Int): Double = if (b == 0) 0.0 else Math.round(a * 1000.0 / b) / 10.0

fun uniN(u: Universe, on: Map<String, Boolean>): Int =
    offered(u).filter { on[it.key] == true }.sumOf { it.n ?: 0 }

/** The line under the calendar: what counts as a filled day. */
fun calendarRule(c: CalendarInfo): String =
    "weekends and market holidays are not sessions" +
        if (c.namesPerSession == null) "" else "; a day is filled when 98% of the names with a stored price by then have one"

typealias DayState = String

fun dayState(c: CalendarInfo, today: String, day: String, on: Map<String, Boolean>, names: Int): String {
    if (day >= today) return "future"
    val d = parseDay(day) ?: return "future"
    if (d.dayOfWeek == DayOfWeek.SATURDAY || d.dayOfWeek == DayOfWeek.SUNDAY || day in c.holidays) return "nosess"
    if (day < c.from) return "notoff"
    val nps = c.namesPerSession
    if (nps != null) {
        fun inSets(per: Map<String, Int>?) = per.orEmpty().entries.sumOf { (k, v) -> if (on[k] == true) v else 0 }
        val n = inSets(nps[day])
        if (n == 0) return "missing"
        val could = c.namesPossible?.get(day)
        return if (n >= 0.98 * (if (could == null) names else inSets(could))) "filled" else "partly"
    }
    return if (day in c.missing) "missing" else "filled"
}

data class Counts(val filled: Int, val partly: Int, val missing: Int, val notoff: Int, val offered: Int)

fun countRange(c: CalendarInfo, today: String, a: String, b: String, on: Map<String, Boolean>, names: Int): Counts {
    var filled = 0; var partly = 0; var missing = 0; var notoff = 0
    var d: java.time.LocalDate = parseDay(a) ?: return Counts(0, 0, 0, 0, 0)
    val end = parseDay(b)
    if (end != null) {
        while (!d.isAfter(end)) {
            when (dayState(c, today, isoDay(d), on, names)) {
                "filled" -> filled++
                "partly" -> partly++
                "missing" -> missing++
                "notoff" -> notoff++
            }
            d = d.plusDays(1)
        }
    }
    return Counts(filled, partly, missing, notoff, filled + partly + missing)
}

fun periodState(n: Counts): String = when {
    n.offered == 0 -> if (n.notoff > 0) "notoff" else "future"
    n.filled == n.offered -> "filled"
    n.filled == 0 && n.partly == 0 -> "missing"
    else -> "partly"
}

data class Estimate(val calls: Int, val how: String)

fun estimate(c: CalendarInfo, sessions: Int, names: Int): Estimate {
    if (c.groups) {
        val page = c.page ?: 10000
        return Estimate(
            ceil(names.toDouble() * sessions / page).toInt(),
            "${fmtNum(names)} names × ${fmtNum(sessions)} sessions ÷ ${fmtNum(page)} bars a page (the code's page size)",
        )
    }
    val per = c.callsPerSession ?: 1
    return Estimate(sessions * per, "${fmtNum(sessions)} sessions × $per calls a session (the code's estimate)")
}

fun nights(c: CalendarInfo, calls: Int): String {
    val cap = c.cap ?: return "no day cap"
    val room = (cap - (c.used ?: 0)).coerceAtLeast(0)
    val n = if (calls <= room) 1 else 1 + ceil((calls - room).toDouble() / cap).toInt()
    return "$n night${if (n > 1) "s" else ""} under ${c.provider}'s cap of ${fmtNum(cap)} a day (${fmtNum(c.used ?: 0)} used today)"
}

sealed interface Level {
    data object Years : Level
    data class Months(val y: Int) : Level
    data class Days(val y: Int, val m: Int) : Level
}

data class CalCell(
    val blank: Boolean = false,
    val a: String = "",
    val b: String = "",
    val lab: String = "",
    val kind: String = "",
    val y: Int? = null,
    val m: Int? = null,
)

/** [m0] counts from 0, as [Level.Days] and [MON] do. */
private fun lastDay(y: Int, m0: Int): Int = LocalDate.of(y, m0 + 1, 1).lengthOfMonth()

fun cells(c: CalendarInfo, today: String, level: Level): List<CalCell> {
    val out = ArrayList<CalCell>()
    when (level) {
        Level.Years -> {
            val y0 = c.from.take(4).toIntOrNull() ?: return out
            val y1 = today.take(4).toIntOrNull() ?: return out
            for (y in y0..y1) out.add(CalCell(a = "$y-01-01", b = "$y-12-31", lab = "$y", kind = "y", y = y))
        }
        is Level.Months -> for (m in 0..11) {
            val mm = (m + 1).toString().padStart(2, '0')
            out.add(CalCell(a = "${level.y}-$mm-01", b = "${level.y}-$mm-${lastDay(level.y, m).toString().padStart(2, '0')}", lab = MON[m], kind = "m", m = m))
        }
        is Level.Days -> {
            val first = LocalDate.of(level.y, level.m + 1, 1)
            val lead = (first.dayOfWeek.value + 6) % 7
            repeat(lead) { out.add(CalCell(blank = true)) }
            val days = lastDay(level.y, level.m)
            for (d in 1..days) {
                val k = "${level.y}-${(level.m + 1).toString().padStart(2, '0')}-${d.toString().padStart(2, '0')}"
                out.add(CalCell(a = k, b = k, lab = "$d", kind = "d"))
            }
        }
    }
    return out
}

data class CalRange(val a: String?, val b: String?, val aEnd: String?)

fun pickCell(r: CalRange, a: String, b: String): CalRange {
    if (r.a == null || r.b != null) return CalRange(a, null, b)
    if (b < r.a) return CalRange(a, r.aEnd, r.aEnd)
    return r.copy(b = b)
}

data class RangeOf(val lo: String, val hi: String, val picked: Boolean, val done: Boolean)

fun rangeOf(c: CalendarInfo, today: String, r: CalRange): RangeOf {
    val yest = yesterday(today)
    if (r.a == null) return RangeOf(c.from, yest, false, false)
    val end = r.b ?: r.aEnd ?: r.a
    return RangeOf(maxOf(r.a, c.from), minOf(end, yest), true, r.b != null)
}

/** What "Fill this range" sends (v1 `Cal.run`): the dates, and for a calendar by tier set the scope of the ticked sets. */
fun rangeBody(u: Universe, c: CalendarInfo, a: Applied, groups: Map<String, Boolean>, lo: String, hi: String): JsonObject {
    val map = LinkedHashMap<String, JsonElement>()
    if (c.groups) {
        val on = c.sets.filter { groups[it.k] == true }.associate { it.k to true }
        val scope = scopeOf(u, on, a)
        map["tiers"] = JsonArray(scope.tiers.map { JsonPrimitive(it) })
        map["names"] = JsonArray(scope.names.map { JsonPrimitive(it) })
        map["include"] = JsonArray(scope.include.map { JsonPrimitive(it) })
    }
    map["backfill_from"] = JsonPrimitive(lo)
    map["backfill_to"] = JsonPrimitive(hi)
    return JsonObject(map)
}

/** The body of a build schedule press: cadence JSON, or empty for pause / resume. */
fun scheduleCadenceBody(cadence: String, nextDue: String): JsonObject =
    JsonObject(mapOf("cadence" to JsonPrimitive(cadence), "next_due" to JsonPrimitive(nextDue)))

// ── Data sources (`app/source_test/checks.py` report, `settings/SourceTest.tsx`) ───────────────────────────────

data class SourceRow(
    val name: String,
    val role: String,
    val rhythm: String?,
    val note: String?,
    val has: Int?,
    val of: Int?,
    val share: Double?,
    val reference: Boolean,
    val closest: Boolean,
)

data class SourceKind(
    val key: String,
    val name: String,
    val rule: String,
    val unit: String,
    val state: String,
    val share: Double?,
    val compared: Int?,
    val tested: String?,
    val why: String?,
    val says: List<String>,
    val candidates: List<String>,
    val sources: List<SourceRow>,
)

fun parseSourceTest(bytes: ByteArray): List<SourceKind>? {
    val root = parseObj(bytes) ?: return null
    if (!root.sBool("ok")) return null
    val kinds = root["kinds"].arr() ?: return null
    return kinds.mapNotNull { el ->
        val k = el.obj() ?: return@mapNotNull null
        SourceKind(
            key = k.sStr("key") ?: return@mapNotNull null,
            name = k.sStr("name") ?: "",
            rule = k.sStr("rule") ?: "",
            unit = k.sStr("unit") ?: "",
            state = k.sStr("state") ?: "not tested",
            share = k.sNum("share"),
            compared = k.sInt("compared"),
            tested = k.sStr("tested"),
            why = k.sStr("why"),
            says = k.sArr("says").mapNotNull { it.textOrNull() },
            candidates = k.sArr("candidates").mapNotNull { it.textOrNull() },
            sources = k.sArr("sources").mapNotNull { it.obj() }.map { s ->
                SourceRow(
                    s.sStr("name") ?: "", s.sStr("role") ?: "", s.sStr("rhythm"), s.sStr("note"), s.sInt("has"), s.sInt("of"),
                    s.sNum("share"), s.sBool("reference"), s.sBool("closest"),
                )
            },
        )
    }
}

/** `98.8%`; a full match alone says 100%, so 99.96 stays 99.9%. */
fun shareWords(share: Double): String = if (share == 100.0) "100%" else String.format(Locale.US, "%.1f%%", minOf(share, 99.9))

/** `2026-12-28` as `28 Dec`. */
fun shortDay(iso: String): String = LocalDate.parse(iso).format(DateTimeFormatter.ofPattern("d MMM", Locale.US))
