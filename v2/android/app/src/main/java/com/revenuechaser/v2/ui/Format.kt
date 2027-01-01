package com.revenuechaser.v2.ui

import java.time.Duration

/** Missing prints "—" in its own place (contract §11). */
const val DASH = "—"

/** "44m ago" (board language is English, rules/ui-design.md). */
fun age(ms: Long): String {
    val d = Duration.ofMillis(ms.coerceAtLeast(0))
    return when {
        d.toMinutes() < 1 -> "just now"
        d.toHours() < 1 -> "${d.toMinutes()}m ago"
        d.toDays() < 1 -> "${d.toHours()}h ago"
        else -> "${d.toDays()}d ago"
    }
}

private val SHORT_MONTHS = listOf("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
private val ISO_DAY = Regex("""(?<![\w/=-])(\d{4})-(0[1-9]|1[0-2])-(\d{2})(?![\w-]|\.\w)""")
private val LEADING_ZERO = Regex("""(?<![\d.:])0(\d)(?=(?:[-–]\d{1,2})? (?:${SHORT_MONTHS.joinToString("|")})\b)""")

/** The web's `plainDays`: `filed 2026-11-03` is `filed 3 Nov 2026`, `04 Jan` is `4 Jan`, `02-06 Nov` `2-6 Nov`.
 * A day inside a file name or a link is part of that name and stays. */
fun plainDays(text: String): String =
    LEADING_ZERO.replace(ISO_DAY.replace(text) { val (y, m, d) = it.destructured; "${d.toInt()} ${SHORT_MONTHS[m.toInt() - 1]} $y" }, "$1")

/** [plainDays] without the year at the end while it is this one: `as of 2026-12-30` is `as of 30 Dec`. */
fun shortDays(text: String, nowMs: Long): String =
    plainDays(text).removeSuffix(" ${java.time.Instant.ofEpochMilli(nowMs).atZone(java.time.ZoneOffset.UTC).year}")

private val SHORT_DAY = Regex("""\b(\d{1,2}) ([A-Z][a-z]{2})(?: (\d{4}))?\b""")

/** A day is not split over two lines ("22 / Dec"): the spaces inside it do not break. */
fun wholeDays(text: String): String = SHORT_DAY.replace(text) { it.value.replace(' ', '\u00A0') }

/** A long name (`etf_holdings_nport_history`, `alphavantage/earnings_transcripts`) that may break after `_`, `/` or `-`, never inside a word. */
fun breakable(name: String): String = name.replace("_", "_\u200B").replace("/", "/\u200B").replace("-", "-\u200B")

/** `RISK-ON` as `Risk-on`, `PASS` as `Pass`: a code word is drawn as a word. */
fun codeWord(code: String): String = if (Regex("[A-Z][A-Z -]+").matches(code)) code.take(1) + code.drop(1).lowercase() else code

/** FNV-1a over the ticker, the web's `hashTicker` (components/monogram.ts): the same tint on both surfaces. */
fun hashTicker(ticker: String): Long {
    var h = 0x811c9dc5L
    for (ch in ticker.uppercase()) {
        h = h xor ch.code.toLong()
        h = (h * 0x01000193L) and 0xFFFFFFFFL
    }
    return h
}

fun monogramLetters(ticker: String): String {
    val core = ticker.uppercase().split('.', '-', '/').first().filter { it in 'A'..'Z' || it in '0'..'9' }
    return if (core.isEmpty()) "?" else core.take(2)
}
