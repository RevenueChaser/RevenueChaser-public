package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Feed
import com.revenuechaser.v2.ui.feedLine
import com.revenuechaser.v2.ui.marketOpen
import com.revenuechaser.v2.ui.quoteTime
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant
import java.time.ZoneId
import java.time.ZonedDateTime

class LiveTest {
    private fun ny(y: Int, m: Int, d: Int, h: Int, min: Int): Long =
        ZonedDateTime.of(y, m, d, h, min, 0, 0, ZoneId.of("America/New_York")).toInstant().toEpochMilli()

    private fun feed(
        state: String = "live",
        since: String = "",
        linesUsed: String = "",
        lastError: String = "",
        notLive: Map<String, String> = emptyMap(),
    ) = Feed(state, since, linesUsed, lastError, notLive)

    @Test fun marketOpenIsNewYorkWeekdays0930To1600() {
        // Tue 15 Dec 2026
        assertTrue(marketOpen(ny(2026, 12, 15, 10, 0)))
        assertFalse(marketOpen(ny(2026, 12, 15, 9, 29)))
        assertTrue(marketOpen(ny(2026, 12, 15, 9, 30)))
        assertFalse(marketOpen(ny(2026, 12, 15, 16, 0)))
        // Sat 19 Dec 2026 10:00 New York
        assertFalse(marketOpen(ny(2026, 12, 19, 10, 0)))
        // Sun 20 Dec 2026 10:00 New York
        assertFalse(marketOpen(ny(2026, 12, 20, 10, 0)))
    }

    @Test fun feedLineSaysWhatTheFeedIsDoing() {
        assertEquals("muted" to "Connecting to the live feed", feedLine(feed(), false, true, null))

        assertEquals("amber" to "Feed down · door 502", feedLine(feed("down", lastError = "door 502"), true, true, null))
        assertEquals("amber" to "Feed down", feedLine(feed("down"), true, true, null))
        val since = 1700000000L * 1000
        val hhmm = Instant.ofEpochMilli(since).atZone(ZoneId.of("Europe/Amsterdam"))
            .format(java.time.format.DateTimeFormatter.ofPattern("HH:mm"))
        assertEquals("amber" to "Feed down since $hhmm", feedLine(feed("down", since = "1700000000"), true, true, null))

        assertEquals(
            "amber" to "Feed stale · the ingest stopped answering",
            feedLine(feed("stale"), true, true, null),
        )

        assertEquals("muted" to "Market closed", feedLine(feed(), true, false, null))
        val last = Instant.parse("2026-12-18T09:00:00Z").toEpochMilli()
        assertEquals(
            "muted" to "Market closed · last quote 10:00",
            feedLine(feed(), true, false, last),
        )

        assertEquals("pos" to "Live · 12 lines", feedLine(feed(linesUsed = "12"), true, true, null))
        assertEquals("pos" to "Live · 0 lines", feedLine(feed(linesUsed = ""), true, true, null))
    }

    @Test fun quoteTimeIsSecondsUnderAMinuteThenAmsterdamWallTime() {
        val now = Instant.parse("2026-12-18T09:00:30Z").toEpochMilli()
        assertEquals("12s", quoteTime(now / 1000.0 - 12.4, now))
        assertEquals("0s", quoteTime(now / 1000.0 + 5.0, now))
        assertEquals("09:58", quoteTime((now / 1000.0) - 120.0, now))
    }
}
