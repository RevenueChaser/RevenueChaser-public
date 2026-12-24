package com.revenuechaser.v2.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.runJob
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withContext
import java.time.DayOfWeek
import java.time.LocalDate
import java.time.YearMonth

/*
 * A board's Fetch on the phone, the twin of the web's `components/days.tsx` and `earnings/FetchDays.tsx`: the run v1's own button
 * starts, for the days that are picked. The dashboard refuses it while anything else runs.
 */

/** [running] is the line while the job goes, [said] what its end has to say: true for a job that is done. */
data class FetchNow(val running: String? = null, val said: String? = null, val ok: Boolean = true)

class BoardFetch(private val door: Door, private val route: String, private val field: String) {
    val state = MutableStateFlow(FetchNow())

    /** Runs the Fetch of [days] to its end; false when it did not start or failed. A second press while one goes does nothing. */
    suspend fun run(days: List<String>, pollMs: Long = 2_000L): Boolean {
        if (state.value.running != null) return false
        val what = days.singleOrNull() ?: "${days.size} days"
        state.value = FetchNow("Fetch of $what: queued…")
        val end = withContext(Dispatchers.IO) {
            runJob(door, route, mapOf(field to days.joinToString(",")), "Fetch", pollMs) { state.value = FetchNow("Fetch of $what: $it…") }
        }
        state.value = FetchNow(null, end.said, end.ok)
        return end.ok
    }

    fun say(text: String) { state.value = FetchNow(null, text) }
}

/** The line over a board while its Fetch goes, and what its end had to say. */
@Composable
internal fun FetchLine(now: FetchNow) {
    val c = LocalRc.current
    if (now.running != null) RcBanner(now.running, c.accent, c.accentSoft)
    else if (now.said != null) RcBanner(now.said, if (now.ok) c.amber else c.neg, if (now.ok) c.amberSoft else c.negSoft)
}

/** One day of a calendar; the caller picks its colours. [edge] is the day on screen. */
@Composable
internal fun DayTile(day: LocalDate, said: String, soft: Color, ink: Color, edge: Boolean, on: Boolean, modifier: Modifier, onClick: () -> Unit) = Box(
    modifier.height(28.dp).clip(RoundedCornerShape(6.dp)).background(soft)
        .then(if (edge) Modifier.border(1.5.dp, LocalRc.current.accent, RoundedCornerShape(6.dp)) else Modifier)
        .clickable(role = Role.Button, onClick = onClick).semantics { contentDescription = said; selected = on },
    contentAlignment = Alignment.Center,
) { Text("${day.dayOfMonth}", color = ink, fontSize = 12.5.sp, style = Tabular) }

@Composable
internal fun WeekHead() = Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
    listOf("Mo", "Tu", "We", "Th", "Fr").forEach { Text(it, color = LocalRc.current.muted, fontSize = 11.sp, textAlign = TextAlign.Center, modifier = Modifier.weight(1f)) }
}

/** v1's window: the months from 12 weeks back to 8 weeks ahead, each as Monday-to-Friday weeks. */
fun earnMonths(today: LocalDate): List<Pair<YearMonth, List<List<LocalDate?>>>> {
    val monday = today.with(DayOfWeek.MONDAY)
    val last = YearMonth.from(monday.plusWeeks(8).plusDays(6))
    return generateSequence(YearMonth.from(monday.minusWeeks(12))) { it.plusMonths(1) }.takeWhile { it <= last }.map { month ->
        val weeks = mutableListOf<MutableList<LocalDate?>>()
        for (d in 1..month.lengthOfMonth()) {
            val day = month.atDay(d)
            val at = day.dayOfWeek.value - 1
            if (at > 4) continue
            if (weeks.isEmpty() || at == 0) weeks += MutableList(5) { null }
            weeks.last()[at] = day
        }
        month to weeks
    }.toList()
}

/** Turns every day of [days] on, or off when all of them are on, as v1's month heads do. */
fun toggled(picked: Set<LocalDate>, days: List<LocalDate>): Set<LocalDate> = if (picked.containsAll(days)) picked - days.toSet() else picked + days

/** v1's "Load Earnings Today" and "Load Earnings by Day". */
@Composable
internal fun EarningsFetchSheet(today: LocalDate, picked0: Set<LocalDate> = emptySet(), onFetch: (List<String>) -> Unit) = Column(
    Modifier.fillMaxWidth().padding(horizontal = 12.dp), verticalArrangement = Arrangement.spacedBy(6.dp),
) {
    val c = LocalRc.current
    var picked by remember { mutableStateOf(picked0) }
    val months = remember(today) { earnMonths(today) }
    Text("Fetch earnings", color = c.bright, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        RcButton("Fetch today", { onFetch(listOf(today.toString())) })
        RcButton("Fetch selected (${picked.size})", { onFetch(picked.sorted().map { it.toString() }) }, enabled = picked.isNotEmpty())
    }
    CoQuiet("Scores the companies that report on these days, from the stored data; no provider is asked. The result replaces this board, on the web too.")
    LazyColumn(state = rememberLazyListState(months.indexOfFirst { it.first == YearMonth.from(today) }.coerceAtLeast(0)), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        items(months, key = { it.first.toString() }) { (month, weeks) ->
            val all = weeks.flatten().filterNotNull()
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Row(Modifier.fillMaxWidth().padding(top = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text("$month", color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                    RcButton("All weekdays", { picked = toggled(picked, all) }, Modifier.semantics { contentDescription = "Select every weekday in $month" })
                }
                WeekHead()
                weeks.forEach { week ->
                    Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                        week.forEach { d ->
                            if (d == null) return@forEach Spacer(Modifier.weight(1f))
                            val on = d in picked
                            DayTile(d, "$d", if (on) c.accent else c.card2, if (on) c.card else c.fg, edge = d == today, on = on, modifier = Modifier.weight(1f)) { picked = toggled(picked, listOf(d)) }
                        }
                    }
                }
            }
        }
        item { Spacer(Modifier.height(16.dp)) }
    }
}
