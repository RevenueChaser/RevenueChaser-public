package com.revenuechaser.v2.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.layout.layout
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.time.LocalDate

/*
 * Fundamentals' parts around the row cards on the phone (plan F11): the filter bar and its sheet (W6), the sort sheet
 * (W20), the SCAN panel with problems first (W2, W3) and the "About these figures" fold (W4). Texts and semantics are
 * the pure functions of `Filters.kt` and `Fund.kt`; controls are 28 dp, 6 dp apart, rows 36 dp (P2).
 */

/** A part inside a card or a sheet: a band over the full width, past the 12 dp every card and sheet leaves at its sides. */
@Composable
internal fun SheetTitle(text: String) {
    val c = LocalRc.current
    Text(
        text.replaceFirstChar { it.uppercase() }, color = c.bright, fontSize = 14.sp, lineHeight = 18.sp, fontWeight = FontWeight.Bold,
        modifier = Modifier.padding(vertical = 8.dp).layout { part, room ->
            val side = 12.dp.roundToPx()
            val wide = room.maxWidth + 2 * side
            val band = part.measure(room.copy(minWidth = wide, maxWidth = wide))
            layout(room.maxWidth, band.height) { band.place(-side, 0) }
        }.background(c.card2).semantics { heading() }.padding(horizontal = 12.dp, vertical = 6.dp),
    )
}

/** A 28 dp toggle chip: a rule, a size bucket, a node of a cascade. */
@Composable
fun RcToggle(label: String, on: Boolean, enabled: Boolean = true, muted: Boolean = false, onClick: () -> Unit) {
    val c = LocalRc.current
    Box(
        Modifier.height(28.dp).clip(RoundedCornerShape(999.dp)).border(1.dp, if (on) c.accent else c.inputBorder, RoundedCornerShape(999.dp))
            .background(if (on) c.accentSoft else c.inputBg).toggleable(on, enabled, Role.Checkbox) { onClick() }.alpha(if (enabled) 1f else 0.45f)
            .padding(horizontal = 10.dp),
        contentAlignment = Alignment.Center,
    ) { Text(label, color = if (muted) c.muted else if (on) c.accent else c.fg, fontSize = 12.5.sp, maxLines = 1) }
}

/** A 28 dp text field (search, a size bound). */
@Composable
internal fun RcField(value: String, placeholder: String, onChange: (String) -> Unit, modifier: Modifier = Modifier, number: Boolean = false) {
    val c = LocalRc.current
    BasicTextField(
        value, onChange, singleLine = true,
        textStyle = TextStyle(color = c.fg, fontSize = 12.5.sp, fontFamily = Inter),
        cursorBrush = SolidColor(c.accent),
        keyboardOptions = if (number) KeyboardOptions(keyboardType = KeyboardType.Number) else KeyboardOptions.Default,
        modifier = modifier.height(28.dp),
        decorationBox = { inner ->
            Box(
                Modifier.fillMaxWidth().height(28.dp).clip(RoundedCornerShape(6.dp)).border(1.dp, c.inputBorder, RoundedCornerShape(6.dp))
                    .background(c.inputBg).padding(horizontal = 8.dp),
                contentAlignment = Alignment.CenterStart,
            ) {
                if (value.isEmpty()) Text(placeholder, color = c.muted, fontSize = 12.5.sp, maxLines = 1)
                inner()
            }
        },
    )
}

private fun namesShown(n: Int) = if (n == 1) "1 name shown" else "$n names shown"

/** W6's bar on the phone: the scope sentence with the filters on, then Filters · Sort · Clear and `N names shown`. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun FilterBarCard(context: String?, filtersOn: Int, sortLabel: String, shown: Int, onFilters: (() -> Unit)?, onSort: () -> Unit, onClear: () -> Unit) {
    val c = LocalRc.current
    Column(Modifier.fillMaxWidth().padding(bottom = 8.dp).clip(RoundedCornerShape(10.dp)).background(c.card).padding(12.dp)) {
        context?.let { Text(it, color = c.muted, fontSize = 12.sp, modifier = Modifier.padding(bottom = 8.dp)) }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            onFilters?.let { RcButton(if (filtersOn == 0) "Filters" else "Filters ($filtersOn)", it) }
            RcButton(sortLabel, onSort)
            if (filtersOn > 0) RcButton("Clear", onClear)
            Box(Modifier.height(28.dp), contentAlignment = Alignment.Center) {
                Text(namesShown(shown), color = c.muted, fontSize = 12.sp, style = Tabular)
            }
        }
    }
}

/** The filter sheet (W6): v1's filters in v1's order, each under its bar words; every change applies at once. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun FilterSheet(
    state: FilterState,
    onChange: (FilterState) -> Unit,
    query: String,
    onQuery: (String) -> Unit,
    meta: FilterMeta,
    now: LocalDate,
    sectors: Map<String, TreeNode>,
    themes: Map<String, TreeNode>,
    /** null while the rows it counts are still being read (SEC 13F). */
    shown: Int?,
    /** false on a payload scored before v6: no rule toggles, as v1 (its notice is on the board). */
    rules: Boolean = true,
    chips: RuleChips = FUND_RULES,
    /** false where the screen has a search of its own over the list (Co-movement's Find). */
    search: Boolean = true,
    /** false on a board that has no themes (Relatedness). */
    theme: Boolean = true,
    /** false on a board without v1's Earnings filter (SEC 13F). */
    earnings: Boolean = true,
) {
    val c = LocalRc.current
    val bar = barFilters(state, meta, now, chips = chips).associateBy { it.id }
    fun title(id: String) = bar.getValue(id).let { "${it.label} · ${it.value}" }
    Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 12.dp).padding(bottom = 16.dp)) {
        if (rules && chips.chips.isNotEmpty()) {
            SheetTitle(title("rules"))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                chips.chips.forEach { (k, label) ->
                    RcToggle(label, k in state.rules) { onChange(state.copy(rules = if (k in state.rules) state.rules - k else state.rules + k)) }
                }
            }
        }
        SheetTitle(title("index"))
        val keys = listOf("all") + meta.indexes
        RcSegmented(keys.map { it to if (it == "all") "All" else meta.indexLabels[it] ?: it }, state.index) { onChange(state.copy(index = it)) }
        SheetTitle(title("mc"))
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            MC_BUCKETS.forEach { b ->
                val on = b.key in state.mc.b
                RcToggle("${b.label} ${b.range}", on, enabled = on || b.max > (meta.floorMc ?: 0.0)) {
                    onChange(state.copy(mc = state.mc.copy(b = if (on) state.mc.b - b.key else state.mc.b + b.key)))
                }
            }
        }
        McRange(state, onChange)
        SheetTitle(title("gics"))
        Cascade("Sector", GICS_LEVELS, sectors, state.gics, unthemed = false) { onChange(state.copy(gics = it)) }
        if (theme) {
            SheetTitle(title("theme"))
            Cascade("Theme", THEME_LEVELS, themes, state.theme, unthemed = true) { onChange(state.copy(theme = it)) }
        }
        if (earnings) {
            SheetTitle(title("earnings"))
            EARN_KEYS.forEach { k -> RadioRow(weekLabel(k, now), state.earn == k) { onChange(state.copy(earn = k)) } }
            if (meta.earningsMode == "mark") RadioRow("Filter (remove names outside the week)", state.earnFilter) { onChange(state.copy(earnFilter = !state.earnFilter)) }
        }
        if (search) {
            SheetTitle("Search")
            RcField(query, "Search ticker / company", onQuery, Modifier.fillMaxWidth())
        }
        Row(Modifier.fillMaxWidth().height(36.dp).padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            RcButton("Clear", { onChange(chips.start()); onQuery("") })
            Spacer(Modifier.weight(1f))
            Text(shown?.let(::namesShown) ?: "Loading rows…", color = c.muted, fontSize = 12.sp, style = Tabular)
        }
    }
}

/** The size bounds in $ millions, v1's preset and "All sizes". */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun McRange(state: FilterState, onChange: (FilterState) -> Unit) {
    fun millions(v: Double?) = v?.let { jsString(JsonPrimitive(it / 1e6)) } ?: ""
    var min by remember(state.mc.min) { mutableStateOf(millions(state.mc.min)) }
    var max by remember(state.mc.max) { mutableStateOf(millions(state.mc.max)) }
    fun read(v: String) = v.trim().toDoubleOrNull()?.times(1e6)
    FlowRow(Modifier.padding(top = 6.dp), horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        RcField(min, "min \$M", { min = it }, Modifier.width(84.dp), number = true)
        RcField(max, "max \$M", { max = it }, Modifier.width(84.dp), number = true)
        RcButton("Apply", { onChange(state.copy(mc = state.mc.copy(min = read(min), max = read(max)))) })
        RcButton(MC_PRESET_LABEL, { onChange(state.copy(mc = MC_PRESET)) })
        RcButton("All sizes", { onChange(state.copy(mc = Mc())) })
    }
}

/** A cascade, one chip row per level, as deep as the picked node has children (the web's selects). */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Cascade(label: String, levels: List<String>, nodes: Map<String, TreeNode>, picked: Choice?, unthemed: Boolean, onPick: (Choice?) -> Unit) {
    val path = if (picked == null || picked.key == UNTHEMED) emptyList() else pathTo(nodes, picked.key)
    fun choice(k: String) = nodes.getValue(k).let { Choice(k, it.label, it.level) }
    var parent = ""
    for (i in 0..path.size) {
        val kids = childrenOf(nodes, parent)
        if (kids.isEmpty() && !(i == 0 && unthemed)) break
        val p = parent
        FlowRow(Modifier.padding(bottom = 6.dp), horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            val none = path.getOrNull(i) == null && !(i == 0 && picked?.key == UNTHEMED)
            RcToggle(if (i == 0) "All ${label.lowercase()}s" else "Any ${levels.getOrElse(i) { "" }}", none) { onPick(if (p.isEmpty()) null else choice(p)) }
            kids.forEach { k -> RcToggle(nodes.getValue(k).label, path.getOrNull(i) == k) { onPick(choice(k)) } }
            if (i == 0 && unthemed) RcToggle("Unthemed (no 10-K profile yet)", picked?.key == UNTHEMED) { onPick(Choice(UNTHEMED, "Unthemed", 1)) }
        }
        if (i < path.size) parent = path[i]
    }
}

@Composable
private fun RadioRow(label: String, on: Boolean, onClick: () -> Unit) {
    val c = LocalRc.current
    Row(Modifier.fillMaxWidth().height(36.dp).clickable(onClick = onClick), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(14.dp).clip(CircleShape).border(1.5.dp, if (on) c.accent else c.inputBorder, CircleShape).padding(3.dp)) {
            if (on) Box(Modifier.size(8.dp).clip(CircleShape).background(c.accent))
        }
        Spacer(Modifier.width(8.dp))
        Text(label, color = c.fg, fontSize = 12.5.sp, maxLines = 1)
    }
}

/** The sort sheet (W20): v1's order, then every sortable column; a tap sorts descending, a second tap reverses. */
@Composable
fun SortSheet(columns: List<ScreenColumn>, sort: Sort?, onSort: (Sort?) -> Unit) {
    val c = LocalRc.current
    Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 12.dp).padding(bottom = 16.dp)) {
        SheetTitle("Sort")
        SortItem("Default order", if (sort == null) "✓" else "", sort == null) { onSort(null) }
        sortTargets(columns).forEach { (key, label) ->
            val on = sort?.key == key
            SortItem(label, if (!on) "" else if (sort!!.desc) "↓ high first" else "↑ low first", on) { onSort(nextSort(sort, key)) }
        }
        Text("A missing value sorts last either way.", color = c.muted, fontSize = 11.sp, modifier = Modifier.padding(top = 8.dp))
    }
}

@Composable
private fun SortItem(label: String, mark: String, on: Boolean, onClick: () -> Unit) {
    val c = LocalRc.current
    Row(Modifier.fillMaxWidth().height(36.dp).clickable(onClick = onClick), verticalAlignment = Alignment.CenterVertically) {
        Text(label, color = if (on) c.accent else c.fg, fontSize = 13.sp, modifier = Modifier.weight(1f))
        Text(mark, color = c.accent, fontSize = 12.sp)
    }
    HorizontalDivider(color = c.border)
}

/** The bar's sort button words. */
fun sortLabel(columns: List<ScreenColumn>, sort: Sort?): String {
    if (sort == null) return "Sort"
    val label = sortTargets(columns).firstOrNull { it.first == sort.key }?.second ?: return "Sort"
    return "Sort: $label ${if (sort.desc) "↓" else "↑"}"
}

/** The SCAN panel (W2, W3): the regime chip in the header, v1's tiles two a row, then the problems or one "all good" line,
 * and optionally the saved scan settings ([settings]) under them. */
@Composable
fun ScanPanel(head: JsonObject?, kit: ScreenKit = FUND_KIT, tiles: List<Tile> = kit.tiles(head), settings: (@Composable () -> Unit)? = null) {
    val c = LocalRc.current
    val r = headRegime(head)
    val lines = kit.problems(head)
    Column(Modifier.fillMaxWidth().padding(bottom = 8.dp).clip(RoundedCornerShape(10.dp)).background(c.card)) {
        Row(Modifier.fillMaxWidth().height(36.dp).padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            RcTitle("Scan", Modifier.weight(1f))
            if (kit.regime) when (r.tone) {
                "pos" -> Chip("Regime ${codeWord(r.label)}", c.pos, c.posSoft)
                "neg" -> Chip("Regime ${codeWord(r.label)}", c.neg, c.negSoft)
                else -> Chip("Regime ${codeWord(r.label)}", c.fg, c.card2)
            }
        }
        HorizontalDivider(color = c.border)
        Column(Modifier.fillMaxWidth().padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            tiles.chunked(2).forEach { pair ->
                Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    pair.forEach { t ->
                        Column(Modifier.weight(1f).fillMaxHeight().clip(RoundedCornerShape(8.dp)).background(c.card).border(1.dp, c.border, RoundedCornerShape(8.dp)).padding(10.dp)) {
                            Text(t.label, color = c.muted, fontSize = 11.sp, maxLines = 1)
                            Text(t.value, color = c.bright, fontSize = 20.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
                            Text(t.comparison, color = c.muted, fontSize = 11.sp, maxLines = 3)
                        }
                    }
                    if (pair.size == 1) Spacer(Modifier.weight(1f))
                }
            }
        }
        if (head != null) {
            if (lines.isEmpty()) Text(ALL_GOOD_TEXT, color = c.fg, fontSize = 12.5.sp, modifier = Modifier.padding(12.dp, 0.dp, 12.dp, 12.dp))
            else Column(Modifier.padding(bottom = 8.dp)) { lines.forEach { RcBanner(it, c.amber, c.amberSoft) } }
        }
        settings?.invoke()
    }
}

/** One closed fold at the bottom (W4): sub-line, provenance, summary, country line, funnel, help, sources, disclaimer. */
@Composable
fun AboutFold(head: JsonObject?, kit: ScreenKit = FUND_KIT) {
    val c = LocalRc.current
    var open by rememberSaveable { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth().padding(bottom = 8.dp).clip(RoundedCornerShape(10.dp)).background(c.card)) {
        Row(Modifier.fillMaxWidth().heightIn(min = 36.dp).clickable { open = !open }.padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(if (open) "▾" else "▸", color = c.muted, fontSize = 12.sp)
            Spacer(Modifier.width(8.dp))
            Text(ABOUT_TITLE, color = c.fg, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
        }
        if (open) Column(Modifier.padding(12.dp, 0.dp, 12.dp, 12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            kit.about(head).forEach { Text(it, color = c.fg, fontSize = 12.sp) }
        }
    }
}
