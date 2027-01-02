package com.revenuechaser.v2

import com.revenuechaser.v2.ui.Today
import com.revenuechaser.v2.ui.arr
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.objects
import com.revenuechaser.v2.ui.parseToday
import com.revenuechaser.v2.ui.sessionClock
import com.revenuechaser.v2.ui.str
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/** The web's invented day, written by v1's own readers from `module_welcome/tests/welcome_rows.py`. */
private val SAMPLE: JsonObject by lazy { Json.parseToJsonElement(File("../../web/src/today/today.sample.json").readText()).jsonObject }
fun todayAnswer(key: String): Today = parseToday(SAMPLE.obj(key)!!.toString().encodeToByteArray())

/** The words are the server's; `module_welcome/tests/test_welcome_v2.py` holds them to v1's page. */
class TodayTest {
    private val day = todayAnswer("day")
    private val none = todayAnswer("none")
    private val raw = SAMPLE.obj("day")!!

    @Test fun theHeaderIsV1sDayAndTheMinuteItWasBuilt() {
        assertEquals("10 November 2026", day.title)
        assertEquals("Tuesday · times Amsterdam · page built at 09:00", day.sub)
    }

    /** `v1.test.ts` holds the same words to v1's own script. */
    @Test fun theSessionLineSaysV1sWordsBeforeAtAndAfterTheOpenAndTheClose() {
        val (open, close) = day.sessions.first()
        fun at(seconds: Double) = sessionClock(day.sessions, seconds)
        assertEquals("closed" to "US market closed · opens Tuesday 15:30", at(open - 6 * 3600))
        assertEquals("pre" to "Pre-market · 1 h 30 min to the open 15:30", at(open - 90 * 60))
        assertEquals("open" to "US market open · 6 h 30 min to the close (22:00)", at(open))
        assertEquals("open" to "US market open · 5 min to the close (22:00)", at(close - 5 * 60))
        assertEquals("closed" to "US market closed · opens Wednesday 15:30", at(close))
        assertEquals("closed" to "No session data (refresh the page)", sessionClock(emptyList(), open))
    }

    @Test fun theCalendarKeepsTheHighlightTheNextTwoAndTheIpoLine() {
        val h = day.highlight!!
        assertEquals(listOf("14:30", "CPI, Y/Y%", "●●●", "high importance", "3.6%", "3.7%"), listOf(h.at, h.event, h.dots, h.dotsSay, h.forecast, h.previous))
        assertEquals(listOf("16:00", "19:00"), day.next.map { it.at })
        assertEquals("IPOs · 1 today · 1 priced in the last 7 days · 2 expected", day.ipo)
        assertEquals("News board", day.calendarOpen)
    }

    @Test fun theHeadlinesKeepTheirTimeNamesAndBadge() {
        assertEquals(raw.obj("headlines")!!.objects("rows").map { it.str("headline") }, day.headlines.map { it.text })
        assertEquals(listOf(null, "X id", null), day.headlines.map { it.badge?.word })
        assertNull("Stored text that is no web address is no link", day.headlines.last().url)
    }

    @Test fun bothEarningsDaysKeepTheirOrderTheMarkAndHowManyMore() {
        assertEquals(listOf("Today · Tuesday 10 November · 10 companies", "Wednesday 11 November · 10 companies"), day.days.map { it.title })
        assertEquals(listOf(8, 8), day.days.map { it.rows.size })
        assertEquals(listOf("ZQAF", "ZQBB"), day.days.map { d -> d.rows.single { it.mine }.ticker })
        assertEquals("ZQAF" to "±9.3%", day.days[0].rows[0].let { it.ticker to it.move })
        assertEquals("and 2 more companies", day.days[0].more)
    }

    @Test fun aTileCarriesItsChangeItsLineInWordsAndItsDayAndARiseCanBeBad() {
        assertEquals(listOf("S&P 500", "VIX", "US 10-year yield", "MOVE (bond volatility)"), day.tiles.map { it.label })
        assertEquals(listOf(1, -1, 0, 1), day.tiles.map { it.tone })
        val spx = day.tiles[0]
        assertEquals(listOf("6,012.50", "▲ +38.25 (0.64%)", "Last 20 closes: lowest 5,900.00, highest 6,012.50", "9 Nov close"), listOf(spx.value, spx.sub, spx.lineSay, spx.note))
        assertEquals(20, spx.line!!.size)
    }

    @Test fun theFilesKeepTheirStateTheFaultsWordsAndTheirAge() {
        assertEquals("3 files with a problem", day.filesHead)
        assertEquals(listOf("warn", "warn", "bad", "ok"), day.files.map { it.tone })
        assertEquals(listOf("Options", "✕ error", "The last build did not finish", "HTTP 503 from the provider", "1 h ago"), day.files[2].let { listOf(it.name, it.state, it.errorWords, it.error, it.ago) })
        assertEquals("a file whose last build went well", "An earlier build did not finish", day.files[0].errorWords)
    }

    @Test fun anEmptyStoreSaysV1sReasonOnEveryCard() {
        assertTrue(listOf(none.calendarEmpty, none.headlinesEmpty, none.earningsEmpty, none.marketEmpty, none.filesEmpty).none { it.isEmpty() })
        assertTrue(none.tiles.isEmpty() && none.files.isEmpty() && none.highlight == null)
    }

    @Test fun anAnswerThatIsNotTheDayIsAFailedReadWithItsReason() {
        val e = assertThrows(IllegalStateException::class.java) { parseToday("""{"ok":false,"message":"The store is locked.","remedy":"Wait for the build."}""".encodeToByteArray()) }
        assertEquals("The store is locked. Wait for the build", e.message)
        assertThrows(IllegalStateException::class.java) { parseToday("""{"ok":true}""".encodeToByteArray()) }
    }
}
