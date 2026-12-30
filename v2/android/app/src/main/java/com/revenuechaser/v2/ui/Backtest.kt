package com.revenuechaser.v2.ui

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.doubleOrNull
import kotlin.math.log2

/*
 * The Backtest board as the phone draws it, the twin of the web's `v2/web/src/backtest/data.ts`: every word is made by
 * `module_backtest/v2.py`. The phone reads: the tries and the result of one. A rule is picked and run on the web. Pure.
 */

const val BACKTEST_BOARD = "module_backtest"
private const val ROUTE = "api/v1/proxy/api/backtest/v2"
fun backtestPath(key: String? = null) = if (key == null) ROUTE else "$ROUTE?run=$key"

/** One rule that was run: the rule as a sentence, its word, and the figures that go with it (null when it could not be judged). */
class BacktestTry(o: JsonObject) {
    val key = textOf(o["key"])
    val sentence = textOf(o["sentence"])
    val word = textOf(o["word"])
    val why = textOf(o["why"])
    val was = o.str("was")
    val tone = textOf(o["tone"]).takeIf { it == "pos" || it == "neg" } ?: "zero"
    val ran = textOf(o["ran"])
    val gap = o.str("gap")
    val t = o.str("t")
}

class BacktestAnswer(o: JsonObject) {
    val sub = textOf(o["sub"])
    val help = (o.texts("help") + listOfNotNull(o.str("check"))).joinToString("\n\n")
    val foot = textOf(o["foot"])
    /** Why no rule can be run now, or null. */
    val why = o.str("why")
    val tries = o.objects("tries").map(::BacktestTry)
}

class BacktestLine(val label: String, val value: String, val note: String)
private fun JsonObject.lines(key: String) =
    arr(key).mapNotNull { row -> (row as? JsonArray)?.map(::textOf)?.takeIf { it.size == 3 }?.let { (a, b, c) -> BacktestLine(a, b, c) } }

/** The result of one rule. */
class BacktestResult(o: JsonObject) {
    val head = BacktestTry(o)
    val summary = o.str("summary")
    val numbers = o.lines("numbers")
    val counts = o.lines("counts")
    val foot = textOf(o["foot"])
    val chart = o.obj("chart")?.let(::growth)
}

/** What 1 grows to, on an axis whose steps double: the logarithm is drawn and the number itself is said. */
private fun growth(o: JsonObject): F13Panel? {
    val months = o.texts("months")
    fun line(key: String) = o.arr(key).map { (it as? JsonPrimitive)?.doubleOrNull?.takeIf { v -> v > 0 } }
    val (rule, list) = line("rule") to line("list")
    // "This rule after costs, 11.6 times": the number is said beside the name, so that a press can say another month's.
    val names = o.texts("names").map { it.substringBefore(",") }
    if (months.isEmpty() || names.size != 2) return null
    fun drawn(of: List<Double?>) = of.map { v -> v?.let(::log2) }
    fun said(of: List<Double?>) = of.map { v -> if (v == null) DASH else "${fixed(v, 1)} times" }
    return F13Panel(
        "What 1 grows to", names[0], bars = false, labels = months.map { plainDays("$it-01").substringAfter(' ') }, values = drawn(rule), partialFrom = null, decimals = 1, method = textOf(o["method"]),
        more = listOf(names[1] to drawn(list)), words = mapOf(names[0] to said(rule), names[1] to said(list)), doubling = true,
    )
}

private fun answer(body: ByteArray, key: String): JsonObject {
    val o = json.parseToJsonElement(body.decodeToString()) as JsonObject
    check(o.truthy("ok") && key in o) { leapsReason(o) ?: "the answer is not readable" }
    return o
}
fun parseBacktest(body: ByteArray) = BacktestAnswer(answer(body, "tries"))
fun parseBacktestResult(body: ByteArray) = BacktestResult(answer(body, "counts"))
