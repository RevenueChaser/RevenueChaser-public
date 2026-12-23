package com.revenuechaser.v2.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlin.math.roundToInt

/** Above the list: the tier and points tabs, then v1's threshold fold with eight sliders, three tick boxes and "Reset
 * defaults" (AG3, AG5). [own] is what the reader changed; a tab survives the reset, as on the web. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun AgControls(head: JsonObject?, own: Map<String, Double>?, shown: Int, total: Int, onChange: (Map<String, Double>?) -> Unit) {
    val c = LocalRc.current
    var open by rememberSaveable { mutableStateOf(false) }
    val at = agAt(head, own)
    fun set(id: String, v: Double) = onChange(agOwn(own.orEmpty() + (id to v), head))
    Column(Modifier.fillMaxWidth().padding(bottom = 8.dp).clip(RoundedCornerShape(10.dp)).background(c.card).padding(horizontal = 12.dp)) {
        listOf(Triple("tier", AG_TIERS, at.tier), Triple("points", AG_POINTS, at.points)).forEach { (id, tabs, on) ->
            SheetTitle(id)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                tabs.forEachIndexed { i, label -> RcToggle(label, i == on) { set(id, i.toDouble()) } }
            }
        }
        Row(Modifier.fillMaxWidth().padding(top = 6.dp).heightIn(min = 36.dp).clickable { open = !open }, verticalAlignment = Alignment.CenterVertically) {
            Text(if (open) "▾" else "▸", color = c.muted, fontSize = 12.sp)
            Spacer(Modifier.width(8.dp))
            Text("Thresholds (adjustable on the go)", color = c.fg, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
            Text("$shown of $total shown", color = c.muted, fontSize = 11.sp, style = Tabular)
        }
        val start = agThresholds(head)
        if (open && at.set != null && start != null) {
            RcButton("Reset defaults", { onChange(own?.filterKeys { it == "tier" || it == "points" }?.ifEmpty { null }) }, Modifier.padding(top = 6.dp))
            AG_GROUPS.forEach { (name, ids) ->
                SheetTitle(name)
                ids.forEach { id ->
                    val slider = AG_SLIDERS.firstOrNull { it.id == id }
                    if (slider != null) ThresholdRow(slider, at.set.getValue(id), start.getValue(id)) { set(id, it) }
                    else Row(Modifier.fillMaxWidth().height(36.dp), verticalAlignment = Alignment.CenterVertically) {
                        val on = at.set[id] != 0.0
                        RcToggle((if (on) "✓ " else "") + AG_TOGGLES.getValue(id), on) { set(id, if (on) 0.0 else 1.0) }
                        Spacer(Modifier.weight(1f))
                        Text("default: ${if (start[id] == 0.0) "off" else "on"}", color = c.muted, fontSize = 11.sp)
                    }
                }
            }
            Spacer(Modifier.height(12.dp))
        }
    }
}

/** One threshold: its words and value, the number box, the scan's own value, and the track. A typed number counts at
 * once, also between the track's steps; an empty box changes nothing (v1 `setThrNum`). */
@Composable
private fun ThresholdRow(s: AgSlider, value: Double, start: Double, onChange: (Double) -> Unit) {
    val c = LocalRc.current
    // What is being typed, until the threshold moves: an emptied box stays empty, a slider or a reset puts the number back.
    var typed by remember(s, value) { mutableStateOf<String?>(null) }
    val track = trackValue(s, value)
    Row(Modifier.fillMaxWidth().heightIn(min = 36.dp), verticalAlignment = Alignment.CenterVertically) {
        Text("${s.label} ${thresholdText(s.id, value)}", color = c.fg, fontSize = 12.5.sp, style = Tabular, modifier = Modifier.weight(1f))
        Text("default ${thresholdText(s.id, start)}", color = c.muted, fontSize = 11.sp, style = Tabular)
        Spacer(Modifier.width(8.dp))
        RcField(typed ?: jsString(JsonPrimitive(track)) ?: "", "", { t ->
            typed = t
            t.toDoubleOrNull()?.takeIf { it.isFinite() }?.let { onChange(it / s.scale) }
        }, Modifier.width(64.dp).semantics { contentDescription = "${s.label} (number)" }, number = true)
    }
    Slider(
        value = track.toFloat().coerceIn(0f, s.max.toFloat()),
        onValueChange = { v ->
            // Rounded to the track's step: a Float's 0.1 is not the Double's.
            val at = ((v / s.step).roundToInt() * s.step * 1e6).roundToInt() / 1e6
            if (at != track) onChange(at / s.scale)
        },
        valueRange = 0f..s.max.toFloat(),
        steps = (s.max / s.step).roundToInt() - 1,
        modifier = Modifier.fillMaxWidth().padding(vertical = 2.dp).height(28.dp).semantics { contentDescription = s.label },
        colors = SliderDefaults.colors(
            thumbColor = c.accent, activeTrackColor = c.accent, inactiveTrackColor = c.card2,
            activeTickColor = c.accent, inactiveTickColor = c.card2,
        ),
    )
}

@Composable
private fun Figure(label: String, value: String, tone: Color? = null) {
    val c = LocalRc.current
    Row(Modifier.fillMaxWidth().heightIn(min = 36.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(label, color = c.muted, fontSize = 12.sp, modifier = Modifier.weight(1f))
        Text(value, color = tone ?: c.fg, fontSize = 13.sp, style = Tabular)
    }
}

/** The six sections of the sheet, always in one order; an empty one shows "—" (W14). */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun AgSections(r: ScreenRow, detail: JsonObject?, head: JsonObject?) {
    val c = LocalRc.current
    val rail = remember(r, detail, head) { agRail(r.payload, detail, head) }
    AG_SECTIONS.forEach { title ->
        SheetTitle(title)
        when (title) {
            "Identity" -> {
                if (rail.chips.isEmpty() && rail.identity.isEmpty()) SheetLine(DASH)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) { rail.chips.forEach { Chip(it, c.fg, c.card2) } }
                rail.identity.forEach { SheetLine(it) }
            }
            "Metrics" -> {
                rail.metrics.forEach { (label, value) -> Figure(label, value) }
                rail.hiring?.let { h ->
                    Figure("Hiring", listOfNotNull(h.value, h.change).joinToString(" "), if (h.change == null) null else if (h.up) c.pos else c.neg)
                    Text(h.title, color = c.muted, fontSize = 11.sp)   // the web's tooltip
                }
            }
            "Filings" -> SheetLine(rail.filings ?: DASH)
            "Signals" -> rail.signals.forEach { (on, line) ->
                Text(
                    buildAnnotatedString {
                        withStyle(SpanStyle(color = if (on) c.pos else c.muted)) { append(line.take(1)) }
                        append(line.drop(1))
                    },
                    color = c.fg, fontSize = 12.5.sp, modifier = Modifier.fillMaxWidth().heightIn(min = 36.dp).padding(vertical = 8.dp),
                )
            }
            "Flags" -> {
                if (!rail.notComparable && !rail.breakthrough && rail.dilution == null && rail.checks == null) SheetLine(DASH)
                if (rail.notComparable) { Chip("Not comparable", c.amber, c.amberSoft); SheetLine(NOT_COMPARABLE_TEXT) }
                if (rail.breakthrough) Chip("Technological Breakthrough", c.pos, c.posSoft)
                rail.dilution?.let { Text(it, color = c.neg, fontSize = 12.5.sp, modifier = Modifier.padding(vertical = 8.dp)) }
                rail.checks?.let { SheetLine(it) }
            }
            else -> rail.holders.let { h ->
                if (h == null) SheetLine(DASH) else {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        h.title?.let { Text(it, color = c.fg, fontSize = 12.5.sp); Spacer(Modifier.width(8.dp)) }
                        StateChip(h.verdict, h.state)
                    }
                    h.rows.forEach { (label, value) -> Figure(label, value) }
                }
            }
        }
    }
}
