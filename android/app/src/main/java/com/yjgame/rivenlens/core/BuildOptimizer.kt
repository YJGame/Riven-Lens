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

data class BuildRecommendation(
    val weapon: RivenWeaponInfo,
    val selectedMods: List<OptimizerMod>,
    val selectedArcane: OptimizerArcane?,
    val estimatedDpsMultiplier: Double,
    val wfsimShareUrl: String
)

/**
 * Anti-dilution local 7-Mod + Arcane Riven build optimizer and WFSim v2 share link exporter.
 */
class BuildOptimizer(private val store: AssetDataStore) {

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
        customModIds: List<String>? = null
    ): BuildRecommendation {
        val pool = (store.optimizerMods[weapon.rivenClass]
            ?: store.optimizerMods["rifle"]
            ?: emptyList())
            .filter { it.compatWeapon.isEmpty() || it.compatWeapon.equals(weapon.slug, ignoreCase = true) }

        val arcanes = store.optimizerArcanes[weapon.rivenClass]
            ?: store.optimizerArcanes["rifle"]
            ?: emptyList()
        val bestArcane = arcanes.firstOrNull { it.optimizerCore } ?: arcanes.firstOrNull()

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

        val chosen = mutableListOf<OptimizerMod>()
        if (customModIds != null && customModIds.isNotEmpty()) {
            val byId = pool.associateBy { it.id }
            customModIds.take(7).mapNotNull { byId[it] }.forEach { chosen.add(it) }
        } else {
            val candidates = pool.filter { it.optimizerCore }.ifEmpty { pool }
            val usedGroups = mutableSetOf<String>()
            val usedIds = mutableSetOf<String>()

            repeat(7) {
                var bestMod: OptimizerMod? = null
                var bestScore = -1.0
                for (c in candidates) {
                    if (c.id in usedIds) continue
                    if (c.exclusiveGroup.isNotEmpty() && c.exclusiveGroup in usedGroups) continue
                    val sc = scoreDps(chosen + c)
                    if (sc > bestScore) {
                        bestScore = sc
                        bestMod = c
                    }
                }
                if (bestMod != null) {
                    chosen.add(bestMod)
                    usedIds.add(bestMod.id)
                    if (bestMod.exclusiveGroup.isNotEmpty()) usedGroups.add(bestMod.exclusiveGroup)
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
