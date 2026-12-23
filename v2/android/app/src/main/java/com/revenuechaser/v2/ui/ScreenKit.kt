package com.revenuechaser.v2.ui

import androidx.compose.runtime.Composable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull

/*
 * What one board brings to the phone's shared screener (Swing plan step 8), as the web's `screener/kit.ts`: the shared
 * files (`Screener.kt`, `Filters.kt`, `ScreenerParts.kt`, `BoardScreen.kt`) know this type and [SCREEN_KITS] only.
 * Where a shared function takes a kit, Fundamentals' is the default: it was here first and its tests call it so.
 */

/** The first filter of the bar: Fundamentals' Rules, Swing's Methods; [ticked] is what it opens with. */
class RuleChips(val label: String, val chips: Map<String, String>, val ticked: Set<String> = emptySet()) {
    /** The filters a board opens with, and what "Clear" goes back to. */
    fun start() = FilterState(rules = ticked)
}

/** A second list beside the board's main one, shown whole (the filters are the main list's): its rule and its empty text. */
class SideList(val note: String, val empty: String)

class ScreenKit(
    val name: String,
    /** v1's job route behind REFRESH; pressed with `no_fetch=1` only. */
    val job: String,
    val rules: RuleChips,
    /** `pass`, `fail` or `unknown` of one row for one chip of [rules]. */
    val ruleState: (JsonObject, String) -> String,
    /** The payload keys of the price's 1D and 1W moves, as fractions. */
    val moves: Pair<String, String> = "d1" to "w1",
    /** The sheet colours those two by their sign. */
    val tonedMoves: Boolean = false,
    /** A column's muted second line, by column key. */
    val detail: Map<String, String> = emptyMap(),
    /** `flag to column`: a row with the flag marks that column's figure (W17). */
    val marks: List<Pair<String, String>> = emptyList(),
    /** The columns drawn as gate chips on the card, by gate (W10), and each chip's tone. */
    val gateColumns: Map<String, String>,
    val gateState: (JsonObject, String) -> String,
    /** The card's second line (P3); null reads it from the layout's order and kinds. */
    val face: List<String>? = null,
    /** The board's own text of a cell; null leaves it to the shared forms, "" is a missing value. */
    val text: (ScreenColumn, JsonObject) -> String? = { _, _ -> null },
    /** What a column that is not a payload key sorts by. */
    val sortValue: (JsonObject, String) -> Any? = { _, _ -> null },
    val noMatch: String,
    val noFilterMatch: String,
    /** The notice over a payload scored before the board's rule filter existed; its filter is then off (v1). */
    val outdated: (JsonObject?) -> String?,
    val tiles: (JsonObject?) -> List<Tile>,
    val problems: (JsonObject?) -> List<String>,
    val about: (JsonObject?) -> List<String>,
    /** The board's other lists, by the layout's `rowsFrom`. */
    val sideLists: Map<String, SideList> = emptyMap(),
    /** `from` is the open tab's `rowsFrom`. */
    val footer: (from: String?, shown: Int, total: Int, head: JsonObject?, asof: String?, nowMs: Long, runId: String) -> String,
    /** The part a row's own detail stands in (Swing); null where the layout names one part for every row. */
    val detailPart: ((JsonObject) -> String?)? = null,
    /** The sheet's sections under the row's figures: the row, its entry in the detail part, the head, the clock. */
    val sections: @Composable (ScreenRow, JsonObject?, JsonObject?, Long) -> Unit,
)

val FUND_RULES = RuleChips("Rules", RULE_LABEL)

val FUND_KIT = ScreenKit(
    name = "Fundamentals",
    job = "module_fundamentals",
    rules = FUND_RULES,
    ruleState = ::ruleState,
    detail = mapOf("period" to "_age", "market_cap" to "_adr", "status" to "_reasons"),
    // W17: DISTORTED marks Growth, OLD YEAR marks Period, where the number is.
    marks = listOf("distorted" to "rev_growth_ttm", "old_period" to "period"),
    // W10 (`v2_layout.py`: "Ro40, Q and M are the gate chips").
    gateColumns = mapOf("ro40" to "rule_of_40", "quality_score" to "quality", "momentum_score" to "momentum"),
    gateState = ::ruleState,
    noMatch = NO_MATCH_TEXT,
    noFilterMatch = NO_FILTER_MATCH_TEXT,
    outdated = { head -> PRE_V6_TEXT.takeIf { preV6(head) } },
    tiles = ::scanTiles,
    problems = ::problems,
    about = ::aboutLines,
    sideLists = mapOf("turnaround" to SideList(TURN_NOTE, NO_TURN_TEXT)),
    footer = { _, shown, total, head, asof, nowMs, runId -> fundFooter(shown, total, head, asof, nowMs, runId) },
    sections = { row, detail, _, nowMs -> FundSections(row, detail, nowMs) },
)

val SWING_KIT = ScreenKit(
    name = "Swing Potential",
    job = "swing",
    rules = RuleChips("Methods", METHOD_NAMES, ticked = setOf("minervini")),
    ruleState = ::methodState,
    moves = "change_pct" to "change_1w",
    tonedMoves = true,
    marks = listOf("ohlc_stale" to "price", "price_flag" to "price"),
    gateColumns = METHOD_NAMES.keys.associateWith { it },
    gateState = { c, k -> c.obj("gates")?.obj(k)?.let { if (it.truthy("passed")) "pass" else "fail" } ?: "unknown" },
    face = listOf("quality", "above_sma50", "price", "market_cap"),   // a list without one of them leaves it out
    text = ::swingText,
    sortValue = { c, key -> if (key in METHOD_NAMES) passes(c.obj("gates")?.obj(key)?.get("score")) else null },
    noMatch = SWING_NO_MATCH_TEXT,
    noFilterMatch = SWING_NO_FILTER_MATCH_TEXT,
    outdated = ::swingOutdated,
    tiles = ::swingTiles,
    problems = ::swingProblems,
    about = ::swingAbout,
    sideLists = mapOf(RECLAIMS to SideList(RECLAIM_NOTE, NO_RECLAIM_TEXT)),
    footer = { from, shown, total, _, asof, nowMs, runId -> swingFooter(shown, total, asof, nowMs, runId, from = from) },
    detailPart = { it.str("gates_part") },
    sections = { row, detail, head, _ -> SwingSections(row, detail, head) },
)

/** The boards the phone's screener draws, by board key; the bottom bar's group has the same ones native (`Nav.kt`). */
val SCREEN_KITS: Map<String, ScreenKit> = mapOf("module_fundamentals" to FUND_KIT, "module_swing_potential" to SWING_KIT)

/** A detail part with the run it belongs to; a part of another run is never shown under this run's scores. */
class DetailPart(val runId: String?, val data: JsonObject) {
    fun of(run: String?): JsonObject? = data.takeIf { runId == null || runId == run }
}

fun parseDetail(body: ByteArray): DetailPart? = runCatching {
    val o = json.parseToJsonElement(body.decodeToString()) as JsonObject
    o.obj("data")?.let { DetailPart(o.str("run_id"), it) }
}.getOrNull()

/** A saved view's rule ticks: a chip the view does not name keeps the board's own start (`filters.ts` `filtersFrom`). */
internal fun RuleChips.read(saved: JsonElement?): Set<String> {
    val o = saved as? JsonObject ?: return ticked
    return chips.keys.filter { k ->
        val p = o[k] as? JsonPrimitive
        (if (p == null || p is JsonNull || p.isString) null else p.booleanOrNull) ?: (k in ticked)
    }.toSet()
}
