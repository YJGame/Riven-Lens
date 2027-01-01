package com.yjgame.rivenlens.data

import android.content.Context
import com.yjgame.rivenlens.core.WmRateLimiter
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter

data class DataUpdateResult(
    val updated: Int,
    val failed: List<String>,
    val timestamp: String
)

data class RemoteDataTarget(
    val repoPath: String,
    val localFilename: String
)

/**
 * Downloads static JSON catalogs from jsDelivr CDN (with GitHub Raw fallback),
 * validates JSON structure before atomic temp-file replacement into
 * `filesDir/hot_data/data/<filename>`, reloads [AssetDataStore], and updates [PrefsStore].
 */
class RemoteDataUpdater(
    context: Context,
    private val assetDataStore: AssetDataStore = AssetDataStore.getInstance(context),
    private val prefs: PrefsStore = PrefsStore(context)
) {
    private val appContext = context.applicationContext

    companion object {
        private const val JSDELIVR_PREFIX = "https://cdn.jsdelivr.net/gh/YJGame/Riven-Lens@main/"
        private const val GITHUB_RAW_PREFIX = "https://raw.githubusercontent.com/YJGame/Riven-Lens/main/"
        private val TIMESTAMP_FMT: DateTimeFormatter = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm")

        val DEFAULT_TARGETS: List<RemoteDataTarget> = listOf(
            RemoteDataTarget("data/baro_catalog.json", "baro_catalog.json"),
            RemoteDataTarget("data/build_rules.json", "build_rules.json"),
            RemoteDataTarget("data/incarnon_evolutions.json", "incarnon_evolutions.json"),
            RemoteDataTarget("data/mod_stats.json", "mod_stats.json"),
            RemoteDataTarget("data/arcanes_catalog.json", "arcanes_catalog.json"),
            RemoteDataTarget("data/resources_wiki.json", "resources_wiki.json"),
            RemoteDataTarget("data/relic_overrides.json", "relic_overrides.json"),
            RemoteDataTarget("data/archimedea_dict.json", "archimedea_dict.json"),
            RemoteDataTarget("data/optimizer_catalog.json", "optimizer_catalog.json"),
            RemoteDataTarget("data/prime_prices.json", "prime_prices.json"),
            RemoteDataTarget("data/recommended_tiers.json", "recommended_tiers.json"),
            RemoteDataTarget("data/weapons_riven.json", "weapons_riven.json"),
            RemoteDataTarget("data/wm_items_dict.json", "wm_items_dict.json")
        )
    }

    suspend fun updateAll(
        targets: List<RemoteDataTarget> = DEFAULT_TARGETS,
        onProgress: ((done: Int, total: Int, currentFile: String) -> Unit)? = null
    ): DataUpdateResult = withContext(Dispatchers.IO) {
        val hotDir = File(appContext.filesDir, "hot_data/data")
        if (!hotDir.exists()) {
            hotDir.mkdirs()
        }

        var updatedCount = 0
        val failed = mutableListOf<String>()
        val total = targets.size

        targets.forEachIndexed { idx, target ->
            onProgress?.invoke(idx, total, target.localFilename)
            val payload = fetchWithFallback(target.repoPath)
            if (payload != null && isValidJson(payload)) {
                val written = writeAtomically(hotDir, target.localFilename, payload)
                if (written) {
                    updatedCount++
                } else {
                    failed.add(target.localFilename)
                }
            } else {
                failed.add(target.localFilename)
            }
        }
        onProgress?.invoke(total, total, "")

        if (updatedCount > 0) {
            runCatching { assetDataStore.reloadAll() }
        }

        val timestamp = LocalDateTime.now().format(TIMESTAMP_FMT)
        if (updatedCount > 0) {
            prefs.lastDataUpdateTime = timestamp
        }

        DataUpdateResult(
            updated = updatedCount,
            failed = failed,
            timestamp = timestamp
        )
    }

    private fun fetchWithFallback(repoPath: String): String? {
        val cleanPath = repoPath.trimStart('/')
        val urls = listOf(
            JSDELIVR_PREFIX + cleanPath,
            GITHUB_RAW_PREFIX + cleanPath
        )
        for (url in urls) {
            try {
                WmRateLimiter.executePlainGet(url).use { resp ->
                    if (resp.isSuccessful) {
                        val body = resp.body?.string()
                        if (!body.isNullOrBlank()) {
                            return body
                        }
                    }
                }
            } catch (_: Exception) {
                // Fall through to next mirror
            }
        }
        return null
    }

    private fun isValidJson(raw: String): Boolean {
        val trimmed = raw.trim()
        if (trimmed.isEmpty()) return false
        return try {
            when (trimmed.first()) {
                '{' -> {
                    JSONObject(trimmed)
                    true
                }
                '[' -> {
                    JSONArray(trimmed)
                    true
                }
                else -> false
            }
        } catch (_: Exception) {
            false
        }
    }

    private fun writeAtomically(dir: File, filename: String, content: String): Boolean {
        val tmpFile = File(dir, "$filename.tmp")
        val targetFile = File(dir, filename)
        return try {
            tmpFile.writeText(content, Charsets.UTF_8)
            if (targetFile.exists() && !tmpFile.renameTo(targetFile)) {
                targetFile.delete()
                if (!tmpFile.renameTo(targetFile)) {
                    tmpFile.copyTo(targetFile, overwrite = true)
                    tmpFile.delete()
                }
            } else if (!targetFile.exists()) {
                if (!tmpFile.renameTo(targetFile)) {
                    tmpFile.copyTo(targetFile, overwrite = true)
                    tmpFile.delete()
                }
            }
            targetFile.isFile && targetFile.length() > 0L
        } catch (_: Exception) {
            runCatching { tmpFile.delete() }
            false
        }
    }
}
