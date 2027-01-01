package com.yjgame.rivenlens.core

import com.yjgame.rivenlens.data.ArchimedeaEntry
import com.yjgame.rivenlens.data.AssetDataStore
import com.yjgame.rivenlens.data.WorldStateZhDict
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneOffset
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale
import java.util.concurrent.TimeUnit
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
    val days: List<CalendarDayEntry>,
    val expiryEpochSec: Long = 0L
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

data class VoidTraderItem(
    val itemEn: String,
    val itemZh: String,
    val ducats: Int,
    val credits: Int,
    val uniqueName: String = "",
    val rating: String = "",
    val category: String = "",
    val reasonZh: String = ""
)

data class VoidTraderInfo(
    val active: Boolean,
    val location: String,
    val startEpochSec: Long,
    val endEpochSec: Long,
    val inventoryCount: Int,
    val inventory: List<VoidTraderItem> = emptyList()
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
    const val DE_OFFICIAL_A_URL = "https://api.warframe.com/cdn/worldState.php"
    const val DE_OFFICIAL_B_URL = "https://content.warframe.com/dynamic/worldState.php"
    const val BROWSE_WF_URL = "https://oracle.browse.wf/worldState.min.json"
    private const val WFSTAT_PC_URL = "https://api.warframestat.us/pc"
    private const val WIKI_WEEKLY_EXTRAS_URL =
        "https://wiki.warframe.com/api.php?action=query&titles=Coda_Weapons%7CTenet_Weapons%7CAcrithis/Current_Offerings%7CBird_3&prop=revisions&rvprop=content&rvslots=main&format=json"
    private const val SOURCE_TIMEOUT_MS = 8_000L

    private val fastHttpClient: OkHttpClient by lazy {
        WmRateLimiter.httpClient.newBuilder()
            .connectTimeout(6, TimeUnit.SECONDS)
            .readTimeout(7, TimeUnit.SECONDS)
            .writeTimeout(6, TimeUnit.SECONDS)
            .build()
    }

    // Complete 45-weapon Steel Path Circuit Incarnon Genesis ZH mapping (including 2026 Wave 9)
    private val CIRCUIT_INCARNON_ZH_FALLBACK = mapOf(
        "torid" to "托里德",
        "dualtoxocyst" to "双子毒囊",
        "dualichor" to "恶脓双斧",
        "miter" to "米特尔",
        "atomos" to "原子矿融炮",
        "braton" to "布莱顿",
        "lato" to "拉托",
        "skana" to "空刃",
        "paris" to "帕里斯",
        "kunai" to "苦无",
        "boar" to "野猪",
        "gammacor" to "咖玛腕甲枪",
        "angstrum" to "安格斯壮",
        "gorgon" to "蛇发女妖",
        "anku" to "安库",
        "bo" to "玻之杖",
        "latron" to "拉特昂",
        "furis" to "盗贼",
        "furax" to "弗拉克斯",
        "strun" to "斯特朗",
        "lex" to "雷克斯",
        "magistar" to "执法者",
        "boltor" to "螺钉步枪",
        "bronco" to "野马",
        "ceramicdagger" to "陶瓷匕首",
        "burston" to "伯斯顿",
        "soma" to "月神",
        "vasto" to "瓦斯托",
        "namisolo" to "海波单剑",
        "dread" to "恐惧",
        "despair" to "绝望",
        "hate" to "憎恨",
        "zylok" to "宰洛克",
        "sibear" to "西伯利亚冰锤",
        "ackandbrunt" to "认知&冲击",
        "ack&brunt" to "认知&冲击",
        "dera" to "德拉",
        "sybaris" to "席芭莉丝",
        "cestra" to "锡斯特",
        "sicarus" to "暗杀者",
        "okina" to "翁",
        // Wave 9 (2026 Incarnon Genesis wave)
        "vectis" to "守望者",
        "stug" to "史特克",
        "ballistica" to "布里斯提卡",
        "destreza" to "技巧之剑",
        "obex" to "奥比克斯"
    )

    private val OFFICIAL_TIER_MAP = mapOf(
        "VoidT1" to Pair("Lith", 1),
        "VoidT2" to Pair("Meso", 2),
        "VoidT3" to Pair("Neo", 3),
        "VoidT4" to Pair("Axi", 4),
        "VoidT5" to Pair("Requiem", 5),
        "VoidT6" to Pair("Omnia", 6)
    )

    private val OFFICIAL_MISSION_TYPE_MAP = mapOf(
        "MT_ASSASSINATION" to "Assassination",
        "MT_ASSAULT" to "Assault",
        "MT_ARTIFACT" to "Disruption",
        "MT_ALCHEMY" to "Alchemy",
        "MT_ARMAGEDDON" to "Void Armageddon",
        "MT_CAPTURE" to "Capture",
        "MT_CONVOY_DEFENSE" to "Convoy Defense",
        "MT_CORRUPTION" to "Void Flood",
        "MT_DEFENSE" to "Defense",
        "MT_DEFENSE_MIRROR" to "Mirror Defense",
        "MT_ENDLESS_CAPTURE" to "Legacyte Harvest",
        "MT_EVACUATION" to "Defection",
        "MT_EXCAVATE" to "Excavation",
        "MT_EXTERMINATION" to "Extermination",
        "MT_HIVE" to "Hive",
        "MT_INTEL" to "Spy",
        "MT_MAYHEM" to "Mayhem",
        "MT_MIRROR_DEFENSE" to "Mirror Defense",
        "MT_MOBILE_DEFENSE" to "Mobile Defense",
        "MT_PURIFY" to "Infested Salvage",
        "MT_RACKET" to "Racket",
        "MT_RESCUE" to "Rescue",
        "MT_RETRIEVAL" to "Hijack",
        "MT_SABOTAGE" to "Sabotage",
        "MT_SURVIVAL" to "Survival",
        "MT_SURVIVAL_HELLSCRUB" to "Hell-Scrub",
        "MT_TERRITORY" to "Interception",
        "MT_VOID_ARMAGEDDON" to "Void Armageddon",
        "MT_VOID_CASCADE" to "Void Cascade",
        "MT_VOID_FLOOD" to "Void Flood"
    )

    private val TAU_NODE_OVERRIDES = mapOf(
        "TauNode102" to Pair("Assassination (Fornax)", "Fornax Drowners"),
        "TauNode104" to Pair("Void Cascade (Fornax)", "Fornax Drowners"),
        "TauNode112" to Pair("Mayhem (Fornax)", "Fornax Drowners"),
        "TauNode120" to Pair("Racket (Fornax)", "Fornax Drowners"),
        "TauNode122" to Pair("Spy (Fornax)", "Fornax Drowners"),
        "TauNode124" to Pair("Survival (Fornax)", "Fornax Drowners"),
        "TauNode151" to Pair("Olivine (Perita)", "Sentient"),
        "TauNode152" to Pair("Ooid (Perita)", "Sentient"),
        "TauNode153" to Pair("Garnet (Perita)", "Sentient"),
        "TauNode154" to Pair("Silica (Perita)", "Sentient"),
        "TauNode155" to Pair("Coral (Perita)", "Sentient"),
        "TauNode156" to Pair("Basalt (Perita)", "Sentient")
    )

    private val BARO_RELIC_RE = Regex(
        """^(Lith|Meso|Neo|Axi|Requiem)\s+([A-Z]\d+)\s+Relic(?:\s*\([^)]*\))?$""",
        RegexOption.IGNORE_CASE
    )
    private val BARO_FACTION_PRIMED_RE = Regex(
        """^primed\s+(?:bane\s+of|expel|cleanse|smite)\s+""",
        RegexOption.IGNORE_CASE
    )
    private val BARO_COSMETIC_KEYWORDS = listOf(
        "syandana", "skin", "armor", "shoulder", "chest", "leg ", "knee", "ephemera",
        "glyph", "sigil", "emblem", "floof", "plushy", "pedestal", "noggle", "poster",
        "display", "prex", "statue", "ornament", "palette", "color", "colour", "diadem",
        "earpiece", "mask", "hood", "crewsuit", "sleeves", "leggings", "arrows",
        "sekhara", "presence", "articula", "scene", "scarf", "cape", "elixis", "towsun",
        "immortal", "badge", "deco"
    )
    private val BARO_UTILITY_KEYWORDS = listOf(
        "relic", "booster", "beacon", "blueprint", "surplus", "treasure box",
        "catalyst", "reactor", "forma", "song", "music", "somachord"
    )
    private val BARO_WEAPON_TOKENS = listOf(
        "prisma ", "vandal", "wraith", "mara ", "gotva ", "vastilok", "zylok", "vericres", "halikar"
    )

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

    suspend fun fetchWorldState(
        store: AssetDataStore? = null,
        baroCatalogJson: JSONObject? = null
    ): WorldStateSnapshot = withContext(Dispatchers.IO) {
        val nowSec = Instant.now().epochSecond
        val zh = store?.worldStateZh ?: WorldStateZhDict()
        val archDict = store?.archimedeaDict ?: emptyMap()
        val resolvedBaroCatalog = baroCatalogJson ?: readBaroCatalogFromStore(store)

        val (snapshots, wikiExtras) = coroutineScope {
            val officialADeferred = async {
                withTimeoutOrNull(SOURCE_TIMEOUT_MS) {
                    fetchPlainTextSafe(DE_OFFICIAL_A_URL)?.let { body ->
                        runCatching {
                            parseOfficialWorldStateJson(body, nowSec, zh, archDict, "DE 官方直连", resolvedBaroCatalog)
                        }.getOrNull()
                    }
                }
            }
            val officialBDeferred = async {
                withTimeoutOrNull(SOURCE_TIMEOUT_MS) {
                    fetchPlainTextSafe(DE_OFFICIAL_B_URL)?.let { body ->
                        runCatching {
                            parseOfficialWorldStateJson(body, nowSec, zh, archDict, "DE 官方动态源", resolvedBaroCatalog)
                        }.getOrNull()
                    }
                }
            }
            val browseWfDeferred = async {
                withTimeoutOrNull(SOURCE_TIMEOUT_MS) {
                    fetchPlainTextSafe(BROWSE_WF_URL)?.let { body ->
                        runCatching {
                            parseOfficialWorldStateJson(body, nowSec, zh, archDict, "browse.wf", resolvedBaroCatalog)
                        }.getOrNull()
                    }
                }
            }
            val wfStatDeferred = async {
                withTimeoutOrNull(SOURCE_TIMEOUT_MS) {
                    fetchPlainTextSafe(WFSTAT_PC_URL)?.let { body ->
                        runCatching {
                            parseWarframeStatJson(body, nowSec, zh, archDict, resolvedBaroCatalog)
                        }.getOrNull()
                    }
                }
            }
            val wikiDeferred = async {
                withTimeoutOrNull(SOURCE_TIMEOUT_MS) {
                    fetchWikiWeeklyExtrasSafe(nowSec)
                } ?: WikiWeeklyExtras()
            }

            // Priority order: DE official A -> DE official B -> browse.wf -> WarframeStatus
            val orderedResults = listOf(officialADeferred, officialBDeferred, browseWfDeferred, wfStatDeferred)
                .awaitAll()
                .filterNotNull()
            Pair(orderedResults, wikiDeferred.await())
        }

        val (codaRot, tenetRot) = buildCodaAndTenetRotations(wikiExtras, nowSec)
        if (snapshots.isNotEmpty()) {
            return@withContext mergeSnapshots(snapshots, nowSec).copy(
                acrithisItems = wikiExtras.acrithisItems,
                bird3ShardKey = wikiExtras.bird3ShardKey,
                codaRotation = codaRot,
                tenetRotation = tenetRot
            )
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

    private fun readBaroCatalogFromStore(store: AssetDataStore?): JSONObject? {
        if (store == null) return null
        return runCatching {
            val raw = store.loadBaroCatalogJson()
            if (raw.isNotBlank()) JSONObject(raw) else null
        }.getOrNull()
    }

    private fun fetchPlainTextSafe(url: String): String? {
        return try {
            val req = Request.Builder()
                .url(url)
                .header("User-Agent", WmRateLimiter.USER_AGENT)
                .header("Accept", "application/json")
                .build()
            fastHttpClient.newCall(req).execute().use { resp ->
                if (resp.isSuccessful) resp.body?.string()?.takeIf { it.isNotBlank() } else null
            }
        } catch (_: Exception) {
            null
        }
    }

    /**
     * Field-level complementary merge across multiple WorldState sources.
     * Priority follows input order (DE official sources first, WarframeStatus as complementary enrichment).
     * Never overwrites a non-empty list/object with an empty one.
     */
    fun mergeSnapshots(
        snapshots: List<WorldStateSnapshot>,
        nowSec: Long = Instant.now().epochSecond
    ): WorldStateSnapshot {
        require(snapshots.isNotEmpty()) { "snapshots must not be empty" }
        if (snapshots.size == 1) return snapshots.first()

        // 1. Cycles: merge by id preserving first-seen live data, supplementing missing cycle IDs
        val cycleMap = LinkedHashMap<String, CycleStatus>()
        val preferredOrder = listOf("earth", "cetus", "vallis", "cambion", "duviri")
        for (snap in snapshots) {
            for (c in snap.cycles) {
                if (!cycleMap.containsKey(c.id)) {
                    cycleMap[c.id] = c
                }
            }
        }
        val mergedCycles = buildList {
            preferredOrder.forEach { id -> cycleMap[id]?.let { add(it) } }
            cycleMap.values.filter { it.id !in preferredOrder }.forEach { add(it) }
        }.ifEmpty { computeDeterministicCycles(nowSec) }

        // 2. Fissures: start with richest source, supplement deduplicated entries from others
        val fissSeen = HashSet<String>()
        val mergedFissures = mutableListOf<FissureEntry>()
        val orderedByFissureRichness = snapshots.sortedByDescending { it.fissures.size }
        for (snap in orderedByFissureRichness) {
            for (f in snap.fissures) {
                val dk = "${f.node.lowercase()}|${f.missionType.lowercase()}|${f.tierNum}|${f.isSteelPath}|${f.isStorm}"
                if (fissSeen.add(dk)) {
                    mergedFissures.add(f)
                }
            }
        }
        mergedFissures.sortWith(compareBy<FissureEntry> { it.isStorm }.thenBy { it.isSteelPath }.thenBy { it.tierNum }.thenBy { it.expiryEpochSec })

        // 3. Sortie & Archon Hunt: prefer non-empty stages
        val mergedSortie = snapshots.firstOrNull { it.sortie != null && it.sortie.stages.isNotEmpty() }?.sortie
            ?: snapshots.firstNotNullOfOrNull { it.sortie }
        val mergedArchon = snapshots.firstOrNull { it.archonHunt != null && it.archonHunt.stages.isNotEmpty() }?.archonHunt
            ?: snapshots.firstNotNullOfOrNull { it.archonHunt }

        // 4. Duviri Circuit: prefer non-empty choices
        val mergedCircuit = snapshots.firstOrNull {
            val c = it.circuit
            c != null && (c.normalFrames.isNotEmpty() || c.steelPathIncarnons.isNotEmpty())
        }?.circuit ?: snapshots.firstNotNullOfOrNull { it.circuit }

        // 5. Deep & Temporal Archimedea: merge independently by kind (CT_LAB / CT_HEX)
        val archByKind = LinkedHashMap<String, ArchimedeaInfo>()
        for (snap in snapshots) {
            for (a in snap.archimedeas) {
                val existing = archByKind[a.kind]
                val incomingRich = a.stages.isNotEmpty() || a.personalModifiers.isNotEmpty()
                val existingRich = existing != null && (existing.stages.isNotEmpty() || existing.personalModifiers.isNotEmpty())
                if (existing == null || (!existingRich && incomingRich)) {
                    archByKind[a.kind] = a
                }
            }
        }

        // 6. Calendar, Events, Alerts, Invasions, Kuva, Steel Path: first non-empty wins
        val mergedCalendar = snapshots.firstOrNull { it.calendar != null && it.calendar.days.isNotEmpty() }?.calendar
            ?: snapshots.firstNotNullOfOrNull { it.calendar }
        val mergedEvents = snapshots.firstOrNull { it.events.isNotEmpty() }?.events ?: emptyList()
        val mergedAlerts = snapshots.firstOrNull { it.alerts.isNotEmpty() }?.alerts ?: emptyList()
        val mergedInvasions = snapshots.firstOrNull { it.invasions.isNotEmpty() }?.invasions ?: emptyList()
        val mergedKuva = snapshots.firstOrNull { it.kuvaMissions.isNotEmpty() }?.kuvaMissions ?: emptyList()
        val mergedSp = snapshots.firstNotNullOfOrNull { it.steelPathReward }

        // 7. Void Trader (Baro): prefer non-empty inventory list, then inventoryCount > 0, then non-null
        val mergedVt = snapshots.firstOrNull { it.voidTrader != null && it.voidTrader.inventory.isNotEmpty() }?.voidTrader
            ?: snapshots.firstOrNull { it.voidTrader != null && it.voidTrader.inventoryCount > 0 }?.voidTrader
            ?: snapshots.firstNotNullOfOrNull { it.voidTrader }

        val srcNames = snapshots.map { it.sourceName }.filter { it.isNotBlank() }.distinct()
        val combinedSource = if (srcNames.size > 1) {
            "多源融合（${srcNames.joinToString(" + ")}）"
        } else {
            srcNames.firstOrNull() ?: "多源融合"
        }

        val base = snapshots.first()
        return base.copy(
            fetchedAtEpochSec = nowSec,
            cycles = mergedCycles,
            fissures = mergedFissures,
            sortie = mergedSortie,
            archonHunt = mergedArchon,
            circuit = mergedCircuit,
            archimedeas = archByKind.values.toList(),
            calendar = mergedCalendar,
            events = mergedEvents,
            alerts = mergedAlerts,
            invasions = mergedInvasions,
            kuvaMissions = mergedKuva,
            voidTrader = mergedVt,
            steelPathReward = mergedSp,
            sourceName = combinedSource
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
        archDict: Map<String, ArchimedeaEntry> = emptyMap(),
        baroCatalogJson: JSONObject? = null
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
            .ifEmpty { parseConquests(root.optJSONArray("Conquests"), nowSec, zh, archDict) }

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
        val voidTrader = vtObj?.let { vt ->
            val invArr = vt.optJSONArray("inventory") ?: JSONArray()
            val invItems = mutableListOf<VoidTraderItem>()
            for (i in 0 until invArr.length()) {
                val itObj = invArr.optJSONObject(i) ?: continue
                val rawItem = itObj.optString("item", "").trim()
                if (rawItem.isEmpty()) continue
                invItems.add(
                    resolveBaroItem(
                        rawName = rawItem,
                        ducats = itObj.optInt("ducats", 0),
                        credits = itObj.optInt("credits", 0),
                        uniqueName = itObj.optString("uniqueName", ""),
                        zh = zh,
                        baroCatalogJson = baroCatalogJson
                    )
                )
            }
            VoidTraderInfo(
                active = vt.optBoolean("active", false),
                location = localizeNode(vt.optString("location", ""), zh),
                startEpochSec = parseIsoEpoch(vt.optString("activation"), nowSec),
                endEpochSec = parseIsoEpoch(vt.optString("expiry"), nowSec),
                inventoryCount = invItems.size,
                inventory = invItems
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

    /**
     * Parses raw DE official `worldState.php` / `oracle.browse.wf/worldState.min.json` payloads,
     * including `ActiveMissions`, `VoidStorms`, `Sorties`, `LiteSorties`, `Conquests` (Deep & Temporal Archimedea),
     * `EndlessXpChoices` (Duviri Circuit), `VoidTraders` (Baro Ki'Teer), `Alerts`, `Invasions`, and `SyndicateMissions`.
     */
    fun parseOfficialWorldStateJson(
        rawJson: String,
        nowSec: Long = Instant.now().epochSecond,
        zh: WorldStateZhDict = WorldStateZhDict(),
        archDict: Map<String, ArchimedeaEntry> = emptyMap(),
        sourceLabel: String = "DE 官方直连",
        baroCatalogJson: JSONObject? = null
    ): WorldStateSnapshot {
        val root = JSONObject(rawJson)
        if (!root.has("ActiveMissions") && !root.has("SyndicateMissions") &&
            !root.has("VoidTraders") && !root.has("Sorties") && !root.has("Conquests") && !root.has("Time")
        ) {
            throw IllegalArgumentException("Not a valid official DE worldState.php payload")
        }

        // 1. Cycles anchored by SyndicateMissions + deterministic Earth/Vallis/Duviri
        val cycles = mutableListOf<CycleStatus>()
        var cetusExp = 0L
        var entratiExp = 0L
        val synArr = root.optJSONArray("SyndicateMissions") ?: JSONArray()
        for (i in 0 until synArr.length()) {
            val sm = synArr.optJSONObject(i) ?: continue
            val tag = sm.optString("Tag", "")
            val exp = extractOidDateEpochSec(sm.optJSONObject("Expiry"))
            if (exp > nowSec) {
                when (tag) {
                    "CetusSyndicate" -> cetusExp = exp
                    "EntratiSyndicate" -> entratiExp = exp
                }
            }
        }
        val detCycles = computeDeterministicCycles(nowSec)
        detCycles.firstOrNull { it.id == "earth" }?.let { cycles.add(it) }
        if (cetusExp > nowSec) {
            val nightStart = cetusExp - 3000L
            val isDay = nowSec < nightStart
            cycles.add(
                CycleStatus(
                    id = "cetus",
                    titleZh = "夜灵平野 (希图斯)",
                    stateZh = if (isDay) "白昼" else "黑夜 · 可抓三傻",
                    isHighlight = !isDay,
                    expiryEpochSec = if (isDay) nightStart else cetusExp,
                    totalDurationSec = if (isDay) 6000L else 3000L
                )
            )
        }
        // Orb Vallis deterministic cycle (1600s period: 400s warm, 1200s cold; epoch 2018-11-10T08:13:48Z)
        val vallisEpoch = 1541837628L
        val vElapsed = (((nowSec - vallisEpoch) % 1600L) + 1600L) % 1600L
        val vIsWarm = vElapsed < 400L
        val vEnd = if (vIsWarm) nowSec + (400L - vElapsed) else nowSec + (1600L - vElapsed)
        cycles.add(
            CycleStatus(
                id = "vallis",
                titleZh = "奥布山谷 (福尔图纳)",
                stateZh = if (vIsWarm) "温暖" else "寒冷",
                isHighlight = vIsWarm,
                expiryEpochSec = vEnd,
                totalDurationSec = if (vIsWarm) 400L else 1200L,
                iconAsset = if (vIsWarm) "vallis_warm.png" else "vallis_cold.png"
            )
        )
        val camExp = if (entratiExp > nowSec) entratiExp else cetusExp
        if (camExp > nowSec) {
            val vomeStart = camExp - 3000L
            val isFass = nowSec < vomeStart
            cycles.add(
                CycleStatus(
                    id = "cambion",
                    titleZh = "魔胎之境 (火卫二)",
                    stateZh = if (isFass) "Fass (活跃)" else "Vome (沉寂)",
                    isHighlight = !isFass,
                    expiryEpochSec = if (isFass) vomeStart else camExp,
                    totalDurationSec = if (isFass) 6000L else 3000L,
                    iconAsset = if (isFass) "fass.png" else "vome.png"
                )
            )
        }
        detCycles.firstOrNull { it.id == "duviri" }?.let { cycles.add(it) }

        // 2. ActiveMissions + VoidStorms -> Fissures
        val fissures = mutableListOf<FissureEntry>()
        val amArr = root.optJSONArray("ActiveMissions") ?: JSONArray()
        for (i in 0 until amArr.length()) {
            val am = amArr.optJSONObject(i) ?: continue
            val exp = extractOidDateEpochSec(am.optJSONObject("Expiry"))
            if (exp <= nowSec) continue
            val rawNode = am.optString("Node", "").trim()
            if (rawNode.isEmpty()) continue
            val mod = am.optString("Modifier", "").trim()
            val (tierEn, tierNum) = OFFICIAL_TIER_MAP[mod] ?: Pair(mod.ifBlank { "Lith" }, 1)
            val (nodeEn, defaultEnemy) = resolveOfficialNodeLabel(rawNode)
            val mTypeEn = mapOfficialMissionType(am.optString("MissionType", ""))
            val id = am.optJSONObject("_id")?.optString("\$oid", "am_$i") ?: "am_$i"
            fissures.add(
                FissureEntry(
                    id = id,
                    node = localizeNode(nodeEn, zh),
                    missionType = localizeMission(mTypeEn, zh),
                    tier = localizeTier(tierEn),
                    tierNum = tierNum,
                    enemy = localizeFaction(defaultEnemy, zh),
                    isSteelPath = am.optBoolean("Hard", false),
                    isStorm = false,
                    expiryEpochSec = exp
                )
            )
        }
        val vsArr = root.optJSONArray("VoidStorms") ?: JSONArray()
        for (i in 0 until vsArr.length()) {
            val vs = vsArr.optJSONObject(i) ?: continue
            val exp = extractOidDateEpochSec(vs.optJSONObject("Expiry"))
            if (exp <= nowSec) continue
            val rawNode = vs.optString("Node", "").trim()
            if (rawNode.isEmpty()) continue
            val mod = vs.optString("ActiveMissionTier", "").trim()
            val (tierEn, tierNum) = OFFICIAL_TIER_MAP[mod] ?: Pair(mod.ifBlank { "Lith" }, 1)
            val (nodeEn, defaultEnemy) = resolveOfficialNodeLabel(rawNode)
            val id = vs.optJSONObject("_id")?.optString("\$oid", "vs_$i") ?: "vs_$i"
            fissures.add(
                FissureEntry(
                    id = id,
                    node = localizeNode(nodeEn, zh),
                    missionType = localizeMission("Skirmish", zh),
                    tier = localizeTier(tierEn),
                    tierNum = tierNum,
                    enemy = localizeFaction(defaultEnemy.ifBlank { "Grineer" }, zh),
                    isSteelPath = false,
                    isStorm = true,
                    expiryEpochSec = exp
                )
            )
        }

        // 3. Sorties
        val sortie = root.optJSONArray("Sorties")?.optJSONObject(0)?.let { s0 ->
            val vars = s0.optJSONArray("Variants") ?: JSONArray()
            val stages = mutableListOf<SortieStage>()
            for (i in 0 until vars.length()) {
                val v = vars.optJSONObject(i) ?: continue
                val mt = mapOfficialMissionType(v.optString("missionType", ""))
                val rawMod = v.optString("modifierType", "")
                    .removePrefix("SORTIE_MODIFIER_")
                    .replace("_", " ")
                    .lowercase()
                    .split(" ")
                    .joinToString(" ") { w -> w.replaceFirstChar { it.uppercase() } }
                val (nodeEn, _) = resolveOfficialNodeLabel(v.optString("node", ""))
                stages.add(
                    SortieStage(
                        missionType = localizeMission(mt, zh),
                        modifier = localizeModifier(rawMod, zh),
                        node = localizeNode(nodeEn, zh)
                    )
                )
            }
            val rawBoss = s0.optString("Boss", "")
                .removePrefix("SORTIE_BOSS_")
                .replace("_", " ")
                .lowercase()
                .split(" ")
                .joinToString(" ") { w -> w.replaceFirstChar { it.uppercase() } }
            SortieInfo(
                boss = zh.bossZh[rawBoss] ?: zh.bossZh.entries.firstOrNull { it.key.equals(rawBoss, true) }?.value ?: rawBoss,
                faction = "",
                expiryEpochSec = extractOidDateEpochSec(s0.optJSONObject("Expiry")).takeIf { it > 0L } ?: (nowSec + 3600L),
                stages = stages
            )
        }

        // 4. LiteSorties (Archon Hunt)
        val archonHunt = root.optJSONArray("LiteSorties")?.optJSONObject(0)?.let { l0 ->
            val msArr = l0.optJSONArray("Missions") ?: JSONArray()
            val stages = mutableListOf<SortieStage>()
            for (i in 0 until msArr.length()) {
                val m = msArr.optJSONObject(i) ?: continue
                val mt = mapOfficialMissionType(m.optString("missionType", ""))
                val (nodeEn, _) = resolveOfficialNodeLabel(m.optString("node", ""))
                stages.add(
                    SortieStage(
                        missionType = localizeMission(mt, zh),
                        modifier = "",
                        node = localizeNode(nodeEn, zh)
                    )
                )
            }
            val rawBoss = l0.optString("Boss", "")
                .removePrefix("SORTIE_BOSS_")
                .replace("_", " ")
                .lowercase()
                .split(" ")
                .joinToString(" ") { w -> w.replaceFirstChar { it.uppercase() } }
            SortieInfo(
                boss = zh.bossZh[rawBoss] ?: zh.bossZh.entries.firstOrNull { it.key.equals(rawBoss, true) }?.value ?: rawBoss,
                faction = localizeFaction("Narmer", zh),
                expiryEpochSec = extractOidDateEpochSec(l0.optJSONObject("Expiry")).takeIf { it > 0L } ?: (nowSec + 3600L),
                stages = stages
            )
        }

        // 5. EndlessXpChoices (Duviri Circuit)
        val circuit = parseOfficialEndlessXpChoices(root.optJSONArray("EndlessXpChoices"), zh)

        // 6. Conquests (Deep Archimedea CT_LAB + Temporal Archimedea CT_HEX)
        val archimedeas = parseConquests(root.optJSONArray("Conquests"), nowSec, zh, archDict)

        // 7. VoidTraders (Baro Ki'Teer)
        val voidTrader = root.optJSONArray("VoidTraders")?.optJSONObject(0)?.let { vt0 ->
            val act = extractOidDateEpochSec(vt0.optJSONObject("Activation"))
            val exp = extractOidDateEpochSec(vt0.optJSONObject("Expiry"))
            val manifest = vt0.optJSONArray("Manifest") ?: JSONArray()
            val invItems = mutableListOf<VoidTraderItem>()
            for (i in 0 until manifest.length()) {
                val entry = manifest.optJSONObject(i) ?: continue
                val uid = entry.optString("ItemType", "").trim()
                if (uid.isEmpty()) continue
                val cleanName = cleanOfficialLotusName(uid)
                invItems.add(
                    resolveBaroItem(
                        rawName = cleanName,
                        ducats = entry.optInt("PrimePrice", 0),
                        credits = entry.optInt("RegularPrice", 0),
                        uniqueName = uid,
                        zh = zh,
                        baroCatalogJson = baroCatalogJson
                    )
                )
            }
            val (locEn, _) = resolveOfficialNodeLabel(vt0.optString("Node", ""))
            VoidTraderInfo(
                active = if (exp > 0L) nowSec in act until exp else invItems.isNotEmpty(),
                location = localizeNode(locEn, zh),
                startEpochSec = if (act > 0L) act else nowSec,
                endEpochSec = if (exp > 0L) exp else nowSec,
                inventoryCount = invItems.size,
                inventory = invItems
            )
        }

        // 8. Alerts
        val alerts = mutableListOf<AlertEntry>()
        val alArr = root.optJSONArray("Alerts") ?: JSONArray()
        for (i in 0 until alArr.length()) {
            val al = alArr.optJSONObject(i) ?: continue
            val exp = extractOidDateEpochSec(al.optJSONObject("Expiry"))
            if (exp > 0L && exp <= nowSec) continue
            val mi = al.optJSONObject("MissionInfo") ?: JSONObject()
            val mr = mi.optJSONObject("missionReward") ?: JSONObject()
            val rewParts = mutableListOf<String>()
            val items = mr.optJSONArray("items")
            if (items != null) {
                for (j in 0 until items.length()) {
                    val nm = cleanOfficialLotusName(items.optString(j, ""))
                    if (nm.isNotEmpty()) rewParts.add(localizeItemName(nm, zh))
                }
            }
            val counted = mr.optJSONArray("countedItems")
            if (counted != null) {
                for (j in 0 until counted.length()) {
                    val ci = counted.optJSONObject(j) ?: continue
                    val cnt = ci.optInt("ItemCount", 1)
                    val nm = localizeItemName(cleanOfficialLotusName(ci.optString("ItemType", "")), zh)
                    if (nm.isNotEmpty()) rewParts.add(if (cnt > 1) "$cnt × $nm" else nm)
                }
            }
            val cr = mr.optInt("credits", 0)
            if (rewParts.isEmpty() && cr > 0) rewParts.add("$cr 星币")
            val rewStr = rewParts.joinToString(" + ")
            val (nodeEn, _) = resolveOfficialNodeLabel(mi.optString("location", ""))
            alerts.add(
                AlertEntry(
                    id = al.optJSONObject("_id")?.optString("\$oid", "al_$i") ?: "al_$i",
                    titleZh = localizeEventDesc(al.optString("Tag", "警报任务"), zh),
                    missionTypeZh = localizeMission(mapOfficialMissionType(mi.optString("missionType", "")), zh),
                    nodeZh = localizeNode(nodeEn, zh),
                    factionZh = localizeFaction(mi.optString("faction", "").removePrefix("FC_"), zh),
                    rewardZh = rewStr,
                    expiryEpochSec = if (exp > 0L) exp else nowSec + 1800L,
                    iconAsset = resolveItemIconAsset(rewStr)
                )
            )
        }

        // 9. Invasions
        val invasions = mutableListOf<InvasionEntry>()
        val invArr = root.optJSONArray("Invasions") ?: JSONArray()
        for (i in 0 until invArr.length()) {
            val inv = invArr.optJSONObject(i) ?: continue
            if (inv.optBoolean("Completed", false)) continue
            val atkRew = extractOfficialInvasionReward(inv.optJSONObject("AttackerReward"), zh)
            val defRew = extractOfficialInvasionReward(inv.optJSONObject("DefenderReward"), zh)
            if (atkRew.isEmpty() && defRew.isEmpty()) continue
            val cnt = inv.optInt("Count", 0)
            val goal = max(1, inv.optInt("Goal", 1))
            val atkRaw = inv.optString("Faction", "")
            val defRaw = inv.optString("DefenderFaction", "")
            val vsInf = atkRaw.contains("INFESTATION", true) || defRaw.contains("INFESTATION", true)
            val comp = if (!vsInf) {
                ((cnt + goal).toDouble() / (2.0 * goal) * 100.0).coerceIn(0.0, 100.0)
            } else {
                (100.0 - kotlin.math.abs(cnt).toDouble() / goal * 100.0).coerceIn(0.0, 100.0)
            }
            val (nodeEn, _) = resolveOfficialNodeLabel(inv.optString("Node", ""))
            invasions.add(
                InvasionEntry(
                    id = inv.optJSONObject("_id")?.optString("\$oid", "inv_$i") ?: "inv_$i",
                    nodeZh = localizeNode(nodeEn, zh),
                    descZh = localizeEventDesc(cleanOfficialLotusName(inv.optString("LocTag", "")), zh),
                    attackerFactionZh = localizeFaction(atkRaw.removePrefix("FC_"), zh),
                    attackerRewardZh = atkRew,
                    defenderFactionZh = localizeFaction(defRaw.removePrefix("FC_"), zh),
                    defenderRewardZh = defRew,
                    completionPct = comp,
                    attackerIcon = resolveItemIconAsset(atkRew),
                    defenderIcon = resolveItemIconAsset(defRew)
                )
            )
        }

        val (defaultCoda, defaultTenet) = buildCodaAndTenetRotations(null, nowSec)
        return WorldStateSnapshot(
            fetchedAtEpochSec = nowSec,
            cycles = cycles.ifEmpty { computeDeterministicCycles(nowSec) },
            fissures = fissures.sortedWith(compareBy<FissureEntry> { it.isStorm }.thenBy { it.isSteelPath }.thenBy { it.tierNum }.thenBy { it.expiryEpochSec }),
            sortie = sortie,
            archonHunt = archonHunt,
            circuit = circuit,
            archimedeas = archimedeas,
            calendar = null,
            events = emptyList(),
            alerts = alerts,
            invasions = invasions,
            kuvaMissions = emptyList(),
            voidTrader = voidTrader,
            steelPathReward = null,
            codaRotation = defaultCoda,
            tenetRotation = defaultTenet,
            sourceName = sourceLabel
        )
    }

    /**
     * Parses DE official `Conquests` array into Deep Archimedea (`CT_LAB`) and Temporal Archimedea (`CT_HEX`).
     */
    fun parseConquests(
        arr: JSONArray?,
        nowSec: Long = Instant.now().epochSecond,
        zh: WorldStateZhDict = WorldStateZhDict(),
        archDict: Map<String, ArchimedeaEntry> = emptyMap()
    ): List<ArchimedeaInfo> {
        if (arr == null) return emptyList()
        val byKind = LinkedHashMap<String, ArchimedeaInfo>()
        for (i in 0 until arr.length()) {
            val cq = arr.optJSONObject(i) ?: continue
            val exp = extractOidDateEpochSec(cq.optJSONObject("Expiry")).takeIf { it > 0L } ?: (nowSec + 3600L)
            if (exp < nowSec) continue
            val rawType = cq.optString("Type", "").replace(" ", "").uppercase()
            if (rawType.isEmpty()) continue
            val titleZh = when (rawType) {
                "CT_LAB" -> "深层科研 · 解剖圣所"
                "CT_HEX" -> "时光科研 · 1999 霍瓦尼亚"
                else -> "每周科研 ($rawType)"
            }
            val stages = mutableListOf<ArchimedeaStage>()
            val msArr = cq.optJSONArray("Missions") ?: JSONArray()
            for (j in 0 until msArr.length()) {
                val ms = msArr.optJSONObject(j) ?: continue
                var mType = mapOfficialMissionType(ms.optString("missionType", ""))
                if (rawType == "CT_LAB" && mType.equals("Defense", true)) mType = "Mirror Defense"
                val diffs = ms.optJSONArray("difficulties") ?: JSONArray()
                var normDiff: JSONObject? = null
                var hardDiff: JSONObject? = null
                for (dIdx in 0 until diffs.length()) {
                    val dObj = diffs.optJSONObject(dIdx) ?: continue
                    when (dObj.optString("type", "").trim().uppercase()) {
                        "CD_NORMAL" -> normDiff = dObj
                        "CD_HARD" -> hardDiff = dObj
                    }
                }
                val devKey = normDiff?.optString("deviation", "").orEmpty().ifBlank {
                    hardDiff?.optString("deviation", "").orEmpty()
                }.trim()
                val dev = if (devKey.isNotEmpty()) {
                    localizeArchModKey(devKey, archDict, isHard = false)
                } else null

                val normRisks = mutableListOf<String>()
                normDiff?.optJSONArray("risks")?.let { ra ->
                    for (k in 0 until ra.length()) {
                        val rk = ra.optString(k, "").trim()
                        if (rk.isNotEmpty()) normRisks.add(rk)
                    }
                }
                val hardRisks = mutableListOf<String>()
                hardDiff?.optJSONArray("risks")?.let { ra ->
                    for (k in 0 until ra.length()) {
                        val rk = ra.optString(k, "").trim()
                        if (rk.isNotEmpty()) hardRisks.add(rk)
                    }
                }
                val normSet = normRisks.toSet()
                val seenRisks = HashSet<String>()
                val risks = mutableListOf<ArchimedeaModItem>()
                for (rk in normRisks) {
                    if (seenRisks.add(rk)) risks.add(localizeArchModKey(rk, archDict, isHard = false))
                }
                for (rk in hardRisks) {
                    if (seenRisks.add(rk)) risks.add(localizeArchModKey(rk, archDict, isHard = rk !in normSet))
                }
                stages.add(ArchimedeaStage(localizeMission(mType, zh), dev, risks))
            }
            val pmods = mutableListOf<ArchimedeaModItem>()
            val varsArr = cq.optJSONArray("Variables") ?: JSONArray()
            for (j in 0 until varsArr.length()) {
                val vk = varsArr.optString(j, "").trim()
                if (vk.isNotEmpty()) pmods.add(localizeArchModKey(vk, archDict, isHard = false))
            }
            if ((stages.isNotEmpty() || pmods.isNotEmpty()) && !byKind.containsKey(rawType)) {
                byKind[rawType] = ArchimedeaInfo(rawType, titleZh, exp, stages, pmods)
            }
        }
        return byKind.values.toList()
    }

    private fun localizeArchModKey(
        key: String,
        archDict: Map<String, ArchimedeaEntry>,
        isHard: Boolean
    ): ArchimedeaModItem {
        val hit = archDict[key] ?: archDict.entries.firstOrNull { it.key.equals(key, true) }?.value
        return ArchimedeaModItem(
            nameZh = hit?.nameZh?.ifEmpty { key } ?: key,
            descZh = hit?.descZh.orEmpty(),
            isHard = isHard
        )
    }

    private fun parseOfficialEndlessXpChoices(arr: JSONArray?, zh: WorldStateZhDict): CircuitInfo? {
        if (arr == null || arr.length() == 0) return null
        val norm = mutableListOf<CircuitEntry>()
        val sp = mutableListOf<CircuitEntry>()
        for (i in 0 until arr.length()) {
            val grp = arr.optJSONObject(i) ?: continue
            val cat = grp.optString("Category", "").lowercase()
            val choices = grp.optJSONArray("Choices") ?: continue
            for (j in 0 until choices.length()) {
                val raw = choices.optString(j, "").trim()
                if (raw.isEmpty()) continue
                val keyNorm = raw.lowercase().replace(Regex("""[^a-z0-9]"""), "")
                if (cat.contains("normal")) {
                    val nameZh = zh.warframeZh[raw] ?: zh.warframeZh.entries.firstOrNull { it.key.equals(raw, true) }?.value ?: raw
                    val score = zh.warframeFarmScore[raw] ?: zh.warframeFarmScore.entries.firstOrNull { it.key.equals(raw, true) }?.value ?: 50
                    norm.add(CircuitEntry(nameZh, score))
                } else if (cat.contains("hard")) {
                    val nameZh = zh.circuitIncarnonZh[keyNorm]
                        ?: zh.circuitIncarnonZh.entries.firstOrNull { it.key.equals(keyNorm, true) }?.value
                        ?: CIRCUIT_INCARNON_ZH_FALLBACK[keyNorm]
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

    /**
     * Resolves a Baro Ki'Teer inventory item using `data/baro_catalog.json`
     * (`en_overrides`, `zh_overrides`, `category_overrides`, `recommendations`).
     */
    fun resolveBaroItem(
        rawName: String,
        ducats: Int,
        credits: Int,
        uniqueName: String = "",
        zh: WorldStateZhDict = WorldStateZhDict(),
        baroCatalogJson: JSONObject? = null
    ): VoidTraderItem {
        val clean = rawName.trim()
        val low = clean.lowercase()
        val enOv = baroCatalogJson?.optJSONObject("en_overrides")
        val zhOv = baroCatalogJson?.optJSONObject("zh_overrides")
        val catOv = baroCatalogJson?.optJSONObject("category_overrides")
        val recs = baroCatalogJson?.optJSONObject("recommendations")

        val canonicalEn = enOv?.optString(low, "").orEmpty().trim().ifEmpty { clean }
        val canonLow = canonicalEn.lowercase()

        val itemZh = zhOv?.optString(low, "").orEmpty().trim()
            .ifEmpty { zhOv?.optString(canonLow, "").orEmpty().trim() }
            .ifEmpty {
                val mRel = BARO_RELIC_RE.matchEntire(canonicalEn) ?: BARO_RELIC_RE.matchEntire(clean)
                if (mRel != null) {
                    val eraZh = localizeTier(mRel.groupValues[1])
                    val code = mRel.groupValues[2].uppercase()
                    "$eraZh $code 遗物"
                } else {
                    localizeItemName(canonicalEn, zh)
                }
            }

        val category = catOv?.optString(low, "").orEmpty().trim()
            .ifEmpty { catOv?.optString(canonLow, "").orEmpty().trim() }
            .ifEmpty {
                when {
                    BARO_COSMETIC_KEYWORDS.any { canonLow.contains(it) || low.contains(it) } -> "cosmetic"
                    BARO_RELIC_RE.matches(canonicalEn) || BARO_UTILITY_KEYWORDS.any { canonLow.contains(it) } -> "utility"
                    canonLow.startsWith("primed ") -> "mod"
                    BARO_WEAPON_TOKENS.any { canonLow.contains(it) } -> "weapon"
                    else -> "cosmetic"
                }
            }

        val recObj = recs?.optJSONObject(canonLow) ?: recs?.optJSONObject(low)
        val rating: String
        val reasonZh: String
        if (recObj != null) {
            rating = when (recObj.optString("tier", "").trim().lowercase()) {
                "must_buy" -> "必买"
                "recommended" -> "推荐"
                "avoid" -> "避坑"
                else -> ""
            }
            reasonZh = recObj.optString("reason_zh", "").trim()
        } else if (BARO_FACTION_PRIMED_RE.containsMatchIn(canonLow)) {
            rating = "推荐"
            reasonZh = "派系歧视 Prime 卡，独立乘区增伤，高波/后期配装强力推荐"
        } else {
            rating = ""
            reasonZh = ""
        }

        return VoidTraderItem(
            itemEn = canonicalEn,
            itemZh = itemZh,
            ducats = ducats,
            credits = credits,
            uniqueName = uniqueName,
            rating = rating,
            category = category,
            reasonZh = reasonZh
        )
    }

    private fun extractOidDateEpochSec(obj: JSONObject?): Long {
        if (obj == null) return 0L
        val numLong = obj.optJSONObject("\$date")?.optString("\$numberLong", "")?.toLongOrNull() ?: return 0L
        return numLong / 1000L
    }

    private fun mapOfficialMissionType(raw: String): String {
        val mt = raw.trim()
        if (mt.isEmpty()) return ""
        OFFICIAL_MISSION_TYPE_MAP[mt.uppercase()]?.let { return it }
        val cleaned = if (mt.startsWith("MT_", ignoreCase = true)) mt.substring(3) else mt
        return cleaned.replace("_", " ").lowercase().split(" ")
            .joinToString(" ") { w -> w.replaceFirstChar { it.uppercase() } }
    }

    private fun resolveOfficialNodeLabel(rawNode: String): Pair<String, String> {
        val code = rawNode.trim()
        TAU_NODE_OVERRIDES[code]?.let { return it }
        return Pair(code, "")
    }

    private fun cleanOfficialLotusName(rawPath: String): String {
        val s = rawPath.trim()
        if (s.isEmpty()) return ""
        val tail = s.substringAfterLast('/')
        return when (tail.lowercase()) {
            "energycomponent" -> "Fieldron"
            "chemcomponent" -> "Detonite Injector"
            "biocomponent" -> "Mutagen Mass"
            "orokincatalystblueprint" -> "Orokin Catalyst Blueprint"
            "orokinreactorblueprint" -> "Orokin Reactor Blueprint"
            "formablueprint" -> "Forma Blueprint"
            else -> tail.replace(Regex("""(?<=[a-z])(?=[A-Z])"""), " ").trim()
        }
    }

    private fun extractOfficialInvasionReward(rewObj: JSONObject?, zh: WorldStateZhDict): String {
        if (rewObj == null) return ""
        val parts = mutableListOf<String>()
        val counted = rewObj.optJSONArray("countedItems")
        if (counted != null) {
            for (i in 0 until counted.length()) {
                val ci = counted.optJSONObject(i) ?: continue
                val cnt = ci.optInt("ItemCount", 1)
                val nm = localizeItemName(cleanOfficialLotusName(ci.optString("ItemType", "")), zh)
                if (nm.isNotEmpty()) parts.add(if (cnt > 1) "$cnt × $nm" else nm)
            }
        }
        return parts.joinToString(" + ")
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
                        ?: CIRCUIT_INCARNON_ZH_FALLBACK[keyNorm]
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
                        val locR = localizeCalendarReward(rawR, zh)
                        evs.add(
                            CalendarEventEntry(
                                eventType = "大奖奖励",
                                titleZh = locR,
                                descZh = "",
                                iconAsset = resolveItemIconAsset("$locR $rawR")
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
            yearIteration = calObj.optInt("yearIteration", 0),
            days = days,
            expiryEpochSec = parseIsoEpoch(calObj.optString("expiry", ""), 0L)
        )
    }

    private fun localizeCalendarReward(raw: String, zh: WorldStateZhDict): String {
        val txt = raw.trim()
        if (txt.isEmpty()) return txt
        val low = txt.lowercase()
        zh.calendarRewardZh[txt]?.let { return it }
        zh.calendarRewardZh[low]?.let { return it }
        zh.calendarRewardZh.entries.firstOrNull { it.key.equals(txt, true) }?.let { return it.value }
        val extraMap = mapOf(
            "exilus adapter" to "战甲特殊功能器",
            "exilus adapter blueprint" to "战甲特殊功能器蓝图",
            "archon crystal red" to "深红执刑官源力石",
            "archon crystal yellow" to "琥珀执刑官源力石",
            "archon crystal blue" to "蔚蓝执刑官源力石",
            "archon crystal green" to "翠绿执刑官源力石",
            "archon crystal orange" to "黄玉执刑官源力石",
            "archon crystal violet" to "紫晶执刑官源力石",
            "archon crystal purple" to "紫晶执刑官源力石",
            "archon crystal red mythic" to "陶融深红执刑官源力石",
            "archon crystal yellow mythic" to "陶融琥珀执刑官源力石",
            "archon crystal blue mythic" to "陶融蔚蓝执刑官源力石",
            "archon crystal green mythic" to "陶融翠绿执刑官源力石",
            "archon crystal orange mythic" to "陶融黄玉执刑官源力石",
            "archon crystal violet mythic" to "陶融紫晶执刑官源力石",
            "archon crystal purple mythic" to "陶融紫晶执刑官源力石",
            "riven" to "未开裂罅 Mod",
            "riven mod" to "裂罅 Mod",
            "riven pack" to "裂罅 Mod 包",
            "riven cipher" to "裂罅破解器",
            "veiled riven cipher" to "裂罅破解器",
            "vosfor" to "荧尘",
            "vosfor cache" to "荧尘储藏箱",
            "vosfor pack" to "荧尘储藏箱"
        )
        extraMap[low]?.let { return it }
        Regex("^([\\d,]+)\\s*x?\\s+kuva$").matchEntire(low)?.let { return "${it.groupValues[1]} 赤毒" }
        Regex("^([\\d,]+)\\s*x?\\s+endo$").matchEntire(low)?.let { return "${it.groupValues[1]} 内融核心" }
        Regex("^([\\d,]+)\\s*x?\\s+vosfor$").matchEntire(low)?.let { return "${it.groupValues[1]} 荧尘" }
        Regex("^([\\d,]+)\\s*x?\\s+credits$").matchEntire(low)?.let { return "${it.groupValues[1]} 星币" }
        return localizeItemName(txt, zh)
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
            t.contains("深红") || t.contains("赤红") || t.contains("crimson") || t.contains("crystal red") -> "shard_crimson.png"
            t.contains("琥珀") || t.contains("amber") || t.contains("crystal yellow") -> "shard_amber.png"
            t.contains("蔚蓝") || t.contains("azure") || t.contains("crystal blue") -> "shard_azure.png"
            t.contains("翠绿") || t.contains("emerald") || t.contains("crystal green") -> "shard_emerald.png"
            t.contains("黄玉") || t.contains("topaz") || t.contains("crystal orange") -> "shard_topaz.png"
            t.contains("紫晶") || t.contains("violet") || t.contains("crystal purple") -> "shard_violet.png"
            t.contains("源力石") || t.contains("shard") -> "shard_crimson.png"
            t.contains("近战赋能槽") || t.contains("melee arcane") -> "adapter_melee_arcane.png"
            t.contains("主要武器赋能槽") || t.contains("主要赋能槽") || t.contains("primary arcane") -> "adapter_primary_arcane.png"
            t.contains("次要武器赋能槽") || t.contains("次要赋能槽") || t.contains("secondary arcane") -> "adapter_secondary_arcane.png"
            t.contains("战甲特殊功能") || t.contains("exilus warframe") || t.contains("exilus adapter") -> "adapter_exilus_warframe.png"
            t.contains("武器特殊功能") || t.contains("exilus weapon") -> "adapter_exilus_weapon.png"
            t.contains("赋能") || t.contains("arcane") || t.contains("荧尘") || t.contains("vosfor") -> "arcane_icon.png"
            t.contains("内融核心") || t.contains("endo") -> "endo.png"
            t.contains("mod 掉落") || t.contains("mod drop") -> "booster_mod_drop.png"
            t.contains("资源掉落") || t.contains("resource drop") -> "booster_resource_drop.png"
            t.contains("星币") && t.contains("加成") -> "booster_credit.png"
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
