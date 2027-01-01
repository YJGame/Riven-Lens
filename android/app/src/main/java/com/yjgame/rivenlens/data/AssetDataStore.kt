package com.yjgame.rivenlens.data

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.InputStream
import java.util.concurrent.ConcurrentHashMap

data class RivenWeaponInfo(
    val zhName: String,
    val enName: String,
    val slug: String,
    val rivenClass: String,
    val weaponGroup: String,
    val weaponType: String,
    val isCompanion: Boolean,
    val isCanonicalRiven: Boolean,
    val disposition: Double,
    val variants: List<WeaponVariant> = emptyList()
)

data class WeaponVariant(
    val zhName: String,
    val enName: String,
    val slug: String,
    val disposition: Double
)

data class RivenAttributeDef(
    val slug: String,
    val zhName: String,
    val enName: String,
    val unit: String?,
    val exclusiveTo: Set<String>,
    val positiveOnly: Boolean,
    val negativeOnly: Boolean,
    val baseValues: Map<String, Double>
)

data class RecommendedTier(
    val positives: List<String>,
    val negatives: List<String>,
    val source: String
)

data class PrimePriceItem(
    val itemId: String,
    val slug: String,
    val zhName: String,
    val enName: String,
    val platPrice: Double,
    val ducats: Int,
    val volume: Int,
    val vaulted: Boolean
)

data class WmDictItem(
    val id: String,
    val slug: String,
    val enName: String,
    val zhName: String,
    val maxRank: Int
)

data class OptimizerMod(
    val id: String,
    val nameZh: String,
    val nameEn: String,
    val exclusiveGroup: String,
    val compatWeapon: String,
    val optimizerCore: Boolean,
    val damage: Double,
    val multishot: Double,
    val critChance: Double,
    val critDamage: Double,
    val fireRate: Double,
    val statusChance: Double,
    val elemental: Double,
    val faction: Double,
    val category: String
)

data class OptimizerArcane(
    val id: String,
    val nameZh: String,
    val nameEn: String,
    val optimizerCore: Boolean,
    val damage: Double,
    val multishot: Double,
    val critDamage: Double,
    val critChance: Double,
    val weakpoint: Double
)

data class OptimizerWeaponBase(
    val slug: String,
    val baseDamage: Double,
    val fireRate: Double,
    val multishot: Double,
    val rangeM: Double
)

data class ArbitrationNodeMeta(
    val nodeCode: String,
    val nodeEn: String,
    val nodeZh: String,
    val planetEn: String,
    val planetZh: String,
    val missionType: String,
    val faction: String,
    val tier: String,
    val isDarkSector: Boolean,
    val reasonZh: String,
    val reasonEn: String
)

data class ArchimedeaEntry(
    val nameZh: String,
    val descZh: String,
    val nameEn: String,
    val descEn: String
)

data class WorldStateZhDict(
    val missionTypeZh: Map<String, String> = emptyMap(),
    val planetZh: Map<String, String> = emptyMap(),
    val modifierZh: Map<String, String> = emptyMap(),
    val factionZh: Map<String, String> = emptyMap(),
    val bossZh: Map<String, String> = emptyMap(),
    val eventDescZh: Map<String, String> = emptyMap(),
    val itemExactZh: Map<String, String> = emptyMap(),
    val relayNodeZh: Map<String, String> = emptyMap(),
    val warframeZh: Map<String, String> = emptyMap(),
    val warframeFarmScore: Map<String, Int> = emptyMap(),
    val circuitIncarnonZh: Map<String, String> = emptyMap(),
    val incarnonPopScore: Map<String, Int> = emptyMap(),
    val calendarSeasonZh: Map<String, String> = emptyMap(),
    val calendarRewardZh: Map<String, String> = emptyMap()
)

class AssetDataStore private constructor(
    private val assetOpener: (String) -> InputStream,
    weapons: Map<String, RivenWeaponInfo>,
    weaponAliases: Map<String, String>,
    attributes: Map<String, RivenAttributeDef>,
    comboMultipliers: Map<String, Pair<Double, Double>>,
    recommendedTiers: Map<String, RecommendedTier>,
    primePrices: List<PrimePriceItem>,
    wmItems: List<WmDictItem>,
    wmItemsBySlug: Map<String, WmDictItem>,
    optimizerMods: Map<String, List<OptimizerMod>>,
    optimizerArcanes: Map<String, List<OptimizerArcane>>,
    optimizerWeapons: Map<String, OptimizerWeaponBase> = emptyMap(),
    arbitrationNodes: Map<String, ArbitrationNodeMeta>,
    archimedeaDict: Map<String, ArchimedeaEntry>,
    worldStateZh: WorldStateZhDict = WorldStateZhDict()
) {
    @Volatile var weapons: Map<String, RivenWeaponInfo> = weapons
        private set
    @Volatile var weaponAliases: Map<String, String> = weaponAliases
        private set
    @Volatile var attributes: Map<String, RivenAttributeDef> = attributes
        private set
    @Volatile var comboMultipliers: Map<String, Pair<Double, Double>> = comboMultipliers
        private set
    @Volatile var recommendedTiers: Map<String, RecommendedTier> = recommendedTiers
        private set
    @Volatile var primePrices: List<PrimePriceItem> = primePrices
        private set
    @Volatile var wmItems: List<WmDictItem> = wmItems
        private set
    @Volatile var wmItemsBySlug: Map<String, WmDictItem> = wmItemsBySlug
        private set
    @Volatile var optimizerMods: Map<String, List<OptimizerMod>> = optimizerMods
        private set
    @Volatile var optimizerArcanes: Map<String, List<OptimizerArcane>> = optimizerArcanes
        private set
    @Volatile var optimizerWeapons: Map<String, OptimizerWeaponBase> = optimizerWeapons
        private set
    @Volatile var arbitrationNodes: Map<String, ArbitrationNodeMeta> = arbitrationNodes
        private set
    @Volatile var archimedeaDict: Map<String, ArchimedeaEntry> = archimedeaDict
        private set
    @Volatile var worldStateZh: WorldStateZhDict = worldStateZh
        private set

    private val rawJsonCache = ConcurrentHashMap<String, String>()
    @Volatile
    private var cachedCanonicalWeapons: List<RivenWeaponInfo>? = null

    val canonicalWeapons: List<RivenWeaponInfo>
        get() = cachedCanonicalWeapons ?: weapons.values
            .filter { it.isCanonicalRiven }
            .sortedBy { it.zhName }
            .also { cachedCanonicalWeapons = it }

    /**
     * Clears all in-memory caches and reloads parsed core dictionaries from disk/assets,
     * so hot-updated files in filesDir/hot_data/ take effect immediately without restart.
     */
    fun reloadAll() {
        synchronized(this) {
            rawJsonCache.clear()
            cachedCanonicalWeapons = null
            val reloaded = parseCore(assetOpener)
            weapons = reloaded.weapons
            weaponAliases = reloaded.weaponAliases
            attributes = reloaded.attributes
            comboMultipliers = reloaded.comboMultipliers
            recommendedTiers = reloaded.recommendedTiers
            primePrices = reloaded.primePrices
            wmItems = reloaded.wmItems
            wmItemsBySlug = reloaded.wmItemsBySlug
            optimizerMods = reloaded.optimizerMods
            optimizerArcanes = reloaded.optimizerArcanes
            optimizerWeapons = reloaded.optimizerWeapons
            arbitrationNodes = reloaded.arbitrationNodes
            archimedeaDict = reloaded.archimedeaDict
            worldStateZh = reloaded.worldStateZh
        }
    }

    /**
     * Reads raw text for an asset under `data/` (checking hot_data override first) with in-memory caching.
     * Accepts either `"baro_catalog.json"` or `"data/baro_catalog.json"`.
     */
    fun loadAssetText(assetPath: String): String {
        val normalized = if (assetPath.startsWith("data/")) assetPath else "data/$assetPath"
        return rawJsonCache.getOrPut(normalized) {
            assetOpener(normalized).bufferedReader(Charsets.UTF_8).use { it.readText() }
        }
    }

    fun loadBaroCatalogJson(): String = loadAssetText("data/baro_catalog.json")
    fun loadBuildRulesJson(): String = loadAssetText("data/build_rules.json")
    fun loadIncarnonEvolutionsJson(): String = loadAssetText("data/incarnon_evolutions.json")
    fun loadModStatsJson(): String = loadAssetText("data/mod_stats.json")
    fun loadArcanesCatalogJson(): String = loadAssetText("data/arcanes_catalog.json")
    fun loadResourcesWikiJson(): String = loadAssetText("data/resources_wiki.json")
    fun loadRelicOverridesJson(): String = loadAssetText("data/relic_overrides.json")
    fun loadFrameTemplatesJson(): String = loadAssetText("data/companion_and_frame_templates.json")
    fun loadModsWikiJson(): String = loadAssetText("data/mods.json")
    fun loadGearWikiJson(): String = loadAssetText("data/gear.json")
    fun loadRelicsCatalogJson(): String = loadAssetText("data/relics.json")

    private class ParsedCore(
        val weapons: Map<String, RivenWeaponInfo>,
        val weaponAliases: Map<String, String>,
        val attributes: Map<String, RivenAttributeDef>,
        val comboMultipliers: Map<String, Pair<Double, Double>>,
        val recommendedTiers: Map<String, RecommendedTier>,
        val primePrices: List<PrimePriceItem>,
        val wmItems: List<WmDictItem>,
        val wmItemsBySlug: Map<String, WmDictItem>,
        val optimizerMods: Map<String, List<OptimizerMod>>,
        val optimizerArcanes: Map<String, List<OptimizerArcane>>,
        val optimizerWeapons: Map<String, OptimizerWeaponBase>,
        val arbitrationNodes: Map<String, ArbitrationNodeMeta>,
        val archimedeaDict: Map<String, ArchimedeaEntry>,
        val worldStateZh: WorldStateZhDict
    )

    companion object {
        @Volatile
        private var instance: AssetDataStore? = null

        fun getInstance(context: Context): AssetDataStore {
            return instance ?: synchronized(this) {
                instance ?: run {
                    val appContext = context.applicationContext
                    val opener: (String) -> InputStream = { assetPath ->
                        val normalized = if (assetPath.startsWith("data/")) assetPath else "data/$assetPath"
                        val hotFile = File(appContext.filesDir, "hot_data/$normalized")
                        if (hotFile.isFile && hotFile.length() > 0L) {
                            hotFile.inputStream()
                        } else {
                            appContext.assets.open(normalized)
                        }
                    }
                    loadFromProvider(opener)
                }.also { instance = it }
            }
        }

        /** Pure JVM loader for unit tests without Android Context. */
        fun loadFromDirectory(dir: File): AssetDataStore {
            val opener: (String) -> InputStream = { assetPath ->
                val fileName = assetPath.removePrefix("data/")
                File(dir, fileName).inputStream()
            }
            return loadFromProvider(opener)
        }

        private fun loadFromProvider(opener: (String) -> InputStream): AssetDataStore {
            val core = parseCore(opener)
            return AssetDataStore(
                assetOpener = opener,
                weapons = core.weapons,
                weaponAliases = core.weaponAliases,
                attributes = core.attributes,
                comboMultipliers = core.comboMultipliers,
                recommendedTiers = core.recommendedTiers,
                primePrices = core.primePrices,
                wmItems = core.wmItems,
                wmItemsBySlug = core.wmItemsBySlug,
                optimizerMods = core.optimizerMods,
                optimizerArcanes = core.optimizerArcanes,
                optimizerWeapons = core.optimizerWeapons,
                arbitrationNodes = core.arbitrationNodes,
                archimedeaDict = core.archimedeaDict,
                worldStateZh = core.worldStateZh
            )
        }

        private fun parseCore(opener: (String) -> InputStream): ParsedCore {
            fun readJsonObj(name: String): JSONObject =
                opener("data/$name").bufferedReader(Charsets.UTF_8).use { JSONObject(it.readText()) }

            // 1. weapons_riven.json
            val weaponsRoot = readJsonObj("weapons_riven.json")
            val aliasesObj = weaponsRoot.optJSONObject("aliases") ?: JSONObject()
            val aliases = mutableMapOf<String, String>()
            aliasesObj.keys().forEach { k -> aliases[k] = aliasesObj.optString(k) }

            val weaponsObj = weaponsRoot.optJSONObject("weapons") ?: JSONObject()
            val weaponsMap = mutableMapOf<String, RivenWeaponInfo>()
            weaponsObj.keys().forEach { zh ->
                val o = weaponsObj.getJSONObject(zh)
                val variantsArr = o.optJSONArray("variants") ?: JSONArray()
                val variants = mutableListOf<WeaponVariant>()
                for (i in 0 until variantsArr.length()) {
                    val v = variantsArr.optJSONObject(i) ?: continue
                    variants.add(
                        WeaponVariant(
                            zhName = v.optString("zh_name", zh),
                            enName = v.optString("en_name", ""),
                            slug = v.optString("slug", ""),
                            disposition = v.optDouble("disposition", o.optDouble("disposition", 1.0))
                        )
                    )
                }
                weaponsMap[zh] = RivenWeaponInfo(
                    zhName = zh,
                    enName = o.optString("en_name", zh),
                    slug = o.optString("slug", ""),
                    rivenClass = o.optString("riven_class", "rifle"),
                    weaponGroup = o.optString("weapon_group", "primary"),
                    weaponType = o.optString("weapon_type", "Rifle"),
                    isCompanion = o.optBoolean("is_companion", false),
                    isCanonicalRiven = o.optBoolean("is_canonical_riven", true),
                    disposition = o.optDouble("disposition", 1.0),
                    variants = variants
                )
            }

            // 2. riven_attributes.json
            val attrRoot = readJsonObj("riven_attributes.json")
            val comboObj = attrRoot.optJSONObject("combo_multipliers") ?: JSONObject()
            val comboMap = mutableMapOf<String, Pair<Double, Double>>()
            comboObj.keys().forEach { k ->
                val c = comboObj.optJSONObject(k)
                if (c != null) {
                    comboMap[k] = Pair(c.optDouble("pos", 1.0), c.optDouble("neg", 0.0))
                }
            }
            if (comboMap.isEmpty()) {
                comboMap["2p0n"] = Pair(0.99, 0.0)
                comboMap["2p1n"] = Pair(1.2375, 0.495)
                comboMap["3p0n"] = Pair(0.75, 0.0)
                comboMap["3p1n"] = Pair(0.9375, 0.75)
            }

            val attrsObj = attrRoot.optJSONObject("attributes") ?: JSONObject()
            val attrsMap = mutableMapOf<String, RivenAttributeDef>()
            attrsObj.keys().forEach { slug ->
                val o = attrsObj.getJSONObject(slug)
                val excl = mutableSetOf<String>()
                val exclArr = o.optJSONArray("exclusive_to")
                if (exclArr != null) {
                    for (i in 0 until exclArr.length()) excl.add(exclArr.optString(i))
                }
                val baseVals = mutableMapOf<String, Double>()
                val bvObj = o.optJSONObject("base_values")
                bvObj?.keys()?.forEach { cls -> baseVals[cls] = bvObj.optDouble(cls, 0.0) }
                attrsMap[slug] = RivenAttributeDef(
                    slug = slug,
                    zhName = o.optString("zh_name", slug),
                    enName = o.optString("en_name", slug),
                    unit = if (o.isNull("unit")) null else o.optString("unit"),
                    exclusiveTo = excl,
                    positiveOnly = o.optBoolean("positive_only", false),
                    negativeOnly = o.optBoolean("negative_only", false),
                    baseValues = baseVals
                )
            }

            // 3. recommended_tiers.json
            val tiersRoot = readJsonObj("recommended_tiers.json")
            val tiersWeapons = tiersRoot.optJSONObject("weapons") ?: JSONObject()
            val tiersMap = mutableMapOf<String, RecommendedTier>()
            tiersWeapons.keys().forEach { k ->
                val o = tiersWeapons.optJSONObject(k) ?: return@forEach
                val posList = mutableListOf<String>()
                val negList = mutableListOf<String>()
                o.optJSONArray("positives")?.let { a -> for (i in 0 until a.length()) posList.add(a.optString(i)) }
                o.optJSONArray("negatives")?.let { a -> for (i in 0 until a.length()) negList.add(a.optString(i)) }
                tiersMap[k] = RecommendedTier(posList, negList, o.optString("source", "builtin"))
            }

            // 4. prime_prices.json
            val primeRoot = readJsonObj("prime_prices.json")
            val primeArr = primeRoot.optJSONArray("items") ?: JSONArray()
            val primeList = ArrayList<PrimePriceItem>(primeArr.length())
            for (i in 0 until primeArr.length()) {
                val o = primeArr.optJSONObject(i) ?: continue
                primeList.add(
                    PrimePriceItem(
                        itemId = o.optString("item_id", ""),
                        slug = o.optString("slug", ""),
                        zhName = o.optString("zh_name", ""),
                        enName = o.optString("en_name", ""),
                        platPrice = o.optDouble("plat_price", 0.0),
                        ducats = o.optInt("ducats", 0),
                        volume = o.optInt("volume", 0),
                        vaulted = o.optBoolean("vaulted", false)
                    )
                )
            }

            // 5. wm_items_dict.json
            val wmRoot = readJsonObj("wm_items_dict.json")
            val wmArr = wmRoot.optJSONArray("items") ?: JSONArray()
            val wmList = ArrayList<WmDictItem>(wmArr.length())
            val wmBySlug = HashMap<String, WmDictItem>(wmArr.length())
            for (i in 0 until wmArr.length()) {
                val row = wmArr.optJSONArray(i) ?: continue
                if (row.length() < 4) continue
                val item = WmDictItem(
                    id = row.optString(0, ""),
                    slug = row.optString(1, ""),
                    enName = row.optString(2, ""),
                    zhName = row.optString(3, ""),
                    maxRank = if (row.length() >= 5) row.optInt(4, 0) else 0
                )
                wmList.add(item)
                wmBySlug[item.slug] = item
            }

            // 6. optimizer_catalog.json
            val optRoot = readJsonObj("optimizer_catalog.json")
            val modsRoot = optRoot.optJSONObject("mods") ?: JSONObject()
            val optMods = mutableMapOf<String, List<OptimizerMod>>()
            modsRoot.keys().forEach { cls ->
                val arr = modsRoot.optJSONArray(cls) ?: return@forEach
                val list = mutableListOf<OptimizerMod>()
                for (i in 0 until arr.length()) {
                    val m = arr.optJSONObject(i) ?: continue
                    val elem = m.optDouble("heat", 0.0) + m.optDouble("cold", 0.0) +
                        m.optDouble("electricity", 0.0) + m.optDouble("toxin", 0.0) +
                        m.optDouble("elemental", 0.0)
                    list.add(
                        OptimizerMod(
                            id = m.optString("id", ""),
                            nameZh = m.optString("name_zh", m.optString("name_en", "")),
                            nameEn = m.optString("name_en", ""),
                            exclusiveGroup = m.optString("exclusive_group", ""),
                            compatWeapon = m.optString("compat_weapon", ""),
                            optimizerCore = m.optBoolean("optimizer_core", true),
                            damage = m.optDouble("damage", 0.0),
                            multishot = m.optDouble("multishot", 0.0),
                            critChance = m.optDouble("crit_chance", 0.0),
                            critDamage = m.optDouble("crit_damage", 0.0),
                            fireRate = m.optDouble("fire_rate", m.optDouble("attack_speed", 0.0)),
                            statusChance = m.optDouble("status_chance", 0.0),
                            elemental = elem,
                            faction = m.optDouble("faction", 0.0),
                            category = m.optString("category", "")
                        )
                    )
                }
                optMods[cls] = list
            }

            val arcanesRoot = optRoot.optJSONObject("arcanes") ?: JSONObject()
            val optArcanes = mutableMapOf<String, List<OptimizerArcane>>()
            arcanesRoot.keys().forEach { cls ->
                val arr = arcanesRoot.optJSONArray(cls) ?: return@forEach
                val list = mutableListOf<OptimizerArcane>()
                for (i in 0 until arr.length()) {
                    val a = arr.optJSONObject(i) ?: continue
                    list.add(
                        OptimizerArcane(
                            id = a.optString("id", ""),
                            nameZh = a.optString("name_zh", a.optString("name_en", "")),
                            nameEn = a.optString("name_en", ""),
                            optimizerCore = a.optBoolean("optimizer_core", true),
                            damage = a.optDouble("damage", 0.0),
                            multishot = a.optDouble("multishot", 0.0),
                            critDamage = a.optDouble("crit_damage", 0.0),
                            critChance = a.optDouble("crit_chance", 0.0),
                            weakpoint = a.optDouble("weakpoint", 0.0)
                        )
                    )
                }
                optArcanes[cls] = list
            }

            val optWeaponsRoot = optRoot.optJSONObject("weapons") ?: JSONObject()
            val optWeapons = HashMap<String, OptimizerWeaponBase>(optWeaponsRoot.length())
            optWeaponsRoot.keys().forEach { slug ->
                val w = optWeaponsRoot.optJSONObject(slug) ?: return@forEach
                val baseDmg = w.optDouble("base_damage", 0.0)
                if (baseDmg > 0.0) {
                    optWeapons[slug.lowercase()] = OptimizerWeaponBase(
                        slug = slug.lowercase(),
                        baseDamage = baseDmg,
                        fireRate = w.optDouble("fire_rate", 1.0),
                        multishot = w.optDouble("multishot", 1.0),
                        rangeM = w.optDouble("range_m", 0.0)
                    )
                }
            }

            // 7. arbitration_nodes.json
            val arbyRoot = readJsonObj("arbitration_nodes.json")
            val arbyMap = mutableMapOf<String, ArbitrationNodeMeta>()
            arbyRoot.keys().forEach { code ->
                val o = arbyRoot.optJSONObject(code) ?: return@forEach
                arbyMap[code] = ArbitrationNodeMeta(
                    nodeCode = o.optString("node_code", code),
                    nodeEn = o.optString("node_en", code),
                    nodeZh = o.optString("node_zh", code),
                    planetEn = o.optString("planet_en", ""),
                    planetZh = o.optString("planet_zh", ""),
                    missionType = o.optString("mission_type", ""),
                    faction = o.optString("faction", ""),
                    tier = o.optString("tier", "B"),
                    isDarkSector = o.optBoolean("is_dark_sector", false),
                    reasonZh = o.optString("reason_zh", ""),
                    reasonEn = o.optString("reason_en", "")
                )
            }

            // 8. archimedea_dict.json
            val archRoot = readJsonObj("archimedea_dict.json")
            val archMap = mutableMapOf<String, ArchimedeaEntry>()
            archRoot.keys().forEach { k ->
                val o = archRoot.optJSONObject(k) ?: return@forEach
                archMap[k] = ArchimedeaEntry(
                    nameZh = o.optString("name_zh", k),
                    descZh = o.optString("desc_zh", ""),
                    nameEn = o.optString("name_en", k),
                    descEn = o.optString("desc_en", "")
                )
            }

            // 9. worldstate_zh.json
            fun readStrMap(obj: JSONObject?, key: String): Map<String, String> {
                val sub = obj?.optJSONObject(key) ?: return emptyMap()
                val m = mutableMapOf<String, String>()
                sub.keys().forEach { k -> m[k] = sub.optString(k, "") }
                return m
            }
            fun readIntMap(obj: JSONObject?, key: String): Map<String, Int> {
                val sub = obj?.optJSONObject(key) ?: return emptyMap()
                val m = mutableMapOf<String, Int>()
                sub.keys().forEach { k -> m[k] = sub.optInt(k, 0) }
                return m
            }
            val wsZhRoot = runCatching { readJsonObj("worldstate_zh.json") }.getOrNull()
            val wsZh = WorldStateZhDict(
                missionTypeZh = readStrMap(wsZhRoot, "mission_type_zh"),
                planetZh = readStrMap(wsZhRoot, "planet_zh"),
                modifierZh = readStrMap(wsZhRoot, "modifier_zh"),
                factionZh = readStrMap(wsZhRoot, "faction_zh"),
                bossZh = readStrMap(wsZhRoot, "boss_zh"),
                eventDescZh = readStrMap(wsZhRoot, "event_desc_zh"),
                itemExactZh = readStrMap(wsZhRoot, "item_exact_zh"),
                relayNodeZh = readStrMap(wsZhRoot, "relay_node_zh"),
                warframeZh = readStrMap(wsZhRoot, "warframe_zh"),
                warframeFarmScore = readIntMap(wsZhRoot, "warframe_farm_score"),
                circuitIncarnonZh = readStrMap(wsZhRoot, "circuit_incarnon_zh"),
                incarnonPopScore = readIntMap(wsZhRoot, "incarnon_pop_score"),
                calendarSeasonZh = readStrMap(wsZhRoot, "calendar_season_zh"),
                calendarRewardZh = readStrMap(wsZhRoot, "calendar_reward_zh")
            )

            return ParsedCore(
                weapons = weaponsMap,
                weaponAliases = aliases,
                attributes = attrsMap,
                comboMultipliers = comboMap,
                recommendedTiers = tiersMap,
                primePrices = primeList,
                wmItems = wmList,
                wmItemsBySlug = wmBySlug,
                optimizerMods = optMods,
                optimizerArcanes = optArcanes,
                optimizerWeapons = optWeapons,
                arbitrationNodes = arbyMap,
                archimedeaDict = archMap,
                worldStateZh = wsZh
            )
        }
    }
}
