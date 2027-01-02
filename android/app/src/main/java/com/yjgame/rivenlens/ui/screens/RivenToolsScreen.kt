package com.yjgame.rivenlens.ui.screens

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.res.Configuration
import android.graphics.BitmapFactory
import android.net.Uri
import android.widget.Toast
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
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
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import com.yjgame.rivenlens.core.BuildOptimizer
import com.yjgame.rivenlens.core.PrimePriceMatcher
import com.yjgame.rivenlens.core.RivenCardExporter
import com.yjgame.rivenlens.core.RivenEvaluator
import com.yjgame.rivenlens.core.RivenStatInput
import com.yjgame.rivenlens.core.Top10MarketSummary
import com.yjgame.rivenlens.core.WmOrdersClient
import com.yjgame.rivenlens.data.AssetDataStore
import com.yjgame.rivenlens.data.RivenWeaponInfo
import com.yjgame.rivenlens.data.WishlistItem
import com.yjgame.rivenlens.data.WishlistStore
import com.yjgame.rivenlens.ui.i18n.isEnglish
import com.yjgame.rivenlens.ui.i18n.pickLang
import com.yjgame.rivenlens.ui.i18n.tr
import com.yjgame.rivenlens.ui.theme.*
import kotlinx.coroutines.launch
import kotlin.math.roundToInt

@Composable
fun RivenToolsScreen(
    assetStore: AssetDataStore,
    evaluator: RivenEvaluator,
    primeMatcher: PrimePriceMatcher,
    buildOptimizer: BuildOptimizer,
    wmOrdersClient: WmOrdersClient,
    importedWeaponName: String? = null,
    importedRank: Int = 8,
    importedStats: List<RivenStatInput> = emptyList(),
    initialPriceQuery: String = "",
    onConsumedPriceQuery: () -> Unit = {},
    fontScale: Float = 1.0f,
    onFontScaleChange: (Float) -> Unit = {}
) {
    var priceQuery by remember { mutableStateOf(initialPriceQuery) }
    var fontPanelExpanded by remember { mutableStateOf(false) }
    val tabs = listOf(
        tr("查价", "Price"),
        tr("紫卡估值", "Riven"),
        tr("配装优化", "Build"),
        tr("配卡库", "Templates")
    )
    val subPagerState = rememberPagerState(
        initialPage = if (importedWeaponName != null) 1 else 0,
        pageCount = { tabs.size }
    )
    val coroutineScope = rememberCoroutineScope()

    // Shared Riven calculator state so Tab 1 -> Tab 2 seamlessly passes the evaluated Riven
    var selectedWeapon by remember {
        mutableStateOf(
            importedWeaponName?.let { evaluator.findWeapon(it) }
                ?: evaluator.findWeapon("托里德")
                ?: assetStore.canonicalWeapons.firstOrNull()
        )
    }
    var rivenRank by remember { mutableIntStateOf(importedRank) }
    var currentStats by remember { mutableStateOf(importedStats) }

    LaunchedEffect(importedWeaponName, importedStats) {
        if (importedWeaponName != null) {
            evaluator.findWeapon(importedWeaponName)?.let { selectedWeapon = it }
            rivenRank = importedRank
            currentStats = importedStats
            subPagerState.animateScrollToPage(1)
        }
    }

    LaunchedEffect(initialPriceQuery) {
        if (initialPriceQuery.isNotBlank()) {
            priceQuery = initialPriceQuery
            subPagerState.animateScrollToPage(0)
            onConsumedPriceQuery()
        }
    }

    val config = LocalConfiguration.current
    val isCompactHeight = config.orientation == Configuration.ORIENTATION_LANDSCAPE || config.screenHeightDp < 500
    val fontPct = (fontScale.coerceIn(0.85f, 1.30f) * 100f).roundToInt()
    val density = LocalDensity.current
    val dragThresholdPx = with(density) { 48.dp.toPx() }
    val subTabDragModifier = Modifier.pointerInput(tabs.size, dragThresholdPx) {
        var totalDrag = 0f
        detectHorizontalDragGestures(
            onDragStart = { totalDrag = 0f },
            onDragCancel = { totalDrag = 0f },
            onHorizontalDrag = { _, dragAmount -> totalDrag += dragAmount },
            onDragEnd = {
                if (kotlin.math.abs(totalDrag) >= dragThresholdPx) {
                    val cur = subPagerState.currentPage
                    val next = if (totalDrag < 0f) {
                        (cur + 1).coerceAtMost(tabs.lastIndex)
                    } else {
                        (cur - 1).coerceAtLeast(0)
                    }
                    if (next != cur) {
                        coroutineScope.launch { subPagerState.animateScrollToPage(next) }
                    }
                }
                totalDrag = 0f
            }
        )
    }

    if (isCompactHeight) {
        Column(Modifier.fillMaxSize()) {
            Surface(color = SurfaceCard, modifier = Modifier.fillMaxWidth()) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(min = 42.dp)
                        .padding(horizontal = 10.dp, vertical = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    Text(
                        tr("工具", "Tools"),
                        style = MaterialTheme.typography.titleMedium,
                        color = OrokinGold,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1,
                        softWrap = false
                    )
                    Row(
                        modifier = Modifier.weight(1f).then(subTabDragModifier),
                        horizontalArrangement = Arrangement.spacedBy(4.dp)
                    ) {
                        tabs.forEachIndexed { i, title ->
                            val selected = subPagerState.currentPage == i
                            if (selected) {
                                Button(
                                    onClick = { coroutineScope.launch { subPagerState.animateScrollToPage(i) } },
                                    modifier = Modifier.weight(1f).heightIn(min = 32.dp),
                                    contentPadding = PaddingValues(horizontal = 4.dp, vertical = 4.dp),
                                    shape = RoundedCornerShape(8.dp),
                                    colors = ButtonDefaults.buttonColors(
                                        containerColor = OrokinGold,
                                        contentColor = OnAccentText
                                    )
                                ) {
                                    Text(
                                        text = title,
                                        style = MaterialTheme.typography.labelMedium,
                                        fontWeight = FontWeight.Bold,
                                        maxLines = 1,
                                        softWrap = false,
                                        overflow = TextOverflow.Ellipsis
                                    )
                                }
                            } else {
                                OutlinedButton(
                                    onClick = { coroutineScope.launch { subPagerState.animateScrollToPage(i) } },
                                    modifier = Modifier.weight(1f).heightIn(min = 32.dp),
                                    contentPadding = PaddingValues(horizontal = 4.dp, vertical = 4.dp),
                                    shape = RoundedCornerShape(8.dp),
                                    border = BorderStroke(1.dp, BorderInk)
                                ) {
                                    Text(
                                        text = title,
                                        style = MaterialTheme.typography.labelMedium,
                                        color = TextPrimary,
                                        maxLines = 1,
                                        softWrap = false,
                                        overflow = TextOverflow.Ellipsis
                                    )
                                }
                            }
                        }
                    }
                    OutlinedButton(
                        onClick = { fontPanelExpanded = !fontPanelExpanded },
                        modifier = Modifier.heightIn(min = 32.dp),
                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 4.dp),
                        shape = RoundedCornerShape(8.dp),
                        border = BorderStroke(1.dp, if (fontPanelExpanded) OrokinGold else BorderInk)
                    ) {
                        Text(
                            "Aa $fontPct%",
                            style = MaterialTheme.typography.labelMedium,
                            color = if (fontPanelExpanded) OrokinGold else TextPrimary,
                            fontWeight = FontWeight.Bold,
                            maxLines = 1,
                            softWrap = false
                        )
                    }
                }
            }
            HorizontalDivider(color = BorderInk, thickness = 1.dp)
            if (fontPanelExpanded) {
                InlineFontScalePanel(
                    fontScale = fontScale,
                    onFontScaleChange = onFontScaleChange,
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp)
                )
            }
            Box(Modifier.weight(1f).fillMaxWidth().padding(horizontal = 10.dp, vertical = 6.dp)) {
                HorizontalPager(
                    state = subPagerState,
                    modifier = Modifier.fillMaxSize(),
                    beyondViewportPageCount = 1,
                    userScrollEnabled = false
                ) { page ->
                    when (page) {
                        0 -> PriceDatabaseSubTab(primeMatcher, wmOrdersClient, query = priceQuery, onQueryChange = { priceQuery = it }, isCompactHeight = true)
                        1 -> RivenCalculatorSubTab(
                            assetStore = assetStore,
                            evaluator = evaluator,
                            weapon = selectedWeapon,
                            onWeaponChange = { selectedWeapon = it },
                            rank = rivenRank,
                            onRankChange = { rivenRank = it },
                            stats = currentStats,
                            onStatsChange = { currentStats = it },
                            onGoOptimizer = { coroutineScope.launch { subPagerState.animateScrollToPage(2) } },
                            isCompactHeight = true
                        )
                        2 -> BuildOptimizerSubTab(
                            buildOptimizer = buildOptimizer,
                            weapon = selectedWeapon,
                            onWeaponChange = { selectedWeapon = it },
                            stats = currentStats,
                            isCompactHeight = true
                        )
                        3 -> FrameTemplatesSubTab(isCompactHeight = true)
                    }
                }
            }
        }
    } else {
        Column(Modifier.fillMaxSize().padding(start = 10.dp, end = 10.dp, top = 4.dp, bottom = 6.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth().padding(bottom = 2.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    tabs.getOrElse(subPagerState.currentPage) { "" },
                    style = MaterialTheme.typography.labelMedium,
                    color = OrokinGold,
                    fontWeight = FontWeight.Bold,
                    maxLines = 1,
                    softWrap = false
                )
                Surface(
                    color = if (fontPanelExpanded) OrokinGold else SurfaceElevated,
                    shape = RoundedCornerShape(8.dp),
                    border = BorderStroke(1.dp, BorderInk),
                    modifier = Modifier.clickable { fontPanelExpanded = !fontPanelExpanded }
                ) {
                    Text(
                        "Aa $fontPct%",
                        style = MaterialTheme.typography.labelSmall,
                        color = if (fontPanelExpanded) OnAccentText else TextPrimary,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1,
                        softWrap = false,
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp)
                    )
                }
            }
            if (fontPanelExpanded) {
                InlineFontScalePanel(
                    fontScale = fontScale,
                    onFontScaleChange = onFontScaleChange,
                    modifier = Modifier.padding(bottom = 4.dp)
                )
            }

            Box(Modifier.weight(1f).fillMaxWidth()) {
                HorizontalPager(
                    state = subPagerState,
                    modifier = Modifier.fillMaxSize(),
                    beyondViewportPageCount = 1,
                    userScrollEnabled = false
                ) { page ->
                    when (page) {
                        0 -> PriceDatabaseSubTab(primeMatcher, wmOrdersClient, query = priceQuery, onQueryChange = { priceQuery = it }, isCompactHeight = false)
                        1 -> RivenCalculatorSubTab(
                            assetStore = assetStore,
                            evaluator = evaluator,
                            weapon = selectedWeapon,
                            onWeaponChange = { selectedWeapon = it },
                            rank = rivenRank,
                            onRankChange = { rivenRank = it },
                            stats = currentStats,
                            onStatsChange = { currentStats = it },
                            onGoOptimizer = { coroutineScope.launch { subPagerState.animateScrollToPage(2) } },
                            isCompactHeight = false
                        )
                        2 -> BuildOptimizerSubTab(
                            buildOptimizer = buildOptimizer,
                            weapon = selectedWeapon,
                            onWeaponChange = { selectedWeapon = it },
                            stats = currentStats,
                            isCompactHeight = false
                        )
                        3 -> FrameTemplatesSubTab(isCompactHeight = false)
                    }
                }
            }

            Spacer(Modifier.height(6.dp))
            HorizontalDivider(color = BorderInk, thickness = 1.dp)
            Spacer(Modifier.height(6.dp))
            Surface(
                color = SurfaceCard,
                shape = RoundedCornerShape(10.dp),
                border = BorderStroke(1.dp, BorderInk),
                modifier = Modifier.fillMaxWidth().then(subTabDragModifier)
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth().padding(4.dp),
                    horizontalArrangement = Arrangement.spacedBy(4.dp)
                ) {
                    tabs.forEachIndexed { i, title ->
                        val selected = subPagerState.currentPage == i
                        if (selected) {
                            Button(
                                onClick = { coroutineScope.launch { subPagerState.animateScrollToPage(i) } },
                                modifier = Modifier.weight(1f).heightIn(min = 34.dp),
                                contentPadding = PaddingValues(horizontal = 4.dp, vertical = 6.dp),
                                shape = RoundedCornerShape(8.dp),
                                colors = ButtonDefaults.buttonColors(
                                    containerColor = OrokinGold,
                                    contentColor = OnAccentText
                                )
                            ) {
                                Text(
                                    text = title,
                                    style = MaterialTheme.typography.labelMedium,
                                    fontWeight = FontWeight.Bold,
                                    maxLines = 1,
                                    softWrap = false,
                                    overflow = TextOverflow.Ellipsis
                                )
                            }
                        } else {
                            OutlinedButton(
                                onClick = { coroutineScope.launch { subPagerState.animateScrollToPage(i) } },
                                modifier = Modifier.weight(1f).heightIn(min = 34.dp),
                                contentPadding = PaddingValues(horizontal = 4.dp, vertical = 6.dp),
                                shape = RoundedCornerShape(8.dp),
                                border = BorderStroke(1.dp, BorderInk)
                            ) {
                                Text(
                                    text = title,
                                    style = MaterialTheme.typography.labelMedium,
                                    color = TextPrimary,
                                    maxLines = 1,
                                    softWrap = false,
                                    overflow = TextOverflow.Ellipsis
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun InlineFontScalePanel(
    fontScale: Float,
    onFontScaleChange: (Float) -> Unit,
    modifier: Modifier = Modifier
) {
    val presets = listOf(
        0.85f to tr("小 85%", "85%"),
        1.00f to tr("标准 100%", "100%"),
        1.15f to tr("大 115%", "115%"),
        1.30f to tr("特大 130%", "130%")
    )
    Card(
        colors = CardDefaults.cardColors(containerColor = SurfaceCard),
        border = BorderStroke(1.dp, BorderInk),
        modifier = modifier.fillMaxWidth()
    ) {
        Column(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                presets.forEach { (scale, label) ->
                    val selected = kotlin.math.abs(fontScale - scale) < 0.02f
                    FilterChip(
                        selected = selected,
                        onClick = { onFontScaleChange(scale) },
                        modifier = Modifier.heightIn(min = 30.dp),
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
                            selectedBorderColor = BorderInk
                        ),
                        label = { Text(label, style = MaterialTheme.typography.labelMedium, maxLines = 1, softWrap = false) }
                    )
                }
            }
            Slider(
                value = fontScale.coerceIn(0.85f, 1.30f),
                onValueChange = { onFontScaleChange((it * 20f).roundToInt() / 20f) },
                valueRange = 0.85f..1.30f
            )
        }
    }
}

@Composable
private fun PriceDatabaseSubTab(
    primeMatcher: PrimePriceMatcher,
    wmOrdersClient: WmOrdersClient,
    query: String,
    onQueryChange: (String) -> Unit,
    isCompactHeight: Boolean = false
) {
    val cardPadV = if (isCompactHeight) 6.dp else 8.dp
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val wishlistStore = remember { WishlistStore.getInstance(context) }
    val wishlistItems by wishlistStore.items.collectAsState()
    val wishIds = remember(wishlistItems) { wishlistItems.map { it.id }.toSet() }
    var liveSummaries by remember { mutableStateOf<Map<String, Top10MarketSummary?>>(emptyMap()) }
    var queriedSlugs by remember { mutableStateOf<Set<String>>(emptySet()) }
    var loadingSlugs by remember { mutableStateOf<Set<String>>(emptySet()) }
    var expandedSlugs by remember { mutableStateOf<Set<String>>(emptySet()) }

    val primeResults = remember(query) { primeMatcher.searchPrime(query, 25) }
    val wmResults = remember(query) { if (query.isNotBlank()) primeMatcher.searchWmDict(query, 20) else emptyList() }

    fun queryLivePrice(slug: String) {
        if (slug in loadingSlugs) return
        loadingSlugs = loadingSlugs + slug
        scope.launch {
            val summary = runCatching { wmOrdersClient.fetchTop10Online(slug, "sell", null) }.getOrNull()
            liveSummaries = liveSummaries + (slug to summary)
            queriedSlugs = queriedSlugs + slug
            loadingSlugs = loadingSlugs - slug
        }
    }

    val vaultedLockBitmap: ImageBitmap? = remember(context) {
        runCatching {
            context.assets.open("icons/vaulted_chest.png").use { stream ->
                BitmapFactory.decodeStream(stream)?.asImageBitmap()
            }
        }.getOrNull()
    }

    fun copyWhisper(sellerName: String, enItemName: String, platinum: Int) {
        val cmd = WmOrdersClient.buildWhisperCommand(sellerName, enItemName, platinum)
        val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText("WM Whisper", cmd))
        Toast.makeText(
            context,
            tr("已复制私聊：$sellerName (${platinum}p)", "Whisper copied: $sellerName (${platinum}p)"),
            Toast.LENGTH_SHORT
        ).show()
    }

    Column(Modifier.fillMaxSize()) {
        if (!isCompactHeight) {
            val countText = buildString {
                append("${tr("Prime 部件", "Prime Parts")} ${primeResults.size}")
                if (wmResults.isNotEmpty()) append(" · WM ${wmResults.size}")
            }
            Text(
                countText,
                style = MaterialTheme.typography.labelSmall,
                color = TextSecondary,
                maxLines = 1,
                softWrap = false,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.padding(bottom = 4.dp)
            )
        }

        LazyColumn(
            modifier = Modifier.weight(1f).fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(6.dp)
        ) {
            if (isCompactHeight) {
                item {
                    CompactPriceSearchBox(
                        value = query,
                        onValueChange = onQueryChange,
                        placeholder = tr("搜索...", "Search..."),
                        modifier = Modifier.fillMaxWidth()
                    )
                }
            }
            if (primeResults.isNotEmpty()) {
                item {
                    Text(
                        tr("Prime 部件 (${primeResults.size})", "Prime Parts (${primeResults.size})"),
                        style = MaterialTheme.typography.bodyMedium,
                        color = OrokinGold,
                        fontWeight = FontWeight.Bold
                    )
                }
                items(primeResults, key = { "p_${it.slug}" }) { item ->
                    val isLoading = item.slug in loadingSlugs
                    val isQueried = item.slug in queriedSlugs
                    val summary = liveSummaries[item.slug]
                    val isExpanded = item.slug in expandedSlugs
                    val wishId = "wm_${item.slug}"
                    val isWished = wishId in wishIds
                    Card(
                        colors = CardDefaults.cardColors(containerColor = SurfaceCard),
                        border = BorderStroke(1.dp, BorderInk),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Column(
                            Modifier
                                .fillMaxWidth()
                                .clickable(enabled = !isLoading) { queryLivePrice(item.slug) }
                                .padding(horizontal = 10.dp, vertical = if (isCompactHeight) 6.dp else 7.dp),
                            verticalArrangement = Arrangement.spacedBy(2.dp)
                        ) {
                            // Row 1: Chinese name + vaulted lock icon on left, 2 compact icon buttons on right
                            Row(
                                Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Row(
                                    modifier = Modifier.weight(1f),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(4.dp)
                                ) {
                                    Text(
                                        text = pickLang(item.zhName, item.enName),
                                        style = MaterialTheme.typography.bodyMedium,
                                        fontWeight = FontWeight.Bold,
                                        color = TextPrimary,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                        modifier = Modifier.weight(1f, fill = false)
                                    )
                                    if (item.vaulted && vaultedLockBitmap != null) {
                                        Image(
                                            bitmap = vaultedLockBitmap,
                                            contentDescription = tr("已入库", "Vaulted"),
                                            colorFilter = ColorFilter.tint(TextSecondary),
                                            modifier = Modifier.size(14.dp)
                                        )
                                    }
                                }
                                Row(
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(2.dp)
                                ) {
                                    IconButton(
                                        onClick = {
                                            wishlistStore.toggle(
                                                WishlistItem(
                                                    id = wishId,
                                                    nameZh = item.zhName.ifBlank { item.enName },
                                                    nameEn = item.enName,
                                                    category = "交易查价"
                                                )
                                            )
                                        },
                                        modifier = Modifier.size(28.dp)
                                    ) {
                                        Icon(
                                            imageVector = if (isWished) Icons.Filled.Favorite else Icons.Outlined.FavoriteBorder,
                                            contentDescription = tr("愿望单", "Wishlist"),
                                            tint = if (isWished) CrimsonAlert else TextSecondary,
                                            modifier = Modifier.size(18.dp)
                                        )
                                    }
                                    IconButton(
                                        onClick = { queryLivePrice(item.slug) },
                                        enabled = !isLoading,
                                        modifier = Modifier.size(28.dp)
                                    ) {
                                        if (isLoading) {
                                            CircularProgressIndicator(
                                                modifier = Modifier.size(14.dp),
                                                strokeWidth = 2.dp,
                                                color = OrokinGold
                                            )
                                        } else {
                                            Icon(
                                                imageVector = Icons.Filled.Search,
                                                contentDescription = tr("查实时价", "Live Price"),
                                                tint = VoidCyan,
                                                modifier = Modifier.size(18.dp)
                                            )
                                        }
                                    }
                                }
                            }

                            // Row 2: Compact secondary subtitle
                            val primeSub = if (isEnglish()) item.zhName else item.enName
                            if (primeSub.isNotBlank() && primeSub != pickLang(item.zhName, item.enName)) {
                                Text(
                                    text = primeSub,
                                    style = MaterialTheme.typography.labelSmall,
                                    color = TextSecondary,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis
                                )
                            }

                            // Row 3: Single compact price & market line (matching OrderCard)
                            val priceLine = buildAnnotatedString {
                                withStyle(SpanStyle(color = OrokinGold, fontWeight = FontWeight.Bold)) {
                                    append("${"%.1f".format(item.platPrice)}p")
                                }
                                withStyle(SpanStyle(color = VoidCyan, fontWeight = FontWeight.Medium)) {
                                    append(tr("  ${item.ducats} 杜卡 · 量 ${item.volume}", "  ${item.ducats} Ducats · Vol ${item.volume}"))
                                }
                            }
                            Text(
                                text = priceLine,
                                style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis
                            )

                            if (isQueried) {
                                Spacer(Modifier.height(2.dp))
                                Top10SellersCollapsiblePanel(
                                    summary = summary,
                                    enItemName = item.enName,
                                    expanded = isExpanded,
                                    onToggleExpand = {
                                        expandedSlugs = if (isExpanded) expandedSlugs - item.slug else expandedSlugs + item.slug
                                    },
                                    onCopyWhisper = { seller, plat -> copyWhisper(seller, item.enName, plat) }
                                )
                            }
                        }
                    }
                }
            }

            if (wmResults.isNotEmpty()) {
                item {
                    Text(
                        tr("WM 全量词典 (${wmResults.size})", "WM Dictionary (${wmResults.size})"),
                        style = MaterialTheme.typography.bodyMedium,
                        color = VoidCyan,
                        fontWeight = FontWeight.Bold
                    )
                }
                items(wmResults, key = { "w_${it.slug}" }) { item ->
                    val isLoading = item.slug in loadingSlugs
                    val isQueried = item.slug in queriedSlugs
                    val summary = liveSummaries[item.slug]
                    val isExpanded = item.slug in expandedSlugs
                    val wishId = "wm_${item.slug}"
                    val isWished = wishId in wishIds
                    Card(
                        colors = CardDefaults.cardColors(containerColor = SurfaceCard),
                        border = BorderStroke(1.dp, BorderInk),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Column(
                            Modifier
                                .fillMaxWidth()
                                .clickable(enabled = !isLoading) { queryLivePrice(item.slug) }
                                .padding(horizontal = 10.dp, vertical = if (isCompactHeight) 6.dp else 7.dp),
                            verticalArrangement = Arrangement.spacedBy(2.dp)
                        ) {
                            Row(
                                Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Text(
                                    text = pickLang(item.zhName, item.enName),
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
                                        onClick = {
                                            wishlistStore.toggle(
                                                WishlistItem(
                                                    id = wishId,
                                                    nameZh = item.zhName.ifBlank { item.enName },
                                                    nameEn = item.enName,
                                                    category = "交易查价"
                                                )
                                            )
                                        },
                                        modifier = Modifier.size(28.dp)
                                    ) {
                                        Icon(
                                            imageVector = if (isWished) Icons.Filled.Favorite else Icons.Outlined.FavoriteBorder,
                                            contentDescription = tr("愿望单", "Wishlist"),
                                            tint = if (isWished) CrimsonAlert else TextSecondary,
                                            modifier = Modifier.size(18.dp)
                                        )
                                    }
                                    IconButton(
                                        onClick = {
                                            context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://warframe.market/items/${item.slug}")))
                                        },
                                        modifier = Modifier.size(28.dp)
                                    ) {
                                        Icon(
                                            imageVector = Icons.AutoMirrored.Filled.OpenInNew,
                                            contentDescription = tr("打开 WM", "Open WM"),
                                            tint = VoidCyan,
                                            modifier = Modifier.size(18.dp)
                                        )
                                    }
                                }
                            }
                            Text(
                                text = item.enName,
                                style = MaterialTheme.typography.labelSmall,
                                color = TextSecondary,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis
                            )
                            if (isQueried) {
                                Spacer(Modifier.height(2.dp))
                                Top10SellersCollapsiblePanel(
                                    summary = summary,
                                    enItemName = item.enName,
                                    expanded = isExpanded,
                                    onToggleExpand = {
                                        expandedSlugs = if (isExpanded) expandedSlugs - item.slug else expandedSlugs + item.slug
                                    },
                                    onCopyWhisper = { seller, plat -> copyWhisper(seller, item.enName, plat) }
                                )
                            }
                        }
                    }
                }
            }
        }

        if (!isCompactHeight) {
            CompactPriceSearchBox(
                value = query,
                onValueChange = onQueryChange,
                placeholder = tr("搜索...", "Search..."),
                modifier = Modifier.fillMaxWidth().padding(top = 4.dp)
            )
        }
    }
}

@Composable
private fun CompactPriceSearchBox(
    value: String,
    onValueChange: (String) -> Unit,
    placeholder: String,
    modifier: Modifier = Modifier
) {
    Surface(
        color = SurfaceCard,
        shape = RoundedCornerShape(8.dp),
        border = BorderStroke(1.dp, BorderInk),
        modifier = modifier.heightIn(min = 40.dp)
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 10.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp)
        ) {
            Icon(
                imageVector = Icons.Default.Search,
                contentDescription = null,
                tint = TextSecondary,
                modifier = Modifier.size(18.dp)
            )
            Box(
                modifier = Modifier.weight(1f),
                contentAlignment = Alignment.CenterStart
            ) {
                if (value.isEmpty()) {
                    Text(
                        text = placeholder,
                        style = MaterialTheme.typography.bodyMedium,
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
                    textStyle = MaterialTheme.typography.bodyMedium.copy(color = TextPrimary),
                    cursorBrush = SolidColor(OrokinGold),
                    modifier = Modifier.fillMaxWidth()
                )
            }
            if (value.isNotEmpty()) {
                Icon(
                    imageVector = Icons.Default.Close,
                    contentDescription = null,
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
private fun Top10SellersCollapsiblePanel(
    summary: Top10MarketSummary?,
    enItemName: String,
    expanded: Boolean,
    onToggleExpand: () -> Unit,
    onCopyWhisper: (sellerName: String, platinum: Int) -> Unit
) {
    if (summary == null || summary.orders.isEmpty()) {
        Text(tr("暂无在线 (ingame) 卖单", "No online (ingame) sell orders"), style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        return
    }
    Surface(
        color = SurfaceElevated,
        shape = RoundedCornerShape(8.dp),
        border = BorderStroke(1.dp, BorderInk.copy(alpha = 0.6f)),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(Modifier.fillMaxWidth()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable { onToggleExpand() }
                    .padding(horizontal = 10.dp, vertical = 8.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    tr(
                        "实时在线最低 ${summary.minPrice}p · Top${summary.sampleCount}均 ${"%.1f".format(summary.avgPrice)}p",
                        "Live Min ${summary.minPrice}p · Top${summary.sampleCount} Avg ${"%.1f".format(summary.avgPrice)}p"
                    ),
                    style = MaterialTheme.typography.bodySmall,
                    color = EmeraldOk,
                    fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.weight(1f)
                )
                Text(
                    if (expanded) tr("[▼ 收起前${summary.orders.size}低价]", "[▼ Hide Top ${summary.orders.size}]") else tr("[▶ 展开前${summary.orders.size}低价]", "[▶ Show Top ${summary.orders.size}]"),
                    style = MaterialTheme.typography.labelSmall,
                    color = VoidCyan,
                    fontWeight = FontWeight.Bold,
                    maxLines = 1,
                    softWrap = false
                )
            }
            if (expanded) {
                HorizontalDivider(color = BorderInk.copy(alpha = 0.35f), thickness = 1.dp)
                Column(
                    Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 6.dp),
                    verticalArrangement = Arrangement.spacedBy(4.dp)
                ) {
                    summary.orders.forEachIndexed { idx, order ->
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp)
                        ) {
                            Text(
                                "#${idx + 1}",
                                style = MaterialTheme.typography.labelSmall,
                                color = TextSecondary,
                                modifier = Modifier.width(22.dp)
                            )
                            Text(
                                "${order.platinum}p",
                                style = MaterialTheme.typography.bodySmall,
                                color = OrokinGold,
                                fontWeight = FontWeight.Bold,
                                modifier = Modifier.width(46.dp)
                            )
                            Text(
                                text = order.ingameName,
                                style = MaterialTheme.typography.bodySmall,
                                color = TextPrimary,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                modifier = Modifier.weight(1f)
                            )
                            val meta = buildString {
                                append("×${order.quantity}")
                                order.modRank?.let { append(" · Lv.$it") }
                            }
                            Text(
                                text = meta,
                                style = MaterialTheme.typography.labelSmall,
                                color = TextSecondary
                            )
                            OutlinedButton(
                                onClick = { onCopyWhisper(order.ingameName, order.platinum) },
                                contentPadding = PaddingValues(horizontal = 8.dp, vertical = 4.dp),
                                border = BorderStroke(1.dp, BorderInk),
                                modifier = Modifier.heightIn(min = 30.dp)
                            ) {
                                Text(tr("复制私聊", "Whisper"), style = MaterialTheme.typography.labelSmall, color = VoidCyan, maxLines = 1, softWrap = false)
                            }
                        }
                    }
                    Text(
                        tr(
                            "指令格式：/w <卖家> Hi! I want to buy: \"$enItemName\" for <价> platinum. (warframe.market)",
                            "Format: /w <seller> Hi! I want to buy: \"$enItemName\" for <price> platinum. (warframe.market)"
                        ),
                        style = MaterialTheme.typography.labelSmall,
                        color = TextSecondary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }
            }
        }
    }
}

@Composable
private fun RivenCalculatorSubTab(
    assetStore: AssetDataStore,
    evaluator: RivenEvaluator,
    weapon: RivenWeaponInfo?,
    onWeaponChange: (RivenWeaponInfo) -> Unit,
    rank: Int,
    onRankChange: (Int) -> Unit,
    stats: List<RivenStatInput>,
    onStatsChange: (List<RivenStatInput>) -> Unit,
    onGoOptimizer: () -> Unit,
    isCompactHeight: Boolean = false
) {
    val cardPadV = if (isCompactHeight) 6.dp else 8.dp
    val context = LocalContext.current
    var weaponQuery by remember { mutableStateOf("") }
    var valInput by remember { mutableStateOf("120") }
    var isNegInput by remember { mutableStateOf(false) }

    val matchedWeapons = remember(weaponQuery) {
        val q = weaponQuery.trim().lowercase()
        if (q.isEmpty()) assetStore.canonicalWeapons.take(15)
        else assetStore.canonicalWeapons.filter {
            it.zhName.lowercase().contains(q) || it.enName.lowercase().contains(q)
        }.take(15)
    }

    val curWeapon = weapon ?: assetStore.canonicalWeapons.firstOrNull() ?: return
    val classAttrs = remember(curWeapon.rivenClass) { evaluator.attributesForClass(curWeapon.rivenClass) }
    var selectedAttrIdx by remember(curWeapon.rivenClass) { mutableIntStateOf(0) }
    val evalResult = remember(curWeapon, stats, rank) { evaluator.evaluate(curWeapon, stats, rank) }
    val curAttr = classAttrs.getOrNull(selectedAttrIdx)

    val curWeaponDisplay = pickLang(curWeapon.zhName, curWeapon.enName)

    Column(Modifier.fillMaxSize()) {
        if (!isCompactHeight) {
            Text(
                "$curWeaponDisplay · ${tr("倾向", "Disp")} ${"%.2f".format(curWeapon.disposition)} · Lv.$rank/8",
                style = MaterialTheme.typography.labelSmall,
                color = TextSecondary,
                maxLines = 1,
                softWrap = false,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.padding(bottom = 4.dp)
            )
        }

        LazyColumn(
            modifier = Modifier.weight(1f).fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(if (isCompactHeight) 6.dp else 8.dp)
        ) {
            if (isCompactHeight) {
                item {
                    OutlinedTextField(
                        value = weaponQuery,
                        onValueChange = { weaponQuery = it },
                        placeholder = { Text(tr("搜索武器（当前：$curWeaponDisplay · 倾向 ${"%.2f".format(curWeapon.disposition)}）", "Search weapon ($curWeaponDisplay · Disp ${"%.2f".format(curWeapon.disposition)})")) },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    if (weaponQuery.isNotBlank()) {
                        LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.padding(top = 4.dp)) {
                            items(matchedWeapons.take(6), key = { it.slug.ifBlank { it.zhName } }) { w ->
                                SuggestionChip(
                                    onClick = {
                                        onWeaponChange(w)
                                        weaponQuery = ""
                                    },
                                    label = { Text(pickLang(w.zhName, w.enName), maxLines = 1, softWrap = false) }
                                )
                            }
                        }
                    }
                }
            }
            item {
                Card(
                    colors = CardDefaults.cardColors(containerColor = SurfaceCard),
                    border = BorderStroke(1.dp, BorderInk)
                ) {
                    Column(Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = cardPadV)) {
                        Text(evalResult.summaryText, color = OrokinGold, fontWeight = FontWeight.Bold)
                        Spacer(Modifier.height(4.dp))
                        Text(
                            tr(
                                "紫卡等级：$rank / 8（按 (等级+1)/9 动态折算上下限）",
                                "Riven Rank: $rank / 8 (scaled by (rank+1)/9)"
                            ),
                            style = MaterialTheme.typography.bodySmall,
                            color = TextSecondary
                        )
                        Slider(
                            value = rank.toFloat(),
                            onValueChange = { onRankChange(it.roundToInt()) },
                            valueRange = 0f..8f,
                            steps = 7
                        )
                        evalResult.recommendedTier?.let { tier ->
                            Text(tr("推荐正词条：${tier.positives.joinToString(" / ")}", "Recommended +: ${tier.positives.joinToString(" / ")}"), style = MaterialTheme.typography.bodySmall, color = EmeraldOk)
                            if (tier.negatives.isNotEmpty()) {
                                Text(tr("推荐负词条：${tier.negatives.joinToString(" / ")}", "Recommended -: ${tier.negatives.joinToString(" / ")}"), style = MaterialTheme.typography.bodySmall, color = VoidCyan)
                            }
                        }
                    }
                }
            }

            item {
                Card(
                    colors = CardDefaults.cardColors(containerColor = SurfaceCard),
                    border = BorderStroke(1.dp, BorderInk)
                ) {
                    Column(Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = cardPadV), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text(tr("添加词条 (最多 3 正 1 负)", "Add Stat (Max 3+ 1-)"), fontWeight = FontWeight.SemiBold, color = TextPrimary)
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp)
                        ) {
                            OutlinedButton(
                                onClick = {
                                    if (classAttrs.isNotEmpty()) selectedAttrIdx = (selectedAttrIdx + 1) % classAttrs.size
                                },
                                modifier = Modifier.weight(1f).heightIn(min = 38.dp),
                                border = BorderStroke(1.dp, BorderInk),
                                contentPadding = PaddingValues(horizontal = 10.dp, vertical = 8.dp)
                            ) {
                                Text(
                                    curAttr?.let { pickLang(it.zhName, it.enName) } ?: tr("选择词条", "Select Stat"),
                                    color = TextPrimary,
                                    maxLines = 1,
                                    softWrap = false,
                                    overflow = TextOverflow.Ellipsis
                                )
                            }
                            OutlinedTextField(
                                value = valInput,
                                onValueChange = { valInput = it },
                                label = { Text(tr("数值", "Value")) },
                                singleLine = true,
                                modifier = Modifier.width(84.dp)
                            )
                            FilterChip(
                                selected = isNegInput,
                                onClick = { isNegInput = !isNegInput },
                                modifier = Modifier.heightIn(min = 34.dp),
                                colors = FilterChipDefaults.filterChipColors(
                                    selectedContainerColor = OrokinGold,
                                    selectedLabelColor = OnAccentText,
                                    containerColor = SurfaceElevated,
                                    labelColor = TextPrimary
                                ),
                                border = FilterChipDefaults.filterChipBorder(
                                    enabled = true,
                                    selected = isNegInput,
                                    borderColor = BorderInk,
                                    selectedBorderColor = BorderInk
                                ),
                                label = { Text(if (isNegInput) tr("负", "-") else tr("正", "+"), maxLines = 1, softWrap = false) }
                            )
                        }
                        if (isCompactHeight) {
                            RivenActionButtonsRow(
                                onAddStat = {
                                    val num = valInput.toDoubleOrNull() ?: return@RivenActionButtonsRow
                                    val attr = curAttr ?: return@RivenActionButtonsRow
                                    if (stats.size < 4) {
                                        val signed = if (isNegInput) -kotlin.math.abs(num) else kotlin.math.abs(num)
                                        onStatsChange(stats + RivenStatInput(attr.slug, attr.zhName, signed, isNegInput))
                                    }
                                },
                                onClear = { onStatsChange(emptyList()) },
                                onGoOptimizer = onGoOptimizer
                            )
                        }
                    }
                }
            }

            if (evalResult.statResults.isNotEmpty()) {
                item {
                    Card(
                        colors = CardDefaults.cardColors(containerColor = SurfaceElevated),
                        border = BorderStroke(1.dp, BorderInk)
                    ) {
                        Column(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = cardPadV), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text(
                                tr(
                                    "综合评级：${evalResult.overallGrade} 级 (${evalResult.overallScore.roundToInt()} 分)",
                                    "Overall Grade: ${evalResult.overallGrade} (${evalResult.overallScore.roundToInt()} pts)"
                                ),
                                style = MaterialTheme.typography.titleMedium,
                                color = OrokinGold,
                                fontWeight = FontWeight.ExtraBold
                            )
                            evalResult.statResults.forEach { r ->
                                val sign = if (r.value >= 0) "+" else ""
                                val star = if (r.isRecommended) "★ " else ""
                                Text(
                                    "$star$sign${"%.1f".format(r.value)} ${r.zhName}",
                                    color = if (r.isNegative) PurpleRiven else TextPrimary,
                                    fontWeight = FontWeight.SemiBold
                                )
                                Text(
                                    tr("  理论区间：${RivenEvaluator.formatStatRange(r)}", "  Range: ${RivenEvaluator.formatStatRange(r)}"),
                                    style = MaterialTheme.typography.bodySmall,
                                    color = TextSecondary
                                )
                            }
                            Spacer(Modifier.height(4.dp))
                            OutlinedButton(
                                onClick = {
                                    val statsLines = evalResult.statResults.map { r ->
                                        val sign = if (r.value >= 0) "+" else ""
                                        val star = if (r.isRecommended) "★ " else ""
                                        "$star$sign${"%.1f".format(r.value)} ${r.zhName} (${RivenEvaluator.formatStatRange(r)})"
                                    }
                                    val ok = RivenCardExporter.exportAndShare(
                                        context = context,
                                        weaponName = curWeapon.zhName,
                                        grade = evalResult.overallGrade,
                                        score = evalResult.overallScore,
                                        summary = evalResult.summaryText,
                                        statsLines = statsLines,
                                        isLightTheme = IsLightTheme
                                    )
                                    if (!ok) {
                                        Toast.makeText(context, tr("导出战绩图失败", "Failed to export card"), Toast.LENGTH_SHORT).show()
                                    }
                                },
                                modifier = Modifier.fillMaxWidth().heightIn(min = 36.dp),
                                border = BorderStroke(1.dp, BorderInk),
                                contentPadding = PaddingValues(horizontal = 10.dp, vertical = 6.dp)
                            ) {
                                Text(tr("分享战绩图", "Share Riven Card"), color = OrokinGold, fontWeight = FontWeight.Bold, maxLines = 1, softWrap = false)
                            }
                        }
                    }
                }
            }
        }

        if (!isCompactHeight) {
            if (weaponQuery.isNotBlank()) {
                LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.padding(top = 4.dp)) {
                    items(matchedWeapons.take(6), key = { it.slug.ifBlank { it.zhName } }) { w ->
                        SuggestionChip(
                            onClick = {
                                onWeaponChange(w)
                                weaponQuery = ""
                            },
                            label = { Text(pickLang(w.zhName, w.enName), maxLines = 1, softWrap = false) }
                        )
                    }
                }
            }
            OutlinedTextField(
                value = weaponQuery,
                onValueChange = { weaponQuery = it },
                placeholder = { Text(tr("搜索武器（当前：$curWeaponDisplay · 倾向 ${"%.2f".format(curWeapon.disposition)}）", "Search weapon ($curWeaponDisplay · Disp ${"%.2f".format(curWeapon.disposition)})")) },
                singleLine = true,
                modifier = Modifier.fillMaxWidth().padding(top = 4.dp)
            )
            RivenActionButtonsRow(
                onAddStat = {
                    val num = valInput.toDoubleOrNull() ?: return@RivenActionButtonsRow
                    val attr = curAttr ?: return@RivenActionButtonsRow
                    if (stats.size < 4) {
                        val signed = if (isNegInput) -kotlin.math.abs(num) else kotlin.math.abs(num)
                        onStatsChange(stats + RivenStatInput(attr.slug, attr.zhName, signed, isNegInput))
                    }
                },
                onClear = { onStatsChange(emptyList()) },
                onGoOptimizer = onGoOptimizer,
                onShareCard = if (evalResult.statResults.isNotEmpty()) {
                    {
                        val statsLines = evalResult.statResults.map { r ->
                            val sign = if (r.value >= 0) "+" else ""
                            val star = if (r.isRecommended) "★ " else ""
                            "$star$sign${"%.1f".format(r.value)} ${r.zhName} (${RivenEvaluator.formatStatRange(r)})"
                        }
                        val ok = RivenCardExporter.exportAndShare(
                            context = context,
                            weaponName = curWeapon.zhName,
                            grade = evalResult.overallGrade,
                            score = evalResult.overallScore,
                            summary = evalResult.summaryText,
                            statsLines = statsLines,
                            isLightTheme = IsLightTheme
                        )
                        if (!ok) {
                            Toast.makeText(context, tr("导出战绩图失败", "Failed to export card"), Toast.LENGTH_SHORT).show()
                        }
                    }
                } else null,
                modifier = Modifier.padding(top = 4.dp)
            )
        }
    }
}

@Composable
private fun RivenActionButtonsRow(
    onAddStat: () -> Unit,
    onClear: () -> Unit,
    onGoOptimizer: () -> Unit,
    onShareCard: (() -> Unit)? = null,
    modifier: Modifier = Modifier
) {
    Row(
        modifier = modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(5.dp)
    ) {
        Button(
            onClick = onAddStat,
            modifier = Modifier.weight(1f).heightIn(min = 36.dp),
            colors = ButtonDefaults.buttonColors(containerColor = OrokinGold, contentColor = OnAccentText),
            contentPadding = PaddingValues(horizontal = 6.dp, vertical = 6.dp)
        ) { Text(tr("添加词条", "Add"), style = MaterialTheme.typography.labelMedium, maxLines = 1, softWrap = false) }
        OutlinedButton(
            onClick = onClear,
            modifier = Modifier.heightIn(min = 36.dp),
            border = BorderStroke(1.dp, BorderInk),
            contentPadding = PaddingValues(horizontal = 10.dp, vertical = 6.dp)
        ) { Text(tr("清空", "Clear"), style = MaterialTheme.typography.labelMedium, color = TextPrimary, maxLines = 1, softWrap = false) }
        Button(
            onClick = onGoOptimizer,
            modifier = Modifier.weight(1f).heightIn(min = 36.dp),
            colors = ButtonDefaults.buttonColors(containerColor = OrokinGold, contentColor = OnAccentText),
            contentPadding = PaddingValues(horizontal = 6.dp, vertical = 6.dp)
        ) { Text(tr("配装优化", "Build"), style = MaterialTheme.typography.labelMedium, maxLines = 1, softWrap = false) }
        if (onShareCard != null) {
            OutlinedButton(
                onClick = onShareCard,
                modifier = Modifier.heightIn(min = 36.dp),
                border = BorderStroke(1.dp, BorderInk),
                contentPadding = PaddingValues(horizontal = 8.dp, vertical = 6.dp)
            ) { Text(tr("分享图", "Share"), style = MaterialTheme.typography.labelMedium, color = OrokinGold, fontWeight = FontWeight.Bold, maxLines = 1, softWrap = false) }
        }
    }
}

@Composable
private fun BuildOptimizerSubTab(
    buildOptimizer: BuildOptimizer,
    weapon: RivenWeaponInfo?,
    onWeaponChange: (RivenWeaponInfo) -> Unit,
    stats: List<RivenStatInput>,
    isCompactHeight: Boolean = false
) {
    val cardPadV = if (isCompactHeight) 6.dp else 8.dp
    val context = LocalContext.current
    val supportedWeapons = remember(buildOptimizer) { buildOptimizer.supportedWeapons() }
    val categories = remember { listOf("全部", "步枪", "霰弹枪", "手枪", "近战", "组合枪", "空战枪械") }
    var selectedCategory by remember { mutableStateOf("全部") }
    var weaponQuery by remember { mutableStateOf("") }

    // Ensure currently active weapon is a supported weapon with valid base stats
    val curWeapon = remember(weapon, supportedWeapons) {
        if (weapon != null && buildOptimizer.hasBaseStats(weapon)) weapon
        else supportedWeapons.firstOrNull { it.zhName == "托里德" } ?: supportedWeapons.firstOrNull()
    } ?: return

    val supportsValence = remember(curWeapon) { BuildOptimizer.supportsValence(curWeapon) }
    var valencePct by remember(curWeapon.slug) { mutableFloatStateOf(if (supportsValence) 60f else 0f) }
    val effectiveValence = if (supportsValence) (valencePct.coerceIn(25f, 60f) / 100f).toDouble() else 0.0

    val filteredWeapons = remember(supportedWeapons, selectedCategory, weaponQuery) {
        val q = weaponQuery.trim().lowercase()
        supportedWeapons.filter { w ->
            val catOk = selectedCategory == "全部" || buildOptimizer.weaponCategoryLabel(w) == selectedCategory
            val qOk = q.isEmpty() || w.zhName.lowercase().contains(q) || w.enName.lowercase().contains(q)
            catOk && qOk
        }
    }

    val rec = remember(curWeapon, stats, effectiveValence) {
        buildOptimizer.optimize(curWeapon, stats, valenceBonus = effectiveValence)
    }
    val incarnonTiers = remember(curWeapon.enName, curWeapon.zhName) {
        buildOptimizer.getIncarnonEvolutions(curWeapon.enName.ifBlank { curWeapon.zhName })
    }
    val priorityAugments = remember(curWeapon) {
        buildOptimizer.getPriorityAugments(curWeapon)
    }
    var weaponFilterExpanded by remember { mutableStateOf(false) }
    var incarnonExpanded by remember(curWeapon.slug) { mutableStateOf(false) }

    val curWeaponName = pickLang(curWeapon.zhName, curWeapon.enName)
    val curCatDisplay = weaponCategoryDisplay(buildOptimizer.weaponCategoryLabel(curWeapon))

    Column(Modifier.fillMaxSize()) {
        if (!isCompactHeight) {
            Text(
                "$curWeaponName · $curCatDisplay · ${tr("预估", "Est.")} ${"%.2f".format(rec.estimatedDpsMultiplier)}x",
                style = MaterialTheme.typography.labelSmall,
                color = TextSecondary,
                maxLines = 1,
                softWrap = false,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.padding(bottom = 4.dp)
            )
        }

        LazyColumn(
            modifier = Modifier.weight(1f).fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(if (isCompactHeight) 6.dp else 8.dp)
        ) {
            if (isCompactHeight) {
                item {
                    OutlinedTextField(
                        value = weaponQuery,
                        onValueChange = { weaponQuery = it },
                        placeholder = { Text(tr("搜索武器（当前：$curWeaponName · $curCatDisplay）", "Search weapon ($curWeaponName · $curCatDisplay)")) },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    if (weaponQuery.isNotBlank()) {
                        LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.padding(top = 4.dp)) {
                            items(filteredWeapons.take(16), key = { it.slug.ifBlank { it.zhName } }) { w ->
                                val isCur = w.slug == curWeapon.slug && w.zhName == curWeapon.zhName
                                FilterChip(
                                    selected = isCur,
                                    onClick = {
                                        onWeaponChange(w)
                                        weaponQuery = ""
                                    },
                                    modifier = Modifier.heightIn(min = 34.dp),
                                    colors = FilterChipDefaults.filterChipColors(
                                        selectedContainerColor = OrokinGold,
                                        selectedLabelColor = OnAccentText,
                                        containerColor = SurfaceElevated,
                                        labelColor = TextPrimary
                                    ),
                                    border = FilterChipDefaults.filterChipBorder(
                                        enabled = true,
                                        selected = isCur,
                                        borderColor = BorderInk,
                                        selectedBorderColor = BorderInk
                                    ),
                                    label = { Text(pickLang(w.zhName, w.enName), maxLines = 1, softWrap = false) }
                                )
                            }
                        }
                    }
                }
            }
            item {
                Card(
                    colors = CardDefaults.cardColors(containerColor = SurfaceCard),
                    border = BorderStroke(1.dp, BorderInk)
                ) {
                    Column(Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = cardPadV), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth().clickable { weaponFilterExpanded = !weaponFilterExpanded },
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text(
                                tr(
                                    "武器分类筛选（${supportedWeapons.size} 把可用 · ${weaponCategoryDisplay(selectedCategory)}）",
                                    "Weapon Category (${supportedWeapons.size} available · ${weaponCategoryDisplay(selectedCategory)})"
                                ),
                                style = MaterialTheme.typography.labelMedium,
                                color = VoidCyan,
                                modifier = Modifier.weight(1f),
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis
                            )
                            Text(
                                if (weaponFilterExpanded) tr("[▼ 收起]", "[▼ Hide]") else tr("[▶ 展开]", "[▶ Open]"),
                                style = MaterialTheme.typography.labelSmall,
                                color = VoidCyan,
                                fontWeight = FontWeight.Bold,
                                maxLines = 1,
                                softWrap = false
                            )
                        }
                        if (weaponFilterExpanded) {
                            LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                items(categories) { cat ->
                                    val isCatSelected = selectedCategory == cat
                                    FilterChip(
                                        selected = isCatSelected,
                                        onClick = { selectedCategory = cat },
                                        modifier = Modifier.heightIn(min = 34.dp),
                                        colors = FilterChipDefaults.filterChipColors(
                                            selectedContainerColor = OrokinGold,
                                            selectedLabelColor = OnAccentText,
                                            containerColor = SurfaceElevated,
                                            labelColor = TextPrimary
                                        ),
                                        border = FilterChipDefaults.filterChipBorder(
                                            enabled = true,
                                            selected = isCatSelected,
                                            borderColor = BorderInk,
                                            selectedBorderColor = BorderInk
                                        ),
                                        label = { Text(weaponCategoryDisplay(cat), maxLines = 1, softWrap = false) }
                                    )
                                }
                            }
                            if (selectedCategory != "全部") {
                                LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                    items(filteredWeapons.take(16), key = { it.slug.ifBlank { it.zhName } }) { w ->
                                        val isCur = w.slug == curWeapon.slug && w.zhName == curWeapon.zhName
                                        FilterChip(
                                            selected = isCur,
                                            onClick = {
                                                onWeaponChange(w)
                                                weaponQuery = ""
                                            },
                                            modifier = Modifier.heightIn(min = 34.dp),
                                            colors = FilterChipDefaults.filterChipColors(
                                                selectedContainerColor = OrokinGold,
                                                selectedLabelColor = OnAccentText,
                                                containerColor = SurfaceElevated,
                                                labelColor = TextPrimary
                                            ),
                                            border = FilterChipDefaults.filterChipBorder(
                                                enabled = true,
                                                selected = isCur,
                                                borderColor = BorderInk,
                                                selectedBorderColor = BorderInk
                                            ),
                                            label = { Text(pickLang(w.zhName, w.enName), maxLines = 1, softWrap = false) }
                                        )
                                    }
                                }
                                if (filteredWeapons.isEmpty()) {
                                    Text(tr("无匹配的可用配装武器（已过滤无白值条目）", "No matching weapons with base stats"), style = MaterialTheme.typography.labelSmall, color = AmberWarn)
                                }
                            }
                        }
                    }
                }
            }

            item {
                Card(
                    colors = CardDefaults.cardColors(containerColor = SurfaceCard),
                    border = BorderStroke(1.dp, BorderInk)
                ) {
                    Column(Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = cardPadV)) {
                        Text(tr("$curWeaponName · 避稀释 7 卡 + 赋能推荐", "$curWeaponName · 7-Mod + Arcane Build"), fontWeight = FontWeight.Bold, color = OrokinGold)
                        Text(tr("预估 DPS 倍率：${"%.2f".format(rec.estimatedDpsMultiplier)}x", "Est. DPS Multiplier: ${"%.2f".format(rec.estimatedDpsMultiplier)}x"), color = EmeraldOk, fontWeight = FontWeight.SemiBold)
                        if (priorityAugments.isNotEmpty()) {
                            Spacer(Modifier.height(4.dp))
                            Text(
                                "${tr("优先专属集团卡", "Priority Augments")}: ${priorityAugments.joinToString(" / ")}",
                                style = MaterialTheme.typography.bodySmall,
                                color = PurpleRiven,
                                fontWeight = FontWeight.SemiBold
                            )
                        }
                        if (supportsValence) {
                            Spacer(Modifier.height(6.dp))
                            Text(
                                tr(
                                    "效价加成（赤毒/信条/终幕）：${valencePct.roundToInt()}%（范围 25% ~ 60%）",
                                    "Valence Bonus (Kuva/Tenet/Coda): ${valencePct.roundToInt()}% (25% ~ 60%)"
                                ),
                                style = MaterialTheme.typography.bodySmall,
                                color = PurpleRiven,
                                fontWeight = FontWeight.SemiBold
                            )
                            Slider(
                                value = valencePct.coerceIn(25f, 60f),
                                onValueChange = { valencePct = it },
                                valueRange = 25f..60f
                            )
                        }
                    }
                }
            }

            if (incarnonTiers.isNotEmpty()) {
                item {
                    Card(
                        colors = CardDefaults.cardColors(containerColor = SurfaceCard),
                        border = BorderStroke(1.dp, BorderInk)
                    ) {
                        Column(Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = cardPadV), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Row(
                                modifier = Modifier.fillMaxWidth().clickable { incarnonExpanded = !incarnonExpanded },
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Text(
                                    "${tr("灵化进化树", "Incarnon Evolutions")} (${incarnonTiers.size} ${tr("阶", "tiers")})",
                                    style = MaterialTheme.typography.labelLarge,
                                    color = PurpleRiven,
                                    fontWeight = FontWeight.Bold,
                                    modifier = Modifier.weight(1f)
                                )
                                Text(
                                    if (incarnonExpanded) tr("[▼ 收起]", "[▼ Hide]") else tr("[▶ 展开]", "[▶ Open]"),
                                    style = MaterialTheme.typography.labelSmall,
                                    color = VoidCyan,
                                    fontWeight = FontWeight.Bold,
                                    maxLines = 1,
                                    softWrap = false
                                )
                            }
                            if (incarnonExpanded) {
                                HorizontalDivider(color = BorderInk.copy(alpha = 0.35f), thickness = 1.dp)
                                incarnonTiers.forEach { tier ->
                                    Text(
                                        tier.titleZh.ifBlank { "Tier ${tier.tier}" },
                                        style = MaterialTheme.typography.labelMedium,
                                        color = OrokinGold,
                                        fontWeight = FontWeight.Bold
                                    )
                                    tier.options.forEach { opt ->
                                        Text("• $opt", style = MaterialTheme.typography.bodySmall, color = TextPrimary)
                                    }
                                }
                            }
                        }
                    }
                }
            }

            rec.selectedArcane?.let { arc ->
                item {
                    Card(
                        colors = CardDefaults.cardColors(containerColor = SurfaceElevated),
                        border = BorderStroke(1.dp, BorderInk)
                    ) {
                        Column(Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = cardPadV)) {
                            Text(tr("推荐武器赋能", "Recommended Arcane"), style = MaterialTheme.typography.labelMedium, color = VoidCyan)
                            Text(
                                if (isEnglish()) "${arc.nameEn} (${arc.nameZh})" else "${arc.nameZh} (${arc.nameEn})",
                                fontWeight = FontWeight.Bold,
                                color = OrokinGold
                            )
                        }
                    }
                }
            }

            item { Text(tr("推荐 7 张 Mod（第 8 槽为当前紫卡）", "Recommended 7 Mods (Slot 8 = Riven)"), color = VoidCyan, fontWeight = FontWeight.Bold) }
            items(rec.selectedMods, key = { it.id }) { mod ->
                Card(
                    colors = CardDefaults.cardColors(containerColor = SurfaceCard),
                    border = BorderStroke(1.dp, BorderInk)
                ) {
                    Row(
                        Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = cardPadV),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(Modifier.weight(1f)) {
                            val modPrimary = pickLang(mod.nameZh, mod.nameEn)
                            val modSecondary = if (isEnglish()) mod.nameZh else mod.nameEn
                            Text(modPrimary, fontWeight = FontWeight.SemiBold, color = TextPrimary)
                            if (modSecondary.isNotBlank() && modSecondary != modPrimary) {
                                Text(modSecondary, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                            }
                        }
                        if (mod.exclusiveGroup.isNotEmpty()) {
                            Text(mod.exclusiveGroup, style = MaterialTheme.typography.labelSmall, color = OrokinGold, maxLines = 1, softWrap = false)
                        }
                    }
                }
            }

            if (isCompactHeight) {
                item {
                    Button(
                        onClick = {
                            context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(rec.wfsimShareUrl)))
                        },
                        modifier = Modifier.fillMaxWidth().heightIn(min = 38.dp),
                        colors = ButtonDefaults.buttonColors(containerColor = OrokinGold, contentColor = OnAccentText),
                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 8.dp)
                    ) {
                        Icon(Icons.AutoMirrored.Filled.OpenInNew, contentDescription = null)
                        Spacer(Modifier.width(6.dp))
                        Text(tr("一键导入 WFSim (wfsim.app)", "Open in WFSim (wfsim.app)"), style = MaterialTheme.typography.labelLarge, maxLines = 1, softWrap = false)
                    }
                }
            }
        }

        if (!isCompactHeight) {
            if (weaponQuery.isNotBlank()) {
                LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.padding(top = 4.dp)) {
                    items(filteredWeapons.take(16), key = { it.slug.ifBlank { it.zhName } }) { w ->
                        val isCur = w.slug == curWeapon.slug && w.zhName == curWeapon.zhName
                        FilterChip(
                            selected = isCur,
                            onClick = {
                                onWeaponChange(w)
                                weaponQuery = ""
                            },
                            modifier = Modifier.heightIn(min = 32.dp),
                            colors = FilterChipDefaults.filterChipColors(
                                selectedContainerColor = OrokinGold,
                                selectedLabelColor = OnAccentText,
                                containerColor = SurfaceElevated,
                                labelColor = TextPrimary
                            ),
                            border = FilterChipDefaults.filterChipBorder(
                                enabled = true,
                                selected = isCur,
                                borderColor = BorderInk,
                                selectedBorderColor = BorderInk
                            ),
                            label = { Text(pickLang(w.zhName, w.enName), maxLines = 1, softWrap = false) }
                        )
                    }
                }
            }
            OutlinedTextField(
                value = weaponQuery,
                onValueChange = { weaponQuery = it },
                placeholder = { Text(tr("搜索武器（当前：$curWeaponName · $curCatDisplay）", "Search weapon ($curWeaponName · $curCatDisplay)")) },
                singleLine = true,
                modifier = Modifier.fillMaxWidth().padding(top = 4.dp)
            )
            Row(
                modifier = Modifier.fillMaxWidth().padding(top = 4.dp),
                horizontalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                OutlinedButton(
                    onClick = { weaponFilterExpanded = !weaponFilterExpanded },
                    modifier = Modifier.heightIn(min = 36.dp),
                    border = BorderStroke(1.dp, BorderInk),
                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 6.dp)
                ) {
                    Text(
                        if (weaponFilterExpanded) tr("收起分类", "Hide Cat") else tr("分类筛选", "Category"),
                        style = MaterialTheme.typography.labelMedium,
                        color = TextPrimary,
                        maxLines = 1,
                        softWrap = false
                    )
                }
                Button(
                    onClick = {
                        context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(rec.wfsimShareUrl)))
                    },
                    modifier = Modifier.weight(1f).heightIn(min = 36.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = OrokinGold, contentColor = OnAccentText),
                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 6.dp)
                ) {
                    Icon(Icons.AutoMirrored.Filled.OpenInNew, contentDescription = null)
                    Spacer(Modifier.width(6.dp))
                    Text(tr("一键导入 WFSim", "Open in WFSim"), style = MaterialTheme.typography.labelLarge, maxLines = 1, softWrap = false)
                }
            }
        }
    }
}

private fun weaponCategoryDisplay(catZh: String): String = when (catZh) {
    "全部" -> tr("全部", "All")
    "步枪" -> tr("步枪", "Rifle")
    "霰弹枪" -> tr("霰弹枪", "Shotgun")
    "手枪" -> tr("手枪", "Pistol")
    "近战" -> tr("近战", "Melee")
    "组合枪" -> tr("组合枪", "Kitgun")
    "空战枪械" -> tr("空战枪械", "Archgun")
    else -> tr(catZh, "Other")
}
