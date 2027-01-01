package com.yjgame.rivenlens.ui.screens

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Clear
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.FavoriteBorder
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.KeyboardArrowUp
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.yjgame.rivenlens.data.AssetDataStore
import com.yjgame.rivenlens.data.PrimePriceItem
import com.yjgame.rivenlens.data.WishlistItem
import com.yjgame.rivenlens.data.WishlistStore
import com.yjgame.rivenlens.ui.i18n.ActiveAppLang
import com.yjgame.rivenlens.ui.i18n.AppLang
import com.yjgame.rivenlens.ui.i18n.tr
import com.yjgame.rivenlens.ui.theme.*
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

private data class RelicDropReward(
    val nameEn: String,
    val nameZh: String,
    val rarity: String,
    val intactChance: Double,
    val radiantChance: Double,
    val ducats: Int,
    val platPrice: Double
)

private data class RelicSourceNode(
    val planetZh: String,
    val planetEn: String,
    val nodeZh: String,
    val nodeEn: String,
    val missionZh: String,
    val missionEn: String,
    val rotation: String
)

private data class RelicWikiEntry(
    val id: String,
    val tier: String,
    val code: String,
    val nameEn: String,
    val nameZh: String,
    val rawStatus: String,
    val filterStatus: String,
    val drops: List<RelicDropReward>,
    val sources: List<RelicSourceNode>,
    val intactExpPlat: Double,
    val radiantExpPlat: Double,
    val intactExpDucats: Double,
    val radiantExpDucats: Double
)

private data class AyaFarmSpot(
    val nodeZh: String,
    val nodeEn: String,
    val avgMin: Double,
    val dropChance: Double,
    val noteZh: String,
    val noteEn: String
)

private data class RelicCatalogBundle(
    val relics: List<RelicWikiEntry> = emptyList(),
    val ayaSpots: List<AyaFarmSpot> = emptyList()
)

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun RelicWikiSubTab(
    isCompactHeight: Boolean,
    showFilterSheet: Boolean = false,
    onDismissFilterSheet: () -> Unit = {},
    onJumpToPriceSearch: (String) -> Unit = {}
) {
    val context = LocalContext.current
    val store = remember(context) { AssetDataStore.getInstance(context) }
    val wishlistStore = remember(context) { WishlistStore.getInstance(context) }
    val wishlistItems by wishlistStore.items.collectAsState()

    val wishlistIds = remember(wishlistItems) { wishlistItems.map { it.id }.toSet() }
    val wishlistNamesLower = remember(wishlistItems) {
        buildSet {
            wishlistItems.forEach { item ->
                if (item.nameEn.isNotBlank()) add(item.nameEn.trim().lowercase())
                if (item.nameZh.isNotBlank()) add(item.nameZh.trim().lowercase())
            }
        }
    }

    var eraFilter by remember { mutableStateOf("ALL") }
    var statusFilter by remember { mutableStateOf("ALL") }
    var searchQuery by remember { mutableStateOf("") }
    var expandedIds by remember { mutableStateOf(emptySet<String>()) }
    var ayaExpanded by remember { mutableStateOf(false) }
    var bundle by remember { mutableStateOf<RelicCatalogBundle?>(null) }
    var loading by remember { mutableStateOf(true) }

    LaunchedEffect(store) {
        loading = true
        bundle = withContext(Dispatchers.IO) { loadRelicCatalog(store) }
        loading = false
    }

    val isEn = ActiveAppLang == AppLang.EN_US
    val cardVertPad = if (isCompactHeight) 8.dp else 10.dp

    val eraOptions = remember(ActiveAppLang) {
        listOf(
            "ALL" to tr("全纪元", "All Eras"),
            "Lith" to tr("古纪", "Lith"),
            "Meso" to tr("前纪", "Meso"),
            "Neo" to tr("中纪", "Neo"),
            "Axi" to tr("后纪", "Axi"),
            "Requiem" to tr("安魂", "Requiem"),
            "Vanguard" to tr("先锋", "Vanguard")
        )
    }

    val statusOptions = remember(ActiveAppLang) {
        listOf(
            "ALL" to tr("全部", "All"),
            "active" to tr("常规在池", "Active"),
            "resurgence" to tr("Prime 重生", "Resurgence"),
            "tau_legends" to tr("Tau 永久", "Tau Perm"),
            "vaulted" to tr("已入库", "Vaulted")
        )
    }

    val activeFilterSummary = remember(eraFilter, statusFilter, eraOptions, statusOptions) {
        buildList {
            if (eraFilter != "ALL") {
                eraOptions.firstOrNull { it.first == eraFilter }?.second?.let { add(it) }
            }
            if (statusFilter != "ALL") {
                statusOptions.firstOrNull { it.first == statusFilter }?.second?.let { add(it) }
            }
        }.joinToString(" · ")
    }

    Column(modifier = Modifier.fillMaxSize()) {
        if (isCompactHeight) {
            Box(modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp)) {
                CompactCodexSearchField(
                    value = searchQuery,
                    onValueChange = { searchQuery = it },
                    placeholder = tr("搜索...", "Search..."),
                    inBottomDock = false
                )
            }
        }

        if (loading || bundle == null) {
            Box(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth(),
                contentAlignment = Alignment.Center
            ) {
                CircularProgressIndicator(color = OrokinGold)
            }
        } else {
            val data = bundle!!
            val q = searchQuery.trim().lowercase()
            val filtered = remember(data.relics, eraFilter, statusFilter, q) {
                data.relics.filter { r ->
                    val eraOk = eraFilter == "ALL" || r.tier.equals(eraFilter, ignoreCase = true)
                    val statusOk = statusFilter == "ALL" || r.filterStatus == statusFilter
                    val queryOk = q.isEmpty() ||
                        r.nameZh.lowercase().contains(q) ||
                        r.nameEn.lowercase().contains(q) ||
                        "${r.tier} ${r.code}".lowercase().contains(q) ||
                        r.drops.any { d ->
                            d.nameZh.lowercase().contains(q) || d.nameEn.lowercase().contains(q)
                        }
                    eraOk && statusOk && queryOk
                }
            }

            Column(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth()
                    .padding(horizontal = 10.dp)
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(start = 2.dp, end = 2.dp, top = 4.dp, bottom = 4.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = buildString {
                            append(
                                tr(
                                    "共 ${filtered.size} / ${data.relics.size} 个遗物",
                                    "${filtered.size} / ${data.relics.size} relics"
                                )
                            )
                            if (activeFilterSummary.isNotBlank()) {
                                append(" · ")
                                append(activeFilterSummary)
                            }
                        },
                        style = MaterialTheme.typography.labelSmall,
                        color = if (activeFilterSummary.isNotBlank()) OrokinGold else TextSecondary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }

                LazyColumn(
                    modifier = Modifier.weight(1f),
                    verticalArrangement = Arrangement.spacedBy(if (isCompactHeight) 6.dp else 8.dp),
                    contentPadding = PaddingValues(bottom = 10.dp)
                ) {
                    if (statusFilter == "resurgence" && data.ayaSpots.isNotEmpty()) {
                        item(key = "aya_farm_card") {
                            AyaRecommendationCard(
                                spots = data.ayaSpots,
                                isEn = isEn,
                                expanded = ayaExpanded,
                                onToggle = { ayaExpanded = !ayaExpanded }
                            )
                        }
                    }

                    if (filtered.isEmpty()) {
                        item(key = "relic_empty") {
                            Surface(
                                color = SurfaceCard,
                                shape = RoundedCornerShape(10.dp),
                                border = BorderStroke(1.dp, BorderInk),
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(vertical = 12.dp)
                            ) {
                                Text(
                                    text = tr("没有匹配的遗物，试试切换纪元/状态或清空搜索词。", "No matching relics. Try changing era/status filters."),
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = TextSecondary,
                                    modifier = Modifier.padding(16.dp)
                                )
                            }
                        }
                    } else {
                        items(filtered, key = { it.id }) { relic ->
                            val expanded = relic.id in expandedIds
                            val isRelicWishlisted = relic.id in wishlistIds
                            val hasWishlistedPart = relic.drops.any { d ->
                                isPartInWishlist(d, wishlistIds, wishlistNamesLower)
                            }
                            RelicCard(
                                relic = relic,
                                isEn = isEn,
                                expanded = expanded,
                                isRelicWishlisted = isRelicWishlisted,
                                hasWishlistedPart = hasWishlistedPart,
                                wishlistIds = wishlistIds,
                                wishlistNamesLower = wishlistNamesLower,
                                vertPad = cardVertPad,
                                onToggleExpand = {
                                    expandedIds = if (expanded) expandedIds - relic.id else expandedIds + relic.id
                                },
                                onToggleRelicWishlist = {
                                    wishlistStore.toggle(
                                        WishlistItem(
                                            id = relic.id,
                                            nameZh = relic.nameZh,
                                            nameEn = relic.nameEn,
                                            category = "遗物"
                                        )
                                    )
                                },
                                onTogglePartWishlist = { drop ->
                                    val partId = "part:${drop.nameEn.lowercase()}"
                                    wishlistStore.toggle(
                                        WishlistItem(
                                            id = partId,
                                            nameZh = drop.nameZh.ifBlank { drop.nameEn },
                                            nameEn = drop.nameEn.ifBlank { drop.nameZh },
                                            category = "部件"
                                        )
                                    )
                                },
                                onJumpToPriceSearch = onJumpToPriceSearch
                            )
                        }
                    }
                }
            }
        }

        if (!isCompactHeight) {
            HorizontalDivider(color = BorderInk, thickness = 1.dp)
            Surface(
                color = SurfaceCard,
                modifier = Modifier.fillMaxWidth()
            ) {
                Box(modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp)) {
                    CompactCodexSearchField(
                        value = searchQuery,
                        onValueChange = { searchQuery = it },
                        placeholder = tr("搜索...", "Search..."),
                        inBottomDock = true
                    )
                }
            }
        }
    }

    if (showFilterSheet) {
        ModalBottomSheet(
            onDismissRequest = onDismissFilterSheet,
            containerColor = SurfaceCard,
            contentColor = TextPrimary
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 8.dp)
                    .navigationBarsPadding(),
                verticalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = tr("遗物筛选", "Relic Filters"),
                        style = MaterialTheme.typography.titleMedium,
                        color = OrokinGold,
                        fontWeight = FontWeight.Bold
                    )
                    TextButton(
                        onClick = {
                            eraFilter = "ALL"
                            statusFilter = "ALL"
                        }
                    ) {
                        Text(
                            text = tr("重置筛选", "Reset"),
                            style = MaterialTheme.typography.labelLarge,
                            color = VoidCyan
                        )
                    }
                }

                Text(
                    text = tr("纪元", "Era"),
                    style = MaterialTheme.typography.labelMedium,
                    color = TextSecondary,
                    fontWeight = FontWeight.SemiBold
                )
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    eraOptions.forEach { (key, label) ->
                        val selected = eraFilter == key
                        FilterChip(
                            selected = selected,
                            onClick = { eraFilter = key },
                            modifier = Modifier.heightIn(min = 34.dp),
                            label = {
                                Text(
                                    text = label,
                                    style = MaterialTheme.typography.labelMedium,
                                    maxLines = 1,
                                    softWrap = false
                                )
                            },
                            colors = FilterChipDefaults.filterChipColors(
                                selectedContainerColor = OrokinGold,
                                selectedLabelColor = OnAccentText,
                                containerColor = SurfaceElevated,
                                labelColor = TextPrimary
                            ),
                            border = FilterChipDefaults.filterChipBorder(
                                enabled = true,
                                selected = selected,
                                borderColor = BorderInk,
                                selectedBorderColor = OrokinGold,
                                borderWidth = 1.dp,
                                selectedBorderWidth = 1.dp
                            )
                        )
                    }
                }

                Text(
                    text = tr("遗物池状态", "Pool Status"),
                    style = MaterialTheme.typography.labelMedium,
                    color = TextSecondary,
                    fontWeight = FontWeight.SemiBold
                )
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    statusOptions.forEach { (key, label) ->
                        val selected = statusFilter == key
                        FilterChip(
                            selected = selected,
                            onClick = { statusFilter = key },
                            modifier = Modifier.heightIn(min = 34.dp),
                            label = {
                                Text(
                                    text = label,
                                    style = MaterialTheme.typography.labelMedium,
                                    maxLines = 1,
                                    softWrap = false
                                )
                            },
                            colors = FilterChipDefaults.filterChipColors(
                                selectedContainerColor = VoidCyan,
                                selectedLabelColor = OnAccentText,
                                containerColor = SurfaceElevated,
                                labelColor = TextPrimary
                            ),
                            border = FilterChipDefaults.filterChipBorder(
                                enabled = true,
                                selected = selected,
                                borderColor = BorderInk,
                                selectedBorderColor = VoidCyan,
                                borderWidth = 1.dp,
                                selectedBorderWidth = 1.dp
                            )
                        )
                    }
                }

                Button(
                    onClick = onDismissFilterSheet,
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(min = 40.dp),
                    shape = RoundedCornerShape(8.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = OrokinGold,
                        contentColor = OnAccentText
                    )
                ) {
                    Text(
                        text = tr("完成", "Done"),
                        style = MaterialTheme.typography.labelLarge,
                        fontWeight = FontWeight.Bold
                    )
                }
                Spacer(Modifier.height(4.dp))
            }
        }
    }
}

@Composable
private fun AyaRecommendationCard(
    spots: List<AyaFarmSpot>,
    isEn: Boolean,
    expanded: Boolean,
    onToggle: () -> Unit
) {
    Surface(
        color = SurfaceCard,
        shape = RoundedCornerShape(10.dp),
        border = BorderStroke(1.dp, PurpleRiven),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(onClick = onToggle)
                    .padding(horizontal = 12.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Text(
                    text = tr("阿耶精华速刷推荐 (${spots.size})", "Aya Farming Guide (${spots.size})"),
                    style = MaterialTheme.typography.titleSmall,
                    color = PurpleRiven,
                    fontWeight = FontWeight.Bold
                )
                Icon(
                    imageVector = if (expanded) Icons.Filled.KeyboardArrowUp else Icons.Filled.KeyboardArrowDown,
                    contentDescription = null,
                    tint = PurpleRiven,
                    modifier = Modifier.size(20.dp)
                )
            }
            if (expanded) {
                HorizontalDivider(color = BorderInk.copy(alpha = 0.5f), thickness = 1.dp)
                Column(
                    modifier = Modifier.padding(12.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    spots.forEach { s ->
                        Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween
                            ) {
                                Text(
                                    text = if (isEn) s.nodeEn else s.nodeZh,
                                    style = MaterialTheme.typography.labelLarge,
                                    color = TextPrimary,
                                    fontWeight = FontWeight.SemiBold,
                                    modifier = Modifier.weight(1f)
                                )
                                Text(
                                    text = "${"%.1f".format(s.dropChance)}% · ~${"%.1f".format(s.avgMin)}m",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = VoidCyan
                                )
                            }
                            Text(
                                text = if (isEn) s.noteEn else s.noteZh,
                                style = MaterialTheme.typography.bodySmall,
                                color = TextSecondary
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun RelicCard(
    relic: RelicWikiEntry,
    isEn: Boolean,
    expanded: Boolean,
    isRelicWishlisted: Boolean,
    hasWishlistedPart: Boolean,
    wishlistIds: Set<String>,
    wishlistNamesLower: Set<String>,
    vertPad: androidx.compose.ui.unit.Dp,
    onToggleExpand: () -> Unit,
    onToggleRelicWishlist: () -> Unit,
    onTogglePartWishlist: (RelicDropReward) -> Unit,
    onJumpToPriceSearch: (String) -> Unit
) {
    val (statusText, statusColor) = relicStatusMeta(relic.rawStatus, relic.filterStatus)
    val borderColor = if (hasWishlistedPart) OrokinGold else BorderInk

    Surface(
        color = SurfaceCard,
        shape = RoundedCornerShape(10.dp),
        border = BorderStroke(1.dp, borderColor),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            // Collapsed header
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(onClick = onToggleExpand)
                    .padding(horizontal = 12.dp, vertical = vertPad),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Column(
                    modifier = Modifier.weight(1f),
                    verticalArrangement = Arrangement.spacedBy(3.dp)
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        Text(
                            text = if (isEn) relic.nameEn else relic.nameZh,
                            style = MaterialTheme.typography.titleSmall,
                            color = TextPrimary,
                            fontWeight = FontWeight.Bold,
                            modifier = Modifier.weight(1f, fill = false)
                        )
                        CodexBadge(
                            text = statusText,
                            bg = statusColor.copy(alpha = 0.16f),
                            fg = statusColor
                        )
                        if (hasWishlistedPart) {
                            CodexBadge(
                                text = tr("含愿望单", "Wishlist"),
                                bg = CrimsonAlert.copy(alpha = 0.16f),
                                fg = CrimsonAlert
                            )
                        }
                    }

                    // Intact vs Radiant expected platinum & ducats summary
                    val evParts = buildList {
                        if (relic.intactExpPlat > 0.0 || relic.radiantExpPlat > 0.0) {
                            add(
                                tr(
                                    "期望白金: 完整 ${"%.1f".format(relic.intactExpPlat)}p / 光辉 ${"%.1f".format(relic.radiantExpPlat)}p",
                                    "Exp Plat: Int ${"%.1f".format(relic.intactExpPlat)}p / Rad ${"%.1f".format(relic.radiantExpPlat)}p"
                                )
                            )
                        }
                        if (relic.intactExpDucats > 0.0 || relic.radiantExpDucats > 0.0) {
                            add(
                                tr(
                                    "杜卡德: ${"%.0f".format(relic.intactExpDucats)} / ${"%.0f".format(relic.radiantExpDucats)}",
                                    "Ducats: ${"%.0f".format(relic.intactExpDucats)} / ${"%.0f".format(relic.radiantExpDucats)}"
                                )
                            )
                        }
                    }
                    if (evParts.isNotEmpty()) {
                        Text(
                            text = evParts.joinToString("  ·  "),
                            style = MaterialTheme.typography.labelSmall,
                            color = TextSecondary,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis
                        )
                    }
                }

                WishlistHeartButton(isWishlisted = isRelicWishlisted, onClick = onToggleRelicWishlist)
                Icon(
                    imageVector = if (expanded) Icons.Filled.KeyboardArrowUp else Icons.Filled.KeyboardArrowDown,
                    contentDescription = null,
                    tint = TextSecondary,
                    modifier = Modifier.size(20.dp)
                )
            }

            if (expanded) {
                HorizontalDivider(color = BorderInk.copy(alpha = 0.5f), thickness = 1.dp)
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 12.dp, vertical = 10.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    Text(
                        text = tr("掉落奖励（完整 / 光辉）", "Drop Rewards (Intact / Radiant)"),
                        style = MaterialTheme.typography.labelMedium,
                        color = OrokinGold,
                        fontWeight = FontWeight.Bold
                    )

                    relic.drops.forEach { drop ->
                        val rarityColor = relicRarityColor(drop.rarity)
                        val partWishlisted = isPartInWishlist(drop, wishlistIds, wishlistNamesLower)
                        Surface(
                            color = if (partWishlisted) OrokinGold.copy(alpha = 0.12f) else SurfaceElevated,
                            shape = RoundedCornerShape(8.dp),
                            border = BorderStroke(
                                1.dp,
                                if (partWishlisted) OrokinGold else BorderInk.copy(alpha = 0.35f)
                            ),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clickable {
                                        onJumpToPriceSearch(drop.nameZh.ifBlank { drop.nameEn })
                                    }
                                    .padding(horizontal = 8.dp, vertical = 6.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(6.dp)
                            ) {
                                CodexBadge(
                                    text = relicRarityLabel(drop.rarity),
                                    bg = rarityColor.copy(alpha = 0.18f),
                                    fg = rarityColor
                                )
                                Column(modifier = Modifier.weight(1f)) {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(4.dp)
                                    ) {
                                        Text(
                                            text = if (isEn) drop.nameEn else drop.nameZh.ifBlank { drop.nameEn },
                                            style = MaterialTheme.typography.bodySmall,
                                            color = if (partWishlisted) OrokinGold else TextPrimary,
                                            fontWeight = if (partWishlisted || drop.rarity.equals("Rare", true)) FontWeight.Bold else FontWeight.Medium,
                                            modifier = Modifier.weight(1f, fill = false)
                                        )
                                        if (partWishlisted) {
                                            Text(
                                                text = "♥",
                                                style = MaterialTheme.typography.labelSmall,
                                                color = CrimsonAlert,
                                                fontWeight = FontWeight.Bold
                                            )
                                        }
                                    }
                                    val statsLine = buildList {
                                        add("${"%.1f".format(drop.intactChance)}% / ${"%.1f".format(drop.radiantChance)}%")
                                        if (drop.platPrice > 0.0) add("${"%.0f".format(drop.platPrice)}p")
                                        if (drop.ducats > 0) add("${drop.ducats} " + tr("杜卡德", "Ducats"))
                                    }.joinToString(" · ")
                                    Text(
                                        text = statsLine,
                                        style = MaterialTheme.typography.labelSmall,
                                        color = TextSecondary
                                    )
                                }
                                IconButton(
                                    onClick = { onTogglePartWishlist(drop) },
                                    modifier = Modifier.size(30.dp)
                                ) {
                                    Icon(
                                        imageVector = if (partWishlisted) Icons.Filled.Favorite else Icons.Filled.FavoriteBorder,
                                        contentDescription = tr("收藏部件", "Wishlist Part"),
                                        tint = if (partWishlisted) CrimsonAlert else TextSecondary,
                                        modifier = Modifier.size(16.dp)
                                    )
                                }
                            }
                        }
                    }

                    if (relic.sources.isNotEmpty()) {
                        Spacer(Modifier.height(2.dp))
                        Text(
                            text = tr("推荐刷取节点", "Drop Locations"),
                            style = MaterialTheme.typography.labelMedium,
                            color = VoidCyan,
                            fontWeight = FontWeight.Bold
                        )
                        relic.sources.take(5).forEach { s ->
                            val line = if (isEn) {
                                buildString {
                                    append("• ${s.planetEn} · ${s.nodeEn} (${s.missionEn})")
                                    if (s.rotation.isNotBlank()) append(" · Rot ${s.rotation}")
                                }
                            } else {
                                buildString {
                                    append("• ${s.planetZh} · ${s.nodeZh} (${s.missionZh})")
                                    if (s.rotation.isNotBlank()) append(" · ${s.rotation} 轮")
                                }
                            }
                            Text(
                                text = line,
                                style = MaterialTheme.typography.bodySmall,
                                color = TextPrimary
                            )
                        }
                    }
                }
            }
        }
    }
}

private fun isPartInWishlist(
    drop: RelicDropReward,
    wishlistIds: Set<String>,
    wishlistNamesLower: Set<String>
): Boolean {
    val partId = "part:${drop.nameEn.lowercase()}"
    if (partId in wishlistIds) return true
    if (drop.nameEn.isNotBlank() && drop.nameEn.trim().lowercase() in wishlistNamesLower) return true
    if (drop.nameZh.isNotBlank() && drop.nameZh.trim().lowercase() in wishlistNamesLower) return true
    return false
}

private fun relicRarityColor(rarity: String): Color = when (rarity.lowercase()) {
    "rare" -> OrokinGold
    "uncommon" -> VoidCyan
    else -> TextSecondary
}

private fun relicRarityLabel(rarity: String): String = when (rarity.lowercase()) {
    "rare" -> tr("金", "Rare")
    "uncommon" -> tr("银", "Unc")
    else -> tr("铜", "Com")
}

private fun relicStatusMeta(rawStatus: String, filterStatus: String): Pair<String, Color> = when {
    rawStatus == "railjack" -> tr("九重天在池", "Railjack") to VoidCyan
    rawStatus == "baro" -> tr("Baro 限定", "Baro") to AmberWarn
    filterStatus == "active" -> tr("常规在池", "Active") to EmeraldOk
    filterStatus == "resurgence" -> tr("Prime 重生", "Resurgence") to PurpleRiven
    filterStatus == "tau_legends" -> tr("Tau 永久", "Tau Perm") to OrokinGold
    else -> tr("已入库", "Vaulted") to TextSecondary
}

private fun normalizeRelicFilterStatus(rawStatus: String): String = when (rawStatus.lowercase()) {
    "active", "railjack" -> "active"
    "resurgence", "prime_resurgence" -> "resurgence"
    "tau_legends", "tau" -> "tau_legends"
    else -> "vaulted"
}

private fun loadRelicCatalog(store: AssetDataStore): RelicCatalogBundle {
    // Build Prime price lookup map
    val priceByEn = HashMap<String, PrimePriceItem>(store.primePrices.size)
    val priceByZh = HashMap<String, PrimePriceItem>(store.primePrices.size)
    for (p in store.primePrices) {
        if (p.enName.isNotBlank()) priceByEn[p.enName.trim().lowercase()] = p
        if (p.zhName.isNotBlank()) priceByZh[p.zhName.trim().lowercase()] = p
    }

    // Parse relic_overrides.json
    val statusOverrides = mutableMapOf<String, String>()
    val extraSources = mutableMapOf<String, List<RelicSourceNode>>()
    val ayaSpots = mutableListOf<AyaFarmSpot>()
    try {
        val ovRaw = store.loadRelicOverridesJson()
        if (ovRaw.isNotBlank()) {
            val ovRoot = JSONObject(ovRaw)
            val ayaArr = ovRoot.optJSONArray("aya_farming_recommendations")
            if (ayaArr != null) {
                for (i in 0 until ayaArr.length()) {
                    val o = ayaArr.optJSONObject(i) ?: continue
                    ayaSpots.add(
                        AyaFarmSpot(
                            nodeZh = o.optString("node_zh", ""),
                            nodeEn = o.optString("node_en", ""),
                            avgMin = o.optDouble("avg_min", 0.0),
                            dropChance = o.optDouble("drop_chance", 0.0),
                            noteZh = o.optString("note_zh", ""),
                            noteEn = o.optString("note_en", "")
                        )
                    )
                }
            }
            val patches = ovRoot.optJSONObject("day1_patches")
            val statusObj = patches?.optJSONObject("status_overrides")
            if (statusObj != null) {
                val keys = statusObj.keys()
                while (keys.hasNext()) {
                    val k = keys.next()
                    statusOverrides[k.trim().lowercase()] = statusObj.optString(k, "").trim().lowercase()
                }
            }
            val extraObj = patches?.optJSONObject("extra_sources")
            if (extraObj != null) {
                val keys = extraObj.keys()
                while (keys.hasNext()) {
                    val k = keys.next()
                    val arr = extraObj.optJSONArray(k) ?: continue
                    val list = buildList {
                        for (j in 0 until arr.length()) {
                            val s = arr.optJSONObject(j) ?: continue
                            add(
                                RelicSourceNode(
                                    planetZh = s.optString("pz", s.optString("planet_zh", "")),
                                    planetEn = s.optString("pe", s.optString("planet_en", "")),
                                    nodeZh = s.optString("nz", s.optString("node_zh", "")),
                                    nodeEn = s.optString("ne", s.optString("node_en", "")),
                                    missionZh = s.optString("mz", s.optString("mission_zh", "")),
                                    missionEn = s.optString("me", s.optString("mission_en", "")),
                                    rotation = s.optString("rot", "")
                                )
                            )
                        }
                    }
                    if (list.isNotEmpty()) extraSources[k.trim().lowercase()] = list
                }
            }
        }
    } catch (_: Exception) {
    }

    // Parse relics.json
    val relics = mutableListOf<RelicWikiEntry>()
    try {
        val raw = store.loadRelicsCatalogJson()
        if (raw.isNotBlank()) {
            val arr = JSONObject(raw).optJSONArray("relics") ?: JSONArray()
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                val tier = o.optString("t", "").trim()
                val code = o.optString("c", "").trim()
                val en = o.optString("en", "$tier $code Relic").trim()
                val zh = o.optString("zh", en).trim()
                val shortKey = "$tier $code".lowercase()
                val fullKey = en.lowercase()
                val rawBs = statusOverrides[shortKey]
                    ?: statusOverrides[fullKey]
                    ?: o.optString("bs", "vaulted").trim().lowercase()
                val filterStatus = normalizeRelicFilterStatus(rawBs)

                val drArr = o.optJSONArray("dr")
                val drops = buildList {
                    if (drArr != null) {
                        for (j in 0 until drArr.length()) {
                            val d = drArr.optJSONObject(j) ?: continue
                            val dEn = d.optString("en", "").trim()
                            val dZh = d.optString("zh", dEn).trim()
                            val priceItem = priceByEn[dEn.lowercase()] ?: priceByZh[dZh.lowercase()]
                            val ducats = d.optInt("ducats", priceItem?.ducats ?: 0)
                            val plat = priceItem?.platPrice ?: 0.0
                            add(
                                RelicDropReward(
                                    nameEn = dEn,
                                    nameZh = dZh,
                                    rarity = d.optString("rarity", "Common"),
                                    intactChance = d.optDouble("intact", 0.0),
                                    radiantChance = d.optDouble("radiant", 0.0),
                                    ducats = ducats,
                                    platPrice = plat
                                )
                            )
                        }
                    }
                }.sortedBy { rarityOrder(it.rarity) }

                val srArr = o.optJSONArray("sr")
                val sources = buildList {
                    if (srArr != null) {
                        for (j in 0 until srArr.length()) {
                            val s = srArr.optJSONObject(j) ?: continue
                            add(
                                RelicSourceNode(
                                    planetZh = s.optString("pz", ""),
                                    planetEn = s.optString("pe", ""),
                                    nodeZh = s.optString("nz", ""),
                                    nodeEn = s.optString("ne", ""),
                                    missionZh = s.optString("mz", ""),
                                    missionEn = s.optString("me", ""),
                                    rotation = s.optString("rot", "")
                                )
                            )
                        }
                    }
                    extraSources[shortKey]?.let { addAll(it) }
                    extraSources[fullKey]?.let { addAll(it) }
                }

                val intactPlat = drops.sumOf { (it.intactChance / 100.0) * it.platPrice }
                val radiantPlat = drops.sumOf { (it.radiantChance / 100.0) * it.platPrice }
                val intactDucats = drops.sumOf { (it.intactChance / 100.0) * it.ducats }
                val radiantDucats = drops.sumOf { (it.radiantChance / 100.0) * it.ducats }

                relics.add(
                    RelicWikiEntry(
                        id = "relic:$shortKey",
                        tier = tier,
                        code = code,
                        nameEn = en,
                        nameZh = zh,
                        rawStatus = rawBs,
                        filterStatus = filterStatus,
                        drops = drops,
                        sources = sources,
                        intactExpPlat = intactPlat,
                        radiantExpPlat = radiantPlat,
                        intactExpDucats = intactDucats,
                        radiantExpDucats = radiantDucats
                    )
                )
            }
        }
    } catch (_: Exception) {
    }

    return RelicCatalogBundle(relics = relics, ayaSpots = ayaSpots)
}

private fun rarityOrder(rarity: String): Int = when (rarity.lowercase()) {
    "rare" -> 0
    "uncommon" -> 1
    else -> 2
}
