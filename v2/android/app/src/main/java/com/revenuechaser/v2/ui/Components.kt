package com.revenuechaser.v2.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Where a cell stands decides its alignment: leftmost left, middle centred, rightmost right (contract §11). */
enum class Place(val align: TextAlign, val box: Alignment) {
    Left(TextAlign.Start, Alignment.CenterStart),
    Middle(TextAlign.Center, Alignment.Center),
    Right(TextAlign.End, Alignment.CenterEnd),
}

/** A 28 dp control, the phone size everywhere (rules/ui-design.md "Phone first"). */
@Composable
fun RcButton(label: String, onClick: () -> Unit, modifier: Modifier = Modifier, enabled: Boolean = true) {
    val c = LocalRc.current
    Box(
        modifier.height(28.dp).clip(RoundedCornerShape(6.dp)).border(1.dp, c.inputBorder, RoundedCornerShape(6.dp))
            .background(c.inputBg).clickable(enabled = enabled, onClick = onClick).alpha(if (enabled) 1f else 0.55f)
            .padding(horizontal = 10.dp),
        contentAlignment = Alignment.Center,
    ) { Text(label, color = c.fg, fontSize = 12.5.sp, maxLines = 1) }
}

/** Where the mark of a [RcRangeBar] stands, 0 to 1; null without a value or a span (web `RangeBar`). */
fun rangeShare(low: Double, high: Double, value: Double?): Float? =
    if (value == null || high <= low) null else ((value - low) / (high - low)).coerceIn(0.0, 1.0).toFloat()

/** `range-bar`: an in-row graphic (contract §9), its two ends labelled. */
@Composable
fun RcRangeBar(low: Double, high: Double, value: Double?, lowLabel: String, highLabel: String) {
    val c = LocalRc.current
    Row(Modifier.fillMaxWidth().height(28.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(lowLabel, color = c.muted, fontSize = 12.sp, style = Tabular)
        BoxWithConstraints(Modifier.weight(1f).padding(horizontal = 8.dp).height(8.dp), contentAlignment = Alignment.CenterStart) {
            Box(Modifier.fillMaxWidth().height(4.dp).clip(CircleShape).background(c.border))
            rangeShare(low, high, value)?.let { at ->
                Box(Modifier.offset(x = (maxWidth - 8.dp) * at).size(8.dp).clip(CircleShape).background(c.accent))
            }
        }
        Text(highLabel, color = c.muted, fontSize = 12.sp, style = Tabular)
    }
}

/** Header strip (contract §7): the title · scope after a dot, smaller · a count badge. */
@Composable
fun RcPanelHeader(title: String, scope: String?, count: Int?) {
    val c = LocalRc.current
    Row(Modifier.fillMaxWidth().heightIn(min = 36.dp).padding(horizontal = 12.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        RcTitle(title, if (scope == null) Modifier.weight(1f) else Modifier.alignByBaseline(), maxLines = if (scope == null) 2 else 1)
        if (scope != null) Text(
            " · $scope", color = c.muted, fontSize = 12.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f).alignByBaseline().padding(end = 6.dp),
        )
        if (count != null) {
            Box(Modifier.clip(RoundedCornerShape(999.dp)).background(c.accentSoft).padding(horizontal = 8.dp, vertical = 2.dp)) {
                Text(coWhole(count), color = c.accent, fontSize = 11.sp, style = Tabular)
            }
        }
    }
}

/** The title of a card, a sheet or a group of cards: larger and bolder than any row under it. */
@Composable
fun RcTitle(text: String, modifier: Modifier = Modifier, maxLines: Int = Int.MAX_VALUE) = Text(
    text, color = LocalRc.current.bright, fontSize = 18.sp, lineHeight = 23.sp, fontWeight = FontWeight.Bold, maxLines = maxLines,
    overflow = TextOverflow.Ellipsis, modifier = modifier.semantics { heading() },
)

/** A banner that stays in view (contract §8: warnings are never folded away). */
@Composable
fun RcBanner(text: String, tone: Color, soft: Color, error: String? = null) {
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp).clip(RoundedCornerShape(6.dp))
            .background(soft).padding(horizontal = 10.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.size(8.dp).clip(CircleShape).background(tone))
        Spacer(Modifier.width(8.dp))
        Column {
            Text(text, color = LocalRc.current.fg, fontSize = 12.5.sp)
            if (error != null) RcRawError("Error text", error, LocalRc.current.fg)
        }
    }
}

/** A plain sentence that opens the error's own words on a press (#3452): a class name and its message are for the one who mends it. */
@Composable
fun RcRawError(words: String, error: String, color: Color = LocalRc.current.muted) {
    var open by rememberSaveable(error) { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth()) {
        Box(
            Modifier.fillMaxWidth().heightIn(min = 28.dp).clickable(onClickLabel = if (open) "Hide the error text" else "Show the error text") { open = !open },
            contentAlignment = Alignment.CenterStart,
        ) { Text("${if (open) "▾" else "▸"} $words", color = color, fontSize = 11.5.sp, lineHeight = 15.sp) }
        if (open) Text(error, color = LocalRc.current.fg, fontSize = 11.5.sp, lineHeight = 15.sp, modifier = Modifier.padding(start = 12.dp, bottom = 6.dp))
    }
}

/** A plain sentence in place of a body, with its next step as a button where there is one (contract §8). */
@Composable
fun RcNotice(text: String, action: String? = null, onAction: () -> Unit = {}) {
    val c = LocalRc.current
    Column(
        Modifier.fillMaxWidth().padding(8.dp).clip(RoundedCornerShape(10.dp)).background(c.card).padding(12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Text(text, color = c.fg, fontSize = 14.sp)
        if (action != null) RcButton(action, onAction)
    }
}

/** Skeleton bars in the real column layout (contract §8, `RcSkeletonRows`). */
@Composable
fun RcSkeletonRows(columns: List<Float>, rows: Int = 12) {
    val c = LocalRc.current
    Column {
        repeat(rows) {
            Row(Modifier.fillMaxWidth().height(36.dp).padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                columns.forEach { w -> Box(Modifier.weight(w).height(10.dp).clip(RoundedCornerShape(3.dp)).background(c.card2)) }
            }
            HorizontalDivider(color = c.border)
        }
    }
}

/** The symbol tile (contract §9.1): 26 dp monogram, square for a share and a pill for an ETF, a corner mark when
 * the ticker is on any watch list, and — when [onOpen] is given — the watch-list control with a 36 dp hit area. */
@Composable
fun RcSymbolTile(ticker: String, etf: Boolean = false, onList: Boolean = false, onOpen: (() -> Unit)? = null) {
    val c = LocalRc.current
    val tints = listOf(c.data1, c.data2, c.sky, c.amber, c.pos, c.neg)   // MONOGRAM_TINTS, same order as the web
    val tint = tints[(hashTicker(ticker) % tints.size).toInt()]
    val shape = RoundedCornerShape(if (etf) 13.dp else 6.dp)
    Box(
        Modifier.then(if (onOpen != null) Modifier.height(36.dp).clickable(onClickLabel = "Watch lists of $ticker", onClick = onOpen) else Modifier),
        contentAlignment = Alignment.Center,
    ) {
        Box(
            Modifier.size(width = if (etf) 38.dp else 26.dp, height = 26.dp).clip(shape).background(tint.copy(alpha = 0.16f)),
            contentAlignment = Alignment.Center,
        ) {
            Text(monogramLetters(ticker), color = tint, fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
        }
        if (onList) {
            Box(Modifier.align(Alignment.TopEnd).offset(x = 2.dp, y = (-2).dp).size(6.dp).clip(CircleShape).background(c.accent))
        }
    }
}

/** One cell of a grid row: the column's fixed weight, alignment by its place. */
@Composable
fun RowScope.Cell(weight: Float, place: Place, content: @Composable () -> Unit) {
    Box(Modifier.weight(weight), contentAlignment = place.box) { content() }
}

/** The footer line (contract §7): `source · as of … · age · build id`. */
@Composable
fun RcFooter(text: String, maxLines: Int = 3) {
    Text(
        text, color = LocalRc.current.muted, fontSize = 11.sp, style = Tabular, maxLines = maxLines,
        modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp),
    )
}

/** A line of [RcPairs]: [note] says why the value is missing, [grade] is a judgement on it in one word. */
data class RcPair(val label: String, val value: String, val strong: Boolean = false, val note: String? = null, val grade: String? = null)

/** Names and their figures, a line each (the web's `PairList`). The figure stands at the right edge and the name takes the room it leaves. */
@Composable
internal fun RcPairs(rows: List<RcPair>) {
    val c = LocalRc.current
    Column {
        rows.forEach { r ->
            val weight = if (r.strong) FontWeight.SemiBold else FontWeight.Normal
            Row(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                Text(r.label, color = if (r.strong) c.bright else c.muted, fontSize = 12.5.sp, fontWeight = weight, modifier = Modifier.weight(1f).padding(end = 8.dp).alignByBaseline())
                Text(r.value, color = if (r.strong) c.bright else c.fg, fontSize = 12.5.sp, fontWeight = weight, style = Tabular, textAlign = TextAlign.End, modifier = Modifier.widthIn(max = 220.dp).alignByBaseline())
                r.grade?.let { g ->
                    val tone = when (g) { "healthy" -> c.pos; "moderate" -> c.amber; "stressed" -> c.neg; else -> c.muted }
                    Text(g, color = tone, fontSize = 11.5.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(start = 8.dp).alignByBaseline())
                }
            }
            r.note?.let { Text(it, color = c.muted, fontSize = 11.5.sp, lineHeight = 15.sp, modifier = Modifier.padding(bottom = 4.dp)) }
            HorizontalDivider(color = c.border)
        }
    }
}
