package com.yjgame.rivenlens.data

import android.content.Context
import android.graphics.RectF
import com.yjgame.rivenlens.core.WorldStateClient
import com.yjgame.rivenlens.ui.i18n.tr
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import org.json.JSONObject
import java.time.Instant

enum class OcrScanMode(
    val labelZh: String,
    val descZh: String,
    val labelEn: String,
    val descEn: String
) {
    RIVEN(
        "紫卡估值",
        "识别紫卡武器、等级与词条，自动评分并支持一键配装",
        "Riven Eval",
        "Scan Riven weapon, rank & stats for auto grading and 1-tap build optimization"
    ),
    RELIC(
        "开核桃比价",
        "识别 4 选 1 虚空遗物奖励，高亮最优白金/杜卡德",
        "Relic Picker",
        "Scan 4-choice Void Relic rewards and highlight the best Platinum / Ducat pick"
    ),
    INVENTORY_SNIP(
        "仓库框选查价",
        "框选仓库或杜卡德亭任意区域，批量识别 Prime 部件价格",
        "Inventory Snip",
        "Select any inventory or Ducat Kiosk region to batch-scan Prime part prices"
    );

    fun localizedLabel(): String = tr(labelZh, labelEn)
    fun localizedDesc(): String = tr(descZh, descEn)
}

class PrefsStore(context: Context) {
    private val prefs = context.getSharedPreferences("riven_lens_prefs", Context.MODE_PRIVATE)

    private val _wmUsernameFlow = MutableStateFlow(prefs.getString("wm_username", "").orEmpty())
    val wmUsernameFlow: StateFlow<String> = _wmUsernameFlow.asStateFlow()

    var wmUsername: String
        get() = prefs.getString("wm_username", "").orEmpty()
        set(value) {
            val trimmed = value.trim()
            prefs.edit().putString("wm_username", trimmed).apply()
            _wmUsernameFlow.value = trimmed
        }

    var ocrMode: OcrScanMode
        get() {
            val name = prefs.getString("ocr_mode", OcrScanMode.RIVEN.name)
            return OcrScanMode.entries.firstOrNull { it.name == name } ?: OcrScanMode.RIVEN
        }
        set(value) = prefs.edit().putString("ocr_mode", value.name).apply()

    companion object {
        val VALID_THEME_MODES: Set<String> = setOf(
            "paper_brutal",
            "dark_gold",
            "orokin_void",
            "orokin_prime",
            "corpus_cyber",
            "kuva_crimson",
            "jade_emerald"
        )
        val VALID_LANGUAGE_MODES: Set<String> = setOf("zh_CN", "zh_TW", "en_US")
    }

    var themeMode: String
        get() {
            val v = prefs.getString("ui_theme_mode", "paper_brutal").orEmpty()
            return if (v in VALID_THEME_MODES) v else "paper_brutal"
        }
        set(value) {
            val safe = if (value in VALID_THEME_MODES) value else "paper_brutal"
            prefs.edit().putString("ui_theme_mode", safe).apply()
        }

    var languageMode: String
        get() {
            val v = prefs.getString("ui_language_mode", "zh_CN").orEmpty()
            return if (v in VALID_LANGUAGE_MODES) v else "zh_CN"
        }
        set(value) {
            val safe = if (value in VALID_LANGUAGE_MODES) value else "zh_CN"
            prefs.edit().putString("ui_language_mode", safe).apply()
        }

    var fontScale: Float
        get() = prefs.getFloat("ui_font_scale", 1.0f).coerceIn(0.85f, 1.30f)
        set(value) = prefs.edit().putFloat("ui_font_scale", value.coerceIn(0.85f, 1.30f)).apply()

    // ---- Background Notification Settings ----

    var bgNotifyEnabled: Boolean
        get() = prefs.getBoolean("bg_notify_enabled", false)
        set(value) = prefs.edit().putBoolean("bg_notify_enabled", value).apply()

    var bgNotifyArbitration: Boolean
        get() = prefs.getBoolean("bg_notify_arbitration", true)
        set(value) = prefs.edit().putBoolean("bg_notify_arbitration", value).apply()

    var bgNotifyAlerts: Boolean
        get() = prefs.getBoolean("bg_notify_alerts", true)
        set(value) = prefs.edit().putBoolean("bg_notify_alerts", value).apply()

    var bgNotifyBaro: Boolean
        get() = prefs.getBoolean("bg_notify_baro", true)
        set(value) = prefs.edit().putBoolean("bg_notify_baro", value).apply()

    var bgNotifyWishlist: Boolean
        get() = prefs.getBoolean("bg_notify_wishlist", true)
        set(value) = prefs.edit().putBoolean("bg_notify_wishlist", value).apply()

    // ---- Baro Owned Checklist ----

    var baroOwnedKeys: Set<String>
        get() = prefs.getStringSet("baro_owned_keys", emptySet())?.toSet() ?: emptySet()
        set(value) = prefs.edit().putStringSet("baro_owned_keys", value.toSet()).apply()

    fun toggleBaroOwned(key: String): Set<String> {
        val current = baroOwnedKeys.toMutableSet()
        if (!current.add(key)) current.remove(key)
        baroOwnedKeys = current
        return current
    }

    // ---- Favorite Arbitration Nodes ----

    var favoriteArbitrationNodes: Set<String>
        get() = prefs.getStringSet("favorite_arbitration_nodes", emptySet())?.toSet() ?: emptySet()
        set(value) = prefs.edit().putStringSet("favorite_arbitration_nodes", value.toSet()).apply()

    fun toggleFavoriteArbitration(node: String): Set<String> {
        val current = favoriteArbitrationNodes.toMutableSet()
        if (!current.add(node)) current.remove(node)
        favoriteArbitrationNodes = current
        return current
    }

    // ---- Remote Hot-Data Update Metadata ----

    var lastDataUpdateTime: String
        get() = prefs.getString("last_data_update_time", "").orEmpty()
        set(value) = prefs.edit().putString("last_data_update_time", value.trim()).apply()

    // ---- Weekly Vendor Claim Tracker (resets Monday 00:00 UTC) ----

    fun getClaimedWeeklyVendors(nowSec: Long = Instant.now().epochSecond): Set<String> {
        val currentWeek = WorldStateClient.currentWeeklyResetKey(nowSec)
        val savedWeek = prefs.getString("weekly_reset_key", "")
        if (savedWeek != currentWeek) {
            prefs.edit()
                .putString("weekly_reset_key", currentWeek)
                .putStringSet("weekly_claimed_keys", emptySet())
                .apply()
            return emptySet()
        }
        return prefs.getStringSet("weekly_claimed_keys", emptySet())?.toSet() ?: emptySet()
    }

    fun markWeeklyVendorClaimed(key: String, nowSec: Long = Instant.now().epochSecond): Set<String> {
        val current = getClaimedWeeklyVendors(nowSec).toMutableSet()
        current.add(key)
        prefs.edit()
            .putString("weekly_reset_key", WorldStateClient.currentWeeklyResetKey(nowSec))
            .putStringSet("weekly_claimed_keys", current)
            .apply()
        return current
    }

    fun unmarkWeeklyVendorClaimed(key: String, nowSec: Long = Instant.now().epochSecond): Set<String> {
        val current = getClaimedWeeklyVendors(nowSec).toMutableSet()
        current.remove(key)
        prefs.edit()
            .putString("weekly_reset_key", WorldStateClient.currentWeeklyResetKey(nowSec))
            .putStringSet("weekly_claimed_keys", current)
            .apply()
        return current
    }

    fun toggleWeeklyVendorClaim(key: String, nowSec: Long = Instant.now().epochSecond): Set<String> {
        val current = getClaimedWeeklyVendors(nowSec).toMutableSet()
        if (!current.add(key)) current.remove(key)
        prefs.edit()
            .putString("weekly_reset_key", WorldStateClient.currentWeeklyResetKey(nowSec))
            .putStringSet("weekly_claimed_keys", current)
            .apply()
        return current
    }

    fun resetAllWeeklyVendorClaims(nowSec: Long = Instant.now().epochSecond): Set<String> {
        prefs.edit()
            .putString("weekly_reset_key", WorldStateClient.currentWeeklyResetKey(nowSec))
            .putStringSet("weekly_claimed_keys", emptySet())
            .apply()
        return emptySet()
    }

    // ---- WorldState Collapsible Sections Persistence ----

    fun getCollapsedSections(): Set<String> {
        if (!prefs.contains("ws_collapsed_sections")) {
            // Default collapsed: fissure filter panel
            return setOf("sec_fissure_filters")
        }
        return prefs.getStringSet("ws_collapsed_sections", emptySet())?.toSet() ?: emptySet()
    }

    fun saveCollapsedSections(keys: Set<String>) {
        prefs.edit().putStringSet("ws_collapsed_sections", keys.toSet()).apply()
    }

    // ---- WorldState Task Completion Tracker (auto-expires at activity reset) ----

    fun getCompletedTasks(nowSec: Long = Instant.now().epochSecond): Set<String> {
        val raw = prefs.getString("ws_completed_tasks_json", "").orEmpty()
        if (raw.isBlank()) return emptySet()
        return try {
            val obj = JSONObject(raw)
            val valid = mutableMapOf<String, Long>()
            var pruned = false
            val it = obj.keys()
            while (it.hasNext()) {
                val k = it.next()
                val exp = obj.optLong(k, 0L)
                if (exp > nowSec) {
                    valid[k] = exp
                } else {
                    pruned = true
                }
            }
            if (pruned) saveCompletedTasksMap(valid)
            valid.keys.toSet()
        } catch (_: Exception) {
            emptySet()
        }
    }

    fun toggleCompletedTask(
        taskKey: String,
        expiryEpochSec: Long,
        nowSec: Long = Instant.now().epochSecond
    ): Set<String> {
        val map = loadCompletedTasksMap(nowSec).toMutableMap()
        if (map.containsKey(taskKey)) {
            map.remove(taskKey)
        } else {
            val safeExp = if (expiryEpochSec > nowSec) expiryEpochSec else nowSec + 7 * 86400L
            map[taskKey] = safeExp
        }
        saveCompletedTasksMap(map)
        return map.keys.toSet()
    }

    private fun loadCompletedTasksMap(nowSec: Long): Map<String, Long> {
        val raw = prefs.getString("ws_completed_tasks_json", "").orEmpty()
        if (raw.isBlank()) return emptyMap()
        return try {
            val obj = JSONObject(raw)
            val valid = mutableMapOf<String, Long>()
            val it = obj.keys()
            while (it.hasNext()) {
                val k = it.next()
                val exp = obj.optLong(k, 0L)
                if (exp > nowSec) valid[k] = exp
            }
            valid
        } catch (_: Exception) {
            emptyMap()
        }
    }

    private fun saveCompletedTasksMap(map: Map<String, Long>) {
        val obj = JSONObject()
        for ((k, v) in map) obj.put(k, v)
        prefs.edit().putString("ws_completed_tasks_json", obj.toString()).apply()
    }

    // ---- Saved Default Normalized OCR ROI (per mode + orientation) ----

    private fun roiPrefKey(mode: OcrScanMode, isLandscape: Boolean): String {
        val orient = if (isLandscape) "land" else "port"
        return "ocr_default_roi_${mode.name}_$orient"
    }

    fun getSavedRoi(mode: OcrScanMode, isLandscape: Boolean): RectF? {
        val raw = prefs.getString(roiPrefKey(mode, isLandscape), null)?.trim().orEmpty()
        if (raw.isEmpty()) return null
        val parts = raw.split(",")
        if (parts.size != 4) return null
        val l = parts[0].toFloatOrNull() ?: return null
        val t = parts[1].toFloatOrNull() ?: return null
        val r = parts[2].toFloatOrNull() ?: return null
        val b = parts[3].toFloatOrNull() ?: return null
        if (l < 0f || t < 0f || r > 1f || b > 1f || (r - l) < 0.03f || (b - t) < 0.03f) return null
        return RectF(l, t, r, b)
    }

    fun saveRoi(mode: OcrScanMode, isLandscape: Boolean, normalized: RectF) {
        val l = normalized.left.coerceIn(0f, 0.97f)
        val t = normalized.top.coerceIn(0f, 0.97f)
        val r = normalized.right.coerceIn(l + 0.03f, 1f)
        val b = normalized.bottom.coerceIn(t + 0.03f, 1f)
        prefs.edit().putString(roiPrefKey(mode, isLandscape), "$l,$t,$r,$b").apply()
    }

    fun clearRoi(mode: OcrScanMode, isLandscape: Boolean) {
        prefs.edit().remove(roiPrefKey(mode, isLandscape)).apply()
    }
}
