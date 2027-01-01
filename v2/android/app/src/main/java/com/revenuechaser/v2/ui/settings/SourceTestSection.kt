package com.revenuechaser.v2.ui.settings

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import com.revenuechaser.v2.RcViewModel
import com.revenuechaser.v2.repo.SourceKind
import com.revenuechaser.v2.repo.SourceRow
import com.revenuechaser.v2.repo.fmtNum
import com.revenuechaser.v2.repo.shareWords
import com.revenuechaser.v2.repo.shortDay
import com.revenuechaser.v2.ui.DASH
import com.revenuechaser.v2.ui.LocalRc
import com.revenuechaser.v2.ui.RcNotice
import com.revenuechaser.v2.ui.RcSkeletonRows
import com.revenuechaser.v2.ui.Tabular
import com.revenuechaser.v2.ui.letters

private val STATES = listOf("differ" to "neg", "look" to "amber", "one feed" to "amber", "agree" to "pos", "not tested" to null)
private val ROLES = mapOf("first" to "First", "fills" to "Fills gaps", "check" to "Check")

/** Data sources (#3290): one card per kind of data, all its sources in it, and how often they give the same answer. */
@Composable
fun SourceTestSection(vm: RcViewModel) {
    val ui = laneUi(vm.settings.sourceTest)
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    LaunchedEffect(Unit) { lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) { vm.refreshSourceTest() } }
    val kinds = ui.parsed
    val problem = ui.snapshot?.problem
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(8.dp)) {
        when {
            kinds != null -> SourceKinds(kinds)
            problem != null -> RcNotice(problem.sentence)
            ui.busy || ui.snapshot == null -> RcSkeletonRows(listOf(50f, 20f, 20f), rows = 8)
            else -> RcNotice("Source test could not be read.")
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun SourceKinds(kinds: List<SourceKind>) {
    Column(Modifier.fillMaxWidth()) {
        SettingHead("Source test")
        FlowRow(Modifier.padding(bottom = 4.dp), horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            STATES.forEach { (state, tone) ->
                val n = kinds.count { it.state == state }
                if (n > 0) RcChip("$n $state", tone = tone)
            }
        }
        kinds.forEach { KindCard(it) }
        Dim("Agree: 95% or more. Look: 80 to 95%. Differ: below 80%. One feed: two names for the same numbers, so no check.")
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun KindCard(k: SourceKind) {
    val c = LocalRc.current
    var open by rememberSaveable(k.key) { mutableStateOf(k.sources.any { it.closest }) }
    SettingsCard {
        Column(Modifier.fillMaxWidth().clickable { open = !open }, verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("${if (open) "▾" else "▸"} ${k.name}", color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                    Dim(k.rule)
                }
                RcChip(k.state.replaceFirstChar { it.uppercase() }, tone = STATES.toMap()[k.state])
            }
            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                k.sources.forEach { RcChip(it.name, on = it.role == "first") }
                if (k.candidates.isNotEmpty()) RcChip("+${k.candidates.size} candidate${if (k.candidates.size == 1) "" else "s"}")
            }
            if (k.share != null) {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.weight(1f)) { Meter(k.share) }
                    Dim(listOfNotNull(k.compared?.let { "${fmtNum(it)} ${k.unit}" }, k.tested?.let(::shortDay)).joinToString(" · "))
                }
            }
        }
        if (open) {
            k.says.forEach { Text(it, color = c.fg, fontSize = 12.5.sp) }
            if (k.why != null) Dim("Last run: ${k.why}")
            k.sources.forEach { SourceLine(it) }
            if (k.candidates.isNotEmpty()) {
                HorizontalDivider(color = c.border)
                Dim("Candidate, not in this test: ${k.candidates.joinToString(", ")}")
            }
        }
    }
}

@Composable
private fun SourceLine(s: SourceRow) {
    val c = LocalRc.current
    HorizontalDivider(color = c.border)
    Row(Modifier.fillMaxWidth().heightIn(min = 36.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(s.name, color = c.fg, fontSize = 12.5.sp, fontWeight = if (s.role == "first") FontWeight.SemiBold else FontWeight.Normal)
            Dim("${ROLES[s.role] ?: s.role} · ${s.rhythm ?: DASH}")
        }
        if (s.closest) RcChip("Closest", tone = "q")
        Column(Modifier.width(124.letters).padding(start = 8.dp), horizontalAlignment = Alignment.End) {
            if (s.share != null) {
                Meter(s.share)
            } else {
                Text(s.note ?: if (s.reference) "reference" else DASH, color = c.muted, fontSize = 11.sp, textAlign = TextAlign.End, style = Tabular)
            }
            if (s.has != null) Dim("has ${fmtNum(s.has)}${s.of?.let { " of ${fmtNum(it)}" } ?: ""}")
        }
    }
}

@Composable
private fun Meter(share: Double) {
    val c = LocalRc.current
    val round = RoundedCornerShape(999.dp)
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Box(Modifier.width(64.dp).height(6.dp).clip(round).background(c.card2)) {
            Box(Modifier.fillMaxWidth((share / 100).toFloat().coerceIn(0f, 1f)).fillMaxHeight().background(c.accent, round))
        }
        Text(shareWords(share), color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
    }
}
