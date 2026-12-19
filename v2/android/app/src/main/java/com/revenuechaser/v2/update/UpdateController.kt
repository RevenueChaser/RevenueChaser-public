package com.revenuechaser.v2.update

import android.content.Context
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.io.File

/** What the update banner shows while avo installs. */
sealed interface InstallState {
    data object Idle : InstallState
    data object Downloading : InstallState
    /** Android has not yet allowed installs from RevenueChaser: the banner leads to that setting. */
    data object NeedsPermission : InstallState
    data class Failed(val message: String) : InstallState
}

/** The banner's two halves: which newer release there is, and how installing it goes. */
class UpdateController(private val checker: UpdateChecker) {
    private val _state = MutableStateFlow<InstallState>(InstallState.Idle)
    val state: StateFlow<InstallState> = _state.asStateFlow()
    val offer: StateFlow<ReleaseInfo?> get() = checker.offer

    /** True when the download page was read. */
    suspend fun check(force: Boolean = false): Boolean {
        try { checker.check(force) } catch (e: CancellationException) { throw e } catch (_: Exception) { }   // #972
        return checker.lastOk
    }

    /** Download, check the digest, hand to Android. Android's own screen asks avo to confirm. */
    suspend fun install(context: Context, info: ReleaseInfo) {
        if (!ApkInstaller.canInstall(context)) {
            _state.value = InstallState.NeedsPermission
            ApkInstaller.openPermissionScreen(context)
            return
        }
        _state.value = InstallState.Downloading
        _state.value = try {
            val apk = checker.download(info, File(context.cacheDir, UPDATE_DIR))
            ApkInstaller.install(context, apk)
            InstallState.Idle
        } catch (e: CancellationException) {
            _state.value = InstallState.Idle
            throw e
        } catch (e: Exception) {
            InstallState.Failed(e.message?.take(120) ?: "download failed")
        }
    }
}
