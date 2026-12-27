package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Link
import com.revenuechaser.v2.repo.VC_HELP
import com.revenuechaser.v2.repo.capForChart
import com.revenuechaser.v2.repo.graphPartKey
import com.revenuechaser.v2.repo.headOf
import com.revenuechaser.v2.repo.pack
import com.revenuechaser.v2.repo.parseVcData
import com.revenuechaser.v2.repo.rankLinks
import com.revenuechaser.v2.repo.rowsOf
import com.revenuechaser.v2.repo.sentence
import com.revenuechaser.v2.repo.shareText
import com.revenuechaser.v2.repo.snippetText
import com.revenuechaser.v2.repo.sourceLine
import com.revenuechaser.v2.repo.suspicious
import com.revenuechaser.v2.repo.vcFocal
import com.revenuechaser.v2.repo.vcSuggestions
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ValueChainTest {

    @Test fun graphPartKeyMatchesTheJobsFnv1aShards() {
        // Shards 64: the upper-cased ticker's 32-bit FNV-1a, mod 64, two lowercase hex digits.
        // A = 0x41: 0x811c9dc5 xor 0x41 = 0xc40bf6cc; mod 64 = 0x0c.
        // AMZN: 0xc40bf6cc -> 0x1fd50d13 -> 0x6563e9eb -> 0x4148cebf; mod 256 = bf, mod 64 = 3f.
        // GOOGL: 0x43406927; mod 64 = 0x27. ASM: 0x56ad7400; mod 64 = 0x00.
        // BRK-B: 0xb07162f5; mod 64 = 0x35.
        assertEquals("graph-0c", graphPartKey("A", "graph-", 64))
        assertEquals("graph-3f", graphPartKey("AMZN", "graph-", 64))
        assertEquals("graph-27", graphPartKey("GOOGL", "graph-", 64))
        assertEquals("graph-00", graphPartKey("ASM", "graph-", 64))
        assertEquals("graph-35", graphPartKey("BRK-B", "graph-", 64))
        // shards 256 pins from layout.graph_part_key (11 Dec 2026)
        assertEquals("graph-bf", graphPartKey("AMZN", "graph-", 256))
        assertEquals("graph-27", graphPartKey("GOOGL", "graph-", 256))
        assertEquals("graph-f5", graphPartKey("BRK-B", "graph-", 256))
        assertEquals("graph-cc", graphPartKey("A", "graph-", 256))
        assertEquals("graph-d6", graphPartKey("NVDA", "graph-", 256))
    }

    private fun link(
        src: String,
        dst: String,
        relation: String,
        focalRelation: String? = relation,
        hop: Int = 1,
        snippet: String = "",
        sharePct: Double? = null,
    ) = Link(
        src = src, dst = dst, dstTicker = dst, relation = relation, focalRelation = focalRelation,
        snippet = snippet, sharePct = sharePct, hop = hop,
    )

    @Test fun sentenceUsesTheRelationsWords() {
        assertEquals(
            "AMZN's filing names ACME as a possible supplier",
            sentence(link("AMZN", "ACME", "supplier")),
        )
        assertEquals(
            "AMZN's filing names BUYER as a possible customer",
            sentence(link("AMZN", "BUYER", "customer")),
        )
        assertEquals("AMZN mentions OTHER", sentence(link("AMZN", "OTHER", "affiliate")))
        assertEquals(
            "US government is a customer of ACME",
            sentence(link("ACME", "US government", "customer").copy(source = "compustat")),
        )
    }

    @Test fun sourceLineOfACompustatRowDoesNotNameTheAnnualReport() {
        val l = link("ACME", "US government", "customer")
        assertEquals("from Compustat customer data, not the filing", sourceLine(l.copy(source = "compustat"), null))
        assertEquals("from the filing's XBRL · source: annual report, ", sourceLine(l.copy(source = "xbrl"), null))
    }

    @Test fun onlyAQuoteStandsInQuotationMarks() {
        val l = link("A", "B", "customer", snippet = "words")
        assertEquals("“words”", snippetText(l.copy(source = "profile")))
        assertEquals("words", snippetText(l.copy(source = "xbrl")))
        assertEquals("words", snippetText(l.copy(source = "compustat")))
    }

    @Test fun theHelpSaysWhereACustomerComesFrom() {
        assertTrue(VC_HELP.contains("or from Compustat when the filing tags none"))
    }

    @Test fun suspiciousNamesTheListTheSnippetReadsLike() {
        assertEquals("may be a customer list", suspicious(link("A", "B", "supplier", snippet = "Our major CUSTOMERS include")))
        assertEquals("may be a supplier list", suspicious(link("A", "B", "customer", snippet = "supplier and purchase orders")))
        assertEquals("may be a supplier list", suspicious(link("A", "B", "customer", snippet = "Purchase commitments")))
        assertEquals("", suspicious(link("A", "B", "supplier", snippet = "supplier of widgets")))
        assertEquals("", suspicious(link("A", "B", "customer", snippet = "customer of ours")))
    }

    @Test fun capForChartGivesEachDirectionHalfAndKeepsRankedOrder() {
        val sup = (0 until 30).map { link("F", "S$it", "supplier") }
        val cus = (0 until 15).map { link("F", "C$it", "customer") }
        val all = sup + cus
        val capped = capForChart(all)
        assertEquals(40, capped.size)
        assertEquals(25, capped.count { it.relation == "supplier" })
        assertEquals(15, capped.count { it.relation == "customer" })
        assertEquals((0 until 25).map { "S$it" }, capped.filter { it.relation == "supplier" }.map { it.dst })
        assertEquals((0 until 15).map { "C$it" }, capped.filter { it.relation == "customer" }.map { it.dst })
        assertEquals(all.filter { it.dst in capped.map { c -> c.dst } }, capped)

        val onlyCustomers = (0 until 45).map { link("F", "C$it", "customer") }
        val cappedCus = capForChart(onlyCustomers)
        assertEquals(40, cappedCus.size)
        assertEquals((0 until 40).map { "C$it" }, cappedCus.map { it.dst })

        val few = sup.take(5)
        assertEquals(few, capForChart(few))
    }

    @Test fun packPlacesSuppliersLeftCustomerRightAndFocalAtZero() {
        val supplier = link("F", "S", "supplier")
        val customer = link("F", "C", "customer")
        val fixed = { text: String -> text.length * 7f }
        val packed = pack(listOf(supplier, customer), "F", emptyMap(), fixed)

        val focal = packed.nodes.first { it.id == "F" }
        val sNode = packed.nodes.first { it.id == "S" }
        val cNode = packed.nodes.first { it.id == "C" }
        assertEquals(0, focal.col)
        assertEquals(0, focal.row)
        assertEquals(-1, sNode.col)
        assertEquals(1, cNode.col)
        assertEquals("focal", focal.kind)
        assertEquals("supplier", sNode.kind)
        assertEquals("customer", cNode.kind)
        assertTrue(sNode.x < focal.x)
        assertTrue(focal.x < cNode.x)

        val sEdge = packed.edges.first { it.link === supplier }
        val cEdge = packed.edges.first { it.link === customer }
        assertEquals("S", sEdge.source)
        assertEquals("F", sEdge.target)
        assertEquals("F", cEdge.source)
        assertEquals("C", cEdge.target)
        assertEquals("supplier", sEdge.relation)
        assertEquals("customer", cEdge.relation)

        // measure("F")=7 -> nodeW = ceil(7)+16 = 23; gap = 23+48 = 71; width = 24+23+2*71 = 189
        assertEquals(23f, packed.nodeW)
        assertEquals(189f, packed.width)
        assertEquals(2f * 12 + 22f, packed.height)
    }

    @Test fun headOfRejectsAnyShapeMismatch() {
        val ok = Json.parseToJsonElement(
            """{"data":{"tiles":[],"notes":[],"help":{"profile":"p","fetch":"f"},"filters":{}}}"""
        ) as JsonObject
        assertTrue(headOf(ok) != null)
        val badHelp = Json.parseToJsonElement(
            """{"data":{"tiles":[],"notes":[],"help":null,"filters":{}}}"""
        ) as JsonObject
        assertNull(headOf(badHelp))
        val noData = Json.parseToJsonElement("""{"nope":1}""") as JsonObject
        assertNull(headOf(noData))
    }

    /** #3078: a stored 0 is a dash in the filing or a customer of an earlier year, never "0% of the sales". */
    @Test fun aCustomerWithAShareOfZeroHasNoStatedShare() {
        val zero = link("KYNB", "PAST", "customer", sharePct = 0.0)
        val stated = link("KYNB", "NOW", "customer", sharePct = 12.5)
        val supplier = link("KYNB", "PARTS", "supplier")
        assertEquals("", shareText(zero))
        assertEquals("12.5% of KYNB's sales", shareText(stated))
        assertEquals(listOf("NOW", "PARTS", "PAST"), rankLinks(listOf(zero, supplier, stated)).map { it.dst })
    }

    /** #3053: one row per company; its other share class finds it. */
    @Test fun aSearchForAnotherShareClassFindsTheCompany() {
        val data = parseVcData("""{"data":{"companies":[{"ticker":"KYNB","name":"Kynbridge"},{"ticker":"BRK-A","name":"Berkshire Hathaway","also":["BRK-B"]}]}}""".toByteArray())!!
        val rows = rowsOf(data)
        assertEquals("Opened from a company's page", listOf("BRK-A", "BRK-A", "KYNB", "KYNB"), listOf("BRK-B", "BRK-A", "ZZZZ", null).map { vcFocal(data, rows, it) })
        val own = parseVcData("""{"data":{"companies":[{"ticker":"BRK-A","name":"Berkshire Hathaway","also":["BRK-B"]},{"ticker":"BRK-B","name":"Berkshire Hathaway"}]}}""".toByteArray())!!
        assertEquals("A row of its own comes first", "BRK-B", vcFocal(own, rowsOf(own), "BRK-B"))
        assertEquals(
            listOf(listOf("BRK-A"), listOf("BRK-A"), listOf("BRK-A"), emptyList(), emptyList()),
            listOf("brk-b", "BRK-A", "hathaway", "BRK-C", " ").map { q -> vcSuggestions(rows, q).map { it.ticker } },
        )
    }
}
