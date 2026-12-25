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
import androidx.compose.runtime.LaunchedEffect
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
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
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
        val what = days.singleOrNull() ?: "${days.size} days"
        return follow(route, mapOf(field to days.joinToString(",")), "Fetch", "Fetch of $what", pollMs)
    }

    /** Earnings Radar: the page the last Fetch replaced stands again. */
    suspend fun putBack(page: String, pollMs: Long = 2_000L) = follow("$route/put-back", mapOf("page" to page), "Put back", "The page before this one", pollMs)

    private suspend fun follow(route: String, form: Map<String, String>, word: String, what: String, pollMs: Long): Boolean {
        if (state.value.running != null) return false
        state.value = FetchNow("$what: queued…")
        val end = withContext(Dispatchers.IO) { runJob(door, route, form, word, pollMs) { state.value = FetchNow("$what: $it…") } }
        state.value = FetchNow(null, end.said, end.ok)
        return end.ok
    }

    fun say(text: String) { state.value = FetchNow(null, text) }
}

/** One page in the Fetch window's words: how many companies it holds ([names] is null on a page of an older version). */
data class EarnPage(val names: Int?, val lastSync: String, val id: String? = null) {
    val said get() = listOf(names?.let(::companies) ?: "a page of an older version", if (lastSync.isEmpty()) "" else "last sync $lastSync").filter { it.isNotEmpty() }.joinToString(", ")
}

/** What `/api/earnings/v2/before-fetch` answers for the picked days: the page that stands, the companies the days would bring at
 * most, and the page before this one. [down] says why there is no answer. The web's `beforeSaid` in `earnings/FetchDays.tsx`. */
data class EarnBefore(val board: EarnPage? = null, val picked: Int = 0, val uncovered: Int = 0, val kept: EarnPage? = null, val down: String? = null) {
    val stands get() = if (board?.names == 0) "The board shows no company now." else "On the board now: ${board?.said}."
    /** Fewer companies would stand after the Fetch. */
    val loses get() = picked > 0 && (board?.names ?: Int.MAX_VALUE) > picked
    fun comes(what: String): String {
        val reach = if (uncovered > 0) " The stored calendar does not reach $uncovered of these days." else ""
        return when {
            picked == 0 -> "The stored calendar has no report for $what. A Fetch leaves the board as it is.$reach"
            else -> "A Fetch for $what ${if (board?.names == 0) "brings" else "replaces them with"} at most ${companies(picked)}.$reach"
        }
    }
}

private fun companies(n: Int) = if (n == 1) "1 company" else "$n companies"

fun earnBeforePath(days: List<String>) = "api/v1/proxy/api/earnings/v2/before-fetch?dates=${days.joinToString(",")}"

fun parseEarnBefore(code: Int, body: String): EarnBefore {
    val o = runCatching { Json.parseToJsonElement(body).jsonObject }.getOrNull()
    fun page(key: String) = (o?.get(key) as? JsonObject)?.let { p ->
        EarnPage((p["names"] as? JsonPrimitive)?.intOrNull, (p["last_sync"] as? JsonPrimitive)?.contentOrNull.orEmpty(), (p["id"] as? JsonPrimitive)?.contentOrNull)
    }
    val picked = o?.get("picked") as? JsonObject
    val board = page("board")
    if (code !in 200..299 || board == null || picked == null) {
        return EarnBefore(down = listOf("error", "detail").firstNotNullOfOrNull { (o?.get(it) as? JsonPrimitive)?.contentOrNull } ?: "HTTP $code")
    }
    fun count(key: String) = (picked[key] as? JsonPrimitive)?.intOrNull ?: 0
    return EarnBefore(board, count("names"), count("days_not_covered"), page("kept"))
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
internal fun EarningsFetchSheet(
    today: LocalDate, picked0: Set<LocalDate> = emptySet(), read: suspend (List<String>) -> EarnBefore? = { null }, before0: EarnBefore? = null,
    onPutBack: (String) -> Unit = {}, onFetch: (List<String>) -> Unit,
) = Column(
    Modifier.fillMaxWidth().padding(horizontal = 12.dp), verticalArrangement = Arrangement.spacedBy(6.dp),
) {
    val c = LocalRc.current
    var picked by remember { mutableStateOf(picked0) }
    val months = remember(today) { earnMonths(today) }
    var before by remember { mutableStateOf(before0) }
    val asked = picked.sorted().ifEmpty { listOf(today) }.map { it.toString() }
    LaunchedEffect(asked) {
        if (before0 != null) return@LaunchedEffect
        before = null
        delay(250)                          // a moment after the last press on a day
        before = read(asked)
    }
    Text("Fetch earnings", color = c.bright, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        RcButton("Fetch today", { onFetch(listOf(today.toString())) })
        RcButton("Fetch selected (${picked.size})", { onFetch(picked.sorted().map { it.toString() }) }, enabled = picked.isNotEmpty())
    }
    CoQuiet("Scores the companies that report on these days, from the stored data; no provider is asked. The result replaces this board, on the web too; the page that stands is kept.")
    val b = before
    when {
        b == null -> CoQuiet("Counting the companies…")
        b.down != null -> CoQuiet("The companies could not be counted (${b.down}). A Fetch still works.")
        else -> {
            CoQuiet(b.stands)
            val comes = b.comes(if (picked.isEmpty()) "today" else asked.singleOrNull() ?: "the ${asked.size} picked days")
            if (b.loses) RcBanner(comes, c.amber, c.amberSoft) else CoQuiet(comes)
            b.kept?.let { kept ->
                CoQuiet("The page before this one: ${kept.said}.")
                RcButton("Put it back", { onPutBack(kept.id.orEmpty()) })
            }
        }
    }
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
