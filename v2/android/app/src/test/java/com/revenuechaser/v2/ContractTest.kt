package com.revenuechaser.v2

import com.revenuechaser.v2.ui.hashTicker
import com.revenuechaser.v2.ui.monogramLetters
import com.revenuechaser.v2.ui.parseWatchLists
import org.junit.Assert.assertEquals
import org.junit.Test

class ContractTest {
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
}
