package com.yjgame.rivenlens.core

import com.yjgame.rivenlens.data.ArchimedeaEntry
import com.yjgame.rivenlens.data.AssetDataStore
import com.yjgame.rivenlens.data.WorldStateZhDict
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneOffset
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.math.floor
import kotlin.math.max

data class CycleStatus(
    val id: String,
    val titleZh: String,
    val stateZh: String,
    val isHighlight: Boolean,
    val expiryEpochSec: Long,
    val totalDurationSec: Long,
    val iconAsset: String? = null
) {
    fun remainingSec(nowEpochSec: Long): Long = max(0L, expiryEpochSec - nowEpochSec)
    fun progress(nowEpochSec: Long): Float {
        if (totalDurationSec <= 0L) return 0f
        val rem = remainingSec(nowEpochSec).toFloat()
        return (1f - rem / totalDurationSec.toFloat()).coerceIn(0f, 1f)
    }
}

data class FissureEntry(
    val id: String,
    val node: String,
    val missionType: String,
    val tier: String,
    val tierNum: Int,
    val enemy: String,
    val isSteelPath: Boolean,
    val isStorm: Boolean,
    val expiryEpochSec: Long
)

data class SortieStage(
    val missionType: String,
    val modifier: String,
    val node: String
)

data class SortieInfo(
    val boss: String,
    val faction: String,
    val expiryEpochSec: Long,
    val stages: List<SortieStage>
)

data class CircuitEntry(
    val nameZh: String,
    val rankScore: Int
)

data class CircuitInfo(
    val normalFrames: List<CircuitEntry>,
    val steelPathIncarnons: List<CircuitEntry>
)

data class ArchimedeaModItem(
    val nameZh: String,
    val descZh: String,
    val isHard: Boolean = false
)

data class ArchimedeaStage(
    val missionTypeZh: String,
    val deviation: ArchimedeaModItem?,
    val risks: List<ArchimedeaModItem>
)

data class ArchimedeaInfo(
    val kind: String,
    val titleZh: String,
    val expiryEpochSec: Long,
    val stages: List<ArchimedeaStage>,
    val personalModifiers: List<ArchimedeaModItem>
)

data class CalendarEventEntry(
    val eventType: String, // "To Do", "Big Prize!", "Override"
    val titleZh: String,
    val descZh: String,
    val iconAsset: String? = null
)

data class CalendarDayEntry(
    val dateStr: String,
    val events: List<CalendarEventEntry>
)

data class CalendarInfo(
    val seasonZh: String,
    val yearIteration: Int,
    val days: List<CalendarDayEntry>
)

data class TimedEventEntry(
    val id: String,
    val titleZh: String,
    val tooltipZh: String,
    val nodeZh: String,
    val rewardsZh: String,
    val expiryEpochSec: Long,
    val iconAsset: String? = null
)

data class AlertEntry(
    val id: String,
    val titleZh: String,
    val missionTypeZh: String,
    val nodeZh: String,
    val factionZh: String,
    val rewardZh: String,
    val expiryEpochSec: Long,
    val iconAsset: String? = null
)

data class InvasionEntry(
    val id: String,
    val nodeZh: String,
    val descZh: String,
    val attackerFactionZh: String,
    val attackerRewardZh: String,
    val defenderFactionZh: String,
    val defenderRewardZh: String,
    val completionPct: Double,
    val attackerIcon: String? = null,
    val defenderIcon: String? = null
)

data class KuvaMissionEntry(
    val id: String,
    val nodeZh: String,
    val missionTypeZh: String,
    val factionZh: String,
    val isFlood: Boolean,
    val expiryEpochSec: Long
)

data class VoidTraderInfo(
    val active: Boolean,
    val location: String,
    val startEpochSec: Long,
    val endEpochSec: Long,
    val inventoryCount: Int
)

data class SteelPathRewardInfo(
    val rewardNameEn: String,
    val rewardNameZh: String,
    val cost: Int
)

data class ValenceWeaponOffer(
    val weaponEn: String,
    val weaponZh: String,
    val elementEn: String = "",
    val elementZh: String = "",
    val elementBgHex: Long = 0xFF475569L,
    val elementFgHex: Long = 0xFFFFFFFFL,
    val bonusPct: Double? = null
)

data class ValenceShopRotation(
    val shopKey: String, // "coda" | "tenet"
    val vendorZh: String,
    val batchLabelZh: String = "",
    val expiryEpochSec: Long,
    val weapons: List<ValenceWeaponOffer>,
    val hasLivePct: Boolean
)

data class WikiWeeklyExtras(
    val codaRows: List<Triple<String, String, Double?>> = emptyList(),
    val tenetRows: List<Triple<String, String, Double?>> = emptyList(),
    val acrithisItems: List<String> = emptyList(),
    val bird3ShardKey: String = ""
)

data class WeeklyVendorItem(
    val key: String,
    val vendorKey: String,
    val vendorZh: String,
    val locationZh: String,
    val itemZh: String,
    val costZh: String,
    val limitZh: String,
    val iconAsset: String
)

data class WorldStateSnapshot(
    val fetchedAtEpochSec: Long,
    val cycles: List<CycleStatus>,
    val fissures: List<FissureEntry>,
    val sortie: SortieInfo?,
    val archonHunt: SortieInfo?,
    val circuit: CircuitInfo?,
    val archimedeas: List<ArchimedeaInfo>,
    val calendar: CalendarInfo?,
    val events: List<TimedEventEntry>,
    val alerts: List<AlertEntry>,
    val invasions: List<InvasionEntry>,
    val kuvaMissions: List<KuvaMissionEntry>,
    val voidTrader: VoidTraderInfo?,
    val steelPathReward: SteelPathRewardInfo? = null,
    val acrithisItems: List<String> = emptyList(),
    val bird3ShardKey: String = "",
    val codaRotation: ValenceShopRotation? = null,
    val tenetRotation: ValenceShopRotation? = null,
    val sourceName: String
)

/**
 * Warframe WorldState client with full Chinese localization from desktop dictionaries
 * (worldstate_zh.json + archimedea_dict.json), official item icon mapping,
 * 1:1 PC weekly vendor checklist (src/weekly_vendors.py), and live Wiki Coda/Tenet/Acrithis/Bird3 sync.
 */
object WorldStateClient {
    private const val WFSTAT_PC_URL = "https://api.warframestat.us/pc"
    private const val WIKI_WEEKLY_EXTRAS_URL =
        "https://wiki.warframe.com/api.php?action=query&titles=Coda_Weapons%7CTenet_Weapons%7CAcrithis/Current_Offerings%7CBird_3&prop=revisions&rvprop=content&rvslots=main&format=json"

    // Deterministic official rotation epochs (UTC seconds) matching src/weekly_vendors.py
    private const val WEEKLY_RESET_EPOCH_SEC = 1450656000L // 2015-12-21T00:00:00Z (Monday)
    private const val BIRD3_SHARD_EPOCH_SEC = 1662940800L  // 2022-09-12T00:00:00Z (3-week loop)
    private const val CODA_BATCH_EPOCH_SEC = 1742256000L   // 2025-03-18T00:00:00Z (4d/batch)
    private const val TENET_GLAST_EPOCH_SEC = 1449100800L  // 2015-12-03T00:00:00Z (4d loop)

    private val BIRD3_SHARD_CYCLE = listOf("azure", "amber", "crimson")
    private val BIRD3_SHARD_LABELS = mapOf(
        "crimson" to Pair("赤红执刑官源力石", "shard_crimson.png"),
        "azure" to Pair("蔚蓝执刑官源力石", "shard_azure.png"),
        "amber" to Pair("琥珀执刑官源力石", "shard_amber.png")
    )

    private val CODA_BATCH_A = listOf(
        "Coda Hema", "Coda Sporothrix", "Coda Catabolyst", "Coda Pox",
        "Dual Coda Torxica", "Coda Mire", "Coda Motovore"
    )
    private val CODA_BATCH_B = listOf(
        "Coda Bassocyst", "Coda Bubonico", "Coda Synapse", "Coda Tysis",
        "Coda Caustacyst", "Coda Hirudo", "Coda Pathocyst"
    )
    private val TENET_GLAST_WEAPONS = listOf(
        "Tenet Ferrox", "Tenet Grigori", "Tenet Livia", "Tenet Exec", "Tenet Agendus"
    )

    private val VALENCE_WEAPON_ZH = mapOf(
        "coda hema" to "终幕·血肢",
        "coda sporothrix" to "终幕·孢丝感染枪",
        "coda catabolyst" to "终幕·异化者",
        "coda pox" to "终幕·脓痘",
        "dual coda torxica" to "终幕·孢蚀双枪",
        "coda mire" to "终幕·米尔",
        "coda motovore" to "终幕·噬轮",
        "coda bassocyst" to "终幕·低音爆囊",
        "coda bubonico" to "终幕·横痃重炮",
        "coda synapse" to "终幕·突触生化枪",
        "coda tysis" to "终幕·啐沫者",
        "coda caustacyst" to "终幕·灼蚀变体镰",
        "coda hirudo" to "终幕·蚂蟥",
        "coda pathocyst" to "终幕·病囊飞刃",
        "tenet ferrox" to "信条·铁晶磁轨炮",
        "tenet grigori" to "信条·格里高利",
        "tenet livia" to "信条·莉薇娅",
        "tenet exec" to "信条·枢密",
        "tenet agendus" to "信条·集议"
    )

    private val ELEMENT_META = mapOf(
        "impact" to Triple("冲击", 0xFF64748BL, 0xFFFFFFFFL),
        "heat" to Triple("火焰", 0xFFEA580CL, 0xFFFFFFFFL),
        "cold" to Triple("冰冻", 0xFF0284C7L, 0xFFFFFFFFL),
        "electricity" to Triple("电击", 0xFF7C3AEDL, 0xFFFFFFFFL),
        "electric" to Triple("电击", 0xFF7C3AEDL, 0xFFFFFFFFL),
        "toxin" to Triple("毒素", 0xFF16A34AL, 0xFFFFFFFFL),
        "magnetic" to Triple("磁力", 0xFF2563EBL, 0xFFFFFFFFL),
        "radiation" to Triple("辐射", 0xFFCA8A04L, 0xFF0B0F19L)
    )

    private val ACRITHIS_OFFERING_META = mapOf(
        "orokin reactor" to Pair("奥罗金反应堆蓝图", 20),
        "orokin catalyst" to Pair("奥罗金催化剂蓝图", 20),
        "exilus warframe adapter" to Pair("战甲特殊功能槽连接器", 20),
        "exilus weapon adapter" to Pair("武器特殊功能槽连接器", 20),
        "primary arcane adapter" to Pair("主要武器赋能槽连接器", 25),
        "secondary arcane adapter" to Pair("次要武器赋能槽连接器", 25),
        "forma" to Pair("福马蓝图", 10),
        "melee riven mod" to Pair("近战裂罅 Mod", 15),
        "pistol riven mod" to Pair("手枪裂罅 Mod", 15),
        "rifle riven mod" to Pair("步枪裂罅 Mod", 15),
        "kitgun riven mod" to Pair("组合枪裂罅 Mod", 15),
        "zaw riven mod" to Pair("Zaw 裂罅 Mod", 15),
        "shotgun riven mod" to Pair("霰弹枪裂罅 Mod", 15),
        "companion weapon riven mod" to Pair("同伴武器裂罅 Mod", 20),
        "10,000 kuva" to Pair("10,000 赤毒", 10)
    )

    val weeklyVendorChecklist: List<WeeklyVendorItem>
        get() = buildWeeklyVendorItems()

    fun computeBird3ShardKey(nowSec: Long = Instant.now().epochSecond, wikiShardKey: String = ""): String {
        val wk = wikiShardKey.trim().lowercase()
        if (wk in BIRD3_SHARD_LABELS) return wk
        val weekIdx = floor((nowSec - BIRD3_SHARD_EPOCH_SEC).toDouble() / 604800.0).toLong()
        val mod = (((weekIdx % 3L) + 3L) % 3L).toInt()
        return BIRD3_SHARD_CYCLE[mod]
    }

    fun buildWeeklyVendorItems(
        teshinRewardZh: String = "",
        teshinCost: Int = 0,
        acrithisItems: List<String> = emptyList(),
        bird3ShardKey: String = "",
        nowSec: Long = Instant.now().epochSecond
    ): List<WeeklyVendorItem> {
        val tZh = teshinRewardZh.ifBlank { "本周钢铁之路精选奖励" }
        val tCost = if (teshinCost > 0) "$teshinCost 钢铁精华" else "钢铁精华"
        val b3Key = computeBird3ShardKey(nowSec, bird3ShardKey)
        val (b3Zh, b3Icon) = BIRD3_SHARD_LABELS[b3Key] ?: Pair("执刑官源力石", "shard_crimson.png")

        val items = mutableListOf(
            // 1. 钢铁守望 · 帕拉迪诺 (5)
            WeeklyVendorItem("ironwake_riven", "ironwake", "钢铁守望 · 帕拉迪诺", "地球 · 钢铁守望", "未开裂罅 Mod ×2", "10 裂罅碎片/张", "限 2 次/周", "riven.png"),
            WeeklyVendorItem("ironwake_cipher", "ironwake", "钢铁守望 · 帕拉迪诺", "地球 · 钢铁守望", "裂罅破解器", "20 裂罅碎片", "限 1 次/周", "riven_cipher.png"),
            WeeklyVendorItem("ironwake_kuva", "ironwake", "钢铁守望 · 帕拉迪诺", "地球 · 钢铁守望", "35,000 赤毒", "10 裂罅碎片", "限 1 次/周", "kuva.png"),
            WeeklyVendorItem("ironwake_credits", "ironwake", "钢铁守望 · 帕拉迪诺", "地球 · 钢铁守望", "150,000 星币", "5 裂罅碎片", "限 1 次/周", "credits.png"),
            WeeklyVendorItem("ironwake_endo", "ironwake", "钢铁守望 · 帕拉迪诺", "地球 · 钢铁守望", "6,000 内融核心", "5 裂罅碎片", "限 1 次/周", "endo.png")
        )

        // 2. 言录使 (Acrithis) — 仅在 Wiki 已更新本周货单时展示实时轮换项 + 蜘蛛壳赤毒
        val liveAc = acrithisItems.map { it.trim() }.filter { it.isNotEmpty() }
        if (liveAc.isNotEmpty()) {
            liveAc.forEachIndexed { idx, rawName ->
                val meta = ACRITHIS_OFFERING_META[rawName.lowercase()]
                val zhName = meta?.first ?: rawName
                val clamps = meta?.second ?: 20
                items.add(
                    WeeklyVendorItem(
                        key = "acrithis_rot_${idx + 1}",
                        vendorKey = "acrithis",
                        vendorZh = "言录使",
                        locationZh = "双衍王境 / 居住舱",
                        itemZh = zhName,
                        costZh = "$clamps 苦栓",
                        limitZh = "限 1 次/周",
                        iconAsset = resolveItemIconAsset("$zhName $rawName") ?: "catalyst.png"
                    )
                )
            }
            items.add(
                WeeklyVendorItem(
                    key = "acrithis_kuva_husk",
                    vendorKey = "acrithis",
                    vendorZh = "言录使",
                    locationZh = "双衍王境 / 居住舱",
                    itemZh = "14,000 赤毒 ×3（共 42,000 赤毒）",
                    costZh = "25 蜘蛛壳/次",
                    limitZh = "限 3 次/周",
                    iconAsset = "kuva.png"
                )
            )
        }

        // 3~10. 其余 8 位固定周常兑换 NPC (10 项)
        items.addAll(
            listOf(
                WeeklyVendorItem("yonta_kuva", "yonta", "扬塔", "扎里曼 · 羽化之穹", "35,000 赤毒", "5 虚空羽翎·羽冠", "限 1 次/周", "kuva.png"),
                WeeklyVendorItem("bird3_shard", "bird3", "鸟三", "火卫二 · 解剖圣所", b3Zh, "30,000 科维兽声望", "限 1 次/周", b3Icon),
                WeeklyVendorItem("melica_kuva", "melica", "中枢梅利卡", "尤万峰 / 扎里曼", "10,500 赤毒 ×4（共 42,000 赤毒）", "150 熵能赤毒/次", "限 4 次/周", "kuva.png"),
                WeeklyVendorItem("teshin_featured", "teshin", "泰辛 · 钢铁之路", "任意中继站", tZh, tCost, "限 1 次/周", resolveItemIconAsset(tZh) ?: "forma_umbra.png"),
                WeeklyVendorItem("teshin_cipher", "teshin", "泰辛 · 钢铁之路", "任意中继站", "裂罅破解器", "20 钢铁精华", "限 1 次/周", "riven_cipher.png"),
                WeeklyVendorItem("teshin_kuva", "teshin", "泰辛 · 钢铁之路", "任意中继站", "10,000 赤毒 ×25（共 250,000 赤毒）", "15 钢铁精华/次", "限 25 次/周", "kuva.png"),
                WeeklyVendorItem("flare_kuva", "flare", "弗莱尔", "1999 · 霍瓦尼亚中央商场", "14,000 赤毒 ×3（共 42,000 赤毒）", "100 跳动心弦/次", "限 3 次/周", "kuva.png"),
                WeeklyVendorItem("nightcap_kuva", "nightcap", "夜帽", "金星 · 福尔图纳", "14,000 赤毒 ×3（共 42,000 赤毒）", "75 铁离石/次", "限 3 次/周", "kuva.png"),
                WeeklyVendorItem("zorba_kuva", "zorba", "见习生佐巴", "中继站", "6,000 赤毒 ×7（共 42,000 赤毒）", "500 墨痕/次", "限 7 次/周", "kuva.png"),
                WeeklyVendorItem("hunhow_kuva", "hunhow", "浑郝", "庞蒂斯塔", "17,000 赤毒 ×3（共 51,000 赤毒）", "35 猩红天赋 + 35 翠绿天赋/次", "限 3 次/周", "kuva.png")
            )
        )
        return items
    }

    suspend fun fetchWorldState(store: AssetDataStore? = null): WorldStateSnapshot = withContext(Dispatchers.IO) {
        val nowSec = Instant.now().epochSecond
        val zh = store?.worldStateZh ?: WorldStateZhDict()
        val archDict = store?.archimedeaDict ?: emptyMap()
        val wikiExtras = fetchWikiWeeklyExtrasSafe(nowSec)
        val (codaRot, tenetRot) = buildCodaAndTenetRotations(wikiExtras, nowSec)
        try {
            WmRateLimiter.executePlainGet(WFSTAT_PC_URL).use { resp ->
                if (resp.isSuccessful) {
                    val body = resp.body?.string().orEmpty()
                    if (body.isNotEmpty()) {
                        return@withContext parseWarframeStatJson(body, nowSec, zh, archDict).copy(
                            acrithisItems = wikiExtras.acrithisItems,
                            bird3ShardKey = wikiExtras.bird3ShardKey,
                            codaRotation = codaRot,
                            tenetRotation = tenetRot
                        )
                    }
                }
            }
        } catch (_: Exception) {
            // Fallback to deterministic local cycles
        }
        WorldStateSnapshot(
            fetchedAtEpochSec = nowSec,
            cycles = computeDeterministicCycles(nowSec),
            fissures = emptyList(),
            sortie = null,
            archonHunt = null,
            circuit = null,
            archimedeas = emptyList(),
            calendar = null,
            events = emptyList(),
            alerts = emptyList(),
            invasions = emptyList(),
            kuvaMissions = emptyList(),
            voidTrader = null,
            steelPathReward = null,
            acrithisItems = wikiExtras.acrithisItems,
            bird3ShardKey = wikiExtras.bird3ShardKey,
            codaRotation = codaRot,
            tenetRotation = tenetRot,
            sourceName = "本地推算（离线兜底）"
        )
    }

    private fun fetchWikiWeeklyExtrasSafe(nowSec: Long): WikiWeeklyExtras {
        return try {
            WmRateLimiter.executePlainGet(WIKI_WEEKLY_EXTRAS_URL).use { resp ->
                if (resp.isSuccessful) {
                    val body = resp.body?.string().orEmpty()
                    if (body.isNotEmpty()) parseWikiWeeklyExtrasJson(body, nowSec) else WikiWeeklyExtras()
                } else {
                    WikiWeeklyExtras()
                }
            }
        } catch (_: Exception) {
            WikiWeeklyExtras()
        }
    }

    fun parseWikiWeeklyExtrasJson(rawJson: String, nowSec: Long = Instant.now().epochSecond): WikiWeeklyExtras {
        return try {
            val pages = JSONObject(rawJson).optJSONObject("query")?.optJSONObject("pages") ?: return WikiWeeklyExtras()
            var coda = emptyList<Triple<String, String, Double?>>()
            var tenet = emptyList<Triple<String, String, Double?>>()
            var acrithis = emptyList<String>()
            var bird3 = ""
            val keys = pages.keys()
            while (keys.hasNext()) {
                val p = pages.optJSONObject(keys.next()) ?: continue
                val title = p.optString("title", "")
                val revs = p.optJSONArray("revisions") ?: continue
                val content = revs.optJSONObject(0)
                    ?.optJSONObject("slots")
                    ?.optJSONObject("main")
                    ?.optString("*", "")
                    .orEmpty()
                when {
                    title.contains("Coda", ignoreCase = true) -> coda = parseWikiValenceRows(content)
                    title.contains("Tenet", ignoreCase = true) -> tenet = parseWikiValenceRows(content)
                    title.contains("Acrithis", ignoreCase = true) -> acrithis = parseWikiAcrithisOfferings(content, nowSec)
                    title.contains("Bird 3", ignoreCase = true) || title.contains("Bird_3", ignoreCase = true) ->
                        bird3 = parseWikiBird3Shard(content, nowSec)
                }
            }
            WikiWeeklyExtras(coda, tenet, acrithis, bird3)
        } catch (_: Exception) {
            WikiWeeklyExtras()
        }
    }

    private val WIKI_VALENCE_ROW_RE = Regex(
        """<tr>\s*<td>\s*(?:\{\{Weapon\|([^}|]+)(?:\|[^}]*)?\}\}|([^<]+?))\s*</td>\s*<td>\s*\{\{D\|([^}|]+)(?:\|[^}]*)?\}\}\s*</td>\s*<td>\s*\{\{ValenceBonusPercentageColor\|([0-9]+(?:\.[0-9]+)?)\}\}\s*</td>\s*</tr>""",
        RegexOption.IGNORE_CASE
    )

    fun parseWikiValenceRows(wikitext: String): List<Triple<String, String, Double?>> {
        if (wikitext.isBlank()) return emptyList()
        return WIKI_VALENCE_ROW_RE.findAll(wikitext).mapNotNull { m ->
            val weapon = (m.groupValues[1].ifBlank { m.groupValues[2] }).trim()
            val elem = m.groupValues[3].trim()
            val pct = m.groupValues[4].toDoubleOrNull()
            if (weapon.isNotEmpty()) Triple(weapon, elem, pct) else null
        }.toList()
    }

    fun parseWikiAcrithisOfferings(wikitext: String, nowSec: Long = Instant.now().epochSecond): List<String> {
        if (wikitext.isBlank()) return emptyList()
        val mObs = Regex("""\{\{\s*#vardefine\s*:\s*AcrithisObserved\s*\|\s*([^}]+?)\s*\}\}""", RegexOption.IGNORE_CASE)
            .find(wikitext) ?: return emptyList()
        val obsRaw = mObs.groupValues[1].trim()
        val formats = listOf("MMMM d, yyyy", "MMM d, yyyy", "yyyy-MM-dd", "MM/dd/yyyy")
        var obsEpoch: Long? = null
        for (fmt in formats) {
            obsEpoch = runCatching {
                LocalDate.parse(obsRaw, DateTimeFormatter.ofPattern(fmt, Locale.US))
                    .atStartOfDay(ZoneOffset.UTC).toEpochSecond()
            }.getOrNull()
            if (obsEpoch != null) break
        }
        if (obsEpoch == null) return emptyList()
        if (currentWeeklyResetKey(obsEpoch) != currentWeeklyResetKey(nowSec)) return emptyList()

        val items = mutableListOf<String>()
        for (idx in 1..7) {
            val m = Regex("""\{\{\s*#vardefine\s*:\s*AcrithisItem$idx\s*\|\s*([^}]+?)\s*\}\}""", RegexOption.IGNORE_CASE)
                .find(wikitext)
            val v = m?.groupValues?.getOrNull(1)?.trim().orEmpty()
            if (v.isNotEmpty()) items.add(v)
        }
        return items
    }

    fun parseWikiBird3Shard(wikitext: String, nowSec: Long = Instant.now().epochSecond): String {
        if (wikitext.isBlank()) return ""
        var epochSec = BIRD3_SHARD_EPOCH_SEC
        val mEp = Regex("""RotatingRewardsIndex[^\n]*?(\d{4})-(\d{1,2})-(\d{1,2})""").find(wikitext)
        if (mEp != null) {
            runCatching {
                epochSec = LocalDate.of(
                    mEp.groupValues[1].toInt(),
                    mEp.groupValues[2].toInt(),
                    mEp.groupValues[3].toInt()
                ).atStartOfDay(ZoneOffset.UTC).toEpochSecond()
            }
        }
        val idxMap = mutableMapOf<Int, String>()
        val mRe = Regex("""(Azure|Amber|Crimson)\s*Archon\s*Shard[^\n]*?RotatingRewardsIndex[^\n]*?\|\s*(\d)\s*\|""", RegexOption.IGNORE_CASE)
        for (m in mRe.findAll(wikitext)) {
            m.groupValues[2].toIntOrNull()?.let { idx -> idxMap[idx] = m.groupValues[1].lowercase() }
        }
        val weekIdx = floor((nowSec - epochSec).toDouble() / 604800.0).toLong()
        val mod = (((weekIdx % 3L) + 3L) % 3L).toInt()
        return idxMap[mod] ?: BIRD3_SHARD_CYCLE[mod]
    }

    fun buildCodaAndTenetRotations(
        wikiExtras: WikiWeeklyExtras? = null,
        nowSec: Long = Instant.now().epochSecond
    ): Pair<ValenceShopRotation, ValenceShopRotation> {
        val slotSec = 4 * 86400L
        val codaSlot = floor((nowSec - CODA_BATCH_EPOCH_SEC).toDouble() / slotSec.toDouble()).toLong()
        val codaBatch = if ((((codaSlot % 2L) + 2L) % 2L) == 0L) "A" else "B"
        val codaExpiry = CODA_BATCH_EPOCH_SEC + (codaSlot + 1L) * slotSec

        val tenetSlot = floor((nowSec - TENET_GLAST_EPOCH_SEC).toDouble() / slotSec.toDouble()).toLong()
        val tenetExpiry = TENET_GLAST_EPOCH_SEC + (tenetSlot + 1L) * slotSec

        val activeRoster = if (codaBatch == "A") CODA_BATCH_A else CODA_BATCH_B
        val activeSet = activeRoster.map { it.lowercase() }.toSet()
        val rawCoda = wikiExtras?.codaRows.orEmpty()
        val codaLive = rawCoda.isNotEmpty()
        val codaWeapons = if (codaLive) {
            val useRows = if (rawCoda.size > activeRoster.size) {
                rawCoda.filter { it.first.lowercase() in activeSet }.ifEmpty { rawCoda }
            } else {
                rawCoda
            }
            useRows.map { (wEn, elEn, pct) ->
                val meta = ELEMENT_META[elEn.lowercase()] ?: Triple(elEn.ifBlank { "-" }, 0xFF475569L, 0xFFFFFFFFL)
                ValenceWeaponOffer(
                    weaponEn = wEn,
                    weaponZh = VALENCE_WEAPON_ZH[wEn.lowercase()] ?: wEn,
                    elementEn = elEn,
                    elementZh = meta.first,
                    elementBgHex = meta.second,
                    elementFgHex = meta.third,
                    bonusPct = pct
                )
            }
        } else {
            activeRoster.map { wEn ->
                ValenceWeaponOffer(weaponEn = wEn, weaponZh = VALENCE_WEAPON_ZH[wEn.lowercase()] ?: wEn)
            }
        }

        val rawTenet = wikiExtras?.tenetRows.orEmpty()
        val tenetLive = rawTenet.isNotEmpty()
        val tenetWeapons = if (tenetLive) {
            rawTenet.map { (wEn, elEn, pct) ->
                val meta = ELEMENT_META[elEn.lowercase()] ?: Triple(elEn.ifBlank { "-" }, 0xFF475569L, 0xFFFFFFFFL)
                ValenceWeaponOffer(
                    weaponEn = wEn,
                    weaponZh = VALENCE_WEAPON_ZH[wEn.lowercase()] ?: wEn,
                    elementEn = elEn,
                    elementZh = meta.first,
                    elementBgHex = meta.second,
                    elementFgHex = meta.third,
                    bonusPct = pct
                )
            }
        } else {
            TENET_GLAST_WEAPONS.map { wEn ->
                ValenceWeaponOffer(weaponEn = wEn, weaponZh = VALENCE_WEAPON_ZH[wEn.lowercase()] ?: wEn)
            }
        }

        val codaRot = ValenceShopRotation(
            shopKey = "coda",
            vendorZh = "埃莉诺 · 终幕武器（霍瓦尼亚商场 · 10 活体心肌细胞）",
            batchLabelZh = "当前 $codaBatch 组",
            expiryEpochSec = codaExpiry,
            weapons = codaWeapons,
            hasLivePct = codaLive
        )
        val tenetRot = ValenceShopRotation(
            shopKey = "tenet",
            vendorZh = "佩兰数列 · 信条武器（中继站 · 40 堕落全息密钥）",
            expiryEpochSec = tenetExpiry,
            weapons = tenetWeapons,
            hasLivePct = tenetLive
        )
        return Pair(codaRot, tenetRot)
    }

    fun computeNextWeeklyResetEpochSec(nowSec: Long = Instant.now().epochSecond): Long {
        val weekIdx = floor((nowSec - WEEKLY_RESET_EPOCH_SEC).toDouble() / 604800.0).toLong()
        return WEEKLY_RESET_EPOCH_SEC + (weekIdx + 1L) * 604800L
    }

    fun formatWeeklyResetCountdown(seconds: Long): String {
        val s = max(0L, seconds)
        val d = s / 86400
        val h = (s % 86400) / 3600
        val m = (s % 3600) / 60
        return "${d}天 ${h}时 ${m}分"
    }

    fun parseWarframeStatJson(
        rawJson: String,
        nowSec: Long = Instant.now().epochSecond,
        zh: WorldStateZhDict = WorldStateZhDict(),
        archDict: Map<String, ArchimedeaEntry> = emptyMap()
    ): WorldStateSnapshot {
        val root = JSONObject(rawJson)
        val cycles = mutableListOf<CycleStatus>()

        root.optJSONObject("earthCycle")?.let { c ->
            val isDay = c.optBoolean("isDay", true)
            cycles.add(
                CycleStatus(
                    id = "earth",
                    titleZh = "地球森林",
                    stateZh = if (isDay) "白昼" else "黑夜",
                    isHighlight = !isDay,
                    expiryEpochSec = parseIsoEpoch(c.optString("expiry"), nowSec + 3600),
                    totalDurationSec = 4 * 3600L
                )
            )
        }
        root.optJSONObject("cetusCycle")?.let { c ->
            val isDay = c.optBoolean("isDay", true)
            cycles.add(
                CycleStatus(
                    id = "cetus",
                    titleZh = "夜灵平野 (希图斯)",
                    stateZh = if (isDay) "白昼" else "黑夜 · 可抓三傻",
                    isHighlight = !isDay,
                    expiryEpochSec = parseIsoEpoch(c.optString("expiry"), nowSec + 3000),
                    totalDurationSec = if (isDay) 100 * 60L else 50 * 60L
                )
            )
        }
        root.optJSONObject("vallisCycle")?.let { c ->
            val isWarm = c.optBoolean("isWarm", false)
            cycles.add(
                CycleStatus(
                    id = "vallis",
                    titleZh = "奥布山谷 (福尔图纳)",
                    stateZh = if (isWarm) "温暖" else "寒冷",
                    isHighlight = isWarm,
                    expiryEpochSec = parseIsoEpoch(c.optString("expiry"), nowSec + 1200),
                    totalDurationSec = if (isWarm) 400L else 1200L,
                    iconAsset = if (isWarm) "vallis_warm.png" else "vallis_cold.png"
                )
            )
        }
        root.optJSONObject("cambionCycle")?.let { c ->
            val state = c.optString("state", "fass").lowercase()
            cycles.add(
                CycleStatus(
                    id = "cambion",
                    titleZh = "魔胎之境 (火卫二)",
                    stateZh = if (state == "fass") "Fass (活跃)" else "Vome (沉寂)",
                    isHighlight = state == "vome",
                    expiryEpochSec = parseIsoEpoch(c.optString("expiry"), nowSec + 3000),
                    totalDurationSec = if (state == "fass") 100 * 60L else 50 * 60L,
                    iconAsset = if (state == "fass") "fass.png" else "vome.png"
                )
            )
        }
        val duvObj = root.optJSONObject("duviriCycle")
        duvObj?.let { c ->
            val state = c.optString("state", "joy").lowercase()
            val stateZh = when (state) {
                "joy" -> "喜悦"
                "anger" -> "愤怒"
                "envy" -> "嫉妒"
                "sorrow" -> "悲伤"
                "fear" -> "恐惧"
                else -> state
            }
            cycles.add(
                CycleStatus(
                    id = "duviri",
                    titleZh = "双衍王境",
                    stateZh = stateZh,
                    isHighlight = false,
                    expiryEpochSec = parseIsoEpoch(c.optString("expiry"), nowSec + 7200),
                    totalDurationSec = 2 * 3600L
                )
            )
        }

        // Fissures
        val fissures = mutableListOf<FissureEntry>()
        val fissArr = root.optJSONArray("fissures") ?: JSONArray()
        for (i in 0 until fissArr.length()) {
            val f = fissArr.optJSONObject(i) ?: continue
            if (f.optBoolean("expired", false)) continue
            fissures.add(
                FissureEntry(
                    id = f.optString("id", "$i"),
                    node = localizeNode(f.optString("node", ""), zh),
                    missionType = localizeMission(f.optString("missionType", ""), zh),
                    tier = localizeTier(f.optString("tier", "")),
                    tierNum = f.optInt("tierNum", 1),
                    enemy = localizeFaction(f.optString("enemy", ""), zh),
                    isSteelPath = f.optBoolean("isHard", false),
                    isStorm = f.optBoolean("isStorm", false),
                    expiryEpochSec = parseIsoEpoch(f.optString("expiry"), nowSec + 1800)
                )
            )
        }

        // Sortie & Archon Hunt
        val sortie = parseSortie(root.optJSONObject("sortie"), nowSec, zh)
        val archon = parseSortie(root.optJSONObject("archonHunt"), nowSec, zh)

        // Duviri Circuit (无尽回廊)
        val circuit = parseCircuit(duvObj, zh)

        // Deep & Temporal Archimedea (深层科研 / 时光科研)
        val archimedeas = parseArchimedeas(root.optJSONArray("archimedeas"), nowSec, zh, archDict)

        // 1999 POM-2 Calendar (1999 日历)
        val calendar = parseCalendar(root.optJSONObject("calendar"), zh)

        // Timed Events (限时活动)
        val events = mutableListOf<TimedEventEntry>()
        val evArr = root.optJSONArray("events") ?: JSONArray()
        for (i in 0 until evArr.length()) {
            val ev = evArr.optJSONObject(i) ?: continue
            if (ev.optBoolean("expired", false)) continue
            val rawDesc = ev.optString("description", ev.optString("tooltip", "活动"))
            val rawTip = ev.optString("tooltip", "")
            val rawNode = ev.optString("node", "")
            val rewList = mutableListOf<String>()
            val rArr = ev.optJSONArray("rewards") ?: JSONArray()
            for (j in 0 until rArr.length()) {
                val s = extractRewardText(rArr.optJSONObject(j), zh)
                if (s.isNotEmpty()) rewList.add(s)
            }
            val rewSummary = rewList.joinToString(" · ")
            events.add(
                TimedEventEntry(
                    id = ev.optString("id", "ev_$i"),
                    titleZh = localizeEventDesc(rawDesc, zh),
                    tooltipZh = localizeEventDesc(rawTip, zh),
                    nodeZh = localizeNode(rawNode, zh),
                    rewardsZh = rewSummary,
                    expiryEpochSec = parseIsoEpoch(ev.optString("expiry"), nowSec + 3600),
                    iconAsset = resolveItemIconAsset(rewSummary.ifEmpty { rawDesc })
                )
            )
        }

        // Alerts (警报任务)
        val alerts = mutableListOf<AlertEntry>()
        val alArr = root.optJSONArray("alerts") ?: JSONArray()
        for (i in 0 until alArr.length()) {
            val al = alArr.optJSONObject(i) ?: continue
            if (al.optBoolean("expired", false)) continue
            val ms = al.optJSONObject("mission") ?: JSONObject()
            val rawDesc = ms.optString("description", al.optString("tag", "警报任务"))
            val rew = extractRewardText(ms.optJSONObject("reward"), zh)
            alerts.add(
                AlertEntry(
                    id = al.optString("id", "al_$i"),
                    titleZh = localizeEventDesc(rawDesc, zh),
                    missionTypeZh = localizeMission(ms.optString("type", ""), zh),
                    nodeZh = localizeNode(ms.optString("node", ""), zh),
                    factionZh = localizeFaction(ms.optString("faction", ""), zh),
                    rewardZh = rew,
                    expiryEpochSec = parseIsoEpoch(al.optString("expiry"), nowSec + 1800),
                    iconAsset = resolveItemIconAsset(rew)
                )
            )
        }

        // Invasions (入侵任务)
        val invasions = mutableListOf<InvasionEntry>()
        val invArr = root.optJSONArray("invasions") ?: JSONArray()
        for (i in 0 until invArr.length()) {
            val inv = invArr.optJSONObject(i) ?: continue
            if (inv.optBoolean("completed", false)) continue
            val attObj = inv.optJSONObject("attacker")
            val defObj = inv.optJSONObject("defender")
            val atkRew = extractRewardText(attObj?.optJSONObject("reward") ?: inv.optJSONObject("attackerReward"), zh)
            val defRew = extractRewardText(defObj?.optJSONObject("reward") ?: inv.optJSONObject("defenderReward"), zh)
            if (atkRew.isEmpty() && defRew.isEmpty()) continue
            val atkFac = localizeFaction(attObj?.optString("faction", inv.optString("attackingFaction", "")).orEmpty(), zh)
            val defFac = localizeFaction(defObj?.optString("faction", inv.optString("defendingFaction", "")).orEmpty(), zh)
            invasions.add(
                InvasionEntry(
                    id = inv.optString("id", "inv_$i"),
                    nodeZh = localizeNode(inv.optString("node", ""), zh),
                    descZh = localizeEventDesc(inv.optString("desc", ""), zh),
                    attackerFactionZh = atkFac,
                    attackerRewardZh = atkRew,
                    defenderFactionZh = defFac,
                    defenderRewardZh = defRew,
                    completionPct = inv.optDouble("completion", 50.0).coerceIn(0.0, 100.0),
                    attackerIcon = resolveItemIconAsset(atkRew),
                    defenderIcon = resolveItemIconAsset(defRew)
                )
            )
        }

        // Kuva Siphon / Flood (赤毒虹吸器 / 洪潮)
        val kuvaList = mutableListOf<KuvaMissionEntry>()
        val kuvaArr = root.optJSONArray("kuva") ?: JSONArray()
        for (i in 0 until kuvaArr.length()) {
            val km = kuvaArr.optJSONObject(i) ?: continue
            if (km.optBoolean("expired", false)) continue
            val rawType = km.optString("type", km.optString("missionType", ""))
            val isFlood = km.optBoolean("isFlood", false) || rawType.lowercase().contains("flood")
            kuvaList.add(
                KuvaMissionEntry(
                    id = "kuva_$i",
                    nodeZh = localizeNode(km.optString("node", ""), zh),
                    missionTypeZh = localizeMission(rawType, zh),
                    factionZh = localizeFaction(km.optString("enemy", "Grineer"), zh),
                    isFlood = isFlood,
                    expiryEpochSec = parseIsoEpoch(km.optString("expiry"), nowSec + 1800)
                )
            )
        }
        kuvaList.sortWith(compareByDescending<KuvaMissionEntry> { it.isFlood }.thenBy { it.expiryEpochSec })

        // Void Trader
        val vtObj = root.optJSONObject("voidTrader")
        val voidTrader = vtObj?.let {
            VoidTraderInfo(
                active = it.optBoolean("active", false),
                location = localizeNode(it.optString("location", ""), zh),
                startEpochSec = parseIsoEpoch(it.optString("activation"), nowSec),
                endEpochSec = parseIsoEpoch(it.optString("expiry"), nowSec),
                inventoryCount = it.optJSONArray("inventory")?.length() ?: 0
            )
        }

        // Steel Path Weekly Reward (Teshin)
        val spRewardObj = root.optJSONObject("steelPath")?.optJSONObject("currentReward")
        val steelPathReward = spRewardObj?.let {
            val en = it.optString("name", "").trim()
            if (en.isNotEmpty()) {
                SteelPathRewardInfo(
                    rewardNameEn = en,
                    rewardNameZh = localizeItemName(en, zh),
                    cost = it.optInt("cost", 0)
                )
            } else null
        }

        val (defaultCoda, defaultTenet) = buildCodaAndTenetRotations(null, nowSec)

        return WorldStateSnapshot(
            fetchedAtEpochSec = nowSec,
            cycles = cycles.ifEmpty { computeDeterministicCycles(nowSec) },
            fissures = fissures.sortedWith(compareBy<FissureEntry> { it.tierNum }.thenBy { it.expiryEpochSec }),
            sortie = sortie,
            archonHunt = archon,
            circuit = circuit,
            archimedeas = archimedeas,
            calendar = calendar,
            events = events,
            alerts = alerts,
            invasions = invasions,
            kuvaMissions = kuvaList,
            voidTrader = voidTrader,
            steelPathReward = steelPathReward,
            codaRotation = defaultCoda,
            tenetRotation = defaultTenet,
            sourceName = "warframestat.us/pc"
        )
    }

    private fun parseSortie(obj: JSONObject?, nowSec: Long, zh: WorldStateZhDict): SortieInfo? {
        if (obj == null) return null
        val variants = obj.optJSONArray("variants") ?: obj.optJSONArray("missions") ?: JSONArray()
        val stages = mutableListOf<SortieStage>()
        for (i in 0 until variants.length()) {
            val v = variants.optJSONObject(i) ?: continue
            val rawMod = v.optString("modifier", "")
            val rawDesc = v.optString("modifierDescription", "")
            val modZh = localizeModifier(rawMod, zh)
            val fullMod = if (modZh != rawMod) modZh else if (rawDesc.isNotEmpty()) "$modZh · $rawDesc" else modZh
            stages.add(
                SortieStage(
                    missionType = localizeMission(v.optString("missionType", v.optString("type", "")), zh),
                    modifier = fullMod,
                    node = localizeNode(v.optString("node", ""), zh)
                )
            )
        }
        val rawBoss = obj.optString("boss", "")
        return SortieInfo(
            boss = zh.bossZh[rawBoss] ?: zh.bossZh.entries.firstOrNull { it.key.equals(rawBoss, true) }?.value ?: rawBoss,
            faction = localizeFaction(obj.optString("faction", ""), zh),
            expiryEpochSec = parseIsoEpoch(obj.optString("expiry"), nowSec + 3600),
            stages = stages
        )
    }

    private fun parseCircuit(duvObj: JSONObject?, zh: WorldStateZhDict): CircuitInfo? {
        val choicesArr = duvObj?.optJSONArray("choices") ?: return null
        val norm = mutableListOf<CircuitEntry>()
        val sp = mutableListOf<CircuitEntry>()
        for (i in 0 until choicesArr.length()) {
            val grp = choicesArr.optJSONObject(i) ?: continue
            val cat = grp.optString("category", grp.optString("categoryKey", "")).lowercase()
            val items = grp.optJSONArray("choices") ?: continue
            for (j in 0 until items.length()) {
                val raw = items.optString(j, "").trim()
                if (raw.isEmpty()) continue
                val keyNorm = raw.lowercase().replace(Regex("""[^a-z0-9]"""), "")
                if (cat.contains("normal")) {
                    val nameZh = zh.warframeZh[raw] ?: zh.warframeZh.entries.firstOrNull { it.key.equals(raw, true) }?.value ?: raw
                    val score = zh.warframeFarmScore[raw] ?: zh.warframeFarmScore.entries.firstOrNull { it.key.equals(raw, true) }?.value ?: 50
                    norm.add(CircuitEntry(nameZh, score))
                } else if (cat.contains("hard")) {
                    val nameZh = zh.circuitIncarnonZh[keyNorm]
                        ?: zh.circuitIncarnonZh.entries.firstOrNull { it.key.equals(keyNorm, true) }?.value
                        ?: raw
                    val score = zh.incarnonPopScore[keyNorm]
                        ?: zh.incarnonPopScore.entries.firstOrNull { it.key.equals(keyNorm, true) }?.value
                        ?: 50
                    sp.add(CircuitEntry(nameZh, score))
                }
            }
        }
        if (norm.isEmpty() && sp.isEmpty()) return null
        return CircuitInfo(
            normalFrames = norm.sortedByDescending { it.rankScore },
            steelPathIncarnons = sp.sortedByDescending { it.rankScore }
        )
    }

    private fun parseArchimedeas(
        arr: JSONArray?,
        nowSec: Long,
        zh: WorldStateZhDict,
        archDict: Map<String, ArchimedeaEntry>
    ): List<ArchimedeaInfo> {
        if (arr == null) return emptyList()
        val byKind = LinkedHashMap<String, ArchimedeaInfo>()
        for (i in 0 until arr.length()) {
            val ar = arr.optJSONObject(i) ?: continue
            val exp = parseIsoEpoch(ar.optString("expiry"), nowSec + 3600)
            if (exp < nowSec) continue
            val rawType = ar.optString("typeKey", ar.optString("type", "")).replace(" ", "").uppercase()
            val titleZh = when (rawType) {
                "CT_LAB" -> "深层科研 · 解剖圣所"
                "CT_HEX" -> "时光科研 · 1999 霍瓦尼亚"
                else -> "每周科研 ($rawType)"
            }
            val stages = mutableListOf<ArchimedeaStage>()
            val msArr = ar.optJSONArray("missions") ?: JSONArray()
            for (j in 0 until msArr.length()) {
                val ms = msArr.optJSONObject(j) ?: continue
                var mType = ms.optString("missionTypeKey", ms.optString("missionType", "")).trim()
                if (rawType == "CT_LAB" && mType.equals("Defense", true)) mType = "Mirror Defense"
                val devObj = ms.optJSONObject("deviation")
                val dev = devObj?.let { localizeArchMod(it, archDict, false) }
                val risks = mutableListOf<ArchimedeaModItem>()
                val rkArr = ms.optJSONArray("risks") ?: JSONArray()
                for (k in 0 until rkArr.length()) {
                    val rk = rkArr.optJSONObject(k) ?: continue
                    risks.add(localizeArchMod(rk, archDict, rk.optBoolean("isHard", false)))
                }
                stages.add(ArchimedeaStage(localizeMission(mType, zh), dev, risks))
            }
            val pmods = mutableListOf<ArchimedeaModItem>()
            val pmArr = ar.optJSONArray("personalModifiers") ?: JSONArray()
            for (j in 0 until pmArr.length()) {
                val pm = pmArr.optJSONObject(j) ?: continue
                pmods.add(localizeArchMod(pm, archDict, false))
            }
            if ((stages.isNotEmpty() || pmods.isNotEmpty()) && !byKind.containsKey(rawType)) {
                byKind[rawType] = ArchimedeaInfo(rawType, titleZh, exp, stages, pmods)
            }
        }
        return byKind.values.toList()
    }

    private fun localizeArchMod(
        obj: JSONObject,
        archDict: Map<String, ArchimedeaEntry>,
        isHard: Boolean
    ): ArchimedeaModItem {
        val key = obj.optString("key", "").trim()
        val rawName = obj.optString("name", key).trim()
        val rawDesc = obj.optString("description", "").trim()
        val hit = archDict[key] ?: archDict.values.firstOrNull { it.nameEn.equals(rawName, true) }
        return ArchimedeaModItem(
            nameZh = hit?.nameZh?.ifEmpty { rawName } ?: rawName,
            descZh = hit?.descZh?.ifEmpty { rawDesc } ?: rawDesc,
            isHard = isHard
        )
    }

    private fun parseCalendar(calObj: JSONObject?, zh: WorldStateZhDict): CalendarInfo? {
        if (calObj == null) return null
        val rawSeason = calObj.optString("season", "").trim()
        val seasonZh = zh.calendarSeasonZh[rawSeason]
            ?: zh.calendarSeasonZh.entries.firstOrNull { it.key.equals(rawSeason, true) }?.value
            ?: rawSeason
        val daysArr = calObj.optJSONArray("days") ?: JSONArray()
        val days = mutableListOf<CalendarDayEntry>()
        for (i in 0 until daysArr.length()) {
            val d = daysArr.optJSONObject(i) ?: continue
            val evArr = d.optJSONArray("events") ?: continue
            val evs = mutableListOf<CalendarEventEntry>()
            for (j in 0 until evArr.length()) {
                val ev = evArr.optJSONObject(j) ?: continue
                val etype = ev.optString("type", "").trim()
                when {
                    etype.equals("To Do", true) -> {
                        val ch = ev.optJSONObject("challenge") ?: JSONObject()
                        evs.add(
                            CalendarEventEntry(
                                eventType = "待办挑战",
                                titleZh = ch.optString("title", "待办挑战"),
                                descZh = ch.optString("description", "")
                            )
                        )
                    }
                    etype.contains("Prize", true) || ev.optString("reward", "").isNotEmpty() -> {
                        val rawR = ev.optString("reward", "").trim()
                        val locR = zh.calendarRewardZh[rawR]
                            ?: zh.calendarRewardZh.entries.firstOrNull { it.key.equals(rawR, true) }?.value
                            ?: localizeItemName(rawR, zh)
                        evs.add(
                            CalendarEventEntry(
                                eventType = "大奖奖励",
                                titleZh = locR,
                                descZh = "",
                                iconAsset = resolveItemIconAsset(locR.ifEmpty { rawR })
                            )
                        )
                    }
                    etype.equals("Override", true) || ev.has("upgrade") -> {
                        val up = ev.optJSONObject("upgrade") ?: JSONObject()
                        evs.add(
                            CalendarEventEntry(
                                eventType = "覆写增益",
                                titleZh = up.optString("title", "覆写"),
                                descZh = up.optString("description", "").replace("\n", " · ")
                            )
                        )
                    }
                }
            }
            if (evs.isNotEmpty()) {
                days.add(CalendarDayEntry(d.optString("date", "").take(10), evs))
            }
        }
        return CalendarInfo(
            seasonZh = seasonZh.ifEmpty { "1999 日历" },
            yearIteration = calObj.optInt("yearIteration", 1999),
            days = days
        )
    }

    private fun extractRewardText(rewObj: JSONObject?, zh: WorldStateZhDict): String {
        if (rewObj == null) return ""
        val asStr = rewObj.optString("asString", "").trim()
        if (asStr.isNotEmpty()) {
            return asStr.split("+").joinToString(" + ") { part ->
                localizeRewardChunk(part.trim(), zh)
            }
        }
        val parts = mutableListOf<String>()
        val items = rewObj.optJSONArray("countedItems")
        if (items != null) {
            for (i in 0 until items.length()) {
                val ci = items.optJSONObject(i) ?: continue
                val cnt = ci.optInt("count", 1)
                val t = localizeItemName(ci.optString("type", ""), zh)
                if (t.isNotEmpty()) parts.add(if (cnt > 1) "$cnt × $t" else t)
            }
        }
        val credits = rewObj.optInt("credits", 0)
        if (credits > 0) parts.add("$credits 星币")
        return parts.joinToString(" + ")
    }

    private fun localizeRewardChunk(chunk: String, zh: WorldStateZhDict): String {
        val m = Regex("""^(\d[\d,]*[kK]?)\s*(?:x\s*)?(.+)$""").find(chunk)
        return if (m != null) {
            val qty = m.groupValues[1]
            val item = localizeItemName(m.groupValues[2].trim(), zh)
            "$qty $item"
        } else {
            localizeItemName(chunk, zh)
        }
    }

    fun localizeItemName(raw: String, zh: WorldStateZhDict): String {
        val clean = raw.trim()
        if (clean.isEmpty()) return ""
        zh.itemExactZh[clean]?.let { return it }
        zh.itemExactZh.entries.firstOrNull { it.key.equals(clean, true) }?.let { return it.value }
        val low = clean.lowercase()
        return when {
            low == "cr" || low == "credits" -> "星币"
            low == "endo" -> "内融核心"
            low == "kuva" -> "赤毒"
            low.contains("orokin catalyst") -> "Orokin 催化剂"
            low.contains("orokin reactor") -> "Orokin 反应堆"
            low.contains("umbra forma") -> "暗影 Forma"
            low.contains("forma blueprint") -> "Forma 蓝图"
            low == "forma" -> "Forma"
            low.contains("mutagen mass") -> "突变原聚合物"
            low.contains("fieldron") -> "电磁力场装置"
            low.contains("detonite injector") -> "爆燃喷射器"
            low.contains("exilus warframe") -> "战甲特殊功能槽连接器"
            low.contains("exilus weapon") -> "武器特殊功能槽连接器"
            low.contains("riven") && low.contains("cipher") -> "裂罅破解器"
            low.contains("riven") -> "裂罅 Mod"
            else -> clean
        }
    }

    fun localizeNode(node: String, zh: WorldStateZhDict): String {
        var out = node.trim()
        if (out.isEmpty()) return out
        for ((en, cn) in zh.relayNodeZh) {
            if (out.contains(en, ignoreCase = true)) out = out.replace(en, cn, ignoreCase = true)
        }
        val m = Regex("""^(.+?)\s*\(([^)]+)\)\s*$""").find(out)
        if (m != null) {
            val place = m.groupValues[1].trim()
            val planet = m.groupValues[2].trim()
            val pZh = zh.planetZh[planet] ?: zh.planetZh.entries.firstOrNull { it.key.equals(planet, true) }?.value ?: planet
            return "$place ($pZh)"
        }
        return out
    }

    fun localizeFaction(raw: String, zh: WorldStateZhDict): String {
        val c = raw.trim()
        if (c.isEmpty()) return ""
        return zh.factionZh[c]
            ?: zh.factionZh.entries.firstOrNull { it.key.equals(c, true) }?.value
            ?: when (c.lowercase()) {
                "corrupted", "orokin" -> "堕落者"
                "the murmur", "murmur" -> "低语者"
                "crossfire" -> "交火"
                else -> c
            }
    }

    fun localizeModifier(raw: String, zh: WorldStateZhDict): String {
        val c = raw.trim()
        if (c.isEmpty()) return ""
        return zh.modifierZh[c]
            ?: zh.modifierZh.entries.firstOrNull { it.key.equals(c, true) }?.value
            ?: c
    }

    private fun localizeEventDesc(raw: String, zh: WorldStateZhDict): String {
        val c = raw.trim()
        if (c.isEmpty()) return ""
        return zh.eventDescZh[c]
            ?: zh.eventDescZh.entries.firstOrNull { it.key.equals(c, true) }?.value
            ?: c
    }

    fun resolveFactionIconKey(factionText: String): String? {
        val low = factionText.trim().lowercase()
        if (low.isEmpty()) return null
        return when {
            low.contains("grineer") || low.contains("克隆尼") || low.contains("g系") -> "grineer"
            low.contains("corpus") || low.contains("科普斯") || low.contains("c系") -> "corpus"
            low.contains("infest") || low.contains("感染") || low.contains("i系") -> "infested"
            low.contains("orokin") || low.contains("corrupt") || low.contains("堕落") || low.contains("奥罗金") -> "orokin"
            low.contains("murmur") || low.contains("低语") -> "murmur"
            low.contains("sentient") || low.contains("灵煞") -> "sentient"
            low.contains("crossfire") || low.contains("交火") || low.contains("多方") -> "crossfire"
            else -> null
        }
    }

    fun resolveItemIconAsset(text: String): String? {
        val t = text.lowercase()
        return when {
            t.contains("裂罅破解") || t.contains("riven cipher") -> "riven_cipher.png"
            t.contains("紫卡") || t.contains("裂罅") || t.contains("riven") -> "riven.png"
            t.contains("赤毒") || t.contains("kuva") -> "kuva.png"
            t.contains("暗影") && t.contains("forma") -> "forma_umbra.png"
            t.contains("全能") && t.contains("forma") -> "forma_omni.png"
            t.contains("架势") && t.contains("forma") -> "forma_stance.png"
            t.contains("forma") || t.contains("福马") -> "forma.png"
            t.contains("催化剂") || t.contains("catalyst") -> "catalyst.png"
            t.contains("反应堆") || t.contains("reactor") -> "reactor.png"
            t.contains("深红") || t.contains("赤红") || t.contains("crimson") -> "shard_crimson.png"
            t.contains("琥珀") || t.contains("amber") -> "shard_amber.png"
            t.contains("蔚蓝") || t.contains("azure") -> "shard_azure.png"
            t.contains("翠绿") || t.contains("emerald") -> "shard_emerald.png"
            t.contains("黄玉") || t.contains("topaz") -> "shard_topaz.png"
            t.contains("紫晶") || t.contains("violet") -> "shard_violet.png"
            t.contains("源力石") || t.contains("shard") -> "shard_crimson.png"
            t.contains("近战赋能槽") || t.contains("melee arcane") -> "adapter_melee_arcane.png"
            t.contains("主要武器赋能槽") || t.contains("主要赋能槽") || t.contains("primary arcane") -> "adapter_primary_arcane.png"
            t.contains("次要武器赋能槽") || t.contains("次要赋能槽") || t.contains("secondary arcane") -> "adapter_secondary_arcane.png"
            t.contains("战甲特殊功能") || t.contains("exilus warframe") -> "adapter_exilus_warframe.png"
            t.contains("武器特殊功能") || t.contains("exilus weapon") -> "adapter_exilus_weapon.png"
            t.contains("赋能") || t.contains("arcane") -> "arcane_icon.png"
            t.contains("内融核心") || t.contains("endo") -> "endo.png"
            t.contains("星币") || t.contains("credit") -> "credits.png"
            t.contains("经验") && t.contains("加成") -> "booster_affinity.png"
            t.contains("资源") && t.contains("加成") -> "booster_resource.png"
            else -> null
        }
    }

    fun computeDeterministicCycles(nowSec: Long): List<CycleStatus> {
        val earthPeriod = 8 * 3600L
        val earthPos = ((nowSec % earthPeriod) + earthPeriod) % earthPeriod
        val earthDay = earthPos < 4 * 3600L
        val earthEnd = nowSec + (if (earthDay) (4 * 3600L - earthPos) else (earthPeriod - earthPos))

        val duviriSpirals = listOf("喜悦", "愤怒", "嫉妒", "悲伤", "恐惧")
        val spiralIdx = (((nowSec / 7200L) % 5) + 5).toInt() % 5
        val duviriEnd = ((nowSec / 7200L) + 1L) * 7200L

        return listOf(
            CycleStatus("earth", "地球森林", if (earthDay) "白昼" else "黑夜", !earthDay, earthEnd, 4 * 3600L),
            CycleStatus("duviri", "双衍王境", duviriSpirals[spiralIdx], false, duviriEnd, 7200L)
        )
    }

    fun currentWeeklyResetKey(nowSec: Long = Instant.now().epochSecond): String {
        val dt = ZonedDateTime.ofInstant(Instant.ofEpochSecond(nowSec), ZoneOffset.UTC)
        val monday = dt.minusDays((dt.dayOfWeek.value - 1).toLong())
        return "${monday.year}-W${monday.dayOfYear / 7 + 1}-${monday.monthValue}-${monday.dayOfMonth}"
    }

    fun formatCountdown(seconds: Long): String {
        val s = max(0L, seconds)
        val d = s / 86400
        val h = (s % 86400) / 3600
        val m = (s % 3600) / 60
        val sec = s % 60
        return when {
            d > 0 -> "${d}天 %02d:%02d:%02d".format(h, m, sec)
            h > 0 -> "%02d:%02d:%02d".format(h, m, sec)
            else -> "%02d:%02d".format(m, sec)
        }
    }

    private fun parseIsoEpoch(iso: String, fallback: Long): Long {
        if (iso.isBlank()) return fallback
        return try {
            Instant.parse(iso).epochSecond
        } catch (_: Exception) {
            fallback
        }
    }

    private fun localizeTier(tier: String): String = when (tier.lowercase()) {
        "lith" -> "古纪"
        "meso" -> "前纪"
        "neo" -> "中纪"
        "axi" -> "后纪"
        "requiem" -> "安魂"
        "omnia" -> "全能"
        else -> tier
    }

    fun localizeMission(m: String, zh: WorldStateZhDict = WorldStateZhDict()): String {
        val c = m.trim()
        if (c.isEmpty()) return ""
        zh.missionTypeZh[c]?.let { return it }
        zh.missionTypeZh.entries.firstOrNull { it.key.equals(c, true) }?.let { return it.value }
        return when (c.lowercase()) {
            "extermination", "exterminate" -> "歼灭"
            "capture" -> "捕获"
            "rescue" -> "救援"
            "sabotage" -> "破坏"
            "survival" -> "生存"
            "defense" -> "防御"
            "mobile defense" -> "移动防御"
            "interception" -> "拦截"
            "excavation" -> "挖掘"
            "disruption" -> "中断"
            "spy" -> "间谍"
            "hijack" -> "劫持"
            "assassination" -> "刺杀"
            "alchemy" -> "元素转换"
            "void cascade" -> "虚空洪流"
            "void flood" -> "虚空覆涌"
            "mirror defense" -> "镜像防御"
            "skirmish" -> "前哨战"
            else -> c
        }
    }
}
