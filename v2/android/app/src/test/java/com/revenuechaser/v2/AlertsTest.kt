package com.revenuechaser.v2

import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationManager
import android.content.Context
import android.content.Intent
import android.net.ConnectivityManager
import androidx.work.Configuration
import androidx.work.WorkManager
import com.revenuechaser.v2.alerts.AlertLine
import com.revenuechaser.v2.alerts.AlertMessage
import com.revenuechaser.v2.alerts.AlertNotices
import com.revenuechaser.v2.alerts.AlertReceiver
import com.revenuechaser.v2.alerts.AlertWatch
import com.revenuechaser.v2.alerts.Hold
import com.revenuechaser.v2.alerts.Kept
import com.revenuechaser.v2.alerts.Known
import com.revenuechaser.v2.alerts.MUTE_OPEN_END
import com.revenuechaser.v2.alerts.Mute
import com.revenuechaser.v2.alerts.Pressed
import com.revenuechaser.v2.alerts.SHOWN_MAX
import com.revenuechaser.v2.alerts.Tone
import com.revenuechaser.v2.alerts.Watch
import com.revenuechaser.v2.alerts.addNote
import com.revenuechaser.v2.alerts.atLastRun
import com.revenuechaser.v2.alerts.cutOff
import com.revenuechaser.v2.alerts.cutWords
import com.revenuechaser.v2.alerts.distance
import com.revenuechaser.v2.alerts.fresh
import com.revenuechaser.v2.alerts.hold
import com.revenuechaser.v2.alerts.holdWords
import com.revenuechaser.v2.alerts.money
import com.revenuechaser.v2.alerts.muteChoices
import com.revenuechaser.v2.alerts.muteWords
import com.revenuechaser.v2.alerts.nextLook
import com.revenuechaser.v2.alerts.pauseMs
import com.revenuechaser.v2.alerts.parseKept
import com.revenuechaser.v2.alerts.parseWatch
import com.revenuechaser.v2.alerts.phoneLine
import com.revenuechaser.v2.alerts.pointsFrom
import com.revenuechaser.v2.alerts.pressed
import com.revenuechaser.v2.alerts.priceFrom
import com.revenuechaser.v2.alerts.remember
import com.revenuechaser.v2.alerts.watchLine
import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.ui.AlertsState
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.SocketPolicy
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import java.io.File
import java.time.Instant

/** The web's invented alerts; the words below are what `v2/web/src/alerts/data.ts` prints for them. */
private val SAMPLE: JsonObject by lazy { Json.parseToJsonElement(File("../../web/src/alerts/alerts.sample.json").readText()).jsonObject }
val ALERTS_KEPT: Kept by lazy { parseKept(SAMPLE["kept"].toString())!! }
val ALERTS_WATCH: Watch by lazy { parseWatch(SAMPLE["watch"].toString())!! }
const val ALERTS_NOW = 1893598800_000L

class AlertsTest {
    private val watch = ALERTS_WATCH
    private val armed = ALERTS_KEPT.armed

    @Test fun `prices are written and read as on the web`() {
        assertEquals(listOf("150.00", "1,234.50", "0.0532", "12.125"), listOf(150.0, 1234.5, 0.0532, 12.125).map(::money))
        assertEquals(listOf(150.0, 12.5, 12.5, 1234.5, 0.5), listOf("150", " $12.50 ", "12,5", "1,234.50", ".5").map(::priceFrom))
        assertEquals(List(8) { null }, listOf("", "0", "-3", "abc", "1.2.3", "1e5", "12,34,5", "1,234").map(::priceFrom))
        assertEquals(listOf("1.2% to go", "5.1% to go", "reached", null), listOf(distance(armed[0], 148.2), distance(armed[1], 1300.25), distance(armed[0], 150.0), distance(armed[0], null)))
    }

    @Test fun `only what is watched is called watched`() {
        assertEquals(AlertLine(Tone.Amber, "2 of 3 alerts watched live until 22:00, 1 not."), watchLine(armed, watch, null, ALERTS_NOW))
        assertEquals(AlertLine(Tone.Pos, "2 alerts watched live until 22:00."), watchLine(armed.take(2), watch, null, ALERTS_NOW))
        assertEquals(AlertLine(Tone.Amber, "1 alert armed, not watched now: dropped."), watchLine(armed.take(1), watch.copy(watched = false, why = "dropped"), null, ALERTS_NOW))
        assertEquals(AlertLine(Tone.Neutral, "No price alert is armed."), watchLine(emptyList(), null, "HTTP 502", ALERTS_NOW))
        val early = watch.open - 3600
        assertEquals("3 alerts armed. New York is closed; watching starts 15:30.", watchLine(armed, watch.copy(at = early), null, (early * 1000).toLong()).text)
    }

    @Test fun `an old copy is never read as a closed market, and a silent phone is said`() {
        val line = watchLine(armed, watch, null, ((watch.close + 18 * 3600) * 1000).toLong())
        assertEquals(Tone.Amber, line.tone)
        assertTrue(line.text, "nothing watches them now: they were last read at" in line.text)
        assertEquals(AlertLine(Tone.Neutral, "The phone last asked for messages at 16:39."), phoneLine(3, watch, ALERTS_NOW))
        assertEquals(Tone.Amber, phoneLine(3, watch.copy(phoneAsked = ALERTS_NOW / 1000.0 - 3600), ALERTS_NOW)?.tone)
        assertEquals(Tone.Amber, phoneLine(3, watch.copy(phoneAsked = null), ALERTS_NOW)?.tone)
        assertNull(phoneLine(3, null, ALERTS_NOW))
    }

    @Test fun `board alerts are read and worded as on the web`() {
        assertEquals(listOf("12 tickers, data of 2029-12-31", "not true, when set"), ALERTS_KEPT.boards.map(::atLastRun))
        assertEquals(listOf("Any ticker", "EEE"), ALERTS_KEPT.boards.map { it.who })
        assertEquals(listOf("points"), ALERTS_KEPT.options.flatMap { it.conditions }.filter { it.level }.map { it.cond })
        assertEquals(listOf(7, null, null, null), listOf(" 7", "0", "10", "x").map { pointsFrom(it, ALERTS_KEPT.pointsMax) })
    }

    @Test fun `a press is done, asked about, or refused in the server's words`() {
        assertEquals(Pressed.Done(ALERTS_KEPT), pressed(200, SAMPLE["kept"].toString()))
        assertEquals(Pressed.Ask("NVDA closed at 140.00"), pressed(409, """{"ok":false,"ask":"NVDA closed at 140.00"}"""))
        assertEquals(Pressed.Refused("a; b"), pressed(400, """{"ok":false,"errors":["a","b"]}"""))
        assertEquals(Pressed.Refused("HTTP 502"), pressed(502, "<html>"))
    }

    @Test fun `the line is held only while New York trades and an alert is armed`() {
        fun at(s: Double) = (s * 1000).toLong()
        val (open, close) = watch.open to watch.close
        assertEquals(Hold.Now, hold(1, open, close, ALERTS_NOW))
        assertEquals(Hold.Now, hold(1, open, close, at(open - 20)))
        assertEquals(Hold.From(at(open - 30)), hold(1, open, close, at(open - 3600)))
        assertEquals(Hold.No, hold(0, open, close, ALERTS_NOW))
        assertEquals(Hold.No, hold(1, open, close, at(close)))
    }

    @Test fun `the closed app looks every 15 minutes of the session, armed or not`() {
        val k = Known(0, 100_000.0, 120_000.0)
        assertEquals("25 minutes before the open", 98_500_000L, nextLook(k, 50_000_000))
        assertEquals("and 10 minutes before it", 99_400_000L, nextLook(k, 98_500_000))
        assertEquals(110_000_000L + 900_000, nextLook(k, 110_000_000))
        assertEquals("closed, the next session not known yet", 120_000_000L + 3_600_000, nextLook(k, 120_000_000))
    }

    @Test fun `the last four notes of each kind are kept for the door's log`() {
        val fired = addNote(null, "start", "alarm", ALERTS_NOW)
        assertTrue(fired, Regex("start-\\d{8}-alarm").matches(fired))
        val all = (1..10).fold(fired) { log, i -> addNote(log, "line", "why$i", ALERTS_NOW) }.split(",")
        assertEquals(listOf("alarm", "why7", "why8", "why9", "why10"), all.map { it.substringAfterLast("-") })
    }

    @Test fun `a phone without an answer says so only when an alert could be missed`() {
        fun ms(iso: String) = Instant.parse(iso).toEpochMilli()
        val open = ms("2026-12-28T14:30:00Z") / 1000.0 // a Monday
        val close = ms("2026-12-28T21:00:00Z") / 1000.0
        fun said(iso: String, armed: Int = 1) = cutOff(armed, open, close, ms(iso))
        assertFalse("the weekend before", said("2026-12-26T15:00:00Z"))
        assertFalse(said("2026-12-28T13:59:00Z"))
        assertTrue("half an hour before the open", said("2026-12-28T14:00:00Z"))
        assertTrue(said("2026-12-28T20:59:00Z"))
        assertFalse("nothing armed", said("2026-12-28T15:00:00Z", armed = 0))
        assertFalse("closed", said("2026-12-28T21:00:00Z"))
        val half = ms("2026-12-28T18:00:00Z") / 1000.0
        assertFalse("the afternoon of half a day", cutOff(1, open, half, ms("2026-12-28T19:00:00Z")))
        assertTrue("the next day, whose session the phone was never told", said("2026-12-29T14:00:00Z"))
        assertFalse("the next night", said("2026-12-30T03:00:00Z"))
        assertFalse("a Saturday", said("2027-01-02T15:00:00Z"))
        assertEquals("Tailscale is off on this phone. Turn it on: 2 alerts armed.", cutWords(2, tailnetOff = true))
    }

    @Test fun `without Tailscale the pauses grow to 15 minutes`() {
        fun pause(misses: Int, vpn: Boolean, leftS: Int = 3_600) = pauseMs(misses, vpn, close = 10_000.0 + leftS, nowMs = 10_000_000L) / 1000
        assertEquals(listOf(10L, 20L, 40L, 60L, 60L), (1..5).map { pause(it, vpn = true) })
        assertEquals(listOf(10L, 20L, 40L, 80L, 160L, 320L, 640L, 900L, 900L), (1..9).map { pause(it, vpn = false) })
        assertEquals("not past the close", 300L, pause(9, vpn = false, leftS = 300))
        assertEquals("closed: no tight loop", 5L, pause(9, vpn = false, leftS = -5))
        assertEquals("no session known", 60_000L, pauseMs(9, true, Double.MAX_VALUE, ALERTS_NOW))
    }

    @Test fun `the quiet line says when it does not watch`() {
        assertEquals("AAA, BRK-B watched until 22:00; not watched: CCC.", holdWords(watch, null, ALERTS_NOW))
        assertEquals("AAA, BRK-B +1 watched until 22:00.", holdWords(watch.copy(notLive = emptyMap()), null, ALERTS_NOW))
        assertEquals("Not watched: CCC.", holdWords(watch.copy(tickers = listOf("CCC")), null, ALERTS_NOW))
        assertEquals("Connecting…", holdWords(watch.copy(armed = 0), null, ALERTS_NOW))
        assertEquals("Not watched now: dropped.", holdWords(watch.copy(watched = false, why = "dropped"), null, ALERTS_NOW))
        assertEquals("No answer from homesrv since 16:30. A message may come late.", holdWords(watch, ALERTS_NOW - 10 * 60_000, ALERTS_NOW))
    }

    @Test fun `a mute ends an hour or three from the press, at the close, or never by itself`() {
        val close = (watch.close * 1000).toLong()
        val all = muteChoices(close, ALERTS_NOW)
        assertEquals(listOf("1 hour", "3 hours", "Until 22:00", "Until unmuted"), all.map { it.words })
        assertEquals(listOf(ALERTS_NOW + 3_600_000, ALERTS_NOW + 3 * 3_600_000, close, MUTE_OPEN_END), all.map { it.end(ALERTS_NOW) })
        assertEquals("the next session is not known", 3, muteChoices(close, close).size)
        assertEquals("Muted until 22:00", muteWords(close, ALERTS_NOW))
        assertEquals("Muted", muteWords(MUTE_OPEN_END, ALERTS_NOW))
    }

    private fun event(n: Int) = AlertMessage("k$n", "t$n", "", n.toDouble(), null, "")

    @Test fun `a message is shown once, and the first look shows none`() {
        val events = listOf(event(3), event(2), event(1))
        assertEquals(emptyList<AlertMessage>(), fresh(events, null))
        assertEquals(listOf("k2", "k3"), fresh(events, listOf("k1")).map { it.key })
        assertEquals("a late, older answer forgets nothing", listOf("k2", "k1", "k3"), remember(events.drop(1), listOf("k3", "k2", "k1")))
        assertEquals(SHOWN_MAX, remember((0..500).map(::event), null).size)
    }
}

class AlertsStateTest {
    private val server = MockWebServer()
    private val state by lazy { AlertsState(Door(server.url("/"), vpnUp = { true })) }
    private val kept = SAMPLE["kept"].toString()
    private fun answer(body: String, code: Int = 200) = server.enqueue(MockResponse().setResponseCode(code).setBody(body))

    @Before fun start() = server.start()
    @After fun stop() = server.shutdown()

    @Test fun `a read keeps the list when the watch does not answer`() = runTest {
        answer(kept)
        answer("""{"detail":"no live lane"}""", 503)
        state.read()
        assertEquals(3, state.view.value.kept!!.armed.size)
        assertNull(state.view.value.watch)
        assertEquals("no live lane", state.view.value.watchWhy)
        answer("{}", 502)
        answer(SAMPLE["watch"].toString())
        state.read()
        assertEquals("HTTP 502", state.view.value.keptWhy)
        assertEquals(3, state.view.value.kept!!.armed.size)
        assertNotNull(state.view.value.watch)
    }

    @Test fun `an alert that is already true is sent again only with the yes`() = runTest {
        answer("""{"ok":false,"ask":"NVDA closed at 140.00"}""", 409)
        assertFalse(state.press("save", JsonObject(mapOf("ticker" to JsonPrimitive("NVDA")))))
        val ask = state.view.value.ask!!
        answer(kept)
        assertTrue(state.yes(ask))
        assertNull(state.view.value.ask)
        val first = server.takeRequest()
        assertEquals("/api/v1/proxy/api/settings/alerts/save", first.path)
        assertEquals("v2", first.getHeader("X-RC-Panel"))
        assertEquals("""{"ticker":"NVDA"}""", first.body.readUtf8())
        assertEquals("""{"ticker":"NVDA","sure":true}""", server.takeRequest().body.readUtf8())
    }

    @Test fun `a press without an answer says so and is not sent twice`() = runTest {
        server.enqueue(MockResponse().setSocketPolicy(SocketPolicy.DISCONNECT_AFTER_REQUEST))
        assertFalse(state.press("delete", JsonObject(emptyMap())))
        assertTrue(state.view.value.note!!, "Look at the list" in state.view.value.note!!)
        assertEquals(1, server.requestCount)
    }
}

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35])
class AlertNoticesTest {
    private val ctx: Context = RuntimeEnvironment.getApplication()
    private val manager = shadowOf(ctx.getSystemService(NotificationManager::class.java))
    private val server = MockWebServer()
    private val door by lazy { Door(server.url("/"), vpnUp = { true }) }

    @Before fun start() {
        server.start()
        manager.setNotificationsEnabled(true)
        AlertNotices.channels(ctx)
    }
    @After fun stop() = server.shutdown()

    private fun look(vararg keys: String): Watch? {
        val events = keys.joinToString(",") { """{"key":"$it","title":"AAA at or above 150.00","text":"Last price 150.02","at":1893598000,"note":"sell half","price":150.02}""" }
        server.enqueue(MockResponse().setBody("""{"at":1,"version":"${keys.size}","open":1,"close":2,"armed":1,"tickers":["AAA"],"events":[$events]}"""))
        return AlertNotices.look(ctx, door, "line", "1", 25)
    }

    @Test fun `each new message becomes one notification`() {
        look("a:1")
        assertEquals("history is not shown", 0, manager.size())
        look("b:1", "a:1")
        look("b:1", "a:1")
        assertEquals(1, manager.size())
        val shown = manager.allNotifications.single()
        assertEquals("AAA at or above 150.00", shown.extras.getString("android.title"))
        assertEquals(AlertNotices.CHANNEL, shown.channelId)
        assertEquals("/api/v1/alerts?phone=1&by=line&seen=1&wait=25", server.takeRequest().path)
    }

    @Test fun `with notifications off the phone does not claim to have asked, and nothing is lost`() {
        look("a:1")
        server.takeRequest()
        manager.setNotificationsEnabled(false)
        look("b:1", "a:1")
        assertEquals("/api/v1/alerts?phone=0&by=line&seen=1&wait=25", server.takeRequest().path)
        assertEquals(0, manager.size())
        manager.setNotificationsEnabled(true)
        look("b:1", "a:1")
        assertEquals(1, manager.size())
    }

    private fun fired(key: String, more: String) = AlertNotices.take(ctx, parseWatch(
        """{"at":1,"version":"1","open":1,"close":2,"events":[{"key":"$key","title":"$key","text":"","at":1893598000$more}]}""")!!.events)
    private fun shown(key: String) = manager.getNotification(key, 1)
    private fun heard(n: Notification) = n.groupAlertBehavior == Notification.GROUP_ALERT_ALL
    private fun buttons(n: Notification) = n.actions.orEmpty().map { it.title.toString() }

    @Test fun `price alerts, board alerts and problems have a channel each`() {
        AlertNotices.take(ctx, emptyList())
        fired("price", ""","price":150.02""")
        fired("board", ""","board":"swing","ticker":"AAA"""")
        fired("feed:1", "")
        assertEquals(listOf("price-alerts", "board-alerts", "alert-problems"), listOf("price", "board", "feed:1").map { shown(it).channelId })
        val nm = ctx.getSystemService(NotificationManager::class.java)
        nm.getNotificationChannel(AlertNotices.CHANNEL).importance = NotificationManager.IMPORTANCE_NONE
        assertTrue("the others still come", AlertNotices.canShow(ctx))
        assertEquals("no line for price alerts Android swallows", 1 to false, arrange(armed = 1, opensInS = -60))
        server.enqueue(MockResponse().setResponseCode(503))
        AlertNotices.look(ctx, door, "work")
        assertTrue("phone=0" in server.takeRequest().path!!)
    }

    @Test fun `Mute takes the sound of price alerts only, and shows it at once`() {
        val now = System.currentTimeMillis()
        AlertNotices.know(ctx, Known(1, now / 1000.0 - 60, now / 1000.0 + 7200))
        AlertNotices.take(ctx, emptyList())
        fired("a", ""","price":150.02""")
        assertTrue(heard(shown("a")))
        assertEquals(3, buttons(shown("a")).size)
        assertEquals("Mute 1 h", buttons(shown("a")).first())
        AlertReceiver().onReceive(ctx, shadowOf(shown("a").actions.first().actionIntent).savedIntent)
        assertTrue(Mute.until(ctx)!! - now in 3_600_000L..3_660_000L)
        assertEquals(listOf("Unmute"), buttons(shown("a")))
        assertFalse("the new buttons make no sound", heard(shown("a")))
        fired("b", ""","price":150.02""")
        fired("c", ""","board":"swing"""")
        fired("feed:1", "")
        assertEquals(listOf(false, true, true), listOf("b", "c", "feed:1").map { heard(shown(it)) })
        assertNull("it ends by itself", Mute.until(ctx, now + 3_700_000))
        AlertReceiver().onReceive(ctx, shadowOf(shown("b").actions.single().actionIntent).savedIntent)
        assertNull(Mute.until(ctx))
        fired("d", ""","price":150.02""")
        assertTrue(heard(shown("d")))
    }

    @Test fun `a mute that has run out offers Mute again, and yesterday's button takes today's close`() {
        val now = System.currentTimeMillis()
        AlertNotices.know(ctx, Known(1, now / 1000.0 - 60, now / 1000.0 + 7200))
        AlertNotices.take(ctx, emptyList())
        fired("a", ""","price":150.02""")
        AlertReceiver().onReceive(ctx, Intent(AlertReceiver.MUTE).putExtra("until", now - 60_000))
        assertTrue(Mute.until(ctx)!! - now in 7_199_000L..7_201_000L)
        assertEquals(listOf("Unmute"), buttons(shown("a")))
        Mute.expire(ctx, now + 7_100_000)
        assertEquals("not yet", listOf("Unmute"), buttons(shown("a")))
        Mute.expire(ctx, now + 7_300_000)
        assertEquals(3, buttons(shown("a")).size)
        assertFalse(heard(shown("a")))
    }

    @Test fun `after the close a notification offers no day it cannot name, and today's old button mutes nothing`() {
        val now = System.currentTimeMillis()
        AlertNotices.know(ctx, Known(1, now / 1000.0 + 17 * 3600, now / 1000.0 + 24 * 3600))
        AlertNotices.take(ctx, emptyList())
        fired("a", ""","price":150.02""")
        assertEquals(listOf("Mute 1 h", "More…"), buttons(shown("a")))
        AlertReceiver().onReceive(ctx, Intent(AlertReceiver.MUTE).putExtra("until", now - 60_000))
        assertNull(Mute.until(ctx))
    }

    @Test fun `while muted the phone still says that it cannot be reached, and a mute ends without the door`() {
        val now = System.currentTimeMillis()
        AlertNotices.know(ctx, Known(1, now / 1000.0 - 60, now / 1000.0 + 7200))
        AlertNotices.take(ctx, emptyList())
        fired("a", ""","price":150.02""")
        Mute.set(ctx, System.currentTimeMillis() + 3_000)
        assertEquals(listOf("Unmute"), buttons(shown("a")))
        AlertNotices.missed(ctx, door, now)
        assertTrue(heard(manager.allNotifications.single { it.channelId == AlertNotices.PROBLEMS }))
        while (Mute.until(ctx) != null) Thread.sleep(20)
        server.enqueue(MockResponse().setResponseCode(503))
        AlertNotices.look(ctx, door, "work")
        assertEquals(3, buttons(shown("a")).size)
    }

    @Test fun `a price alert counts as shown while only its channel is off`() {
        AlertNotices.take(ctx, emptyList())
        val nm = ctx.getSystemService(NotificationManager::class.java)
        nm.getNotificationChannel(AlertNotices.CHANNEL).importance = NotificationManager.IMPORTANCE_NONE
        fired("a", ""","price":150.02""")
        assertFalse(AlertNotices.canShowPrice(ctx))
        nm.cancelAll()
        nm.getNotificationChannel(AlertNotices.CHANNEL).importance = NotificationManager.IMPORTANCE_HIGH
        fired("a", ""","price":150.02""")
        assertEquals("no flood when it is turned on again", 0, manager.size())
    }

    private fun arrange(armed: Int, opensInS: Int): Pair<Int, Boolean> {
        val now = System.currentTimeMillis() / 1000.0
        AlertWatch.arrange(ctx, Known(armed, now + opensInS, now + opensInS + 3600))
        return shadowOf(ctx.getSystemService(AlarmManager::class.java)).scheduledAlarms.size to (shadowOf(RuntimeEnvironment.getApplication()).nextStartedService != null)
    }

    @Test fun `the line starts in the session, has an alarm before it, and the next look always has one`() {
        assertEquals("before the open: the look's alarm and the line's", 2 to false, arrange(armed = 1, opensInS = 3600))
        assertEquals("asked again: still two", 2 to false, arrange(armed = 1, opensInS = 3600))
        assertEquals("nothing armed: only the look", 1 to false, arrange(armed = 0, opensInS = 3600))
        assertEquals("in the session: started", 1 to true, arrange(armed = 1, opensInS = -60))
        manager.setNotificationsEnabled(false)
        assertEquals("nothing could be shown", 0 to false, arrange(armed = 1, opensInS = -60))
    }

    @Test fun `an unreachable door is said once, and silently after it has answered`() {
        val off = Door(server.url("/"), vpnUp = { false })
        AlertNotices.missed(ctx, off)
        assertEquals("nothing is known of an alert yet", 0, manager.size())
        val now = System.currentTimeMillis()
        fun answer() {
            server.enqueue(MockResponse().setBody("""{"at":1,"version":"1","open":${now / 1000 - 60},"close":${now / 1000 + 3600},"armed":1,"tickers":["AAA"],"events":[]}"""))
            AlertNotices.look(ctx, door, "work")
        }
        answer()
        AlertNotices.missed(ctx, off, now)
        val shown = manager.allNotifications.single()
        assertEquals("the first is heard", Notification.GROUP_ALERT_ALL, shown.groupAlertBehavior)
        assertEquals("Price alerts cannot reach this phone", shown.extras.getString("android.title"))
        assertEquals("Tailscale is off on this phone. Turn it on: 1 alert armed.", shown.extras.getString("android.text"))
        ctx.getSystemService(NotificationManager::class.java).cancelAll()
        AlertNotices.missed(ctx, off, now)
        assertEquals("swiped away: not said again", 0, manager.size())
        answer()
        AlertNotices.missed(ctx, off, now)
        assertEquals("a second outage of the day makes no sound", Notification.GROUP_ALERT_SUMMARY, manager.allNotifications.single().groupAlertBehavior)
        answer()
        assertEquals("taken back", 0, manager.size())
    }

    private fun asked() = shadowOf(ctx.getSystemService(ConnectivityManager::class.java)).networkCallbackPendingIntents

    @Test fun `a look that finds Tailscale off has Android call when it is back`() {
        server.enqueue(MockResponse().setResponseCode(503))
        AlertNotices.look(ctx, door, "work")
        assertEquals("only the door is down", 0, vpnCalls().size)
        assertNull(AlertNotices.look(ctx, Door(server.url("/"), vpnUp = { false }), "work"))
        assertEquals(AlertReceiver.BACK, shadowOf(vpnCalls().single()).savedIntent.action)
    }

    private fun inSession() = (System.currentTimeMillis() / 1000.0).let { AlertNotices.know(ctx, Known(1, it - 60, it + 3600)) }
    private fun alarms() = shadowOf(ctx.getSystemService(AlarmManager::class.java)).scheduledAlarms
    private fun vpnCalls() = shadowOf(ctx.getSystemService(ConnectivityManager::class.java)).networkCallbackPendingIntents
    private fun started() = shadowOf(RuntimeEnvironment.getApplication()).nextStartedService?.component?.className

    @Test fun `a miss is said after a minute without an answer, and the next look is set anyway`() {
        inSession()
        fun miss(afterMs: Long, say: Boolean = true): Int {
            server.enqueue(MockResponse().setResponseCode(503))
            assertFalse(AlertWatch.lookAndArrange(ctx, door, "alarm", say, System.currentTimeMillis() + afterMs))
            return manager.size()
        }
        assertEquals(0, miss(0))
        assertEquals("a door that restarts", 0, miss(20_000))
        assertEquals("Tailscale is just back", 0, miss(120_000, say = false))
        assertEquals(1, miss(120_000))
        assertEquals(1, alarms().size)
        assertEquals("the line is started without an answer", AlertWatch::class.java.name, started())
    }

    @Test fun `a restart of the phone sets the next look and starts the line at once`() {
        inSession()
        // Robolectric starts no content provider, so WorkManager is not set up; these executors run nothing.
        if (!WorkManager.isInitialized()) WorkManager.initialize(ctx, Configuration.Builder().setExecutor {}.setTaskExecutor {}.build())
        AlertReceiver().onReceive(ctx, Intent(Intent.ACTION_BOOT_COMPLETED))
        assertEquals(1, alarms().size)
        assertEquals(AlertWatch::class.java.name, started())
    }

    @Test fun `an alert set on the screen is known before any look`() {
        val now = System.currentTimeMillis()
        AlertWatch.arrange(ctx, Known(1, now / 1000.0 + 600, now / 1000.0 + 3600))
        AlertNotices.missed(ctx, door, now)
        assertEquals("No answer from homesrv: check this phone's connection and Tailscale. 1 alert armed; a message may come late.",
            manager.allNotifications.single().extras.getString("android.text"))
    }

    @Test fun `the first answered look tells the door what it could not see, once`() {
        AlertNotices.note(ctx, "start", "alarm")
        server.enqueue(MockResponse().setResponseCode(503))
        AlertNotices.look(ctx, door, "alarm")
        repeat(2) { look("a:1") }
        val paths = List(3) { server.takeRequest().path!! }
        assertTrue(paths[0], paths[0].endsWith("-alarm"))
        assertTrue(paths[1], Regex(".*&wait=25&notes=start-\\d{8}-alarm,alarm-\\d{8}-http503").matches(paths[1]))
        assertFalse(paths[2], "notes" in paths[2])
    }

    @Test fun `the look by alarm starts the service, which sets the next one and notes that it ran`() {
        inSession()
        AlertWatch.arrange(ctx, AlertNotices.known(ctx)!!)
        val alarm = shadowOf(alarms().single().operation)
        assertTrue(alarm.isForegroundService)
        shadowOf(ctx.getSystemService(AlarmManager::class.java)).scheduledAlarms.clear()
        Mute.set(ctx, MUTE_OPEN_END)
        val service = Robolectric.buildService(AlertWatch::class.java, alarm.savedIntent).create()
        try {
            synchronized(AlertNotices) { // the service's own look cannot end meanwhile
                service.startCommand(0, 1)
                val line = shadowOf(service.get()).lastForegroundNotification
                assertEquals("Price alerts · Muted", line.extras.getString("android.title"))
                assertEquals(listOf("Unmute"), buttons(line))
                assertEquals("the next look", 1, alarms().size)
                while (started() != null) Unit
                AlertWatch.arrange(ctx, AlertNotices.known(ctx)!!)
                assertEquals("an alert set while it only looks starts the line", AlertWatch::class.java.name, started())
            }
            // The service looks too, on a thread of its own, and finds no Tailscale. Waited for: destroy() does not stop a request
            // that is out, and its end would register its call in the next test.
            val until = System.currentTimeMillis() + 30_000
            while (asked().isEmpty() && System.currentTimeMillis() < until) Thread.sleep(20)
            assertEquals("the service's own look has ended", 1, asked().size)
            look("a:1")
            val path = server.takeRequest().path!!
            assertTrue(path, Regex(".*notes=start-\\d{8}-alarm.*").matches(path))
        } finally {
            // The service's own look ends on another thread and finds no VPN. Left running, it asks Android for the call in the next test.
            val end = System.currentTimeMillis() + 30_000
            while (vpnCalls().isEmpty() && System.currentTimeMillis() < end) Thread.sleep(20)
            service.destroy()
        }
    }

    @Test fun `no answer changes nothing`() {
        server.enqueue(MockResponse().setResponseCode(503))
        assertNull(AlertNotices.look(ctx, door, "work"))
        look("a:1")
        assertEquals("still the first look", 0, manager.size())
    }
}
