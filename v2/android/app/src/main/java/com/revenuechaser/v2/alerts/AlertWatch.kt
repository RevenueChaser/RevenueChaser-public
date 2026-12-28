package com.revenuechaser.v2.alerts

import android.annotation.SuppressLint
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
 * nothing runs; an alarm starts it again at the next open. Whatever stops it, [AlertWorker] still looks every 15 minutes
 * and starts it again. The CPU is not kept awake: the door's answer wakes the phone. After a miss it is, for the first
 * few tries, or the phone would sleep over them. The line shows when the door last answered. It stays until the close
 * when the door cannot be reached, and asks at once when a network (Tailscale's too) comes back.
 */
class AlertWatch : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var startId = 0
    private val again = Channel<Unit>(Channel.CONFLATED) // ends the pause after a miss
    private val back = AtomicBoolean() // a network came up since the last answer or miss
    private val networks = object : ConnectivityManager.NetworkCallback() {
        private var vpn: Network? = null
        override fun onAvailable(network: Network) {
            back.set(true)
            again.trySend(Unit)
        }
        // Told here, not asked in onAvailable: Android may not know it yet there.
        override fun onCapabilitiesChanged(network: Network, caps: NetworkCapabilities) {
            if (network == vpn || !caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) return
            vpn = network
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
        try {
            val type = if (Build.VERSION.SDK_INT >= 34) ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE else 0
            ServiceCompat.startForeground(this, LINE, line("Connecting…", System.currentTimeMillis()), type)
        } catch (e: IllegalStateException) { // Android refuses a start from the background: the 15-minute look stays
            stopSelf()
            return START_NOT_STICKY
        }
        if (current == null) {
            current = this
            scope.launch {
                val cm = getSystemService(ConnectivityManager::class.java)
                try {
                    // A request leaves VPN networks out unless told otherwise.
                    cm.registerNetworkCallback(NetworkRequest.Builder().removeCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN).build(), networks)
                    watch()
                } finally {
                    runCatching { cm.unregisterNetworkCallback(networks) }
                    done()
                    stopSelf(this@AlertWatch.startId) // a start that came meanwhile keeps the service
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
        super.onDestroy()
    }

    private suspend fun watch() {
        val door = phoneDoor(this, OkHttpClient.Builder().connectTimeout(10, TimeUnit.SECONDS).readTimeout(WAIT_S + 15L, TimeUnit.SECONDS).build())
        val began = System.currentTimeMillis()
        var last: Watch? = null
        var answered = began
        var misses = 0
        var said = ""
        var saidAt = 0L
        while (scope.isActive) {
            again.tryReceive() // what came before this look is answered by it
            val got = AlertNotices.look(this, door, last?.version, WAIT_S) { wake.acquire(AWAKE_MS) } // to show the message and to ask again
            val now = System.currentTimeMillis()
            if (got != null) {
                last = got
                answered = now
                misses = 0
                back.set(false)
            } else {
                if (back.getAndSet(false) && door.hasVpn()) misses = 0 // Tailscale, or the network under it, is back: the quick tries again
                misses += 1
                if (misses >= AWAKE_TRIES) AlertNotices.missed(this, door)
            }
            val known = last
            val kept = AlertNotices.lastKnown(this)
            if (lineHold(known, kept, now - began < SETTLE_MS, now) != Hold.Now) {
                known?.let { arrange(this, it.armed, it) }
                return
            }
            val words = holdWords(known, answered.takeIf { misses >= AWAKE_TRIES || now - it > LOST_MS }, now)
            if (scope.isActive && (words != said || now - saidAt > SAY_AGAIN_MS)) {
                said = words
                saidAt = now
                getSystemService(NotificationManager::class.java).notify(LINE, line(words, answered))
            }
            if (got == null) {
                val pause = pauseMs(misses, door.hasVpn(), known?.close ?: kept?.close ?: 0.0, now)
                // Awake through the pause and the next try; the last such try says "no answer" before the phone may sleep.
                if (misses < AWAKE_TRIES) wake.acquire(pause + TRY_MS)
                if (withTimeoutOrNull(pause) { again.receive() } != null && (back.get() || door.hasVpn())) wake.acquire(TRY_MS)
            }
        }
    }

    private fun line(text: String, atMs: Long): Notification = NotificationCompat.Builder(this, AlertNotices.QUIET)
        .setSmallIcon(R.drawable.ic_alert)
        .setContentTitle("Price alerts")
        .setContentText(text)
        .setOngoing(true).setSilent(true).setWhen(atMs).setShowWhen(true)
        .setPriority(NotificationCompat.PRIORITY_LOW)
        .setCategory(NotificationCompat.CATEGORY_SERVICE)
        .setContentIntent(AlertNotices.open(this))
        .build()

    companion object {
        private const val LINE = 2
        private const val WAIT_S = 25          // the door's most (ALERTS_WAIT_MAX_S)
        private const val AWAKE_MS = 2_000L
        private const val AWAKE_TRIES = 4
        private const val TRY_MS = 45_000L     // the most one held request takes to fail
        private const val SAY_AGAIN_MS = 300_000L
        private const val LOST_MS = 90_000L
        private const val SETTLE_MS = 45_000L

        @Volatile private var current: AlertWatch? = null

        /** A line that waits after a miss asks now. */
        fun nudge() {
            current?.again?.trySend(Unit)
        }

        /** Starts the line, sets the alarm for the next open, or takes that alarm back. */
        fun arrange(ctx: Context, armed: Int, watch: Watch) {
            AlertNotices.known(ctx, armed, watch)
            nudge() // the door has just answered; a line that is due to end sees it as well
            val alarms = ctx.getSystemService(AlarmManager::class.java)
            val start = PendingIntent.getForegroundService(ctx, 0, Intent(ctx, AlertWatch::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            when (val h = if (AlertNotices.canShow(ctx)) hold(armed, watch.open, watch.close, System.currentTimeMillis()) else Hold.No) {
                Hold.Now -> if (current == null) try {
                    ContextCompat.startForegroundService(ctx, Intent(ctx, AlertWatch::class.java))
                } catch (e: IllegalStateException) {
                    // From the background Android allows it only out of battery saving; the 15-minute look stays.
                }
                is Hold.From ->
                    if (Build.VERSION.SDK_INT < 31 || alarms.canScheduleExactAlarms()) alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, h.ms, start)
                    else alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, h.ms, start)
                Hold.No -> alarms.cancel(start)
            }
        }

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
