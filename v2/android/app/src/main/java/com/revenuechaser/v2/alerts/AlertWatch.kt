package com.revenuechaser.v2.alerts

import android.annotation.SuppressLint
import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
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
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient
import java.util.concurrent.TimeUnit

/**
 * The held line: while New York trades and an alert is armed, the phone keeps one request open at the door, which
 * answers the second something fires. Android asks for a permanent (quiet) notification for that. Outside the session
 * nothing runs; an alarm starts it again at the next open. Whatever stops it, [AlertWorker] still looks every 15 minutes
 * and starts it again. The CPU is not kept awake: the door's answer wakes the phone.
 */
class AlertWatch : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val wake by lazy {
        getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "rc:alerts").apply { setReferenceCounted(false) }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        try {
            val type = if (Build.VERSION.SDK_INT >= 34) ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE else 0
            ServiceCompat.startForeground(this, LINE, line("Connecting…"), type)
        } catch (e: IllegalStateException) { // Android refuses a start from the background: the 15-minute look stays
            stopSelf()
            return START_NOT_STICKY
        }
        if (!running) {
            running = true
            scope.launch {
                try {
                    watch()
                } finally {
                    running = false
                    stopSelf()
                }
            }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        running = false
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
        while (scope.isActive) {
            val got = AlertNotices.look(this, door, last?.version, WAIT_S)
            wake.acquire(AWAKE_MS) // long enough to show the message and to ask again
            val now = System.currentTimeMillis()
            if (got != null) {
                last = got
                answered = now
                misses = 0
            } else misses += 1
            val known = last
            // The live lane reads an alert set on this phone up to 15 s later: it is not "none armed" yet.
            val armed = if (known != null && known.armed == 0 && now - began < SETTLE_MS) 1 else known?.armed ?: 1
            if (known != null && hold(armed, known.open, known.close, now) != Hold.Now || known == null && now - began > GIVE_UP_MS) {
                known?.let { arrange(this, it.armed, it) }
                return
            }
            val words = holdWords(known, answered.takeIf { now - it > LOST_MS }, now)
            if (words != said) {
                said = words
                getSystemService(NotificationManager::class.java).notify(LINE, line(words))
            }
            if (got == null) delay((RETRY_MS shl misses.coerceAtMost(4)).coerceAtMost(60_000L))
        }
    }

    private fun line(text: String): Notification = NotificationCompat.Builder(this, AlertNotices.QUIET)
        .setSmallIcon(R.drawable.ic_alert)
        .setContentTitle("Price alerts")
        .setContentText(text)
        .setOngoing(true).setSilent(true).setShowWhen(false)
        .setPriority(NotificationCompat.PRIORITY_LOW)
        .setCategory(NotificationCompat.CATEGORY_SERVICE)
        .setContentIntent(AlertNotices.open(this))
        .build()

    companion object {
        private const val LINE = 2
        private const val WAIT_S = 25          // the door's most (ALERTS_WAIT_MAX_S)
        private const val AWAKE_MS = 2_000L
        private const val RETRY_MS = 5_000L
        private const val LOST_MS = 90_000L
        private const val SETTLE_MS = 45_000L
        private const val GIVE_UP_MS = 300_000L

        @Volatile private var running = false

        /** Starts the line, sets the alarm for the next open, or takes that alarm back. */
        fun arrange(ctx: Context, armed: Int, watch: Watch) {
            val alarms = ctx.getSystemService(AlarmManager::class.java)
            val start = PendingIntent.getForegroundService(ctx, 0, Intent(ctx, AlertWatch::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            when (val h = if (AlertNotices.canShow(ctx)) hold(armed, watch.open, watch.close, System.currentTimeMillis()) else Hold.No) {
                Hold.Now -> if (!running) try {
                    ContextCompat.startForegroundService(ctx, Intent(ctx, AlertWatch::class.java))
                } catch (e: IllegalStateException) {
                    // From the background Android allows it only out of battery saving; the 15-minute look stays.
                }
                is Hold.From -> alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, h.ms, start)
                Hold.No -> alarms.cancel(start)
            }
        }

        /** Whether the app is out of Android's battery saving. */
        fun exempt(ctx: Context): Boolean = ctx.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(ctx.packageName)

        @SuppressLint("BatteryLife") // a private app with one user; this is what the line needs
        fun askExempt(ctx: Context) =
            ctx.startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:${ctx.packageName}")))
    }
}
