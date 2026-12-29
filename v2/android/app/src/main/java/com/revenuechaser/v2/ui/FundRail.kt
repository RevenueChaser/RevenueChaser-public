package com.revenuechaser.v2.ui

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import java.util.Locale

/*
 * The detail sheet's text (W14, W15; avo D5 = B), as pure functions: a port of the web's `screener/fund.ts` rail
 * helpers and `FundParts.tsx` `RailSections`, so the phone's sheet carries the web rail's sections in its order.
 * Every sentence is v1's (`module_fundamentals/report.py`). Inputs: one payload row and its `fund-countries` entry.
 */

val RAIL_SECTIONS = listOf("Gates", "Period and statements", "Countries", "Events and audit", "Badges")
const val RULE_LINES = 3   // avo D5 = B: three rule lines, then "Show all rules"
const val SHOW_ALL_RULES = "Show all rules"

data class GateView(val name: String, val verdict: String, val head: String, val rules: List<String>)
data class CountryLine(val label: String, val report: String, val compustat: String, val diff: String, val kind: String, val weak: Boolean)
data class CountriesView(val sub: String, val rows: List<CountryLine>)
data class Rail(val gates: List<GateView>, val period: List<String>, val countries: CountriesView?, val event: String?, val audit: List<String>, val events: List<String>, val badges: List<String>)

private val GATES = listOf("rule_of_40", "quality", "momentum")

private fun f(v: Double, d: Int) = fixed(v, d)

/** v1's gate window verdict: PASS if the gate passed, else FAIL if any rule failed, else UNKNOWN. */
fun gateVerdict(g: JsonObject?): String = when {
    g == null -> "UNKNOWN"
    g.truthy("passed") -> "PASS"
    g.arr("rules").any { (it as? JsonObject)?.let { r -> (r["passed"] as? JsonPrimitive)?.booleanOrNull == false } == true } -> "FAIL"
    else -> "UNKNOWN"
}

/** v1 `qualityAsOf(c, true)`. */
fun qualityAsOf(c: JsonObject): String {
    val ttm = c.str("quality_basis") == "TTM" && c.str("quality_period_end") != null
    val end = if (ttm) c.str("quality_period_end") else c.str("quality_period_end") ?: c.str("anchor_period_end")
    return if (end == null) "" else (if (ttm) "trailing year to " else "fiscal year to ") + end
}

/** v1 `fmtVal`: a rule's actual value by its unit. */
fun fmtVal(unit: String?, v: JsonPrimitive?): String {
    if (v == null || v is kotlinx.serialization.json.JsonNull) return "N/A"
    val n = v.doubleOrNull
    return when {
        unit == "bool" -> if (if (v.isString) v.content.isNotEmpty() else v.booleanOrNull == true || (n != null && n != 0.0)) "Yes" else "No"
        n == null -> v.content
        unit == "pct" -> "${f(n * 100, 1)}%"
        unit == "pct_high" -> "${f(n * 100, 1)}% of high"
        unit == "ratio" -> "${f(n, 2)}×"
        unit == "pp" -> "${if (n >= 0) "+" else ""}${f(n * 100, 1)} pp"
        unit == "pts" -> f(n, 1)
        else -> jsString(v) ?: ""
    }
}

fun ruleMark(p: JsonPrimitive?): String = when (p?.booleanOrNull) { true -> "✓"; false -> "✗"; else -> "?" }

/** v1's statements line, only on the layer source. */
fun statementsLine(c: JsonObject): String? {
    val st = c.obj("statements") ?: return null
    val filed = st.str("filed")
    val read = st.str("read")
    if (st.str("source") != "layer" || (filed == null && read == null)) return null
    return "SEC statements" + (filed?.let { " filed $it" } ?: "") + (if (filed != null && read != null) "," else "") + (read?.let { " read $it" } ?: "")
}

/** The 8-K items the scan reads (`config.CORPORATE_EVENT_ITEMS`), in the web's words. */
private val EVENT_WORDS = mapOf(
    "2.01" to "Deal closed", "2.06" to "Write-down", "3.01" to "Listing warning", "4.01" to "Auditor change", "4.02" to "Restatement", "5.01" to "New owner",
    "5.02" to "CEO/CFO change",
)

/** v1's 8-K line, only when there are items. */
fun eventLine(c: JsonObject): String? {
    val ev = c.obj("corporate_event") ?: return null
    val items = ev.arr("items").mapNotNull { jsString(it) }
    if (items.isEmpty()) return null
    return items.joinToString(" · ") { i -> EVENT_WORDS[i]?.let { "$it (8-K $i)" } ?: "8-K item $i" } + (ev.str("last_filing_date")?.let { " $it" } ?: "")
}

private val AUDIT_LABEL = mapOf("restatement" to "Restatement", "late_filing" to "Late filing", "officer_change" to "CEO/CFO change")

private val CUR = mapOf("USD" to "$", "EUR" to "€", "GBP" to "£", "JPY" to "¥", "TRY" to "₺", "CNY" to "CN¥", "CAD" to "C$",
    "AUD" to "A$", "HKD" to "HK$", "INR" to "₹", "KRW" to "₩")

/** v1 `money(unit, v)`: each row's own currency symbol, or the code and a space. */
fun money(unit: String, v: Double?): String {
    if (v == null) return DASH
    return usd(v, CUR[unit] ?: "$unit ")
}

private val GEO_WHY = mapOf("no_compustat" to "no row", "region" to "region", "state" to "US state", "no_peer" to "no peer")

/** v1 `geoMark`: the text and its kind, agree / near / far / nc. */
fun geoMark(r: JsonObject): Pair<String, String> {
    val diff = r.num("diff")
    return when (r.str("kind")) {
        "agree" -> "✓" + (diff?.let { " ${f(it * 100, 1)}%" } ?: "") to "agree"
        "differ" -> (diff?.let { "${if (it >= 0) "+" else ""}${f(it * 100, 1)}%" } ?: DASH) to
            (if (diff != null && kotlin.math.abs(diff) <= 0.1) "near" else "far")
        else -> (GEO_WHY[r.str("kind")] ?: DASH) to "nc"
    }
}

fun countriesSub(g: JsonObject): String {
    val sm = g.obj("summary") ?: JsonObject(emptyMap())
    fun n(k: String) = jsString(sm[k]) ?: "0"
    val nc = listOf("no_compustat" to "no Compustat row", "region" to "regions", "state" to "US states", "no_peer" to "filer's own")
        .filter { sm.truthy(it.first) }.map { "${n(it.first)} ${it.second}" }
    return "fiscal year to ${g.str("period_end")} · ${n("areas")} areas · ${n("agree")} of ${n("compared")} countries within 2% of Compustat" +
        (if (sm.truthy("regions_compared")) " · ${n("regions_agree")} of ${n("regions_compared")} regions" else "") +
        (if (nc.isNotEmpty()) " · not compared: ${nc.joinToString(", ")}" else "")
}

const val COUNTRIES_NOTE =
    "Annual report: the inline XBRL of the newest 10-K or 20-F. Compustat: its segment of that fiscal year that covers " +
        "this one country, or for a region its one region code plus its own rows for countries inside that region we do " +
        "not list (Americas: weaker evidence). ✓ within 2%. Asia Pacific and EMEA are not compared: Compustat has no one " +
        "code for them."

/** The sheet's five sections for one payload row and its countries entry (W14, W15). */
fun railFor(c: JsonObject, countries: JsonObject?, nowMs: Long): Rail {
    val gates = c.obj("gates")
    val period = qualityAsOf(c).ifEmpty { c.str("period") ?: "" }
    val gateViews = GATES.mapNotNull { gates?.obj(it) }.map { g ->
        GateView(
            name = g.str("name") ?: "",
            verdict = gateVerdict(g),
            head = (jsString(g["score"]) ?: "") + if (period.isNotEmpty()) " · $period" else "",
            rules = g.arr("rules").mapNotNull { it as? JsonObject }.map { r ->
                "${ruleMark(r["passed"] as? JsonPrimitive)} ${jsString(r["label"]) ?: ""} · ${jsString(r["threshold"]) ?: ""} · " +
                    fmtVal(r.str("unit"), r["actual"] as? JsonPrimitive)
            },
        )
    }
    val age = periodAge(c, nowMs)
    val periodLines = listOfNotNull(c.str("period")?.let { it + if (age.isNotEmpty()) " · $age" else "" }, latestQuarterLine(c),
        statementsLine(c))
    val audit = c.arr("audit").mapNotNull { it as? JsonObject }
    val kinds = audit.mapNotNull { it.str("kind") }.distinct()
    val countryRows = countries?.arr("rows").orEmpty().mapNotNull { it as? JsonObject }
    val unit = countries?.str("unit") ?: "USD"
    return Rail(
        gates = gateViews,
        period = periodLines,
        countries = if (countries == null || countryRows.isEmpty()) null else CountriesView(
            countriesSub(countries),
            countryRows.map { r ->
                val (text, kind) = geoMark(r)
                CountryLine(r.str("label") ?: "", money(unit, r.num("value")), r.num("compustat")?.let { money(unit, it) } ?: DASH, text, kind, r.truthy("weak"))
            },
        ),
        event = eventLine(c),
        audit = kinds.map { k -> (AUDIT_LABEL[k] ?: k) + (audit.first { it.str("kind") == k }.str("date")?.take(7)?.let { " · ${plainDays("$it-01").substringAfter(' ')}" } ?: "") },
        events = audit.take(6).map { e ->
            val flags = e.arr("flags").mapNotNull { jsString(it) }
            "${e.str("date") ?: ""} ${e.str("form") ?: ""}" + (e.str("action")?.let { " $it" } ?: "") + if (flags.isNotEmpty()) " (${flags.joinToString(", ")})" else ""
        },
        badges = listOfNotNull(c.str("sector")) + c.arr("index").mapNotNull { jsString(it) } +
            listOfNotNull("Distorted".takeIf { c.truthy("distorted") }, "Old year".takeIf { c.truthy("old_period") }),
    )
}

/** What the LEAPS part of a Long-term row rests on (#61), the web's `leapsLine`. */
fun leapsLine(c: JsonObject): String {
    val net = c.num("l_net")?.toLong() ?: return "No reading: too few far contracts, more than half of them in one contract, an ADR, or no market cap."
    val what = if (net == 0L) "As many far calls as far puts"
    else "${"%,d".format(Locale.US, kotlin.math.abs(net))} more far ${if (net > 0) "calls than puts" else "puts than calls"}"
    return "$what opened, over ${jsString(c["l_sessions"])} sessions."
}
