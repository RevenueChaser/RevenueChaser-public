package com.revenuechaser.v2

import com.revenuechaser.v2.ui.breakable
import com.revenuechaser.v2.ui.codeWord
import com.revenuechaser.v2.ui.plainDays
import com.revenuechaser.v2.ui.shortDays
import com.revenuechaser.v2.ui.wholeDays
import com.revenuechaser.v2.ui.wordsOf
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Test

/** The phone's side of the web's `format.ts` `plainDays` and `wordsOf`. */
class PlainTextTest {
    @Test fun anIsoDayIsWrittenAsAReaderWritesIt() {
        assertEquals("filed 3 Nov 2026, read 9 Dec 2026 04:10 UTC", plainDays("filed 2026-11-03, read 2026-12-09 04:10 UTC"))
        assertEquals("run 4 Jan. 17 Dec 2026.", plainDays("run 04 Jan. 2026-12-17."))
        assertEquals("2–6 Nov rule, the 2-6 Nov report", plainDays("02–06 Nov rule, the 02-06 Nov report"))
    }

    @Test fun aHeaderLeavesThisYearOut() {
        val now = java.time.Instant.parse("2026-12-31T17:00:00Z").toEpochMilli()
        assertEquals("as of 30 Dec", shortDays("as of 2026-12-30", now))
        assertEquals("report of 18 Dec 2025", shortDays("report of 2025-12-18", now))
        assertEquals("1998 to 2016", shortDays("1998 to 2016", now))
    }

    @Test fun aDayDoesNotBreakOverTwoLines() {
        assertEquals("+20 since Tue 22\u00A0Dec", wholeDays("+20 since Tue 22 Dec"))
        assertEquals("close of 30\u00A0Dec\u00A02026", wholeDays("close of 30 Dec 2026"))
        assertEquals("Top 10 Holdings", wholeDays("Top 10 Holdings"))
    }

    @Test fun aJobsNameBreaksAfterItsHyphens() = assertEquals("RC-\u200BNews-\u200BHourly", breakable("RC-News-Hourly"))

    @Test fun aDayInsideANameOrANumberStays() {
        for (kept in listOf("market_2026-12-09.parquet", "2026-12-09.parquet", "nightly-2026-12-09-a1", "/files/2026-12-09", "/api/x?day=2026-12-09", "2026-12-09T04:10", "at 23:05 Dec 4", "1.04 Jan", "2026-13-01"))
            assertEquals(kept, plainDays(kept))
    }

    @Test fun aCodeWordIsAWord() =
        assertEquals(listOf("Risk-on", "Pass", "Unknown", "—", "Mixed", "OK2"), listOf("RISK-ON", "PASS", "UNKNOWN", "—", "Mixed", "OK2").map(::codeWord))

    @Test fun anAnswersWordsAreSaidAndItsIdsStay() {
        val o = Json.parseToJsonElement("""{"ticker":"a","line":"a","rows":[{"key":"a","text":"a"}],"at":[1,2],"n":null}""").jsonObject
        assertEquals("""{"ticker":"a","line":"b","rows":[{"key":"a","text":"b"}],"at":[1,2],"n":null}""", wordsOf(o, setOf("ticker", "key")) { it.replace("a", "b") }.toString())
    }
}
