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

private val CLOSE_DAY = Regex("""^(\d\d)-(\d\d)( M)?$""")
/** "12-17 M", the close of 17 December, is "17 Dec". */
private fun closeDay(text: String) = days(CLOSE_DAY.replace(text, "$1/$2"))

private val LABELS = mapOf(
    "datetime" to "Report", "tradeBy" to "Trade by", "ticker" to "Company", "insiderBuys" to "Insider 90d", "cov" to "Coverage", "bias" to "Lean", "action" to "Call",
    "price" to "Price", "gex" to "Gamma levels", "score" to "Score", "acceleration" to "Growth", "expMove" to "Implied move", "sinceEr" to "Since report",
    "surprises" to "Since last 4 reports", "mcap" to "Market cap", "stkVol" to "Share volume", "optVol" to "Option volume", "oi" to "Open interest", "owners" to "Owners",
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
    Regex("""^dir ([+-]?\d+) ≥(\d+)$""") to "Direction $1, needs ±$2",
    Regex("""^R4 (\d+) ≥(\d+)$""") to "Vol edge $1, needs $2",
    Regex("""^R4 (\d+) <(\d+)$""") to "Vol edge $1, under $2",
    Regex("""^coverage (\d+) <(\d+)$""") to "Coverage $1, needs $2",
    Regex("""^\|dir\| (\d+) \d+–(\d+)$""") to "Direction $1, needs $2",
    Regex("""^\|dir\| < (\d+)$""") to "Direction under $1",
)
/** A shares call can stand on a direction too small for options: then v1's "60 <50" is not true and the limit is left out. */
private val UNDER = Regex("""^(Vol edge (\d+)), under (\d+)$""")
private fun basis(sub: String) = sub.split(" · ").joinToString("\n") { part ->
    val said = REASONS.fold(part) { said, (from, to) -> from.replace(said, to) }
    UNDER.replace(said) { if (it.groupValues[2].toInt() < it.groupValues[3].toInt()) it.value else it.groupValues[1] }
}

/** v1's rules by the names its own methodology gives them, where v1 writes a number. */
private val RULES = listOf("", "Drivers", "EPS", "Financials", "Volatility", "Positioning", "Macro", "Accounting", "Sentiment")
private val TERMS = listOf(
    // The sentences of v1's own explanations that name its code, its data files or its old labels.
    Regex("""live slots only \(growth · accel · event\), weights renormalized\. No 50-fills\.""") to "only the parts with data count (growth, acceleration, past beats). A missing part is left out, never filled with a middle value.",
    Regex("""Live slots only — revision/corroboration dropped\. A missing accel skips its weight \(no 50-fill\), and R7 quality""") to "Only the parts with data count. A missing growth acceleration skips its weight, and accounting quality",
    Regex("""Mapped from v1 direction score \(not raw revenue growth\)""") to "The direction score, not raw revenue growth",
    Regex("""No Asymmetric Growth scan in ticker_scores""") to "No Asymmetric Growth scan is stored",
    Regex("""No AGH accel flag""") to "No growth acceleration is stored",
    Regex("""^R2's own read: """) to "How the EPS rule reads it: ",
    Regex(""" gamma regime — (positive|negative) gamma — """) to " gamma regime: ",
    Regex(""" \(no 0 fill\)""") to "",
    Regex("""\bticker_scores\b""") to "Asymmetric Growth scan",
    Regex("""^card\.rule_audit \(R2\)$""") to "The result of the EPS rule",
    Regex("""^earnings_reported \(EPS vs consensus\)$""") to "Reported EPS against the consensus",
    Regex(""" \((alphavantage|finnhub|yahoo|yfinance)[^)]*\)""") to "",
    Regex("""\byfinance EPS trend \(stored\)""") to "The stored trend of the EPS estimate (Yahoo)",
    Regex("""\bFRED DGS10 \(stored\)""") to "The stored 10-year Treasury yield (FRED)",
    Regex("""\b10Y rate beta\b""") to "sensitivity to the 10-year yield",
    Regex("""\bSigned Sloan \(R7\) mapped 0–100""") to "Accruals of the accounting rule on a scale of 0–100",
    Regex("""\b(Signed )?Sloan accruals\b""", RegexOption.IGNORE_CASE) to "accruals",
    Regex("""\bSloan inputs\b""") to "figures to work out accruals",
    Regex("""\bSloan period mismatch \(IS net_income vs cash-flow net_income\)""") to "net income differs between the income and the cash-flow statement",
    Regex("""Expected-move box, volume-book GEX regime, last-4 straddle""") to "Expected move, gamma regime, the last four straddles",
    Regex("""Lean / Thin / package-risk / squeeze read""") to "Institutional lean, multi-leg trades, short squeeze",
    Regex("""\bpackage-risk: """) to "",
    Regex("""GAAP operating margin \+ opex/franchise tag""") to "GAAP operating margin, and whether costs or the gross margin moved it",
    Regex("""\bthe drawer says why""") to "the open company says why",
    Regex("""marked ·sec\b""") to "marked “sector fund”",
    Regex("""\bwatchlist ★""", RegexOption.IGNORE_CASE) to "Watch list",
    Regex("""\bExp\. Move Min\b""") to "Expected move, lowest",
    Regex("""\bExp\. Move Max\b""") to "Expected move, highest",
    Regex("""\bvolume book: EM band net gamma red\b""") to "net gamma inside the expected move is negative",
    Regex("""\bvolume book: EM band net gamma green\b""") to "net gamma inside the expected move is positive",
    Regex(""" -> options vehicle""") to ": options",
    Regex(""" -> shares""") to ": shares",
    Regex(""" AND """) to " and ",
    Regex("""\bis a tag \(never a vote\)""") to "is shown and never votes",
    Regex("""\bpicks the vehicle\b""") to "picks options or shares",
    Regex("""\bGM (held|fell|below)\b""") to "gross margin $1",
    Regex("""\btake rate/GM\b""") to "take rate or gross margin",
    Regex("""\b(core )?OM\b""") to "$1operating margin",
    Regex("""\bop\. margin\b""") to "operating margin",
    Regex(""" ?\(#\d+[^)]*\)""") to "",
    Regex(""" ?\(-4E(\.\.|, )-1E\)""") to "",
    Regex("""-1E\b""") to "the last bar",
    Regex("""\bReturn since print\b""") to "Return since the report",
    Regex("""\bR\d · """) to "",
    Regex("""\bR4 vol-edge\b""") to "volatility edge",
    Regex("""(\bdirection )?\|dir\|""", RegexOption.IGNORE_CASE) to "direction strength",
    Regex("""\bNRC( Scoring| score)?\b""") to "tier score",
    Regex("""\bAGH\b""") to "Asymmetric Growth",
    Regex("""\bOI \(Open Interest\)""") to "open interest",
    Regex("""\bOptVol\b""") to "option volume",
    Regex("""\bOI\b""") to "open interest",
    Regex("""[$]Vol\b""") to "option premium",
    Regex("""\bEM([<>])""") to "expected move $1 ",
    Regex("""\bEM\b""") to "expected move",
    Regex("""\bExp\. ?Move\b""") to "expected move",
)
private val UNKNOWN = Regex("""^N/A\b""")
private val ISO = Regex("""\b(20\d\d)-(\d\d)-(\d\d)\b""")
private val RULE = Regex("""\bR([1-8])\b""")
private val NAME = Regex("""\b[a-z]+(_[a-z]+)+\b""")
private val CODE = Regex("""\b[A-Z]+(_[A-Z]+)+\b""")
/** A sentence of v1 without its code names, issue numbers and ISO dates; the figures stay. */
internal fun told(text: String): String {
    if (UNKNOWN.containsMatchIn(text)) return DASH
    val dated = ISO.replace(text) { "${days("${it.groupValues[2]}/${it.groupValues[3]}")} ${it.groupValues[1]}" }
    val named = RULE.replace(TERMS.fold(dated) { said, (from, to) -> from.replace(said, to) }) { RULES[it.groupValues[1].toInt()] }
    val said = CODE.replace(named) { code -> (CALLS[code.value] ?: LEANS[code.value])?.first?.removePrefix("▲ ")?.removePrefix("▼ ") ?: code.value }.let { said -> NAME.replace(said) { it.value.replace('_', ' ') } }
    return if (text.firstOrNull()?.let { it in 'A'..'Z' || it == '$' || it == '|' } == true) said.replaceFirstChar { it.uppercase() } else said
}
/** Every text under a value, told. */
private fun toldAll(e: JsonElement): JsonElement = when (e) {
    is JsonObject -> JsonObject(e.mapValues { (_, v) -> toldAll(v) })
    is JsonArray -> JsonArray(e.map(::toldAll))
    is JsonPrimitive -> if (e.isString) JsonPrimitive(told(e.content)) else e
}
private fun JsonObject.toldIn(vararg keys: String) = JsonObject(this + keys.filter { it in this }.associateWith { toldAll(getValue(it)) })
private val ROLES = listOf(
    Regex("""(^|· )((logged|no vote) \(0%\)|tag( 0%)? \(no vote\)|reserved 0%)$""") to "$1not counted", Regex("""^vehicle 0%$""") to "picks options or shares",
    Regex("""^warning 0%$""") to "warning only", Regex("""^\w+ (\d+%)$""") to "counts $1",
)
/** v1 cuts a line of the gates box where its page changes colour or tag, inside a word too: what looks the same is one part. */
private fun joined(line: JsonElement): JsonElement = JsonArray((line as? JsonArray).orEmpty().filterIsInstance<JsonObject>().fold(emptyList<JsonObject>()) { parts, part ->
    val last = parts.lastOrNull()
    if (last != null && last["tone"] == part["tone"] && last["strong"] == part["strong"]) parts.dropLast(1) + last.with("t" to textOf(last["t"]) + textOf(part["t"])) else parts + part
})
private val REASON = Regex("""\(([^)]*)\)""")
/** The names left out keep their tickers (`OI` and `OM` are companies too); only the reasons between brackets are told. */
private fun gateLine(line: JsonElement): JsonElement {
    val parts = joined(line) as JsonArray
    if (!textOf((parts.firstOrNull() as? JsonObject)?.get("t")).startsWith("Not scored")) return toldAll(parts)
    return JsonArray(parts.map { p -> (p as JsonObject).with("t" to REASON.replace(textOf(p["t"])) { "(${told(" ${it.groupValues[1]}").trim()})" }) })
}
/** A table's cells that are a rule's role say it as the open name does. */
private fun JsonObject.roles() = if (textOf(this["kind"]) != "table") this
    else JsonObject(this + ("rows" to JsonArray((this["rows"] as? JsonArray).orEmpty().map { row -> JsonArray((row as? JsonArray).orEmpty().map { JsonPrimitive(roleOf(textOf(it))) }) })))
private fun roleOf(role: String) = ROLES.fold(role) { said, (from, to) -> from.replace(said, to) }

private fun JsonObject.with(vararg more: Pair<String, Any?>) = JsonObject(this + more.associate { (k, v) -> k to (if (v is Boolean) JsonPrimitive(v) else JsonPrimitive(v?.toString().orEmpty())) })
private fun JsonObject.minusKey(key: String) = JsonObject(this - key)
private fun JsonObject.edit(key: String, by: (JsonObject) -> JsonObject): JsonObject = obj(key)?.let { JsonObject(this + (key to by(it))) } ?: this
private fun JsonObject.each(key: String, by: (JsonObject) -> JsonObject): JsonObject = if (key in this) JsonObject(this + (key to JsonArray(objects(key).map(by)))) else this

private val FLIP = Regex("""^([+-])([\d.]+%) vs flip""")
private val EDGE = Regex("""^real (\S+) / imp (\S+)$""")
/** One cell of a column. A word this file does not know stays as v1 wrote it. */
internal fun plainCell(id: String, raw: JsonObject): JsonObject {
    val t = textOf(raw["t"])
    val tone = textOf(raw["tone"])
    val sub = days(textOf(raw["sub"]))
    val cell = listOf("marks", "bars", "chips", "levels").fold(raw.toldIn("tip")) { o, part -> o.each(part) { it.toldIn("tip") } }
        .with("t" to days(t), "sub" to sub).edit("line") { it.with("at" to closeDay(textOf(it["at"])), "to" to closeDay(textOf(it["to"]))) }
    fun plainly(said: String, inTone: String) = cell.with("t" to said, "tone" to inTone, "badge" to false)
    // v1 has two marks for a value it does not know, N/A and a dash: here it is the dash, with v1's reason in the tip.
    if (t == "N/A" && id != "gex") return plainly(DASH, "muted")
    val missing = t == DASH
    val quiet = if (missing) "muted" else if (tone == "neg") "neg" else ""
    return when (id) {
        "datetime" -> cell.with("t" to reportDay(t))
        "ticker" -> cell.each("marks") { if (textOf(it["tip"]) == "BINARY RISK") it.with("t" to "Binary risk", "tip" to "") else it }
        "bias" -> LEANS[t]?.let { (said, inTone) -> plainly(said, inTone) } ?: cell
        // Most names are only watched, for one and the same reason: it stands in the open name, not on every card.
        "action" -> if (t == "WATCH_ONLY" || t == "WATCH") plainly("Watch", "muted").with("sub" to "") else (CALLS[t]?.let { (said, call) -> plainly(said, "").with("call" to call) } ?: cell).with("sub" to basis(sub))
        "rotation" -> t.replace(" ·sec", "").let { word -> plainly(if (missing) t else word.lowercase().replaceFirstChar { it.uppercase() }, quiet).with("sub" to if (word == t) "" else "sector fund") }
        "liquidity" -> plainly(t, quiet)
        "acceleration" -> if (missing) cell else if (tone == "neg") plainly("Not faster", "neg") else plainly("Faster", "")
        // v1 lights a score from 6 up; below that it steps back.
        "score" -> raw.num("pips")?.let { if (it >= 6) cell.with("tone" to "", "lit" to "") else cell.with("tone" to "muted", "lit" to "muted") } ?: cell
        "insiderBuys" -> if (missing) cell.with("t" to "None") else cell.with("sub" to sub.replace(" ✱", ", cluster"))
        "owners" -> cell.objects("marks").firstOrNull { textOf(it["t"]) == "DIL" }?.let { cell.with("sub" to "Dilution", "tip" to listOf(textOf(cell["tip"]), textOf(it["tip"])).filter { said -> said.isNotEmpty() }.joinToString(". ")).minusKey("marks") } ?: cell
        "surprises" -> cell.with("sub" to sub.replace(Regex("^-1E from "), "Last report "))
        "edge" -> cell.with("sub" to EDGE.replace(sub, "Realized $1\nImplied $2"))
        "gex" -> {
            val flip = raw.objects("levels").firstOrNull { textOf(it["kind"]) == "flip" }?.let { textOf(it["strike"]) }.orEmpty()
            if ("levels" !in raw) cell.with("t" to if (textOf(raw["tip"]).startsWith("No stored options")) "No stored options" else t.replace("N/A", DASH))
            else {
                // Levels of another evening say so first, and in grey: the price beside them is a later one.
                val day = days(t).substringAfter(" · ", "")
                val said = FLIP.replace(days(t).substringBefore(" · ").replace("flip N/A", if (day.isEmpty()) "No flip level" else "no flip level")) {
                    "${it.groupValues[2]} ${if (it.groupValues[1] == "+") "above" else "below"} flip $flip".trimEnd()
                }
                if (day.isEmpty()) cell.with("t" to said) else cell.with("t" to "$day: $said", "tone" to "muted")
            }
        }
        else -> cell
    }
}

private val SESSION_OF_TIER = Regex(" — (AM|PM|Other)$")
/** "Tier B — Watchlist — AM" is "Tier B, watchlist": the session stands on each card. */
private fun tierOf(title: String) = Regex(" — (.)").replace(title.replace(SESSION_OF_TIER, "")) { ", ${it.groupValues[1].lowercase()}" }

/** The answer as this screen shows it: v1's rows in v1's order, the sections of one tier as one. */
internal fun plainPage(page: JsonObject): JsonObject {
    // v1 cuts a long company name; the filter fields hold the whole of it.
    val full = page.obj("kit")?.objects("rows").orEmpty().associate { textOf(it["ticker"]) to textOf(it["name"]) }.filterValues { it.isNotEmpty() }
    fun name(n: JsonObject) = full[textOf(n["ticker"])].let { whole -> if (whole == null) n else n.with("name" to whole).edit("cells") { it.edit("name") { cell -> cell.with("t" to whole) } } }
        .edit("cells") { cells -> JsonObject(cells.mapValues { (id, cell) -> (cell as? JsonObject)?.let { plainCell(id, it) } ?: cell }) }
        .edit("card") { card ->
            card.each("tiles") { tile -> textOf(tile["value"]).let { code -> (CALLS[code] ?: LEANS[code])?.let { tile.with("value" to it.first) } ?: tile }.toldIn("value", "note") }
                .each("rules") { it.toldIn("rule", "why").with("role" to roleOf(textOf(it["role"])), "tone" to if ("not read" in textOf(it["why"])) "" else textOf(it["tone"])) }
                .each("structure") { if (textOf(it["k"]) == "Last ER") it.with("k" to "Last report", "v" to reportDay(closeDay(textOf(it["v"])))) else it.toldIn("v") }
                .each("quarters") { it.toldIn("words") }
                .each("radar") { it.with("label" to told(textOf(it["label"])).removeSuffix(" tag")) }
                .toldIn("figures")
        }
    val sections = mutableListOf<JsonObject>()
    page.objects("sections").forEach { s ->
        val next = JsonObject(s + ("title" to JsonPrimitive(tierOf(textOf(s["title"])))) + ("rows" to JsonArray(s.objects("rows").map(::name))))
        val last = sections.lastOrNull()
        if (last != null && last["title"] == next["title"] && last.truthy("closed") == next.truthy("closed")) sections[sections.lastIndex] = JsonObject(last + ("rows" to JsonArray(last.objects("rows") + next.objects("rows"))))
        else sections += next
    }
    val columns: JsonElement = JsonArray(page.objects("columns").map { col -> (LABELS[textOf(col["id"])]?.let { col.with("label" to it) } ?: col).toldIn("tip") })
    // A block's kind and a fold's own keys are no sentences: only what they say is told.
    val folds = page.each("folds") { f -> f.toldIn("title").each("blocks") { it.roles().toldIn("text", "lines", "head", "rows") } }
    return JsonObject(folds.toldIn("help") + ("gates" to JsonArray((page["gates"] as? JsonArray).orEmpty().map(::gateLine))) + ("columns" to columns) + ("sections" to JsonArray(sections)))
}

// ── what the page says first ──

fun earnLead(names: List<ErName>): String {
    val calls = names.count { it.cells["action"]?.call.orEmpty().isNotEmpty() }
    val all = "${names.size} ${if (names.size == 1) "company" else "companies"}"
    if (calls == 0) return if (names.size == 1) "The one company here has no trade call" else "None of the $all has a trade call"
    return "$calls of $all ${if (calls == 1) "has" else "have"} a trade call"
}

private val ZERO = Regex("^0 ")
/** The leans, then who was left out before the scoring and on what; the gates behind the press hold the whole of it. */
fun earnUnderLead(p: ErPage): String {
    val (watched, leans) = p.sub.split(" · ").drop(1).filterNot { ZERO.containsMatchIn(it) }.partition { it.endsWith(" watchlist") }
    val first = ((if (leans.size == 1) listOf("All ${leans[0].substringAfter(" ")}") else leans) + watched.map { it.removeSuffix(" watchlist") + " on a watch list" }).joinToString(", ")
    val gate = p.gates.firstOrNull().orEmpty().joinToString("") { it.text }
    fun count(of: String) = Regex("""([\d,]+) $of""").find(gate)?.groupValues?.get(1)
    val total = count("tickers")
    val out = count("filtered")
    val on = Regex("""([^·:]+):(\d+)""").findAll(gate.substringAfter("by thresholds:", ""))
        .map { m -> m.groupValues[1].trim().replaceFirstChar { it.lowercase() }.let { if (it == "cap") "the daily limit" else it } to m.groupValues[2].toInt() }.toList()
    // Two reasons are said with their numbers; of more, the two that took most.
    val why = if (on.isEmpty()) "" else if (on.size <= 2) " (${on.joinToString { (key, n) -> "$n on $key" }})" else ", most on ${on.sortedByDescending { it.second }.take(2).joinToString(" and ") { it.first }}"
    val left = if (total == null) "" else if (out == null) "$total report, none was left out." else "$total report, $out were left out$why."
    return listOf(if (first.isEmpty()) "" else "$first.", left).filter { it.isNotEmpty() }.joinToString(" ")
}
