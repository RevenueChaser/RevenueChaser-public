package com.revenuechaser.v2

import com.revenuechaser.v2.repo.DEFAULT_VIEW
import com.revenuechaser.v2.repo.Saved
import com.revenuechaser.v2.repo.SettingRow
import com.revenuechaser.v2.repo.SLIDER_START
import com.revenuechaser.v2.repo.changesFor
import com.revenuechaser.v2.repo.cleanThresholds
import com.revenuechaser.v2.repo.fmtStop
import com.revenuechaser.v2.repo.loadSavedAnswer
import com.revenuechaser.v2.repo.parseViewsAnswer
import com.revenuechaser.v2.repo.scanPressError
import com.revenuechaser.v2.repo.scanResetBody
import com.revenuechaser.v2.repo.scanSaveBody
import com.revenuechaser.v2.repo.slidersFrom
import com.revenuechaser.v2.repo.viewDeleteBody
import com.revenuechaser.v2.repo.viewSaveBody
import com.revenuechaser.v2.repo.viewsDeletePath
import com.revenuechaser.v2.repo.viewsPath
import com.revenuechaser.v2.repo.viewsSavePath
import com.revenuechaser.v2.repo.viewsWhy
import com.revenuechaser.v2.ui.Choice
import com.revenuechaser.v2.ui.FilterState
import com.revenuechaser.v2.ui.Mc
import com.revenuechaser.v2.ui.Sort
import com.revenuechaser.v2.ui.applyScreenerView
import com.revenuechaser.v2.ui.captureScreenerView
import com.revenuechaser.v2.ui.filtersFromJson
import com.revenuechaser.v2.ui.filtersToJson
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Saved views and scan settings parity with `v2/web/src/components/views.tsx` and `screener/scanSettings.ts`. */
class ViewsTest {
    private fun obj(s: String): JsonObject = Json.parseToJsonElement(s) as JsonObject

    @Test
    fun filtersRoundTripThroughWebJson() {
        val f = FilterState(
            rules = setOf("quality", "momentum"),
            index = "sp500",
            mc = Mc(b = setOf("small", "mid"), min = 50e6, max = 5e9),
            gics = Choice("tech", "Technology", 0),
            theme = Choice("ai", "AI", 1),
            earn = "2",
            earnFilter = true,
            q = "micro",
        )
        val back = filtersFromJson(filtersToJson(f))
        assertEquals(f, back)
        val j = filtersToJson(f)
        assertEquals("true", (j["rules"] as JsonObject)["quality"]!!.let { (it as JsonPrimitive).content })
        assertEquals("false", (j["rules"] as JsonObject)["rule_of_40"]!!.let { (it as JsonPrimitive).content })
        assertEquals("""{"key":"tech","label":"Technology","level":0}""", j["gics"].toString())
    }

    @Test
    fun filtersFromTakesDefaultsForMissingOrWrongShapes() {
        assertEquals(FilterState(), filtersFromJson(null))
        assertEquals(FilterState(), filtersFromJson(JsonPrimitive("nope")))
        val bad = obj("""{"rules":{"quality":true},"index":5,"mc":{"b":"small","min":1},"gics":{"key":"x"},"earn":"oops","earnFilter":"yes","q":3}""")
        val out = filtersFromJson(bad)
        assertEquals(setOf("quality"), out.rules)
        assertEquals("all", out.index)
        assertEquals(Mc(), out.mc)
        assertNull(out.gics)
        assertEquals("any", out.earn)
        assertEquals(false, out.earnFilter)
        assertEquals("", out.q)
    }

    @Test
    fun screenerViewCapturesAndAppliesRoundTrip() {
        val thresholds = mapOf("ro40" to 55.0, "near_52w_high" to 0.8)
        val filters = FilterState(rules = setOf("rule_of_40"), index = "ndx", q = "acme")
        val captured = captureScreenerView("Quality & growth", Sort("ro40", desc = true), filters, "acme", thresholds)
        // The shapes the web's capture() writes.
        assertEquals("Quality & growth", captured["tab"]!!.let { (it as JsonPrimitive).content })
        val sort = captured["sort"] as JsonObject
        assertEquals("ro40", (sort["key"] as JsonPrimitive).content)
        assertEquals("desc", (sort["direction"] as JsonPrimitive).content)
        assertEquals(filters, filtersFromJson(captured["filters"]))
        assertEquals(captured, captureScreenerView("Quality & growth", Sort("ro40", desc = true), filters, "acme", thresholds))

        val v = applyScreenerView(captured)
        assertEquals("Quality & growth", v.tabTitle)
        assertEquals(Sort("ro40", desc = true), v.sort)
        assertEquals(filters, v.filters)
        assertEquals("acme", v.query)
        // A key the view leaves out keeps the scan's start value (select.ts), so only the saved keys are compared.
        assertEquals(thresholds, v.thresholds!!.filterKeys { it in thresholds })
    }

    @Test
    fun screenerViewDefaultsWhenFieldsAreMissing() {
        val v = applyScreenerView(obj("""{"sort":{"key":"x","direction":"sideways"},"thresholds":42}"""))
        assertEquals("", v.tabTitle)
        assertNull(v.sort)
        assertEquals(FilterState(), v.filters)
        assertEquals("", v.query)
        assertNull(v.thresholds)
        val d = applyScreenerView(null)
        assertEquals("", d.tabTitle)
        assertNull(d.sort)
        assertEquals(SLIDER_START, cleanThresholds(null))
    }

    @Test
    fun viewsApiPathsBodiesAndAnswersMatchTheWeb() {
        assertEquals("api/v1/proxy/api/settings/views/module_fundamentals", viewsPath("module_fundamentals"))
        assertEquals("api/v1/proxy/api/settings/views/module_fundamentals/save", viewsSavePath("module_fundamentals"))
        assertEquals("api/v1/proxy/api/settings/views/module_fundamentals/delete", viewsDeletePath("module_fundamentals"))
        assertEquals("Default", DEFAULT_VIEW)

        val screen = obj("""{"tab":"Quality & growth"}""")
        assertEquals("""{"name":"mine","view":{"v":1,"screen":{"tab":"Quality & growth"}}}""", viewSaveBody("mine", screen))
        assertEquals("""{"name":"mine"}""", viewDeleteBody("mine"))

        val a = parseViewsAnswer(200, """{"ok":true,"views":{"mine":{"v":1,"screen":{"tab":"Quality & growth"}}}}""")
        assertTrue(a.ok)
        assertEquals(setOf("mine"), a.views!!.keys)
        assertEquals("Quality & growth", (a.views!!["mine"]!!.state["tab"] as JsonPrimitive).content)

        val refused = parseViewsAnswer(400, """{"ok":false,"errors":["Pick a name"]}""")
        assertEquals(false, refused.ok)
        assertEquals("Pick a name", viewsWhy(refused, 400))
        assertEquals("HTTP 500", viewsWhy(parseViewsAnswer(500, "nope"), 500))
    }

    @Test
    fun savedViewThresholdsAreCleanedLikeProfiles() {
        val t = cleanThresholds(
            obj("""{"ro40":55,"growth":9,"roic":"0.2","gross_margin":0.4,"rs_6m":-0.3}"""),
        )
        assertEquals(55.0, t["ro40"]!!, 0.0)
        assertEquals(0.2, t["growth"]!!, 0.0)      // out of range → start
        assertEquals(0.15, t["roic"]!!, 0.0)       // a string is not a number → start
        assertEquals(0.4, t["gross_margin"]!!, 0.0)
        assertEquals(-0.3, t["rs_6m"]!!, 0.0)
        assertEquals(SLIDER_START["net_debt_ebitda"]!!, t["net_debt_ebitda"]!!, 0.0)
    }

    @Test
    fun scanSettingsSaveBodyMatchesTheWebForTheSameThresholds() {
        val saved = Saved(
            listOf(
                row("RO40_MIN", 40.0),
                row("GROWTH_MIN", 0.2),
                row("ROIC_MIN", 0.15),
                row("GM_MIN", 0.3),
                row("ND_EBITDA_MAX", 3.0),
                row("DIST_52W_MAX", 0.75),
                row("RS_6M_MIN", 0.0),
                row("MIN_PRICE", 2.0),
                row("MIN_DOLLAR_VOLUME", 250_000.0),
                row("OPERATING_ONLY", 1.0),
                row("CUT_FINANCIALS", 0.0),
                row("CUT_REAL_ESTATE", 0.0),
            ),
            emptyList(),
        )
        val scan = slidersFrom(null)
        val at = scan + ("ro40" to 55.0)
        val changes = changesFor(at, mapOf("MIN_PRICE" to 10.0), saved, scan)
        // JSON.stringify({ changes }) in scanSettings.ts: sliders first, then the filters edited.
        assertEquals("""{"changes":{"RO40_MIN":55,"MIN_PRICE":10}}""", scanSaveBody(changes))
        assertEquals("{}", scanResetBody())
        assertEquals("Not saved: HTTP 400", scanPressError(400, "{}"))
        assertEquals("Not saved: Pick a name; bad value", scanPressError(400, """{"ok":false,"errors":["Pick a name","bad value"]}"""))
        assertNull(scanPressError(200, """{"ok":true}"""))
        assertEquals("Saved settings did not load (HTTP 404)", loadSavedAnswer(404, "{}"))
        assertEquals("$5", fmtStop("MIN_PRICE", 5.0))
        assertEquals("$250K", fmtStop("MIN_DOLLAR_VOLUME", 250_000.0))
        assertEquals("$1M", fmtStop("MIN_DOLLAR_VOLUME", 1_000_000.0))
        assertEquals(40.0, slidersFrom(obj("""{"RO40_MIN":40}"""))["ro40"]!!, 0.0)
        assertEquals(0.3, slidersFrom(obj("""{"RO40_MIN":40}"""))["gross_margin"]!!, 0.0)
    }

    private fun row(key: String, value: Double) = SettingRow(
        key = key, label = key, kind = "", value = value, default = value, overridden = false,
        lo = null, hi = null, choices = null,
    )
}
