package com.revenuechaser.v2.repo

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.intOrNull

/** Saved views of a v2 screen (#2187): the same server store and bodies as `v2/web/src/components/views.tsx`. */

const val VIEWS_BASE = "api/v1/proxy/api/settings/views"
fun viewsPath(screen: String) = "$VIEWS_BASE/$screen"
fun viewsSavePath(screen: String) = "$VIEWS_BASE/$screen/save"
fun viewsDeletePath(screen: String) = "$VIEWS_BASE/$screen/delete"
const val DEFAULT_VIEW = "Default"

/** A stored view: its name and the screen state the server kept (`{v, screen}` → `screen`). */
data class SavedView(val name: String, val state: JsonObject)

data class ViewsAnswer(
    val ok: Boolean,
    val views: Map<String, SavedView>?,
    val errors: List<String>,
    val error: String?,
)

private val viewsJson = Json { ignoreUnknownKeys = true }

/** The save body: `{name, view: {v: 1, screen}}`. */
fun viewSaveBody(name: String, screen: JsonObject): String =
    JsonObject(
        mapOf(
            "name" to JsonPrimitive(name),
            "view" to JsonObject(mapOf("v" to JsonPrimitive(1), "screen" to screen)),
        ),
    ).toString()

/** The delete body: `{name}`. */
fun viewDeleteBody(name: String): String = JsonObject(mapOf("name" to JsonPrimitive(name))).toString()

/** The server's answer to a read, save or delete; anything unreadable parses as an empty refusal. */
fun parseViewsAnswer(code: Int, body: String): ViewsAnswer {
    val root = runCatching { viewsJson.parseToJsonElement(body) as? JsonObject }.getOrNull()
    val ok = code in 200..299 && root != null && (root["ok"] as? JsonPrimitive)?.booleanOrNull != false
    val errors = (root?.get("errors") as? kotlinx.serialization.json.JsonArray)
        ?.mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> p.isString }?.content }.orEmpty()
    val error = (root?.get("error") as? JsonPrimitive)?.takeIf { it.isString }?.content
    val viewsEl = root?.get("views") as? JsonObject
    val views = viewsEl?.mapNotNull { (name, el) ->
        val obj = el as? JsonObject ?: return@mapNotNull null
        val screen = obj["screen"] as? JsonObject ?: return@mapNotNull null
        name to SavedView(name, screen)
    }?.toMap()
    return ViewsAnswer(ok, views, errors, error)
}

/** The words a refusal or failure shows (web `why`). */
fun viewsWhy(answer: ViewsAnswer, status: Int): String =
    answer.errors.joinToString("; ").ifEmpty { answer.error ?: "HTTP $status" }

/** A view's integer `v` if present (unused by the app but kept for symmetric parse tests). */
@Suppress("unused")
internal fun JsonElement.viewVersion(): Int? = ((this as? JsonObject)?.get("v") as? JsonPrimitive)?.intOrNull
