package com.yjgame.rivenlens.data

import android.content.Context
import android.graphics.RectF
import com.yjgame.rivenlens.core.WorldStateClient
import org.json.JSONObject
import java.time.Instant

enum class OcrScanMode(val labelZh: String, val descZh: String) {
    RIVEN("紫卡估值", "识别紫卡武器、等级与词条，自动评分并支持一键配装"),
    RELIC("开核桃比价", "识别 4 选 1 虚空遗物奖励，高亮最优白金/杜卡德"),
    INVENTORY_SNIP("仓库框选查价", "框选仓库或杜卡德亭任意区域，批量识别 Prime 部件价格")
}

class PrefsStore(context: Context) {
    private val prefs = context.getSharedPreferences("riven_lens_prefs", Context.MODE_PRIVATE)

    var wmUsername: String
        get() = prefs.getString("wm_username", "").orEmpty()
        set(value) = prefs.edit().putString("wm_username", value.trim()).apply()

    var ocrMode: OcrScanMode
        get() {
            val name = prefs.getString("ocr_mode", OcrScanMode.RIVEN.name)
            return OcrScanMode.entries.firstOrNull { it.name == name } ?: OcrScanMode.RIVEN
        }
        set(value) = prefs.edit().putString("ocr_mode", value.name).apply()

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
