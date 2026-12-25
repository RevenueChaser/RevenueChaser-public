package com.revenuechaser.v2.ui

import kotlinx.serialization.json.JsonObject
import java.math.BigDecimal
import java.math.RoundingMode
import java.text.DecimalFormat
import java.text.DecimalFormatSymbols
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.Locale
import kotlin.math.abs

/*
 * The Portfolio board as the phone draws it (#1818), the twin of the web's `v2/web/src/portfolio/data.ts`: what
 * `/api/portfolio/v2` answers, and how its figures read. Pure. `PortfolioTest` reads the web's own invented report.
 */

const val PF_BOARD = "module_portfolio"
fun portfolioPath(account: Int) = "api/v1/proxy/api/portfolio/v2" + if (account == 0) "" else "?account=$account"

class PfPosition(o: JsonObject) {
    val id = o.str("id") ?: ""
    val ticker = o.str("ticker")
    val symbol = o.str("symbol")
    val name = o.str("name")
    val etf = o.truthy("etf")
    val sector = o.str("sector") ?: ""
    /** The share an option is on; a share's own id. */
    val group = o.str("group") ?: id
    val underlying = o.str("underlying")
    val currency = o.str("currency") ?: ""
    val quantity = o.num("quantity") ?: 0.0
    /** Since the report before; null where there is none. */
    val moved = o.num("moved")
    val costPrice = o.num("cost_price")
    val price = o.num("price")
    val value = o.num("value") ?: 0.0
    val valueBase = o.num("value_base") ?: 0.0
    val share = o.num("share")
    val pnl = o.num("pnl")
    val pnlShare = o.num("pnl_share")
    val pnlBase = o.num("pnl_base")
    val strike = o.num("strike")
    val putCall = o.str("put_call")
    val expiry = o.str("expiry")
    val nextReport = o.str("next_report")
    val boards = o.texts("boards")
    val option get() = expiry != null && putCall != null
    val called get() = ticker ?: underlying ?: symbol ?: name ?: id
}
class PfReport(o: JsonObject) {
    /** Only in the invented report of the tests and the pictures; the dashboard never says it. */
    val sample = o.truthy("sample")
    val account = o.num("account")?.toInt() ?: 0
    val base = o.str("base")
    val day = o.str("day") ?: ""
    val readAtMs = ((o.num("read_at") ?: 0.0) * 1000).toLong()
    val value = o.num("value")
    val cash = o.num("cash")
    val cashShare = o.num("cash_share")
    val change = o.num("change")
    val changeSince = o.str("change_since")
    val pnl = o.num("pnl")
    val pnlShare = o.num("pnl_share")
    val movedSince = o.str("moved_since")
    val values = o.objects("values").mapNotNull { v -> v.num("v")?.let { (v.str("d") ?: "") to it } }
    val positions = o.objects("positions").map(::PfPosition)
    val sectors = o.objects("sectors").map { PfPart(it.str("sector") ?: "", it.num("share"), it.num("value") ?: 0.0) }
    val currencies = o.objects("currencies").map { PfPart(it.str("currency") ?: "", null, it.num("amount") ?: 0.0) }

    private val codes = (listOf(base ?: "") + positions.map { it.currency } + currencies.map { it.name }).filter { it.isNotEmpty() }.toSet()
    /** The sign of a currency, the code where two on the screen share one (`US$`, `C$`); a code is followed by a space. */
    fun symbol(code: String?): String {
        if (code.isNullOrEmpty()) return ""
        val sign = SIGNS[code] ?: return "$code "
        if (sign != "$" || codes.none { it != code && SIGNS[it] == "$" }) return sign
        return if (code == "USD") "US$" else "${code.take(1)}$"
    }
}
class PfPart(val name: String, val share: Double?, val amount: Double)
/** An answer: a [report], or the [message] of a board that has none yet. */
class PfAnswer(val report: PfReport?, val message: String, val warnings: List<String>, val accounts: List<String>)

fun parsePortfolio(body: ByteArray): PfAnswer {
    val o = json.parseToJsonElement(body.decodeToString()) as JsonObject
    check(o.truthy("ok") && "state" in o) { "the answer is not readable" }
    return PfAnswer(if (o.str("state") == "ok") PfReport(o) else null, o.str("message") ?: "", o.texts("warnings"), o.objects("accounts").map { it.str("name") ?: "" })
}

// ── number forms, the web's ──

private val SIGNS = mapOf("USD" to "$", "EUR" to "€", "GBP" to "£", "JPY" to "¥", "TRY" to "₺", "CAD" to "$", "AUD" to "$", "NZD" to "$", "HKD" to "$", "SGD" to "$")

private fun sign(v: Double, zero: Boolean, signed: Boolean) = if (zero) "" else if (v < 0) "-" else if (signed) "+" else ""

/** The size of a figure, rounded as it is written (`121.305` is `121.31`), as the web's `toLocaleString`. */
private fun written(v: Double, pattern: String): String =
    DecimalFormat(pattern, DecimalFormatSymbols(Locale.US)).apply { roundingMode = RoundingMode.HALF_UP }.format(BigDecimal.valueOf(abs(v)))

/** `-€1,200`: the sign, the currency, the figure. [signed] also writes the plus. */
fun pfMoney(v: Double?, symbol: String, digits: Int = 0, signed: Boolean = false): String {
    if (v == null) return DASH
    val text = written(v, "#,##0" + if (digits > 0) "." + "0".repeat(digits) else "")
    return sign(v, text.none { it in '1'..'9' }, signed) + symbol + text
}

/** A share of the account or a gain, `23.0%`. */
fun pfShare(v: Double?, signed: Boolean = false): String {
    if (v == null) return DASH
    val text = fixed(abs(v) * 100, 1)
    return sign(v, text == "0.0", signed) + text + "%"
}

/** A count of shares or contracts, with the fraction a fractional share has. */
fun pfCount(v: Double, signed: Boolean = false): String = sign(v, v == 0.0, signed) + written(v, "#,##0.####")

private val AMSTERDAM = ZoneId.of("Europe/Amsterdam")
private val WEEKDAY = DateTimeFormatter.ofPattern("EEE", Locale.US)
private val CLOCK = DateTimeFormatter.ofPattern("HH:mm", Locale.US)

fun pfDay(iso: String, nowMs: Long): String = asofText(iso, nowMs)
/** `Tue 22 Dec`. */
fun pfWeekday(iso: String, nowMs: Long): String = "${runCatching { LocalDate.parse(iso).format(WEEKDAY) }.getOrDefault("")} ${pfDay(iso, nowMs)}".trim()

/** Whole days from today in Amsterdam to a day; negative once it is past. */
fun pfDaysTo(iso: String, nowMs: Long): Int =
    runCatching { ChronoUnit.DAYS.between(Instant.ofEpochMilli(nowMs).atZone(AMSTERDAM).toLocalDate(), LocalDate.parse(iso)).toInt() }.getOrDefault(-1)
fun pfInDays(n: Int) = if (n < 0) "expired" else if (n == 0) "today" else if (n == 1) "1 day" else "$n days"

/** `200 Call · 15 Jan 2027`. */
fun pfContract(p: PfPosition, nowMs: Long): String {
    val side = when (p.putCall) { "C" -> "Call"; "P" -> "Put"; else -> p.putCall ?: "" }
    return listOf("${p.strike?.let { pfCount(it) } ?: ""} $side".trim(), p.expiry?.let { pfDay(it, nowMs) } ?: "").filter { it.isNotEmpty() }.joinToString(" · ")
}

/** The report's day, its age, and when it was read: a day is written before a time that is not today's. */
fun pfFooter(r: PfReport, nowMs: Long): String {
    val read = Instant.ofEpochMilli(r.readAtMs).atZone(AMSTERDAM)
    val today = read.toLocalDate() == Instant.ofEpochMilli(nowMs).atZone(AMSTERDAM).toLocalDate()
    val at = (if (today) "" else "${pfDay(read.toLocalDate().toString(), nowMs)} ") + read.format(CLOCK)
    return "IBKR Flex report · as of ${pfDay(r.day, nowMs)}${parseAsofMs(r.day)?.let { " · ${age(nowMs - it)}" } ?: ""} · read $at"
}

// ── the head ──

/** The option that expires first, from today on. */
fun pfNextExpiry(r: PfReport, nowMs: Long): PfPosition? = r.positions.filter { it.option && pfDaysTo(it.expiry!!, nowMs) >= 0 }.minByOrNull { it.expiry!! }

fun pfTiles(r: PfReport, nowMs: Long): List<RelTile> {
    val base = r.symbol(r.base)
    // A future has no share of the account, so it is never the largest.
    val top = r.positions.filter { it.share != null }.maxByOrNull { abs(it.valueBase) }
    val next = pfNextExpiry(r, nowMs)
    return listOf(
        RelTile("Account value", pfMoney(r.value, base), listOfNotNull(if (r.change != null && r.changeSince != null) "${pfMoney(r.change, base, signed = true)} since ${pfDay(r.changeSince, nowMs)}, deposits included" else null)),
        RelTile("Cash", pfMoney(r.cash, base), listOf("${pfShare(r.cashShare)} of the account")),
        RelTile("Unrealised profit / loss", pfMoney(r.pnl, base, signed = true), listOf("${pfShare(r.pnlShare, true)} on its cost")),
        RelTile("Largest position", pfShare(top?.share), listOfNotNull(top?.let { if (it.option) "${it.called} ${pfContract(it, nowMs)}" else it.called })),
        RelTile("Next option expiry", next?.let { pfInDays(pfDaysTo(it.expiry!!, nowMs)) } ?: "None", listOfNotNull(next?.let { "${it.underlying ?: it.called} ${pfContract(it, nowMs)}" })),
    )
}

// ── the account value ──

val PF_RANGES = listOf("1M", "3M", "6M", "1Y")
private val MONTHS = mapOf("1M" to 1L, "3M" to 3L, "6M" to 6L, "1Y" to 12L)

/** The days of the range, counted back from the newest one; null with fewer than two of them. */
fun pfChart(r: PfReport, range: String, nowMs: Long): F13Panel? {
    val all = r.values.mapNotNull { (d, v) -> runCatching { LocalDate.parse(d) }.getOrNull()?.let { it to v } }
    val from = all.lastOrNull()?.first?.minusMonths(MONTHS.getValue(range)) ?: return null
    val shown = all.filter { it.first >= from }
    if (shown.size < 2) return null
    val base = r.symbol(r.base)
    val days = shown.map { it.first.toEpochDay().toDouble() }
    fun said(day: Double) = pfDay(LocalDate.ofEpochDay(day.toLong()).toString(), nowMs)
    return F13Panel(
        "Account value" + if (base.isEmpty()) "" else ", ${base.trim()}", "Account value", false, shown.map { pfDay("${it.first}", nowMs) }, shown.map { it.second }, null, 0,
        "IBKR's own value of each day. Deposits and withdrawals are in it. ${pfMoney(shown.last().second - shown.first().second, base, signed = true)} since ${said(days.first())}.",
        across = F13Across(at = days, ticks = listOf(days.first(), (days.first() + days.last()) / 2, days.last()).map(::said)),
    )
}

// ── the positions ──

val PF_COLUMNS = listOf(
    column("name", "Position"), column("value_base", "Value"), column("pnl_base", "Profit / loss"), column("pnl_share", "Profit / loss %"), column("quantity", "Quantity"),
    column("cost_price", "Average cost"), column("price", "Price"), column("next_report", "Next report"), column("boards", "On boards"),
)
val PF_LARGEST = Sort("value_base", true)

private fun keyOf(p: PfPosition, key: String): Any? = when (key) {
    "name" -> p.called
    "value_base" -> abs(p.valueBase) // a short stands where its size puts it
    "pnl_base" -> p.pnlBase
    "pnl_share" -> p.pnlShare
    "quantity" -> p.quantity
    "cost_price" -> p.costPrice
    "price" -> p.price
    "next_report" -> p.nextReport
    "boards" -> p.boards.size.toDouble()
    else -> null
}

/** One card each: a share with the options on it under it. An option on what is not held leads its own. */
fun pfGroups(r: PfReport, sort: Sort): List<List<PfPosition>> =
    r.positions.groupBy { it.group }.values.map { g -> g.sortedWith(compareBy({ it.option }, { it.expiry ?: "" })) }
        .sortedWith { a, b -> compareValues(keyOf(a[0], sort.key), keyOf(b[0], sort.key), sort.desc).takeIf { it != 0 } ?: abs(b[0].valueBase).compareTo(abs(a[0].valueBase)) }

/** What a position's lines say; [under] is an option that stands under its share. */
class PfRow(val p: PfPosition, val title: String, val about: String, val value: String, val share: String, val figures: List<PfFigure>, val boards: String?)
class PfFigure(val label: String, val text: String, val tone: String = "zero", val note: String? = null, val noteTone: String = "zero")

fun pfRow(r: PfReport, p: PfPosition, under: Boolean, nowMs: Long): PfRow {
    val symbol = r.symbol(p.currency)
    val left = p.expiry?.let { pfDaysTo(it, nowMs) } ?: 0
    val tone = if ((p.pnl ?: 0.0) > 0) "pos" else if ((p.pnl ?: 0.0) < 0) "neg" else "zero"
    val moved = p.moved?.takeIf { it != 0.0 && r.movedSince != null }?.let { "${pfCount(it, true)} since ${pfWeekday(r.movedSince!!, nowMs)}" }
    return PfRow(
        p,
        if (p.option) (if (under) "" else "${p.called} ") + pfContract(p, nowMs) else p.ticker ?: p.name ?: p.called,
        if (p.option) "Option · ${pfInDays(left)}${if (left > 0) " left" else ""}" else listOfNotNull(p.name.takeIf { p.ticker != null }, p.sector.ifEmpty { null }).joinToString(" · "),
        pfMoney(p.value, symbol), pfShare(p.share),
        listOfNotNull(
            PfFigure("Quantity", pfCount(p.quantity), note = moved, noteTone = "sky"), PfFigure("Average cost", pfMoney(p.costPrice, symbol, 2)), PfFigure("Price", pfMoney(p.price, symbol, 2)),
            PfFigure("Profit / loss", pfMoney(p.pnl, symbol, signed = true), tone, pfShare(p.pnlShare, true), tone),
            if (under || p.nextReport == null) null else PfFigure("Next report", pfDay(p.nextReport, nowMs)),
        ),
        if (under || p.boards.isEmpty()) null else "On ${p.boards.joinToString(", ")}",
    )
}
