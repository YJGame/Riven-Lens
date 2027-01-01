package com.yjgame.rivenlens.ui.screens

import android.content.res.Configuration
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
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
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.yjgame.rivenlens.data.AssetDataStore
import com.yjgame.rivenlens.data.WishlistItem
import com.yjgame.rivenlens.data.WishlistStore
import com.yjgame.rivenlens.ui.i18n.ActiveAppLang
import com.yjgame.rivenlens.ui.i18n.AppLang
import com.yjgame.rivenlens.ui.i18n.tr
import com.yjgame.rivenlens.ui.theme.*
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

private enum class CodexCategory(val key: String, val labelZh: String, val labelEn: String) {
    RESOURCES("resources", "材料", "Resources"),
    MODS("mods", "Mod", "Mods"),
    WARFRAMES("warframes", "战甲", "Warframes"),
    WEAPONS("weapons", "武器", "Weapons"),
    COMPANIONS("companions", "同伴", "Companions"),
    ARCANES("arcanes", "赋能", "Arcanes")
}

private data class ResourceMethod(
    val rank: Int,
    val titleZh: String,
    val titleEn: String,
    val locationZh: String,
    val locationEn: String,
    val tipsZh: String,
    val tipsEn: String
)

private data class CodexResourceItem(
    val id: String,
    val nameZh: String,
    val nameEn: String,
    val category: String,
    val aliases: List<String>,
    val methods: List<ResourceMethod>
)

private data class CodexDropSource(
    val locationZh: String,
    val locationEn: String,
    val chance: Double?,
    val rotation: String
)

private data class CodexModItem(
    val id: String,
    val nameZh: String,
    val nameEn: String,
    val type: String,
    val polarity: String,
    val rarity: String,
    val drain: Int,
    val compatZh: String,
    val compatEn: String,
    val statsZh: String,
    val statsEn: String,
    val sources: List<CodexDropSource>
)

private data class CodexGearComponent(
    val nameZh: String,
    val nameEn: String,
    val sources: List<CodexDropSource>
)

private data class CodexGearItem(
    val id: String,
    val kind: String,
    val nameZh: String,
    val nameEn: String,
    val masteryReq: Int,
    val primarySourceZh: String,
    val components: List<CodexGearComponent>
)

private data class CodexCompanionItem(
    val id: String,
    val nameZh: String,
    val nameEn: String,
    val badgeZh: String,
    val badgeEn: String,
    val traitZh: String,
    val traitEn: String,
    val mods: List<String>,
    val notesZh: String,
    val notesEn: String,
    val components: List<CodexGearComponent> = emptyList()
)

private data class CodexArcaneItem(
    val id: String,
    val nameZh: String,
    val nameEn: String,
    val slot: String,
    val rarity: String,
    val statsZh: String,
    val statsEn: String,
    val drops: List<Pair<String, Double>>
)

private data class CodexDataBundle(
    val resources: List<CodexResourceItem> = emptyList(),
    val mods: List<CodexModItem> = emptyList(),
    val warframes: List<CodexGearItem> = emptyList(),
    val weapons: List<CodexGearItem> = emptyList(),
    val companions: List<CodexCompanionItem> = emptyList(),
    val arcanes: List<CodexArcaneItem> = emptyList()
)

@Composable
fun CodexHubScreen(onJumpToPriceSearch: (String) -> Unit = {}) {
    val context = LocalContext.current
    val wishlistStore = remember(context) { WishlistStore.getInstance(context) }
    val wishlistItems by wishlistStore.items.collectAsState()
    val subPagerState = rememberPagerState(pageCount = { 3 })
    val coroutineScope = rememberCoroutineScope()
    val density = LocalDensity.current
    val swipeThresholdPx = with(density) { 48.dp.toPx() }

    var showCodexCategorySheet by remember { mutableStateOf(false) }
    var showRelicFilterSheet by remember { mutableStateOf(false) }

    val isCompactHeight = LocalConfiguration.current.let {
        it.orientation == Configuration.ORIENTATION_LANDSCAPE || it.screenHeightDp < 500
    }

    val subTabs = remember(ActiveAppLang) {
        listOf(
            0 to tr("图鉴", "Codex"),
            1 to tr("遗物", "Relics"),
            2 to tr("愿望单", "Wishlist")
        )
    }

    fun onSubTabClick(idx: Int) {
        if (subPagerState.currentPage == idx) {
            when (idx) {
                0 -> showCodexCategorySheet = true
                1 -> showRelicFilterSheet = true
            }
        } else {
            coroutineScope.launch { subPagerState.animateScrollToPage(idx) }
        }
    }

    fun subTabDisplayLabel(idx: Int, baseLabel: String, selected: Boolean): String = when (idx) {
        0 -> if (selected) "$baseLabel ▾" else baseLabel
        1 -> if (selected) "$baseLabel ▾" else baseLabel
        2 -> if (wishlistItems.isNotEmpty()) "$baseLabel (${wishlistItems.size})" else baseLabel
        else -> baseLabel
    }

    val barSwipeModifier = Modifier.pointerInput(swipeThresholdPx) {
        var totalDrag = 0f
        detectHorizontalDragGestures(
            onDragStart = { totalDrag = 0f },
            onDragCancel = { totalDrag = 0f },
            onHorizontalDrag = { _, dragAmount -> totalDrag += dragAmount },
            onDragEnd = {
                val cur = subPagerState.currentPage
                val target = when {
                    totalDrag < -swipeThresholdPx -> (cur + 1).coerceAtMost(2)
                    totalDrag > swipeThresholdPx -> (cur - 1).coerceAtLeast(0)
                    else -> cur
                }
                totalDrag = 0f
                if (target != cur) {
                    coroutineScope.launch { subPagerState.animateScrollToPage(target) }
                }
            }
        )
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(ObsidianBg)
    ) {
        if (isCompactHeight) {
            // Landscape: merge title + 3 sub-tab pills into one compact top toolbar
            Surface(
                color = SurfaceCard,
                modifier = Modifier.fillMaxWidth()
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(min = 42.dp)
                        .then(barSwipeModifier)
                        .padding(horizontal = 10.dp, vertical = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Text(
                        text = tr("图鉴中心", "Codex"),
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
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        subTabs.forEach { (idx, label) ->
                            val selected = subPagerState.currentPage == idx
                            CodexSubTabPill(
                                label = subTabDisplayLabel(idx, label, selected),
                                selected = selected,
                                minHeightDp = 30,
                                onClick = { onSubTabClick(idx) }
                            )
                        }
                    }
                }
            }
            HorizontalDivider(color = BorderInk, thickness = 1.dp)
        }

        HorizontalPager(
            state = subPagerState,
            beyondViewportPageCount = 1,
            userScrollEnabled = false,
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
        ) { page ->
            when (page) {
                0 -> CodexCatalogSubTab(
                    isCompactHeight = isCompactHeight,
                    showCategorySheet = showCodexCategorySheet,
                    onDismissCategorySheet = { showCodexCategorySheet = false },
                    onJumpToPriceSearch = onJumpToPriceSearch
                )
                1 -> RelicWikiSubTab(
                    isCompactHeight = isCompactHeight,
                    showFilterSheet = showRelicFilterSheet,
                    onDismissFilterSheet = { showRelicFilterSheet = false },
                    onJumpToPriceSearch = onJumpToPriceSearch
                )
                else -> WishlistSubTab(
                    isCompactHeight = isCompactHeight,
                    onJumpToPriceSearch = onJumpToPriceSearch
                )
            }
        }

        if (!isCompactHeight) {
            // Portrait bottom dock: 3 sub-tab switcher pills anchored at the very bottom (drag bar to swipe)
            HorizontalDivider(color = BorderInk.copy(alpha = 0.5f), thickness = 1.dp)
            Surface(
                color = SurfaceCard,
                modifier = Modifier.fillMaxWidth()
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .then(barSwipeModifier)
                        .padding(horizontal = 10.dp, vertical = 6.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    subTabs.forEach { (idx, label) ->
                        val selected = subPagerState.currentPage == idx
                        CodexSubTabPill(
                            label = subTabDisplayLabel(idx, label, selected),
                            selected = selected,
                            minHeightDp = 34,
                            modifier = Modifier.weight(1f),
                            onClick = { onSubTabClick(idx) }
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun CodexSubTabPill(
    label: String,
    selected: Boolean,
    minHeightDp: Int,
    modifier: Modifier = Modifier,
    onClick: () -> Unit
) {
    Surface(
        onClick = onClick,
        modifier = modifier.heightIn(min = minHeightDp.dp),
        shape = RoundedCornerShape(8.dp),
        color = if (selected) OrokinGold else SurfaceElevated,
        border = BorderStroke(1.dp, if (selected) OrokinGold else BorderInk)
    ) {
        Box(
            contentAlignment = Alignment.Center,
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp)
        ) {
            Text(
                text = label,
                style = MaterialTheme.typography.labelMedium,
                color = if (selected) OnAccentText else TextPrimary,
                fontWeight = if (selected) FontWeight.Bold else FontWeight.Medium,
                maxLines = 1,
                softWrap = false,
                overflow = TextOverflow.Ellipsis
            )
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
private fun CodexCatalogSubTab(
    isCompactHeight: Boolean,
    showCategorySheet: Boolean,
    onDismissCategorySheet: () -> Unit,
    onJumpToPriceSearch: (String) -> Unit
) {
    val context = LocalContext.current
    val store = remember(context) { AssetDataStore.getInstance(context) }
    val wishlistStore = remember(context) { WishlistStore.getInstance(context) }
    val wishlistItems by wishlistStore.items.collectAsState()
    val wishlistIdSet = remember(wishlistItems) { wishlistItems.map { it.id }.toSet() }

    var selectedCategory by remember { mutableStateOf(CodexCategory.RESOURCES) }
    var searchQuery by remember { mutableStateOf("") }
    var expandedIds by remember { mutableStateOf(emptySet<String>()) }
    var bundle by remember { mutableStateOf<CodexDataBundle?>(null) }
    var loading by remember { mutableStateOf(true) }

    LaunchedEffect(store) {
        loading = true
        bundle = withContext(Dispatchers.IO) { loadCodexBundle(store) }
        loading = false
    }

    val isEn = ActiveAppLang == AppLang.EN_US
    val q = searchQuery.trim().lowercase()
    val cardVertPad = if (isCompactHeight) 8.dp else 10.dp
    val activeCategoryLabel = tr(selectedCategory.labelZh, selectedCategory.labelEn)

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
            Column(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth()
                    .padding(horizontal = 10.dp)
            ) {
                when (selectedCategory) {
                    CodexCategory.RESOURCES -> {
                        val filtered = remember(data.resources, q) {
                            if (q.isEmpty()) data.resources
                            else data.resources.filter { r ->
                                r.nameZh.lowercase().contains(q) ||
                                    r.nameEn.lowercase().contains(q) ||
                                    r.category.lowercase().contains(q) ||
                                    r.aliases.any { it.lowercase().contains(q) }
                            }
                        }
                        CodexCountBar(activeCategoryLabel, filtered.size, data.resources.size)
                        LazyColumn(
                            modifier = Modifier.weight(1f),
                            verticalArrangement = Arrangement.spacedBy(if (isCompactHeight) 6.dp else 8.dp),
                            contentPadding = PaddingValues(bottom = 10.dp)
                        ) {
                            items(filtered, key = { it.id }) { res ->
                                val expanded = res.id in expandedIds
                                val isWish = res.id in wishlistIdSet
                                ResourceCodexCard(
                                    item = res,
                                    isEn = isEn,
                                    expanded = expanded,
                                    isWishlisted = isWish,
                                    vertPad = cardVertPad,
                                    onToggleExpand = {
                                        expandedIds = if (expanded) expandedIds - res.id else expandedIds + res.id
                                    },
                                    onToggleWishlist = {
                                        wishlistStore.toggle(
                                            WishlistItem(
                                                id = res.id,
                                                nameZh = res.nameZh,
                                                nameEn = res.nameEn,
                                                category = "材料"
                                            )
                                        )
                                    }
                                )
                            }
                        }
                    }

                    CodexCategory.MODS -> {
                        val filtered = remember(data.mods, q) {
                            if (q.isEmpty()) data.mods
                            else data.mods.filter { m ->
                                m.nameZh.lowercase().contains(q) ||
                                    m.nameEn.lowercase().contains(q) ||
                                    m.type.lowercase().contains(q) ||
                                    m.compatZh.lowercase().contains(q) ||
                                    m.compatEn.lowercase().contains(q) ||
                                    m.statsZh.lowercase().contains(q)
                            }
                        }
                        CodexCountBar(activeCategoryLabel, filtered.size, data.mods.size)
                        LazyColumn(
                            modifier = Modifier.weight(1f),
                            verticalArrangement = Arrangement.spacedBy(if (isCompactHeight) 6.dp else 8.dp),
                            contentPadding = PaddingValues(bottom = 10.dp)
                        ) {
                            items(filtered, key = { it.id }) { mod ->
                                val expanded = mod.id in expandedIds
                                val isWish = mod.id in wishlistIdSet
                                ModCodexCard(
                                    item = mod,
                                    isEn = isEn,
                                    expanded = expanded,
                                    isWishlisted = isWish,
                                    vertPad = cardVertPad,
                                    onToggleExpand = {
                                        expandedIds = if (expanded) expandedIds - mod.id else expandedIds + mod.id
                                    },
                                    onToggleWishlist = {
                                        wishlistStore.toggle(
                                            WishlistItem(
                                                id = mod.id,
                                                nameZh = mod.nameZh,
                                                nameEn = mod.nameEn,
                                                category = "Mod"
                                            )
                                        )
                                    },
                                    onJumpToPriceSearch = onJumpToPriceSearch
                                )
                            }
                        }
                    }

                    CodexCategory.WARFRAMES -> {
                        val filtered = remember(data.warframes, q) {
                            if (q.isEmpty()) data.warframes
                            else data.warframes.filter { g ->
                                g.nameZh.lowercase().contains(q) ||
                                    g.nameEn.lowercase().contains(q) ||
                                    g.primarySourceZh.lowercase().contains(q)
                            }
                        }
                        CodexCountBar(activeCategoryLabel, filtered.size, data.warframes.size)
                        LazyColumn(
                            modifier = Modifier.weight(1f),
                            verticalArrangement = Arrangement.spacedBy(if (isCompactHeight) 6.dp else 8.dp),
                            contentPadding = PaddingValues(bottom = 10.dp)
                        ) {
                            items(filtered, key = { it.id }) { gear ->
                                val expanded = gear.id in expandedIds
                                val isWish = gear.id in wishlistIdSet
                                GearCodexCard(
                                    item = gear,
                                    isEn = isEn,
                                    expanded = expanded,
                                    isWishlisted = isWish,
                                    vertPad = cardVertPad,
                                    onToggleExpand = {
                                        expandedIds = if (expanded) expandedIds - gear.id else expandedIds + gear.id
                                    },
                                    onToggleWishlist = {
                                        wishlistStore.toggle(
                                            WishlistItem(
                                                id = gear.id,
                                                nameZh = gear.nameZh,
                                                nameEn = gear.nameEn,
                                                category = "战甲"
                                            )
                                        )
                                    }
                                )
                            }
                        }
                    }

                    CodexCategory.WEAPONS -> {
                        val filtered = remember(data.weapons, q) {
                            if (q.isEmpty()) data.weapons
                            else data.weapons.filter { g ->
                                g.nameZh.lowercase().contains(q) ||
                                    g.nameEn.lowercase().contains(q) ||
                                    g.primarySourceZh.lowercase().contains(q)
                            }
                        }
                        CodexCountBar(activeCategoryLabel, filtered.size, data.weapons.size)
                        LazyColumn(
                            modifier = Modifier.weight(1f),
                            verticalArrangement = Arrangement.spacedBy(if (isCompactHeight) 6.dp else 8.dp),
                            contentPadding = PaddingValues(bottom = 10.dp)
                        ) {
                            items(filtered, key = { it.id }) { gear ->
                                val expanded = gear.id in expandedIds
                                val isWish = gear.id in wishlistIdSet
                                GearCodexCard(
                                    item = gear,
                                    isEn = isEn,
                                    expanded = expanded,
                                    isWishlisted = isWish,
                                    vertPad = cardVertPad,
                                    onToggleExpand = {
                                        expandedIds = if (expanded) expandedIds - gear.id else expandedIds + gear.id
                                    },
                                    onToggleWishlist = {
                                        wishlistStore.toggle(
                                            WishlistItem(
                                                id = gear.id,
                                                nameZh = gear.nameZh,
                                                nameEn = gear.nameEn,
                                                category = "武器"
                                            )
                                        )
                                    }
                                )
                            }
                        }
                    }

                    CodexCategory.COMPANIONS -> {
                        val filtered = remember(data.companions, q) {
                            if (q.isEmpty()) data.companions
                            else data.companions.filter { c ->
                                c.nameZh.lowercase().contains(q) ||
                                    c.nameEn.lowercase().contains(q) ||
                                    c.badgeZh.lowercase().contains(q) ||
                                    c.badgeEn.lowercase().contains(q)
                            }
                        }
                        CodexCountBar(activeCategoryLabel, filtered.size, data.companions.size)
                        LazyColumn(
                            modifier = Modifier.weight(1f),
                            verticalArrangement = Arrangement.spacedBy(if (isCompactHeight) 6.dp else 8.dp),
                            contentPadding = PaddingValues(bottom = 10.dp)
                        ) {
                            items(filtered, key = { it.id }) { comp ->
                                val expanded = comp.id in expandedIds
                                val isWish = comp.id in wishlistIdSet
                                CompanionCodexCard(
                                    item = comp,
                                    isEn = isEn,
                                    expanded = expanded,
                                    isWishlisted = isWish,
                                    vertPad = cardVertPad,
                                    onToggleExpand = {
                                        expandedIds = if (expanded) expandedIds - comp.id else expandedIds + comp.id
                                    },
                                    onToggleWishlist = {
                                        wishlistStore.toggle(
                                            WishlistItem(
                                                id = comp.id,
                                                nameZh = comp.nameZh,
                                                nameEn = comp.nameEn,
                                                category = "同伴"
                                            )
                                        )
                                    }
                                )
                            }
                        }
                    }

                    CodexCategory.ARCANES -> {
                        val filtered = remember(data.arcanes, q) {
                            if (q.isEmpty()) data.arcanes
                            else data.arcanes.filter { a ->
                                a.nameZh.lowercase().contains(q) ||
                                    a.nameEn.lowercase().contains(q) ||
                                    a.slot.lowercase().contains(q) ||
                                    a.statsZh.lowercase().contains(q) ||
                                    a.statsEn.lowercase().contains(q)
                            }
                        }
                        CodexCountBar(activeCategoryLabel, filtered.size, data.arcanes.size)
                        LazyColumn(
                            modifier = Modifier.weight(1f),
                            verticalArrangement = Arrangement.spacedBy(if (isCompactHeight) 6.dp else 8.dp),
                            contentPadding = PaddingValues(bottom = 10.dp)
                        ) {
                            items(filtered, key = { it.id }) { arcane ->
                                val expanded = arcane.id in expandedIds
                                val isWish = arcane.id in wishlistIdSet
                                ArcaneCodexCard(
                                    item = arcane,
                                    isEn = isEn,
                                    expanded = expanded,
                                    isWishlisted = isWish,
                                    vertPad = cardVertPad,
                                    onToggleExpand = {
                                        expandedIds = if (expanded) expandedIds - arcane.id else expandedIds + arcane.id
                                    },
                                    onToggleWishlist = {
                                        wishlistStore.toggle(
                                            WishlistItem(
                                                id = arcane.id,
                                                nameZh = arcane.nameZh,
                                                nameEn = arcane.nameEn,
                                                category = "赋能"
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

    if (showCategorySheet) {
        ModalBottomSheet(
            onDismissRequest = onDismissCategorySheet,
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
                Text(
                    text = tr("选择图鉴分类", "Select Codex Category"),
                    style = MaterialTheme.typography.titleMedium,
                    color = OrokinGold,
                    fontWeight = FontWeight.Bold
                )
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    CodexCategory.entries.forEach { cat ->
                        val selected = selectedCategory == cat
                        FilterChip(
                            selected = selected,
                            onClick = {
                                selectedCategory = cat
                                onDismissCategorySheet()
                            },
                            modifier = Modifier.heightIn(min = 36.dp),
                            label = {
                                Text(
                                    text = tr(cat.labelZh, cat.labelEn),
                                    style = MaterialTheme.typography.labelLarge,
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
                Spacer(Modifier.height(8.dp))
            }
        }
    }
}

@Composable
internal fun CompactCodexSearchField(
    value: String,
    onValueChange: (String) -> Unit,
    placeholder: String,
    inBottomDock: Boolean
) {
    var isFocused by remember { mutableStateOf(false) }
    Surface(
        color = if (inBottomDock) SurfaceElevated else SurfaceCard,
        shape = RoundedCornerShape(8.dp),
        border = BorderStroke(1.dp, if (isFocused) OrokinGold else BorderInk),
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 40.dp)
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
                modifier = Modifier.size(17.dp)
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
                        overflow = TextOverflow.Ellipsis
                    )
                }
                BasicTextField(
                    value = value,
                    onValueChange = onValueChange,
                    singleLine = true,
                    textStyle = MaterialTheme.typography.bodySmall.copy(color = TextPrimary),
                    cursorBrush = SolidColor(OrokinGold),
                    modifier = Modifier
                        .fillMaxWidth()
                        .onFocusChanged { isFocused = it.isFocused }
                )
            }
            if (value.isNotEmpty()) {
                Icon(
                    imageVector = Icons.Filled.Clear,
                    contentDescription = tr("清空", "Clear"),
                    tint = TextSecondary,
                    modifier = Modifier
                        .size(18.dp)
                        .clickable { onValueChange("") }
                )
            }
        }
    }
}

@Composable
private fun CodexCountBar(categoryLabel: String, shown: Int, total: Int) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(start = 2.dp, end = 2.dp, top = 4.dp, bottom = 4.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically
    ) {
        Text(
            text = tr("$categoryLabel · 共 $shown / $total 条", "$categoryLabel · $shown / $total items"),
            style = MaterialTheme.typography.labelSmall,
            color = TextSecondary,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis
        )
    }
}

@Composable
private fun ResourceCodexCard(
    item: CodexResourceItem,
    isEn: Boolean,
    expanded: Boolean,
    isWishlisted: Boolean,
    vertPad: androidx.compose.ui.unit.Dp,
    onToggleExpand: () -> Unit,
    onToggleWishlist: () -> Unit
) {
    Surface(
        color = SurfaceCard,
        shape = RoundedCornerShape(10.dp),
        border = BorderStroke(1.dp, BorderInk),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(onClick = onToggleExpand)
                    .padding(horizontal = 12.dp, vertical = vertPad),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = if (isEn) item.nameEn else item.nameZh,
                        style = MaterialTheme.typography.titleSmall,
                        color = TextPrimary,
                        fontWeight = FontWeight.Bold
                    )
                    Text(
                        text = if (isEn) item.nameZh else "${item.nameEn} · ${item.category}",
                        style = MaterialTheme.typography.labelSmall,
                        color = TextSecondary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }
                WishlistHeartButton(isWishlisted = isWishlisted, onClick = onToggleWishlist)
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
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    if (item.aliases.isNotEmpty()) {
                        Text(
                            text = tr("别名：", "Aliases: ") + item.aliases.joinToString(" / "),
                            style = MaterialTheme.typography.labelSmall,
                            color = TextSecondary
                        )
                    }
                    item.methods.forEach { method ->
                        Surface(
                            color = SurfaceElevated,
                            shape = RoundedCornerShape(8.dp),
                            border = BorderStroke(1.dp, BorderInk.copy(alpha = 0.4f)),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Column(
                                modifier = Modifier.padding(10.dp),
                                verticalArrangement = Arrangement.spacedBy(4.dp)
                            ) {
                                Text(
                                    text = "#${method.rank} " + (if (isEn) method.titleEn.ifBlank { method.titleZh } else method.titleZh),
                                    style = MaterialTheme.typography.labelLarge,
                                    color = OrokinGold,
                                    fontWeight = FontWeight.Bold
                                )
                                val loc = if (isEn) method.locationEn.ifBlank { method.locationZh } else method.locationZh
                                if (loc.isNotBlank()) {
                                    Text(
                                        text = tr("地点：", "Location: ") + loc,
                                        style = MaterialTheme.typography.bodySmall,
                                        color = VoidCyan
                                    )
                                }
                                val tips = if (isEn) method.tipsEn.ifBlank { method.tipsZh } else method.tipsZh
                                if (tips.isNotBlank()) {
                                    Text(
                                        text = tips,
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
    }
}

@Composable
private fun ModCodexCard(
    item: CodexModItem,
    isEn: Boolean,
    expanded: Boolean,
    isWishlisted: Boolean,
    vertPad: androidx.compose.ui.unit.Dp,
    onToggleExpand: () -> Unit,
    onToggleWishlist: () -> Unit,
    onJumpToPriceSearch: (String) -> Unit
) {
    val rarityColor = rarityToColor(item.rarity)
    Surface(
        color = SurfaceCard,
        shape = RoundedCornerShape(10.dp),
        border = BorderStroke(1.dp, BorderInk),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(onClick = onToggleExpand)
                    .padding(horizontal = 12.dp, vertical = vertPad),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        Text(
                            text = if (isEn) item.nameEn else item.nameZh,
                            style = MaterialTheme.typography.titleSmall,
                            color = TextPrimary,
                            fontWeight = FontWeight.Bold,
                            modifier = Modifier.weight(1f, fill = false)
                        )
                        CodexBadge(
                            text = polarityLabel(item.polarity),
                            bg = SurfaceElevated,
                            fg = rarityColor
                        )
                    }
                    val compat = if (isEn) item.compatEn.ifBlank { item.type } else item.compatZh.ifBlank { item.type }
                    Text(
                        text = if (isEn) "${item.nameZh} · $compat" else "${item.nameEn} · $compat",
                        style = MaterialTheme.typography.labelSmall,
                        color = TextSecondary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }
                WishlistHeartButton(isWishlisted = isWishlisted, onClick = onToggleWishlist)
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
                    Row(
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        CodexBadge(text = rarityLabel(item.rarity), bg = rarityColor.copy(alpha = 0.16f), fg = rarityColor)
                        if (item.drain > 0) {
                            CodexBadge(text = tr("容量 ${item.drain}", "Drain ${item.drain}"), bg = SurfaceElevated, fg = TextPrimary)
                        }
                        CodexBadge(text = item.type, bg = SurfaceElevated, fg = TextSecondary)
                    }

                    val statsText = if (isEn) item.statsEn.ifBlank { item.statsZh } else item.statsZh.ifBlank { item.statsEn }
                    if (statsText.isNotBlank()) {
                        Surface(
                            color = SurfaceElevated,
                            shape = RoundedCornerShape(8.dp),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Text(
                                text = tr("满级效果：", "Max Rank: ") + statsText,
                                style = MaterialTheme.typography.bodySmall,
                                color = EmeraldOk,
                                fontWeight = FontWeight.Medium,
                                modifier = Modifier.padding(8.dp)
                            )
                        }
                    }

                    if (item.sources.isNotEmpty()) {
                        Text(
                            text = tr("获取途径", "Drop Sources"),
                            style = MaterialTheme.typography.labelMedium,
                            color = OrokinGold,
                            fontWeight = FontWeight.Bold
                        )
                        item.sources.take(8).forEach { src ->
                            DropSourceRow(src = src, isEn = isEn)
                        }
                    } else {
                        Text(
                            text = tr("暂无掉落记录", "No drop sources recorded"),
                            style = MaterialTheme.typography.bodySmall,
                            color = TextSecondary
                        )
                    }

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.End
                    ) {
                        OutlinedButton(
                            onClick = { onJumpToPriceSearch(item.nameZh.ifBlank { item.nameEn }) },
                            modifier = Modifier.heightIn(min = 32.dp),
                            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
                            border = BorderStroke(1.dp, OrokinGold)
                        ) {
                            Text(
                                text = tr("去查价", "Check Price"),
                                style = MaterialTheme.typography.labelMedium,
                                color = OrokinGold
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun GearCodexCard(
    item: CodexGearItem,
    isEn: Boolean,
    expanded: Boolean,
    isWishlisted: Boolean,
    vertPad: androidx.compose.ui.unit.Dp,
    onToggleExpand: () -> Unit,
    onToggleWishlist: () -> Unit
) {
    Surface(
        color = SurfaceCard,
        shape = RoundedCornerShape(10.dp),
        border = BorderStroke(1.dp, BorderInk),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(onClick = onToggleExpand)
                    .padding(horizontal = 12.dp, vertical = vertPad),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        Text(
                            text = if (isEn) item.nameEn else item.nameZh,
                            style = MaterialTheme.typography.titleSmall,
                            color = TextPrimary,
                            fontWeight = FontWeight.Bold,
                            modifier = Modifier.weight(1f, fill = false)
                        )
                        if (item.masteryReq > 0) {
                            CodexBadge(
                                text = "MR ${item.masteryReq}",
                                bg = OrokinGold.copy(alpha = 0.16f),
                                fg = OrokinGold
                            )
                        }
                    }
                    val subtitle = buildString {
                        append(if (isEn) item.nameZh else item.nameEn)
                        if (item.primarySourceZh.isNotBlank()) {
                            append(" · ")
                            append(item.primarySourceZh)
                        }
                    }
                    Text(
                        text = subtitle,
                        style = MaterialTheme.typography.labelSmall,
                        color = TextSecondary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }
                WishlistHeartButton(isWishlisted = isWishlisted, onClick = onToggleWishlist)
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
                        .padding(horizontal = 12.dp, vertical = 8.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    if (item.components.isEmpty()) {
                        Text(
                            text = tr("暂无部件掉落数据", "No component drop data"),
                            style = MaterialTheme.typography.bodySmall,
                            color = TextSecondary
                        )
                    } else {
                        item.components.forEach { comp ->
                            Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
                                Text(
                                    text = if (isEn) comp.nameEn.ifBlank { comp.nameZh } else comp.nameZh.ifBlank { comp.nameEn },
                                    style = MaterialTheme.typography.labelLarge,
                                    color = OrokinGold,
                                    fontWeight = FontWeight.Bold
                                )
                                if (comp.sources.isEmpty()) {
                                    Text(
                                        text = tr("暂无具体来源", "Source not listed"),
                                        style = MaterialTheme.typography.bodySmall,
                                        color = TextSecondary
                                    )
                                } else {
                                    comp.sources.take(5).forEach { src ->
                                        DropSourceRow(src = src, isEn = isEn)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun CompanionCodexCard(
    item: CodexCompanionItem,
    isEn: Boolean,
    expanded: Boolean,
    isWishlisted: Boolean,
    vertPad: androidx.compose.ui.unit.Dp,
    onToggleExpand: () -> Unit,
    onToggleWishlist: () -> Unit
) {
    Surface(
        color = SurfaceCard,
        shape = RoundedCornerShape(10.dp),
        border = BorderStroke(1.dp, BorderInk),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(onClick = onToggleExpand)
                    .padding(horizontal = 12.dp, vertical = vertPad),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        Text(
                            text = if (isEn) item.nameEn.ifBlank { item.nameZh } else item.nameZh.ifBlank { item.nameEn },
                            style = MaterialTheme.typography.titleSmall,
                            color = TextPrimary,
                            fontWeight = FontWeight.Bold,
                            modifier = Modifier.weight(1f, fill = false)
                        )
                        CodexBadge(
                            text = if (isEn) item.badgeEn else item.badgeZh,
                            bg = VoidCyan.copy(alpha = 0.16f),
                            fg = VoidCyan
                        )
                    }
                    val sub = if (isEn) item.traitEn.ifBlank { item.nameZh } else item.traitZh.ifBlank { item.nameEn }
                    if (sub.isNotBlank()) {
                        Text(
                            text = sub,
                            style = MaterialTheme.typography.labelSmall,
                            color = TextSecondary,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis
                        )
                    }
                }
                WishlistHeartButton(isWishlisted = isWishlisted, onClick = onToggleWishlist)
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
                        .padding(horizontal = 12.dp, vertical = 8.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    if (item.components.isEmpty()) {
                        Text(
                            text = tr("暂无部件掉落数据", "No acquisition data"),
                            style = MaterialTheme.typography.bodySmall,
                            color = TextSecondary
                        )
                    } else {
                        item.components.forEach { comp ->
                            Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
                                Text(
                                    text = if (isEn) comp.nameEn.ifBlank { comp.nameZh } else comp.nameZh.ifBlank { comp.nameEn },
                                    style = MaterialTheme.typography.labelLarge,
                                    color = OrokinGold,
                                    fontWeight = FontWeight.Bold
                                )
                                if (comp.sources.isEmpty()) {
                                    Text(
                                        text = tr("暂无具体来源", "Source not listed"),
                                        style = MaterialTheme.typography.bodySmall,
                                        color = TextSecondary
                                    )
                                } else {
                                    comp.sources.take(5).forEach { src ->
                                        DropSourceRow(src = src, isEn = isEn)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun ArcaneCodexCard(
    item: CodexArcaneItem,
    isEn: Boolean,
    expanded: Boolean,
    isWishlisted: Boolean,
    vertPad: androidx.compose.ui.unit.Dp,
    onToggleExpand: () -> Unit,
    onToggleWishlist: () -> Unit,
    onJumpToPriceSearch: (String) -> Unit
) {
    val rarityColor = rarityToColor(item.rarity)
    Surface(
        color = SurfaceCard,
        shape = RoundedCornerShape(10.dp),
        border = BorderStroke(1.dp, BorderInk),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(onClick = onToggleExpand)
                    .padding(horizontal = 12.dp, vertical = vertPad),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        Text(
                            text = if (isEn) item.nameEn else item.nameZh,
                            style = MaterialTheme.typography.titleSmall,
                            color = TextPrimary,
                            fontWeight = FontWeight.Bold,
                            modifier = Modifier.weight(1f, fill = false)
                        )
                        CodexBadge(
                            text = arcaneSlotLabel(item.slot),
                            bg = SurfaceElevated,
                            fg = rarityColor
                        )
                    }
                    Text(
                        text = if (isEn) item.nameZh else item.nameEn,
                        style = MaterialTheme.typography.labelSmall,
                        color = TextSecondary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }
                WishlistHeartButton(isWishlisted = isWishlisted, onClick = onToggleWishlist)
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
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        CodexBadge(text = rarityLabel(item.rarity), bg = rarityColor.copy(alpha = 0.16f), fg = rarityColor)
                        CodexBadge(text = arcaneSlotLabel(item.slot), bg = SurfaceElevated, fg = VoidCyan)
                    }
                    val effect = if (isEn) item.statsEn.ifBlank { item.statsZh } else item.statsZh.ifBlank { item.statsEn }
                    if (effect.isNotBlank()) {
                        Surface(
                            color = SurfaceElevated,
                            shape = RoundedCornerShape(8.dp),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Text(
                                text = tr("满级效果：", "Max Rank: ") + effect,
                                style = MaterialTheme.typography.bodySmall,
                                color = EmeraldOk,
                                fontWeight = FontWeight.Medium,
                                modifier = Modifier.padding(8.dp)
                            )
                        }
                    }
                    if (item.drops.isNotEmpty()) {
                        Text(
                            text = tr("获取途径", "Drop Sources"),
                            style = MaterialTheme.typography.labelMedium,
                            color = OrokinGold,
                            fontWeight = FontWeight.Bold
                        )
                        item.drops.take(8).forEach { (loc, chance) ->
                            val displayLoc = if (isEn) loc else translateArcaneDropLocationZh(loc)
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Text(
                                    text = "• $displayLoc",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = TextPrimary,
                                    modifier = Modifier.weight(1f)
                                )
                                if (chance > 0.0) {
                                    Text(
                                        text = "${"%.2f".format(chance)}%",
                                        style = MaterialTheme.typography.labelSmall,
                                        color = VoidCyan,
                                        fontWeight = FontWeight.SemiBold
                                    )
                                }
                            }
                        }
                    }
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.End
                    ) {
                        OutlinedButton(
                            onClick = { onJumpToPriceSearch(item.nameZh.ifBlank { item.nameEn }) },
                            modifier = Modifier.heightIn(min = 32.dp),
                            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
                            border = BorderStroke(1.dp, OrokinGold)
                        ) {
                            Text(
                                text = tr("去查价", "Check Price"),
                                style = MaterialTheme.typography.labelMedium,
                                color = OrokinGold
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun DropSourceRow(src: CodexDropSource, isEn: Boolean) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically
    ) {
        Text(
            text = "• " + (if (isEn) src.locationEn.ifBlank { src.locationZh } else src.locationZh.ifBlank { src.locationEn }),
            style = MaterialTheme.typography.bodySmall,
            color = TextPrimary,
            modifier = Modifier.weight(1f)
        )
        if (src.chance != null && src.chance > 0.0) {
            Text(
                text = "${"%.2f".format(src.chance)}%",
                style = MaterialTheme.typography.labelSmall,
                color = VoidCyan,
                fontWeight = FontWeight.SemiBold,
                modifier = Modifier.padding(start = 6.dp)
            )
        }
    }
}

@Composable
internal fun WishlistHeartButton(
    isWishlisted: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier
) {
    IconButton(
        onClick = onClick,
        modifier = modifier.size(34.dp)
    ) {
        Icon(
            imageVector = if (isWishlisted) Icons.Filled.Favorite else Icons.Filled.FavoriteBorder,
            contentDescription = tr("愿望单", "Wishlist"),
            tint = if (isWishlisted) CrimsonAlert else TextSecondary,
            modifier = Modifier.size(20.dp)
        )
    }
}

@Composable
internal fun CodexBadge(
    text: String,
    bg: Color,
    fg: Color
) {
    Surface(
        color = bg,
        shape = RoundedCornerShape(6.dp)
    ) {
        Text(
            text = text,
            style = MaterialTheme.typography.labelSmall,
            color = fg,
            fontWeight = FontWeight.SemiBold,
            maxLines = 1,
            softWrap = false,
            modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
        )
    }
}

private fun rarityToColor(rarity: String): Color = when (rarity.lowercase()) {
    "legendary" -> PurpleRiven
    "rare" -> OrokinGold
    "uncommon" -> VoidCyan
    else -> TextSecondary
}

private fun rarityLabel(rarity: String): String = when (rarity.lowercase()) {
    "legendary" -> tr("传说", "Legendary")
    "rare" -> tr("稀有", "Rare")
    "uncommon" -> tr("罕见", "Uncommon")
    "common" -> tr("常见", "Common")
    else -> rarity.ifBlank { tr("普通", "Standard") }
}

private fun polarityLabel(pol: String): String = when (pol.lowercase()) {
    "madurai" -> "Madurai (V)"
    "vazarin" -> "Vazarin (D)"
    "naramon" -> "Naramon (-)"
    "zenurik" -> "Zenurik (=)"
    "penjaga" -> "Penjaga (Y)"
    "unairu" -> "Unairu (R)"
    "umbra" -> "Umbra (U)"
    "universal" -> tr("通用", "Universal")
    else -> pol.ifBlank { "-" }
}

private fun arcaneSlotLabel(slot: String): String = when (slot.lowercase()) {
    "warframe" -> tr("战甲", "Warframe")
    "primary" -> tr("主武器", "Primary")
    "secondary" -> tr("副武器", "Secondary")
    "melee" -> tr("近战", "Melee")
    "amp" -> tr("增幅器", "Amp")
    "operator" -> tr("指挥官", "Operator")
    "kitgun" -> tr("组合枪", "Kitgun")
    "zaw" -> tr("自制近战", "Zaw")
    else -> slot.ifBlank { tr("赋能", "Arcane") }
}

private fun translateArcaneDropLocationZh(raw: String): String {
    var s = raw
    val replacements = listOf(
        "Duviri Static Undercroft Portal (Steel Path)" to "双衍王境 · 钢铁之路固定地穴传送门",
        "Duviri/Endless: Repeated Rewards (Hard)" to "双衍王境 · 钢铁无尽回廊（循环奖励）",
        "Duviri/Endless: Tier" to "双衍王境 · 无尽回廊 第",
        "(Hard)" to "（钢铁）",
        "(Normal)" to "（普通）",
        "(Steel Path)" to "（钢铁之路）",
        "Rotation A" to "A 轮",
        "Rotation B" to "B 轮",
        "Rotation C" to "C 轮",
        "Eidolon Teralyst" to "夜灵兆力使",
        "Eidolon Gantulyst" to "夜灵巨力使",
        "Eidolon Hydrolyst" to "夜灵水力使",
        "Arbitrations" to "仲裁任务",
        "Zariman" to "扎里曼",
        "Void Cascade" to "虚空覆涌",
        "Void Flood" to "虚空洪流",
        "Void Armageddon" to "虚空决战",
        "Conjunction Survival" to "合相生存",
        "Mirror Defense" to "镜像防御",
        "Sanctum Anatomica" to "解剖圣所",
        "Netracells" to "篮网密室",
        "Deep Archimedea" to "深层科研",
        "Temporal Archimedea" to "时光科研",
        "Höllvania" to "霍瓦尼亚"
    )
    for ((k, v) in replacements) {
        if (s.contains(k)) s = s.replace(k, v)
    }
    return s
}

private fun loadCodexBundle(store: AssetDataStore): CodexDataBundle {
    // 1. Resources
    val resources = mutableListOf<CodexResourceItem>()
    try {
        val raw = store.loadResourcesWikiJson()
        if (raw.isNotBlank()) {
            val arr = JSONArray(raw)
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                val id = o.optString("id", "").ifBlank { "res_$i" }
                val aliasesArr = o.optJSONArray("aliases")
                val aliases = buildList {
                    if (aliasesArr != null) {
                        for (j in 0 until aliasesArr.length()) {
                            val a = aliasesArr.optString(j, "").trim()
                            if (a.isNotEmpty()) add(a)
                        }
                    }
                }
                val methodsArr = o.optJSONArray("top_methods")
                val methods = buildList {
                    if (methodsArr != null) {
                        for (j in 0 until methodsArr.length()) {
                            val m = methodsArr.optJSONObject(j) ?: continue
                            add(
                                ResourceMethod(
                                    rank = m.optInt("rank", j + 1),
                                    titleZh = m.optString("title", ""),
                                    titleEn = m.optString("title_en", ""),
                                    locationZh = m.optString("location", ""),
                                    locationEn = m.optString("location_en", ""),
                                    tipsZh = m.optString("tips", ""),
                                    tipsEn = m.optString("tips_en", "")
                                )
                            )
                        }
                    }
                }
                resources.add(
                    CodexResourceItem(
                        id = "res:$id",
                        nameZh = o.optString("name_zh", id),
                        nameEn = o.optString("name_en", id),
                        category = o.optString("category", ""),
                        aliases = aliases,
                        methods = methods
                    )
                )
            }
        }
    } catch (_: Exception) {
    }

    // 2. Mod stats lookup + Mods
    val modStatsMap = mutableMapOf<String, JSONObject>()
    try {
        val statsRaw = store.loadModStatsJson()
        if (statsRaw.isNotBlank()) {
            val root = JSONObject(statsRaw)
            val statsObj = root.optJSONObject("stats") ?: root
            val keys = statsObj.keys()
            while (keys.hasNext()) {
                val k = keys.next()
                val v = statsObj.optJSONObject(k)
                if (v != null) modStatsMap[k.lowercase()] = v
            }
        }
    } catch (_: Exception) {
    }

    val mods = mutableListOf<CodexModItem>()
    try {
        val raw = store.loadModsWikiJson()
        if (raw.isNotBlank()) {
            val arr = JSONObject(raw).optJSONArray("mods") ?: JSONArray()
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                val en = o.optString("en", "").trim()
                val zh = o.optString("zh", en).trim()
                if (en.isEmpty() && zh.isEmpty()) continue
                val statObj = modStatsMap[en.lowercase()]
                val srArr = o.optJSONArray("sr")
                val sources = buildList {
                    if (srArr != null) {
                        for (j in 0 until srArr.length()) {
                            val s = srArr.optJSONObject(j) ?: continue
                            add(
                                CodexDropSource(
                                    locationZh = s.optString("zh", ""),
                                    locationEn = s.optString("en", ""),
                                    chance = if (s.has("ch") && !s.isNull("ch")) s.optDouble("ch", 0.0) else null,
                                    rotation = s.optString("rot", "")
                                )
                            )
                        }
                    }
                }
                mods.add(
                    CodexModItem(
                        id = "mod:${en.lowercase().ifBlank { zh }}",
                        nameZh = zh.ifBlank { en },
                        nameEn = en.ifBlank { zh },
                        type = o.optString("tp", ""),
                        polarity = o.optString("pol", statObj?.optString("pol", "") ?: ""),
                        rarity = o.optString("rar", ""),
                        drain = statObj?.optInt("drain", 0) ?: 0,
                        compatZh = statObj?.optString("compat_zh", "") ?: "",
                        compatEn = statObj?.optString("compat_en", "") ?: "",
                        statsZh = statObj?.optString("zh", "") ?: "",
                        statsEn = statObj?.optString("en", "") ?: "",
                        sources = sources
                    )
                )
            }
        }
    } catch (_: Exception) {
    }

    // 3. Gear (Warframes, Weapons, and any future Companion entries in gear.json)
    val warframes = mutableListOf<CodexGearItem>()
    val weapons = mutableListOf<CodexGearItem>()
    val companions = mutableListOf<CodexCompanionItem>()
    try {
        val raw = store.loadGearWikiJson()
        if (raw.isNotBlank()) {
            val arr = JSONObject(raw).optJSONArray("gear") ?: JSONArray()
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                val kind = o.optString("kind", "").lowercase()
                val en = o.optString("name_en", "").trim()
                val zh = o.optString("name_zh", en).trim()
                if (en.isEmpty() && zh.isEmpty()) continue
                val compArr = o.optJSONArray("components")
                val comps = buildList {
                    if (compArr != null) {
                        for (j in 0 until compArr.length()) {
                            val c = compArr.optJSONObject(j) ?: continue
                            val sArr = c.optJSONArray("sources")
                            val srcs = buildList {
                                if (sArr != null) {
                                    for (k in 0 until sArr.length()) {
                                        val s = sArr.optJSONObject(k) ?: continue
                                        add(
                                            CodexDropSource(
                                                locationZh = s.optString("location_zh", ""),
                                                locationEn = s.optString("location_en", ""),
                                                chance = if (s.has("chance") && !s.isNull("chance")) s.optDouble("chance", 0.0) else null,
                                                rotation = s.optString("rotation", "")
                                            )
                                        )
                                    }
                                }
                            }
                            add(
                                CodexGearComponent(
                                    nameZh = c.optString("name_zh", ""),
                                    nameEn = c.optString("name_en", ""),
                                    sources = srcs
                                )
                            )
                        }
                    }
                }
                when (kind) {
                    "warframe" -> warframes.add(
                        CodexGearItem(
                            id = "wf:${en.lowercase()}",
                            kind = kind,
                            nameZh = zh,
                            nameEn = en,
                            masteryReq = o.optInt("mastery_req", 0),
                            primarySourceZh = o.optString("primary_source_zh", ""),
                            components = comps
                        )
                    )
                    "companion" -> companions.add(
                        CodexCompanionItem(
                            id = "comp:${en.lowercase()}",
                            nameZh = zh,
                            nameEn = en,
                            badgeZh = o.optString("primary_source_zh", "同伴").ifBlank { "同伴" },
                            badgeEn = "Companion",
                            traitZh = "",
                            traitEn = "",
                            mods = emptyList(),
                            notesZh = "",
                            notesEn = "",
                            components = comps
                        )
                    )
                    else -> weapons.add(
                        CodexGearItem(
                            id = "wpn:${en.lowercase()}",
                            kind = kind,
                            nameZh = zh,
                            nameEn = en,
                            masteryReq = o.optInt("mastery_req", 0),
                            primarySourceZh = o.optString("primary_source_zh", ""),
                            components = comps
                        )
                    )
                }
            }
        }
    } catch (_: Exception) {
    }

    // 4. Companions are loaded purely from gear.json (kind == "companion") — no companion weapons or build templates mixed in.

    // 5. Arcanes
    val arcanes = mutableListOf<CodexArcaneItem>()
    try {
        val raw = store.loadArcanesCatalogJson()
        if (raw.isNotBlank()) {
            val arr = JSONObject(raw).optJSONArray("arcanes") ?: JSONArray()
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                val slug = o.optString("slug", "arcane_$i")
                val dArr = o.optJSONArray("drops")
                val drops = buildList {
                    if (dArr != null) {
                        for (j in 0 until dArr.length()) {
                            val d = dArr.optJSONObject(j) ?: continue
                            val loc = d.optString("location", "").trim()
                            if (loc.isNotEmpty()) {
                                add(loc to d.optDouble("chance", 0.0))
                            }
                        }
                    }
                }
                arcanes.add(
                    CodexArcaneItem(
                        id = "arcane:$slug",
                        nameZh = o.optString("name_zh", o.optString("name_en", slug)),
                        nameEn = o.optString("name_en", slug),
                        slot = o.optString("slot", ""),
                        rarity = o.optString("rarity", ""),
                        statsZh = o.optString("stats_zh", ""),
                        statsEn = o.optString("stats_en", ""),
                        drops = drops
                    )
                )
            }
        }
    } catch (_: Exception) {
    }

    return CodexDataBundle(
        resources = resources,
        mods = mods,
        warframes = warframes,
        weapons = weapons,
        companions = companions,
        arcanes = arcanes
    )
}
