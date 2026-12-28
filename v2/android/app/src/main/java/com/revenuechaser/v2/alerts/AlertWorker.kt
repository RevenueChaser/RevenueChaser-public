package com.revenuechaser.v2.alerts

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.revenuechaser.v2.repo.phoneDoor
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import java.util.concurrent.TimeUnit

/**
 * The look for messages every 15 minutes, the least Android allows, and once at every app start. It has no network
 * constraint: over the tailnet VPN that one kept the homesrv app's job from ever running (6 Dec 2026). A look that
 * reaches no door says so when an alert is armed (#3225), and the next one brings what was missed. It also starts
 * [AlertWatch] when due.
 */
class AlertWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result {
        val ctx = applicationContext
        if (AlertNotices.canShow(ctx)) {
            val door = phoneDoor(ctx)
            suspend fun look() = withContext(Dispatchers.IO) { AlertNotices.look(ctx, door) }
            // A VPN that comes back after sleep, or a door that restarts, gets a minute before it is said.
            val got = look() ?: run { delay(60_000); look() }
            if (got != null) AlertWatch.arrange(ctx, got.armed, got) else {
                AlertNotices.missed(ctx, door)
                AlertWatch.nudge() // the line's own pause stands still while the phone sleeps: it may be past the close
            }
        }
        return Result.success()
    }

    companion object {
        fun schedule(ctx: Context) {
            AlertNotices.channels(ctx)
            WorkManager.getInstance(ctx).enqueueUniquePeriodicWork(
                "alerts", ExistingPeriodicWorkPolicy.UPDATE, PeriodicWorkRequestBuilder<AlertWorker>(15, TimeUnit.MINUTES).build(),
            )
            now(ctx)
        }

        fun now(ctx: Context) {
            WorkManager.getInstance(ctx).enqueueUniqueWork("alerts-now", ExistingWorkPolicy.REPLACE, OneTimeWorkRequestBuilder<AlertWorker>().build())
        }
    }
}
