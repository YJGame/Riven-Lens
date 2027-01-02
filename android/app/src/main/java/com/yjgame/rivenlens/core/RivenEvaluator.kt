package com.yjgame.rivenlens.core

import com.yjgame.rivenlens.data.AssetDataStore
import com.yjgame.rivenlens.data.RecommendedTier
import com.yjgame.rivenlens.data.RivenAttributeDef
import com.yjgame.rivenlens.data.RivenWeaponInfo
import com.yjgame.rivenlens.ui.i18n.pickLang
import com.yjgame.rivenlens.ui.i18n.tr
import kotlin.math.abs
import kotlin.math.roundToInt

data class RivenStatInput(
    val attrSlug: String,
    val zhName: String,
    val value: Double,
    val isNegative: Boolean
)

data class StatRollResult(
    val attrSlug: String,
    val zhName: String,
    val value: Double,
    val isNegative: Boolean,
    val minVal: Double,
    val midVal: Double,
    val maxVal: Double,
    val percent: Double,
    val grade: String,
    val isRecommended: Boolean
)

data class RivenEvalResult(
    val weapon: RivenWeaponInfo,
    val rank: Int,
    val comboKey: String,
    val statResults: List<StatRollResult>,
    val overallScore: Double,
    val overallGrade: String,
    val recommendedTier: RecommendedTier?,
    val summaryText: String
)

data class ParsedRivenOcr(
    val weaponName: String?,
    val rank: Int,
    val stats: List<RivenStatInput>,
    val rawLines: List<String>
)

class RivenEvaluator(private val store: AssetDataStore) {

    fun findWeapon(query: String): RivenWeaponInfo? {
        val clean = query.trim()
        if (clean.isEmpty()) return null
        store.weapons[clean]?.let { return it }
        store.weaponAliases[clean]?.let { target -> store.weapons[target]?.let { return it } }
        val lower = clean.lowercase()
        store.weapons.values.firstOrNull {
            it.zhName.equals(clean, ignoreCase = true) ||
                it.enName.equals(clean, ignoreCase = true) ||
                it.slug.equals(lower.replace(' ', '_'), ignoreCase = true)
        }?.let { return it }
        return store.weapons.values.firstOrNull {
            it.zhName.contains(clean, ignoreCase = true) || it.enName.contains(clean, ignoreCase = true)
        }
    }

    fun attributesForClass(rivenClass: String): List<RivenAttributeDef> {
        return store.attributes.values
            .filter { it.baseValues.containsKey(rivenClass) && (it.exclusiveTo.isEmpty() || rivenClass in it.exclusiveTo) }
            .sortedBy { it.zhName }
    }

    fun evaluate(
        weapon: RivenWeaponInfo,
        stats: List<RivenStatInput>,
        rank: Int = 8,
        dispositionOverride: Double? = null
    ): RivenEvalResult {
        val clampedRank = rank.coerceIn(0, 8)
        val posStats = stats.filter { !it.isNegative }
        val negStats = stats.filter { it.isNegative }
        val posCount = posStats.size.coerceIn(2, 3)
        val negCount = negStats.size.coerceIn(0, 1)
        val comboKey = "${posCount}p${negCount}n"

        val (posMult, negMult) = store.comboMultipliers[comboKey] ?: when (comboKey) {
            "2p0n" -> Pair(0.99, 0.0)
            "2p1n" -> Pair(1.2375, 0.495)
            "3p0n" -> Pair(0.75, 0.0)
            else -> Pair(0.9375, 0.75)
        }
        val dispo = dispositionOverride ?: weapon.disposition
        val rankFactor = (clampedRank + 1) / 9.0
        val tier = store.recommendedTiers[weapon.zhName]

        val results = stats.map { st ->
            val attr = store.attributes[st.attrSlug]
            val baseVal = attr?.baseValues?.get(weapon.rivenClass) ?: 0.0
            val mult = if (st.isNegative) (if (negMult > 0.0) negMult else 0.5) else posMult
            val mid = abs(baseVal) * dispo * mult * rankFactor
            val minV = mid * 0.9
            val maxV = mid * 1.1
            val absInput = abs(st.value)
            val pct = if (mid > 1e-6) {
                (((absInput - minV) / (maxV - minV)) * 100.0).coerceIn(0.0, 100.0)
            } else {
                50.0
            }
            val grade = gradeFromPercent(pct)
            val isRec = if (tier != null) {
                if (st.isNegative) tier.negatives.any { it == st.zhName }
                else tier.positives.any { it == st.zhName }
            } else false

            StatRollResult(
                attrSlug = st.attrSlug,
                zhName = st.zhName,
                value = st.value,
                isNegative = st.isNegative,
                minVal = minV,
                midVal = mid,
                maxVal = maxV,
                percent = pct,
                grade = grade,
                isRecommended = isRec
            )
        }

        val posAvg = results.filter { !it.isNegative }.map { it.percent }.average().takeIf { !it.isNaN() } ?: 50.0
        val recHits = results.count { !it.isNegative && it.isRecommended }
        val negHit = results.any { it.isNegative && it.isRecommended }
        val tierBonus = recHits * 6.0 + (if (negHit) 8.0 else 0.0)
        val overallScore = (posAvg * 0.75 + tierBonus.coerceAtMost(25.0)).coerceIn(0.0, 100.0)
        val overallGrade = gradeFromPercent(overallScore)

        val wName = pickLang(weapon.zhName, weapon.enName)
        val summary = buildString {
            append(
                tr(
                    "$wName · 倾向 ${"%.2f".format(dispo)} · 等级 $clampedRank/8 · $comboKey",
                    "$wName · Disp ${"%.2f".format(dispo)} · Rank $clampedRank/8 · $comboKey"
                )
            )
            if (tier != null) {
                append(tr(" · 命中推荐 ${recHits}/${posStats.size}", " · Recommended ${recHits}/${posStats.size}"))
                if (negHit) append(tr(" + 优质负词条", " + Ideal Curse"))
            }
        }

        return RivenEvalResult(
            weapon = weapon,
            rank = clampedRank,
            comboKey = comboKey,
            statResults = results,
            overallScore = overallScore,
            overallGrade = overallGrade,
            recommendedTier = tier,
            summaryText = summary
        )
    }

    /**
     * Parses OCR lines from a Warframe Riven card (Chinese or English).
     * Aligned with PC `src/riven_parser.py`:
     * - Cleans fullwidth/OCR noise & merges wrapped value-only lines (including `x0.63`)
     * - Extracts weapon name WITHOUT skipping the rest of the line (handles `雌鹿 Sati-visicron +187.8% 伤害`)
     * - Supports faction multiplier format (`x0.63` / `×1.45` / `*0.63` -> `(mult - 1.0) * 100%`, `< 1.0` = negative)
     * - Supports missing leading `+` fallback (e.g. `187.8% 伤害` on purple translucent background)
     */
    fun parseRivenOcrLines(lines: List<String>): ParsedRivenOcr {
        var detectedWeapon: RivenWeaponInfo? = null
        var detectedRank = 8
        val parsedStats = mutableListOf<RivenStatInput>()
        val seenSlugs = mutableSetOf<String>()

        // 1. Clean & normalize OCR lines + merge wrapped value-only lines with next label line
        val cleanedLines = mutableListOf<String>()
        val valueOnlyRegex = Regex("""^(?:[+\-xX×*]\s*\d+(?:\.\d+)?\s*(?:%|x|s|m)?|\d+(?:\.\d+)?\s*%)$""", RegexOption.IGNORE_CASE)
        var idx = 0
        while (idx < lines.size) {
            val cur = cleanRivenOcrLine(lines[idx])
            if (cur.isEmpty()) {
                idx++
                continue
            }
            if (valueOnlyRegex.matches(cur) && idx + 1 < lines.size) {
                val next = cleanRivenOcrLine(lines[idx + 1])
                if (next.isNotEmpty() && !valueOnlyRegex.matches(next) && !next.startsWith("+") && !next.startsWith("-")) {
                    cleanedLines.add("$cur $next")
                    idx += 2
                    continue
                }
            }
            cleanedLines.add(cur)
            idx++
        }

        val multStatRegex = Regex("""([xX×*])\s*(\d+(?:\.\d+)?)\s*(.+)""")
        val signedStatRegex = Regex("""([+\-])\s*(\d+(?:\.\d+)?)\s*(%|x|s|m)?\s*(.+)""", RegexOption.IGNORE_CASE)
        val unsignedPctStatRegex = Regex("""(?:^|\s)(\d+(?:\.\d+)?)\s*(%)\s*([^\d+\-xX×*\s].+)""")
        val rankRegex = Regex("""(?:等级|Rank)\s*([0-8])\s*/\s*8""", RegexOption.IGNORE_CASE)
        val drainRegex = Regex("""^\s*(1[0-8])\s*$""")
        val metaIgnoreRegex = Regex("""(?:段位|精通段位|MR\s*\d|循环|Reroll|裂罅|Riven)""", RegexOption.IGNORE_CASE)

        val attrsByZh = store.attributes.values.sortedByDescending { it.zhName.length }
        val attrsByEn = store.attributes.values.sortedByDescending { it.enName.length }
        val weaponsByZhLen = store.weapons.values
            .filter { it.zhName.length >= 2 }
            .sortedByDescending { it.zhName.length }

        fun matchAttribute(rawLabel: String): RivenAttributeDef? {
            val norm = normalizeStatLabel(rawLabel)
            if (norm.isEmpty()) return null
            // Exact/longest Chinese match first (so "暴击伤害" / "对 Grineer 伤害" beats "伤害")
            attrsByZh.firstOrNull { norm.contains(it.zhName, ignoreCase = true) }?.let { return it }
            // English match fallback
            attrsByEn.firstOrNull { norm.contains(it.enName, ignoreCase = true) }?.let { return it }
            return null
        }

        fun addParsedStat(attr: RivenAttributeDef, signedVal: Double, isNeg: Boolean) {
            if (parsedStats.size >= 4 || attr.slug in seenSlugs) return
            // For recoil, negative value is actually a positive buff in Warframe
            val effectiveNegative = if (attr.slug == "recoil") !isNeg else isNeg
            seenSlugs.add(attr.slug)
            parsedStats.add(
                RivenStatInput(
                    attrSlug = attr.slug,
                    zhName = attr.zhName,
                    value = signedVal,
                    isNegative = effectiveNegative
                )
            )
        }

        for (line in cleanedLines) {
            rankRegex.find(line)?.let { m ->
                detectedRank = m.groupValues[1].toIntOrNull()?.coerceIn(0, 8) ?: detectedRank
            }
            drainRegex.find(line)?.let { m ->
                val drain = m.groupValues[1].toIntOrNull()
                if (drain != null && drain in 10..18) {
                    detectedRank = (drain - 10).coerceIn(0, 8)
                }
            }

            // Detect weapon name WITHOUT skipping stat parsing on the same line
            var workingLine = line
            if (detectedWeapon == null) {
                val compactLine = line.replace(Regex("""[\s·•\-_]+"""), "")
                val matched = weaponsByZhLen.firstOrNull { w ->
                    val compactZh = w.zhName.replace(Regex("""[\s·•\-_]+"""), "")
                    compactLine.contains(compactZh, ignoreCase = true) ||
                        (w.enName.length >= 4 && line.contains(w.enName, ignoreCase = true))
                }
                if (matched != null) {
                    detectedWeapon = matched
                    // Strip matched weapon name from workingLine so remaining stat text stays clean
                    workingLine = workingLine
                        .replace(matched.zhName, " ", ignoreCase = true)
                        .replace(matched.enName, " ", ignoreCase = true)
                        .trim()
                }
            }

            if (parsedStats.size >= 4 || workingLine.isEmpty()) continue

            // Priority 1: Faction multiplier format (e.g. "x0.63 对 Grineer 的伤害", "×1.45 Damage to Corpus")
            val multMatch = multStatRegex.find(workingLine)
            if (multMatch != null) {
                val multVal = multMatch.groupValues[2].toDoubleOrNull()
                val rest = multMatch.groupValues[3].trim()
                val attr = matchAttribute(rest)
                if (multVal != null && attr != null && attr.unit == "multiply") {
                    val pctVal = kotlin.math.round((multVal - 1.0) * 1000.0) / 10.0
                    addParsedStat(attr, pctVal, isNeg = multVal < 1.0)
                    continue
                }
            }

            // Priority 2: Standard signed stat format (e.g. "+187.8% 伤害", "-45.2% 武器后坐力")
            val signedMatch = signedStatRegex.find(workingLine)
            if (signedMatch != null) {
                val signStr = signedMatch.groupValues[1]
                val num = signedMatch.groupValues[2].toDoubleOrNull()
                val rest = signedMatch.groupValues[4].trim()
                val attr = matchAttribute(rest)
                if (num != null && attr != null) {
                    val isNeg = signStr == "-"
                    val signedVal = if (isNeg) -num else num
                    addParsedStat(attr, signedVal, isNeg = isNeg)
                    continue
                }
            }

            // Priority 3: Missing leading '+' tolerance (e.g. "187.8% 伤害" when '+' is clipped by purple bg)
            if (!metaIgnoreRegex.containsMatchIn(workingLine)) {
                val unsignedMatch = unsignedPctStatRegex.find(workingLine)
                if (unsignedMatch != null) {
                    val num = unsignedMatch.groupValues[1].toDoubleOrNull()
                    val rest = unsignedMatch.groupValues[3].trim()
                    val attr = matchAttribute(rest)
                    if (num != null && attr != null) {
                        addParsedStat(attr, num, isNeg = false)
                    }
                }
            }
        }

        return ParsedRivenOcr(
            weaponName = detectedWeapon?.zhName,
            rank = detectedRank,
            stats = parsedStats,
            rawLines = lines
        )
    }

    private fun cleanRivenOcrLine(raw: String): String {
        var s = raw.trim()
        if (s.isEmpty()) return ""
        s = s.replace('＋', '+')
            .replace('－', '-')
            .replace('—', '-')
            .replace('–', '-')
            .replace('−', '-')
            .replace('％', '%')
            .replace('×', 'x')
            .replace('＊', '*')
            .replace('\u00A0', ' ')
        // Fix OCR misreading leading '+' as Chinese '十' before a number (e.g. "十187.8% 伤害")
        s = s.replace(Regex("""(?:^|\s)十(\d)"""), " +$1").trim()
        // Fix OCR decimal punctuation between digits (e.g. "120。5%" / "187,8%" -> "120.5%")
        s = s.replace(Regex("""(\d)[。,，](\d)"""), "$1.$2")
        // Collapse repeated whitespace
        s = s.replace(Regex("""\s+"""), " ").trim()
        return s
    }

    private fun normalizeStatLabel(raw: String): String {
        var s = raw.trim()
        if (s.isEmpty()) return ""

        // Normalize Warframe in-game Chinese faction damage phrasing ("对 Grineer 的伤害" -> "对 Grineer 伤害")
        s = s.replace(Regex("""对\s*Grineer\s*的?\s*伤害""", RegexOption.IGNORE_CASE), "对 Grineer 伤害")
            .replace(Regex("""对\s*Corpus\s*的?\s*伤害""", RegexOption.IGNORE_CASE), "对 Corpus 伤害")
            .replace(Regex("""对\s*Infested\s*的?\s*伤害""", RegexOption.IGNORE_CASE), "对 Infested 伤害")
            .replace(Regex("""对\s*(?:奥罗金|Orokin)\s*的?\s*伤害""", RegexOption.IGNORE_CASE), "对奥罗金伤害")
            .replace(Regex("""对\s*(?:炽蛇军|Scaldra)\s*的?\s*伤害""", RegexOption.IGNORE_CASE), "对炽蛇军伤害")
            .replace(Regex("""对\s*(?:科腐者|Techrot)\s*的?\s*伤害""", RegexOption.IGNORE_CASE), "对科腐者伤害")

        val compact = s.replace(Regex("""\s+"""), "")
        val aliasMap = listOf(
            "暴击率" to "暴击几率",
            "爆击几率" to "暴击几率",
            "暴击几串" to "暴击几率",
            "暴击机率" to "暴击几率",
            "爆击伤害" to "暴击伤害",
            "多重射出" to "多重射击",
            "触发机率" to "触发几率",
            "触发持续时间" to "触发时间",
            "弹夹容量" to "弹匣容量",
            "武器后座力" to "武器后坐力",
            "后坐力" to "武器后坐力",
            "终结伤害" to "处决伤害",
            "近战伤害" to "伤害",
            "投射物飞行速度" to "投射物速度",
            "弹道速度" to "投射物速度",
            "近战重击效率" to "重击效率"
        )
        var mapped = compact
        for ((from, to) in aliasMap) {
            if (mapped.contains(from)) mapped = mapped.replace(from, to)
        }
        return if (mapped != compact) mapped else s
    }

    companion object {
        fun gradeFromPercent(pct: Double): String = when {
            pct >= 85.0 -> "S"
            pct >= 70.0 -> "A"
            pct >= 50.0 -> "B"
            pct >= 30.0 -> "C"
            else -> "D"
        }

        fun formatStatRange(r: StatRollResult): String {
            return "${"%.1f".format(r.minVal)} ~ ${"%.1f".format(r.maxVal)} (${r.percent.roundToInt()}% · ${r.grade})"
        }
    }
}
