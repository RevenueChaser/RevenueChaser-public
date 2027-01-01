package com.revenuechaser.v2.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.contract.RcColors
import kotlinx.coroutines.delay
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.math.BigDecimal

/** What the live chart is asked for: a bar size and its indicators (#1684), as `v2/web/src/live/indicators.ts`. The
 * door has the one registry (`GET /api/v1/indicators`) and calculates; nothing here knows a formula. Numbers stay in
 * decimal, so a key reads back as the door wrote it. */

class IndicatorParam(val name: String, val min: BigDecimal, val max: BigDecimal, val step: BigDecimal)

class IndicatorRow(val id: String, val label: String, val rule: String, val own: Boolean, val presets: List<List<BigDecimal>>, val params: List<IndicatorParam>)

class IndicatorRegistry(val sizes: List<Int>, val overCandles: Int, val ownPanes: Int, val rows: List<IndicatorRow>) {
    fun row(key: String): IndicatorRow? = rows.firstOrNull { it.id == indicatorOf(key) }
    fun limit(row: IndicatorRow) = if (row.own) ownPanes else overCandles
}

fun parseRegistry(body: String): IndicatorRegistry? = runCatching {
    val o = Json.parseToJsonElement(body).jsonObject
    fun JsonObject.said(key: String) = getValue(key).jsonPrimitive.content
    val limits = o.getValue("limits").jsonObject
    IndicatorRegistry(
        o.getValue("sizes").jsonArray.map { it.jsonPrimitive.int } + listOfNotNull(o["day"]?.jsonPrimitive?.int?.takeIf { it == DAY_BAR }),
        limits.getValue("price").jsonPrimitive.int, limits.getValue("own").jsonPrimitive.int,
        o.getValue("indicators").jsonArray.map { el ->
            val r = el.jsonObject
            IndicatorRow(
                r.said("id"), r.said("label"), r.said("rule"), r.said("pane") == "own",
                r.getValue("presets").jsonArray.map { p -> p.jsonArray.map { BigDecimal(it.jsonPrimitive.content) } },
                r.getValue("params").jsonArray.map { p -> p.jsonObject.let { IndicatorParam(it.said("name"), BigDecimal(it.said("min")), BigDecimal(it.said("max")), BigDecimal(it.said("step"))) } },
            )
        },
    )
}.getOrNull()

/** One day a candle: these are read from the prices store, not from the ingest's minutes. */
const val DAY_BAR = 1440

/** How a button names a bar size: `15m`, `1h`, `1D`. */
fun sizeName(minutes: Int): String = if (minutes == DAY_BAR) "1D" else if (minutes % 60 == 0) "${minutes / 60}h" else "${minutes}m"

/** [ind] holds the door's keys, `ema:20`, in the order they were added: the order is the colour. */
data class LiveChoice(val tf: Int = 1, val ind: List<String> = emptyList()) {
    /** As the door is asked for it, and as this phone keeps it; empty for the plain chart. */
    val query: String get() = (if (tf == 1) "" else "&tf=$tf") + if (ind.isEmpty()) "" else "&ind=${ind.joinToString(",")}"
}

private val INDICATOR_KEY = Regex("[a-z]+(:\\d+(\\.\\d+)?)*")

/** The choice this phone kept; what is no key is left out. */
fun choiceOf(kept: String?): LiveChoice {
    val said = kept.orEmpty().split("&").associate { it.substringBefore("=") to it.substringAfter("=", "") }
    return LiveChoice(said["tf"]?.toIntOrNull()?.takeIf { it > 0 } ?: 1, said["ind"].orEmpty().split(",").filter(INDICATOR_KEY::matches).distinct())
}

fun indicatorOf(key: String): String = key.substringBefore(":")
fun valuesOf(key: String): List<BigDecimal> = key.split(":").drop(1).map(::BigDecimal)
private fun plain(v: BigDecimal): String = v.stripTrailingZeros().toPlainString()
private fun keyOf(id: String, values: List<BigDecimal>) = (listOf(id) + values.map(::plain)).joinToString(":")

fun allowed(p: IndicatorParam, v: BigDecimal): Boolean = v >= p.min && v <= p.max && v.remainder(p.step).signum() == 0

/** Without what the registry does not know or allow, and each key as the door writes it: an old choice must not leave the
 * chart empty. */
fun clean(choice: LiveChoice, registry: IndicatorRegistry): LiveChoice {
    val used = mutableMapOf<Boolean, Int>()
    return LiveChoice(
        choice.tf.takeIf { it in registry.sizes } ?: 1,
        choice.ind.map { keyOf(indicatorOf(it), valuesOf(it)) }.distinct().filter { key ->
            val row = registry.row(key) ?: return@filter false
            val values = valuesOf(key)
            if (values.size != row.params.size || !row.params.zip(values).all { (p, v) -> allowed(p, v) }) return@filter false
            used.merge(row.own, 1, Int::plus)!! <= registry.limit(row)
        },
    )
}

/** The key an `Add` button puts on: the first preset that is not on yet, then the last one a step longer. */
fun nextKey(row: IndicatorRow, on: List<String>): String? {
    row.presets.map { keyOf(row.id, it) }.firstOrNull { it !in on }?.let { return it }
    val first = row.params.firstOrNull() ?: return null
    val last = row.presets.last()
    return generateSequence(last[0] + first.step) { it + first.step }.takeWhile { it <= first.max }
        .map { keyOf(row.id, listOf(it) + last.drop(1)) }.firstOrNull { it !in on }
}

/** [key] with its number [at] as typed, or null where the box goes back to what it was: no number, out of its limits,
 * or a line that is on already. */
fun retyped(key: String, row: IndicatorRow, at: Int, typed: String, on: List<String>): String? {
    val v = typed.trim().replace(',', '.').toBigDecimalOrNull()?.takeIf { allowed(row.params[at], it) } ?: return null
    return keyOf(row.id, valuesOf(key).toMutableList().also { it[at] = v }).takeIf { it == key || it !in on }
}

/** The colour of the indicator added at place [at] (contract §10). */
internal fun RcColors.line(at: Int): Color = listOf(c1, c2, c3, c4, c5, c6)[at % 6]

@Composable
internal fun Swatch(color: Color) = Box(Modifier.size(10.dp, 3.dp).background(color))

/** The rows under the `Indicators` button: what is on, its numbers, and what can be added. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun IndicatorMenu(registry: IndicatorRegistry, on: List<String>, onChange: (List<String>) -> Unit) {
    val c = LocalRc.current
    val focus = LocalFocusManager.current
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(c.card2).padding(horizontal = 8.dp, vertical = 4.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        on.forEachIndexed { at, key ->
            val row = registry.row(key) ?: return@forEachIndexed
            val values = valuesOf(key)
            key(at, row.id) {   // the box keeps the keyboard while its number changes
                Row(Modifier.fillMaxWidth().heightIn(min = 36.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Swatch(c.line(at))
                    Text(row.label, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
                    FlowRow(Modifier.weight(1f), horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        row.params.forEachIndexed { i, p ->
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                                Text(p.name, color = c.muted, fontSize = 11.5.sp, maxLines = 1)
                                NumberBox("${row.label} ${p.name}, ${plain(p.min)} to ${plain(p.max)}", plain(values[i])) { typed ->
                                    val next = retyped(key, row, i, typed, on)
                                    if (next != null && next != key) onChange(on.map { if (it == key) next else it })
                                    next != null
                                }
                            }
                        }
                    }
                    // The box is left first: one still being typed in would put its number, and the row with it, back on.
                    RcButton("×", { focus.clearFocus(); onChange(on - key) }, Modifier.semantics { contentDescription = "Remove ${row.label} ${values.joinToString(", ", transform = ::plain)}".trim() })
                }
            }
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.padding(vertical = 4.dp)) {
            registry.rows.forEach { row ->
                val next = nextKey(row, on)
                val full = on.count { registry.row(it)?.own == row.own } >= registry.limit(row)
                RcButton("+ ${row.label}", { next?.let { onChange(on + it) } }, enabled = next != null && !full)
            }
        }
        CoQuiet("At most ${registry.overCandles} over the candles and ${registry.ownPanes} under them.")
    }
}

/** One of an indicator's numbers. It is taken a second after the last key, for a press on another button does not leave the
 * box, or at the keyboard's Done. [onDone] says whether it was; left with one that was not, the box shows the old one. */
@Composable
private fun NumberBox(label: String, value: String, onDone: (String) -> Boolean) {
    val c = LocalRc.current
    val focus = LocalFocusManager.current
    var typed by remember(value) { mutableStateOf(value) }
    var inside by remember { mutableStateOf(false) }
    val take by rememberUpdatedState(onDone)
    LaunchedEffect(typed) {
        if (typed == value) return@LaunchedEffect
        delay(1_000L)
        take(typed)
    }
    BasicTextField(
        typed, { typed = it }, singleLine = true,
        textStyle = TextStyle(color = c.fg, fontSize = 12.5.sp, fontFamily = Inter),
        cursorBrush = SolidColor(c.accent),
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal, imeAction = ImeAction.Done),
        keyboardActions = KeyboardActions(onDone = { focus.clearFocus() }),
        modifier = Modifier.width(48.dp).height(28.dp).semantics { contentDescription = label }
            .onFocusChanged { now -> if (inside && !now.isFocused && !take(typed)) typed = value; inside = now.isFocused },
        decorationBox = { inner ->
            Box(
                Modifier.fillMaxWidth().height(28.dp).clip(RoundedCornerShape(6.dp)).border(1.dp, c.inputBorder, RoundedCornerShape(6.dp)).background(c.inputBg).padding(horizontal = 8.dp),
                contentAlignment = Alignment.CenterStart,
            ) { inner() }
        },
    )
}
