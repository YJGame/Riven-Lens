package com.yjgame.rivenlens.core

import com.yjgame.rivenlens.data.ArbitrationNodeMeta
import com.yjgame.rivenlens.data.AssetDataStore
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.time.Instant
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter

data class ArbitrationSlot(
    val startEpochSec: Long,
    val endEpochSec: Long,
    val nodeCode: String,
    val meta: ArbitrationNodeMeta
)

data class ArbitrationScheduleResult(
    val slots: List<ArbitrationSlot>,
    val clockOffsetSec: Long,
    val fetchedAtEpochSec: Long
)

/**
 * Arbitration schedule client (`https://browse.wf/arbys.txt`) with HTTP Date
 * server clock alignment and 88-node S/A/B/C/D rating dictionary.
 */
class ArbitrationClient(private val store: AssetDataStore) {

    companion object {
        const val SCHEDULE_URL = "https://browse.wf/arbys.txt"
        const val SLOT_DURATION_SEC = 3600L
    }

    suspend fun fetchUpcoming(hoursAhead: Int = 24): ArbitrationScheduleResult = withContext(Dispatchers.IO) {
        val localNow = Instant.now().epochSecond
        WmRateLimiter.executePlainGet(SCHEDULE_URL).use { resp ->
            if (!resp.isSuccessful) {
                throw IllegalStateException("HTTP ${resp.code} from browse.wf/arbys.txt")
            }
            val dateHeader = resp.header("Date")
            val serverEpoch = parseHttpDate(dateHeader) ?: localNow
            val offset = serverEpoch - localNow
            val body = resp.body?.string().orEmpty()
            val slots = parseScheduleText(body, serverEpoch, hoursAhead)
            ArbitrationScheduleResult(
                slots = slots,
                clockOffsetSec = offset,
                fetchedAtEpochSec = localNow
            )
        }
    }

    fun parseScheduleText(
        rawText: String,
        referenceEpochSec: Long,
        hoursAhead: Int = 24
    ): List<ArbitrationSlot> {
        val entries = mutableListOf<Pair<Long, String>>()
        for (line in rawText.lineSequence()) {
            val parts = line.trim().split(',')
            if (parts.size < 2) continue
            val ts = parts[0].toLongOrNull() ?: continue
            val code = parts[1].trim()
            if (code.isNotEmpty()) entries.add(Pair(ts, code))
        }
        if (entries.isEmpty()) return emptyList()
        entries.sortBy { it.first }

        // Binary search for current active slot (largest ts <= referenceEpochSec)
        var lo = 0
        var hi = entries.size - 1
        var activeIdx = 0
        while (lo <= hi) {
            val mid = (lo + hi) ushr 1
            if (entries[mid].first <= referenceEpochSec) {
                activeIdx = mid
                lo = mid + 1
            } else {
                hi = mid - 1
            }
        }

        val endIdx = minOf(entries.size, activeIdx + hoursAhead)
        val result = ArrayList<ArbitrationSlot>(endIdx - activeIdx)
        for (i in activeIdx until endIdx) {
            val (ts, code) = entries[i]
            val nextTs = if (i + 1 < entries.size) entries[i + 1].first else ts + SLOT_DURATION_SEC
            val meta = store.arbitrationNodes[code] ?: ArbitrationNodeMeta(
                nodeCode = code,
                nodeEn = code,
                nodeZh = code,
                planetEn = "Star Chart",
                planetZh = "星图",
                missionType = "Unknown",
                faction = "Unknown",
                tier = "B",
                isDarkSector = false,
                reasonZh = "新节点默认评级",
                reasonEn = "Default rating for new node"
            )
            result.add(ArbitrationSlot(ts, nextTs, code, meta))
        }
        return result
    }

    private fun parseHttpDate(dateHeader: String?): Long? {
        if (dateHeader.isNullOrBlank()) return null
        return try {
            ZonedDateTime.parse(dateHeader, DateTimeFormatter.RFC_1123_DATE_TIME).toEpochSecond()
        } catch (_: Exception) {
            null
        }
    }
}
