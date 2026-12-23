package com.revenuechaser.v2.ui

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import java.time.Instant
import java.time.ZoneId
import java.time.format.TextStyle
import java.util.Locale
import kotlin.math.roundToLong

/*
 * Asymmetric Growth's figures and texts on the phone: a port of the web's `screener/ag.ts`, every rule and sentence
 * v1's (`module_asymmetric_growth/report.py`). `AgTest` holds both ports to what v1's own page script printed, in the
 * web's `ag.sample.json`. Pure Kotlin; the drawing is `AgParts.kt`.
 */

private val EMPTY = JsonObject(emptyMap())
private fun asObj(e: JsonElement?) = e as? JsonObject ?: EMPTY
private fun JsonObject.words(key: String): List<String> =
    arr(key).mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> p.isString }?.content }
private fun JsonObject.whole(key: String): Int = num(key)?.toInt() ?: 0
private fun JsonObject.shown(key: String): String = jsString(this[key]) ?: ""

// ── The three signals and their nine rules ──

private val SIGNAL_NAMES = mapOf("growth" to "Accelerated Growth", "survival" to "Survival / Runway", "momentum" to "Momentum / Volume")
val SIGNAL_KEYS = SIGNAL_NAMES.keys.toList()

/** Each signal's rules, in the scan's order (`engine.py`); a card's `inputs` follow the nine. */
private val SIGNAL_RULES = listOf(
    listOf("rev_growth", "accelerating", "gross_margin"),
    listOf("fcf", "net_debt_assets", "runway"),
    listOf("dist_52w", "vol_ratio", "above_sma50"),
)

/** The rules a tick box switches off; a switched-off rule passes, also without a figure (v1). */
val AG_TOGGLES = mapOf("accelerating" to "Accelerating growth", "fcf" to "FCF > 0 required", "above_sma50" to "Price > 50d MA required")

/** One of v1's eight sliders: [max] and [step] are the track's own numbers, a threshold is the track's divided by [scale]. */
class AgSlider(val id: String, val label: String, val max: Double, val step: Double, val scale: Double)

val AG_SLIDERS = listOf(
    AgSlider("rev_growth", "Revenue growth ≥", 100.0, 5.0, 100.0),
    AgSlider("gross_margin", "Gross margin ≥", 100.0, 5.0, 100.0),
    AgSlider("net_debt_assets", "Net debt / assets ≤", 100.0, 5.0, 100.0),
    AgSlider("runway", "Cash runway ≥", 10.0, 0.5, 1.0),
    AgSlider("dist_52w", "52w proximity ≤", 100.0, 5.0, 100.0),
    AgSlider("vol_ratio", "Volume ratio ≥", 5.0, 0.1, 1.0),
    AgSlider("rd_intensity", "R&D / revenue ≥", 50.0, 5.0, 100.0),
    AgSlider("dilution", "Dilution warn >", 200.0, 5.0, 100.0),
)

/** The controls by signal, then the two figures that count no point. */
val AG_GROUPS: List<Pair<String, List<String>>> =
    SIGNAL_NAMES.values.zip(SIGNAL_RULES) + ("Overlays and warnings" to listOf("rd_intensity", "dilution"))

/** The scan's thresholds (`ag-head.thresholds`), a tick box as 1 or 0; null while the head is not in, or one is missing. */
fun agThresholds(head: JsonObject?): Map<String, Double>? {
    val at = head?.obj("thresholds") ?: return null
    return (AG_SLIDERS.map { it.id } + AG_TOGGLES.keys).associateWith { id ->
        (at[id] as? JsonPrimitive)?.takeIf { !it.isString }?.booleanOrNull?.let { if (it) 1.0 else 0.0 } ?: at.num(id) ?: return null
    }
}

/** v1 `fmtThr`. */
fun thresholdText(id: String, v: Double): String = when (id) {
    "runway" -> "${jsString(JsonPrimitive(v))}y"
    "vol_ratio" -> "${fixed(v, 1)}×"
    else -> "${fixed(v * 100, 0)}%"
}

/** The track's number for a threshold: 0.55 is 55, not 55.00000000000001. */
fun trackValue(s: AgSlider, v: Double): Double = (v * s.scale * 1e6).roundToLong() / 1e6

// ── The recount ──

/** v1 `evalSub`: true, false, or null for unknown. [v] is a rule's figure, the scan's own yes or no, null for a missing
 * figure, or "aside" where the scan set the rule aside. */
private fun judge(id: String, v: JsonElement?, t: Map<String, Double>): Boolean? {
    val p = v as? JsonPrimitive
    if (p != null && p.isString) return null
    val yes = p?.takeIf { it !is JsonNull }?.booleanOrNull
    val figure = p?.takeIf { it !is JsonNull && yes == null }?.doubleOrNull
    if (id in AG_TOGGLES) return if (t[id] == 0.0) true else figure?.let { it > 0 } ?: yes
    if (figure == null) return null
    return if (id == "net_debt_assets" || id == "dist_52w") figure <= t.getValue(id) else figure >= t.getValue(id)
}

/** Per signal: the rules passed, the rules known, and the rules the scan counted. */
class AgScore(val passed: List<Int>, val known: List<Int>, val total: List<Int>, val breakthrough: Boolean) {
    val points get() = passed.sum()
}

/** v1 `rescore`: the card's points at the thresholds [t]; the scan's own counts while [t] is not known. */
fun agScore(c: JsonObject, t: Map<String, Double>?): AgScore {
    val inputs = c.arr("inputs")
    fun counts(key: String) = c.arr(key).map { (it as? JsonPrimitive)?.doubleOrNull?.toInt() ?: 0 }
    val passed = MutableList(3) { 0 }
    val known = MutableList(3) { 0 }
    SIGNAL_RULES.forEachIndexed { g, rules ->
        rules.forEachIndexed { i, id ->
            val v = inputs.getOrNull(g * 3 + i)?.takeIf { it !is JsonObject } ?: return@forEachIndexed   // {}: the card has no such rule
            val verdict = if (t != null) judge(id, v, t) else if (v is JsonNull || (v as? JsonPrimitive)?.isString == true) null else true
            if (verdict != null) known[g]++
            if (verdict == true) passed[g]++
        }
    }
    val rd = c.num("rd_intensity")
    return AgScore(if (t == null) counts("stored") else passed, known, counts("totals"), t != null && rd != null && rd >= t.getValue("rd_intensity"))
}

// ── The cards out of the envelope ──

/** Whether a rule's code in `signals[1]` was written with its own value, the card's field, or the card's field and last
 * year's (`report.py` `_PASS_CODE`). */
private const val OWN = "tfn"
private const val COPIED = "TFN"

private fun flagged(sub: Map<String, JsonElement>, key: String) = JsonObject(sub).truthy(key)

private fun inputOf(sub: Map<String, JsonElement>): JsonElement {
    if (flagged(sub, "not_needed") || flagged(sub, "suspicious")) return JsonPrimitive("aside")
    val v = sub["value"]
    val p = (v as? JsonPrimitive)?.takeIf { it !is JsonNull }
    fun figure(e: JsonElement?) = (e as? JsonPrimitive)?.takeIf { !it.isString && it !is JsonNull }?.doubleOrNull
    return when ((sub["op"] as? JsonPrimitive)?.contentOrNull) {
        "pair" -> {
            val (now, before) = (v as? JsonArray).orEmpty().let { figure(it.getOrNull(0)) to figure(it.getOrNull(1)) }
            if (now == null || before == null) JsonNull else JsonPrimitive(now > before)
        }
        "bool" -> if (p == null) JsonNull else JsonPrimitive(!p.isString && p.booleanOrNull == true)
        else -> if (figure(p) == null) JsonNull else p!!
    }
}

/** The card with what the recount reads in place of `signals`, whose sentences the phone never draws. */
private fun compact(card: Map<String, JsonElement>, groups: List<Pair<JsonObject, List<Map<String, JsonElement>>>>): JsonObject {
    val inputs = ArrayList<JsonElement>(9)
    val totals = ArrayList<JsonElement>(3)
    val stored = ArrayList<JsonElement>(3)
    SIGNAL_KEYS.forEachIndexed { g, key ->
        val (group, subs) = groups.firstOrNull { it.first.str("key") == key } ?: (EMPTY to emptyList())
        SIGNAL_RULES[g].forEach { id -> inputs += subs.firstOrNull { (it["param"] as? JsonPrimitive)?.contentOrNull == id }?.let(::inputOf) ?: EMPTY }
        totals += JsonPrimitive(group.whole("total"))
        stored += JsonPrimitive(subs.count { (it["passed"] as? JsonPrimitive)?.booleanOrNull == true })
    }
    val row = JsonObject((card - "signals") + mapOf("inputs" to JsonArray(inputs), "totals" to JsonArray(totals), "stored" to JsonArray(stored)))
    return counted(row, agScore(row, null), null)
}

private class RuleShape(o: JsonObject) {
    val rule: Map<String, JsonElement> = asObj(o["rule"])
    val optional = o.words("optional")
}

/** The market cap filter's Mega band: a smaller company has no Hiring line (#1866). */
private const val MEGA = 200e9

/** The envelope's packed cards as rows (`v2_split.py`: `columns[j][i]` is card `i`'s `keys[j]`, a card of another shape
 * stands whole in `odd`). `hiring` is on a mega cap only, and only when the store holds the counts. */
fun unpackAg(data: JsonObject): JsonObject {
    val keys = data.words("keys")
    val columns = data.arr("columns").map { (it as? JsonArray).orEmpty() }
    val odd = asObj(data["odd"])
    val copies = asObj(data["signal_copies"])
    val vocab = asObj(data["vocab"]).let { v -> keys.map { v[it] as? JsonArray } }
    val shapes = data.arr("signal_shapes").map { shape ->
        (shape as? JsonArray).orEmpty().map(::asObj).map { g -> g to g.arr("subs").map { RuleShape(asObj(it)) } }
    }
    val hiring = data.obj("hiring")?.takeIf { data.truthy("hiring") }
    val at = keys.indexOf("signals")
    val rows = (0 until (columns.firstOrNull()?.size ?: 0)).map { i ->
        val whole = odd["$i"]?.let(::asObj)
        val card: Map<String, JsonElement>
        val groups: List<Pair<JsonObject, List<Map<String, JsonElement>>>>
        if (whole != null) {
            card = whole
            groups = whole.arr("signals").map(::asObj).map { g -> g to g.arr("subs").map(::asObj) }
        } else {
            card = LinkedHashMap<String, JsonElement>(keys.size + 3).apply {
                keys.forEachIndexed { j, k ->
                    val v = columns[j].getOrNull(i) ?: JsonNull
                    val words = vocab[j]
                    if (j != at) put(k, if (words == null) v else words.getOrNull((v as? JsonPrimitive)?.doubleOrNull?.toInt() ?: -1) ?: JsonNull)
                }
            }
            groups = if (at < 0) emptyList() else signalsOf(columns[at].getOrNull(i), card, shapes, copies)
        }
        val row = compact(card, groups)
        if (hiring != null && (row.num("market_cap") ?: 0.0) >= MEGA) JsonObject(row + ("hiring" to (hiring[row.str("ticker") ?: ""] ?: JsonNull))) else row
    }
    return JsonObject(mapOf("rows" to JsonArray(rows)))
}

/** One packed card's signals, as `report.unpack_cards` restores them. */
private fun signalsOf(
    packed: JsonElement?, card: Map<String, JsonElement>, shapes: List<List<Pair<JsonObject, List<RuleShape>>>>, copies: JsonObject,
): List<Pair<JsonObject, List<Map<String, JsonElement>>>> {
    val p = packed as? JsonArray ?: return emptyList()
    val codes = (p.getOrNull(1) as? JsonPrimitive)?.content ?: return emptyList()
    var at = 0
    var next = 2
    fun value() = p.getOrNull(next++) ?: JsonNull   // a short list is a missing figure, never a lost board
    return shapes.getOrNull((p.getOrNull(0) as? JsonPrimitive)?.doubleOrNull?.toInt() ?: -1).orEmpty().map { (group, rules) ->
        group to rules.map { r ->
            val code = codes.getOrNull(at++) ?: 'n'
            val field = card[jsString(copies[jsString(r.rule["param"])])] ?: JsonNull
            val v = if (code in OWN) value() else if (code in COPIED) field else JsonArray(listOf(field, value()))
            val passed = if (code in "tTx") JsonPrimitive(true) else if (code in "nNz") JsonNull else JsonPrimitive(false)
            LinkedHashMap(r.rule).apply { put("value", v); put("passed", passed); r.optional.forEach { put(it, value()) } }
        }
    }
}

// ── The two tab rows over the list, and a reader's own choice ──

val AG_TIERS = listOf("Balanced + Strong", "Balanced", "Strong", "No tier", "ALL")
val AG_POINTS = listOf("ALL", "8-7", "6-5", "<5")

/** v1 `tierPass`: the tier is the scan's, the sliders never move it. [tier] is a place in [AG_TIERS]. */
fun tierPass(c: JsonObject, tier: Int): Boolean {
    val own = c.num("tier")?.toInt()
    return when (tier) { 0 -> own == 3 || own == 2; 1 -> own == 3; 2 -> own == 2; 3 -> own != 3 && own != 2; else -> true }
}

/** v1 `pointBucket`, as a place in [AG_POINTS]. */
fun pointsPass(points: Int, at: Int): Boolean = at == 0 || at == (if (points >= 7) 1 else if (points >= 5) 2 else 3)

/** A saved set, kept only for what this board has; the web and the phone save the same keys and numbers. */
fun agClean(raw: JsonElement?): Map<String, Double>? {
    val from = raw as? JsonObject ?: return null
    val out = LinkedHashMap<String, Double>()
    AG_SLIDERS.forEach { s -> from.num(s.id)?.let { out[s.id] = it } }
    AG_TOGGLES.keys.forEach { id -> from.num(id)?.takeIf { it == 0.0 || it == 1.0 }?.let { out[id] = it } }
    listOf("tier" to AG_TIERS, "points" to AG_POINTS).forEach { (id, tabs) ->
        from.num(id)?.takeIf { it % 1 == 0.0 && it.toInt() in tabs.indices }?.let { out[id] = it }
    }
    return out.ifEmpty { null }
}

/** What the reader sees now: the scan's start with their own choice over it. [set] is null until the scan's is known. */
class AgAt(val set: Map<String, Double>?, val tier: Int, val points: Int)

/** Cards scored before the tiers have none, so the board then opens on every card (v1 `tier_default`). */
fun agStart(head: JsonObject?): Map<String, Double> =
    agThresholds(head).orEmpty() + mapOf("tier" to (if (head?.truthy("old_rows") == true) AG_TIERS.lastIndex else 0).toDouble(), "points" to 0.0)

fun agAt(head: JsonObject?, own: Map<String, Double>?): AgAt {
    val now = agStart(head) + own.orEmpty()
    return AgAt(agThresholds(head)?.let { now - "tier" - "points" }, now.getValue("tier").toInt(), now.getValue("points").toInt())
}

/** [now] without what equals the board's start, so a later scan's thresholds still come through; null for nothing left. */
fun agOwn(now: Map<String, Double>, head: JsonObject?): Map<String, Double>? =
    agStart(head).let { start -> now.filter { (id, v) -> start[id] != v } }.ifEmpty { null }

// ── The table's cells ──

private val TIER_NAMES = mapOf(3 to "Balanced", 2 to "Strong")

/** v1's `runway`: 999 is the scan's word for a company that funds itself. */
private fun runwayText(v: Double) = if (v >= 999) "self-funded" else "${fixed(v, 1)}y"

/** `6/8` in the points column and `2/3` in a signal's: what the cell draws, which is not the number it sorts by. */
private fun outOf(c: JsonObject, key: String): String {
    val totals = c.arr("totals").map { (it as? JsonPrimitive)?.doubleOrNull?.toInt() ?: 0 }
    return "${c.whole(key)}/${if (key == POINTS) totals.sum() else totals.getOrElse(SIGNAL_KEYS.indexOf(key)) { 0 }}"
}

/** The cells v1 writes in its own form. */
fun agText(col: ScreenColumn, c: JsonObject): String? = when (col.key) {
    "tier" -> TIER_NAMES[c.num("tier")?.toInt()] ?: ""
    "price" -> c.num("price")?.let { "$" + fixed(it, 2) } ?: ""
    "runway_years" -> c.num("runway_years")?.let(::runwayText) ?: ""
    in COUNTED -> outOf(c, col.key)
    else -> null
}

private const val POINTS = "total_points"
/** The columns that follow the thresholds. */
private val COUNTED = SIGNAL_KEYS + POINTS
private const val AT = "_at"   // the thresholds a card was counted at, kept on its payload for the sheet

/** The payload with the score's numbers, which its columns print and sort by, and the thresholds [at] for the sheet. */
private fun counted(c: JsonObject, s: AgScore, at: JsonObject?): JsonObject = JsonObject(
    LinkedHashMap(c).apply {
        SIGNAL_KEYS.forEachIndexed { g, key -> put(key, JsonPrimitive(s.passed[g])) }
        put(POINTS, JsonPrimitive(s.points))
        put(AT, at ?: JsonNull)
    },
)

private fun recounted(r: ScreenRow, s: AgScore, at: JsonObject?): ScreenRow {
    val c = counted(r.payload, s, at)
    fun again(lines: List<Line>) = lines.map { if (it.key in COUNTED) it.copy(value = outOf(c, it.key)) else it }
    return r.copy(payload = c, face = again(r.face), lines = again(r.lines), gates = r.gates.zip(SIGNAL_KEYS) { _, key -> signalChip(c, key) })
}

/** A signal's chip, `G 2/3`: green with two passes. */
private fun signalChip(c: JsonObject, key: String) = GateChip("${key.take(1).uppercase()} ${outOf(c, key)}", signalState(c, key))
fun signalState(c: JsonObject, key: String) = if (c.whole(key) >= 2) "pass" else "off"

/** v1 counts every card again on each change, and never moves its tier or its place. */
fun agCount(rows: List<ScreenRow>, head: JsonObject?, own: Map<String, Double>?): Tuned {
    val at = agAt(head, own)
    val said = at.set?.let { t -> JsonObject(t.mapValues { (_, v) -> JsonPrimitive(v) }) }
    val scores = rows.map { agScore(it.payload, at.set) }
    return Tuned(
        rows.zip(scores) { r, s -> recounted(r, s, said) },
        shows = { r -> tierPass(r.payload, at.tier) && pointsPass(r.payload.whole(POINTS), at.points) },
        tiles = agTiles(head, rows.map { it.payload }, scores),
    )
}

// ── The detail sheet ──

val AG_SECTIONS = listOf("Identity", "Metrics", "Filings", "Signals", "Flags", "Institutional")

/** v1 `focusLabel`: the industry (or the sector) and the first theme. */
fun focusLabel(c: JsonObject): String =
    listOf(c.str("industry") ?: c.str("sector") ?: "", c.words("themes").firstOrNull() ?: "").filter { it.isNotEmpty() }.joinToString("/")

/** v1 `fmtDate`: the reader's own day. */
fun earningsText(c: JsonObject, zone: ZoneId = ZoneId.systemDefault()): String? {
    val day = Instant.ofEpochSecond((c.num("earnings_date") ?: return null).toLong()).atZone(zone)
    return "Earnings ${day.month.getDisplayName(TextStyle.SHORT, Locale.US)} ${day.dayOfMonth}"
}

private const val HIRING_TIP = "Certified H-1B applications (US Department of Labor): applications, not hires"

class Hiring(val value: String, val change: String?, val up: Boolean, val title: String)

/** v1 `hiringTile`; null where v1 draws none. */
fun hiring(c: JsonObject): Hiring? {
    val e = c["hiring"] ?: return null
    val h = e as? JsonObject ?: return Hiring(DASH, null, true, "$HIRING_TIP. None found for this company")
    val count = h.num("count") ?: 0.0
    val change = h.num("before")?.takeIf { it != 0.0 }?.let { Math.round((count / it - 1) * 1000) / 10.0 }
    return Hiring(
        "%,d".format(Locale.US, count.toLong()), change?.let { "${pts(it)}%" }, change == null || change >= 0,
        "$HIRING_TIP. Four quarters to ${h.shown("to")}, change against the same four quarters a year earlier. Not part of the score",
    )
}

/** v1 `provHtml`: the filings the card read; null until the card's part is in. */
fun filings(d: JsonObject?): String? {
    if (d == null) return null
    val pe = asObj(d["period_ends"])
    fun day(e: JsonElement?) = jsString(e)?.ifEmpty { null } ?: "n/a"
    fun fy(key: String) = d.shown(key).let { if (it.isEmpty()) "FY n/a" else "FY$it" }
    val rev = pe.arr("revenue").let { r -> List(3) { day(r.getOrNull(it)) } }
    val years = if (pe.str("basis") == "TTM") "TTM to ${rev[0]} vs TTM to ${rev[1]}" else "${fy("anchor_fy")} vs ${fy("prior_fy")}"
    return "$years · revenue ${rev.joinToString(" · ")} · balance sheet ${day(pe["balance_sheet"])} · cash flow ${day(pe["cash_flow"])} · price ${day(pe["price_bar"])}"
}

const val NOT_COMPARABLE_TEXT = "Financial Services and Real Estate are not compared on revenue, margin and free cash flow: no tier"

/** One card's sheet. */
class AgRail(
    val chips: List<String>, val identity: List<String>, val metrics: List<Pair<String, String>>, val hiring: Hiring?, val filings: String?,
    /** `✓ Survival / Runway · 2/3 of 2 known`, a signal ticked with two passes (v1 `sigHtml`). */
    val signals: List<Pair<Boolean, String>>,
    val notComparable: Boolean, val breakthrough: Boolean, val dilution: String?, val checks: String?, val holders: Holders?,
)

class Holders(val title: String?, val verdict: String, val state: String, val rows: List<Pair<String, String>>)

/** v1 `shares`: counts of shares, never dollars. */
private fun shares(v: Double?) = if (v == null) DASH else usd(v, "")

/** v1 `instTable`; null while the card's part is not in, and for a company with no 13F holder count. */
fun holders(d: JsonObject?): Holders? {
    if (d == null || d.num("inst_holders") == null) return null
    val quarters = asObj(d["period_ends"]).arr("inst_13f").map { jsString(it)?.ifEmpty { null } }
    fun n(k: String) = d.num(k) ?: 0.0
    val names = n("inst_new") - n("inst_exited")
    val flow = n("inst_buy_flow") - n("inst_sell_flow")
    val (verdict, state) = when {
        names > 0 && flow > 0 -> "Accumulating" to "pass"
        names < 0 && flow < 0 -> "Distributing" to "fail"
        else -> "Mixed" to "unknown"
    }
    val held = d.num("inst_ownership_pct")
    return Holders(
        quarters.getOrNull(0)?.let { "13F $it" }, verdict, state,
        listOf(
            // Above 100% is a share base mismatch (a reverse split), not a holding to read.
            "Held" to if (held == null) DASH else if (held > 1) "check: above 100% of shares out" else "${fmtPct(held)} of shares out",
            "Holders" to d.shown("inst_holders"),
            "New / Exited" to "+${jsString(JsonPrimitive(n("inst_new")))} / -${jsString(JsonPrimitive(n("inst_exited")))}",
            "Buy / Sell (shares)" to "${shares(d.num("inst_buy_flow"))} / ${shares(d.num("inst_sell_flow"))}",
            "Shares QoQ" + (quarters.getOrNull(1)?.let { " (vs $it)" } ?: "") to (d.num("inst_shares_delta_pct")?.let { "${pts(it * 100)}%" } ?: DASH),
        ),
    )
}

fun signalLines(s: AgScore, head: JsonObject?): List<Pair<Boolean, String>> = SIGNAL_KEYS.mapIndexed { g, key ->
    val on = s.passed[g] >= 2
    val known = if (s.known[g] == s.total[g]) "" else " of ${s.known[g]} known"
    on to "${if (on) "✓" else "✗"} ${head?.obj("signal_names")?.str(key) ?: SIGNAL_NAMES[key]} · ${s.passed[g]}/${s.total[g]}$known"
}

/** The sheet of [c], a row [counted] at the reader's thresholds; [d] is its entry in the detail part, null until that is in. */
fun agRail(c: JsonObject, d: JsonObject?, head: JsonObject?): AgRail {
    val t = c.obj(AT)?.let { at -> at.keys.associateWith { at.num(it) ?: 0.0 } }
    val s = agScore(c, t)
    val flags = c.words("flags")
    val checks = flags.filter { it != "sector_not_comparable" }.map { head?.obj("flag_text")?.str(it) ?: it }
    val dilution = d?.num("dilution_yoy")
    return AgRail(
        chips = listOfNotNull(c.str("sector")) + c.words("index"),
        identity = listOfNotNull(focusLabel(c).ifEmpty { null }, earningsText(c)),
        metrics = listOf("P/S" to (c.num("ps_ratio")?.let { fixed(it, 2) } ?: DASH), "R&D / Rev" to (c.num("rd_intensity")?.let(::fmtPct) ?: DASH)),
        hiring = hiring(c),
        filings = filings(d),
        signals = signalLines(s, head),
        notComparable = "sector_not_comparable" in flags,
        breakthrough = s.breakthrough,
        dilution = if (t != null && dilution != null && dilution > t.getValue("dilution")) "WARNING: High dilution (${fmtPct(dilution)} shares)" else null,
        checks = if (checks.isEmpty()) null else "Data checks: ${checks.joinToString(" · ")}",
        holders = holders(d),
    )
}

// ── The SCAN panel, the problems and the fold ──

/** v1's eight tiles in v1's order, over every card, not over the filtered list. */
fun agTiles(head: JsonObject?, rows: List<JsonObject>, scores: List<AgScore>): List<Tile> {
    fun tier(n: Int) = "${rows.count { tierPass(it, n) }}"
    fun points(at: Int) = "${scores.count { pointsPass(it.points, at) }}"
    val scored = head?.obj("scored")
    val universe = head?.let { h -> h.num("universe_total")?.takeIf { it != 0.0 }?.toInt() ?: h.obj("summary")?.whole("scanned") ?: 0 }
    return listOf(
        if (scored != null) Tile("Scored", scored.shown("scored"), "of ${scored.shown("screened")} screened · ${scored.shown("universe")} in universe")
        else Tile("Scanned Universe", universe?.toString() ?: DASH, "all market caps"),
        Tile("Balanced", tier(1), "3 strong signals"),
        Tile("Strong", tier(2), "2 strong signals"),
        Tile("8-7 pts", points(1), "7 points or more"),
        Tile("6-5 pts", points(2), "5-6 points"),
        Tile("<5 pts", points(3), "0-4 points"),
        Tile("Themed", "${rows.count { it.words("themes").isNotEmpty() }}", "any pinned theme of the rotation map"),
        Tile("Technological Breakthrough", if (agThresholds(head) == null) DASH else "${scores.count { it.breakthrough }}", "High R&D intensity"),
    )
}

/** The amber lines: provider health and v1's QA line. */
fun agProblems(head: JsonObject?): List<String> {
    val s = head?.obj("summary")
    val errors = s?.whole("score_errors") ?: 0
    val kinds = s?.obj("score_error_types").orEmpty().toSortedMap().entries.joinToString(", ") { (k, v) -> "$k x${jsString(v)}" }
    return listOfNotNull(
        head?.obj("provider_health")?.let(::providerHealth),
        if (errors != 0) "QA: $errors ticker(s) could not be scored ($kinds); see the log." else null,
    )
}

const val AG_SUB_LINE = "Asymmetric Growth Hunter. Asymmetric growth hunt: 3 signals (accelerated growth, survival, momentum)"

/** v1's status line: the last sync, and the session the prices are of. */
fun syncLine(head: JsonObject?): String? = head?.let { h ->
    listOfNotNull("Last sync: ${h.shown("last_sync")} EOD", h.str("data_as_of")?.let { "Prices: session $it" }).joinToString(" · ")
}

/** The fold's paragraphs in the web's order; the methodology table is one line a row on the phone. */
fun agAbout(head: JsonObject?): List<String> {
    var section = ""
    val methodology = head?.arr("methodology").orEmpty().map(::asObj).map { r ->
        section = r.str("section") ?: section   // a row without one belongs to the section above it
        "$section · ${r.shown("signal")}: ${r.shown("criteria")}"
    }
    return listOfNotNull(AG_SUB_LINE, provenance(head), syncLine(head)) + funnelRows(head).map(::funnelLine) + methodology +
        listOfNotNull(head?.str("methodology_note"), head?.str("help"), DISCLAIMER)
}

const val AG_NO_MATCH_TEXT = "No companies could be scored from the stored data. Press Fetch to load the per-ticker inputs."
const val AG_NO_FILTER_MATCH_TEXT = "No companies match the current filters."

/** Shorter than the web's: the footer line holds two lines, and the help panel says the disclaimer. */
fun agFooter(shown: Int, total: Int, asof: String?, nowMs: Long, runId: String, zone: ZoneId = ZoneId.systemDefault()): String =
    "$shown of $total candidates · SEC EDGAR filings · prices store · SEC Form 13F · " +
        "${whenText(asof, nowMs, zone)} · build ${runId.take(8)}"
