package com.revenuechaser.v2.ui.settings

import com.revenuechaser.v2.repo.PressSpec
import com.revenuechaser.v2.repo.Snapshot
import com.revenuechaser.v2.ui.num
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.objects
import com.revenuechaser.v2.ui.str
import com.revenuechaser.v2.ui.texts
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

/*
 * What v1 draws of the served files and of their control, as data (`module_settings/v2_parts.py`): `/api/settings/files`
 * for the Database section, `/api/settings/control` for Fetch/Health. The words come from the server, as on the web
 * (`settings/files.ts`); `PartsTest` holds both to one sample.
 */

const val FILES_PATH = "api/v1/proxy/api/settings/files"
const val CONTROL_PATH = "api/v1/proxy/api/settings/control"
const val LOGIN_PATH = "api/v1/proxy/api/settings/ibkr-login"
const val RECOUNT_JOB = "storage-picture"
fun samplePath(table: String, kept: Boolean): String = "api/v1/proxy/api/settings/sample/$table${if (kept) "?cached=1" else ""}"
fun stockFilterPath(name: String): String = "api/v1/proxy/api/build/switch/$name"

val PART_PRESSES: List<PressSpec> = listOf(
    PressSpec("POST", stockFilterPath("{name}"), "v2", json = true),
    PressSpec("POST", "api/v1/proxy/run/$RECOUNT_JOB", "v2", json = false),
    PressSpec("POST", LOGIN_PATH, "v2", json = true),
)

/** When the dashboard built the model an answer is from, whether a newer one is on its way, and why the last one failed. */
data class PartAge(val builtMs: Long, val rebuilding: Boolean, val staleError: String?)

/** v1's strip (`control_render.STALE_MINUTES`): how old the numbers may be before the page says so. */
const val STALE_MINUTES = 60
/** The time in Amsterdam, with its date when that is not today there, and its year when that is not this one. */
fun PartAge.clock(nowMs: Long): String {
    val (built, now) = listOf(builtMs, nowMs).map { Instant.ofEpochMilli(it).atZone(AMSTERDAM) }
    val form = if (built.toLocalDate() == now.toLocalDate()) "HH:mm" else if (built.year == now.year) "d MMM HH:mm" else "d MMM yyyy HH:mm"
    return built.format(DateTimeFormatter.ofPattern(form, Locale.US))
}
/** The age of a copy whose last read failed: no newer model is on its way to it, whatever the copy says (#3069). */
fun PartAge.seenIn(snapshot: Snapshot?): PartAge = if (snapshot?.problem != null) copy(rebuilding = false) else this
fun PartAge.stale(nowMs: Long): Boolean = !rebuilding && nowMs - builtMs >= STALE_MINUTES * 60_000L

private val AMSTERDAM: ZoneId = ZoneId.of("Europe/Amsterdam")

private fun ageOf(root: JsonObject): PartAge? {
    val built = root.str("built_at")?.let { runCatching { OffsetDateTime.parse(it).toInstant().toEpochMilli() }.getOrNull() } ?: return null
    return PartAge(built, root.yes("rebuilding"), if (root.yes("stale")) root.str("error") ?: "unknown error" else null)
}

data class PartColumn(val name: String, val type: String, val from: String?)
data class ServingBuild(
    val file: String, val mode: String, val built: String, val parquet: String, val audit: String, val auditFound: String?,
    val differs: Boolean, val owed: String?,
)
data class BuildStep(
    val title: String, val dataset: String, val state: String, val from: String, val limits: String?, val raw: String, val parquet: String,
    val build: String, val checked: String, val writes: String,
)
data class FileReader(val board: String, val group: String, val planned: Boolean, val tables: String, val needs: String, val writes: String?, val alsoReads: String)

/** One table; [sampled] when the dashboard has example rows for it, [built] when its file is there to read them from. */
data class PartTable(val name: String, val sampled: Boolean, val built: Boolean, val notes: List<String>, val columns: List<PartColumn>)
data class ServedFile(
    val name: String, val words: String, val path: String, val raw: String, val parquet: String, val walked: String,
    val steps: List<BuildStep>, val readersLine: String, val readers: List<FileReader>, val tables: List<PartTable>,
)
data class BoardFile(val name: String, val words: String, val path: String, val also: List<String>, val tables: List<PartTable>)
data class FilesPart(
    val age: PartAge?, val buildsLine: String, val builds: List<ServingBuild>, val files: List<ServedFile>, val boardLine: String,
    val boardFiles: List<BoardFile>,
)

private fun JsonObject.yes(key: String): Boolean = flag(key) == true
private fun JsonObject.flag(key: String): Boolean? = (this[key] as? JsonPrimitive)?.booleanOrNull
private fun JsonObject.list(key: String): String = texts(key).joinToString(", ").ifEmpty { "—" }
private fun root(bytes: ByteArray): JsonObject? = runCatching { Json.parseToJsonElement(bytes.toString(Charsets.UTF_8)) as? JsonObject }.getOrNull()?.takeIf { it.flag("ok") != false }

private fun plain(o: JsonObject): PartTable = PartTable(
    o.str("name") ?: "", sampled = false, built = true, notes = emptyList(),
    columns = (o["columns"] as? JsonArray).orEmpty().mapNotNull { c -> (c as? JsonArray)?.let { PartColumn(cellWords(it.getOrNull(0)), cellWords(it.getOrNull(1)), null) } },
)

private fun servedFile(o: JsonObject): ServedFile {
    val samples = o.objects("samples").associateBy { it.str("table") }
    val roots = o.obj("roots")
    val readers = o.obj("readers")
    return ServedFile(
        name = o.str("name") ?: "", words = o.str("words") ?: "", path = o.str("path") ?: "", raw = roots?.str("raw") ?: "—",
        parquet = roots?.str("parquet") ?: "—", walked = o.str("walked") ?: "", readersLine = readers?.str("line") ?: "",
        steps = o.objects("steps").map { s ->
            val sources = s.texts("sources")
            val from = s.objects("from")
            BuildStep(
                title = "${s.num("step")?.toInt() ?: "—"}. ${s.str("label") ?: ""}", dataset = s.str("dataset") ?: "",
                state = listOfNotNull(s.str("state"), s.str("role_words")).joinToString(" · "),
                from = when {
                    sources.isNotEmpty() -> sources.joinToString(", ")
                    from.isNotEmpty() -> from.joinToString(", ") { "step ${it.num("step")?.toInt()}" }
                    else -> "—"
                },
                limits = s.str("limits"), raw = s.str("raw") ?: "—", parquet = s.str("parquet") ?: "—",
                build = listOfNotNull(s.str("cadence") ?: "—", s.str("next")).joinToString(" · "),
                checked = "checked ${s.str("checked") ?: "—"} · source as of ${s.str("source_as_of") ?: "—"}", writes = s.list("tables"),
            )
        },
        readers = readers?.objects("boards").orEmpty().map { r ->
            FileReader(
                r.str("board") ?: "", r.str("group") ?: "", r.yes("planned"), r.list("tables"), r.list("needs"), r.str("writes"), r.list("also_reads"),
            )
        },
        tables = o.objects("tables").map { t ->
            val sample = samples[t.str("name")] ?: return@map plain(t)
            PartTable(
                t.str("name") ?: "", sampled = true, built = sample.yes("built"), notes = sample.texts("notes"),
                columns = sample.objects("columns").map { PartColumn(it.str("name") ?: "", it.str("type") ?: "", it.str("from")) },
            )
        },
    )
}

fun parseFilesPart(bytes: ByteArray): FilesPart? {
    val root = root(bytes) ?: return null
    if (root["files"] !is JsonArray) return null
    val builds = root.obj("builds") ?: return null
    val boards = root.obj("board_files") ?: return null
    return FilesPart(
        age = ageOf(root),
        buildsLine = listOfNotNull(builds.str("live"), builds.str("owed")).joinToString(" · "),
        builds = builds.objects("rows").map { b ->
            ServingBuild(
                b.str("file") ?: "", listOfNotNull(b.str("mode"), b.str("mode_note")).joinToString(" · "), b.str("built") ?: "—", b.str("parquet") ?: "—",
                listOfNotNull(b.str("audit") ?: "—", b.str("audit_at")).joinToString(" · "), b.str("audit_found"), b.yes("differs"), b.str("owed"),
            )
        },
        files = root.objects("files").map(::servedFile),
        boardLine = boards.str("line") ?: "",
        boardFiles = boards.objects("files").map { b ->
            BoardFile(b.str("name") ?: "", b.str("words") ?: "", b.str("path") ?: "", b.texts("also"), b.objects("tables").map(::plain))
        },
    )
}

/** An example cell: an empty one says so, a list or an object as its text. */
fun cellWords(value: Any?): String = when (value) {
    null, is JsonNull -> "—"
    is JsonPrimitive -> value.content
    else -> value.toString()
}

/** Five rows of one table: for each row, a value a column. */
data class Sample(val columns: List<String>, val rows: List<List<String>>)

fun parseSample(code: Int, text: String): Result<Sample> {
    val body = runCatching { Json.parseToJsonElement(text) as? JsonObject }.getOrNull()
    val rows = body?.get("rows") as? JsonArray
    if (code !in 200..299 || rows == null || body["columns"] !is JsonArray) return Result.failure(IllegalStateException(body?.str("error") ?: "HTTP $code"))
    return Result.success(Sample(body.objects("columns").map { it.str("name") ?: "" }, rows.map { r -> (r as? JsonArray).orEmpty().map(::cellWords) }))
}

// ── The control part ───────────────────────────────────────────────────────────────────────────────────────────────

data class ReadError(val table: String, val where: String, val error: String)
data class Gateway(val state: String, val ok: Boolean, val words: String, val login: Boolean)

/** One board's stock filter; [on] is null while its switch could not be read. */
data class StockFilter(val name: String, val label: String, val on: Boolean?, val words: String)

/** [share] is null while the coverage was never measured, and [ok] with it. */
data class Coverage(val share: Float?, val text: String, val ok: Boolean?)
/** One run in words; [error] is what stopped it, as the builder wrote it. */
data class HealthRun(val line: String, val error: String?)
data class DatasetHealth(val dataset: String, val coverage: Coverage?, val open: Int, val issues: List<String>, val runs: List<HealthRun>)
data class FileHealth(val name: String, val open: Int, val datasets: List<DatasetHealth>)
data class ControlPart(
    val age: PartAge?, val errors: List<ReadError>, val gateway: Gateway, val filters: List<StockFilter>, val walked: String, val files: List<FileHealth>,
)

fun parseControlPart(bytes: ByteArray): ControlPart? {
    val root = root(bytes) ?: return null
    if (root["files"] !is JsonArray || root["filters"] !is JsonArray) return null
    val gateway = root.obj("gateway") ?: return null
    return ControlPart(
        age = ageOf(root),
        errors = root.objects("errors").map { ReadError(it.str("table") ?: "", it.str("where") ?: "", it.str("error") ?: "") },
        gateway = Gateway(gateway.str("state") ?: "—", gateway.yes("ok"), gateway.str("words") ?: "", gateway.yes("login")),
        filters = root.objects("filters").map { StockFilter(it.str("name") ?: "", it.str("label") ?: "", it.flag("on"), it.str("words") ?: "") },
        walked = root.str("walked") ?: "",
        files = root.objects("files").map { f ->
            FileHealth(f.str("name") ?: "", f.num("open")?.toInt() ?: 0, f.objects("datasets").map { d ->
                DatasetHealth(
                    dataset = d.str("dataset") ?: "",
                    coverage = d.obj("coverage")?.let { Coverage(it.num("share")?.toFloat(), it.str("text") ?: "", it.flag("ok")) },
                    open = d.num("open")?.toInt() ?: 0,
                    issues = d.objects("issues").map { i -> "${i.str("kind") ?: "—"}: ${i.str("detail") ?: ""} · ${i.str("key") ?: ""} · since ${i.str("since") ?: "—"}" },
                    runs = d.objects("runs").map { r ->
                        val failed = r.str("result") == "failed"
                        HealthRun(listOfNotNull(
                            r.str("when") ?: "—", r.str("result") ?: "—", "as of ${r.str("as_of") ?: "—"}", "${r.str("rows") ?: "—"} rows", "${r.str("calls") ?: "—"} calls", r.str("note").takeIf { !failed },
                        ).joinToString(" · "), r.str("note").takeIf { failed })
                    },
                )
            })
        },
    )
}

/** The gateway's login address, asked at the press; anything that is not a web address is refused. */
fun loginAddress(code: Int, text: String): Result<String> {
    val body = runCatching { Json.parseToJsonElement(text) as? JsonObject }.getOrNull()
    val url = body?.str("url")?.takeIf { code in 200..299 && Regex("^https?://").containsMatchIn(it) }
    return if (url != null) Result.success(url) else Result.failure(IllegalStateException(body?.str("error") ?: "HTTP $code"))
}

/** A switch press's answer: null when the store took it, else why not. */
fun switchRefusal(code: Int, text: String): String? {
    val body = runCatching { Json.parseToJsonElement(text) as? JsonObject }.getOrNull()
    return if (code in 200..299 && body?.yes("ok") == true) null else body?.str("error") ?: "HTTP $code"
}
