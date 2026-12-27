package com.revenuechaser.v2.ui

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.log10
import kotlin.math.pow

/*
 * "Moves around earnings" (avo, 26 Dec 2026, C47), the twin of the web's `v2/web/src/earnings/around.ts`: the answer of
 * `/api/earnings/v2/around` (`module_earnings_radar/around.py`) and the words, lines and scale the panel draws of it. Every move
 * and average is the server's; no rule and no score reads any of this. `EarnAroundTest` holds the words to the web's.
 */

fun earnAroundPath(ticker: String) = "api/v1/proxy/api/earnings/v2/around?ticker=$ticker"

private val NOTHING = JsonObject(emptyMap())
private fun figures(e: JsonElement?): List<Double?>? = (e as? JsonArray)?.map(::numOf)
private fun JsonObject.txt(key: String) = textOf(this[key])

/** The company's own move ([own]) or that move less its sector fund's. */
class EaView(o: JsonObject) { val line = figures(o["line"]); val moves = figures(o["moves"]).orEmpty() }
class EaReport(o: JsonObject) {
    val day = o.txt("day"); val known = o.truthy("known"); val unsure = o.txt("unsure"); val also = o.texts("also")
    val eps = o.num("eps"); val est = o.num("est"); val beat = o.txt("beat").toBooleanStrictOrNull()
    val counts = o.truthy("counts")
    /** The EPS numbers below this report are of another kind than the ones above it. */
    val cut = o.truthy("cut")
    private val own = EaView(o.obj("own") ?: NOTHING)
    private val rel = o.obj("rel")?.let(::EaView)
    fun view(sector: Boolean) = if (sector) rel else own
}
/** [partial]: the place from which fewer reports stand behind the average. */
class EaMean(o: JsonObject) { val n = o.num("n")?.toInt() ?: 0; val line = figures(o["line"]); val partial = o.num("partial")?.toInt() }
class EaAverages(o: JsonObject) {
    val all = EaMean(o.obj("all") ?: NOTHING); val beat = EaMean(o.obj("beat") ?: NOTHING); val not = EaMean(o.obj("not") ?: NOTHING)
    val mean = figures(o["mean"]).orEmpty()
    /** How many of how many stood higher, a pair to a column. */
    val rose = o.arr("rose").map { pair -> figures(pair).orEmpty().map { it?.toInt() ?: 0 } }.map { (it.getOrNull(0) ?: 0) to (it.getOrNull(1) ?: 0) }
}
class EaComing(o: JsonObject) {
    val day = o.txt("day"); val out = o.truthy("out")
    private val own = o.obj("own")?.let(::EaView)
    private val rel = o.obj("rel")?.let(::EaView)
    fun view(sector: Boolean) = if (sector) rel else own
}
class EaImplied(o: JsonObject) { val pct = o.num("pct") ?: 0.0; val up = o.num("up") ?: 0.0; val down = o.num("down") ?: 0.0 }
class EaAnswer(o: JsonObject) {
    private fun ints(o: JsonObject, key: String) = figures(o[key]).orEmpty().map { it?.toInt() ?: 0 }
    val days = ints(o, "days"); val before = ints(o, "before"); val after = ints(o, "after")
    val needs = o.num("needs")?.toInt() ?: 0; val sideNeeds = o.num("side_needs")?.toInt() ?: 0
    val asof = o.txt("asof"); val none = o.txt("none"); val why = o.txt("why")
    /** The sector fund and its sector's name; null when none can be read. */
    val sector = o.obj("sector")?.let { it.txt("fund") to it.txt("name") }
    val reports = o.objects("reports").map(::EaReport)
    val implied = o.obj("implied")?.let(::EaImplied)
    val coming = o.obj("coming")?.let(::EaComing)
    private val windows = o.obj("windows").orEmpty().mapValues { (_, w) -> (w as? JsonObject).orEmpty().mapValues { (_, a) -> EaAverages(a as? JsonObject ?: NOTHING) } }
    fun averages(window: Int, sector: Boolean) = windows["$window"]?.get(if (sector) "rel" else "own") ?: EaAverages(NOTHING)
}

/** One read: the answer, or why there is none. */
class EaRead(val answer: EaAnswer? = null, val failed: String = "") {
    /** What stands in place of the panel; empty when there is one to draw. */
    val instead = if (answer == null) "Moves around earnings could not be read: ${failed.removeSuffix(".")}." else if (answer.reports.isEmpty()) answer.none else ""
}
fun parseAround(code: Int, body: String): EaRead {
    val o = runCatching { Json.parseToJsonElement(body).jsonObject }.getOrNull()
    if (code in 200..299 && o != null && o["reports"] is JsonArray) return EaRead(EaAnswer(o))
    return EaRead(failed = listOf("error", "detail").firstNotNullOfOrNull { key -> o?.txt(key)?.ifEmpty { null } } ?: "HTTP $code")
}

// ── the words ──

const val EA_READING = "Reading the stored prices…"
const val EA_NO_FUND = "No sector fund can be read for this company."
const val EA_NO_LINE = "No line can be drawn: the stored prices do not reach four weeks before a report."
const val EA_CUT = "Below the amber line the EPS numbers are of another kind than above it."
const val EA_PAST_ONLY = "Past moves only. No weight in the score."
private val MONTHS = listOf("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
fun eaDay(iso: String): String = MONTHS.getOrNull((iso.drop(5).take(2).toIntOrNull() ?: 0) - 1)?.let { "${iso.drop(8).take(2).toIntOrNull()} $it ${iso.take(4)}" } ?: iso
/** A ratio as "+4.2"; the unit stands in the head of the table and on the axis. */
fun eaPoints(v: Double?): String {
    val said = fixed((v ?: return "—") * 100, 1)
    return if (said.toDouble() > 0) "+$said" else if (said.toDouble() == 0.0) "0.0" else said
}
fun eaPercent(v: Double?) = if (v == null) "—" else "${eaPoints(v)}%"
fun eaTone(v: Double?) = when (eaPoints(v).first()) { '+' -> "pos"; '-' -> "neg"; else -> "" }
private fun count(n: Int) = "$n report${if (n == 1) "" else "s"}"

/** What a report brought, in the numbers of its own row: the surprise is never summed over rows, whose EPS can be of two kinds (#2777). */
fun eaEps(r: EaReport): String {
    val eps = r.eps ?: return "EPS not stored"
    val est = r.est ?: return "no estimate stored"
    if (eps == est) return "met the estimate"
    val by = fixed(abs(eps - est), 2)
    return "${if (r.beat == true) "beat" else "missed"} by $${if (by == "0.00") fixed(abs(eps - est), 3) else by}"
}
fun eaEpsTone(r: EaReport) = if (r.beat == true) "pos" else if (r.beat == false && r.eps != r.est) "neg" else ""

/** Why a report's row differs from the others: its hour, its day, its prices. */
fun eaNotes(r: EaReport): List<String> = listOfNotNull(
    "hour not known".takeIf { !r.known },
    "these weeks also hold the report of ${r.also.joinToString(" and ", transform = ::eaDay)}".takeIf { r.also.isNotEmpty() },
    "another source says ${eaDay(r.unsure)}: not in the averages".takeIf { r.unsure.isNotEmpty() },
    "no price from four weeks before: not in the averages".takeIf { r.view(false)?.line == null },
)

/** "4 weeks before", "the last close before the report", "1 day after". */
fun eaWhen(day: Int): String {
    if (day == 0) return "the last close before the report"
    val n = abs(day)
    return "${if (n % 5 == 0) "${n / 5} week${if (n == 5) "" else "s"}" else "$n day${if (n == 1) "" else "s"}"} ${if (day < 0) "before" else "after"}"
}
fun eaColumn(n: Int) = "${if (n < 0) "-" else "+"}${if (n == 1) "1d" else "${abs(n) / 5}w"}"

// ── what is drawn ──

/** A strong line of the drawing; [tone] is "pos", "neg" or "" for the one average. */
class EaStrong(val name: String, val tone: String, val mean: EaMean)

/** The panel of one choice: the past reports, the one that stands out (the coming report, else the newest), the averages, the words. */
class EaPanel(val a: EaAnswer, window: Int, sector: Boolean, val split: Boolean) {
    val sector = sector && a.sector != null
    val past = a.reports.take(window)
    val averages = a.averages(window, this.sector)
    private val newest = past.firstOrNull()
    val leadName = a.coming?.let { "${if (it.out) "Report just out" else "Coming report"}, ${eaDay(it.day)}" } ?: "Newest report, ${eaDay(newest?.day.orEmpty())}"
    val lead = if (a.coming != null) a.coming.view(this.sector)?.line else newest?.view(this.sector)?.line
    val others = (if (a.coming == null) past.drop(1) else past).mapNotNull { it.view(this.sector)?.line }
    val strong = if (split) listOf(EaStrong("Beat", "pos", averages.beat), EaStrong("Did not beat", "neg", averages.not)) else listOf(EaStrong("Average", "", averages.all))
    /** The options price the company's own move, so there is none against the sector. */
    val priced = a.implied.takeIf { !this.sector }
    private val averaged = past.filter { it.counts && it.view(this.sector)?.line != null }

    /** Each name of the legend with its count. */
    fun valueOf(s: EaStrong): String {
        val met = averaged.count { it.eps != null && it.eps == it.est }
        return count(s.mean.n) + if (s.tone == "neg" && met > 0) ", $met met" else ""
    }
    val pricedName = priced?.let { "Options priced ±${fixed(it.pct * 100, 1)}%" }.orEmpty()
    val amber = averaged.count { !it.known }.let { if (it == 0) "" else "Hour not known for $it of ${count(averaged.size)}: their +1d holds two sessions, the report day and the next." }
    /** The table's first and last figure after the report, in words. */
    val sentence = if (averages.mean.getOrNull(a.before.size) == null) "" else listOf("one day" to a.before.size, "four weeks" to averages.mean.lastIndex).mapNotNull { (time, i) ->
        val (up, n) = averages.rose.getOrNull(i) ?: return@mapNotNull null
        averages.mean[i]?.let { v -> "$time later $up of $n stood higher, ${eaPercent(v)} on average" }
    }.joinToString("; ", if (this.sector) "Against the sector after the report: " else "After the report: ", ".")
    val short = strong.filter { it.mean.line == null }.map { "${it.name}: ${count(it.mean.n)}, an average needs ${if (split) a.sideNeeds else a.needs}." }
    val foot = listOfNotNull(
        a.sector?.takeIf { this.sector }?.let { (fund, name) -> "The company's move minus the move of $fund ($name) over the same days." },
        "Each line starts at 0 four weeks before its report. Splits are taken out, dividends are not.",
        a.asof.ifEmpty { null }?.let { "Prices to ${eaDay(it)}." },
        priced?.let { "The shaded move is for the report alone, as far down as up." },
    ).joinToString(" ")
    val sumHead = "Average of ${averages.all.n}, and how many ${if (this.sector) "did better" else "rose"}"
    /** A cut under the last report shown has nothing below it. */
    fun cutUnder(i: Int) = past[i].cut && i < past.lastIndex
}

class EaScale(val lo: Double, val hi: Double, val ticks: List<Double>)
/** Round steps of 1, 2 or 5 over every value drawn, 0 always among them. */
fun eaScale(values: List<Double>): EaScale {
    val min = minOf(0.0, values.minOrNull() ?: 0.0)
    val max = maxOf(0.0, values.maxOrNull() ?: 0.0)
    val wide = maxOf(max - min, 0.02) * 1.08
    val raw = wide / 5
    val size = 10.0.pow(floor(log10(raw)))
    val by = (listOf(1, 2, 5).firstOrNull { raw / size <= it } ?: 10) * size
    val spare = (wide - (max - min)) / 2
    return EaScale(min - spare, max + spare, (ceil((min - spare) / by).toInt()..floor((max + spare) / by).toInt()).map { it * by })
}

/** Two end figures closer than [room] are moved away from each other. */
fun eaApart(ys: List<Float>, room: Float): List<Float> {
    if (ys.size != 2 || abs(ys[0] - ys[1]) >= room) return ys
    val middle = (ys[0] + ys[1]) / 2
    val up = if (ys[0] <= ys[1]) -room / 2 else room / 2
    return listOf(middle + up, middle - up)
}
