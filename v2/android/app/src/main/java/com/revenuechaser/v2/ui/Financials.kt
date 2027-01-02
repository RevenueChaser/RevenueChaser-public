package com.revenuechaser.v2.ui

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.repo.Snapshot
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.time.LocalDate

/*
 * The Financials board as the phone draws it, the twin of the web's `v2/web/src/financials/data.ts`: what `/api/financials/v2`
 * answers, one company's models in v1's words (`module_financials/v2_split.py`). The server writes every figure; nothing is
 * formatted or computed here. `FinancialsTest` reads the web's own invented companies.
 */

const val FIN_BOARD = "module_financials"
/** The company v1 opens on while no report was made (`v2_split.DEFAULT_TICKER`). */
const val FIN_FIRST = "AAPL"
private const val ROUTE = "api/v1/proxy/api/financials/v2"
const val FIN_NAMES_PATH = "$ROUTE/names"
/** [again] computes the models anew, where the dashboard would give the answer it kept. */
fun finPath(ticker: String, again: Boolean = false) = "$ROUTE?ticker=$ticker${if (again) "&refresh=1" else ""}"

private fun pair(o: JsonObject) = RcPair(o.str("label") ?: "", o.str("value") ?: DASH, o.truthy("strong"), o.str("note"), o.str("grade"))
/** [values] are the numbers the peers are sorted by, in the order of the figures after the ticker. */
class FinPeer(o: JsonObject) {
    val ticker = o.str("ticker") ?: ""
    val marks = o.objects("marks").map { (it.str("text") ?: "") to (it.str("title") ?: "") }
    val cells = o.texts("cells")
    val values = o.arr("values").map(::numOf)
}
/** [step] is the tint: 1 to 4 at or above the base value, -1 to -4 below it, 0 without a value. */
class FinCell(val text: String, val step: Int)

sealed interface FinBlock {
    class Pairs(o: JsonObject) : FinBlock {
        val title = o.str("title") ?: ""
        val rows = o.objects("rows").map(::pair)
        val foot = o.str("foot")
    }
    /** The web's table turned: a line of the statement in each row, a year in each column. */
    class Table(o: JsonObject) : FinBlock {
        val title = o.str("title") ?: ""
        private val head = o.texts("head")
        private val web = o.arr("rows").map { row -> (row as? JsonArray).orEmpty().map(::textOf) }
        val years = web.map { "Y${it.firstOrNull() ?: DASH}" }
        val rows = head.drop(1).mapIndexed { i, label -> label to web.map { it.getOrNull(i + 1) ?: DASH } }
    }
    class Check(o: JsonObject) : FinBlock {
        val ok = o.truthy("ok")
        val word = o.str("word") ?: ""
        val items = o.texts("items")
    }
    class Words(o: JsonObject) : FinBlock { val text = o.str("text") ?: "" }
    class Peers(o: JsonObject) : FinBlock {
        val title = o.str("title") ?: ""
        val head = o.texts("head")
        val rows = o.objects("rows").map(::FinPeer)
    }
    /** The web's grid turned: a WACC in each row, a growth in each column. */
    class Grid(o: JsonObject) : FinBlock {
        val title = o.str("title") ?: ""
        val growth = o.texts("growth")
        private val web = o.arr("cells").map { line -> (line as? JsonArray).orEmpty().map { c -> (c as? JsonObject).let { FinCell(it?.str("text") ?: DASH, it?.num("step")?.toInt() ?: 0) } } }
        val rows = o.texts("wacc").mapIndexed { i, wacc -> wacc to web.map { it.getOrNull(i) ?: FinCell(DASH, 0) } }
        /** The row and the column of the model's own value. */
        val base = o.arr("base").mapNotNull { numOf(it)?.toInt() }.let { at -> if (at.size == 2) at[1] to at[0] else null }
        val rule = o.str("rule") ?: ""
    }
}
class FinSection(o: JsonObject) {
    val key = o.str("key") ?: ""
    val title = o.str("title") ?: ""
    val note = o.str("note")
    /** A kind this app does not know yet is left out. */
    val blocks = o.objects("blocks").mapNotNull {
        when (it.str("kind")) {
            "pairs" -> FinBlock.Pairs(it)
            "table" -> FinBlock.Table(it)
            "check" -> FinBlock.Check(it)
            "text" -> FinBlock.Words(it)
            "peers" -> FinBlock.Peers(it)
            "grid" -> FinBlock.Grid(it)
            else -> null
        }
    }
}
/** [passed] is null where the store does not know. */
class FinLine(o: JsonObject) {
    val passed = when (textOf(o["passed"])) { "true" -> true; "false" -> false; else -> null }
    val label = o.str("label") ?: ""
    val value = listOfNotNull(o.str("value"), o.str("threshold")?.ifEmpty { null }).joinToString(" ")
}
class FinSignal(o: JsonObject) {
    val title = listOfNotNull(o.str("name"), o.str("score")).joinToString(" ")
    val lines = o.objects("lines").map(::FinLine)
}
class FinRemarks(o: JsonObject) {
    val name = o.str("name") ?: ""
    val score = "${o.str("score") ?: DASH} / ${o.str("max") ?: DASH}"
    val share = o.num("share")?.toFloat() ?: 0f
    val scored = o.truthy("scored")
    val facts = o.texts("facts")
    val tags = o.objects("tags").map { (it.str("text") ?: "") to (it.str("tone") ?: "") }
    val signals = o.objects("signals").map(::FinSignal)
}
/** A step from revenue to net income; [from] and [to] are places between 0 and 1. [whole]: a line of the statement, not what lies between two. */
class FinStep(o: JsonObject) {
    val label = o.str("label") ?: ""
    val text = o.str("text") ?: DASH
    val share = o.str("share") ?: DASH
    val from = o.num("from")?.toFloat() ?: 0f
    val to = o.num("to")?.toFloat() ?: 0f
    val whole = o.truthy("whole")
}
/** The stored statements of a company by year or by quarter as charts (#3543), the web's `statementChart` and `StatementCharts`. */
class FinStatements(o: JsonObject) {
    val labels = o.texts("labels")
    val lead = o.str("lead")
    val notes = o.texts("notes")
    val bridgeTitle = o.obj("bridge")?.str("title")
    val bridge = o.obj("bridge")?.objects("rows").orEmpty().map(::FinStep)
    val charts = o.objects("charts").map { c ->
        val series = c.objects("series").map { (it.str("name") ?: "") to it.arr("values").map(::numOf) }
        val dollars = c.str("unit") == "usd"
        F13Panel(
            "${c.str("title")}, ${if (dollars) "US dollars" else "% of revenue"}", series.first().first, bars = c.str("mark") == "bars", labels, series.first().second, null, 1, c.str("method") ?: "",
            more = series.drop(1), unit = if (dollars) F13Unit.Money else F13Unit.Percent, across = F13Across(),
            // A margin is read against zero, so its axis holds it.
            top = if (dollars) null else maxOf(0.0, series.flatMap { it.second }.filterNotNull().max() * 1.05),
        )
    }
}
class FinAnswer(o: JsonObject) {
    val ticker = o.str("ticker") ?: ""
    val company = o.str("company") ?: ticker
    val sub = o.str("sub") ?: ""
    val facts = o.objects("facts").map { RelTile(it.str("label") ?: "", it.str("value") ?: DASH, listOfNotNull(it.str("note")?.ifEmpty { null })) }
    val source = o.str("source") ?: ""
    val asOf = o.str("as_of")
    val filed = o.str("filed")
    val warnings = o.texts("warnings")
    val remarks = FinRemarks(o.obj("remarks") ?: JsonObject(emptyMap()))
    val sections = o.objects("sections").map(::FinSection)
    /** Annual, then quarterly; one without statements is left out, and an answer kept from an older server has neither. */
    val statements = listOf("Annual" to "annual", "Quarterly" to "quarterly").mapNotNull { (name, key) -> o.obj("history")?.obj(key)?.let { name to FinStatements(it) } }
    val help = o.str("help") ?: ""
    val disclaimer = o.str("disclaimer") ?: ""
}
private val LISTED = Regex("""\['([^\]]*)'\]""")
private val WHOLE_SHARES = Regex("""^(\d{1,3}(?:,\d{3})+)\.00$""")
/** As the web's: a whole count of shares has no cents, a list has no brackets, a loss is `-$1`, and the store is named by its board. */
private fun finWords(text: String) = WHOLE_SHARES.replace(LISTED.replace(text) { it.groupValues[1].split("', '").joinToString(", ") }, "$1")
    .replace("ticker_scores", "Asymmetric Growth's stored scores").replace("\$-", "-\$")
fun parseFinancials(body: ByteArray): FinAnswer {
    val o = json.parseToJsonElement(body.decodeToString()) as JsonObject
    check(o.truthy("ok") && "sections" in o) { leapsReason(o) ?: "the answer is not readable" }
    return FinAnswer(wordsOf(o, setOf("ticker", "as_of", "key", "kind", "tone", "grade"), ::finWords))
}

/** The names to pick from; a theme of a name is its place in the answer's `themes`. */
class FinNames(o: JsonObject) {
    val meta = filterMeta(JsonObject(mapOf("filters" to (o.obj("meta") ?: JsonObject(emptyMap())))))
    private val themes = o.texts("themes")
    val rows = o.objects("rows").map { r -> factOf(r).copy(themeIds = r.arr("themes").mapNotNull { numOf(it)?.toInt() }.mapNotNull(themes::getOrNull)) }
}

/** The open company is always among the names, as in v1, also when the board's own cut leaves it out. */
fun finRows(names: FinNames, open: String, company: String) =
    if (names.rows.any { it.ticker == open }) names.rows else listOf(factOf(JsonObject(mapOf("ticker" to JsonPrimitive(open), "name" to JsonPrimitive(company))))) + names.rows

/** The names the filters and the search leave. */
fun finVisible(rows: List<FilterRow>, f: FilterState, query: String, now: LocalDate): Pair<List<FilterRow>, (FilterRow) -> Boolean> {
    val on = f.copy(rules = emptySet(), q = query)
    val pass = { row: FilterRow -> passAll(row, on, now) }
    return rows.filter(pass) to pass
}
/** Why a saved view's name was not opened, in the web's words. */
fun finAway(ticker: String, names: FinNames?) =
    if (names?.rows.orEmpty().any { it.ticker == ticker }) "$ticker is hidden by your filters." else "$ticker is not among this board's names."

// ── the peers in the order asked for; v1's until one is ──

fun finColumns(b: FinBlock.Peers) = b.head.mapIndexed { i, label -> ScreenColumn(if (i == 0) "ticker" else "${i - 1}", label, if (i == 0) "text" else "number", null, "", null) }
fun finPeers(b: FinBlock.Peers, sort: Sort?): List<FinPeer> {
    if (sort == null) return b.rows
    if (sort.key == "ticker") return if (sort.desc) b.rows.sortedByDescending { it.ticker } else b.rows.sortedBy { it.ticker }
    val i = sort.key.toIntOrNull() ?: return b.rows
    val (known, missing) = b.rows.partition { it.values.getOrNull(i) != null }
    return (if (sort.desc) known.sortedByDescending { it.values[i]!! } else known.sortedBy { it.values[i]!! }) + missing
}

// ── the saved view: the web's keys ──

val FIN_VIEW_KEYS = setOf("filters", "query", "focal")
fun finView(filters: FilterState, query: String, focal: String, other: Map<String, JsonElement> = emptyMap()) = JsonObject(
    other + mapOf("filters" to filtersToJson(filters.copy(q = query), REL_RULES), "query" to JsonPrimitive(query), "focal" to JsonPrimitive(focal)),
)

// ── the reads ──

/** What is on screen: the [answer] of [ticker], or the company being computed ([reading]). A failed read keeps its numbers. */
data class FinRead(val ticker: String, val answer: FinAnswer? = null, val reading: Boolean = true, val snapshot: Snapshot? = null, val reason: String? = null)

class FinState(private val door: Door, private val repo: Repository) {
    val read = MutableStateFlow<FinRead?>(null)
    val names = MutableStateFlow<FinNames?>(null)
    /** Why the names could not be read; null while they stand. */
    val unread = MutableStateFlow<String?>(null)
    private var turn = 0

    /** The copy the phone keeps is of the last company that was read; another one's copy is never shown for this one. */
    suspend fun open(ticker: String, again: Boolean = false) {
        // Coming back to the page while this company is still being computed: that answer is the one to wait for.
        if (!again && read.value?.let { it.ticker == ticker && it.reading } == true) return
        val mine = ++turn
        read.value = read.value?.takeIf { it.ticker == ticker }?.copy(reading = true) ?: FinRead(ticker)
        try {
            repo.load(FIN_BOARD, finPath(ticker, again)).collect { s ->
                val got = s.body?.let { body -> withContext(Dispatchers.Default) { runCatching { parseFinancials(body) } } }
                // A locked store answers with its reason, which the plain read of the door leaves out.
                val why = if (mine == turn && s.problem == Problem.ServerDown && s.detail == "HTTP 503") newsRead(door, finPath(ticker)).exceptionOrNull()?.message else null
                if (mine != turn) return@collect          // another company was opened meanwhile
                val was = read.value ?: return@collect
                val broken = got?.exceptionOrNull()?.takeIf { s.checked }
                val snapshot = if (broken != null) s.copy(problem = Problem.Unreadable, detail = broken.message) else s
                read.value = was.copy(answer = got?.getOrNull()?.takeIf { it.ticker == ticker } ?: was.answer, reading = !s.checked, snapshot = snapshot, reason = why)
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (mine == turn) read.value = read.value?.copy(reading = false, snapshot = Snapshot(null, null, Problem.Unreadable, e.javaClass.simpleName, checked = true))
        }
    }

    /** The names change once a day: they are read when the page opens without them, and [again] on Refresh. */
    suspend fun readNames(again: Boolean = false) {
        if (names.value != null && !again) return
        newsRead(door, FIN_NAMES_PATH).onSuccess { o ->
            val got = withContext(Dispatchers.Default) { FinNames(o) }
            names.value = got
            unread.value = null
        }.onFailure { e -> unread.update { e.message ?: "no answer" } }
    }
}

/** The saved view's place for a name: null and anything that is no ticker open v1's first company. */
fun finFocal(state: JsonObject?): String = oipdTicker(state?.str("focal")) ?: FIN_FIRST
