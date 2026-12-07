package com.yjgame.rivenlens.core

import com.yjgame.rivenlens.data.AssetDataStore
import com.yjgame.rivenlens.data.PrimePriceItem
import com.yjgame.rivenlens.data.WmDictItem
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

data class OcrTextBox(
    val text: String,
    val left: Float,
    val top: Float,
    val right: Float,
    val bottom: Float
) {
    val cx: Float get() = (left + right) / 2f
    val cy: Float get() = (top + bottom) / 2f
    val width: Float get() = max(1f, right - left)
    val height: Float get() = max(1f, bottom - top)
}

data class PrimeMatchResult(
    val rawText: String,
    val item: PrimePriceItem?,
    val score: Double,
    val box: OcrTextBox? = null
) {
    val matched: Boolean get() = item != null
}

/**
 * Prime part price lookup & OCR matcher.
 * Includes the wrapped Chinese Prime-prefix vertical merge (e.g. "布里斯提卡" + "Prime 上弓臂")
 * and the orphan "Prime ..." prefix guard from desktop v3.0.0.
 */
class PrimePriceMatcher(private val store: AssetDataStore) {

    private val partSuffixKeywords = listOf(
        "蓝图", "机体", "头部神经光元", "系统", "枪管", "枪机", "枪托", "连接器",
        "刀刃", "握柄", "护手", "圆盘", "拳套", "上弓臂", "下弓臂", "弓弦", "弓身",
        "外壳", "翅膀", "动力系统", "头部", "线束", "项圈", "饰物", "星镖", "链条",
        "blueprint", "chassis", "neuroptics", "systems", "barrel", "receiver", "stock",
        "blade", "handle", "hilt", "gauntlet", "upper limb", "lower limb", "string", "grip"
    )

    private data class IndexedItem(
        val item: PrimePriceItem,
        val normZh: String,
        val normEn: String
    )

    private val indexed: List<IndexedItem> by lazy {
        store.primePrices.map {
            IndexedItem(it, normalizeKey(it.zhName), normalizeKey(it.enName))
        }
    }

    private val exactZhMap: Map<String, PrimePriceItem> by lazy {
        indexed.associate { it.normZh to it.item }
    }

    private val exactEnMap: Map<String, PrimePriceItem> by lazy {
        indexed.associate { it.normEn to it.item }
    }

    fun normalizeKey(text: String): String {
        return text.lowercase()
            .replace(Regex("""[\s\-_·•:：()（）\[\]【】'’"`.,，。/\\|]"""), "")
    }

    /**
     * Looks up a single OCR candidate string against prime_prices.json.
     * Guards against orphaned fragments starting with "prime" (e.g. "Prime 上弓臂" / "Prime 枪机").
     */
    fun lookupSingle(rawText: String, minScore: Double = 0.72): PrimeMatchResult {
        val nk = normalizeKey(rawText)
        if (nk.length < 3) return PrimeMatchResult(rawText, null, 0.0)
        // Orphan prefix guard: never fuzzy-match fragments missing the weapon/warframe name
        if (nk.startsWith("prime")) return PrimeMatchResult(rawText, null, 0.0)

        exactZhMap[nk]?.let { return PrimeMatchResult(rawText, it, 1.0) }
        exactEnMap[nk]?.let { return PrimeMatchResult(rawText, it, 1.0) }

        var bestItem: PrimePriceItem? = null
        var bestScore = 0.0
        for (entry in indexed) {
            val sZh = similarity(nk, entry.normZh)
            val sEn = similarity(nk, entry.normEn)
            val s = max(sZh, sEn)
            if (s > bestScore) {
                bestScore = s
                bestItem = entry.item
            }
        }
        return if (bestItem != null && bestScore >= minScore) {
            PrimeMatchResult(rawText, bestItem, bestScore)
        } else {
            PrimeMatchResult(rawText, null, bestScore)
        }
    }

    /**
     * Matches OCR bounding boxes from an inventory / region-snip / relic screen.
     * Vertically merges multi-line wrapped Prime names including:
     *   Line 1: "布里斯提卡"
     *   Line 2: "Prime 上弓臂"
     */
    fun matchBoxes(boxes: List<OcrTextBox>): List<PrimeMatchResult> {
        if (boxes.isEmpty()) return emptyList()
        val sorted = boxes.sortedWith(compareBy<OcrTextBox> { it.top }.thenBy { it.left })
        val merged = mutableListOf<OcrTextBox>()

        for (b in sorted) {
            val textTrim = b.text.trim()
            if (textTrim.isEmpty()) continue
            val tLow = textTrim.lowercase()
            val isPrimePrefixed = tLow.startsWith("prime")
            val hasPartSuffix = partSuffixKeywords.any { tLow.contains(it) }

            // Find best vertically aligned parent box directly above
            var bestParentIdx = -1
            var bestDx = Float.MAX_VALUE
            for (i in merged.indices) {
                val p = merged[i]
                val pLow = p.text.lowercase()
                val dy = b.top - p.bottom
                val maxGap = max(p.height, b.height) * 1.9f
                if (dy < -min(p.height, b.height) * 0.4f || dy > maxGap) continue

                val dx = abs(b.cx - p.cx)
                val maxDx = max(p.width, b.width) * 0.75f
                if (dx > maxDx) continue

                val parentHasPrime = pLow.contains("prime")
                val parentHasForma = pLow.contains("forma")
                val parentHasPart = partSuffixKeywords.any { pLow.contains(it) }

                val canMerge = when {
                    // Case 1: Upper line is plain weapon/warframe name, lower line starts with "Prime ..."
                    isPrimePrefixed && !parentHasPrime && !parentHasForma && !parentHasPart -> true
                    // Case 2: Upper line already has "Prime" without part suffix, lower line is part suffix
                    parentHasPrime && !parentHasPart && !isPrimePrefixed && hasPartSuffix -> true
                    // Case 3: Upper line is non-part fragment and lower line has part suffix & no Prime
                    !parentHasPrime && !isPrimePrefixed && hasPartSuffix && !parentHasForma -> true
                    else -> false
                }
                if (canMerge && dx < bestDx) {
                    bestDx = dx
                    bestParentIdx = i
                }
            }

            if (bestParentIdx >= 0) {
                val p = merged[bestParentIdx]
                merged[bestParentIdx] = OcrTextBox(
                    text = "${p.text.trim()} $textTrim",
                    left = min(p.left, b.left),
                    top = min(p.top, b.top),
                    right = max(p.right, b.right),
                    bottom = max(p.bottom, b.bottom)
                )
            } else {
                merged.add(b)
            }
        }

        val results = mutableListOf<PrimeMatchResult>()
        val seenSlugs = mutableSetOf<String>()
        for (mb in merged) {
            val res = lookupSingle(mb.text)
            if (res.matched && res.item != null && seenSlugs.add(res.item.slug)) {
                results.add(res.copy(box = mb))
            }
        }
        return results
    }

    /** Line-only fallback (merges wrapped weapon + "Prime <Part>" lines). */
    fun matchLines(lines: List<String>): List<PrimeMatchResult> {
        val cleaned = lines.map { it.trim() }.filter { it.isNotEmpty() }
        val combined = mutableListOf<String>()
        var i = 0
        while (i < cleaned.size) {
            val cur = cleaned[i]
            val curLow = cur.lowercase()
            if (i + 1 < cleaned.size) {
                val nxt = cleaned[i + 1]
                val nxtLow = nxt.lowercase()
                val curPlain = !curLow.contains("prime") && !curLow.contains("forma") &&
                    partSuffixKeywords.none { curLow.contains(it) }
                if (curPlain && nxtLow.startsWith("prime")) {
                    combined.add("$cur $nxt")
                    i += 2
                    continue
                }
                if (curLow.contains("prime") && partSuffixKeywords.none { curLow.contains(it) } &&
                    !nxtLow.startsWith("prime") && partSuffixKeywords.any { nxtLow.contains(it) }
                ) {
                    combined.add("$cur $nxt")
                    i += 2
                    continue
                }
            }
            combined.add(cur)
            i++
        }
        val results = mutableListOf<PrimeMatchResult>()
        val seen = mutableSetOf<String>()
        for (c in combined) {
            val m = lookupSingle(c)
            if (m.matched && m.item != null && seen.add(m.item.slug)) {
                results.add(m)
            }
        }
        return results
    }

    /** Search Prime prices & all 3,893 WM items by Chinese or English query. */
    fun searchPrime(query: String, limit: Int = 30): List<PrimePriceItem> {
        val q = query.trim().lowercase()
        if (q.isEmpty()) return store.primePrices.sortedByDescending { it.platPrice }.take(limit)
        return store.primePrices
            .filter { it.zhName.lowercase().contains(q) || it.enName.lowercase().contains(q) }
            .sortedWith(
                compareByDescending<PrimePriceItem> { it.zhName.lowercase().startsWith(q) || it.enName.lowercase().startsWith(q) }
                    .thenByDescending { it.platPrice }
            )
            .take(limit)
    }

    fun searchWmDict(query: String, limit: Int = 30): List<WmDictItem> {
        val q = query.trim().lowercase()
        if (q.isEmpty()) return store.wmItems.take(limit)
        return store.wmItems
            .filter { it.zhName.lowercase().contains(q) || it.enName.lowercase().contains(q) || it.slug.contains(q) }
            .sortedByDescending { it.zhName.lowercase().startsWith(q) || it.enName.lowercase().startsWith(q) }
            .take(limit)
    }

    companion object {
        /** Normalized Levenshtein similarity in [0.0, 1.0]. */
        fun similarity(a: String, b: String): Double {
            if (a == b) return 1.0
            if (a.isEmpty() || b.isEmpty()) return 0.0
            val maxLen = max(a.length, b.length)
            if (abs(a.length - b.length).toDouble() / maxLen > 0.45) return 0.0

            val prev = IntArray(b.length + 1) { it }
            val curr = IntArray(b.length + 1)
            for (i in 1..a.length) {
                curr[0] = i
                val ca = a[i - 1]
                for (j in 1..b.length) {
                    val cost = if (ca == b[j - 1]) 0 else 1
                    curr[j] = min(min(curr[j - 1] + 1, prev[j] + 1), prev[j - 1] + cost)
                }
                System.arraycopy(curr, 0, prev, 0, b.length + 1)
            }
            return 1.0 - prev[b.length].toDouble() / maxLen
        }
    }
}
