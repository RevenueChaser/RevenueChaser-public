package com.revenuechaser.v2.ui

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import java.time.OffsetDateTime
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.Locale

/*
 * Fundamentals' texts outside the rows on the phone (plan W2-W4, W18): a port of the web's `screener/fund.ts`, same
 * sentences in the same order, every one v1's (`module_fundamentals/report.py`, `core/reporting_common.py`). The input
 * is the `fund-head` part. Pure Kotlin, pinned by `FundTextTest`.
 */

private val EMPTY = JsonObject(emptyMap())
private fun JsonObject?.o(key: String): JsonObject = this?.obj(key) ?: EMPTY
private fun present(e: JsonElement?) = e != null && e !is JsonNull

/** JS `Math.trunc` of a finite number, else 0 (`fund.ts` `int`). */
private fun JsonObject.int(key: String): Long = num(key)?.toLong() ?: 0L

/** v1 `_fmt_int`: `0` for none, grouped thousands otherwise. */
private fun fmtInt(e: JsonElement?): String {
    val v = (e as? JsonPrimitive)?.takeIf { it !is JsonNull }?.let { it.doubleOrNull ?: it.content.toDoubleOrNull() } ?: return "0"
    return "%,d".format(Locale.US, v.toLong())
}
private fun fmtInt(v: Long) = "%,d".format(Locale.US, v)

// ── States (W18): v1's sentences ──
const val NO_FILTER_MATCH_TEXT = "No names match the current filters."
const val PRE_V6_TEXT = "Scored before v6 (data-health gates and the rule toggles). Run a Fetch to rescore."
// `fund-head.scorer_version` is the version the scorer runs now; an answer without it does not say that a scan is old.
fun preV6(head: JsonObject?) = jsString(head?.get("scorer_version"))?.let { it != jsString(head?.get("selection_version")) } ?: false

/** v1's no-data text (message, then the hint), or null when the run has data. */
fun noDataText(head: JsonObject?): String? {
    if (head == null || !head.truthy("no_data")) return null
    val reason = head.str("no_data_reason") ?: ""
    val hint = if (reason in setOf("no_universe_stored", "universe_loading", "no_scan_stored")) ""
    else "Run Fetch again once the price source is reachable; the demo fixture is not shown for real runs."
    return (head.str("no_data_message") ?: "No data.") + if (hint.isNotEmpty()) " $hint" else ""
}

// ── SCAN panel (W2) ──
data class Regime(val label: String, val momentum: String, val tone: String)

/** v1 `regime_parts`: `None` is unknown, never RISK-ON. */
fun regime(r: String?): Regime = when (r) {
    "RISK-ON" -> Regime("RISK-ON", "momentum in its favor", "pos")
    "RISK-OFF" -> Regime("RISK-OFF", "momentum against it", "neg")
    else -> Regime(DASH, "momentum unknown (no SPY trend)", "neutral")
}

fun headRegime(head: JsonObject?) = regime(head?.str("regime") ?: head.o("summary").str("regime"))

data class Tile(val label: String, val value: String, val comparison: String)

/** v1's two banner tiles, in v1's order; a missing value is "—" and keeps its place. */
fun scanTiles(head: JsonObject?): List<Tile> {
    fun n(k: String) = head?.let { h -> h.num(k)?.let { jsString(h[k]) } } ?: DASH
    return listOf(Tile("Universe", n("universe_total"), "US-listed · all caps"), Tile("Distorted", n("distorted_count"), "manual review"))
}

// ── Problems first (W3) ──
const val ALL_GOOD_TEXT = "No data problem on this scan."
private val PROVIDER_NAMES = mapOf("unusual_whales" to "Unusual Whales", "yfinance" to "Yahoo Finance", "ibkr" to "Interactive Brokers")
// shortcut: mirrors config.CORPORATE_EVENT_CHECK_MAX_AGE_DAYS and pipeline.NON_USD_DROP, as `fund.ts`.
private const val EVENT_CHECK_DAYS = 7
private const val NON_USD_DROP = "non_usd_currency"

/** The first failed call and its own words; null where the run kept none. */
internal fun healthError(h: JsonObject): String? {
    val first = (h.arr("failures").firstOrNull() as? JsonObject)?.takeIf { it.isNotEmpty() } ?: return null
    val why = (if (first.truthy("status")) jsString(first["status"]) else null) ?: (if (first.truthy("error")) jsString(first["error"]) else null) ?: "error"
    return "${jsString(first["endpoint"]) ?: ""}: $why"
}

/** v1 `provider_health_html` as text; null on a clean run. [then] is what helps, on a board without a Fetch; without [example] the
 * failed call's words are left to [healthError]. */
internal fun providerHealth(h: JsonObject, then: String = "run Fetch again later", example: Boolean = true): String? {
    val failed = h.int("failed")
    val auth = if (h.truthy("auth_error")) h.o("auth_error") else null
    if (failed <= 0 && auth == null) return null
    val provider = h.str("provider") ?: "unusual_whales"
    val name = PROVIDER_NAMES[provider] ?: provider
    val parts = mutableListOf<String>()
    if (auth != null) {
        val status = jsString(auth["status"]) ?: "?"
        parts += if (provider == "unusual_whales") "Unusual Whales rejected the API key (HTTP $status) — check UNUSUAL_WHALES_API_KEY in .env."
        else "$name rejected the request (HTTP $status)."
    }
    if (failed > 0) {
        var line = "$failed of ${h.int("calls").takeIf { it != 0L } ?: failed} $name calls failed"
        if (example) healthError(h)?.let { line += " (e.g. $it)" }
        parts += "$line."
    }
    return "Data incomplete. ${parts.joinToString(" ")} This board may be missing rows — $then."
}

/** The amber lines, in v1's order: provider health, prices behind, SPY behind, IFRS, SPY missing, event blind spots,
 * non-USD. An empty list means the "all good" line. */
fun problems(head: JsonObject?): List<String> {
    if (head == null) return emptyList()
    val s = head.o("summary")
    val dq = head.o("data_quality")
    val out = mutableListOf<String>()
    providerHealth(head.o("provider_health"))?.let { out += it }
    val stale = s.int("stale_ohlc")
    if (stale != 0L) out += "Prices store behind (no bar of the latest session; last stored bars used): ${fmtInt(stale)} tickers."
    if (s.truthy("spy_behind"))
        out += "Prices behind: the 6-month RS is scored as of SPY's ${jsString(s["spy_behind"])} session (the store has no bar of the latest one)."
    if (s.truthy("ifrs_quality_unjudged"))
        out += "Quality not judged for ${fmtInt(s["ifrs_quality_unjudged"])} IFRS filers (a Quality input, usually debt, is not read)."
    if (s.truthy("spy_missing"))
        out += "SPY has no bar of the latest session: the 6-month RS rule is unknown, so no name passes Momentum on this Fetch."
    val filings = dq.int("no_submissions")
    val cik = dq.int("no_cik")
    val staleSub = dq.int("stale_submissions")
    if (filings != 0L || cik != 0L || staleSub != 0L) {
        val shown = if (s.truthy("top_n")) " of the ${fmtInt(s["top_n"])} shown" else ""
        val parts = listOfNotNull(
            if (filings != 0L) "${fmtInt(filings)} with no filings on record" else null,
            if (cik != 0L) "${fmtInt(cik)} with no CIK" else null,
            if (staleSub != 0L) "${fmtInt(staleSub)} with an 8-K list not checked in the last $EVENT_CHECK_DAYS days" else null,
        )
        out += "No corporate-event check$shown: ${parts.joinToString(" · ")} (a card without an amber event line is not proven event-free for these)."
    }
    val nonUsd = dq.o("dropped").int(NON_USD_DROP)
    val units = dq.arr("non_usd_units").mapNotNull { jsString(it) }.joinToString(", ")
    if (nonUsd != 0L)
        out += "${fmtInt(nonUsd)} ${if (nonUsd == 1L) "name reports" else "names report"} in a currency other than USD and could not be scored" +
            "${if (units.isNotEmpty()) " ($units)" else ""}."
    else if (dq.int("non_usd_measured") == 0L)
        out += "Reporting currency not measured yet: no re-extraction has run since the measure landed, so no filer's currency has been read (#52)."
    return out
}

// ── The "About these figures" fold (W4) ──
const val ABOUT_TITLE = "About these figures"
const val SUB_LINE = "Rule of 40 · Quality · Momentum — quality-growth scan"
const val PRICE_LINE = "Price: the prices layer (daily bars) · No SA confirmation"
const val DISCLAIMER = "For information only, not financial advice."

private val HEALTH_DROPS = listOf(
    "sector_excluded" to "Financial Services / Real Estate",
    "edgar_fetch_failed" to "EDGAR read failed",
    "stale_annual" to "stale annual report",
    "annual_not_in_sec_data" to "annual report filed, figures not in SEC data",
    "ro40_barrier" to "Rule of 40 above 150",
)

/** The summary's remaining prose (regime, universe, layers, eliminated, DISTORTED). */
fun summaryProse(head: JsonObject?): String {
    val h = head ?: EMPTY
    val s = h.obj("summary")?.takeIf { it.isNotEmpty() } ?: JsonObject(
        mapOf("regime" to h["regime"], "filtered_universe" to h["universe_total"], "passing" to h["passing"], "distorted_count" to h["distorted_count"])
            .filterValues { it != null }.mapValues { it.value!! },
    )
    val r = regime(s.str("regime"))
    val price = s.num("spy_price")
    val sma = s.num("spy_sma200")
    val spy = if (price != null && sma != null) " (SPY ${fixed(price, 0, true)} ${if (price > sma) ">" else "<"} 200DMA ${fixed(sma, 0, true)})" else ""
    val m3 = s.num("spy_3m_return")?.let { " SPY 3mo ${if (it >= 0) "+" else ""}${fixed(it * 100, 1)}%." } ?: ""
    val elim = mutableListOf<String>()
    if (present(s["out_of_universe"])) elim += "out-of-universe ${fmtInt(s["out_of_universe"])}"
    if (present(s["data_short"])) elim += "no or stale bars ${fmtInt(s["data_short"])}"
    if (s.truthy("no_edgar")) elim += "no EDGAR ${fmtInt(s["no_edgar"])}"
    val drops = s.o("health_drops")
    for ((k, text) in HEALTH_DROPS) if (drops.truthy(k)) elim += "$text ${fmtInt(drops[k])}"
    if (s.truthy("momentum_only")) elim += "Momentum only (no Rule of 40 or Quality pass) ${fmtInt(s["momentum_only"])}"
    if (present(s["hygiene"])) elim += "liquidity filter (price, dollar volume) ${fmtInt(s["hygiene"])}"
    return "Regime ${r.label}$spy — ${r.momentum}. ${fmtInt(s["filtered_universe"])} stocks in the filtered universe; " +
        "${fmtInt(s.o("passing")["rule_of_40"])} pass the Rule of 40. Layer 1: three quality-growth methods (Rule of 40 / Quality / " +
        "Momentum) filter. Layer 2: survivors ranked by rules passed, then Rule of 40; DISTORTED last at an equal count. " +
        "Strongest ${fmtInt(s["top_n"])} names.$m3${if (elim.isNotEmpty()) " Eliminated: ${elim.joinToString(" · ")}." else ""}" +
        if (s.truthy("distorted_count")) " [DISTORTED] ${fmtInt(s["distorted_count"])}." else ""
}

/** v1 `_geo_summary_html` as text; null when no card has a country block. */
fun countrySummary(head: JsonObject?): String? {
    val g = head.o("country_summary")
    if (!g.truthy("companies")) return null
    val nc = listOf("no_compustat" to "with no Compustat row", "region" to "regions", "state" to "US states", "no_peer" to "filer's own labels")
        .filter { g.truthy(it.first) }.map { "${fmtInt(g[it.first])} ${it.second}" }
    return "Revenue by country: ${fmtInt(g["companies"])} companies, ${fmtInt(g["areas"])} areas; ${fmtInt(g["agree"])} of " +
        "${fmtInt(g["compared"])} countries within 2% of Compustat" +
        (if (g.truthy("regions_compared")) "; ${fmtInt(g["regions_agree"])} of ${fmtInt(g["regions_compared"])} regions" else "") +
        (if (nc.isNotEmpty()) "; not compared: ${nc.joinToString(", ")}" else "") + "."
}

data class FunnelRow(val label: String, val count: String, val note: String, val names: String)

/** v1 `funnel_panel_html`'s rows as text. */
fun funnelRows(head: JsonObject?): List<FunnelRow> = (head?.get("funnel_steps") as? JsonArray).orEmpty().map { e ->
    val st = e as? JsonObject ?: EMPTY
    val drop = st.str("kind") == "drop"
    val tickers = st.arr("tickers").mapNotNull { jsString(it) }
    val more = st.int("count") - tickers.size
    FunnelRow(
        jsString(st["label"]) ?: "",
        (if (drop) "−" else "") + (jsString(st["count"]) ?: ""),
        if (drop) (if (st.truthy("by_design")) "by design" else "needs a look") else "",
        if (tickers.isEmpty()) "" else tickers.joinToString(", ") + if (more > 0) " and $more more" else "",
    )
}

/** One funnel row as the web's list item: `label count · note — names`. */
fun funnelLine(f: FunnelRow) = "${f.label} ${f.count}" + (if (f.note.isNotEmpty()) " · ${f.note}" else "") + (if (f.names.isNotEmpty()) " — ${f.names}" else "")

/** The header provenance line from the payload's own keys (v1 `universe_provenance_html`). */
fun provenance(head: JsonObject?): String? {
    val partial = if (head?.truthy("universe_partial") == true) " · partial fetch" else ""
    val by = head?.takeIf { it.truthy("universe_refreshed_by") }?.let { jsString(it["universe_refreshed_by"]) }
    if (head == null) return null
    val raw = jsString(head["universe_generated_at"]) ?: ""
    val ts = runCatching {
        val t = OffsetDateTime.parse(raw).withOffsetSameInstant(ZoneOffset.UTC)
        t.format(DateTimeFormatter.ofPattern("MMM dd, yyyy HH:mm", Locale.US)) + " UTC"
    }.getOrDefault(raw)
    // The identity spine and its market caps, as the web's `scan.ts`; without one, the old store's form.
    head.obj("universe_spine")?.takeIf { head.truthy("universe_spine") }?.let { spine ->
        return listOfNotNull(
            "Universe: identity spine (SEC company tickers, OpenFIGI, Compustat, index fund files)",
            jsString(spine["source_as_of"])?.let { "SEC file of $it" },
            jsString(spine["built_at"])?.let { "built $it" },
            if ((spine["market_caps"] as? JsonPrimitive)?.booleanOrNull == false) "market caps: none loaded yet"
            else by?.let { "market caps refreshed by $it" + if (ts.isNotEmpty()) " $ts" else "" },
            if (head.truthy("universe_partial")) "market caps partly stale" else null,
        ).joinToString(" · ")
    }
    if (by == null) return if (partial.isNotEmpty()) "Universe$partial" else null
    return "Universe refreshed by $by${if (ts.isNotEmpty()) " · $ts" else ""}$partial"
}

/** v1's help text without its Fetch / Refresh sentences and without the Relatedness paragraph (W4). */
fun helpText(head: JsonObject?): String {
    val from = if (head?.str("statements_source") == "layer") "SEC company facts in the fundamentals layer, re-read on each filing day" else "SEC EDGAR"
    return "A quality-growth scan of US-listed stocks through three methods: the Rule of 40 (revenue growth plus margin), " +
        "Quality and Momentum. Tick the rules a card must pass; DISTORTED rows have figures that need a manual look. " +
        "Statements come from $from, prices from the prices layer (daily bars). " +
        "Countries on a card: the newest annual report's revenue by country, beside Compustat's figure for the same " +
        "country and fiscal year (✓ within 2%); a region beside Compustat's one region code for it (Americas marked " +
        "weaker evidence; Asia Pacific and EMEA not compared)."
}

/** The fold's paragraphs in the web's order: sub-line, provenance, summary, country line, scan line, funnel, help, price,
 * disclaimer. */
fun aboutLines(head: JsonObject?): List<String> =
    listOfNotNull(SUB_LINE, provenance(head), summaryProse(head), countrySummary(head), head?.str("scan_line")) + funnelRows(head).map(::funnelLine) +
        listOf(helpText(head), PRICE_LINE, DISCLAIMER)

// ── Turnaround (W16) ──
const val COMMODITY = "commodity"
const val COMMODITY_TITLE = "Energy or Basic Materials: the turn may be the cycle's"
