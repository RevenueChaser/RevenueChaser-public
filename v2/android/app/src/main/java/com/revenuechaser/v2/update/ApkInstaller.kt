package com.revenuechaser.v2.update

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.widget.Toast
import kotlinx.coroutines.flow.MutableStateFlow
import java.io.File

/**
 * Hands a downloaded, digest-checked APK to Android's own installer (a [PackageInstaller] session). Android shows its
 * confirmation, keeps the app's data, and refuses an APK signed with another certificate. The app never installs
 * anything silently.
 */
object ApkInstaller {
    /** False until avo allows "install unknown apps" for RevenueChaser once; [openPermissionScreen] leads there. */
    fun canInstall(context: Context): Boolean = context.packageManager.canRequestPackageInstalls()

    fun openPermissionScreen(context: Context) {
        context.startActivity(
            Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${context.packageName}"))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
        )
    }

    /** Counts the installer's final answers (installed, cancelled, failed); the controller waits for the next one. */
    val answers = MutableStateFlow(0)

    fun install(context: Context, apk: File) {
        val installer = context.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
            setAppPackageName(context.packageName)
            if (Build.VERSION.SDK_INT >= 31) setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_REQUIRED)
        }
        val id = installer.createSession(params)
        var committed = false
        // A session that fails before commit is abandoned: closing it alone leaves it open until Android ages it out.
        try { installer.openSession(id).use { session ->
            apk.inputStream().use { input ->
                session.openWrite("revenuechaser.apk", 0, apk.length()).use { out ->
                    input.copyTo(out)
                    session.fsync(out)
                }
            }
            val status = PendingIntent.getBroadcast(
                context, id, Intent(context, InstallResultReceiver::class.java).setPackage(context.packageName),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE, // the installer adds its extras
            )
            session.commit(status.intentSender)
            committed = true
        } } finally {
            if (!committed) installer.abandonSession(id)
        }
    }
}

/** The installer's answer: show its confirmation screen, or say in one line why it did not install. */
class InstallResultReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        when (intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                @Suppress("DEPRECATION")
                val confirm = if (Build.VERSION.SDK_INT >= 33) intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
                    else intent.getParcelableExtra(Intent.EXTRA_INTENT)
                confirm?.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)?.let(context::startActivity)
            }
            PackageInstaller.STATUS_SUCCESS -> { File(context.cacheDir, UPDATE_DIR).deleteRecursively(); ApkInstaller.answers.value++ }
            PackageInstaller.STATUS_FAILURE_ABORTED -> ApkInstaller.answers.value++ // avo tapped Cancel
            else -> {
                ApkInstaller.answers.value++
                Toast.makeText(context, "Update not installed: " +
                    (intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: "unknown reason"), Toast.LENGTH_LONG).show()
            }
        }
    }
}

const val UPDATE_DIR = "updates"
