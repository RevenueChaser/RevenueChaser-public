package com.revenuechaser.v2.ui.settings

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.BuildConfig
import com.revenuechaser.v2.RcViewModel
import com.revenuechaser.v2.repo.Lane
import com.revenuechaser.v2.repo.Snapshot
import com.revenuechaser.v2.repo.fmtNum
import com.revenuechaser.v2.ui.Inter
import com.revenuechaser.v2.ui.LocalRc
import com.revenuechaser.v2.ui.RcButton
import com.revenuechaser.v2.ui.RcNotice
import com.revenuechaser.v2.ui.RcSegmented
import com.revenuechaser.v2.ui.Tabular
import com.revenuechaser.v2.ui.Text
import com.revenuechaser.v2.ui.breakable
import com.revenuechaser.v2.ui.priceText

/** One Settings section: the web's pages plus the phone-only App section (theme, format, version, door). */
data class SettingsSection(val id: String, val label: String, val group: String, val words: String)

val SETTINGS_SECTIONS = listOf(
    SettingsSection("database", "Database", "Data",
        "ticker lookup name served files tables rows data flow storage need catalog routes board inputs serving builds example rows board files"),
    SettingsSection("sources", "Data sources", "Data",
        "source test provider compare agree differ eps estimates reported earnings calendar float prices fundamentals index etf holdings volatility option chain exchange rates"),
    SettingsSection("health", "Fetch/Health", "Data",
        "jobs fetch build schedule timers health providers universe tier fill backfill calendar automations stock filter ibkr gateway log in coverage open problems last runs recount folders"),
    SettingsSection("logs", "Logs", "Data", "logs requests job runs counters server output"),
    SettingsSection("llm", "LLM writers", "Data", "llm writer provider model paid save reset"),
    SettingsSection("app", "App", "Shell", "theme colour color dark light number format version door"),
)

/** A lane's latest parsed value, snapshot and busy flag, as the screen reads it. */
data class LaneUi<T>(val parsed: T?, val snapshot: Snapshot?, val busy: Boolean)

@Composable
fun <T> laneUi(lane: Lane<T>): LaneUi<T> {
    val parsed by lane.parsed.collectAsState()
    val snap by lane.snapshot.collectAsState()
    val busy by lane.refreshing.collectAsState()
    return LaneUi(parsed, snap, busy)
}

@Composable
fun RcInput(value: String, onValue: (String) -> Unit, placeholder: String = "", modifier: Modifier = Modifier) {
    val c = LocalRc.current
    Box(
        modifier.height(28.dp).clip(RoundedCornerShape(6.dp)).border(1.dp, c.inputBorder, RoundedCornerShape(6.dp))
            .background(c.inputBg).padding(horizontal = 8.dp),
        contentAlignment = Alignment.CenterStart,
    ) {
        if (value.isEmpty()) Text(placeholder, color = c.muted, fontSize = 12.5.sp, maxLines = 1)
        BasicTextField(
            value, onValue, singleLine = true,
            textStyle = TextStyle(color = c.fg, fontSize = 12.5.sp, fontFamily = Inter),
            cursorBrush = SolidColor(c.accent),
            modifier = Modifier.fillMaxWidth(),
        )
    }
}

/** A small pill chip; tap toggles or selects when [onClick] is given. */
@Composable
fun RcChip(
    text: String,
    on: Boolean = false,
    tone: String? = null,
    onClick: (() -> Unit)? = null,
) {
    val c = LocalRc.current
    val toneColor = when (tone) {
        "pos" -> c.pos
        "amber" -> c.amber
        "neg" -> c.neg
        "q" -> c.accent
        else -> if (on) c.accent else c.muted
    }
    val bg = when (tone) {
        "pos" -> c.posSoft
        "amber" -> c.amberSoft
        "neg" -> c.negSoft
        else -> if (on) c.accentSoft else c.card2
    }
    Box(
        Modifier.height(24.dp).clip(RoundedCornerShape(999.dp)).background(bg)
            .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier)
            .padding(horizontal = 8.dp),
        contentAlignment = Alignment.Center,
    ) { Text(text, color = toneColor, fontSize = 11.sp, style = Tabular, maxLines = 1) }
}

@Composable
fun SettingHead(title: String, about: String? = null) {
    val c = LocalRc.current
    Column(Modifier.fillMaxWidth().padding(bottom = 6.dp)) {
        Text(title, color = c.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
        if (about != null) Text(about, color = c.muted, fontSize = 11.sp, modifier = Modifier.padding(top = 2.dp))
    }
}

@Composable
fun SettingsCard(content: @Composable () -> Unit) {
    val c = LocalRc.current
    Column(
        Modifier.fillMaxWidth().padding(vertical = 4.dp).clip(RoundedCornerShape(10.dp)).background(c.card)
            .padding(12.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) { content() }
}

@Composable
fun KVLine(k: String, v: String, detail: String = "") {
    val c = LocalRc.current
    Row(Modifier.fillMaxWidth().heightIn(min = 24.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(breakable(k), color = c.muted, fontSize = 12.5.sp, modifier = Modifier.weight(1f))
        Column(Modifier.weight(1.4f).padding(vertical = 2.dp)) {
            Text(v, color = c.fg, fontSize = 12.5.sp, style = Tabular)
            if (detail.isNotEmpty()) Text(detail, color = c.muted, fontSize = 11.sp, style = Tabular)
        }
    }
}

@Composable
fun ConfirmDialog(
    title: String,
    text: String,
    confirmLabel: String = "Confirm",
    dismissLabel: String = "Cancel",
    onConfirm: () -> Unit,
    onDismiss: () -> Unit,
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = LocalRc.current.card,
        title = { Text(title, color = LocalRc.current.bright, fontSize = 14.sp) },
        text = { Text(text, color = LocalRc.current.fg, fontSize = 12.5.sp) },
        dismissButton = { TextButton(onClick = onDismiss) { Text(dismissLabel, color = LocalRc.current.muted) } },
        confirmButton = { TextButton(onClick = onConfirm) { Text(confirmLabel, color = LocalRc.current.accent) } },
    )
}

/** Contract §8 `estimate-gate` on the phone: cost and call count before anything is sent (never fetches itself). */
@Composable
fun RcEstimateDialog(
    description: String,
    pricePerCall: String,
    calls: Int? = null,
    confirmLabel: String = "Confirm",
    onConfirm: () -> Unit,
    onDismiss: () -> Unit,
) {
    val c = LocalRc.current
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = c.card,
        title = { Text("Estimated cost", color = c.bright, fontSize = 14.sp) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(description, color = c.fg, fontSize = 12.5.sp)
                Text(pricePerCall, color = c.fg, fontSize = 12.5.sp)
                if (calls != null) {
                    Text("${fmtNum(calls)} calls", color = c.amber, fontSize = 12.5.sp, style = Tabular)
                }
                Text("Nothing is sent until you confirm.", color = c.muted, fontSize = 11.sp)
            }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel", color = c.muted) } },
        confirmButton = { TextButton(onClick = onConfirm) { Text(confirmLabel, color = c.accent) } },
    )
}

/** Contract §8 `unsaved-dialog`: names what is unsaved, Discard / Cancel. */
@Composable
fun RcUnsavedDialog(unsaved: List<String>, onDiscard: () -> Unit, onCancel: () -> Unit) {
    val c = LocalRc.current
    AlertDialog(
        onDismissRequest = onCancel,
        containerColor = c.card,
        title = { Text("Unsaved changes", color = c.bright, fontSize = 14.sp) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text("These edits are not saved:", color = c.fg, fontSize = 12.5.sp)
                unsaved.forEach { Text("• $it", color = c.fg, fontSize = 12.5.sp) }
            }
        },
        dismissButton = { TextButton(onClick = onDiscard) { Text("Discard", color = c.neg) } },
        confirmButton = { TextButton(onClick = onCancel) { Text("Cancel", color = c.accent) } },
    )
}

@Composable
private fun SectionList(onOpen: (String) -> Unit) {
    val c = LocalRc.current
    var query by rememberSaveable { mutableStateOf("") }
    val needle = query.trim().lowercase()
    val shown = SETTINGS_SECTIONS.filter {
        needle.isEmpty() || it.label.lowercase().contains(needle) || it.words.contains(needle)
    }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(8.dp)) {
        RcInput(query, { query = it }, "Search settings", Modifier.fillMaxWidth())
        Spacer(Modifier.height(8.dp))
        SETTINGS_SECTIONS.map { it.group }.distinct().forEach { group ->
            val items = shown.filter { it.group == group }
            if (items.isNotEmpty()) {
                Text(group.uppercase(), color = c.muted, fontSize = 11.sp, fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.padding(start = 4.dp, top = 8.dp, bottom = 4.dp))
                SettingsCard {
                    items.forEach { s ->
                        Row(
                            Modifier.fillMaxWidth().height(36.dp).clickable { onOpen(s.id) },
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(s.label, color = c.fg, fontSize = 12.5.sp, modifier = Modifier.weight(1f))
                            Text("›", color = c.muted, fontSize = 14.sp)
                        }
                        HorizontalDivider(color = c.border)
                    }
                }
            }
        }
        if (needle.isNotEmpty() && shown.isEmpty()) {
            RcNotice("No setting matches that.")
        }
    }
}

@Composable
private fun AppSection(theme: String?, onTheme: (String?) -> Unit) {
    val c = LocalRc.current
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(8.dp)) {
        SettingsCard {
            SettingHead("Theme", "Dark, light, or the same as this device. Kept on this phone.")
            RcSegmented(
                listOf("dark" to "Dark", "light" to "Light", "auto" to "Auto"),
                theme ?: "dark",
            ) { onTheme(if (it == "dark") null else it) }
        }
        SettingsCard {
            SettingHead(
                "Currency and number format",
                "A price keeps its own currency and its market's precision; a code shows only where two currencies share a symbol.",
            )
            KVLine("A price", priceText(184.236, "$", 2))
            KVLine("A small price", priceText(0.4821, "$", null))
            KVLine("A total", "$1.23B")
            KVLine("A change", "-1.24%")
            KVLine("A missing value", "—")
        }
        SettingsCard {
            SettingHead("App")
            KVLine("Version", BuildConfig.VERSION_NAME)
            KVLine("Door address", BuildConfig.DOOR_BASE)
        }
    }
}

/** The Settings screen (task B3a): a 28.dp search over sections; a section opens in place and Back returns to the list. */
@Composable
fun SettingsScreen(
    vm: RcViewModel,
    theme: String?,
    onTheme: (String?) -> Unit,
    onSection: (String?) -> Unit,
    nowMs: Long,
) {
    var section by rememberSaveable { mutableStateOf<String?>(null) }
    val label = SETTINGS_SECTIONS.firstOrNull { it.id == section }?.label
    LaunchedEffect(section) { onSection(label) }
    BackHandler(enabled = section != null) { section = null }

    when (section) {
        null -> SectionList { section = it }
        "database" -> DatabaseSection(vm, nowMs)
        "sources" -> SourceTestSection(vm)
        "health" -> FetchSection(vm, nowMs)
        "logs" -> LogsSection(vm)
        "llm" -> LlmSection(vm, onLeave = { section = null })
        "app" -> AppSection(theme, onTheme)
        else -> RcNotice("This section is not built in the app yet.")
    }
}
