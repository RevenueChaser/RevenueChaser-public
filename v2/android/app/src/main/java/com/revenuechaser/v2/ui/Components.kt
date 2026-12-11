package com.revenuechaser.v2.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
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

/** The 48 dp top bar (contract §6): mark · freshness dot · the theme button. */
@Composable
fun RcTopBar(
    fresh: Color,
    themeLabel: String,
    refreshLabel: String? = null,
    onRefresh: (() -> Unit)? = null,
    onTheme: () -> Unit,
) {
    val c = LocalRc.current
    Row(
        Modifier.fillMaxWidth().height(48.dp).background(c.sidebar).padding(horizontal = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text("RevenueChaser", color = c.bright, fontWeight = FontWeight.SemiBold, fontSize = 16.sp)
        Spacer(Modifier.width(8.dp))
        Box(Modifier.size(8.dp).clip(CircleShape).background(fresh))
        Spacer(Modifier.weight(1f))
        // The screener's REFRESH (D7 = B): no [onRefresh] while its job runs, so the press is disabled.
        if (refreshLabel != null) {
            RcButton(refreshLabel, onRefresh ?: {}, enabled = onRefresh != null)
            Spacer(Modifier.width(8.dp))
        }
        RcButton(themeLabel, onTheme)
    }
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

/** Header strip (contract §7): a 3 dp tick · TITLE · scope after a dot · spacer · a count badge. */
@Composable
fun RcPanelHeader(title: String, scope: String, count: Int?) {
    val c = LocalRc.current
    Row(Modifier.fillMaxWidth().height(36.dp).padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.width(3.dp).height(14.dp).background(c.accent))
        Spacer(Modifier.width(8.dp))
        Text(
            "${title.uppercase()} · ${scope.uppercase()}", color = c.bright, fontSize = 12.5.sp,
            fontWeight = FontWeight.SemiBold, letterSpacing = 0.6.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f),
        )
        if (count != null) {
            Box(Modifier.clip(RoundedCornerShape(999.dp)).background(c.accentSoft).padding(horizontal = 8.dp, vertical = 2.dp)) {
                Text("$count", color = c.accent, fontSize = 11.sp, style = Tabular)
            }
        }
    }
}

/** A banner that stays in view (contract §8: warnings are never folded away). */
@Composable
fun RcBanner(text: String, tone: Color, soft: Color) {
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp).clip(RoundedCornerShape(6.dp))
            .background(soft).padding(horizontal = 10.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.size(8.dp).clip(CircleShape).background(tone))
        Spacer(Modifier.width(8.dp))
        Text(text, color = LocalRc.current.fg, fontSize = 12.5.sp)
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

/** The symbol tile's monogram (contract §9.1): letters from the ticker, the web's tint hash. */
@Composable
fun SymbolTile(ticker: String) {
    val c = LocalRc.current
    val tints = listOf(c.data1, c.data2, c.sky, c.amber, c.pos, c.neg)   // MONOGRAM_TINTS, same order as the web
    val tint = tints[(hashTicker(ticker) % tints.size).toInt()]
    Box(Modifier.size(26.dp).clip(RoundedCornerShape(6.dp)).background(tint.copy(alpha = 0.16f)), contentAlignment = Alignment.Center) {
        Text(monogramLetters(ticker), color = tint, fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
    }
}

/** One cell of a grid row: the column's fixed weight, alignment by its place. */
@Composable
fun RowScope.Cell(weight: Float, place: Place, content: @Composable () -> Unit) {
    Box(Modifier.weight(weight), contentAlignment = place.box) { content() }
}

/** The footer line (contract §7): `source · as of … · age · build id`. */
@Composable
fun RcFooter(text: String) {
    Text(
        text, color = LocalRc.current.muted, fontSize = 11.sp, style = Tabular, maxLines = 2,
        modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp),
    )
}
