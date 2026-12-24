package com.revenuechaser.v2.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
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
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.slidersFrom
import kotlin.math.roundToInt

private fun whole(n: Int) = fixed(n.toDouble(), 0, grouped = true)

/** Above the list: the seven thresholds as sliders with how many names clear each and where a name leaves the scan, then the
 * rules' own table (a second tab on the web). A moved slider filters the list; a saved view keeps it. */
@Composable
fun FundControls(at: TuningAt) {
    val c = LocalRc.current
    val start = remember(at.head) { slidersFrom(at.head?.obj("thresholds")) }
    val now = at.own ?: start
    val moved = movedSliders(now, start).isNotEmpty()
    val live = at.tuned.live
    val cards = remember(at.rows) { at.rows.map { it.payload } }
    var open by rememberSaveable { mutableStateOf(false) }
    // The names' part is asked for once the sliders are opened or moved, as on the web.
    LaunchedEffect(open || moved) { if (open || moved) at.onWantMatrix() }
    if (moved && at.matrixAnswered && live == null) RcBanner(NO_LIVE_FUNNEL_TEXT, c.amber, c.amberSoft)
    Fold("Screen · " + (if (moved) "changed" else "the scan's thresholds"), "list ${at.shown} of ${at.rows.size}", open, { open = !open }) {
        CoQuiet(
            if (live != null) "Counts: names that clear the rule / names judged, of ${whole(live.matrix.n)} scanned names"
            else "Counts: cards that clear the rule / cards judged, of ${whole(cards.size)} cards",
        )
        RULE_SLIDERS.groupBy { it.rule }.forEach { (rule, sliders) ->
            SheetTitle(rule)
            sliders.forEach { s ->
                val count = live?.now?.rules?.get(s.ruleId)?.let { r ->
                    Judged(r.pass, r.pass + r.fail, "names", " of ${whole(live.matrix.n)} scanned names; ${r.none} have no input and ${r.aside} were set aside by the scan")
                } ?: remember(cards, now, s) {
                    covers(cards, s, now).let { (pass, all, fixed) -> Judged(pass, all, "cards", if (fixed == 0) "" else "; $fixed have no number (Net cash or Net debt) and keep the scan's verdict") }
                }
                RuleLine(s, now.getValue(s.id), count) { v -> at.onChange(fundOwn(now + (s.id to v), at.head)) }
            }
        }
        // Always here, under the tracks, so that nothing moves under the finger at the first step.
        RcButton("Back to the scan's thresholds", { at.onChange(null) }, Modifier.padding(top = 8.dp), enabled = moved)
        if (live != null) Leaves(live, at.head?.num("universe_total"))
    }
    var table by rememberSaveable { mutableStateOf(false) }
    Fold("Rules and their data", "${cards.size} cards", table, { table = !table }) {
        val gates = remember(cards, now, start) { rulesCoverage(cards, now, start) }
        Figures(listOf("Rule / sub-rule", "Pass", "Fail", "Unknown", "Has data"), null, head = true)
        gates.forEach { g ->
            Figures(listOf(g.gate, "${g.passed}", "", "", ""), listOf(c.pos, c.fg, c.fg, c.fg), strong = true)
            g.rules.values.forEach { r ->
                val has = r.pass + r.fail
                Figures(listOf(r.label, "${r.pass}", "${r.fail}", "${r.unknown}", if (cards.isEmpty()) "$has" else "$has (${Math.round(100.0 * has / cards.size)}%)"), listOf(c.pos, c.neg, c.amber, c.fg))
            }
        }
    }
}

@Composable
private fun Fold(title: String, said: String, open: Boolean, onToggle: () -> Unit, body: @Composable () -> Unit) {
    val c = LocalRc.current
    Column(Modifier.fillMaxWidth().padding(bottom = 8.dp).clip(RoundedCornerShape(10.dp)).background(c.card).padding(horizontal = 12.dp)) {
        Row(Modifier.fillMaxWidth().heightIn(min = 36.dp).clickable(onClick = onToggle).semantics { stateDescription = if (open) "Open" else "Closed" }, verticalAlignment = Alignment.CenterVertically) {
            Text(if (open) "▾" else "▸", color = c.muted, fontSize = 12.sp)
            Spacer(Modifier.width(8.dp))
            Text(title, color = c.fg, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
            Text(said, color = c.muted, fontSize = 11.sp, style = Tabular)
        }
        if (open) {
            body()
            Spacer(Modifier.height(10.dp))
        }
    }
}

/** How many clear a slider of those judged, and the sentence that says what is missing. */
private class Judged(val pass: Int, val all: Int, what: String, rest: String) {
    val said = "$pass of $all judged $what clear it$rest"
}

/** One threshold: its words and value, how many clear it, the track, and a step either way for a small track. */
@Composable
private fun RuleLine(s: RuleSlider, value: Double, count: Judged, onChange: (Double) -> Unit) {
    val c = LocalRc.current
    fun set(v: Double) = s.at(v).let { if (it != value) onChange(it) }
    Row(Modifier.fillMaxWidth().padding(top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(s.label, color = c.fg, fontSize = 12.5.sp, modifier = Modifier.weight(1f))
        Text("${whole(count.pass)}/${whole(count.all)}", color = c.muted, fontSize = 11.sp, style = Tabular)
        Text(s.text(value), color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, style = Tabular, textAlign = TextAlign.End, modifier = Modifier.width(56.dp))
    }
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        RcButton("−", { set(value - s.step) }, Modifier.semantics { contentDescription = "${s.label}: lower" })
        Slider(
            value = value.toFloat(), onValueChange = { set(it.toDouble()) }, valueRange = s.min.toFloat()..s.max.toFloat(),
            // Its steps are the slider's own, so that a screen reader's step moves it too; ROIC has 200, so no tick is drawn.
            steps = ((s.max - s.min) / s.step).roundToInt() - 1,
            modifier = Modifier.weight(1f).height(28.dp).semantics { contentDescription = "${s.rule}: ${s.label}"; stateDescription = "${s.text(value)}. ${count.said}" },
            colors = SliderDefaults.colors(
                thumbColor = c.accent, activeTrackColor = c.accent, inactiveTrackColor = c.card2, activeTickColor = Color.Transparent, inactiveTickColor = Color.Transparent,
            ),
        )
        RcButton("+", { set(value + s.step) }, Modifier.semantics { contentDescription = "${s.label}: higher" })
    }
}

/** Where a name leaves the scan: the scan's own count, and the count at the sliders once one moved. */
@Composable
private fun Leaves(live: LiveFunnel, universe: Double?) {
    val c = LocalRc.current
    SheetTitle("Where a name leaves")
    CoQuiet("Universe${universe?.let { " · ${whole(it.toInt())}" } ?: ""} → ${whole(live.matrix.n)} scanned · general filters, fixed")
    val same = live.entering.isEmpty() && live.now.exits == live.scan.exits
    Figures(listOfNotNull("Exit", "Scan", if (same) null else "Now"), null, head = true)
    EXITS.forEach { (key, label) ->
        val scan = live.scan.exits.getValue(key)
        val now = live.now.exits.getValue(key)
        val by = if (now == scan) "" else " (${if (now > scan) "+" else ""}${now - scan})"
        Figures(listOfNotNull(label, whole(scan), if (same) null else whole(now) + by), null)
    }
    if (live.entering.isNotEmpty()) Text(
        "Would enter at the next scan (${live.entering.size}): ${live.entering.take(40).joinToString(", ")}${if (live.entering.size > 40) ", …" else ""}",
        color = c.fg, fontSize = 12.sp, lineHeight = 16.sp, modifier = Modifier.padding(top = 6.dp),
    )
}

/** A row of a small table: words, then figures under each other. */
@Composable
private fun Figures(cells: List<String>, tones: List<Color>?, head: Boolean = false, strong: Boolean = false) {
    val c = LocalRc.current
    Row(Modifier.fillMaxWidth().heightIn(min = 26.dp).padding(vertical = 2.dp), verticalAlignment = Alignment.CenterVertically) {
        cells.forEachIndexed { i, text ->
            Text(
                text, color = if (head) c.muted else if (i == 0) c.fg else tones?.get(i - 1) ?: c.fg, fontSize = if (head) 11.sp else 12.sp, style = Tabular,
                fontWeight = if (strong) FontWeight.SemiBold else FontWeight.Normal, textAlign = if (i == 0) TextAlign.Start else TextAlign.End,
                modifier = Modifier.weight(if (i == 0) (if (cells.size > 3) 1.9f else 2.2f) else if (cells.size > 3 && i < 3) 0.65f else 1.2f),
            )
        }
    }
    HorizontalDivider(color = c.border)
}
