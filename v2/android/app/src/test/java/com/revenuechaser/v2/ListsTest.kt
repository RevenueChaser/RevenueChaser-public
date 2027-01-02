package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.FileStore
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.ui.DASH
import com.revenuechaser.v2.ui.LIST_ANY
import com.revenuechaser.v2.ui.ListPlace
import com.revenuechaser.v2.ui.ListUiState
import com.revenuechaser.v2.ui.ListsState
import com.revenuechaser.v2.ui.Sort
import com.revenuechaser.v2.ui.VOLATILITY_BOARD
import com.revenuechaser.v2.ui.WatchList
import com.revenuechaser.v2.ui.listCard
import com.revenuechaser.v2.ui.listPlace
import com.revenuechaser.v2.ui.listRows
import com.revenuechaser.v2.ui.listView
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.parseList
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

/** The web's invented runs, which `app/tests/list_rows.py` writes. */
private val SAMPLE: JsonObject by lazy { Json.parseToJsonElement(File("../../web/src/lists/lists.sample.json").readText()).jsonObject }
fun companyList(key: String) = parseList(SAMPLE.obj(key)!!.toString().encodeToByteArray())

class ListsTest {
    @get:Rule val tmp = TemporaryFolder()

    private val boards = companyList("boards")
    private val volatility = companyList("volatility")
    private val lists = listOf(WatchList("core", "Core", listOf("NWND", "WDGV")), WatchList("funds", "Funds", listOf("QIDX")))

    @Test fun thePicksKeepTheWebsRowsInTheWebsOrder() {
        fun names(place: ListPlace = ListPlace(), sort: Sort? = null) = listRows(volatility, place, lists, sort).map { it.t }
        assertEquals(listOf("ADVW", "CNTS", "NWND"), names().take(3))
        assertEquals(listOf("FABK", "TLSP", "LTWR"), names(ListPlace(tab = "low")))
        assertEquals("a name the pick does not have is its first option", names(), names(ListPlace(tab = "gone")))
        assertEquals("a missing figure is last either way", "MRGS", names(sort = Sort("gap", false)).last())
        assertEquals("MRGS", names(sort = Sort("gap", true)).last())
        assertEquals("a column the list does not have is its own order", names(), names(sort = Sort("gone", false)))
        // A fund has no report: "No report in 30 days" keeps it.
        val quiet = names(ListPlace(page = "none"))
        assertTrue("QIDX" in quiet && "NWND" !in quiet)
        assertEquals(listOf("FABK", "NWND", "TLSP"), listRows(boards, ListPlace(tab = "3"), lists).map { it.t })
    }

    @Test fun aSearchAndAWatchListNarrowTheRows() {
        fun names(place: ListPlace) = listRows(boards, place, lists).map { it.t }
        assertEquals(listOf("NWND"), names(ListPlace(query = " nw ")))
        assertEquals("any part of a name", listOf("WDGV"), names(ListPlace(query = "grove")))
        assertEquals("only the first letters of a ticker", emptyList<String>(), names(ListPlace(query = "wnd")))
        assertEquals(listOf("NWND", "WDGV"), names(ListPlace(list = "core")))
        assertEquals(listOf("NWND", "WDGV"), names(ListPlace(list = LIST_ANY)))
    }

    @Test fun aCardHasTheLeadTheReasonsAndTheOtherFigures() {
        val card = listCard(boards, boards.rows.single { it.t == "NWND" })
        assertEquals("Boards" to "4 of 5", card.lead.label to card.lead.text)
        assertEquals(
            listOf("Fundamentals: Rule of 40, Quality", "Asymmetric Growth: Balanced", "Lifecycle: Aligned", "Swing Potential: Minervini, Weinstein, Qullamaggie, Back over 50-day"),
            card.reasons.map { "${it.label}: ${it.text}" },
        )
        assertEquals(listOf("Market cap $12.4B null", "Next report 14 Jan in 22 days"), card.figures.map { "${it.label} ${it.text} ${it.under}" })
        assertEquals("less than a year stored", DASH, listCard(volatility, volatility.rows.single { it.t == "PRSW" }).lead.text)
        assertEquals("no daily prices", DASH, listCard(volatility, volatility.rows.single { it.t == "MRGS" }).figures.single { it.label == "Realized" }.text)
        assertEquals("the day of a figure that is not the newest", "18 Dec", listCard(volatility, volatility.rows.single { it.t == "GRPH" }).figures.single { it.label == "IV, 30 days" }.under)
    }

    @Test fun aBoardWithoutARunSaysSoAndNothingStoredIsSaid() {
        val broken = companyList("broken").strip.associateBy { it.label }
        assertEquals("has not run yet" to true, broken.getValue("Lifecycle").let { it.note to it.warn })
        assertEquals("No option volatility is stored yet.", companyList("empty").message)
        assertNull(boards.message)
    }

    @Test fun aSavedViewIsTheWebsOwn() {
        val place = ListPlace("high", "none", "core", "nw")
        assertEquals(place, listPlace(listView(place, null)))
        assertEquals(ListPlace(), listPlace(JsonObject(mapOf("tab" to JsonPrimitive("<b>"), "list" to JsonPrimitive("../x")))))
        val ui = ListUiState()
        ui.show(JsonObject(listView(place, Sort("iv", false)) + ("later" to JsonPrimitive("kept"))))
        assertEquals(Sort("iv", false), ui.sort)
        assertEquals("what this app does not know stays in the view", JsonPrimitive("kept"), ui.capture()["later"])
        ui.show(null)
        assertEquals(ListPlace() to null, ui.place to ui.sort)
    }

    @Test fun aRefusedReadGivesTheServersReason() = runTest {
        val server = MockWebServer().apply {
            enqueue(MockResponse().setBody(SAMPLE.obj("volatility")!!.toString()))
            enqueue(MockResponse().setResponseCode(503).setBody("""{"ok":false,"message":"The store is locked by the builder.","remedy":"Try again in a minute."}"""))
            start()
        }
        try {
            val state = ListsState(Repository(FileStore(tmp.newFolder()), Door(server.url("/"), vpnUp = { true })))
            state.read(VOLATILITY_BOARD)
            assertEquals("/api/v1/proxy/api/volatility/v2", server.takeRequest().path)
            assertEquals(12, state[VOLATILITY_BOARD].parsed.value!!.rows.size)
            state.read(VOLATILITY_BOARD)
            assertEquals("The store is locked by the builder. Try again in a minute.", state[VOLATILITY_BOARD].snapshot.value!!.said)
            assertEquals("the rows read before stay", 12, state[VOLATILITY_BOARD].parsed.value!!.rows.size)
        } finally {
            server.shutdown()
        }
    }
}
