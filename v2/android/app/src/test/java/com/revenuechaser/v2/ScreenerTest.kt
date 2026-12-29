package com.revenuechaser.v2

import com.revenuechaser.v2.ui.ScreenRow
import com.revenuechaser.v2.ui.faceShares
import com.revenuechaser.v2.ui.fmtPct
import com.revenuechaser.v2.ui.fundFooter
import com.revenuechaser.v2.ui.leapsLine
import com.revenuechaser.v2.ui.longTermFooter
import com.revenuechaser.v2.ui.parsePart
import com.revenuechaser.v2.ui.latestQuarterLine
import com.revenuechaser.v2.ui.newerQuarter
import com.revenuechaser.v2.ui.parseScreener
import com.revenuechaser.v2.ui.periodShort
import com.revenuechaser.v2.ui.pts
import com.revenuechaser.v2.ui.railFor
import com.revenuechaser.v2.ui.rowsFor
import com.revenuechaser.v2.ui.tabLabel
import com.revenuechaser.v2.ui.usd
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant
import java.time.ZoneOffset

/** Fixture bytes under `src/test/resources/fixtures/` (invented tickers and figures). */
fun fixture(name: String): ByteArray = requireNotNull(ScreenerTest::class.java.classLoader!!.getResource("fixtures/$name")) { name }.readBytes()

/** The phone's screener mapping (Fundamentals plan step 7): layout + data give the web's figures (`select.ts`). */
class ScreenerTest {
    private val now = Instant.parse("2026-12-10T00:00:00Z").toEpochMilli()
    private val board = parseScreener(fixture("fundamentals.json"), now)!!
    private val main = board.tabs[0]
    private val turn = board.tabs[1]

    private fun ScreenRow.text() = lines.associate { it.key to it.value }
    private fun ScreenRow.detail() = lines.associate { it.key to it.detail }

    @Test fun layoutGivesTheTabsInOrder() {
        assertEquals(listOf("Quality-growth 4", "Turnaround 2", "Long-term 3"), board.tabs.map(::tabLabel))
        assertEquals("fund-head", board.head)
        assertEquals("fund-countries", main.detailPart)
        assertNull(turn.detailPart)
        assertEquals(listOf("ALFA", "BRVO", "CHRL", "DLTX"), main.rows.map { it.id })   // v1's order, untouched
    }

    @Test fun cellsInV1NumberForms() {
        val a = main.rows[0]
        assertEquals("Alfa Systems Inc", a.name)
        assertEquals(
            mapOf("period" to "TTM Q3 FY2026", "rev_growth_ttm" to "48.2%", "fcf_margin" to "31.1%", "price" to "$1,234.50",
                "market_cap" to "$412.35B", "roic" to "27.4%", "ro40" to "79.3", "quality_score" to "4/5", "momentum_score" to "3/3"),
            a.text(),
        )
        assertEquals("ended 2 mo ago", a.detail()["period"])
        assertEquals("+1.2% | -3.4%", a.detail()["price"])      // v1 `priceMoves`: `fmtPct`, one decimal
        // P3: line 2 is the layout's first three figure columns; Ro40, Q and M are line 1's gate chips (W10).
        assertEquals(listOf("Growth 48.2%", "FCF margin 31.1%", "Mkt cap $412.35B"), a.face.map { "${it.label} ${it.value}" })
        assertEquals(listOf("Ro40 79.3" to "pass", "Q 4/5" to "fail", "M 3/3" to "pass"), a.gates.map { it.label to it.state })
        val b = main.rows[1]
        assertEquals("$0.88", b.text()["price"])                   // the column's precision, as the web's `price`
        assertEquals("-0.4% | +2.1%", b.detail()["price"])
        assertEquals("⚠ ADR", b.detail()["market_cap"])
        assertEquals(setOf("rev_growth_ttm", "period"), b.lines.filter { it.partial }.map { it.key }.toSet())   // W17
        assertEquals(listOf("Ro40 40.6" to "pass", "Q 3/5" to "unknown", "M 1/3" to "fail"), b.gates.map { it.label to it.state })
        assertEquals("$845.0M", main.rows[2].text()["market_cap"])
        assertNull(main.rows[2].detail()["price"])                 // no 1D and no 1W: no second line
    }

    @Test fun ro40ChipIsV1sGateScoreNotTheColumnRounded() {
        // DF86: v1 prints 39.96 as 39.9 (`screeners.py` `_ro40_text`), so a failing row never reads as the line itself.
        val data = Json.parseToJsonElement(
            """{"rows":[{"ticker":"X","ro40":39.96,"gates":{"rule_of_40":{"passed":false,"score":"39.9","rules":[{"passed":false}]}}}]}""",
        ).jsonObject
        val x = rowsFor(main.columns, data, "rows", now).single()
        assertEquals("Ro40 39.9" to "fail", x.gates.first().let { it.label to it.state })
        assertEquals("39.9", x.text()["ro40"])
    }

    @Test fun priceMovesAreV1sText() {
        // v1 `priceMoves`: `(d1 >= 0 ? "+" : "") + fmtPct(d1)`, so a flat day is `+0.0%`; a missing move is left empty.
        val data = Json.parseToJsonElement("""{"rows":[{"ticker":"X","price":10,"d1":0,"w1":null}]}""").jsonObject
        assertEquals("+0.0% | ", rowsFor(main.columns, data, "rows", now).single().detail()["price"])
    }

    @Test fun missingIsEmpty() {
        val d = main.rows[3]
        assertTrue(d.lines.all { it.value.isEmpty() })
        assertEquals(listOf("Ro40 —", "Q —", "M —"), d.gates.map { it.label })   // no gates: unknown, amber
        assertTrue(d.gates.all { it.state == "unknown" })
        assertNull(d.detail()["period"])
    }

    @Test fun turnaroundAndItsPool() {
        val e = turn.rows[0]
        assertEquals(
            listOf("$1.23B", "Consumer Cyclical", "✓", "✓", "—", "-4.2%", "+12.3", "FY2025", "Selected"),
            e.lines.map { it.value },
        )
        assertEquals(listOf("Mkt cap", "EBIT margin", "Rule of 40 Δ"), e.face.map { it.label })
        assertEquals("the longest text on the list sets the room", 12 * 6f + 5 * 7.5f + 12f, faceShares(turn.rows)[2])
        assertTrue(e.gates.isEmpty())                               // Turnaround has no gate columns
        assertEquals(listOf(false, true), turn.rows.map { it.commodity })   // W16: Energy, Basic Materials
        assertTrue(turn.pool.single().commodity)
        assertEquals("-0.0", turn.rows[1].text()["ro40_change"])  // JS `(-0.04).toFixed(1)`
        val g = turn.pool.single()
        assertTrue(g.muted)
        assertEquals("Pool", g.text()["status"])
        assertEquals("EBIT under -30%, one-off", g.detail()["status"])
    }

    /** #61: a score with a part missing says "2/3" and is marked; the missing part is an empty value. */
    @Test fun longTermPartialScore() {
        val r = board.tabs[2].rows[0]
        assertEquals("79", r.text()["score"])
        assertEquals("2/3", r.detail()["score"])
        assertEquals(listOf("score"), r.lines.filter { it.partial }.map { it.key })
        assertEquals("", r.text()["l"])
        assertEquals("3/4", board.tabs[2].rows[1].detail()["f"])
        assertEquals(listOf("Rank", "Score", "Fundamentals"), r.face.map { it.label })
        assertEquals("80", board.tabs[2].rows[2].text()["l"])
        assertEquals("Merger filing 16 Nov · Charlie Logistics Ltd", board.tabs[2].rows[2].name)
        assertTrue(board.tabs[2].rows[2].lines.none { it.partial })
        assertEquals("12,500 more far calls than puts opened, over 12 sessions.", leapsLine(board.tabs[2].rows[2].payload))
        assertTrue(leapsLine(r.payload).startsWith("No reading"))
        assertEquals("3 names shown · build 01234567", longTermFooter(3, null, board.runId))
    }

    @Test fun formsMatchJsRounding() {
        assertEquals("$1.00B", usd(1.005e9))                      // JS toFixed reads the binary value; %.2f says 1.01
        assertEquals("-$2.5M", usd(-2.5e6))
        assertEquals("$1000", usd(999.5))
        assertEquals("$12.3K", usd(12_345.0))
        assertEquals("55.6%", fmtPct(0.5562309796851375))
        assertEquals("+12.3", pts(12.34))
    }

    @Test fun footerCarriesDateAndAgeInDays() {
        val head = parsePart(fixture("fund-head.json"))
        assertEquals(
            "4 of 4 names · Fundamentals: SEC company facts (10-K + 10-Q), the fundamentals layer · as of 8 Dec · 2 days ago · build 01234567",
            fundFooter(4, 4, head, board.asof, now, board.runId, ZoneOffset.UTC),
        )
        assertEquals("0 of 0 names · Fundamentals: SEC EDGAR (10-K + 10-Q) · as of unknown · build 01234567", fundFooter(0, 0, null, null, now, board.runId, ZoneOffset.UTC))
    }

    /** #2243: the footer counts days on the phone's calendar, as the filters do. At 00:30 in Amsterdam on 10 Dec
     * (23:30 UTC on 9 Dec) data of 8 Dec is 2 days old there, though only 1 day by the UTC calendar. */
    @Test fun footerCountsDaysInThePhoneZone() {
        val lateUtc = Instant.parse("2026-12-09T23:30:00Z").toEpochMilli()
        val ams = java.time.ZoneId.of("Europe/Amsterdam")
        assertTrue(fundFooter(1, 1, null, "2026-12-08", lateUtc, "r", ams).contains("as of 8 Dec · 2 days ago"))
        assertTrue(fundFooter(1, 1, null, "2026-12-08", lateUtc, "r", ZoneOffset.UTC).contains("as of 8 Dec · 1 day ago"))
    }

    @Test fun railSections() {
        val countries = parsePart(fixture("fund-countries.json"))!!["tickers"]!!.jsonObject["ALFA"]!!.jsonObject
        val r = railFor(main.rows[0].payload, countries, now)
        assertEquals(listOf("PASS", "FAIL", "PASS"), r.gates.map { it.verdict })
        assertEquals("79.3 · trailing year to 2026-09-30", r.gates[0].head)
        assertEquals(
            listOf("✓ Gross margin · ≥ 40% · 62.0%", "✓ ROIC · ≥ 15% · 31.0%", "✓ Net debt / EBITDA · ≤ 2× · 0.40×",
                "✓ FCF positive · yes · Yes", "✗ Margin trend · ≥ 0 pp · -1.2 pp"),
            r.gates[1].rules,
        )
        assertEquals(listOf("TTM Q3 FY2026 · ended 2 mo ago", "SEC statements filed 2026-10-28, read 2026-10-29"), r.period)
        assertEquals("CEO/CFO change (8-K 5.02) 2026-11-03", r.event)
        assertEquals(listOf("CEO/CFO change · Aug 2026"), r.audit)
        assertEquals(listOf("2026-08-14 8-K CFO resigned"), r.events)
        assertEquals(listOf("Technology", "S&P 500"), r.badges)
        val g = r.countries!!
        assertEquals("fiscal year to 2025-12-31 · 3 areas · 1 of 2 countries within 2% of Compustat · not compared: 1 regions", g.sub)
        assertEquals(listOf("$210.00B", "$209.00B", "✓ 0.5%", "agree"), g.rows[0].let { listOf(it.report, it.compustat, it.diff, it.kind) })
        assertEquals(listOf("-7.4%", "near"), g.rows[1].let { listOf(it.diff, it.kind) })
        assertEquals(listOf("—", "region", "nc"), g.rows[2].let { listOf(it.compustat, it.diff, it.kind) })
        assertTrue(g.rows[2].weak)
        val b = railFor(main.rows[1].payload, null, now)
        assertEquals(listOf("PASS", "UNKNOWN", "FAIL"), b.gates.map { it.verdict })   // an unknown rule and no failed one
        assertEquals(listOf("Healthcare", "Distorted", "Old year"), b.badges)
        assertNull(b.countries)
    }

    @Test fun anAuditEventWithNoDatePrintsNone() {
        // v1 prints `rcEsc(e.date)`, an empty string for a missing date, never "null".
        val c = Json.parseToJsonElement("""{"audit":[{"kind":"late_filing","form":"NT 10-K"}]}""").jsonObject
        assertEquals(listOf(" NT 10-K"), railFor(c, null, now).events)
    }

    @Test fun anotherEnvelopeVersionIsRefusedNotMisread() {
        assertNull(parseScreener(fixture("fundamentals.json").decodeToString().replace("\"schema_version\": 1", "\"schema_version\": 2").toByteArray(), now))
        assertNull(parseScreener("not json".toByteArray(), now))
    }

    @Test fun noLayoutGivesNoTabs() {
        val bare = """{"schema_version":1,"board":"module_fundamentals","run_id":"r","data_asof":null,"built_at":"x","private":false,
            "renderer":"generic","layout":null,"data":{"rows":[]}}""".toByteArray()
        assertTrue(parseScreener(bare, now)!!.tabs.isEmpty())
    }

    @Test fun periodNamesTheRuleOf40Window() {
        assertEquals("TTM Q3/2026", periodShort("Q3/2026 vs Q3/2025"))
        assertEquals("FY2025", periodShort("FY2025 vs FY2024"))
        assertEquals("FY2025", periodShort("FY2025"))
        assertEquals("latest", periodShort("latest"))
    }

    @Test fun aNewerQuarterIsNamed() {
        fun o(s: String) = Json.parseToJsonElement(s).jsonObject
        assertEquals("Newer 10-Q Q3/2026", newerQuarter(o("""{"anchor_period_end":"2025-12-31","latest_quarter_end":"2026-09-30"}""")))
        assertNull(newerQuarter(o("""{"quality_period_end":"2026-09-30","latest_quarter_end":"2026-09-30"}""")))
        assertNull(newerQuarter(o("""{"anchor_period_end":"2025-12-31"}""")))
        assertEquals("Newest 10-Q: Q3/2026, ended 2026-09-30", latestQuarterLine(o("""{"latest_quarter_end":"2026-09-30"}""")))
        assertNull(latestQuarterLine(o("{}")))
        // #2176 L2: a 52/53-week end in a month's first 7 days closes the month before, as the scan labels it.
        assertEquals("Newest 10-Q: Q3/2026, ended 2026-10-03", latestQuarterLine(o("""{"latest_quarter_end":"2026-10-03"}""")))
        assertEquals("Newest 10-Q: Q4/2025, ended 2026-01-02", latestQuarterLine(o("""{"latest_quarter_end":"2026-01-02"}""")))
        assertEquals("Newest 10-Q: Q4/2026, ended 2026-10-08", latestQuarterLine(o("""{"latest_quarter_end":"2026-10-08"}""")))
    }
}
