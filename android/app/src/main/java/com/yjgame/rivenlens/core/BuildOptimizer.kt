package com.yjgame.rivenlens.core

import com.yjgame.rivenlens.data.AssetDataStore
import com.yjgame.rivenlens.data.OptimizerArcane
import com.yjgame.rivenlens.data.OptimizerMod
import com.yjgame.rivenlens.data.RivenWeaponInfo
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.util.Base64
import java.util.zip.Deflater

data class IncarnonEvoTier(
    val tier: Int,
    val titleZh: String,
    val options: List<String>
)

data class WeaponAugmentRule(
    val weaponFamily: String,
    val modNames: List<String>,
    val excludeVariants: List<String> = emptyList()
)

data class BuildRecommendation(
    val weapon: RivenWeaponInfo,
    val selectedMods: List<OptimizerMod>,
    val selectedArcane: OptimizerArcane?,
    val estimatedDpsMultiplier: Double,
    val wfsimShareUrl: String
)

/**
 * Anti-dilution local 7-Mod + Arcane Riven build optimizer, build_rules.json augment/rule engine,
 * 53-family Incarnon evolution tree lookup, and WFSim v2 share link exporter.
 */
class BuildOptimizer(private val store: AssetDataStore) {

    private val cachedBuildRulesJson: JSONObject? by lazy {
        runCatching {
            val raw = store.loadBuildRulesJson()
            if (raw.isNotBlank()) JSONObject(raw) else null
        }.getOrNull()
    }

    private val cachedIncarnonJson: JSONObject? by lazy {
        runCatching {
            val raw = store.loadIncarnonEvolutionsJson()
            if (raw.isNotBlank()) JSONObject(raw) else null
        }.getOrNull()
    }

    fun getIncarnonEvolutions(weaponName: String, incarnonJson: JSONObject? = null): List<IncarnonEvoTier> {
        val raw = weaponName.trim()
        val json = incarnonJson ?: cachedIncarnonJson
        if (raw.isEmpty() || json == null) return emptyList()
        // Resolve Chinese weapon name or alias via AssetDataStore to English name if possible
        val resolvedEn = store.weapons[raw]?.enName
            ?: store.weaponAliases[raw]?.let { store.weapons[it]?.enName }
            ?: store.weapons.values.firstOrNull {
                it.zhName.equals(raw, ignoreCase = true) ||
                    it.enName.equals(raw, ignoreCase = true) ||
                    it.variants.any { v -> v.zhName.equals(raw, true) || v.enName.equals(raw, true) }
            }?.enName
            ?: raw
        return Companion.getIncarnonEvolutions(resolvedEn, json).ifEmpty {
            Companion.getIncarnonEvolutions(raw, json)
        }
    }

    fun getPriorityAugments(weapon: RivenWeaponInfo, buildRulesJson: JSONObject? = null): List<String> {
        return Companion.getPriorityAugments(weapon, buildRulesJson ?: cachedBuildRulesJson)
    }

    fun hasBaseStats(weapon: RivenWeaponInfo): Boolean {
        if (weapon.isCompanion) return false
        if (!store.optimizerMods.containsKey(weapon.rivenClass)) return false
        val slug = weapon.slug.lowercase().ifBlank {
            weapon.enName.lowercase().replace(Regex("""[^a-z0-9]+"""), "_").trim('_')
        }
        val base = store.optimizerWeapons[slug]
        return base != null && base.baseDamage > 0.0
    }

    fun supportedWeapons(): List<RivenWeaponInfo> {
        return store.weapons.values
            .filter { hasBaseStats(it) }
            .distinctBy { it.slug.ifBlank { it.zhName } }
            .sortedBy { it.zhName }
    }

    fun weaponCategoryLabel(weapon: RivenWeaponInfo): String {
        val g = weapon.weaponGroup.lowercase()
        val t = weapon.weaponType.lowercase()
        if (g.contains("kitgun") || t.contains("kitgun")) return "组合枪"
        return when (weapon.rivenClass.lowercase()) {
            "rifle" -> "步枪"
            "shotgun" -> "霰弹枪"
            "pistol" -> "手枪"
            "melee" -> "近战"
            "archgun" -> "空战枪械"
            else -> "其他"
        }
    }

    fun optimize(
        weapon: RivenWeaponInfo,
        rivenStats: List<RivenStatInput>,
        valenceBonus: Double = 0.0,
        customModIds: List<String>? = null,
        buildRulesJson: JSONObject? = null,
        incarnonJson: JSONObject? = null
    ): BuildRecommendation {
        val pool = (store.optimizerMods[weapon.rivenClass]
            ?: store.optimizerMods["rifle"]
            ?: emptyList())
            .filter { it.compatWeapon.isEmpty() || it.compatWeapon.equals(weapon.slug, ignoreCase = true) }

        val arcanes = store.optimizerArcanes[weapon.rivenClass]
            ?: store.optimizerArcanes["rifle"]
            ?: emptyList()
        val bestArcane = arcanes.firstOrNull { it.optimizerCore } ?: arcanes.firstOrNull()

        val effectiveRules = buildRulesJson ?: cachedBuildRulesJson
        val priorityAugments = getPriorityAugments(weapon, effectiveRules)
            .map { it.lowercase() }
            .toSet()
        val negAccPenaltyMods = parseStringList(
            effectiveRules?.optJSONObject("negative_accuracy_damage_rules")?.optJSONArray("mods")
        ).ifEmpty { listOf("Magnum Force", "Heavy Caliber", "重装火力", "重口径") }
            .map { it.lowercase() }.toSet()
        val condFireRateMods = parseStringList(
            effectiveRules?.optJSONObject("feel_and_fire_rate_rules")?.optJSONArray("conditional_fire_rate_mods")
        ).map { it.lowercase() }.toSet()
        val condCritMods = parseStringList(
            effectiveRules?.optJSONObject("feel_and_fire_rate_rules")?.optJSONArray("conditional_crit_mods")
        ).map { it.lowercase() }.toSet()

        // Enforce Kuva / Tenet / Coda valence rule: non-valence weapons forced to 0.0; valence weapons 25%~60%
        val effectiveValence = if (supportsValence(weapon)) {
            valenceBonus.coerceIn(0.25, 0.60)
        } else {
            0.0
        }

        // Base stat accumulators from Riven + Arcane + Valence
        var baseDmg = 1.0 + effectiveValence + (bestArcane?.damage ?: 0.0)
        var baseMs = 1.0 + (bestArcane?.multishot ?: 0.0)
        var baseCc = 1.0 + (bestArcane?.critChance ?: 0.0)
        var baseCd = 2.0 + (bestArcane?.critDamage ?: 0.0)
        var baseFr = 1.0
        var baseElem = 1.0
        var baseFaction = 1.0

        for (st in rivenStats) {
            val v = st.value / 100.0
            when (st.attrSlug) {
                "damage", "base_damage_/_melee_damage" -> baseDmg += v
                "multishot" -> baseMs += v
                "critical_chance" -> baseCc += v
                "critical_damage" -> baseCd += v * 2.0
                "fire_rate", "fire_rate_/_attack_speed" -> baseFr += v
                "heat_damage", "cold_damage", "electric_damage", "toxin_damage" -> baseElem += v
                "damage_vs_grineer", "damage_vs_corpus", "damage_vs_infested" -> baseFaction += v
            }
        }

        fun scoreDps(mods: List<OptimizerMod>): Double {
            var dmg = baseDmg
            var ms = baseMs
            var cc = baseCc
            var cd = baseCd
            var fr = baseFr
            var elem = baseElem
            var fac = baseFaction
            for (m in mods) {
                dmg += m.damage
                ms += m.multishot
                cc += m.critChance
                cd += m.critDamage * 2.0
                fr += m.fireRate
                elem += m.elemental
                fac += m.faction
            }
            val effCrit = 1.0 + (cc.coerceAtLeast(0.05) * (cd - 1.0).coerceAtLeast(0.2))
            return dmg.coerceAtLeast(0.1) *
                ms.coerceAtLeast(0.1) *
                effCrit *
                fr.coerceAtLeast(0.1) *
                elem.coerceAtLeast(0.1) *
                fac.coerceAtLeast(0.5)
        }

        fun isPriorityAugment(m: OptimizerMod): Boolean {
            if (priorityAugments.isEmpty()) return false
            return m.nameEn.lowercase() in priorityAugments || m.nameZh.lowercase() in priorityAugments
        }

        val chosen = mutableListOf<OptimizerMod>()
        if (customModIds != null && customModIds.isNotEmpty()) {
            val byId = pool.associateBy { it.id }
            customModIds.take(7).mapNotNull { byId[it] }.forEach { chosen.add(it) }
        } else {
            val corePool = pool.filter { it.optimizerCore || isPriorityAugment(it) }.ifEmpty { pool }
            val usedGroups = mutableSetOf<String>()
            val usedIds = mutableSetOf<String>()

            // Lock weapon-specific priority augments (e.g. Sentient Surge, Acid Shells, Nightwatch Napalm, etc.) first
            for (aug in corePool) {
                if (chosen.size >= 7) break
                if (isPriorityAugment(aug) && aug.id !in usedIds) {
                    if (aug.exclusiveGroup.isEmpty() || aug.exclusiveGroup !in usedGroups) {
                        chosen.add(aug)
                        usedIds.add(aug.id)
                        if (aug.exclusiveGroup.isNotEmpty()) usedGroups.add(aug.exclusiveGroup)
                    }
                }
            }

            val hasDamageArcane = (bestArcane?.damage ?: 0.0) > 0.5
            while (chosen.size < 7) {
                var bestMod: OptimizerMod? = null
                var bestScore = -1.0
                for (c in corePool) {
                    if (c.id in usedIds) continue
                    if (c.exclusiveGroup.isNotEmpty() && c.exclusiveGroup in usedGroups) continue
                    var sc = scoreDps(chosen + c)
                    val enLow = c.nameEn.lowercase()
                    val zhLow = c.nameZh.lowercase()
                    if (hasDamageArcane && (enLow in negAccPenaltyMods || zhLow in negAccPenaltyMods)) {
                        sc *= 0.45
                    }
                    if (enLow in condFireRateMods || zhLow in condFireRateMods) {
                        sc *= 0.65
                    }
                    if (enLow in condCritMods || zhLow in condCritMods) {
                        sc *= 0.70
                    }
                    if (sc > bestScore) {
                        bestScore = sc
                        bestMod = c
                    }
                }
                if (bestMod != null) {
                    chosen.add(bestMod)
                    usedIds.add(bestMod.id)
                    if (bestMod.exclusiveGroup.isNotEmpty()) usedGroups.add(bestMod.exclusiveGroup)
                } else {
                    break
                }
            }
        }

        val dpsMult = scoreDps(chosen)
        val url = buildWfsimUrl(weapon, rivenStats, chosen, bestArcane)
        return BuildRecommendation(
            weapon = weapon,
            selectedMods = chosen,
            selectedArcane = bestArcane,
            estimatedDpsMultiplier = dpsMult,
            wfsimShareUrl = url
        )
    }

    /**
     * Generates a WFSim v2 share link (`https://wfsim.app/weapons/<id>?b=<code>`).
     * Uses prefix '1' + deflate + URL-safe Base64 (matching desktop wfsim_bridge.py).
     */
    fun buildWfsimUrl(
        weapon: RivenWeaponInfo,
        rivenStats: List<RivenStatInput>,
        mods: List<OptimizerMod> = emptyList(),
        arcane: OptimizerArcane? = null
    ): String {
        val weaponId = resolveWfsimWeaponId(weapon)
        val isMelee = weapon.rivenClass == "melee"

        val rivenArr = JSONArray()
        for (st in rivenStats) {
            val statKey = mapStatToWfsim(st.zhName, isMelee) ?: continue
            rivenArr.put(JSONObject().put("s", statKey).put("v", st.value))
        }

        val payload = JSONObject().apply {
            put("v", 2)
            put("r", rivenArr)
            if (mods.isNotEmpty()) {
                val mArr = JSONArray()
                mods.forEach { mArr.put(it.id) }
                put("m", mArr)
            }
            if (arcane != null) {
                put("a", arcane.id)
            }
        }

        val rawBytes = payload.toString().toByteArray(Charsets.UTF_8)
        val deflater = Deflater(Deflater.BEST_COMPRESSION, true)
        deflater.setInput(rawBytes)
        deflater.finish()
        val out = ByteArrayOutputStream()
        val buf = ByteArray(1024)
        while (!deflater.finished()) {
            val n = deflater.deflate(buf)
            out.write(buf, 0, n)
        }
        deflater.end()

        val encoded = Base64.getUrlEncoder().withoutPadding().encodeToString(out.toByteArray())
        return "https://wfsim.app/weapons/$weaponId?b=1$encoded"
    }

    private fun resolveWfsimWeaponId(weapon: RivenWeaponInfo): String {
        val slug = weapon.slug.ifEmpty {
            weapon.enName.lowercase().replace(Regex("""[^a-z0-9]+"""), "_").trim('_')
        }
        return when (slug) {
            "ack_brunt" -> "ack_and_brunt"
            "cobra_crane" -> "cobra_and_crane"
            "silva_aegis" -> "silva_and_aegis"
            "tombfinger", "catchmoon", "gaze", "rattleguts", "sporelacer", "vermisplicer" -> "${slug}_primary"
            else -> slug
        }
    }

    private fun mapStatToWfsim(zhName: String, isMelee: Boolean): String? {
        return when (zhName) {
            "伤害" -> if (isMelee) "melee_damage" else "damage"
            "暴击几率" -> "critical_chance"
            "暴击伤害" -> "critical_damage"
            "多重射击" -> "multishot"
            "射速" -> "fire_rate"
            "攻击速度" -> "attack_speed"
            "火焰伤害" -> "heat"
            "冰冻伤害" -> "cold"
            "电击伤害" -> "electricity"
            "毒素伤害" -> "toxin"
            "触发几率" -> "status_chance"
            "触发时间" -> "status_duration"
            "穿透" -> "punch_through"
            "攻击范围" -> "range"
            "装填速度" -> "reload_speed"
            "弹匣容量" -> "magazine_capacity"
            "弹药最大值" -> "ammo_maximum"
            "投射物速度" -> "projectile_speed"
            "变焦" -> "zoom"
            "武器后坐力" -> "weapon_recoil"
            "对 Grineer 伤害" -> "damage_to_grineer"
            "对 Corpus 伤害" -> "damage_to_corpus"
            "对 Infested 伤害" -> "damage_to_infested"
            else -> null
        }
    }

    companion object {
        // Built-in defaults for the 7 weapon-specific augments from data/build_rules.json
        private val DEFAULT_WEAPON_AUGMENTS: Map<String, WeaponAugmentRule> = mapOf(
            "ocucor" to WeaponAugmentRule("Ocucor", listOf("Sentient Surge", "Sentient 涌现", "Sentient 涌动")),
            "sobek" to WeaponAugmentRule("Sobek", listOf("Acid Shells", "酸性弹药", "酸液弹壳")),
            "ogris" to WeaponAugmentRule("Ogris", listOf("Nightwatch Napalm", "夜巡燃烧弹")),
            "catabolyst" to WeaponAugmentRule("Catabolyst", listOf("Critical Mutation", "关键突变", "暴击变异")),
            "jat kittag" to WeaponAugmentRule("Jat Kittag", listOf("Vulcan Blitz", "火神闪击", "火神闪电战")),
            "glaive" to WeaponAugmentRule("Glaive", listOf("Volatile Quick Return", "易爆速返", "易爆快速反弹")),
            "xoris" to WeaponAugmentRule("Xoris", listOf("Volatile Quick Return", "易爆速返", "易爆快速反弹")),
            "cerata" to WeaponAugmentRule("Cerata", listOf("Volatile Quick Return", "易爆速返", "易爆快速反弹")),
            "falcor" to WeaponAugmentRule("Falcor", listOf("Volatile Quick Return", "易爆速返", "易爆快速反弹")),
            "hek" to WeaponAugmentRule("Hek", listOf("Scattered Justice", "散射正义"), listOf("Kuva Hek", "赤毒·海克"))
        )

        private val VARIANT_PREFIXES = listOf(
            "kuva ", "tenet ", "coda ", "dual coda ", "prisma ", "dex ",
            "mk1-", "mk1 ", "synoid ", "sancti ", "secura ", "rakta ",
            "telos ", "vaykor ", "carmine ", "mara ", "mutalist ", "proboscis "
        )
        private val VARIANT_SUFFIXES = listOf(
            " prime", " vandal", " wraith", " incarnon", " umbra", " prisma"
        )

        private fun parseStringList(arr: JSONArray?): List<String> {
            if (arr == null) return emptyList()
            val out = mutableListOf<String>()
            for (i in 0 until arr.length()) {
                val s = arr.optString(i, "").trim()
                if (s.isNotEmpty()) out.add(s)
            }
            return out
        }

        /**
         * Parse `weapon_augment_priority` from `data/build_rules.json` (with built-in 7-augment fallback).
         */
        fun parseWeaponAugmentRules(buildRulesJson: JSONObject?): Map<String, WeaponAugmentRule> {
            val augObj = buildRulesJson?.optJSONObject("weapon_augment_priority")
                ?: return DEFAULT_WEAPON_AUGMENTS
            val result = LinkedHashMap<String, WeaponAugmentRule>()
            val keys = augObj.keys()
            while (keys.hasNext()) {
                val family = keys.next()
                val rawVal = augObj.opt(family)
                when (rawVal) {
                    is JSONArray -> {
                        val mods = parseStringList(rawVal)
                        if (mods.isNotEmpty()) {
                            result[family.lowercase()] = WeaponAugmentRule(family, mods)
                        }
                    }
                    is JSONObject -> {
                        val mods = parseStringList(rawVal.optJSONArray("mods"))
                        val excl = parseStringList(rawVal.optJSONArray("exclude_variants"))
                        if (mods.isNotEmpty()) {
                            result[family.lowercase()] = WeaponAugmentRule(family, mods, excl)
                        }
                    }
                }
            }
            return result.ifEmpty { DEFAULT_WEAPON_AUGMENTS }
        }

        /**
         * Return priority weapon-specific augment mod names for [weapon], respecting `exclude_variants`
         * (e.g. `Scattered Justice` applies to Hek / Vaykor Hek, but NOT Kuva Hek).
         */
        fun getPriorityAugments(weapon: RivenWeaponInfo, buildRulesJson: JSONObject? = null): List<String> {
            val rules = parseWeaponAugmentRules(buildRulesJson)
            val enFull = weapon.enName.trim().lowercase()
            val zhFull = weapon.zhName.trim().lowercase()
            val baseEn = normalizeWeaponFamilyName(weapon.enName)
            val rule = rules[enFull] ?: rules[baseEn] ?: return emptyList()
            val excluded = rule.excludeVariants.any { ex ->
                val exLow = ex.trim().lowercase()
                exLow == enFull || exLow == zhFull
            }
            return if (excluded) emptyList() else rule.modNames
        }

        /**
         * Strip variant prefixes/suffixes (Kuva, Tenet, Coda, Prime, Vandal, Wraith, Prisma, MK1-, etc.)
         * to derive the canonical lowercase weapon family name.
         */
        fun normalizeWeaponFamilyName(weaponName: String): String {
            var s = weaponName.trim().lowercase().replace("_", " ").replace(Regex("""\s+"""), " ")
            if (s.isEmpty()) return ""
            var changed = true
            while (changed) {
                changed = false
                for (p in VARIANT_PREFIXES) {
                    if (s.startsWith(p)) {
                        s = s.removePrefix(p).trim()
                        changed = true
                    }
                }
                for (suf in VARIANT_SUFFIXES) {
                    if (s.endsWith(suf)) {
                        s = s.removeSuffix(suf).trim()
                        changed = true
                    }
                }
            }
            return s
        }

        /**
         * Look up the Incarnon Genesis evolution tree (Evo II..V) from `data/incarnon_evolutions.json`
         * across all 53 weapon families, matching variants case-insensitively (e.g. `Torid`, `Braton Prime`, `Kuva`/`Prime`/`Vandal`/`Wraith`).
         */
        fun getIncarnonEvolutions(weaponName: String, incarnonJson: JSONObject?): List<IncarnonEvoTier> {
            val raw = weaponName.trim()
            if (raw.isEmpty() || incarnonJson == null) return emptyList()
            val weaponsObj = incarnonJson.optJSONObject("weapons") ?: incarnonJson

            val rawLow = raw.lowercase()
            val baseNorm = normalizeWeaponFamilyName(raw)
            val compactNorm = baseNorm.replace(Regex("""[^a-z0-9]"""), "")

            var matchedObj: JSONObject? = null
            val keys = weaponsObj.keys()
            while (keys.hasNext()) {
                val k = keys.next()
                val kLow = k.trim().lowercase()
                val kCompact = kLow.replace(Regex("""[^a-z0-9]"""), "")
                if (kLow == rawLow || kLow == baseNorm || (compactNorm.isNotEmpty() && kCompact == compactNorm)) {
                    matchedObj = weaponsObj.optJSONObject(k)
                    break
                }
            }
            val evoObj = matchedObj?.optJSONObject("evolutions") ?: return emptyList()

            val tierMeta = listOf(
                Triple("evo_2", 2, "进化 II"),
                Triple("evo_3", 3, "进化 III"),
                Triple("evo_4", 4, "进化 IV"),
                Triple("evo_5", 5, "进化 V")
            )
            val result = mutableListOf<IncarnonEvoTier>()
            for ((key, tierNum, titleZh) in tierMeta) {
                val arr = evoObj.optJSONArray(key) ?: continue
                val opts = mutableListOf<String>()
                for (i in 0 until arr.length()) {
                    val o = arr.optJSONObject(i) ?: continue
                    val name = o.optString("name", "").trim()
                    val desc = o.optString("desc", "").trim()
                    val label = when {
                        name.isNotEmpty() && desc.isNotEmpty() -> "$name · $desc"
                        name.isNotEmpty() -> name
                        else -> desc
                    }
                    if (label.isNotEmpty()) opts.add(label)
                }
                if (opts.isNotEmpty()) {
                    result.add(IncarnonEvoTier(tier = tierNum, titleZh = titleZh, options = opts))
                }
            }
            return result
        }

        /**
         * Only Kuva (赤毒), Tenet (信条), and Coda (终幕) weapons have innate Valence Fusion bonus (25%~60%).
         */
        fun supportsValence(weapon: RivenWeaponInfo): Boolean {
            val zh = weapon.zhName.trim()
            val en = weapon.enName.trim().lowercase()
            val slug = weapon.slug.trim().lowercase()
            return zh.startsWith("赤毒") ||
                zh.startsWith("信条") ||
                zh.startsWith("终幕") ||
                en.startsWith("kuva ") ||
                en.startsWith("tenet ") ||
                en.startsWith("coda ") ||
                en.startsWith("dual coda ") ||
                slug.startsWith("kuva_") ||
                slug.startsWith("tenet_") ||
                slug.startsWith("coda_") ||
                slug.startsWith("dual_coda_")
        }
    }
}
