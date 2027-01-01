package com.yjgame.rivenlens.data

import android.content.Context
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import org.json.JSONArray
import org.json.JSONObject

data class WishlistItem(
    val id: String,
    val nameZh: String,
    val nameEn: String,
    val category: String,
    val targetPlat: Int? = null,
    val note: String = "",
    val addedAt: Long = System.currentTimeMillis()
)

/**
 * SharedPreferences-backed wishlist store exposing a reactive [StateFlow] of [WishlistItem].
 */
class WishlistStore(context: Context) {
    private val prefs = context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
    private val lock = Any()
    private val _items = MutableStateFlow(loadFromPrefs())

    val items: StateFlow<List<WishlistItem>> = _items.asStateFlow()

    companion object {
        private const val PREFS_NAME = "riven_lens_prefs"
        private const val KEY_WISHLIST_JSON = "wishlist_items_json"

        @Volatile
        private var instance: WishlistStore? = null

        fun getInstance(context: Context): WishlistStore {
            return instance ?: synchronized(this) {
                instance ?: WishlistStore(context.applicationContext).also { instance = it }
            }
        }
    }

    fun contains(id: String): Boolean {
        return _items.value.any { it.id == id }
    }

    /**
     * Toggles [item] in the wishlist. Returns `true` if added, `false` if removed.
     */
    fun toggle(item: WishlistItem): Boolean {
        synchronized(lock) {
            val current = _items.value.toMutableList()
            val idx = current.indexOfFirst { it.id == item.id }
            val added = if (idx >= 0) {
                current.removeAt(idx)
                false
            } else {
                current.add(0, item)
                true
            }
            saveToPrefs(current)
            _items.value = current.toList()
            return added
        }
    }

    fun updateTargetPlat(id: String, plat: Int?) {
        synchronized(lock) {
            val current = _items.value.map { item ->
                if (item.id == id) {
                    item.copy(targetPlat = plat?.takeIf { it > 0 })
                } else {
                    item
                }
            }
            saveToPrefs(current)
            _items.value = current
        }
    }

    fun remove(id: String) {
        synchronized(lock) {
            val current = _items.value.filterNot { it.id == id }
            if (current.size != _items.value.size) {
                saveToPrefs(current)
                _items.value = current
            }
        }
    }

    fun reload() {
        synchronized(lock) {
            _items.value = loadFromPrefs()
        }
    }

    private fun loadFromPrefs(): List<WishlistItem> {
        val raw = prefs.getString(KEY_WISHLIST_JSON, "").orEmpty()
        if (raw.isBlank()) return emptyList()
        return try {
            val arr = JSONArray(raw)
            val result = ArrayList<WishlistItem>(arr.length())
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                val id = o.optString("id", "").trim()
                if (id.isEmpty()) continue
                val targetPlat = if (o.has("targetPlat") && !o.isNull("targetPlat")) {
                    o.optInt("targetPlat", -1).takeIf { it > 0 }
                } else {
                    null
                }
                result.add(
                    WishlistItem(
                        id = id,
                        nameZh = o.optString("nameZh", id),
                        nameEn = o.optString("nameEn", ""),
                        category = o.optString("category", ""),
                        targetPlat = targetPlat,
                        note = o.optString("note", ""),
                        addedAt = o.optLong("addedAt", System.currentTimeMillis())
                    )
                )
            }
            result
        } catch (_: Exception) {
            emptyList()
        }
    }

    private fun saveToPrefs(list: List<WishlistItem>) {
        val arr = JSONArray()
        for (item in list) {
            val o = JSONObject()
            o.put("id", item.id)
            o.put("nameZh", item.nameZh)
            o.put("nameEn", item.nameEn)
            o.put("category", item.category)
            if (item.targetPlat != null) {
                o.put("targetPlat", item.targetPlat)
            } else {
                o.put("targetPlat", JSONObject.NULL)
            }
            o.put("note", item.note)
            o.put("addedAt", item.addedAt)
            arr.put(o)
        }
        prefs.edit().putString(KEY_WISHLIST_JSON, arr.toString()).apply()
    }
}
