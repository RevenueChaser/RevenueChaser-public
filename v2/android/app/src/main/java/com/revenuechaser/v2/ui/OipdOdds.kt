package com.revenuechaser.v2.ui

import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Text
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.Door
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject

/*
 * The "Fed & CPI" view of Implied Probability (#1819), the twin of the web's `v2/web/src/oipd/Odds.tsx`: what Kalshi's contracts say
 * about the next two Fed decisions and the next CPI and core CPI, in the words `module_oipd/odds.py` writes. The permission keeps the
 * numbers on the server, so this phone holds them in memory only: they are read with `Door.getText`, never through the repository.
 */

const val OIPD_ODDS_PATH = "api/v1/proxy/api/oipd/odds"

/** A Fed meeting or an inflation release; a row is one contract, a text for each of the answer's columns. */
class OipdOddsBlock(o: JsonObject) {
    val title = o.str("title") ?: ""
    val about = o.str("about")
    val line = o.str("line")
    val rows = o.arr("rows").mapNotNull { it as? JsonArray }.map { it.map(::textOf) }
}
class OipdOddsAnswer(o: JsonObject) {
    val read = o.str("read") ?: ""
    val asof = o.str("asof")
    val old = o.truthy("old")
    val note = o.str("note") ?: ""
    val columns = o.texts("columns")
    val blocks = (o.objects("fed") + o.objects("inflation")).map(::OipdOddsBlock)
}
fun parseOipdOdds(body: String): OipdOddsAnswer {
    val o = json.parseToJsonElement(body) as JsonObject
    check(o.truthy("ok") && "columns" in o) { leapsReason(o) ?: o.str("detail")?.removeSuffix(".") ?: "the answer is not readable" }
    return OipdOddsAnswer(o)
}

/** The outcome and its chance on one line, what is quoted and traded in two lines under it. */
fun oipdOddsRows(d: OipdOddsAnswer, block: OipdOddsBlock) = block.rows.map { row ->
    fun named(from: Int, to: Int) = (from..to).joinToString(" · ") { "${d.columns.getOrNull(it) ?: ""} ${row.getOrNull(it) ?: DASH}" }
    RcPair(row.getOrNull(0) ?: "", row.getOrNull(1) ?: DASH, strong = true, note = "${named(2, 4)}\n${named(5, 6)}")
}

/** What the view shows: a failed read says why and keeps the numbers read before; a login that is [refused] keeps none. */
data class OipdOddsRead(val answer: OipdOddsAnswer? = null, val reading: Boolean = true, val failed: String? = null, val refused: Boolean = false)

class OipdOddsState(private val door: Door) {
    val read = MutableStateFlow<OipdOddsRead?>(null)
    private var turn = 0

    suspend fun open() {
        val mine = ++turn
        read.value = read.value?.copy(reading = true) ?: OipdOddsRead()
        val got = try {
            val (code, body) = withContext(Dispatchers.IO) { door.getText(OIPD_ODDS_PATH) }
            withContext(Dispatchers.Default) {
                runCatching { parseOipdOdds(body) }.fold({ OipdOddsRead(it, reading = false) }, { OipdOddsRead(null, false, it.message.takeIf { _ -> it is IllegalStateException } ?: "HTTP $code", refused = code == 403) })
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            OipdOddsRead(null, reading = false, failed = e.javaClass.simpleName)
        }
        if (mine == turn) read.value = if (got.answer == null && !got.refused) got.copy(answer = read.value?.answer) else got
    }
}

internal fun LazyListScope.oipdOdds(read: OipdOddsRead?) {
    val d = read?.answer
    if (read?.failed != null && !read.reading) item {
        RcNotice(if (read.refused) "${read.failed}." else if (d == null) "The odds did not load (${read.failed}). Press Refresh to try again." else "The odds below were read before; they could not be read now (${read.failed}).")
    }
    if (d == null) {
        if (read == null || read.reading) item {
            CoPanel {
                CoQuiet("Reading the stored odds…")
                RcSkeletonRows(listOf(1.6f, 1f, 1f))
            }
        }
        return
    }
    item {
        CoPanel {
            CoQuiet(d.read, if (d.old) LocalRc.current.amber else LocalRc.current.muted)
            CoQuiet(d.note)
        }
    }
    items(d.blocks) { block ->
        val c = LocalRc.current
        CoPanel {
            Text(block.title, color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
            block.about?.let { CoQuiet(it) }
            block.line?.let { Text(it, color = c.fg, fontSize = 12.5.sp, style = Tabular) }
            if (block.rows.isNotEmpty()) RcPairs(oipdOddsRows(d, block))
        }
    }
}
