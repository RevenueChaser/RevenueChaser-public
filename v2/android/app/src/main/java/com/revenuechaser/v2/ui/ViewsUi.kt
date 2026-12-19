package com.revenuechaser.v2.ui

import androidx.compose.ui.Modifier
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.DEFAULT_VIEW
import com.revenuechaser.v2.repo.SavedView
import com.revenuechaser.v2.repo.parseViewsAnswer
import com.revenuechaser.v2.repo.viewDeleteBody
import com.revenuechaser.v2.repo.viewSaveBody
import com.revenuechaser.v2.repo.viewsDeletePath
import com.revenuechaser.v2.repo.viewsPath
import com.revenuechaser.v2.repo.viewsSavePath
import com.revenuechaser.v2.repo.viewsWhy
import com.revenuechaser.v2.ui.settings.RcInput
import kotlinx.serialization.json.JsonObject

/** What the toolbar needs to draw LAYOUTS, SAVE, RESET and their dialogs for one screen. */
data class ViewsUi(
    val views: Map<String, SavedView>,
    val down: String?,
    val active: String,
    val savingOpen: Boolean,
    val saveName: String,
    val saveErrors: List<String>,
    val removing: String?,
    val note: String?,
    val onPick: (String) -> Unit,
    val onSaveOpen: () -> Unit,
    val onSaveName: (String) -> Unit,
    val onSave: () -> Unit,
    val onSaveCancel: () -> Unit,
    val onRemoveAsk: (String) -> Unit,
    val onRemove: (String) -> Unit,
    val onRemoveCancel: () -> Unit,
    val clearNote: () -> Unit,
)

/** The saved-view hook of `v2/web/src/components/views.tsx`, kept on the screen's working copy. */
@Composable
fun rememberViewsUi(
    screen: String,
    capture: () -> JsonObject,
    apply: (JsonObject?) -> Unit,
    get: (String, (Result<Pair<Int, String>>) -> Unit) -> Unit,
    post: (String, String, (Result<Pair<Int, String>>) -> Unit) -> Unit,
): ViewsUi {
    var views by remember(screen) { mutableStateOf<Map<String, SavedView>>(emptyMap()) }
    var down by remember(screen) { mutableStateOf<String?>(null) }
    var active by remember(screen) { mutableStateOf(DEFAULT_VIEW) }
    var savingName by remember(screen) { mutableStateOf<String?>(null) }
    var saveErrors by remember(screen) { mutableStateOf<List<String>>(emptyList()) }
    var removing by remember(screen) { mutableStateOf<String?>(null) }
    var note by remember(screen) { mutableStateOf<String?>(null) }

    LaunchedEffect(screen) {
        get(viewsPath(screen)) { res ->
            res.onSuccess { (code, text) ->
                val a = parseViewsAnswer(code, text)
                if (a.ok && a.views != null) {
                    views = a.views
                    down = null
                } else down = viewsWhy(a, code)
            }.onFailure { down = it.message ?: it.javaClass.simpleName }
        }
    }

    fun pick(name: String) {
        val view = if (name == DEFAULT_VIEW) null else views[name]
        if (name != DEFAULT_VIEW && view == null) return
        apply(view?.state)
        active = name
    }

    fun save() {
        val name = (savingName ?: return).trim()
        val body = viewSaveBody(name, capture())
        post(viewsSavePath(screen), body) { res ->
            res.onSuccess { (code, text) ->
                val a = parseViewsAnswer(code, text)
                if (!a.ok) {
                    saveErrors = listOf("Not saved: ${viewsWhy(a, code)}")
                } else {
                    if (a.views != null) views = a.views
                    active = name
                    savingName = null
                    saveErrors = emptyList()
                }
            }.onFailure { saveErrors = listOf("Not saved: ${it.message ?: it.javaClass.simpleName}") }
        }
    }

    fun remove(name: String) {
        post(viewsDeletePath(screen), viewDeleteBody(name)) { res ->
            removing = null
            res.onSuccess { (code, text) ->
                val a = parseViewsAnswer(code, text)
                if (!a.ok) {
                    note = "Not deleted: ${viewsWhy(a, code)}"
                } else {
                    if (a.views != null) views = a.views
                    if (active == name) active = DEFAULT_VIEW
                }
            }.onFailure { note = "Not deleted: ${it.message ?: it.javaClass.simpleName}" }
        }
    }

    return ViewsUi(
        views = views,
        down = down,
        active = active,
        savingOpen = savingName != null,
        saveName = savingName ?: "",
        saveErrors = saveErrors,
        removing = removing,
        note = note,
        onPick = { pick(it) },
        onSaveOpen = { savingName = if (active == DEFAULT_VIEW) "" else active; saveErrors = emptyList() },
        onSaveName = { savingName = it; saveErrors = emptyList() },
        onSave = { save() },
        onSaveCancel = { savingName = null; saveErrors = emptyList() },
        onRemoveAsk = { removing = it },
        onRemove = { name -> remove(name) },
        onRemoveCancel = { removing = null },
        clearNote = { note = null },
    )
}

/** The SAVE dialog and the delete confirm. */
@Composable
fun ViewsDialogs(v: ViewsUi) {
    val c = LocalRc.current
    if (v.savingOpen) {
        val trimmed = v.saveName.trim()
        AlertDialog(
            onDismissRequest = v.onSaveCancel,
            containerColor = c.card,
            title = { Text("Save view", color = c.bright, fontSize = 14.sp) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Name", color = c.muted, fontSize = 11.sp)
                    RcInput(v.saveName.take(40), { v.onSaveName(it.take(40)) }, "View name", Modifier.fillMaxWidth())
                    if (trimmed.isNotEmpty() && trimmed in v.views) {
                        Text("Replaces the saved view \"$trimmed\".", color = c.muted, fontSize = 12.5.sp)
                    }
                    v.saveErrors.forEach { Text(it, color = c.neg, fontSize = 12.5.sp) }
                }
            },
            dismissButton = { TextButton(onClick = v.onSaveCancel) { Text("Cancel", color = c.fg, fontSize = 12.5.sp) } },
            confirmButton = {
                TextButton(onClick = v.onSave, enabled = trimmed.isNotEmpty()) {
                    Text("Save", color = if (trimmed.isEmpty()) c.muted else c.accent, fontSize = 12.5.sp)
                }
            },
        )
    }
    val removing = v.removing
    if (removing != null) {
        AlertDialog(
            onDismissRequest = v.onRemoveCancel,
            containerColor = c.card,
            title = { Text("Delete saved view", color = c.bright, fontSize = 14.sp) },
            text = {
                Text("Delete the saved view \"$removing\"? The screen keeps what it shows now.", color = c.fg, fontSize = 12.5.sp)
            },
            dismissButton = { TextButton(onClick = v.onRemoveCancel) { Text("Cancel", color = c.fg, fontSize = 12.5.sp) } },
            confirmButton = { TextButton(onClick = { v.onRemove(removing) }) { Text("Delete", color = c.accent, fontSize = 12.5.sp) } },
        )
    }
}
