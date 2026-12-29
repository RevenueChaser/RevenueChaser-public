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

/** A board's rows after its recount, which of them its own tabs let through, and the SCAN tiles over them. */
class Tuned(
    val rows: List<ScreenRow>, val shows: (ScreenRow) -> Boolean, val tiles: List<Tile>,
    /** Fundamentals: where every scanned name leaves the scan, once its part is here. */
    val live: LiveFunnel? = null,
)

/** What the controls above the list draw from. */
class TuningAt(
    val head: JsonObject?, val own: Map<String, Double>?, val rows: List<ScreenRow>, val shown: Int, val tuned: Tuned,
    /** The scanned names' part was asked for and its answer is in, or failed. */
    val matrixAnswered: Boolean, val onWantMatrix: () -> Unit, val onChange: (Map<String, Double>?) -> Unit,
)

/** What a reader may set on the list itself (Asymmetric Growth's thresholds, tier and points; Fundamentals' thresholds): kept as numbers by id in
 * [ScreenerUiState.thresholds], only what differs from the board's start, so a saved view carries it. */
class Tuning(
    /** A saved view's numbers, kept only for what the board has. */
    val clean: (JsonElement?) -> Map<String, Double>?,
    val count: (rows: List<ScreenRow>, head: JsonObject?, own: Map<String, Double>?, matrix: FundMatrix?) -> Tuned,
    /** The controls above the list. */
    val controls: @Composable (TuningAt) -> Unit,
)

class ScreenKit(
    val name: String,
    /** The envelope's `data` as lists of rows, for a board that writes them packed; null reads it as it is. */
    val unpack: ((JsonObject) -> JsonObject)? = null,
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
    /** A column's full name in the card's figures, the sheet and the sort list, where the layout's own label is a letter or a code. */
    val names: Map<String, String> = emptyMap(),
    /** The columns drawn as gate chips on the card, by gate (W10), and each chip's tone. */
    val gateColumns: Map<String, String>,
    /** `pass`, `fail`, `unknown`, or `off` for a chip that says nothing bad. */
    val gateState: (JsonObject, String) -> String,
    /** false where a chip's own word says enough (Lifecycle's `Aligned`), so the column's name does not stand before it. */
    val gateNames: Boolean = true,
    /** The card's second line (P3); null reads it from the layout's order and kinds. */
    val face: List<String>? = null,
    /** Each face figure's share of that line; null for equal ones. */
    val faceShares: List<Float>? = null,
    /** The board's own text of a cell; null leaves it to the shared forms, "" is a missing value. */
    val text: (ScreenColumn, JsonObject) -> String? = { _, _ -> null },
    /** What a column that is not a payload key sorts by. */
    val sortValue: (JsonObject, String) -> Any? = { _, _ -> null },
    val noMatch: String,
    val noFilterMatch: String,
    /** The notice over a payload scored before the board's rule filter existed; its filter is then off (v1). */
    val outdated: (JsonObject?) -> String?,
    val noData: (JsonObject?) -> String? = ::noDataText,
    val tiles: (JsonObject?) -> List<Tile>,
    /** Whether the SCAN panel has the market regime. */
    val regime: Boolean = true,
    /** The board's own recount and tabs over the list; its tiles then stand in for [tiles]. */
    val tuning: Tuning? = null,
    val problems: (JsonObject?) -> List<String>,
    val about: (JsonObject?) -> List<String>,
    /** An amber line that stands over every tab, or null. */
    val warning: (JsonObject?) -> String? = { null },
    /** The tabs are parts of the first tab's list, so the filters are every tab's; false, only the first one's. */
    val filterEveryTab: Boolean = false,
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
    // W17: DISTORTED marks Growth, OLD YEAR marks Period, where the number is; a long-term score with a part missing (#61).
    marks = listOf("distorted" to "rev_growth_ttm", "old_period" to "period", "lt_partial" to "score"),
    names = mapOf(
        "ro40" to "Rule of 40", "quality_score" to "Quality", "momentum_score" to "Momentum",
        "fcf_turn" to "FCF turns positive", "ro40_up10" to "Rule of 40 +10", "ro40_change" to "Rule of 40 change", "ebit_margin_fy0" to "EBIT margin", "fy0" to "Fiscal year",
    ),
    // W10 (`v2_layout.py`: "Ro40, Q and M are the gate chips").
    gateColumns = mapOf("ro40" to "rule_of_40", "quality_score" to "quality", "momentum_score" to "momentum"),
    gateState = ::ruleState,
    noMatch = NO_MATCH_TEXT,
    noFilterMatch = NO_FILTER_MATCH_TEXT,
    outdated = { head -> PRE_V6_TEXT.takeIf { preV6(head) } },
    tiles = ::scanTiles,
    tuning = Tuning(::fundClean, ::fundCount) { FundControls(it) },
    problems = ::problems,
    about = ::aboutLines,
    sideLists = mapOf("turnaround" to SideList(TURN_NOTE, NO_TURN_TEXT), "long_term" to SideList(LT_NOTE, NO_LT_TEXT)),
    footer = { from, shown, total, head, asof, nowMs, runId -> if (from == "long_term") longTermFooter(shown, head, runId) else fundFooter(shown, total, head, asof, nowMs, runId) },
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
    names = METHOD_NAMES,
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

val AG_KIT = ScreenKit(
    name = "Asymmetric Growth",
    unpack = ::unpackAg,
    job = "module_asymmetric_growth",
    rules = RuleChips("Rules", emptyMap()),
    ruleState = { _, _ -> "unknown" },
    names = mapOf("total_points" to "Points", "growth" to "Growth", "survival" to "Survival", "momentum" to "Momentum"),
    gateColumns = SIGNAL_KEYS.associateWith { it },
    gateState = ::signalState,
    face = listOf("total_points", "tier", "price", "market_cap"),
    faceShares = listOf(0.62f, 1f, 1f, 1.2f),
    text = ::agText,
    noMatch = AG_NO_MATCH_TEXT,
    noFilterMatch = AG_NO_FILTER_MATCH_TEXT,
    outdated = { head -> head?.takeIf { it.truthy("old_rows") }?.str("old_rows_text") },
    noData = { head -> head?.str("no_data_message") },
    tiles = { head -> agTiles(head, emptyList(), emptyList()) },
    regime = false,
    tuning = Tuning(::agClean, { rows, head, own, _ -> agCount(rows, head, own) }) { if (it.rows.isNotEmpty()) AgControls(it.head, it.own, it.shown, it.rows.size, it.onChange) },
    problems = ::agProblems,
    about = ::agAbout,
    footer = { _, shown, total, _, asof, nowMs, runId -> agFooter(shown, total, asof, nowMs, runId) },
    detailPart = { it.str("detail_part") },
    sections = { row, detail, head, _ -> AgSections(row, detail, head) },
)

val LIFECYCLE_KIT = ScreenKit(
    name = "Lifecycle",
    unpack = ::unpackLifecycle,
    job = "module_lifecycle",
    rules = LIFECYCLE_RULES,
    ruleState = ::lifecycleRule,
    moves = "change_1d" to "change_1w",
    tonedMoves = true,
    gateColumns = mapOf("column" to "column", "stage" to "stage"),
    gateState = ::lifecycleTone,
    gateNames = false,
    face = listOf("price", "fall_now", "x_trough"),
    text = ::lifecycleText,
    sortValue = ::lifecycleSort,
    noMatch = LIFECYCLE_NO_MATCH_TEXT,
    noFilterMatch = LIFECYCLE_NO_FILTER_MATCH_TEXT,
    outdated = { null },
    noData = { head -> head?.takeIf { it.truthy("no_data") }?.let { it.str("no_data_message") ?: "No data." } },
    tiles = ::lifecycleTiles,
    regime = false,
    problems = ::lifecycleProblems,
    about = ::lifecycleAbout,
    warning = ::lifecycleWarning,
    filterEveryTab = true,
    footer = { _, shown, total, _, asof, nowMs, runId -> lifecycleFooter(shown, total, asof, nowMs, runId) },
    sections = { row, _, _, nowMs -> LifecycleSections(row, nowMs) },
)

/** The boards the phone's screener draws, by board key; the Screeners group has the same ones native (`Nav.kt`). */
val SCREEN_KITS: Map<String, ScreenKit> = mapOf(
    "module_fundamentals" to FUND_KIT, "module_swing_potential" to SWING_KIT, "module_asymmetric_growth" to AG_KIT,
    "module_lifecycle" to LIFECYCLE_KIT,
)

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
