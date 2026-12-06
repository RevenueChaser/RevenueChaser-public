package com.revenuechaser.v2

import com.revenuechaser.v2.ui.hashTicker
import com.revenuechaser.v2.ui.money
import com.revenuechaser.v2.ui.monogramLetters
import com.revenuechaser.v2.ui.parseFundamentals
import com.revenuechaser.v2.ui.parseWatchLists
import com.revenuechaser.v2.ui.percent
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ContractTest {
    // Two rows of the live Fundamentals envelope (6 Dec 2026, run e5494df69099), cut to the keys the screen reads;
    // the second with its figures removed, as a row without a filed period arrives.
    private val envelope = """
        {"schema_version":1,"board":"module_fundamentals","run_id":"e5494df69099","data_asof":"2026-12-04",
         "built_at":"2026-12-06T10:00:00+00:00","private":false,"renderer":"generic","layout":null,
         "data":{"rows":[
           {"ticker":"PLTR","name":"Palantir Technologies Inc.","ro40":142.68560023035442,"fcf_margin":0.5562309796851375,"market_cap":410408953600.0,"period":"Q3/2026 vs Q3/2025"},
           {"ticker":"ACLS","name":"Axcelis Technologies, Inc.","ro40":null,"fcf_margin":null,"market_cap":null}]}}
    """.trimIndent().toByteArray()

    @Test fun fundamentalsEnvelopeParses() {
        val b = parseFundamentals(envelope)!!
        assertEquals("2026-12-04", b.asof)
        assertEquals(2, b.rows.size)
        assertEquals(142.68560023035442, b.rows[0].ro40!!, 0.0)
        assertNull(b.rows[1].mcap)
    }

    @Test fun anotherEnvelopeVersionIsRefusedNotMisread() {
        assertNull(parseFundamentals(envelope.decodeToString().replace("\"schema_version\":1", "\"schema_version\":2").toByteArray()))
        assertNull(parseFundamentals("not json".toByteArray()))
    }

    @Test fun watchListsParse() {
        val l = parseWatchLists("""{"ok":true,"lists":[{"id":"index","name":"index","tickers":["SPY","QQQ"]}]}""".toByteArray())!!
        assertEquals(listOf("SPY", "QQQ"), l[0].tickers)
    }

    @Test fun monogramMatchesTheWeb() {
        // components/monogram.ts: FNV-1a, so a name has the same tint on both surfaces.
        assertEquals(1489842955L, hashTicker("AAPL"))
        assertEquals(hashTicker("aapl"), hashTicker("AAPL"))
        assertEquals("BR", monogramLetters("BRK.B"))
    }

    @Test fun formats() {
        assertEquals("$410B", money(410408953600.0))
        assertEquals("$2.1T", money(2.1e12))
        assertEquals("55.6%", percent(0.5562309796851375))
        assertEquals("—", money(null))
    }
}
