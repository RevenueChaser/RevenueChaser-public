package com.revenuechaser.v2.ui

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/*
 * v1's Earnings page in plain words, the twin of the web's `v2/web/src/earnings/words.ts` (#3266): the answer is turned once, before
 * anything is read from it. Words, dates and tones only: no figure, no order and no value a column sorts by changes.
 */

private val MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" ")
private val MONTH_DAY = Regex("""\b(0[1-9]|1[0-2])/(0[1-9]|[12]\d|3[01])\b""")
/** "12/04" is "4 Dec", wherever it stands in a text. */
private fun days(text: String) = MONTH_DAY.replace(text) { "${it.groupValues[2].toInt()} ${MONTHS[it.groupValues[1].toInt() - 1]}" }

private val LABELS = mapOf(
    "datetime" to "Report", "tradeBy" to "Trade by", "ticker" to "Company", "insiderBuys" to "Insider 90d", "cov" to "Coverage", "bias" to "Lean", "action" to "Call",
    "price" to "Price", "gex" to "Gamma levels", "score" to "Score", "acceleration" to "Growth", "expMove" to "Implied move", "sinceEr" to "Since report",
    "surprises" to "Since last 4 reports", "mcap" to "Market cap", "stkVol" to "Share volume", "optVol" to "Option volume", "oi" to "Open interest",
)
/** A code name of v1: its words and its tone; a trade call has the tone it is filled with. */
private val LEANS = mapOf("BULLISH_LEAN" to ("▲ Bullish" to "pos"), "BEARISH_LEAN" to ("▼ Bearish" to "neg"), "NEUTRAL" to ("Neutral" to "muted"))
private val CALLS = mapOf(
    "OPTIONS_BULL" to ("Options, bullish" to "pos"), "OPTIONS_BEAR" to ("Options, bearish" to "neg"), "SHARES_BULL" to ("Shares, bullish" to "pos"), "SHARES_BEAR" to ("Shares, bearish" to "neg"),
    "DIRECTIONAL_WATCH" to ("Watch direction" to ""), "WATCH_LOW_COVERAGE" to ("Watch, thin evidence" to ""), "WATCH_ONLY" to ("Watch" to ""), "WATCH" to ("Watch" to ""),
)
private val SESSIONS = mapOf("AM" to "before open", "PM" to "after close", "—" to "time unknown")
private val SESSION = Regex(" (AM|PM|—)( unconfirmed)?$")
private fun reportDay(text: String) = SESSION.replace(days(text)) { ", ${SESSIONS[it.groupValues[1]]}${if (it.groupValues[2].isEmpty()) "" else ", unconfirmed"}" }

/** Why the call is what it is, a reason a line: the figure and the one it is held against (`report._action_basis`). */
private val REASONS = listOf(
    Regex("""^dir ([+-]?\d+) ≥(\d+)$""") to "Direction $1, needs $2",
    Regex("""^R4 (\d+) ≥(\d+)$""") to "Vol edge $1, needs $2",
    Regex("""^R4 (\d+) <(\d+)$""") to "Vol edge $1, under $2",
    Regex("""^coverage (\d+) <(\d+)$""") to "Coverage $1, needs $2",
    Regex("""^\|dir\| (\d+) \d+–(\d+)$""") to "Direction $1, needs $2",
    Regex("""^\|dir\| < (\d+)$""") to "Direction under $1",
)
private fun basis(sub: String) = sub.split(" · ").joinToString("\n") { part -> REASONS.fold(part) { said, (from, to) -> from.replace(said, to) } }

private fun JsonObject.with(vararg more: Pair<String, Any?>) = JsonObject(this + more.associate { (k, v) -> k to (if (v is Boolean) JsonPrimitive(v) else JsonPrimitive(v?.toString().orEmpty())) })
private fun JsonObject.edit(key: String, by: (JsonObject) -> JsonObject): JsonObject = obj(key)?.let { JsonObject(this + (key to by(it))) } ?: this
private fun JsonObject.each(key: String, by: (JsonObject) -> JsonObject): JsonObject = if (key in this) JsonObject(this + (key to JsonArray(objects(key).map(by)))) else this

private val FLIP = Regex("""^([+-])([\d.]+%) vs flip""")
private val EDGE = Regex("""^real (\S+) / imp (\S+)$""")
/** One cell of a column. A word this file does not know stays as v1 wrote it. */
internal fun plainCell(id: String, raw: JsonObject): JsonObject {
    val t = textOf(raw["t"])
    val tone = textOf(raw["tone"])
    val sub = days(textOf(raw["sub"]))
    val cell = raw.with("t" to days(t), "sub" to sub).edit("line") { it.with("at" to days(textOf(it["at"])), "to" to days(textOf(it["to"]))) }
    fun plainly(said: String, inTone: String) = cell.with("t" to said, "tone" to inTone, "badge" to false)
    // v1 has two marks for a value it does not know, N/A and a dash: here it is the dash, with v1's reason in the tip.
    if (t == "N/A" && id != "gex") return plainly(DASH, "muted")
    val missing = t == DASH
    val quiet = if (missing) "muted" else if (tone == "neg") "neg" else ""
    return when (id) {
        "datetime" -> cell.with("t" to reportDay(t))
        "ticker" -> cell.each("marks") { if (textOf(it["tip"]) == "BINARY RISK") it.with("t" to "Binary risk", "tip" to "") else it }
        "bias" -> LEANS[t]?.let { (said, inTone) -> plainly(said, inTone) } ?: cell
        "action" -> (CALLS[t]?.let { (said, call) -> plainly(said, "").with("call" to call) } ?: cell).with("sub" to basis(sub))
        "rotation" -> t.replace(" ·sec", "").let { word -> plainly(if (missing) t else word.lowercase().replaceFirstChar { it.uppercase() }, quiet).with("sub" to if (word == t) "" else "sector fund") }
        "liquidity" -> plainly(t, quiet)
        "acceleration" -> if (missing) cell else if (tone == "neg") plainly("Not faster", "neg") else plainly("Faster", "")
        // v1 lights a score from 6 up; below that it steps back.
        "score" -> raw.num("pips")?.let { if (it >= 6) cell.with("tone" to "", "lit" to "") else cell.with("tone" to "muted", "lit" to "muted") } ?: cell
        "insiderBuys" -> if (missing) cell.with("t" to "None") else cell.with("sub" to sub.replace(" ✱", ", cluster"))
        "surprises" -> cell.with("sub" to sub.replace(Regex("^-1E from "), "Last report "))
        "edge" -> cell.with("sub" to EDGE.replace(sub, "Realized $1\nImplied $2"))
        "gex" -> {
            val flip = raw.objects("levels").firstOrNull { textOf(it["kind"]) == "flip" }?.let { textOf(it["strike"]) }.orEmpty()
            if ("levels" !in raw) cell.with("t" to if (textOf(raw["tip"]).startsWith("No stored options")) "No stored options" else t.replace("N/A", DASH))
            else cell.with("t" to FLIP.replace(days(t).replace("flip N/A", "No flip level")) { "${it.groupValues[2]} ${if (it.groupValues[1] == "+") "above" else "below"} flip $flip".trimEnd() })
        }
        else -> cell
    }
}

private val SESSION_OF_TIER = Regex(" — (AM|PM|Other)$")
/** "Tier B — Watchlist — AM" is "Tier B, watchlist": the session stands on each card. */
private fun tierOf(title: String) = Regex(" — (.)").replace(title.replace(SESSION_OF_TIER, "")) { ", ${it.groupValues[1].lowercase()}" }

/** The answer as this screen shows it: v1's rows in v1's order, the sections of one tier as one. */
internal fun plainPage(page: JsonObject): JsonObject {
    fun name(n: JsonObject) = n
        .edit("cells") { cells -> JsonObject(cells.mapValues { (id, cell) -> (cell as? JsonObject)?.let { plainCell(id, it) } ?: cell }) }
        .edit("card") { card ->
            card.each("tiles") { tile -> textOf(tile["value"]).let { code -> (CALLS[code] ?: LEANS[code])?.let { tile.with("value" to it.first) } ?: tile } }
                .each("structure") { if (textOf(it["k"]) == "Last ER") it.with("k" to "Last report", "v" to reportDay(textOf(it["v"]))) else it }
        }
    val sections = mutableListOf<JsonObject>()
    page.objects("sections").forEach { s ->
        val next = JsonObject(s + ("title" to JsonPrimitive(tierOf(textOf(s["title"])))) + ("rows" to JsonArray(s.objects("rows").map(::name))))
        val last = sections.lastOrNull()
        if (last != null && last["title"] == next["title"] && last.truthy("closed") == next.truthy("closed")) sections[sections.lastIndex] = JsonObject(last + ("rows" to JsonArray(last.objects("rows") + next.objects("rows"))))
        else sections += next
    }
    val columns: JsonElement = JsonArray(page.objects("columns").map { col -> LABELS[textOf(col["id"])]?.let { col.with("label" to it) } ?: col })
    return JsonObject(page + ("columns" to columns) + ("sections" to JsonArray(sections)))
}

// ── what the page says first ──

fun earnLead(names: List<ErName>): String {
    val calls = names.count { it.cells["action"]?.call.orEmpty().isNotEmpty() }
    val all = "${names.size} ${if (names.size == 1) "company" else "companies"}"
    if (calls == 0) return if (names.size == 1) "The one company here has no trade call" else "None of the $all has a trade call"
    return "$calls of $all ${if (calls == 1) "has" else "have"} a trade call"
}

private val GATES = mapOf(
    "OptVol" to "option volume", "OI" to "open interest", "\$Vol" to "option premium", "EM<1.5%" to "an expected move under 1.5%", "EM>25%" to "an expected move over 25%", "cap" to "the daily limit",
)
/** The leans, then who was left out before the scoring and on what; the gates behind the press hold the whole of it. */
fun earnUnderLead(p: ErPage): String {
    val leans = p.sub.split(" · ").drop(1).joinToString(", ") { it.replace(Regex(" watchlist$"), " on a watch list") }
    val gate = p.gates.firstOrNull().orEmpty().joinToString("") { it.text }
    fun count(of: String) = Regex("""([\d,]+) $of""").find(gate)?.groupValues?.get(1)
    val total = count("tickers")
    val out = count("filtered")
    val on = Regex("""([^\s·:]+):(\d+)""").findAll(gate.substringAfter("by thresholds:", "")).map { it.groupValues[1] to it.groupValues[2].toInt() }.toList()
    // A name can fail more than one gate, so the reasons may add up to more than the names.
    val more = if (out != null && on.sumOf { it.second } > out.replace(",", "").toInt()) ", some on more than one" else ""
    val why = if (on.isEmpty()) "" else " (${on.joinToString { (key, n) -> "$n on ${GATES[key] ?: key}" }}$more)"
    val left = if (total == null) "" else if (out == null) "$total report, none was left out." else "$total report, $out were left out$why."
    return listOf(if (leans.isEmpty()) "" else "$leans.", left).filter { it.isNotEmpty() }.joinToString(" ")
}
