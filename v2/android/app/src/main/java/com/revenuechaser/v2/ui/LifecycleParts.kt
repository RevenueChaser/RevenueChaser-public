package com.revenuechaser.v2.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.runtime.Composable
import androidx.compose.ui.unit.dp

/** The seven sections of Lifecycle's sheet, always in one order; an empty one shows "—" (W14). */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun LifecycleSections(r: ScreenRow, nowMs: Long) {
    val c = LocalRc.current
    val p = r.payload
    LIFECYCLE_SECTIONS.forEach { title ->
        SheetTitle(title)
        when (title) {
            "Why here" -> Lines(whyLines(p))
            "Peak and low" -> Lines(peakLines(p, nowMs))
            "Chart" -> Lines(chartLines(p))
            "Business" -> Lines(businessLines(p, nowMs))
            "Sector" -> SheetLine(listOfNotNull(p.str("sector"), p.str("industry")).joinToString(" · ").ifEmpty { DASH })
            "Themes and indexes" -> {
                val tags = p.arr("themes").mapNotNull { jsString(it) }.take(3) + p.arr("index").mapNotNull { jsString(it) }
                if (tags.isEmpty()) SheetLine(DASH) else FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) { tags.forEach { Chip(it, c.fg, c.card2) } }
            }
            else -> {
                val flags = lifecycleFlags(p, nowMs)
                if (flags.isEmpty()) SheetLine(DASH) else flags.forEach { (flag, why) -> Chip(flag, c.amber, c.amberSoft); SheetLine(why) }
            }
        }
    }
}

@Composable
private fun Lines(texts: List<String>) = if (texts.isEmpty()) SheetLine(DASH) else texts.forEach { SheetLine(it) }
