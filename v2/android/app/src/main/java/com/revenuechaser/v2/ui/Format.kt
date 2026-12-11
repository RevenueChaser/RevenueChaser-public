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
