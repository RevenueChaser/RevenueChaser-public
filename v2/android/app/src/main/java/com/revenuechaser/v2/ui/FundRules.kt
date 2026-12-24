package com.revenuechaser.v2.ui

import com.revenuechaser.v2.repo.SLIDERS
import com.revenuechaser.v2.repo.SLIDER_START
import com.revenuechaser.v2.repo.cleanThresholds
import com.revenuechaser.v2.repo.slidersFrom
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlin.math.abs
import kotlin.math.roundToLong

/*
 * Fundamentals' seven threshold sliders, the live funnel over every scanned name and the rules' counts: a port of the web's
 * `screener/fundSelect.ts` (from `rulesCoverage` down). Pure. `FundRulesTest` holds it to what the web computes.
 */

const val FUND_MATRIX = "fund-matrix"
const val NO_LIVE_FUNNEL_TEXT = "Live funnel did not load: the list stays as scanned"

/** What a slider says and which rule it moves; its range and start are `ScanSettings.kt`'s. */
class RuleSlider(val id: String, val rule: String, val gate: String, val label: String, val step: Double, val unit: String, val ruleId: String, val pass: (v: Double, t: Double) -> Boolean) {
    private val range = SLIDERS.first { it.id == id }
    val min = range.min
    val max = range.max

    /** [v] on the slider's own step and inside its range. */
    fun at(v: Double): Double = (((v / step).roundToLong() * step * 1000).roundToLong() / 1000.0).coerceIn(min, max)
    fun text(t: Double): String = when (unit) {
        "pct" -> "${(t * 100).roundToLong()}%"
        "x" -> "${jsString(JsonPrimitive(t))}×"
        else -> jsString(JsonPrimitive(t)) ?: DASH
    }
}

private val atLeast = { v: Double, t: Double -> v >= t }
val RULE_SLIDERS = listOf(
    RuleSlider("ro40", "Rule of 40", "rule_of_40", "Revenue growth + FCF margin", 5.0, "pts", "ro40", atLeast),
    RuleSlider("growth", "Quality", "quality", "Growth (or ROIC)", 0.05, "pct", "growth_or_roic", atLeast),
    RuleSlider("roic", "Quality", "quality", "ROIC (or growth)", 0.01, "pct", "growth_or_roic", atLeast),
    RuleSlider("gross_margin", "Quality", "quality", "Gross margin", 0.05, "pct", "gross_margin", atLeast),
    RuleSlider("net_debt_ebitda", "Quality", "quality", "Net debt / EBITDA below", 0.5, "x", "net_debt_ebitda") { v, t -> v < t },
    RuleSlider("near_52w_high", "Momentum", "momentum", "Share of 52-week high", 0.05, "pct", "near_52w_high", atLeast),
    RuleSlider("rs_6m", "Momentum", "momentum", "6-month return vs SPY", 0.05, "pct", "rs_6m") { v, t -> v > t },
)
private val SLIDER_BY_ID = RULE_SLIDERS.associateBy { it.id }

fun movedSliders(at: Map<String, Double>, start: Map<String, Double> = SLIDER_START): List<String> = RULE_SLIDERS.map { it.id }.filter { at[it] != start[it] }

/** Values equal to the scan's are no own thresholds, so a view is not "changed" by them. */
fun fundOwn(at: Map<String, Double>, head: JsonObject?): Map<String, Double>? = at.takeIf { movedSliders(it, slidersFrom(head?.obj("thresholds"))).isNotEmpty() }

// ── a card against a slider ──

private fun gateRules(c: JsonObject, gate: String) = c.obj("gates")?.obj(gate)?.objects("rules").orEmpty()
private fun JsonObject.verdict() = (this["passed"] as? JsonPrimitive)?.booleanOrNull

/** The number the threshold applies to. A growth that the scan set aside (beyond 200%, or a tiny revenue: its label says so)
 * never decides the rule on a slider either. */
private fun valueOf(c: JsonObject, r: JsonObject, slider: String): Double? = when (slider) {
    "growth" -> c.num("rev_growth_ttm")?.takeUnless { abs(it) > 2 || "distorted, unknown" in (jsString(r["label"]) ?: "") }
    "roic" -> c.num("roic")
    else -> r.num("actual")
}

/** One card at the thresholds [at]: null when the scan left the rule unknown. Growth and ROIC are one rule: either clears it.
 * [fixed]: no number (the scan's "Net cash"), so the scan's own verdict at every threshold. */
class Cleared(val pass: Boolean, val fixed: Boolean)
fun clears(c: JsonObject, s: RuleSlider, at: Map<String, Double>): Cleared? {
    val r = gateRules(c, s.gate).firstOrNull { it.str("id") == s.ruleId } ?: return null
    val scan = r.verdict() ?: return null
    val pair = RULE_SLIDERS.filter { it.ruleId == s.ruleId }.mapNotNull { one -> valueOf(c, r, one.id)?.let { one.pass(it, at.getValue(one.id)) } }
    return if (pair.isEmpty()) Cleared(scan, true) else Cleared(pair.any { it }, false)
}

/** How many of [cards] clear a slider, of those the scan judged on its rule. */
fun covers(cards: List<JsonObject>, s: RuleSlider, at: Map<String, Double>): Triple<Int, Int, Int> {
    val judged = cards.mapNotNull { clears(it, s, at) }
    return Triple(judged.count { it.pass }, judged.size, judged.count { it.fixed })
}

// ── every scanned name ──

/** The `fund-matrix` part (`module_fundamentals/matrix.py`), in column form. A state is `v` (compare the figure with the
 * threshold), `P` or `F` (a fixed pass or fail), `n` (no input) or `a` (set aside by the scan at any threshold). */
class MatrixColumn(o: JsonObject) {
    val states = o.str("s") ?: ""
    val figures = o.arr("a").map(::numOf)
}
class FundMatrix(val runId: String?, o: JsonObject) {
    val n = o.num("n")?.toInt() ?: -1
    val tickers = o.texts("tickers")
    /** The scan's verdict of each name: `k` card, `m` Momentum only, `j` not judged, `n` passed nothing. */
    val exit = o.str("exit") ?: ""
    private val rules = o.obj("rules")?.let { r -> r.keys.mapNotNull { k -> r.obj(k)?.let { k to MatrixColumn(it) } }.toMap() }.orEmpty()
    private val columns = rules + listOf("growth" to "rev_growth_ttm", "roic" to "roic").mapNotNull { (id, key) -> o.obj(key)?.let { id to MatrixColumn(it) } }
    /** Each rule of [MATRIX_RULES]: its columns with the slider that moves each. */
    val judged = MATRIX_RULES.map { (_, ids) -> ids.map { columns[it] to SLIDER_BY_ID[it] } }
    private var scanAt: Map<String, Double>? = null
    private var scan: Funnel? = null

    /** The funnel at the scan's own thresholds, or null when it does not agree with the scan. Kept: a drag asks at every step. */
    fun scanFunnel(start: Map<String, Double>): Funnel? {
        if (scanAt != start) { scan = if (agrees(start)) funnelAt(this, start) else null; scanAt = start }
        return scan
    }

    /** Whether it is whole and gives the scan's own exits at the scan's thresholds; if not (a rule this app does not know
     * yet), its counts would not be the scan's. */
    fun agrees(start: Map<String, Double>) = rules.isNotEmpty() && tickers.size == n && exit.length == n && (0 until n).all { exitAt(rulesAt(this, it, start)) == exit[it] }
}
fun parseFundMatrix(body: ByteArray): FundMatrix? {
    val o = json.parseToJsonElement(body.decodeToString()) as JsonObject
    return o.obj("data")?.let { FundMatrix(o.str("run_id"), it) }
}

val EXITS = listOf('k' to "Cards", 'm' to "Momentum only", 'j' to "Not judged", 'n' to "Passed nothing")
/** The matrix's rules in the funnel's order, each with the columns that decide it. */
val MATRIX_RULES = listOf(
    "ro40" to listOf("ro40"), "growth_or_roic" to listOf("growth", "roic"), "gross_margin" to listOf("gross_margin"), "net_debt_ebitda" to listOf("net_debt_ebitda"),
    "near_52w_high" to listOf("near_52w_high"), "rs_6m" to listOf("rs_6m"), "above_200d" to listOf("above_200d"),
)

private fun judge(c: MatrixColumn?, s: RuleSlider?, i: Int, at: Map<String, Double>): Boolean? = when (c?.states?.getOrNull(i)) {
    'P' -> true
    'F' -> false
    'v' -> s?.let { c.figures.getOrNull(i)?.let { v -> s.pass(v, at.getValue(s.id)) } }
    else -> null
}

/** Every rule of name [i] at [at], in the order of [MATRIX_RULES]. Of two columns one yes is enough; a no needs both. */
fun rulesAt(m: FundMatrix, i: Int, at: Map<String, Double>): List<Boolean?> = m.judged.map { columns ->
    val each = columns.map { (c, s) -> judge(c, s, i, at) }
    if (true in each) true else if (null in each) null else false
}

/** Where a name leaves the scan (`pipeline.build_payload`): a card needs the Rule of 40 or all of Quality; Momentum confirms
 * and never admits alone; a name that passes nothing is "not judged" while neither has a failed rule. */
fun exitAt(rules: List<Boolean?>): Char {
    val quality = rules.subList(1, 4)
    return when {
        rules[0] == true || quality.all { it == true } -> 'k'
        rules.subList(4, 7).all { it == true } -> 'm'
        rules[0] != false || false !in quality -> 'j'
        else -> 'n'
    }
}

class RuleCount(var pass: Int = 0, var fail: Int = 0, var none: Int = 0, var aside: Int = 0)
class Funnel(val rules: Map<String, RuleCount>, val exits: Map<Char, Int>, val cards: Set<String>)
fun funnelAt(m: FundMatrix, at: Map<String, Double>): Funnel {
    val counts = MATRIX_RULES.map { RuleCount() }
    val exits = EXITS.associate { it.first to 0 }.toMutableMap()
    val cards = LinkedHashSet<String>()
    for (i in 0 until m.n) {
        val rules = rulesAt(m, i, at)
        rules.forEachIndexed { k, r ->
            when {
                r == true -> counts[k].pass++
                r == false -> counts[k].fail++
                m.judged[k].any { (c, _) -> c?.states?.getOrNull(i) == 'a' } -> counts[k].aside++
                else -> counts[k].none++
            }
        }
        val exit = exitAt(rules)
        exits[exit] = exits.getValue(exit) + 1
        if (exit == 'k') cards += m.tickers[i]
    }
    return Funnel(MATRIX_RULES.map { it.first }.zip(counts).toMap(), exits, cards)
}

/** The scan's count beside the count at the sliders, and the names that would newly be cards. */
class LiveFunnel(val matrix: FundMatrix, val scan: Funnel, start: Map<String, Double>, at: Map<String, Double>) {
    val moved = movedSliders(at, start).isNotEmpty()
    val now = if (moved) funnelAt(matrix, at) else scan
    val entering = matrix.tickers.filterIndexed { i, t -> matrix.exit[i] != 'k' && t in now.cards }
}
fun liveFunnel(matrix: FundMatrix?, head: JsonObject?, own: Map<String, Double>?): LiveFunnel? {
    val start = slidersFrom(head?.obj("thresholds"))
    return matrix?.scanFunnel(start)?.let { LiveFunnel(matrix, it, start, own ?: start) }
}

/** With the matrix the list is what the scan would keep at these thresholds; without it the list stays as scanned, because
 * any other rule would not be the scan's. */
fun fundCount(rows: List<ScreenRow>, head: JsonObject?, own: Map<String, Double>?, matrix: FundMatrix?): Tuned {
    val live = liveFunnel(matrix, head, own)
    return Tuned(rows, shows = { r -> live == null || !live.moved || r.ticker in live.now.cards }, tiles = scanTiles(head), live = live)
}
fun fundClean(saved: kotlinx.serialization.json.JsonElement?): Map<String, Double>? = if (saved is JsonObject) cleanThresholds(saved) else null

// ── the rules' own table ──

/** One name per rule id, whatever basis a card's own label names; no figures here, because a saved setting moves them. */
private val RULE_NAMES = mapOf(
    "ro40" to "Revenue growth + FCF margin", "growth_or_roic" to "Growth or ROIC", "gross_margin" to "Gross margin", "net_debt_ebitda" to "Net debt / EBITDA",
    "near_52w_high" to "Near the 52-week high", "rs_6m" to "6-month RS vs SPY", "above_200d" to "Price above the 200-day MA",
)
class Coverage(val label: String, var pass: Int = 0, var fail: Int = 0, var unknown: Int = 0)
class GateCoverage(val gate: String, var passed: Int = 0, val rules: LinkedHashMap<String, Coverage> = LinkedHashMap())

/** Per rule and per sub-rule, how many cards passed, failed or could not be judged. A sub-rule whose slider moved is judged at
 * the slider; a gate with one passes when all its rules do, and a gate with none keeps the scan's own verdict. */
fun rulesCoverage(cards: List<JsonObject>, at: Map<String, Double>, start: Map<String, Double>): List<GateCoverage> {
    val moved = movedSliders(at, start).map { SLIDER_BY_ID.getValue(it) }.associateBy { it.ruleId }
    return listOf("rule_of_40", "quality", "momentum").map { key ->
        val out = GateCoverage(RULE_LABEL.getValue(key))
        for (c in cards) {
            val gate = c.obj("gates")?.obj(key) ?: continue
            val rules = gateRules(c, key)
            val verdicts = rules.map { r ->
                val id = r.str("id") ?: ""
                val slider = moved[id]
                val v = if (slider != null) clears(c, slider, at)?.pass else r.verdict()
                val row = out.rules.getOrPut(id.ifEmpty { jsString(r["label"]) ?: "" }) { Coverage(RULE_NAMES[id] ?: jsString(r["label"]) ?: "") }
                when (v) { true -> row.pass++; false -> row.fail++; null -> row.unknown++ }
                v
            }
            val touched = rules.any { it.str("id") in moved }
            if (if (touched) verdicts.all { it == true } else gateVerdict(gate) == "PASS") out.passed++
        }
        out
    }
}
