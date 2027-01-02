package com.yjgame.rivenlens.core

import com.yjgame.rivenlens.data.AssetDataStore
import com.yjgame.rivenlens.ui.i18n.tr
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

data class UserMarketOrder(
    val orderId: String,
    val itemId: String,
    val slug: String,
    val zhName: String,
    val enName: String,
    val orderType: String, // "sell" or "buy"
    val platinum: Int,
    val quantity: Int,
    val rank: Int?,
    val visible: Boolean,
    // Enriched asynchronously via Top-10 market check:
    val marketMinPrice: Int? = null,
    val marketAvgTop10: Double? = null,
    val volume48h: Int? = null
) {
    /** Positive means my price is above market avg; negative means below. */
    val diffPercent: Double?
        get() {
            val avg = marketAvgTop10 ?: return null
            if (avg <= 0.0) return null
            return ((platinum - avg) / avg) * 100.0
        }
}

data class OnlineOrderEntry(
    val ingameName: String,
    val platinum: Int,
    val quantity: Int,
    val modRank: Int? = null
)

data class Top10MarketSummary(
    val minPrice: Int,
    val maxPrice: Int,
    val avgPrice: Double,
    val sampleCount: Int,
    val orders: List<OnlineOrderEntry> = emptyList()
)

/**
 * Zero-auth read-only Warframe.market v2 client for personal order dashboard & item price checks.
 * All requests pass through [WmRateLimiter] (<= 2.5 req/s).
 */
class WmOrdersClient(private val store: AssetDataStore) {

    private val itemsById by lazy { store.wmItems.associateBy { it.id } }

    suspend fun fetchUserOrders(ingameName: String): List<UserMarketOrder> = withContext(Dispatchers.IO) {
        val slug = ingameName.trim().lowercase().replace(' ', '_')
        if (slug.isEmpty()) return@withContext emptyList()
        val url = "https://api.warframe.market/v2/orders/user/$slug"
        WmRateLimiter.executeWmGet(url) { resp ->
            if (!resp.isSuccessful) {
                throw IllegalStateException(
                    tr(
                        "WM 返回 HTTP ${resp.code}，请检查游戏内 ID 是否正确",
                        "WM returned HTTP ${resp.code}. Please check your in-game name."
                    )
                )
            }
            val body = resp.body?.string().orEmpty()
            parseUserOrdersV2(body)
        }
    }

    fun parseUserOrdersV2(rawJson: String): List<UserMarketOrder> {
        val root = JSONObject(rawJson)
        val dataArr = root.optJSONArray("data") ?: JSONArray()
        val result = ArrayList<UserMarketOrder>(dataArr.length())
        for (i in 0 until dataArr.length()) {
            val o = dataArr.optJSONObject(i) ?: continue
            val itemId = o.optString("itemId", "")
            val dict = itemsById[itemId]
            val slug = dict?.slug ?: itemId
            val rank = if (o.has("rank") && !o.isNull("rank")) o.optInt("rank") else null
            result.add(
                UserMarketOrder(
                    orderId = o.optString("id", "$i"),
                    itemId = itemId,
                    slug = slug,
                    zhName = dict?.zhName?.ifEmpty { dict.enName } ?: slug,
                    enName = dict?.enName ?: slug,
                    orderType = o.optString("type", "sell").lowercase(),
                    platinum = o.optInt("platinum", 0),
                    quantity = o.optInt("quantity", 1),
                    rank = rank,
                    visible = o.optBoolean("visible", true)
                )
            )
        }
        return result
    }

    suspend fun fetchTop10Online(
        slug: String,
        orderType: String = "sell",
        modRank: Int? = null
    ): Top10MarketSummary? = withContext(Dispatchers.IO) {
        val url = "https://api.warframe.market/v2/orders/item/$slug"
        WmRateLimiter.executeWmGet(url) { resp ->
            if (!resp.isSuccessful) return@executeWmGet null
            val body = resp.body?.string().orEmpty()
            parseTop10V2(body, orderType, modRank)
        }
    }

    fun parseTop10V2(rawJson: String, orderType: String, modRank: Int?): Top10MarketSummary? {
        val root = JSONObject(rawJson)
        val dataArr = root.optJSONArray("data") ?: return null
        val entries = mutableListOf<OnlineOrderEntry>()
        for (i in 0 until dataArr.length()) {
            val o = dataArr.optJSONObject(i) ?: continue
            if (!o.optString("type", "").equals(orderType, ignoreCase = true)) continue
            val user = o.optJSONObject("user")
            val status = user?.optString("status", "")?.lowercase() ?: ""
            if (status != "ingame") continue
            val rankVal = if (o.has("rank") && !o.isNull("rank")) o.optInt("rank", -1).takeIf { it >= 0 } else null
            if (modRank != null && rankVal != null && rankVal != modRank) continue
            val p = o.optInt("platinum", 0)
            if (p <= 0) continue
            val seller = user?.optString("ingameName", "")?.ifBlank {
                user.optString("ingame_name", "")
            }?.trim().orEmpty().ifBlank { "Tenno" }
            val qty = o.optInt("quantity", 1).coerceAtLeast(1)
            entries.add(OnlineOrderEntry(ingameName = seller, platinum = p, quantity = qty, modRank = rankVal))
        }
        if (entries.isEmpty()) return null
        val sorted = if (orderType.equals("buy", ignoreCase = true)) {
            entries.sortedByDescending { it.platinum }
        } else {
            entries.sortedBy { it.platinum }
        }
        val top = sorted.take(10)
        return Top10MarketSummary(
            minPrice = top.minOf { it.platinum },
            maxPrice = top.maxOf { it.platinum },
            avgPrice = top.map { it.platinum }.average(),
            sampleCount = top.size,
            orders = top
        )
    }

    companion object {
        fun buildWhisperCommand(ingameName: String, enItemName: String, platinum: Int): String {
            return "/w $ingameName Hi! I want to buy: \"$enItemName\" for $platinum platinum. (warframe.market)"
        }
    }
}
