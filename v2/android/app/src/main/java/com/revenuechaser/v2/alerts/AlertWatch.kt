package com.revenuechaser.v2.alerts

import android.annotation.SuppressLint
import android.app.ActivityManager
import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.net.Uri
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.provider.Settings
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import com.revenuechaser.v2.R
import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.phoneDoor
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull
import okhttp3.OkHttpClient
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/**
 * The held line: while New York trades and an alert is armed, the phone keeps one request open at the door, which
 * answers the second something fires. Android asks for a permanent (quiet) notification for that. Outside the session
 * nothing runs; an alarm starts it again at the next open. Around the session an alarm also starts this service for
 * one look ([nextLook]), whatever stopped it: a phone that lies still gives a foreground service network, and a
 * broadcast receiver hardly any (#3325). A look that finds nothing to hold ends at once. The CPU is not kept awake:
 * the door's answer wakes the phone. After a miss it is, for the first few tries, or the phone would sleep over them.
 * The line shows when the door last answered. It stays until the close when the door cannot be reached, and asks at
 * once when a network (Tailscale's too) comes back.
 */
class AlertWatch : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    @Volatile private var startId = 0
    @Volatile private var holding = false // false while it only looks: an alert set meanwhile needs a start of its own
    @Volatile private var shown: Notification? = null
    @Volatile private var asLook = false // the newest start was for one look, not for the line
    @Volatile private var drawn: Pair<String, Long>? = null // the line's words, and when the door last answered
    private val again = Channel<Unit>(Channel.CONFLATED) // ends the pause after a miss
    private val back = AtomicBoolean() // a network came up since the last answer or miss
    private val networks = object : ConnectivityManager.NetworkCallback() {
        private var vpn: Network? = null

        override fun onAvailable(network: Network) = up()

        // Told here, not asked in onAvailable: Android may not know it yet there.
        override fun onCapabilitiesChanged(network: Network, caps: NetworkCapabilities) {
            if (network == vpn || !caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) return
            vpn = network
            up()
        }

        private fun up() {
            back.set(true)
            again.trySend(Unit)
        }
    }
    private val wake by lazy {
        getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "rc:alerts").apply { setReferenceCounted(false) }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        this.startId = startId
        wake.acquire(TRY_MS) // an alarm keeps the phone awake only until it has asked for this start
        val look = intent?.action == LOOK
        asLook = look
        if (look) {
            AlertNotices.known(this)?.let { lookAt(this, nextLook(it, System.currentTimeMillis())) } // first: the chain holds whatever follows
            again.trySend(Unit)
        }
        val idle = getSystemService(PowerManager::class.java).isDeviceIdleMode
        AlertNotices.note(this, "start", (if (look) "alarm" else "line") + (if (idle) "Idle" else "") + (if (exempt(this)) "Exempt" else ""))
        try {
            val type = if (Build.VERSION.SDK_INT >= 34) ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE else 0
            ServiceCompat.startForeground(this, LINE, shown ?: line("Connecting…", System.currentTimeMillis()), type)
        } catch (e: IllegalStateException) { // Android refuses a start from the background: the 15-minute look stays
            if (current == null) stopSelf() // a line that is held goes on
            return START_NOT_STICKY
        }
        if (current == null) {
            current = this
            scope.launch {
                val cm = getSystemService(ConnectivityManager::class.java)
                var ended = false
                try {
                    // A request leaves VPN networks out unless told otherwise.
                    cm.registerNetworkCallback(NetworkRequest.Builder().removeCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN).build(), networks)
                    var id = this@AlertWatch.startId
                    watch(look)
                    while (scope.isActive && !stopSelfResult(id)) { // a start came meanwhile: one more look
                        id = this@AlertWatch.startId
                        watch(asLook)
                    }
                    ended = true
                } finally {
                    runCatching { cm.unregisterNetworkCallback(networks) }
                    done()
                    if (!ended) stopSelf()
                }
            }
        }
        return START_STICKY
    }

    private fun done() {
        if (current === this) current = null
    }

    override fun onDestroy() {
        done()
        scope.cancel()
        if (wake.isHeld) wake.release()
        super.onDestroy()
    }

    /** [look]: started for one look, which stays only when there is something to hold. */
    private suspend fun watch(look: Boolean) {
        if (!AlertNotices.canShow(this)) { // turned off since the alarm was set: take the alarms back
            AlertNotices.known(this)?.let { arrange(this, it) }
            return
        }
        val door = phoneDoor(this, OkHttpClient.Builder().connectTimeout(10, TimeUnit.SECONDS).readTimeout(WAIT_S + 15L, TimeUnit.SECONDS).build())
        val began = System.currentTimeMillis()
        holding = false
        var last: Watch? = null
        var answered = began
        var misses = 0
        var said = ""
        var saidAt = 0L
        while (scope.isActive) {
            again.tryReceive() // what came before this look is answered by it
            val got = AlertNotices.look(this, door, if (look && last == null) "alarm" else "line", last?.version, WAIT_S) { wake.acquire(AWAKE_MS) } // to show the message and to ask again
            val now = System.currentTimeMillis()
            if (got != null) {
                last = got
                answered = now
                misses = 0
                back.set(false)
            } else {
                if (back.getAndSet(false) && door.hasVpn()) misses = 0 // the quick tries start again
                misses += 1
                // By the clock too: on a network that comes and goes the count starts again each time.
                if (misses >= AWAKE_TRIES || now - maxOf(began, AlertNotices.missedSince(this) ?: now) >= LOST_MS) AlertNotices.missed(this, door)
            }
            val known = last
            // The live lane reads an alert set on this phone up to 15 s later: it is not "none armed" yet.
            val armed = if (known != null && known.armed == 0 && !look && now - began < SETTLE_MS) 1 else known?.armed ?: 1
            val price = AlertNotices.canShowPrice(this)
            // Without any answer yet it goes by what the phone knew: Tailscale may come back an hour after the open.
            val before = AlertNotices.known(this)
            val due = known?.let { hold(if (price) armed else 0, it.open, it.close, now) } ?: before?.let { hold(if (price) it.armed else 0, it.open, it.close, now) }
            // A look ends with its awake tries: asleep it would last until the next alarm and use that one up.
            if (due != Hold.Now && (known != null || look && misses >= AWAKE_TRIES || now - began > GIVE_UP_MS)) {
                holding = false // an alert set from here on needs a start of its own
                AlertNotices.known(this)?.let { arrange(this, it) } // read only now: an alert set a moment ago is in it
                return
            }
            val words = holdWords(known, answered.takeIf { misses >= AWAKE_TRIES || now - it > LOST_MS }, now)
            holding = due == Hold.Now
            val state = "$words ${Mute.until(this, now)}" // a mute that has run out is taken from the line too
            if (scope.isActive && (state != said || now - saidAt > SAY_AGAIN_MS)) {
                said = state
                saidAt = now
                drawn = words to answered
                draw()
            }
            if (got == null) {
                val pause = pauseMs(misses, door.hasVpn(), (known?.close ?: before?.close) ?: Double.MAX_VALUE, now)
                // Awake through the pause and the next try; the last such try says "no answer" before the phone may sleep.
                if (misses < AWAKE_TRIES) wake.acquire(pause + TRY_MS) else if (wake.isHeld) wake.release()
                if (withTimeoutOrNull(pause) { again.receive() } != null && (back.get() || door.hasVpn())) wake.acquire(TRY_MS)
            }
        }
    }

    @Synchronized
    private fun draw() {
        val (words, atMs) = drawn ?: return
        shown = line(words, atMs).also { getSystemService(NotificationManager::class.java).notify(LINE, it) }
    }

    private fun line(text: String, atMs: Long): Notification = NotificationCompat.Builder(this, AlertNotices.QUIET)
        .setSmallIcon(R.drawable.ic_alert)
        .setContentTitle(System.currentTimeMillis().let { now -> Mute.until(this, now)?.let { "Price alerts · ${muteWords(it, now)}" } ?: "Price alerts" })
        .setContentText(text)
        .setOngoing(true).setSilent(true).setWhen(atMs).setShowWhen(true)
        .setPriority(NotificationCompat.PRIORITY_LOW)
        .setCategory(NotificationCompat.CATEGORY_SERVICE)
        .setContentIntent(AlertNotices.open(this))
        .let { Mute.buttons(this, it) }
        .build()

    companion object {
        private const val LOOK = "com.revenuechaser.v2.alerts.LOOK"
        private const val LINE = 2
        private const val WAIT_S = 25          // the door's most (ALERTS_WAIT_MAX_S)
        private const val AWAKE_MS = 2_000L
        private const val AWAKE_TRIES = 4
        private const val TRY_MS = 45_000L     // the most one held request takes to fail
        private const val SAY_AGAIN_MS = 300_000L
        private const val LOST_MS = 90_000L
        private const val SETTLE_MS = 45_000L
        private const val GIVE_UP_MS = 300_000L
        private const val SAY_MS = 55_000L     // the worker's second look comes a minute after its first

        @Volatile private var current: AlertWatch? = null

        /** A line that waits after a miss asks now. */
        fun nudge() {
            current?.again?.trySend(Unit)
        }

        /** The line, if one is held, says at once what was muted. */
        fun redraw() {
            current?.draw()
        }

        /** One look for a caller outside the app's screens, blocking; false without an answer. With [say] a miss is said
         * once there was no answer for a minute: a door that restarts is not worth it. */
        fun lookAndArrange(ctx: Context, door: Door, by: String, say: Boolean = true, nowMs: Long = System.currentTimeMillis()): Boolean {
            if (!AlertNotices.canShow(ctx)) return true
            val got = AlertNotices.look(ctx, door, by)
            if (got == null && say && nowMs - (AlertNotices.missedSince(ctx) ?: nowMs) >= SAY_MS) AlertNotices.missed(ctx, door, nowMs)
            (got?.let { Known(it.armed, it.open, it.close) } ?: AlertNotices.known(ctx))?.let { arrange(ctx, it) }
            return got != null
        }

        /** Sets the alarm of the next look; the one before it is replaced. */
        fun lookAt(ctx: Context, ms: Long) = at(ctx, ms, atAlarm(ctx))

        private fun atAlarm(ctx: Context): PendingIntent =
            PendingIntent.getForegroundService(ctx, 0, Intent(LOOK, null, ctx, AlertWatch::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

        private fun at(ctx: Context, ms: Long, what: PendingIntent) {
            val alarms = ctx.getSystemService(AlarmManager::class.java)
            if (Build.VERSION.SDK_INT < 31 || alarms.canScheduleExactAlarms()) alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, ms, what)
            else alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, ms, what)
        }

        /** Sets the alarm of the next look, and starts the line, sets the alarm for the next open, or takes that alarm back. */
        fun arrange(ctx: Context, k: Known) {
            AlertNotices.know(ctx, k)
            val alarms = ctx.getSystemService(AlarmManager::class.java)
            val now = System.currentTimeMillis()
            if (AlertNotices.canShow(ctx)) lookAt(ctx, nextLook(k, now)) else alarms.cancel(atAlarm(ctx))
            val start = PendingIntent.getForegroundService(ctx, 0, Intent(ctx, AlertWatch::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            when (val h = if (AlertNotices.canShowPrice(ctx)) hold(k.armed, k.open, k.close, now) else Hold.No) {
                Hold.Now -> if (current?.holding != true) try {
                    ContextCompat.startForegroundService(ctx, Intent(ctx, AlertWatch::class.java))
                } catch (e: IllegalStateException) {
                    // From the background Android allows it only out of battery saving; the 15-minute look stays.
                }
                is Hold.From -> at(ctx, h.ms, start)
                Hold.No -> alarms.cancel(start)
            }
        }

        /** Whether Android stops this app whenever it is closed ("Restricted" in its battery settings). */
        fun restricted(ctx: Context): Boolean = ctx.getSystemService(ActivityManager::class.java).isBackgroundRestricted

        fun batterySettings(ctx: Context) =
            ctx.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:${ctx.packageName}")))

        /** Whether the app is out of Android's battery saving. */
        fun exempt(ctx: Context): Boolean = ctx.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(ctx.packageName)

        @SuppressLint("BatteryLife") // a private app with one user; this is what the line needs
        fun askExempt(ctx: Context) = try {
            ctx.startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:${ctx.packageName}")))
        } catch (e: ActivityNotFoundException) {
            ctx.startActivity(Intent(Settings.ACTION_SETTINGS))
        }
    }
}
