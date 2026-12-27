package com.revenuechaser.v2

import com.revenuechaser.v2.ui.ABOUT_TITLE
import com.revenuechaser.v2.ui.ALL_GOOD_TEXT
import com.revenuechaser.v2.ui.DISCLAIMER
import com.revenuechaser.v2.ui.NO_FILTER_MATCH_TEXT
import com.revenuechaser.v2.ui.PRE_V6_TEXT
import com.revenuechaser.v2.ui.SUB_LINE
import com.revenuechaser.v2.ui.aboutLines
import com.revenuechaser.v2.ui.countrySummary
import com.revenuechaser.v2.ui.funnelLine
import com.revenuechaser.v2.ui.funnelRows
import com.revenuechaser.v2.ui.headRegime
import com.revenuechaser.v2.ui.noDataText
import com.revenuechaser.v2.ui.parsePart
import com.revenuechaser.v2.ui.preV6
import com.revenuechaser.v2.ui.problems
import com.revenuechaser.v2.ui.provenance
import com.revenuechaser.v2.ui.regime
import com.revenuechaser.v2.ui.scanTiles
import com.revenuechaser.v2.ui.summaryProse
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The phone's texts around the rows (plan W2-W4, W18): the web's `fund.test.ts` cases, copied by hand so a drift
 * between the two ports, or from v1's words, is red. */
class FundTextTest {
    private fun o(s: String) = Json.parseToJsonElement(s).jsonObject
    private val head = parsePart(fixture("fund-head.json"))!!

    @Test fun statesInV1Words() {
        assertEquals("No names match the current filters.", NO_FILTER_MATCH_TEXT)
        assertEquals("Scored before v6 (data-health gates and the rule toggles). Run a Fetch to rescore.", PRE_V6_TEXT)
        assertNull(noDataText(o("""{"no_data": false}""")))
        assertEquals("No stored scan yet.", noDataText(o("""{"no_data": true, "no_data_reason": "no_scan_stored", "no_data_message": "No stored scan yet."}""")))
        assertEquals(
            "No data: x. Run Fetch again once the price source is reachable; the demo fixture is not shown for real runs.",
            noDataText(o("""{"no_data": true, "no_data_reason": "all_failed", "no_data_message": "No data: x."}""")),
        )
    }

    /** #3049: the answer names the scorer's own version, so a new one needs no new app. */
    @Test fun aScanIsOldWhenTheScorerHasMovedOn() {
        assertFalse(preV6(null))
        assertFalse(preV6(o("""{"selection_version": "18", "scorer_version": "18"}""")))
        assertTrue(preV6(o("""{"selection_version": "17", "scorer_version": "18"}""")))
        assertFalse("the sample is a current scan", preV6(head))
        // An answer without the scorer's version falls back to the app's own, as the web does.
        assertFalse(preV6(o("""{"selection_version": "17"}""")))
        assertTrue(preV6(o("""{"selection_version": "5"}""")))
    }

    @Test fun scanTilesAndRegime() {
        assertEquals(
            listOf(listOf("Universe", "4210", "US-listed · all caps"), listOf("DISTORTED", "3", "manual review")),
            scanTiles(o("""{"universe_total": 4210, "distorted_count": 3}""")).map { listOf(it.label, it.value, it.comparison) },
        )
        assertEquals(listOf("—", "—"), scanTiles(null).map { it.value })
        assertEquals("pos", regime("RISK-ON").tone)
        assertEquals("momentum against it", regime("RISK-OFF").momentum)
        assertEquals("—", regime(null).label)   // None is unknown, never RISK-ON
        assertEquals("RISK-ON", headRegime(head).label)
    }

    @Test fun aCleanRunHasNoProblemLine() {
        assertEquals(emptyList<String>(), problems(o("""{"summary": {}, "data_quality": {"non_usd_measured": 12}}""")))
        assertEquals(emptyList<String>(), problems(null))
        assertEquals("No data problem on this scan.", ALL_GOOD_TEXT)
    }

    @Test fun eachProblemInV1WordsAndOrder() {
        val lines = problems(o("""{
            "provider_health": {"provider": "yfinance", "calls": 10, "failed": 2, "failures": [{"endpoint": "quote", "status": 429}]},
            "summary": {"stale_ohlc": 1200, "spy_stale": true, "spy_missing": true, "ifrs_quality_unjudged": 4, "top_n": 555},
            "data_quality": {"no_cik": 2, "dropped": {"non_usd_currency": 1}, "non_usd_units": ["EUR"]}}"""))
        assertEquals(
            listOf(
                "Data incomplete. 2 of 10 Yahoo Finance calls failed (e.g. quote: 429). This board may be missing rows — run Fetch again later.",
                "Prices store behind (no bar of the latest session; last stored bars used): 1,200 tickers + SPY.",
                "Quality not judged for 4 IFRS filers (a Quality input, usually debt, is not read).",
                "SPY has no bar of the latest session: the 6-month RS rule is unknown, so no name passes Momentum on this Fetch.",
                "No corporate-event check of the 555 shown: 2 with no CIK (a card without an amber event line is not proven event-free for these).",
                "1 name reports in a currency other than USD and could not be scored (EUR).",
            ),
            lines,
        )
        assertEquals(
            "Reporting currency not measured yet: no re-extraction has run since the measure landed, so no filer's currency has been read (#52).",
            problems(o("""{"summary": {}}""")).single(),
        )
    }

    @Test fun summaryProseForTheFold() {
        assertEquals(
            "Regime RISK-ON (SPY 612 > 200DMA 580) — momentum in its favor. 2,100 stocks in the filtered universe; 300 pass the " +
                "Rule of 40. Layer 1: three quality-growth methods (Rule of 40 / Quality / Momentum) filter. Layer 2: survivors " +
                "ranked by rules passed, then Rule of 40; DISTORTED last at an equal count. Strongest 555 names. [DISTORTED] 3.",
            summaryProse(o("""{"summary": {"regime": "RISK-ON", "spy_price": 612.3, "spy_sma200": 580.1, "filtered_universe": 2100,
                "passing": {"rule_of_40": 300}, "top_n": 555, "distorted_count": 3}}""")),
        )
        assertTrue(summaryProse(head).endsWith(
            " SPY 3mo +4.2%. Eliminated: out-of-universe 1,200 · no or stale bars 85 · Financial Services / Real Estate 310. [DISTORTED] 1.",
        ))
        assertTrue(summaryProse(null).startsWith("Regime — — momentum unknown (no SPY trend). 0 stocks"))   // no head: the bare sentence
    }

    @Test fun theFoldsOtherLines() {
        assertEquals("Revenue by country: 3 companies, 9 areas; 5 of 6 countries within 2% of Compustat; not compared: 2 regions.", countrySummary(head))
        assertNull(countrySummary(null))
        assertEquals(
            listOf("Scanned universe 5123", "Financial Services / Real Estate −310 · by design — BANK, REIT and 308 more", "EDGAR read failed −2 · needs a look — OOPS and 1 more"),
            funnelRows(head).map(::funnelLine),
        )
        assertEquals("Universe refreshed by the nightly universe job · Dec 08, 2026 03:00 UTC", provenance(head))
        assertEquals("Universe · partial fetch", provenance(o("""{"universe_partial": true}""")))
        assertNull(provenance(null))
        val lines = aboutLines(head)
        assertEquals(SUB_LINE, lines.first())
        assertEquals(DISCLAIMER, lines.last())
        assertEquals(11, lines.size)   // sub-line, provenance, summary, countries, scan line, 3 funnel rows, help, price line, disclaimer
        assertEquals("Data: close of 8 Dec · 4 shown of 5,123 scanned · 2 left out for a data gap", lines[4])   // N3
        assertEquals("About these figures", ABOUT_TITLE)
    }
}
