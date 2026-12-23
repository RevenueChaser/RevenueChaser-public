package com.revenuechaser.v2.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import kotlinx.serialization.json.JsonObject
import kotlin.math.roundToInt

/** The six sections of Swing's sheet, always in one order; an empty one shows "—" (W14). */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun SwingSections(r: ScreenRow, rules: JsonObject?, head: JsonObject?) {
    val c = LocalRc.current
    val rail = remember(r, rules, head) { swingRail(r.payload, rules, head) }
    SWING_SECTIONS.forEach { title ->
        SheetTitle(title)
        when (title) {
            "Sector" -> SheetLine(rail.sector ?: DASH)
            "Levels" -> LevelsBlock(r.payload)
            "Methods" -> if (rail.gates.isEmpty()) SheetLine(DASH) else rail.gates.forEach { GateBlock(it) }
            "Direction" -> StateChip(rail.direction, rail.directionState)
            "Themes and indexes" -> if (rail.tags.isEmpty()) SheetLine(DASH) else FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                rail.tags.forEach { Chip(it, c.fg, c.card2) }
            }
            else -> if (rail.flags.isEmpty() && rail.holders == null) SheetLine(DASH) else {
                rail.flags.forEach { (flag, why) -> Chip(flag, c.amber, c.amberSoft); SheetLine(why) }
                rail.holders?.let { (line, why) -> SheetLine(line); SheetLine(why) }
            }
        }
    }
}

/** v1's bar with its three figures, the slider that moves the target, and the line under it (W16). */
@Composable
private fun LevelsBlock(row: JsonObject) {
    val c = LocalRc.current
    // Another row starts at its own R:R again.
    var moved by remember(row) { mutableStateOf<Double?>(null) }
    val at = levelsAt(row, moved)
    barOf(at)?.let { RcRangeBar(it.low, it.high, it.value, it.lowLabel, it.highLabel) }
    SheetLine(levelsLine(at))
    if (hasSlider(row)) Slider(
        value = (moved ?: row.num("rr")!!).toFloat().coerceIn(1f, 5f),
        onValueChange = { moved = (it * 10).roundToInt() / 10.0 },
        valueRange = 1f..5f,
        steps = 39,   // one tenth a step, as v1's slider
        modifier = Modifier.fillMaxWidth().height(28.dp).semantics { contentDescription = "Reward to risk" },
        colors = SliderDefaults.colors(
            thumbColor = c.accent, activeTrackColor = c.accent, inactiveTrackColor = c.card2,
            activeTickColor = c.accent, inactiveTickColor = c.card2,
        ),
    )
    SheetLine(caption(row, moved))
}
