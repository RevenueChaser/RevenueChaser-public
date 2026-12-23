package com.revenuechaser.v2.ui

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import java.time.ZoneId
import java.util.Locale

/*
 * Swing Potential's figures and texts on the phone: a port of the web's `screener/swing.ts`, every form and sentence
 * v1's (`module_swing_potential/report.py`). `SwingTest` holds both ports to the expected strings in the web's
 * `swing.sample.json`. Pure Kotlin; the drawing is `SwingParts.kt`.
 */

val METHOD_NAMES = mapOf("minervini" to "Minervini", "weinstein" to "Weinstein", "qullamaggie" to "Qullamaggie")

private fun JsonObject?.at(key: String): JsonObject? = this?.obj(key)
private fun whole(e: JsonElement?): String {
    val v = (e as? JsonPrimitive)?.takeIf { it !is JsonNull }?.let { it.doubleOrNull ?: it.contentOrNull?.toDoubleOrNull() } ?: return "0"
    return "%,d".format(Locale.US, v.toLong())
}

/** v1 `passMethods`: a ticked method must be in the row's `methods`; a row without that key is never hidden. */
fun methodState(c: JsonObject, k: String): String =
    if (c["methods"] !is JsonArray || c.arr("methods").any { jsString(it) == k }) "pass" else "fail"

/** v1's figures on the card's bar: `$` and two decimals, `N/A` for none. */
private fun dollars(v: Double?) = if (v == null) "N/A" else "$" + fixed(v, 2)
/** v1's signed change: a fraction as `+19.0%`. */
private fun signedPct(v: Double) = "${pts(v * 100)}%"
private fun sharePct(v: Double?) = if (v == null) "N/A" else fmtPct(v)
private fun rsText(v: Double?) = if (v == null) DASH else "+${Math.round(v)}"

// ── The levels ──

data class Levels(val stop: Double?, val entry: Double?, val target: Double?)

/** v1 `setRR`: the target at a reward of [r] times the risk; the scan's own while the slider has not moved. */
fun levelsAt(c: JsonObject, r: Double? = null): Levels {
    val at = Levels(c.num("stop"), c.num("entry"), c.num("target"))
    return if (r == null || at.entry == null || at.stop == null) at else at.copy(target = at.entry + r * (at.entry - at.stop))
}

/** Whether v1 draws the slider: only with an R:R, a price and a stop. */
fun hasSlider(c: JsonObject) = c.num("rr") != null && c.num("price") != null && c.num("stop") != null

/** v1's line under the bar: `(R:R 2.0 · RS +99 · ATR 4.0% · Stop 8.1%)`; [r] is a moved slider's reward. */
fun caption(c: JsonObject, r: Double? = null): String {
    val rr = r ?: c.num("rr")
    val price = c.num("price")
    val atr = c.num("atr")?.let { if (price == null || price == 0.0) null else it / price }
    val at = levelsAt(c)
    val stop = if (at.stop == null || at.entry == null || at.entry == 0.0) null else (at.entry - at.stop) / at.entry
    return "(R:R ${rr?.let { fixed(it, 1) } ?: "n/a"} · RS ${rsText(c.num("rs_rating"))} · ATR ${sharePct(atr)} · Stop ${sharePct(stop)})"
}

data class BarView(val low: Double, val high: Double, val value: Double?, val lowLabel: String, val highLabel: String)

/** The bar from the stop to the target with a mark at the entry; null where the row has no stop or no target. */
fun barOf(at: Levels): BarView? =
    if (at.stop == null || at.target == null) null else BarView(at.stop, at.target, at.entry, dollars(at.stop), dollars(at.target))

fun levelsLine(at: Levels) = "Stop ${dollars(at.stop)} · Entry ${dollars(at.entry)} · Target ${dollars(at.target)}"

/** The number a gate column sorts by: the one before the score's slash (`7/8`). */
fun passes(score: JsonElement?): Double? = jsString(score)?.trim()?.takeWhile { it.isDigit() }?.toDoubleOrNull()

/** The cells v1 writes in its own form; the rest is the shared one. */
fun swingText(col: ScreenColumn, c: JsonObject): String? = when (col.key) {
    "change_1m" -> c.num("change_1m")?.let(::signedPct) ?: ""
    "rs_rating" -> c.num("rs_rating")?.let(::rsText) ?: ""
    "sma50" -> c.num("sma50")?.let(::dollars) ?: ""
    "above_sma50" -> c.num("above_sma50")?.let(::signedPct) ?: ""
    "levels" -> levelsAt(c).let { at -> if (at.stop == null && at.target == null) "" else listOf(at.stop, at.entry, at.target).joinToString(" · ", transform = ::dollars) }
    else -> null
}

// ── The Reclaim tab (RC-public #1834 N2), in the web's words (`swing.ts`) ──

const val RECLAIMS = "reclaims"   // the payload's list, and the layout's `rowsFrom`
const val RECLAIM_NOTE =
    "Closed back above the 50-day average on the last session, after at least 10 sessions in a row below it. A name is listed " +
        "on that day only. It need not pass a method or the direction rule: the chips show where it stands. Filters do not apply here."
const val NO_RECLAIM_TEXT = "No stock closed back above its 50-day average on the last session after 10 or more sessions below it."

// ── The detail sheet ──

/** v1 `fmtVal`: a rule's actual value by its unit. */
private fun ruleValue(unit: String?, e: JsonElement?): String {
    val p = (e as? JsonPrimitive)?.takeIf { it !is JsonNull } ?: return "N/A"
    val n = p.doubleOrNull ?: return jsString(p) ?: "N/A"
    return when (unit) {
        "price" -> "$" + fixed(n, 2)
        "pct" -> fmtPct(n)
        "pct_high" -> "${fmtPct(n)} of high"
        "ratio" -> "${fixed(n, 2)}×"
        "rating" -> fixed(n, 1)
        "diff_price" -> (if (n >= 0) "+" else "") + "$" + fixed(n, 2)
        "diff_pct" -> signedPct(n)
        else -> jsString(p) ?: ""
    }
}

data class SwingRail(
    val sector: String?, val gates: List<GateView>, val direction: String, val directionState: String, val tags: List<String>,
    /** The chip and why it is there; the web has the why as its tooltip. */
    val flags: List<Pair<String, String>>, val holders: Pair<String, String>?,
)

val SWING_SECTIONS = listOf("Sector", "Levels", "Methods", "Direction", "Themes and indexes", "Flags")

/** The sheet's texts. [rules] is the row's entry in its rule part, null until that is in: then no rule line shows. */
fun swingRail(c: JsonObject, rules: JsonObject?, head: JsonObject?): SwingRail {
    val spec = head.at("gate_spec")
    val gates = METHOD_NAMES.mapNotNull { (k, name) ->
        val g = c.obj("gates")?.obj(k) ?: return@mapNotNull null
        GateView(
            name = spec.at("gates")?.str(k) ?: name,
            verdict = if (g.truthy("passed")) "PASS" else "FAIL",
            head = jsString(g["score"]) ?: "",
            rules = rules?.arr(k).orEmpty().mapNotNull { it as? JsonObject }.map { r ->
                val id = r.str("id") ?: ""
                val meta = spec.at("rules")?.obj(id)
                val said = { key: String -> meta?.str(key) ?: r.str(key) }
                "${ruleMark(r["passed"] as? JsonPrimitive)} ${said("label") ?: id} · ${said("threshold") ?: ""} · ${ruleValue(said("unit"), r["actual"])}"
            },
        )
    }
    val way = (c["direction_ok"] as? JsonPrimitive)?.booleanOrNull ?: (c.obj("gates")?.obj("direction")?.get("passed") as? JsonPrimitive)?.booleanOrNull
    val own = c.obj("own13f")
    return SwingRail(
        sector = c.str("sector")?.let { s -> listOfNotNull(s, c.str("industry")).joinToString(" · ") },
        gates = gates,
        direction = when (way) { true -> "Direction ✓"; false -> "Direction ✗"; null -> "Direction ?" },
        directionState = when (way) { true -> "pass"; false -> "fail"; null -> "unknown" },
        tags = c.arr("themes").mapNotNull { jsString(it) }.take(3) + c.arr("index").mapNotNull { jsString(it) },
        flags = listOfNotNull(
            if (c.truthy("ohlc_stale")) "Old price" to "No bar of the latest session: price and levels are from an older day" else null,
            c["price_flag"]?.takeIf { c.truthy("price_flag") }?.let { jsString(it) }?.let { "Check price" to (head.at("price_flags")?.str(it) ?: it) },
        ),
        holders = own?.let {
            "13F · ${jsString(it["holders"])} holders · ${jsString(it["value"])}" to
                "13F, quarter ending ${jsString(it["period"])}; no % for an ETF, its units change daily"
        },
    )
}

// ── The SCAN panel, the problems and the fold ──

/** v1's five tiles, in v1's order; a missing count is "—" and keeps its place. */
fun swingTiles(head: JsonObject?): List<Tile> {
    fun n(v: Double?) = v?.let { "%,d".format(Locale.US, it.toLong()) } ?: DASH
    val passing = head.at("passing")
    val scanned = head.at("summary")?.num("filtered_universe")
    val total = head?.num("universe_total")
    return listOf(
        // An old or no-data payload has no scanned count: the stored universe stands in, as v1.
        if (scanned != null && total != null && total != 0.0) Tile("Scanned Universe", n(scanned), "of ${n(total)} stored · US-listed")
        else Tile("Scanned Universe", n(total), "US-listed · all caps"),
        Tile("Minervini", n(passing?.num("minervini")), "7 price rules · RS ranks"),
        Tile("Weinstein", n(passing?.num("weinstein")), "5/5 stage 2"),
        Tile("Qullamaggie", n(passing?.num("qullamaggie")), "6/7 breakout"),
        // v1 prints the stored figure as it is: `81.51`, and `82.0` for a whole one.
        Tile("Avg Quality", head?.num("avg_quality")?.toString() ?: DASH, "40/30/30 quality"),
    )
}

/** The amber lines in v1's order: provider health, the stale price cache, SPY without a bar. */
fun swingProblems(head: JsonObject?): List<String> {
    if (head == null) return emptyList()
    val s = head.obj("summary") ?: JsonObject(emptyMap())
    val stale = s.num("stale_ohlc")?.toLong() ?: 0L
    val bits = listOfNotNull(if (stale != 0L) "${whole(s["stale_ohlc"])} tickers" else null, if (s.truthy("spy_stale")) "SPY" else null)
    return listOfNotNull(
        head.obj("provider_health")?.let(::providerHealth),
        if (bits.isEmpty()) null else "Stale price cache (refetch failed, last cached bars used): ${bits.joinToString(" + ")}.",
        if (!s.truthy("spy_missing")) null
        else "SPY has no bar of the latest session: the RS rating and Weinstein's relative-strength rule are unknown, so no name passes Weinstein on this Fetch.",
    )
}

/** v1 `_summary_html` without its warnings (they are [swingProblems]). */
private fun swingSummary(head: JsonObject?): String {
    val own = head.at("summary")?.takeIf { it.isNotEmpty() }
    val r = headRegime(head)
    val price = own?.num("spy_price")
    val average = own?.num("spy_sma200")
    val spy = if (price != null && average != null) " (SPY ${fixed(price, 0, true)} ${if (price > average) ">" else "<"} 200DMA ${fixed(average, 0, true)})" else ""
    val passing = if (own != null) own.obj("passing") else head.at("passing")
    return "Regime ${r.label}$spy — ${r.momentum}. ${whole(if (own != null) own["filtered_universe"] else head?.get("universe_total"))} stocks in the filtered universe; " +
        "${whole(passing?.get("minervini"))} pass the Minervini gate. Layer 1: three momentum traders (Minervini Trend / " +
        "Weinstein Stage 2 / Qullamaggie breakout) filter. Layer 2: survivors ranked by the 40/30/30 quality." +
        (own?.get("top_n")?.let { " Strongest ${whole(it)} LONG." } ?: "") +
        (own?.num("spy_3m_return")?.let { " SPY 3mo ${signedPct(it)}." } ?: "")
}

const val SWING_SUB_LINE = "Minervini · Weinstein · Qullamaggie — swing momentum setups (LONG). A 1–3 month horizon; momentum is not a probability."
/** v1's help text, less its clause on options flow, which the board never read. */
const val SWING_HELP_TEXT =
    "A long-side momentum scan of US-listed stocks through three swing-trading setups: Minervini (the 8-point trend " +
        "template), Weinstein (stage 2 advance) and Qullamaggie (breakout). The tiles count the names passing each one. " +
        "Names come from the identity spine and prices from the prices store. Fetch runs the scan and stores the scores. " +
        "Refresh shows the last Fetch's stored result with no network call and no re-scoring."

/** The fold's paragraphs in the web's order; the methodology table is one line a row on the phone. */
fun swingAbout(head: JsonObject?): List<String> =
    listOfNotNull(SWING_SUB_LINE, provenance(head), swingSummary(head), head?.str("scan_line")) + funnelRows(head).map(::funnelLine) +
        head?.arr("methodology").orEmpty().mapNotNull { it as? JsonObject }.map { m ->
            "${m.str("screener") ?: ""}: ${m.str("criteria") ?: ""} · ${m.str("scoring") ?: ""}"
        } + listOf(SWING_HELP_TEXT, DISCLAIMER)

/** Why the Methods filter is off, or null (v1 `current_version`: the 40/30/30 scoring came with version 4). */
fun swingOutdated(head: JsonObject?): String? {
    if (head == null || (jsString(head["selection_version"])?.toIntOrNull() ?: 0) >= 4) return null
    return "Scored before v4 (40/30/30 quality and the direction rule). Run a Fetch to rescore."
}

const val SWING_NO_MATCH_TEXT =
    "No name met the screeners' thresholds in this scan. That means no setup passed the rules, not that the market had no activity."
const val SWING_NO_FILTER_MATCH_TEXT = "No setups match the current filters."

fun swingFooter(shown: Int, total: Int, asof: String?, nowMs: Long, runId: String, zone: ZoneId = ZoneId.systemDefault(), from: String? = null): String =
    "$shown of $total ${if (from == RECLAIMS) "names" else "setups"} · identity spine (names) · daily bars and market caps (prices store) · 1D: previous close to last close · " +
        "1W: five trading days · 1M: 21 trading days · ${whenText(asof, nowMs, zone)} · build ${runId.take(8)}"
