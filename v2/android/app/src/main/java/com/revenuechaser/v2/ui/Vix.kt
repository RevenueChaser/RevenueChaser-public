package com.revenuechaser.v2.ui

import kotlinx.serialization.json.JsonObject
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.math.abs

/*
 * The VIX board as the phone draws it, the twin of the web's `v2/web/src/vix/`: the envelope of `module_vix/report.py`, and the
 * charts and sentences made of it. Pure. `VixTest` reads the web's own sample.
 */

const val VIX_BOARD = "module_vix"
private const val GREEKS_NOTE = "Greeks are indicative: ThetaData computes VIX option greeks on the VIX spot, not on each expiry's VIX future."

class VixExpiry(o: JsonObject) {
    val expiry = o.str("expiry") ?: ""
    val dte = o.num("dte_days")?.toInt() ?: 0
    /** The session before did not hold this expiry, so there is nothing to compare. */
    val new = o.truthy("new_expiry")
    val callTotal = o.num("call_oi_total")
    val putTotal = o.num("put_oi_total")
    private val every = o.arr("strikes").map(::numOf)
    val strikes = every.filterNotNull()
    val calls = beside(o, "call_oi")
    val puts = beside(o, "put_oi")
    val callChange = beside(o, "call_oi_change")
    val putChange = beside(o, "put_oi_change")

    /** The figures of the strikes that can be drawn, one for each. */
    private fun beside(o: JsonObject, key: String) = o.arr(key).map(::numOf).let { all -> every.indices.filter { every[it] != null }.map(all::getOrNull) }
}
class VixTerm(o: JsonObject) {
    val expiry = o.str("expiry") ?: ""
    val dte = o.num("dte_days")?.toInt() ?: 0
    /** In per cent; the payload has a fraction. */
    val iv = o.num("atm_iv")?.times(100)
    val calls = o.num("call_oi")
    val puts = o.num("put_oi")
}
class VixRun(root: JsonObject) {
    private val d = root.obj("data")!!
    private val history = d.obj("history") ?: JsonObject(emptyMap())
    val runId = root.str("run_id") ?: ""
    val asof = root.str("data_asof")
    /** Null: no chain is stored yet. */
    val session = d.str("session")
    /** The trading day whose close the open interest is of: ThetaData reports it one day late. */
    val oiDate = d.str("oi_date")
    val priorOiDate = d.str("prior_oi_date")
    val spot = d.num("spot")
    val greeks = d.str("greeks_note") ?: GREEKS_NOTE
    val expiries = d.obj("positioning")?.objects("expiries").orEmpty().map(::VixExpiry)
    val term = d.obj("term")?.objects("expiries").orEmpty().map(::VixTerm)
    val sessions = history.texts("sessions")
    val frontCalls = history.arr("front_call_oi").map(::numOf)
    val closes = history.arr("vix_close").map(::numOf)
}
fun parseVix(body: ByteArray): VixRun? = VixRun(json.parseToJsonElement(body.decodeToString()) as JsonObject)

// ── words ──

private val DAY = DateTimeFormatter.ofPattern("d MMM", Locale.US)
/** `23 Dec`. */
fun vixDay(expiry: String): String = runCatching { LocalDate.parse(expiry.take(10)).format(DAY) }.getOrDefault(expiry)
fun vixExpiryLabel(expiry: String, dte: Int) = "${vixDay(expiry)} · ${dte}d"
private fun count(v: Double?) = v?.let { fixed(it, 0, grouped = true) } ?: DASH
private fun signedCount(v: Double) = (if (v > 0) "+" else "") + count(v)
private fun price(v: Double?) = v?.let { fixed(it, if (abs(it) < 1) 4 else 2, grouped = true) } ?: DASH
private fun iv(v: Double?) = v?.let { "${fixed(it, 1)}%" } ?: DASH
private fun strike(v: Double) = if (v == Math.floor(v)) "${v.toLong()}" else "$v"

fun vixHeadline(r: VixRun) = "VIX ${price(r.spot)} · session ${r.session ?: DASH} · open interest at the close of ${r.oiDate ?: DASH}"

/** Where [x] sits on an axis of ascending [values], as an index; null outside of them. */
fun vixIndex(values: List<Double>, x: Double): Double? {
    val i = values.indexOfFirst { it >= x }
    return if (i < 0) null else if (values[i] == x) i.toDouble() else if (i == 0) null else i - 1 + (x - values[i - 1]) / (values[i] - values[i - 1])
}

// ── the panels ──

/** One panel: [chart], or [none], the sentence that stands in its place; [says] is under it. */
class VixPanel(val title: String, val about: String, val chart: F13Panel?, val none: String?, val says: String?)

private fun negate(values: List<Double?>) = values.map { v -> v?.let { if (it == 0.0) 0.0 else -it } }

fun vixPositioning(r: VixRun, e: VixExpiry): List<VixPanel> {
    val name = vixDay(e.expiry)
    val labels = e.strikes.map(::strike)
    val at = r.spot?.let { s -> vixIndex(e.strikes, s)?.let { it to "VIX ${price(s)}" } }
    fun bars(title: String, names: Pair<String, String>, calls: List<Double?>, puts: List<Double?>, mirrored: Boolean, method: String) =
        F13Panel(title, names.first, true, labels, calls, null, 0, method, listOf(names.second to puts), across = F13Across(marker = at, mirrored = mirrored, unit = "Strike "))
    val oi = "Open interest by strike"
    val change = "Change in open interest since ${r.priorOiDate ?: DASH}"
    return listOf(
        VixPanel(
            oi, "Calls and puts held per strike for the chosen expiry at the session close. Calls above the line, puts below; VIX and VIXW summed at each strike.",
            if (e.strikes.isEmpty()) null else bars(oi, "Calls" to "Puts", e.calls, negate(e.puts), true, "Open interest per strike for the $name expiry at the close of ${r.oiDate ?: DASH} (ThetaData reports open interest one trading day late)."),
            "No open interest at any strike of this expiry.", "Calls ${count(e.callTotal)} · Puts ${count(e.putTotal)} contracts.",
        ),
        VixPanel(
            change, "Day-over-day change in open interest per strike for the chosen expiry. A strike the prior session did not list counts as zero there; a new expiry has no comparison.",
            if (e.new || e.strikes.isEmpty()) null
            else bars(change, "Calls Δ" to "Puts Δ", e.callChange, e.putChange, false, "${r.oiDate ?: DASH} against ${r.priorOiDate ?: DASH}; a bar above the line is contracts added, below the line contracts closed. VIX and VIXW summed."),
            if (e.new) "New expiry: no prior session to compare." else "No open interest on either session: nothing to compare.",
            if (e.new || e.strikes.isEmpty()) null else "Net change: Calls ${signedCount(e.callChange.sumOf { it ?: 0.0 })} · Puts ${signedCount(e.putChange.sumOf { it ?: 0.0 })} contracts.",
        ),
    )
}

fun vixTerm(r: VixRun): List<VixPanel> {
    val near = r.term.firstOrNull()
    val far = r.term.lastOrNull { it.iv != null }
    val farText = if (far == null || far === near) "" else " · ${if (far === r.term.last()) "farthest expiry" else "farthest expiry with an IV"} ${vixDay(far.expiry)}: ${iv(far.iv)}"
    val lastClose = r.closes.indexOfLast { it != null }
    val byExpiry = if (near == null) emptyList() else {
        val days = r.term.map { it.dte.toDouble() }
        val title = "ATM implied volatility by expiry"
        val oi = "Open interest by expiry"
        listOf(
            VixPanel(
                title, "At-the-money implied volatility for every expiry, against days to expiry.",
                F13Panel(
                    title, "ATM IV", false, r.term.map { vixExpiryLabel(it.expiry, it.dte) }, r.term.map { it.iv }, null, 1, "IV at the strike nearest the expiry's own forward, from the call and put quotes at the close; no value where those quotes are missing or too wide.", unit = F13Unit.Percent,
                    across = F13Across(at = days, ticks = listOf(days.first(), (days.first() + days.last()) / 2, days.last()).distinct().map { "${Math.round(it)}d" }, names = true),
                ),
                null, "Front expiry ${vixDay(near.expiry)}: ATM IV ${iv(near.iv)}$farText.",
            ),
            VixPanel(
                oi, "Calls and puts held per expiry at the session close.",
                F13Panel(
                    oi, "Calls", true, r.term.map { vixDay(it.expiry) }, r.term.map { it.calls }, null, 0, "Calls above the line, puts below; one pair of bars per expiry, nearest first.", listOf("Puts" to negate(r.term.map { it.puts })),
                    across = F13Across(mirrored = true),
                ),
                null, "All expiries: Calls ${count(r.term.sumOf { it.calls ?: 0.0 })} · Puts ${count(r.term.sumOf { it.puts ?: 0.0 })} contracts.",
            ),
        )
    }
    if (r.sessions.isEmpty()) return byExpiry
    val front = "Front-month call open interest, 1 year"
    val close = "VIX close, 1 year"
    // A session stands at its date, as on the web: a holiday week is a wider step.
    val days = r.sessions.map { runCatching { LocalDate.parse(it).toEpochDay().toDouble() }.getOrNull() }
    val dated = if (null in days) null else F13Across(at = days.filterNotNull(), ticks = listOf(days.first()!!, (days.first()!! + days.last()!!) / 2, days.last()!!).distinct().map { "${LocalDate.ofEpochDay(it.toLong())}" })
    return byExpiry + listOf(
        VixPanel(
            front, "Front-month call open interest at each close over the last year.",
            F13Panel(front, "Front-month call OI", false, r.sessions, r.frontCalls, null, 0, "Front monthly expiry only, one point per session (ThetaData reports it as of the trading day before; weeklies left out: their open interest restarts every week).", across = dated),
            null, "Session ${r.sessions.last()}: front-month Calls ${count(r.frontCalls.getOrNull(r.sessions.lastIndex))} contracts.",
        ),
        VixPanel(
            close, "The VIX close at each session over the last year.", F13Panel(close, "VIX close", false, r.sessions, r.closes, null, 2, "One point per session; gaps where no close was stored.", across = dated),
            null, "Last close: VIX ${price(r.closes.getOrNull(lastClose))} on ${r.sessions.getOrNull(lastClose) ?: DASH}.",
        ),
    )
}
