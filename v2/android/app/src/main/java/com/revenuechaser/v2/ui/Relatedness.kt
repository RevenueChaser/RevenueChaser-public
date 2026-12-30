package com.revenuechaser.v2.ui

import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.graphPartKey
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.time.LocalDate

/*
 * The Relatedness board as pure functions, the twin of the web's `v2/web/src/relatedness/data.ts` (claude-coordinator
 * `repos/revenuechaser/board_relatedness/plans/2026-12-23_2135_claude-a_v2-relatedness-board-plan.md`, PR C): one company
 * and the 25 whose business is closest to it. `RelatednessTest` holds both twins against what v1's own page printed
 * (`relatedness.sample.json`).
 */

const val REL_BOARD = "module_relatedness"
/** Relatedness' filter bar has no rule chips, as Co-movement's. */
val REL_RULES = CO_RULES
val REL_HORIZONS = listOf("1", "3", "5", "10")
const val REL_STALE = "stale"

class RelName(val row: FilterRow, val stale: Boolean, val writer: String?)

/** The envelope: the companies to pick from, in the board's order. */
class RelRun(val runId: String, val asof: String?, val names: List<RelName>, val writer: String?, val shards: Int, val indexes: List<String>) {
    val rows = names.map { it.row }
    val byTicker = names.associateBy { it.row.ticker }
    /** Then the badge tells none apart, so the page says it once. */
    val allStale = names.size > 1 && names.all { it.stale }
}

private fun words(o: JsonObject, key: String) = (o[key] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> p.isString }?.content }

/** v1 `expandCompanies`: a key at its common value is left out of a row. */
fun parseRel(body: ByteArray): RelRun? {
    val o = json.parseToJsonElement(body.decodeToString()) as? JsonObject ?: return null
    val data = o.obj("data") ?: return null
    val sets = data.arr("index_sets").map { set -> (set as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.content }.orEmpty() }
    val main = data.str("writer")
    val names = data.arr("companies").mapNotNull { e ->
        val c = e as? JsonObject ?: return@mapNotNull null
        val ticker = c.str("ticker") ?: return@mapNotNull null
        RelName(
            FilterRow(
                ticker = ticker, name = c.str("name") ?: ticker, index = c.num("index_set")?.toInt()?.let(sets::getOrNull).orEmpty(),
                marketCap = c.num("market_cap"), sector = c.str("sector"), industry = c.str("industry"),
                gics = words(c, "gics") ?: words(c, "gics_codes")?.let { listOf(c.str("sector") ?: "", c.str("industry") ?: "") + it },
                earnings = toDay(c["earnings_date"]), rules = emptyMap(), also = words(c, "also").orEmpty(),
            ),
            c.truthy("stale"), if ("writer" in c) c.str("writer") else main,
        )
    }
    return RelRun(o.str("run_id") ?: return null, o.str("data_asof"), names, main, data.num("peers_shards")?.toInt() ?: 1, sets.flatten().distinct().sorted())
}

class RelTile(val label: String, val value: String, val lines: List<String>)

/** The part `rel-head` (`module_relatedness/v2_split.py`): what v1's page says around the rows. */
class RelHead(o: JsonObject) {
    val tiles = o.arr("tiles").mapNotNull { it as? JsonObject }.map { RelTile(it.str("label") ?: "", it.str("value") ?: "", words(it, "lines").orEmpty()) }
    val syncText = o.str("sync_text") ?: ""
    val sub = o.str("sub") ?: ""
    val help = o.str("help") ?: ""
    val writer = o.str("writer")
    val visiblePeers = o.num("visible_peers")?.toInt()?.coerceAtLeast(1) ?: REL_VISIBLE
    val beyondH = o.num("beyond_h")?.toInt() ?: 1
    val meta = filterMeta(o)
    val health = o.obj("provider_health")?.let(::providerHealth)
}
/** v1 `PEERS_VISIBLE`, for a run without a head. */
const val REL_VISIBLE = 10

/** The part with the run it was written for; [head] is null for one this screen cannot read. */
class RelHeadPart(val runId: String, val head: RelHead?)

fun parseRelHead(body: ByteArray): RelHeadPart? {
    val o = json.parseToJsonElement(body.decodeToString()) as? JsonObject ?: return null
    val data = o.obj("data")?.takeIf { it["tiles"] is JsonArray && it.num("visible_peers") != null && it.obj("filters") != null }
    return RelHeadPart(o.str("run_id") ?: return null, data?.let(::RelHead))
}

/** Why the totals of [run] are not on screen; null when they are, or are still on their way ([asked] is the last run asked for). */
fun relHeadNote(run: RelRun?, part: RelHeadPart?, asked: String?, problem: Problem?): String? = when {
    run == null || asked != run.runId || (part?.runId == run.runId && part.head != null) -> null
    part?.runId == run.runId || problem == Problem.NoEnvelope -> "The totals of this run are not stored. Press Refresh to write them."
    else -> "The totals of this run did not load."
}

/** v1's line under the company's name. */
fun relClassLine(n: RelName) = listOfNotNull(
    n.row.sector ?: "", n.row.industry, n.row.also.takeIf { it.isNotEmpty() }?.let { "also ${it.joinToString(", ")}" },
).joinToString(" · ")

/** v1's two badges of a company. */
fun relMarks(n: RelName?, main: String?, allStale: Boolean): List<String> {
    if (n == null) return emptyList()
    return listOfNotNull(REL_STALE.takeIf { n.stale && !allStale }, n.writer?.takeIf { it != main }?.substringAfterLast('/'))
}
/** v1's words on a badge. */
fun relMarkWords(mark: String, n: RelName) =
    if (mark == REL_STALE) "stale: profiled under an older model/prompt; refreshes on the next run" else "Profile written by ${n.writer}"
fun relAllStale(n: Int) = "All ${coWhole(n)} companies: profiled under an older model/prompt; refreshes on the next run."

// ── the companies to pick from ──

/** The companies the filters and the search leave. No Theme on this board (avo 16 Nov 2026). */
fun relPass(f: FilterState, query: String, now: LocalDate): (FilterRow) -> Boolean =
    f.copy(theme = null, rules = emptySet(), q = query).let { on -> { row -> passAll(row, on, now) } }

/** v1 `rebuildOptions`: a company the filters hide gives way to the first that passes. */
fun relFocal(visible: List<FilterRow>, picked: String?): String? =
    (visible.firstOrNull { it.ticker == picked } ?: visible.firstOrNull { picked in it.also } ?: visible.firstOrNull())?.ticker

/** The names for what is typed; before that the first ones the filters leave, so a short list can be read through. */
fun relPicks(rows: List<FilterRow>, visible: List<FilterRow>, pass: (FilterRow) -> Boolean, typed: String): Pair<List<FilterRow>, List<String>> =
    if (typed.isNotBlank()) findNames(rows, pass, typed)
    else visible.take(CO_PICKS) to listOfNotNull("Showing $CO_PICKS of ${coWhole(visible.size)} — type to narrow".takeIf { visible.size > CO_PICKS })

// ── a company's peers ──

class RelPeer(
    val ticker: String, val name: String?, val score: Double, val percentile: Double?, val sharedCount: Int?,
    val shared: List<String>, val move: Map<String, Double>, val beyondSpy: Double?,
)

fun relPartPath(ticker: String, shards: Int) = "api/v1/boards/$REL_BOARD/part/${graphPartKey(ticker, "peers-", shards, digits = 3)}"

/** A part's run and one company's peers, the closest first; a company that is not in it has none. */
fun parseRelPeers(body: String, ticker: String): Pair<String?, List<RelPeer>> {
    val o = json.parseToJsonElement(body) as JsonObject
    return o.str("run_id") to relPeersIn(o.obj("data"), ticker)
}

/** The peers of [ticker] in a part's `data`. */
fun relPeersIn(data: JsonObject?, ticker: String): List<RelPeer> =
    data?.obj("tickers")?.obj(ticker)?.arr("peers").orEmpty().mapNotNull { it as? JsonObject }.mapNotNull { p ->
        val move = p.obj("move")
        RelPeer(
            p.str("peer") ?: return@mapNotNull null, p.str("name"), p.num("score") ?: 0.0, p.num("percentile"), p.num("n_shared")?.toInt(), words(p, "shared").orEmpty(),
            REL_HORIZONS.mapNotNull { h -> move?.num(h)?.let { h to it } }.toMap(), p.num("beyond_spy"),
        )
    }.distinctBy { it.ticker }.sortedByDescending { it.score }

/** v1's figures of a peer; one it does not have is left out. */
fun relFigures(p: RelPeer): List<Pair<String, String>> = listOfNotNull(
    "Score" to fixed(p.score, 2), p.percentile?.let { "Percentile" to fixed(it, 1) }, p.sharedCount?.let { "Shared" to "$it" },
)

/** v1's move line. Beyond SPY stands at its end, so without a move there is none. */
fun relMoves(p: RelPeer, beyondH: Int): List<Pair<String, String>> {
    val moves = p.move.map { (h, r) -> "${h}d" to fixed(r, 2) }
    return if (moves.isEmpty()) moves else moves + listOfNotNull(p.beyondSpy?.let { "beyond SPY (${beyondH}d)" to fixed(it, 2) })
}

fun relMoreText(all: Int, shown: Int) = "Show all $all related companies (${all - shown} more)"

/** The state the web's Relatedness screen saves: `{filters, query, focal, allPeers, sort}`. The phone hands [sort] back. */
fun relViewState(filters: FilterState, query: String, focal: String?, all: Boolean, sort: JsonElement = JsonNull) = JsonObject(
    mapOf(
        "filters" to filtersToJson(filters.copy(q = query), REL_RULES),
        "query" to JsonPrimitive(query),
        "focal" to (focal?.let(::JsonPrimitive) ?: JsonNull),
        "allPeers" to JsonPrimitive(all),
        "sort" to sort,
    ),
)
