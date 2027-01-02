package com.yjgame.rivenlens.ui.screens

import android.content.Intent
import android.content.res.Configuration
import android.net.Uri
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.OpenInNew
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.outlined.FavoriteBorder
import androidx.compose.material3.*
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import com.yjgame.rivenlens.core.UserMarketOrder
import com.yjgame.rivenlens.core.WmOrdersClient
import com.yjgame.rivenlens.data.PrefsStore
import com.yjgame.rivenlens.data.WishlistItem
import com.yjgame.rivenlens.data.WishlistStore
import com.yjgame.rivenlens.ui.i18n.isEnglish
import com.yjgame.rivenlens.ui.i18n.pickLang
import com.yjgame.rivenlens.ui.i18n.tr
import com.yjgame.rivenlens.ui.theme.*
import kotlinx.coroutines.launch

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun MyOrdersScreen(client: WmOrdersClient, prefsStore: PrefsStore) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val wishlistStore = remember(context) { WishlistStore.getInstance(context) }
    val wishlistItems by wishlistStore.items.collectAsState()
    val wishlistedIds = remember(wishlistItems) { wishlistItems.map { it.id }.toSet() }

    val wmUsername by prefsStore.wmUsernameFlow.collectAsState()
    var orders by remember { mutableStateOf<List<UserMarketOrder>>(emptyList()) }
    var loading by remember { mutableStateOf(false) }
    var errorMsg by remember { mutableStateOf<String?>(null) }
    var visibleOnly by remember { mutableStateOf(true) }
    var query by remember { mutableStateOf("") }
    var diffFilter by remember { mutableStateOf("ALL") } // ALL / HIGH / LOW

    fun loadOrders(targetName: String = wmUsername) {
        val name = targetName.trim()
        if (name.isEmpty()) {
            orders = emptyList()
            errorMsg = tr(
                "请先前往「设置」填写 Warframe.market 游戏内 ID（零登录只读）",
                "Please set your Warframe.market IGN in Settings first (read-only)"
            )
            return
        }
        scope.launch {
            loading = true
            errorMsg = null
            try {
                val list = client.fetchUserOrders(name)
                orders = list
                // Background Top-10 price sync (strictly throttled by WmRateLimiter <= 2.5 req/s)
                val mutable = list.toMutableList()
                for (i in mutable.indices) {
                    val o = mutable[i]
                    if (visibleOnly && !o.visible) continue
                    val summary = runCatching {
                        client.fetchTop10Online(o.slug, o.orderType, o.rank)
                    }.getOrNull()
                    if (summary != null) {
                        mutable[i] = o.copy(
                            marketMinPrice = summary.minPrice,
                            marketAvgTop10 = summary.avgPrice
                        )
                        orders = mutable.toList()
                    }
                }
            } catch (e: Exception) {
                errorMsg = e.message ?: tr("拉取挂单失败", "Failed to fetch orders")
            } finally {
                loading = false
            }
        }
    }

    LaunchedEffect(wmUsername) {
        if (wmUsername.isNotBlank()) {
            loadOrders(wmUsername)
        } else {
            orders = emptyList()
            errorMsg = tr(
                "请先前往「设置」填写 Warframe.market 游戏内 ID（零登录只读）",
                "Please set your Warframe.market IGN in Settings first (read-only)"
            )
        }
    }

    val isCompactHeight = LocalConfiguration.current.let {
        it.orientation == Configuration.ORIENTATION_LANDSCAPE || it.screenHeightDp < 500
    }

    val q = query.trim().lowercase()
    val filtered = orders.filter { o ->
        val visOk = !visibleOnly || o.visible
        val qOk = q.isEmpty() || o.zhName.lowercase().contains(q) || o.enName.lowercase().contains(q)
        val d = o.diffPercent
        val diffOk = when (diffFilter) {
            "HIGH" -> d != null && d > 15.0
            "LOW" -> d != null && d < -15.0
            else -> true
        }
        visOk && qOk && diffOk
    }

    val chipColors = FilterChipDefaults.filterChipColors(
        selectedContainerColor = OrokinGold,
        selectedLabelColor = OnAccentText,
        containerColor = SurfaceElevated,
        labelColor = TextPrimary
    )

    if (isCompactHeight) {
        Column(Modifier.fillMaxSize()) {
            Surface(
                color = SurfaceCard,
                modifier = Modifier.fillMaxWidth()
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(min = 44.dp)
                        .padding(horizontal = 10.dp, vertical = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Text(
                        tr("挂单", "Orders"),
                        style = MaterialTheme.typography.titleMedium,
                        color = OrokinGold,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1,
                        softWrap = false
                    )
                    Row(
                        modifier = Modifier
                            .weight(1f)
                            .horizontalScroll(rememberScrollState()),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        FilterChip(
                            selected = visibleOnly,
                            onClick = { visibleOnly = !visibleOnly },
                            modifier = Modifier.heightIn(min = 30.dp),
                            colors = chipColors,
                            border = FilterChipDefaults.filterChipBorder(
                                enabled = true,
                                selected = visibleOnly,
                                borderColor = BorderInk,
                                selectedBorderColor = OrokinGold
                            ),
                            label = { Text(tr("仅可见", "Visible"), maxLines = 1, softWrap = false, style = MaterialTheme.typography.labelMedium) }
                        )
                        FilterChip(
                            selected = diffFilter == "ALL",
                            onClick = { diffFilter = "ALL" },
                            modifier = Modifier.heightIn(min = 30.dp),
                            colors = chipColors,
                            border = FilterChipDefaults.filterChipBorder(
                                enabled = true,
                                selected = diffFilter == "ALL",
                                borderColor = BorderInk,
                                selectedBorderColor = OrokinGold
                            ),
                            label = { Text(tr("全部", "All"), maxLines = 1, softWrap = false, style = MaterialTheme.typography.labelMedium) }
                        )
                        FilterChip(
                            selected = diffFilter == "HIGH",
                            onClick = { diffFilter = "HIGH" },
                            modifier = Modifier.heightIn(min = 30.dp),
                            colors = chipColors,
                            border = FilterChipDefaults.filterChipBorder(
                                enabled = true,
                                selected = diffFilter == "HIGH",
                                borderColor = BorderInk,
                                selectedBorderColor = OrokinGold
                            ),
                            label = { Text(tr("▲ 偏高", "▲ High"), maxLines = 1, softWrap = false, style = MaterialTheme.typography.labelMedium) }
                        )
                        FilterChip(
                            selected = diffFilter == "LOW",
                            onClick = { diffFilter = "LOW" },
                            modifier = Modifier.heightIn(min = 30.dp),
                            colors = chipColors,
                            border = FilterChipDefaults.filterChipBorder(
                                enabled = true,
                                selected = diffFilter == "LOW",
                                borderColor = BorderInk,
                                selectedBorderColor = OrokinGold
                            ),
                            label = { Text(tr("▼ 偏低", "▼ Low"), maxLines = 1, softWrap = false, style = MaterialTheme.typography.labelMedium) }
                        )
                    }
                }
            }
            HorizontalDivider(color = BorderInk)

            errorMsg?.let {
                Text(
                    it,
                    color = CrimsonAlert,
                    style = MaterialTheme.typography.bodySmall,
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp)
                )
            }

            PullToRefreshBox(
                isRefreshing = loading,
                onRefresh = { loadOrders() },
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth()
                    .padding(horizontal = 10.dp, vertical = 6.dp)
            ) {
                LazyColumn(
                    modifier = Modifier.fillMaxSize(),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                    contentPadding = PaddingValues(bottom = 8.dp)
                ) {
                    item(key = "landscape_inputs") {
                        CompactOrdersSearchBox(
                            value = query,
                            onValueChange = { query = it },
                            placeholder = tr("中/英文筛选物品...", "Filter items..."),
                            modifier = Modifier.fillMaxWidth()
                        )
                    }
                    if (loading && orders.isEmpty()) {
                        item(key = "landscape_loading") {
                            Box(
                                Modifier
                                    .fillMaxWidth()
                                    .padding(vertical = 24.dp),
                                contentAlignment = Alignment.Center
                            ) {
                                CircularProgressIndicator(color = OrokinGold)
                            }
                        }
                    } else {
                        items(filtered, key = { it.orderId }) { o ->
                            val wishId = o.slug.ifBlank { o.enName.lowercase() }
                            OrderCard(
                                order = o,
                                compact = true,
                                isWishlisted = wishId in wishlistedIds,
                                onToggleWishlist = {
                                    wishlistStore.toggle(
                                        WishlistItem(
                                            id = wishId,
                                            nameZh = o.zhName,
                                            nameEn = o.enName,
                                            category = if (o.orderType == "sell") "挂单·出售" else "挂单·求购",
                                            targetPlat = o.platinum
                                        )
                                    )
                                },
                                onOpenMarket = {
                                    val intent = Intent(Intent.ACTION_VIEW, Uri.parse("https://warframe.market/items/${o.slug}"))
                                    context.startActivity(intent)
                                }
                            )
                        }
                    }
                }
            }
        }
        return
    }

    Column(Modifier.fillMaxSize().padding(horizontal = 10.dp, vertical = 4.dp)) {
        Text(
            tr(
                "显示 ${filtered.size} / ${orders.size} 条挂单 · 零鉴权只读",
                "Showing ${filtered.size} / ${orders.size} orders · Read-only"
            ),
            style = MaterialTheme.typography.labelSmall,
            color = TextSecondary,
            maxLines = 1,
            softWrap = false,
            modifier = Modifier.padding(top = 4.dp, bottom = 4.dp)
        )

        errorMsg?.let { Text(it, color = CrimsonAlert, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(bottom = 4.dp)) }

        PullToRefreshBox(
            isRefreshing = loading,
            onRefresh = { loadOrders() },
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
        ) {
            if (loading && orders.isEmpty()) {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(color = OrokinGold)
                }
            } else {
                LazyColumn(
                    modifier = Modifier.fillMaxSize(),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                    contentPadding = PaddingValues(bottom = 8.dp)
                ) {
                    items(filtered, key = { it.orderId }) { o ->
                        val wishId = o.slug.ifBlank { o.enName.lowercase() }
                        OrderCard(
                            order = o,
                            compact = false,
                            isWishlisted = wishId in wishlistedIds,
                            onToggleWishlist = {
                                wishlistStore.toggle(
                                    WishlistItem(
                                        id = wishId,
                                        nameZh = o.zhName,
                                        nameEn = o.enName,
                                        category = if (o.orderType == "sell") "挂单·出售" else "挂单·求购",
                                        targetPlat = o.platinum
                                    )
                                )
                            },
                            onOpenMarket = {
                                val intent = Intent(Intent.ACTION_VIEW, Uri.parse("https://warframe.market/items/${o.slug}"))
                                context.startActivity(intent)
                            }
                        )
                    }
                }
            }
        }

        HorizontalDivider(color = BorderInk)
        Surface(
            color = SurfaceCard,
            shape = RoundedCornerShape(10.dp),
            border = BorderStroke(1.dp, BorderInk),
            modifier = Modifier
                .fillMaxWidth()
                .padding(top = 6.dp)
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 8.dp, vertical = 6.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                CompactOrdersSearchBox(
                    value = query,
                    onValueChange = { query = it },
                    placeholder = tr("中/英文筛选物品...", "Filter items..."),
                    modifier = Modifier.fillMaxWidth()
                )
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .horizontalScroll(rememberScrollState()),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    FilterChip(
                        selected = visibleOnly,
                        onClick = { visibleOnly = !visibleOnly },
                        modifier = Modifier.heightIn(min = 32.dp),
                        colors = chipColors,
                        border = FilterChipDefaults.filterChipBorder(
                            enabled = true,
                            selected = visibleOnly,
                            borderColor = BorderInk,
                            selectedBorderColor = OrokinGold
                        ),
                        label = { Text(tr("仅可见", "Visible"), maxLines = 1, softWrap = false, style = MaterialTheme.typography.labelMedium) }
                    )
                    FilterChip(
                        selected = diffFilter == "ALL",
                        onClick = { diffFilter = "ALL" },
                        modifier = Modifier.heightIn(min = 32.dp),
                        colors = chipColors,
                        border = FilterChipDefaults.filterChipBorder(
                            enabled = true,
                            selected = diffFilter == "ALL",
                            borderColor = BorderInk,
                            selectedBorderColor = OrokinGold
                        ),
                        label = { Text(tr("全部", "All"), maxLines = 1, softWrap = false, style = MaterialTheme.typography.labelMedium) }
                    )
                    FilterChip(
                        selected = diffFilter == "HIGH",
                        onClick = { diffFilter = "HIGH" },
                        modifier = Modifier.heightIn(min = 32.dp),
                        colors = chipColors,
                        border = FilterChipDefaults.filterChipBorder(
                            enabled = true,
                            selected = diffFilter == "HIGH",
                            borderColor = BorderInk,
                            selectedBorderColor = OrokinGold
                        ),
                        label = { Text(tr("▲ 偏高", "▲ High"), maxLines = 1, softWrap = false, style = MaterialTheme.typography.labelMedium) }
                    )
                    FilterChip(
                        selected = diffFilter == "LOW",
                        onClick = { diffFilter = "LOW" },
                        modifier = Modifier.heightIn(min = 32.dp),
                        colors = chipColors,
                        border = FilterChipDefaults.filterChipBorder(
                            enabled = true,
                            selected = diffFilter == "LOW",
                            borderColor = BorderInk,
                            selectedBorderColor = OrokinGold
                        ),
                        label = { Text(tr("▼ 偏低", "▼ Low"), maxLines = 1, softWrap = false, style = MaterialTheme.typography.labelMedium) }
                    )
                }
            }
        }
    }
}

@Composable
private fun CompactOrdersSearchBox(
    value: String,
    onValueChange: (String) -> Unit,
    placeholder: String,
    modifier: Modifier = Modifier
) {
    Surface(
        color = SurfaceElevated,
        shape = RoundedCornerShape(8.dp),
        border = BorderStroke(1.dp, BorderInk),
        modifier = modifier.heightIn(min = 38.dp)
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 10.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp)
        ) {
            Icon(
                imageVector = Icons.Filled.Search,
                contentDescription = null,
                tint = TextSecondary,
                modifier = Modifier.size(16.dp)
            )
            Box(
                modifier = Modifier.weight(1f),
                contentAlignment = Alignment.CenterStart
            ) {
                if (value.isEmpty()) {
                    Text(
                        text = placeholder,
                        style = MaterialTheme.typography.bodySmall,
                        color = TextSecondary,
                        maxLines = 1,
                        softWrap = false,
                        overflow = TextOverflow.Ellipsis
                    )
                }
                BasicTextField(
                    value = value,
                    onValueChange = onValueChange,
                    singleLine = true,
                    textStyle = MaterialTheme.typography.bodySmall.copy(color = TextPrimary),
                    cursorBrush = SolidColor(OrokinGold),
                    modifier = Modifier.fillMaxWidth()
                )
            }
            if (value.isNotEmpty()) {
                Icon(
                    imageVector = Icons.Filled.Close,
                    contentDescription = tr("清空", "Clear"),
                    tint = TextSecondary,
                    modifier = Modifier
                        .size(16.dp)
                        .clickable { onValueChange("") }
                )
            }
        }
    }
}

@Composable
private fun OrderCard(
    order: UserMarketOrder,
    compact: Boolean,
    isWishlisted: Boolean,
    onToggleWishlist: () -> Unit,
    onOpenMarket: () -> Unit
) {
    val diff = order.diffPercent
    val diffColor = when {
        diff == null -> TextSecondary
        diff > 15.0 -> AmberWarn
        diff < -15.0 -> EmeraldOk
        else -> TextSecondary
    }
    val buyPrefix = if (order.orderType == "buy") tr("[收] ", "[WTB] ") else ""
    val rankTag = order.rank?.let { " · R$it" } ?: ""
    val qtySuffix = if (order.quantity > 0) " ×${order.quantity}" else ""
    val primaryName = pickLang(order.zhName, order.enName)
    val secondaryName = if (isEnglish()) order.zhName else order.enName
    val titleText = "$buyPrefix$primaryName$rankTag$qtySuffix"

    Card(
        colors = CardDefaults.cardColors(containerColor = SurfaceCard),
        border = BorderStroke(1.dp, BorderInk)
    ) {
        Column(
            Modifier
                .fillMaxWidth()
                .padding(horizontal = 10.dp, vertical = if (compact) 6.dp else 7.dp),
            verticalArrangement = Arrangement.spacedBy(2.dp)
        ) {
            // Row 1: Item name + qty on left, wishlist & WM link on right
            Row(
                Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = titleText,
                    modifier = Modifier.weight(1f),
                    style = MaterialTheme.typography.bodyMedium,
                    fontWeight = FontWeight.Bold,
                    color = TextPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(2.dp)
                ) {
                    IconButton(
                        onClick = onToggleWishlist,
                        modifier = Modifier.size(28.dp)
                    ) {
                        Icon(
                            imageVector = if (isWishlisted) Icons.Filled.Favorite else Icons.Outlined.FavoriteBorder,
                            contentDescription = tr("愿望单", "Wishlist"),
                            tint = if (isWishlisted) CrimsonAlert else TextSecondary,
                            modifier = Modifier.size(18.dp)
                        )
                    }
                    IconButton(
                        onClick = onOpenMarket,
                        modifier = Modifier.size(28.dp)
                    ) {
                        Icon(
                            Icons.AutoMirrored.Filled.OpenInNew,
                            contentDescription = tr("打开 WM", "Open WM"),
                            tint = VoidCyan,
                            modifier = Modifier.size(18.dp)
                        )
                    }
                }
            }

            // Row 2: Compact secondary subtitle
            if (secondaryName.isNotBlank() && secondaryName != primaryName) {
                Text(
                    text = secondaryName,
                    style = MaterialTheme.typography.labelSmall,
                    color = TextSecondary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
            }

            // Row 3: Single compact line merging my price + market summary (tabular numerals)
            val priceLine = buildAnnotatedString {
                withStyle(SpanStyle(color = OrokinGold, fontWeight = FontWeight.Bold)) {
                    append("${order.platinum}p")
                }
                val minP = order.marketMinPrice
                val avgP = order.marketAvgTop10
                if (minP != null && avgP != null) {
                    withStyle(SpanStyle(color = diffColor, fontWeight = FontWeight.Medium)) {
                        append(
                            tr(
                                "  最低 ${minP}p · 均价 ${"%.0f".format(avgP)}p (${"%+.0f%%".format(diff ?: 0.0)})",
                                "  Min ${minP}p · Avg ${"%.0f".format(avgP)}p (${"%+.0f%%".format(diff ?: 0.0)})"
                            )
                        )
                    }
                }
            }
            Text(
                text = priceLine,
                style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
        }
    }
}
