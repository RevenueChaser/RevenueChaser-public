package com.revenuechaser.v2.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.FILTER_KEYS
import com.revenuechaser.v2.repo.KEY_NAMES
import com.revenuechaser.v2.repo.SCAN_SETTINGS_URL
import com.revenuechaser.v2.repo.SLIDER_NAMES
import com.revenuechaser.v2.repo.SWITCHES
import com.revenuechaser.v2.repo.Saved
import com.revenuechaser.v2.repo.changeLine
import com.revenuechaser.v2.repo.changesFor
import com.revenuechaser.v2.repo.fmtStop
import com.revenuechaser.v2.repo.loadSavedAnswer
import com.revenuechaser.v2.repo.loadSavedFailure
import com.revenuechaser.v2.repo.nearestStop
import com.revenuechaser.v2.repo.saveState
import com.revenuechaser.v2.repo.savedValues
import com.revenuechaser.v2.repo.scanPressError
import com.revenuechaser.v2.repo.scanResetBody
import com.revenuechaser.v2.repo.scanSaveBody
import com.revenuechaser.v2.repo.stopsFor
import com.revenuechaser.v2.ui.settings.RcUnsavedDialog
import kotlin.math.roundToInt

/** The SCAN panel's saved settings, a port of `FundParts.tsx` `ScanSettings` + `scanSettings.ts`: the two floor
 * sliders, the three switches, Save for the next scan / Defaults, the three-state line and the none-saved dialog. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ScanSettingsPanel(
    at: Map<String, Double>,
    scan: Map<String, Double>,
    /** The saved values the last scan ran with (`fund-head.setting_overrides`); null in an older answer. */
    overrides: Map<String, Double>?,
    onLoad: (((Result<Pair<Int, String>>) -> Unit) -> Unit)?,
    onPress: (String, String, (Result<Pair<Int, String>>) -> Unit) -> Unit,
) {
    if (onLoad == null) return
    val c = LocalRc.current
    var saved by remember { mutableStateOf<Saved?>(null) }
    var note by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var filters by remember { mutableStateOf<Map<String, Double>>(emptyMap()) }
    var reload by remember { mutableIntStateOf(0) }
    var unsavedAsk by remember { mutableStateOf(false) }

    LaunchedEffect(reload) {
        onLoad { res ->
            res.onSuccess { (code, text) ->
                when (val a = loadSavedAnswer(code, text)) {
                    is Saved -> {
                        saved = a
                        val v = savedValues(a)
                        filters = FILTER_KEYS.filter { it in v }.associateWith { v.getValue(it) }
                    }
                    else -> {
                        saved = null
                        note = a as String
                    }
                }
            }.onFailure {
                saved = null
                note = loadSavedFailure(it.message)
            }
        }
    }

    val s = saved
    if (s == null) {
        note?.let { RcNotice(it) }
        return
    }
    val changes = changesFor(at, filters, s, scan)
    val pending = changes.size
    val state = saveState(pending, s, scan, overrides)
    val overridden = s.settings.any { it.overridden }
    val rows = s.settings.associateBy { it.key }

    fun go(cs: Map<String, Double>?) {
        busy = true
        note = null
        val body = if (cs == null) scanResetBody() else scanSaveBody(cs)
        val path = SCAN_SETTINGS_URL + if (cs == null) "/reset" else "/save"
        onPress(path, body) { res ->
            busy = false
            res.onSuccess { (code, text) -> note = scanPressError(code, text) }
                .onFailure { note = "Not saved: ${it.message ?: it.javaClass.simpleName}" }
            reload += 1
        }
    }

    // Back asks only about what was changed in this panel: a moved threshold is a look at the list, kept as the reader leaves.
    val kept = savedValues(s).filterKeys { it in FILTER_KEYS }
    val edited = filters.count { (k, v) -> kept[k] != v }
    BackHandler(enabled = edited > 0) { unsavedAsk = true }
    if (unsavedAsk) {
        RcUnsavedDialog(
            listOf("$edited change${if (edited == 1) "" else "s"} not saved for the scan"),
            onDiscard = {
                unsavedAsk = false
                filters = kept
            },
            onCancel = { unsavedAsk = false },
        )
    }

    Column(Modifier.fillMaxWidth().padding(horizontal = 12.dp).padding(bottom = 12.dp)) {
        HorizontalDivider(color = c.border)
        FILTER_KEYS.filter { it in rows }.forEach { k ->
            val row = rows.getValue(k)
            if (k in SWITCHES) {
                Row(
                    Modifier.fillMaxWidth().height(36.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    val on = (filters[k] ?: row.value) != 0.0
                    RcToggle(KEY_NAMES[k] ?: row.label ?: k, on) {
                        filters = filters + (k to if (on) 0.0 else 1.0)
                    }
                }
            } else {
                val value = filters[k] ?: row.value
                val stops = stopsFor(k, row.lo, row.hi)
                Column(Modifier.fillMaxWidth().padding(top = 6.dp)) {
                    Row(Modifier.fillMaxWidth().height(28.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text(SLIDER_NAMES[k] ?: KEY_NAMES[k] ?: row.label ?: k, color = c.fg, fontSize = 12.5.sp, modifier = Modifier.weight(1f))
                        Text(fmtStop(k, value), color = c.bright, fontSize = 12.5.sp, style = Tabular)
                    }
                    if (stops.size >= 2) {
                        Slider(
                            value = nearestStop(stops, value).toFloat(),
                            onValueChange = { idx ->
                                val i = idx.roundToInt().coerceIn(stops.indices)
                                filters = filters + (k to stops[i])
                            },
                            valueRange = 0f..(stops.size - 1).toFloat(),
                            steps = (stops.size - 2).coerceAtLeast(0),
                            modifier = Modifier.fillMaxWidth().height(28.dp),
                            colors = SliderDefaults.colors(
                                thumbColor = c.accent,
                                activeTrackColor = c.accent,
                                inactiveTrackColor = c.card2,
                                activeTickColor = c.accent,
                                inactiveTickColor = c.inputBorder,
                            ),
                        )
                    } else {
                        Row(Modifier.fillMaxWidth().height(28.dp), verticalAlignment = Alignment.CenterVertically) {
                            RcButton("−", { filters = filters + (k to (value * 0.9)) })
                            Spacer(Modifier.weight(1f))
                            RcButton("+", { filters = filters + (k to (value * 1.1)) })
                        }
                    }
                }
            }
        }
        Column(Modifier.padding(top = 8.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(
                when (state) {
                    "moved" -> "$pending change${if (pending == 1) "" else "s"} not saved for the scan"
                    "next" -> "Saved: applies at the next scan"
                    else -> "These are the settings the scan used"
                },
                color = if (state == "moved") c.amber else c.muted,
                fontSize = 11.sp,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                RcButton("Save for the next scan", { go(changes) }, enabled = !busy && pending > 0)
                if (overridden) RcButton("Defaults", { go(null) }, enabled = !busy)
            }
            Text("New picks carry a new model version after a change.", color = c.muted, fontSize = 11.sp)
            note?.let { RcNotice(it) }
            if (s.history.isNotEmpty()) {
                var open by rememberSaveable { mutableStateOf(false) }
                Text(
                    "${if (open) "▾" else "▸"} Changes (${s.history.size})", color = c.fg, fontSize = 12.sp,
                    modifier = Modifier.fillMaxWidth().heightIn(min = 28.dp).clickable { open = !open }.padding(vertical = 6.dp),
                )
                if (open) s.history.take(10).forEach { Text(changeLine(it), color = c.muted, fontSize = 11.sp, lineHeight = 15.sp) }
            }
        }
    }
}
