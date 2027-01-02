package com.yjgame.rivenlens.ui.screens

import android.content.res.Configuration
import android.graphics.BitmapFactory
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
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
import androidx.compose.material3.*
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.yjgame.rivenlens.core.CycleStatus
import com.yjgame.rivenlens.core.ValenceShopRotation
import com.yjgame.rivenlens.core.VoidTraderItem
import com.yjgame.rivenlens.core.WeeklyVendorItem
import com.yjgame.rivenlens.core.WorldStateClient
import com.yjgame.rivenlens.core.WorldStateSnapshot
import com.yjgame.rivenlens.data.AssetDataStore
import com.yjgame.rivenlens.data.PrefsStore
import com.yjgame.rivenlens.data.WishlistItem
import com.yjgame.rivenlens.data.WishlistStore
import com.yjgame.rivenlens.ui.i18n.isEnglish
import com.yjgame.rivenlens.ui.i18n.pickLang
import com.yjgame.rivenlens.ui.i18n.tr
import com.yjgame.rivenlens.ui.theme.*
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.time.Instant
import kotlin.math.abs

private val iconCache = mutableMapOf<String, ImageBitmap?>()

private val LocalCompactLayout = staticCompositionLocalOf { false }

private val CANONICAL_FISSURE_MISSIONS = listOf(
    "捕获", "歼灭", "救援", "破坏", "生存", "防御", "移动防御",
    "拦截", "挖掘", "中断", "间谍", "元素转换", "虚空洪流", "虚空覆涌"
)

@Composable
private fun WorldStateAssetIcon(assetName: String?, size: Dp = 28.dp, tint: Color? = null) {
    if (assetName.isNullOrBlank()) return
    val context = LocalContext.current
    val img = remember(assetName) {
        iconCache.getOrPut(assetName) {
            runCatching {
                context.assets.open("icons/worldstate/$assetName").use { stream ->
                    BitmapFactory.decodeStream(stream)?.asImageBitmap()
                }
            }.getOrNull()
        }
    }
    if (img != null) {
        Image(
            bitmap = img,
            contentDescription = null,
            colorFilter = tint?.let { ColorFilter.tint(it) },
            modifier = Modifier.size(size)
        )
    }
}

@Composable
private fun FactionBadgeIcon(factionKey: String, size: Dp = 18.dp) {
    val tint = when (factionKey) {
        "grineer" -> CrimsonAlert
        "corpus" -> VoidCyan
        "infested" -> EmeraldOk
        "orokin" -> if (IsLightTheme) AmberWarn else Color(0xFFFACC15)
        "murmur" -> TextSecondary
        "sentient" -> PurpleRiven
        "crossfire" -> AmberWarn
        else -> TextSecondary
    }
    if (factionKey == "crossfire") {
        // Crossed twin swords vector matching PC FactionIconWidget._draw_crossed_swords
        val guardColor = if (IsLightTheme) BorderInk else Color(0xFFFDE68A)
        val centerDot = if (IsLightTheme) OrokinGold else Color(0xFFFEF08A)
        Canvas(modifier = Modifier.size(size)) {
            val w = this.size.width
            val h = this.size.height
            val pad = w * 0.16f
            val bladeW = (w * 0.11f).coerceAtLeast(1.8f)
            val guardW = (w * 0.09f).coerceAtLeast(1.5f)
            drawLine(tint, Offset(pad, h - pad), Offset(w - pad, pad), strokeWidth = bladeW, cap = StrokeCap.Round)
            drawLine(tint, Offset(w - pad, h - pad), Offset(pad, pad), strokeWidth = bladeW, cap = StrokeCap.Round)
            val off = w * 0.11f
            drawLine(guardColor, Offset(w * 0.28f - off, h * 0.72f - off), Offset(w * 0.28f + off, h * 0.72f + off), strokeWidth = guardW, cap = StrokeCap.Round)
            drawLine(guardColor, Offset(w * 0.72f - off, h * 0.72f + off), Offset(w * 0.72f + off, h * 0.72f - off), strokeWidth = guardW, cap = StrokeCap.Round)
            drawCircle(centerDot, radius = w * 0.08f, center = Offset(w * 0.5f, h * 0.5f))
        }
    } else {
        WorldStateAssetIcon(assetName = "$factionKey.png", size = size, tint = tint)
    }
}

@Composable
private fun CompactBadge(
    text: String,
    bgColor: Color,
    fgColor: Color = Color.White
) {
    Surface(
        color = bgColor,
        shape = RoundedCornerShape(5.dp)
    ) {
        Text(
            text = text,
            color = fgColor,
            style = MaterialTheme.typography.labelSmall,
            fontWeight = FontWeight.Bold,
            maxLines = 1,
            softWrap = false,
            modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
        )
    }
}

/**
 * Reusable collapsible section card aligned with PC `worldstate_tab.py`:
 * - Clickable header with `▼ / ▶` arrow and `[收起] / [展开]` indicator
 * - Supports dimmed completed state, summary subtitle, and custom trailing controls (e.g. `✓ 完成` / `[重置]`)
 * - Uses a 2-row header when trailing controls are present so narrow screens (360dp-393dp) never crush titles
 */
@Composable
private fun CollapsibleSection(
    title: String,
    collapsed: Boolean,
    onToggle: () -> Unit,
    modifier: Modifier = Modifier,
    titleColor: Color = OrokinGold,
    leadingIcon: String? = null,
    summaryText: String? = null,
    dimmed: Boolean = false,
    border: BorderStroke? = null,
    trailingHeaderContent: (@Composable RowScope.() -> Unit)? = null,
    content: @Composable ColumnScope.() -> Unit
) {
    val compact = LocalCompactLayout.current
    val isCompactCompleted = dimmed && collapsed
    Card(
        modifier = modifier.fillMaxWidth(),
        shape = if (isCompactCompleted) RoundedCornerShape(8.dp) else CardDefaults.shape,
        colors = CardDefaults.cardColors(
            containerColor = if (dimmed) ObsidianBg else SurfaceCard
        ),
        border = border ?: BorderStroke(1.dp, if (dimmed) BorderInk.copy(alpha = 0.35f) else BorderInk)
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            if (isCompactCompleted) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clickable { onToggle() }
                        .padding(horizontal = 10.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(5.dp)
                ) {
                    Text(
                        text = "▶",
                        color = TextSecondary,
                        style = MaterialTheme.typography.labelSmall,
                        fontWeight = FontWeight.Bold
                    )
                    if (!leadingIcon.isNullOrBlank()) {
                        WorldStateAssetIcon(leadingIcon, 15.dp)
                    }
                    Text(
                        text = title,
                        color = TextSecondary,
                        fontWeight = FontWeight.Medium,
                        style = MaterialTheme.typography.bodySmall,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        textDecoration = TextDecoration.LineThrough,
                        modifier = Modifier.weight(1f)
                    )
                    if (trailingHeaderContent != null) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(4.dp),
                            content = trailingHeaderContent
                        )
                    }
                }
            } else {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clickable { onToggle() }
                        .padding(horizontal = 10.dp, vertical = if (compact) 6.dp else 8.dp),
                    verticalArrangement = Arrangement.spacedBy(4.dp)
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        Text(
                            text = if (collapsed) "▶" else "▼",
                            color = if (dimmed) TextSecondary else titleColor,
                            style = MaterialTheme.typography.labelLarge,
                            fontWeight = FontWeight.Bold
                        )
                        if (!leadingIcon.isNullOrBlank()) {
                            WorldStateAssetIcon(leadingIcon, 18.dp)
                        }
                        Text(
                            text = title,
                            color = if (dimmed) TextSecondary else titleColor,
                            fontWeight = FontWeight.Bold,
                            style = MaterialTheme.typography.titleSmall,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis,
                            textDecoration = if (dimmed) TextDecoration.LineThrough else TextDecoration.None,
                            modifier = Modifier.weight(1f)
                        )
                        Text(
                            text = if (collapsed) tr("[展开]", "[Show]") else tr("[收起]", "[Hide]"),
                            color = TextSecondary,
                            style = MaterialTheme.typography.labelSmall,
                            maxLines = 1,
                            softWrap = false
                        )
                    }
                    if (trailingHeaderContent != null) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            if (!summaryText.isNullOrBlank()) {
                                Text(
                                    text = summaryText,
                                    color = TextSecondary,
                                    style = MaterialTheme.typography.labelSmall,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                    modifier = Modifier.weight(1f)
                                )
                            } else {
                                Spacer(Modifier.weight(1f))
                            }
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                                content = trailingHeaderContent
                            )
                        }
                    } else if (!summaryText.isNullOrBlank()) {
                        Text(
                            text = summaryText,
                            color = TextSecondary,
                            style = MaterialTheme.typography.labelSmall,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis
                        )
                    }
                }
            }
            if (!collapsed) {
                HorizontalDivider(color = BorderInk.copy(alpha = 0.25f), thickness = 1.dp)
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 10.dp, vertical = if (compact) 8.dp else 10.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                    content = content
                )
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class, ExperimentalMaterial3Api::class)
@Composable
fun WorldStateScreen(assetStore: AssetDataStore, prefsStore: PrefsStore) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val wishlistStore = remember(context) { WishlistStore.getInstance(context) }
    val wishlistItems by wishlistStore.items.collectAsState()
    val wishlistIds = remember(wishlistItems) { wishlistItems.map { it.id }.toSet() }

    var snapshot by remember { mutableStateOf<WorldStateSnapshot?>(null) }
    var loading by remember { mutableStateOf(true) }
    var nowEpoch by remember { mutableLongStateOf(Instant.now().epochSecond) }
    val subPagerState = rememberPagerState(initialPage = 0, pageCount = { 4 })
    val selectedSubTab = subPagerState.currentPage

    // Fissure filter states
    var fissureMode by remember { mutableIntStateOf(0) } // 0=全部 1=普通 2=钢铁 3=风暴
    var selectedMissions by remember { mutableStateOf<Set<String>>(emptySet()) }
    var fissureQuery by remember { mutableStateOf("") }

    // Baro Ki'Teer owned & filter states
    var baroOwnedKeys by remember { mutableStateOf(prefsStore.baroOwnedKeys) }
    var hideBaroOwned by remember { mutableStateOf(false) }
    var baroCategoryFilter by remember { mutableStateOf("all") }

    // All collapsible sections default to collapsed (expanded = false)
    var expandedSections by remember { mutableStateOf<Set<String>>(emptySet()) }
    var completedTasks by remember { mutableStateOf(prefsStore.getCompletedTasks()) }
    var claimedKeys by remember { mutableStateOf(prefsStore.getClaimedWeeklyVendors()) }
    var showClaimedVendors by remember { mutableStateOf(false) }

    fun toggleSection(key: String) {
        expandedSections = if (key in expandedSections) expandedSections - key else expandedSections + key
    }

    fun setSectionCollapsed(key: String, collapse: Boolean) {
        expandedSections = if (collapse) expandedSections - key else expandedSections + key
    }

    fun toggleTaskCompletion(taskKey: String, sectionKey: String, expiryEpochSec: Long) {
        val wasDone = taskKey in completedTasks
        completedTasks = prefsStore.toggleCompletedTask(taskKey, expiryEpochSec, nowEpoch)
        // Auto-collapse when marked done; expand when restored
        setSectionCollapsed(sectionKey, !wasDone)
    }

    fun refresh() {
        scope.launch {
            loading = true
            snapshot = WorldStateClient.fetchWorldState(store = assetStore)
            completedTasks = prefsStore.getCompletedTasks(Instant.now().epochSecond)
            claimedKeys = prefsStore.getClaimedWeeklyVendors(Instant.now().epochSecond)
            baroOwnedKeys = prefsStore.baroOwnedKeys
            loading = false
        }
    }

    LaunchedEffect(Unit) { refresh() }
    LaunchedEffect(Unit) {
        while (true) {
            delay(1000L)
            nowEpoch = Instant.now().epochSecond
        }
    }

    val isCompactHeight = LocalConfiguration.current.let {
        it.orientation == Configuration.ORIENTATION_LANDSCAPE || it.screenHeightDp < 500
    }
    val listSpacing = if (isCompactHeight) 6.dp else 10.dp
    val dragThresholdPx = with(LocalDensity.current) { 48.dp.toPx() }
    val subTabSwipeModifier = Modifier.pointerInput(subPagerState, dragThresholdPx) {
        var totalDrag = 0f
        detectHorizontalDragGestures(
            onDragStart = { totalDrag = 0f },
            onDragCancel = { totalDrag = 0f },
            onHorizontalDrag = { _, dragAmount -> totalDrag += dragAmount },
            onDragEnd = {
                if (abs(totalDrag) > dragThresholdPx) {
                    val cur = subPagerState.currentPage
                    val target = if (totalDrag < 0f) (cur + 1).coerceAtMost(3) else (cur - 1).coerceAtLeast(0)
                    if (target != cur) {
                        scope.launch { subPagerState.animateScrollToPage(target) }
                    }
                }
                totalDrag = 0f
            }
        )
    }

    CompositionLocalProvider(LocalCompactLayout provides isCompactHeight) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .then(if (isCompactHeight) Modifier else Modifier.padding(start = 10.dp, end = 10.dp, top = 4.dp, bottom = 4.dp))
    ) {
        if (isCompactHeight) {
            // Landscape / short-height: single compact top toolbar (title + swipeable sub-tabs), NO bottom dock
            Surface(
                color = SurfaceCard,
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(min = 44.dp)
            ) {
                Column(modifier = Modifier.fillMaxWidth()) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 10.dp, vertical = 6.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Text(
                            text = tr("世界", "World"),
                            style = MaterialTheme.typography.titleSmall,
                            color = OrokinGold,
                            fontWeight = FontWeight.Bold,
                            maxLines = 1,
                            softWrap = false
                        )
                        Row(
                            modifier = Modifier
                                .weight(1f)
                                .then(subTabSwipeModifier),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp)
                        ) {
                            val compactTabs = listOf(
                                tr("总览", "Overview"),
                                tr("裂缝", "Fissures"),
                                tr("周常", "Weekly"),
                                tr("兑换", "Vendors")
                            )
                            compactTabs.forEachIndexed { idx, title ->
                                val selected = selectedSubTab == idx
                                Surface(
                                    color = if (selected) OrokinGold else ObsidianBg,
                                    shape = RoundedCornerShape(7.dp),
                                    border = BorderStroke(
                                        width = 1.dp,
                                        color = if (selected) BorderInk else BorderInk.copy(alpha = 0.4f)
                                    ),
                                    modifier = Modifier
                                        .heightIn(min = 30.dp)
                                        .clickable { scope.launch { subPagerState.animateScrollToPage(idx) } }
                                ) {
                                    Box(
                                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
                                        contentAlignment = Alignment.Center
                                    ) {
                                        Text(
                                            text = title,
                                            color = if (selected) OnAccentText else TextPrimary,
                                            style = MaterialTheme.typography.labelMedium,
                                            fontWeight = if (selected) FontWeight.Bold else FontWeight.Medium,
                                            maxLines = 1,
                                            softWrap = false
                                        )
                                    }
                                }
                            }
                            if (selectedSubTab == 1 && (fissureMode != 0 || selectedMissions.isNotEmpty() || fissureQuery.isNotBlank())) {
                                OutlinedButton(
                                    onClick = {
                                        fissureMode = 0
                                        selectedMissions = emptySet()
                                        fissureQuery = ""
                                    },
                                    contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp),
                                    border = BorderStroke(1.dp, CrimsonAlert),
                                    modifier = Modifier.heightIn(min = 30.dp)
                                ) {
                                    Text(
                                        tr("重置", "Reset"),
                                        style = MaterialTheme.typography.labelSmall,
                                        color = CrimsonAlert,
                                        fontWeight = FontWeight.Bold,
                                        maxLines = 1,
                                        softWrap = false
                                    )
                                }
                            }
                        }
                    }
                    HorizontalDivider(color = BorderInk, thickness = 1.dp)
                }
            }
        } else {
            // Portrait: Slim 1-line status strip only (no oversized page title, maximizing list height)
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(bottom = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Text(
                    text = snapshot?.sourceName ?: tr("加载中...", "Loading..."),
                    style = MaterialTheme.typography.labelSmall,
                    color = TextSecondary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f)
                )
                if (loading) {
                    Text(
                        text = tr("同步中...", "Syncing..."),
                        style = MaterialTheme.typography.labelSmall,
                        color = VoidCyan,
                        maxLines = 1,
                        softWrap = false
                    )
                }
            }
        }

        // Middle Scrollable Content with native Pull-to-Refresh + Sub-Tab HorizontalPager
        PullToRefreshBox(
            isRefreshing = loading && snapshot != null,
            onRefresh = { refresh() },
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
                .then(if (isCompactHeight) Modifier.padding(horizontal = 10.dp, vertical = 6.dp) else Modifier)
        ) {
            if (loading && snapshot == null) {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(color = OrokinGold)
                }
            } else {
                val data = snapshot
                if (data != null) {
                    HorizontalPager(
                        state = subPagerState,
                        beyondViewportPageCount = 1,
                        userScrollEnabled = false,
                        modifier = Modifier.fillMaxSize()
                    ) { page ->
                    when (page) {
            // ======================== 0. 总览周期 (含 >=600dp 平板双列网格) ========================
            0 -> BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
                val isWide = maxWidth >= 600.dp
                LazyColumn(
                    modifier = Modifier.fillMaxSize(),
                    verticalArrangement = Arrangement.spacedBy(listSpacing)
                ) {
                    item(key = "sec_cycles") {
                        CollapsibleSection(
                            title = tr("时间周期 (${data.cycles.size})", "World Cycles (${data.cycles.size})"),
                            collapsed = "sec_cycles" !in expandedSections,
                            onToggle = { toggleSection("sec_cycles") }
                        ) {
                            if (isWide) {
                                data.cycles.chunked(2).forEach { pair ->
                                    Row(
                                        modifier = Modifier.fillMaxWidth(),
                                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                                    ) {
                                        CycleItemCard(pair[0], nowEpoch, Modifier.weight(1f))
                                        if (pair.size > 1) {
                                            CycleItemCard(pair[1], nowEpoch, Modifier.weight(1f))
                                        } else {
                                            Spacer(Modifier.weight(1f))
                                        }
                                    }
                                }
                            } else {
                                data.cycles.forEach { cy ->
                                    CycleItemCard(cy, nowEpoch, Modifier.fillMaxWidth())
                                }
                            }
                        }
                    }

                    data.voidTrader?.let { vt ->
                        item(key = "sec_void_trader") {
                            val summary = if (vt.active) {
                                "${tr("已抵达", "Active")} · ${vt.location} (${vt.inventoryCount}${tr("件", " items")})"
                            } else {
                                "${tr("下次到访", "Next visit")}：${vt.location}"
                            }
                            CollapsibleSection(
                                title = tr("虚空商人 (Baro Ki'Teer)", "Void Trader (Baro Ki'Teer)"),
                                collapsed = "sec_void_trader" !in expandedSections,
                                onToggle = { toggleSection("sec_void_trader") },
                                summaryText = if ("sec_void_trader" !in expandedSections) summary else null
                            ) {
                                if (vt.active) {
                                    Text(
                                        "${tr("已抵达", "Active")}：${vt.location}（${tr("商品", "Items")} ${vt.inventoryCount}）",
                                        color = EmeraldOk,
                                        fontWeight = FontWeight.SemiBold
                                    )
                                    Text(
                                        "${tr("离开倒计时", "Leaves in")}：${WorldStateClient.formatCountdown(vt.endEpochSec - nowEpoch)}",
                                        color = VoidCyan,
                                        style = MaterialTheme.typography.bodySmall,
                                        fontWeight = FontWeight.SemiBold
                                    )
                                    if (vt.inventory.isNotEmpty()) {
                                        val ownedInStock = vt.inventory.count { item ->
                                            val k = item.uniqueName.ifBlank { item.itemEn.ifBlank { item.itemZh } }
                                            k in baroOwnedKeys
                                        }
                                        // Filter bar: Hide Owned + Category chips
                                        Row(
                                            modifier = Modifier
                                                .fillMaxWidth()
                                                .horizontalScroll(rememberScrollState()),
                                            verticalAlignment = Alignment.CenterVertically,
                                            horizontalArrangement = Arrangement.spacedBy(6.dp)
                                        ) {
                                            FilterChip(
                                                selected = hideBaroOwned,
                                                onClick = { hideBaroOwned = !hideBaroOwned },
                                                label = {
                                                    Text(
                                                        "${tr("隐藏已拥有", "Hide Owned")} ($ownedInStock)",
                                                        style = MaterialTheme.typography.labelSmall,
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
                                                    selected = hideBaroOwned,
                                                    borderColor = BorderInk.copy(alpha = 0.5f),
                                                    selectedBorderColor = BorderInk
                                                ),
                                                modifier = Modifier.heightIn(min = 30.dp)
                                            )
                                            val catOptions = listOf(
                                                "all" to tr("全部", "All"),
                                                "mod" to "Mod",
                                                "weapon" to tr("武器", "Weapon"),
                                                "cosmetic" to tr("外观", "Cosmetic")
                                            )
                                            catOptions.forEach { (catKey, catLabel) ->
                                                val sel = baroCategoryFilter == catKey
                                                FilterChip(
                                                    selected = sel,
                                                    onClick = { baroCategoryFilter = catKey },
                                                    label = {
                                                        Text(
                                                            catLabel,
                                                            style = MaterialTheme.typography.labelSmall,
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
                                                        selected = sel,
                                                        borderColor = BorderInk.copy(alpha = 0.5f),
                                                        selectedBorderColor = BorderInk
                                                    ),
                                                    modifier = Modifier.heightIn(min = 30.dp)
                                                )
                                            }
                                        }

                                        val shownBaro = remember(vt.inventory, baroOwnedKeys, hideBaroOwned, baroCategoryFilter) {
                                            vt.inventory
                                                .filter { item ->
                                                    val k = item.uniqueName.ifBlank { item.itemEn.ifBlank { item.itemZh } }
                                                    val ownedOk = !hideBaroOwned || k !in baroOwnedKeys
                                                    val catOk = baroCategoryFilter == "all" || item.category.equals(baroCategoryFilter, ignoreCase = true)
                                                    ownedOk && catOk
                                                }
                                                .sortedBy { item ->
                                                    when (item.rating) {
                                                        "必买" -> 0
                                                        "推荐" -> 1
                                                        else -> 2
                                                    }
                                                }
                                        }

                                        if (shownBaro.isEmpty()) {
                                            Text(
                                                tr("当前筛选条件下暂无未拥有商品。", "No matching unowned items."),
                                                style = MaterialTheme.typography.bodySmall,
                                                color = TextSecondary
                                            )
                                        } else {
                                            shownBaro.forEach { item ->
                                                val ownedKey = item.uniqueName.ifBlank { item.itemEn.ifBlank { item.itemZh } }
                                                val isOwned = ownedKey in baroOwnedKeys
                                                val wishId = "baro_${ownedKey.lowercase()}"
                                                val isWished = wishId in wishlistIds
                                                val displayName = pickLang(item.itemZh, item.itemEn)
                                                Surface(
                                                    color = if (isOwned) ObsidianBg else SurfaceElevated,
                                                    shape = RoundedCornerShape(8.dp),
                                                    border = BorderStroke(
                                                        width = if (item.rating == "必买" && !isOwned) 1.5.dp else 1.dp,
                                                        color = if (item.rating == "必买" && !isOwned) OrokinGold else BorderInk.copy(alpha = 0.35f)
                                                    ),
                                                    modifier = Modifier.fillMaxWidth()
                                                ) {
                                                    Column(
                                                        modifier = Modifier
                                                            .fillMaxWidth()
                                                            .padding(horizontal = 8.dp, vertical = if (isCompactHeight) 6.dp else 8.dp),
                                                        verticalArrangement = Arrangement.spacedBy(4.dp)
                                                    ) {
                                                        // Row 1: Item Name + Wishlist Heart + Owned Toggle
                                                        Row(
                                                            modifier = Modifier.fillMaxWidth(),
                                                            verticalAlignment = Alignment.CenterVertically,
                                                            horizontalArrangement = Arrangement.spacedBy(6.dp)
                                                        ) {
                                                            Text(
                                                                text = displayName,
                                                                color = if (isOwned) TextSecondary else TextPrimary,
                                                                fontWeight = FontWeight.SemiBold,
                                                                style = MaterialTheme.typography.bodyMedium,
                                                                textDecoration = if (isOwned) TextDecoration.LineThrough else TextDecoration.None,
                                                                modifier = Modifier.weight(1f)
                                                            )
                                                            TextButton(
                                                                onClick = {
                                                                    wishlistStore.toggle(
                                                                        WishlistItem(
                                                                            id = wishId,
                                                                            nameZh = item.itemZh.ifBlank { item.itemEn },
                                                                            nameEn = item.itemEn.ifBlank { item.itemZh },
                                                                            category = item.category.ifBlank { "baro" },
                                                                            note = "${item.ducats} ${tr("杜卡德", "Ducats")} / ${"%,d".format(item.credits)} ${tr("星币", "Cr")}"
                                                                        )
                                                                    )
                                                                },
                                                                contentPadding = PaddingValues(horizontal = 6.dp, vertical = 2.dp),
                                                                modifier = Modifier.heightIn(min = 30.dp)
                                                            ) {
                                                                Text(
                                                                    text = if (isWished) "♥" else "♡",
                                                                    color = if (isWished) CrimsonAlert else TextSecondary,
                                                                    style = MaterialTheme.typography.titleSmall,
                                                                    maxLines = 1,
                                                                    softWrap = false
                                                                )
                                                            }
                                                            OutlinedButton(
                                                                onClick = { baroOwnedKeys = prefsStore.toggleBaroOwned(ownedKey) },
                                                                contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp),
                                                                border = BorderStroke(
                                                                    1.dp,
                                                                    if (isOwned) EmeraldOk else BorderInk.copy(alpha = 0.5f)
                                                                ),
                                                                modifier = Modifier.heightIn(min = 30.dp)
                                                            ) {
                                                                Text(
                                                                    text = if (isOwned) tr("✓ 已拥有", "✓ Owned") else tr("标记拥有", "Owned"),
                                                                    style = MaterialTheme.typography.labelSmall,
                                                                    color = if (isOwned) EmeraldOk else TextPrimary,
                                                                    fontWeight = if (isOwned) FontWeight.Bold else FontWeight.Medium,
                                                                    maxLines = 1,
                                                                    softWrap = false
                                                                )
                                                            }
                                                        }

                                                        // Row 2: Rating badge + Category badge + Ducats/Credits
                                                        FlowRow(
                                                            modifier = Modifier.fillMaxWidth(),
                                                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                                                            verticalArrangement = Arrangement.spacedBy(4.dp)
                                                        ) {
                                                            if (item.rating == "必买") {
                                                                CompactBadge(tr("必买", "Must Buy"), OrokinGold, OnAccentText)
                                                            } else if (item.rating == "推荐") {
                                                                CompactBadge(tr("推荐", "Pick"), VoidCyan, OnAccentText)
                                                            }
                                                            if (item.category.isNotBlank()) {
                                                                val catZh = when (item.category.lowercase()) {
                                                                    "mod" -> "Mod"
                                                                    "weapon" -> tr("武器", "Weapon")
                                                                    "cosmetic" -> tr("外观", "Cosmetic")
                                                                    else -> item.category
                                                                }
                                                                CompactBadge(catZh, SurfaceCard, TextSecondary)
                                                            }
                                                            Text(
                                                                text = "${item.ducats} ${tr("杜卡德", "Ducats")} · ${"%,d".format(item.credits)} ${tr("星币", "Cr")}",
                                                                color = TextSecondary,
                                                                style = MaterialTheme.typography.labelSmall,
                                                                modifier = Modifier.align(Alignment.CenterVertically)
                                                            )
                                                        }

                                                        if (item.reasonZh.isNotBlank()) {
                                                            Text(
                                                                text = item.reasonZh,
                                                                color = TextSecondary,
                                                                style = MaterialTheme.typography.labelSmall
                                                            )
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                } else {
                                    Text("${tr("下次到访", "Next visit")}：${vt.location}", color = TextPrimary)
                                    Text(
                                        "${tr("抵达倒计时", "Arrives in")}：${WorldStateClient.formatCountdown(vt.startEpochSec - nowEpoch)}",
                                        color = VoidCyan,
                                        fontWeight = FontWeight.SemiBold
                                    )
                                }
                            }
                        }
                    }
                }
            }

            // ======================== 1. 虚空裂缝 (筛选栏默认折叠 + 摘要 + 重置) ========================
            1 -> {
                val modeLabels = listOf(
                    tr("全部", "All"),
                    tr("普通", "Normal"),
                    tr("钢铁", "Steel Path"),
                    tr("风暴", "Void Storm")
                )
                val availableMissions = remember(data.fissures, selectedMissions) {
                    (CANONICAL_FISSURE_MISSIONS + data.fissures.map { it.missionType } + selectedMissions)
                        .filter { it.isNotBlank() }
                        .distinct()
                }
                val hasActiveFilters = fissureMode != 0 || selectedMissions.isNotEmpty() || fissureQuery.isNotBlank()
                val filterSummary = remember(fissureMode, selectedMissions, fissureQuery, isEnglish()) {
                    buildList {
                        if (fissureMode != 0) add(modeLabels[fissureMode])
                        if (selectedMissions.isNotEmpty()) add(selectedMissions.sorted().map { fissureMissionDisplay(it) }.joinToString(" · "))
                        if (fissureQuery.isNotBlank()) add("“${fissureQuery.trim()}”")
                    }.joinToString(" · ")
                }
                val filtered = data.fissures.filter { f ->
                    val modeOk = when (fissureMode) {
                        1 -> !f.isSteelPath && !f.isStorm
                        2 -> f.isSteelPath
                        3 -> f.isStorm
                        else -> true
                    }
                    val missionOk = selectedMissions.isEmpty() || f.missionType in selectedMissions
                    val q = fissureQuery.trim().lowercase()
                    val qOk = q.isEmpty() || f.node.lowercase().contains(q) ||
                        f.missionType.lowercase().contains(q) || fissureMissionDisplay(f.missionType).lowercase().contains(q) ||
                        f.tier.lowercase().contains(q) ||
                        f.enemy.lowercase().contains(q)
                    modeOk && missionOk && qOk
                }

                LazyColumn(
                    modifier = Modifier.fillMaxSize(),
                    verticalArrangement = Arrangement.spacedBy(if (isCompactHeight) 6.dp else 8.dp)
                ) {
                    item(key = "sec_fissure_filters") {
                        val filtersCollapsed = "sec_fissure_filters" !in expandedSections
                        CollapsibleSection(
                            title = tr("裂缝筛选条件", "Fissure Filters"),
                            collapsed = filtersCollapsed,
                            onToggle = { toggleSection("sec_fissure_filters") },
                            titleColor = VoidCyan,
                            summaryText = if (filtersCollapsed && hasActiveFilters) "${tr("已选", "Active")}: $filterSummary" else null,
                            trailingHeaderContent = if (hasActiveFilters) {
                                {
                                    TextButton(
                                        onClick = {
                                            fissureMode = 0
                                            selectedMissions = emptySet()
                                            fissureQuery = ""
                                        },
                                        contentPadding = PaddingValues(horizontal = 6.dp, vertical = 2.dp),
                                        modifier = Modifier.heightIn(min = 28.dp)
                                    ) {
                                        Text(
                                            tr("[重置]", "[Reset]"),
                                            color = CrimsonAlert,
                                            style = MaterialTheme.typography.labelSmall,
                                            fontWeight = FontWeight.Bold,
                                            maxLines = 1,
                                            softWrap = false
                                        )
                                    }
                                }
                            } else null
                        ) {
                            Text(tr("难度模式", "Difficulty"), style = MaterialTheme.typography.labelSmall, color = TextSecondary)
                            FlowRow(
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                                verticalArrangement = Arrangement.spacedBy(4.dp)
                            ) {
                                modeLabels.forEachIndexed { idx, label ->
                                    FilterChip(
                                        selected = fissureMode == idx,
                                        onClick = { fissureMode = idx },
                                        label = { Text(label) }
                                    )
                                }
                            }

                            Text(
                                tr(
                                    "任务类型多选 (${selectedMissions.size}/${availableMissions.size})",
                                    "Mission Types (${selectedMissions.size}/${availableMissions.size})"
                                ),
                                style = MaterialTheme.typography.labelSmall,
                                color = TextSecondary
                            )
                            FlowRow(
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                                verticalArrangement = Arrangement.spacedBy(4.dp)
                            ) {
                                availableMissions.forEach { mType ->
                                    val isSel = mType in selectedMissions
                                    FilterChip(
                                        selected = isSel,
                                        onClick = {
                                            selectedMissions = if (isSel) selectedMissions - mType else selectedMissions + mType
                                        },
                                        label = { Text(fissureMissionDisplay(mType)) }
                                    )
                                }
                            }

                            OutlinedTextField(
                                value = fissureQuery,
                                onValueChange = { fissureQuery = it },
                                placeholder = { Text(tr("搜索纪元/任务/星球节点...", "Search tier / mission / node...")) },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth()
                            )
                        }
                    }

                    item(key = "sec_fissure_list") {
                        CollapsibleSection(
                            title = tr("实时裂缝列表 (${filtered.size} / ${data.fissures.size})", "Active Fissures (${filtered.size} / ${data.fissures.size})"),
                            collapsed = "sec_fissure_list" !in expandedSections,
                            onToggle = { toggleSection("sec_fissure_list") }
                        ) {
                            if (filtered.isEmpty()) {
                                Text(tr("当前筛选条件下暂无进行中的虚空裂缝。", "No active Void Fissures match the current filters."), color = TextSecondary, style = MaterialTheme.typography.bodySmall)
                            } else {
                                filtered.forEach { f ->
                                    Surface(
                                        color = SurfaceElevated,
                                        shape = RoundedCornerShape(8.dp),
                                        modifier = Modifier.fillMaxWidth()
                                    ) {
                                        Row(
                                            Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = 8.dp),
                                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                                            verticalAlignment = Alignment.CenterVertically
                                        ) {
                                            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                                val tag = when {
                                                    f.isSteelPath -> tr("【钢铁】", "[SP] ")
                                                    f.isStorm -> tr("【风暴】", "[Storm] ")
                                                    else -> ""
                                                }
                                                val factionKey = WorldStateClient.resolveFactionIconKey(f.enemy)
                                                Text("$tag${f.tier} · ${fissureMissionDisplay(f.missionType)}", fontWeight = FontWeight.Bold, color = OrokinGold)
                                                Row(
                                                    verticalAlignment = Alignment.CenterVertically,
                                                    horizontalArrangement = Arrangement.spacedBy(5.dp)
                                                ) {
                                                    if (factionKey != null) {
                                                        FactionBadgeIcon(factionKey = factionKey, size = 17.dp)
                                                        Text(f.node, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                                                    } else {
                                                        Text(
                                                            if (f.enemy.isNotBlank()) "${f.node} · ${f.enemy}" else f.node,
                                                            style = MaterialTheme.typography.bodySmall,
                                                            color = TextSecondary
                                                        )
                                                    }
                                                }
                                            }
                                            Text(
                                                WorldStateClient.formatCountdown(f.expiryEpochSec - nowEpoch),
                                                color = VoidCyan,
                                                fontWeight = FontWeight.SemiBold,
                                                maxLines = 1,
                                                softWrap = false
                                            )
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // ======================== 2. 周常 / 活动 (✓ 完成自动沉底排序 + 默认折叠) ========================
            2 -> {
                val nextWeeklyExp = WorldStateClient.computeNextWeeklyResetEpochSec(nowEpoch)
                val weeklyResetKey = WorldStateClient.currentWeeklyResetKey(nowEpoch)
                val weeklyOrderedKeys = remember(data, completedTasks, weeklyResetKey) {
                    val entries = mutableListOf<Pair<String, Int>>() // 0=未完成周常, 1=活动/入侵, 2=已完成周常
                    data.sortie?.let { s ->
                        entries.add("sec_sortie" to if ("sortie_${s.expiryEpochSec}" in completedTasks) 2 else 0)
                    }
                    data.archonHunt?.let { a ->
                        entries.add("sec_archon" to if ("archon_${a.expiryEpochSec}" in completedTasks) 2 else 0)
                    }
                    data.archimedeas.forEach { ar ->
                        entries.add("sec_arch_${ar.kind}" to if ("arch_${ar.kind}_${ar.expiryEpochSec}" in completedTasks) 2 else 0)
                    }
                    data.circuit?.let {
                        entries.add("sec_circuit" to if ("circuit_$weeklyResetKey" in completedTasks) 2 else 0)
                    }
                    data.calendar?.let {
                        entries.add("sec_calendar" to if ("calendar_$weeklyResetKey" in completedTasks) 2 else 0)
                    }
                    entries.add("sec_events" to 1)
                    entries.add("sec_alerts" to 1)
                    entries.add("sec_invasions" to 1)
                    entries.sortedBy { it.second }.map { it.first }
                }
                val archByKey = remember(data.archimedeas) {
                    data.archimedeas.associateBy { "sec_arch_${it.kind}" }
                }
                LazyColumn(
                    modifier = Modifier.fillMaxSize(),
                    verticalArrangement = Arrangement.spacedBy(listSpacing)
                ) {
                    items(weeklyOrderedKeys, key = { it }) { secKey ->
                        when {
                            // 1. Sortie (每日突击)
                            secKey == "sec_sortie" -> data.sortie?.let { s ->
                                val taskKey = "sortie_${s.expiryEpochSec}"
                                val done = taskKey in completedTasks
                                val collapsed = done || ("sec_sortie" !in expandedSections)
                                CollapsibleSection(
                                    title = tr("每日突击 · ${s.boss} (${s.faction})", "Sortie · ${s.boss} (${s.faction})"),
                                    collapsed = collapsed,
                                    onToggle = {
                                        if (done) toggleTaskCompletion(taskKey, "sec_sortie", s.expiryEpochSec)
                                        else toggleSection("sec_sortie")
                                    },
                                    dimmed = done,
                                    trailingHeaderContent = {
                                        if (done) {
                                            CompactBadge(tr("✓ 已完成", "✓ Done"), EmeraldOk)
                                        } else {
                                            Text(WorldStateClient.formatCountdown(s.expiryEpochSec - nowEpoch), color = VoidCyan, style = MaterialTheme.typography.labelSmall)
                                        }
                                        TaskCompleteButton(done = done) {
                                            toggleTaskCompletion(taskKey, "sec_sortie", s.expiryEpochSec)
                                        }
                                    }
                                ) {
                                    s.stages.forEachIndexed { idx, st ->
                                        Text("${idx + 1}. 【${fissureMissionDisplay(st.missionType)}】${st.node}", color = TextPrimary, fontWeight = FontWeight.SemiBold)
                                        if (st.modifier.isNotEmpty()) {
                                            Text(tr("   要求/词条：${st.modifier}", "   Modifier: ${st.modifier}"), style = MaterialTheme.typography.bodySmall, color = AmberWarn)
                                        }
                                    }
                                }
                            }

                            // 2. Archon Hunt (每周执刑官猎杀)
                            secKey == "sec_archon" -> data.archonHunt?.let { a ->
                                val taskKey = "archon_${a.expiryEpochSec}"
                                val done = taskKey in completedTasks
                                val collapsed = done || ("sec_archon" !in expandedSections)
                                CollapsibleSection(
                                    title = tr("执刑官猎杀 · ${a.boss}", "Archon Hunt · ${a.boss}"),
                                    collapsed = collapsed,
                                    onToggle = {
                                        if (done) toggleTaskCompletion(taskKey, "sec_archon", a.expiryEpochSec)
                                        else toggleSection("sec_archon")
                                    },
                                    titleColor = CrimsonAlert,
                                    leadingIcon = "shard_crimson.png",
                                    dimmed = done,
                                    trailingHeaderContent = {
                                        if (done) {
                                            CompactBadge(tr("✓ 已完成", "✓ Done"), EmeraldOk)
                                        } else {
                                            Text(WorldStateClient.formatCountdown(a.expiryEpochSec - nowEpoch), color = VoidCyan, style = MaterialTheme.typography.labelSmall)
                                        }
                                        TaskCompleteButton(done = done) {
                                            toggleTaskCompletion(taskKey, "sec_archon", a.expiryEpochSec)
                                        }
                                    }
                                ) {
                                    a.stages.forEachIndexed { idx, st ->
                                        Text("${idx + 1}. 【${fissureMissionDisplay(st.missionType)}】${st.node}", color = TextPrimary)
                                    }
                                }
                            }

                            // 3. Deep & Temporal Archimedea (深层科研 / 时光科研)
                            secKey.startsWith("sec_arch_") -> archByKey[secKey]?.let { ar ->
                                val taskKey = "arch_${ar.kind}_${ar.expiryEpochSec}"
                                val done = taskKey in completedTasks
                                val collapsed = done || (secKey !in expandedSections)
                                CollapsibleSection(
                                    title = ar.titleZh,
                                    collapsed = collapsed,
                                    onToggle = {
                                        if (done) toggleTaskCompletion(taskKey, secKey, ar.expiryEpochSec)
                                        else toggleSection(secKey)
                                    },
                                    titleColor = PurpleRiven,
                                    dimmed = done,
                                    trailingHeaderContent = {
                                        if (done) {
                                            CompactBadge(tr("✓ 已完成", "✓ Done"), EmeraldOk)
                                        } else {
                                            Text(WorldStateClient.formatCountdown(ar.expiryEpochSec - nowEpoch), color = VoidCyan, style = MaterialTheme.typography.labelSmall)
                                        }
                                        TaskCompleteButton(done = done) {
                                            toggleTaskCompletion(taskKey, secKey, ar.expiryEpochSec)
                                        }
                                    }
                                ) {
                                    ar.stages.forEachIndexed { idx, st ->
                                        Surface(color = SurfaceElevated, shape = RoundedCornerShape(8.dp)) {
                                            Column(Modifier.fillMaxWidth().padding(8.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                                Text(
                                                    tr("阶段 ${idx + 1} · 任务类型：${st.missionTypeZh}", "Stage ${idx + 1} · Mission: ${fissureMissionDisplay(st.missionTypeZh)}"),
                                                    fontWeight = FontWeight.Bold,
                                                    color = OrokinGold
                                                )
                                                st.deviation?.let { d ->
                                                    Text(tr("变异：${d.nameZh}", "Deviation: ${d.nameZh}"), color = VoidCyan, style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
                                                    if (d.descZh.isNotEmpty()) {
                                                        Text("  ${d.descZh}", color = TextSecondary, style = MaterialTheme.typography.bodySmall)
                                                    }
                                                }
                                                st.risks.forEach { rk ->
                                                    val prefix = if (rk.isHard) tr("【精英风险】", "[Elite Risk] ") else tr("【风险】", "[Risk] ")
                                                    Text("$prefix${rk.nameZh}", color = if (rk.isHard) CrimsonAlert else AmberWarn, style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
                                                    if (rk.descZh.isNotEmpty()) {
                                                        Text("  ${rk.descZh}", color = TextSecondary, style = MaterialTheme.typography.bodySmall)
                                                    }
                                                }
                                            }
                                        }
                                    }
                                    if (ar.personalModifiers.isNotEmpty()) {
                                        Text(tr("个人限制条件：", "Personal Modifiers:"), fontWeight = FontWeight.Bold, color = AmberWarn, style = MaterialTheme.typography.bodySmall)
                                        ar.personalModifiers.forEach { pm ->
                                            Text("• ${pm.nameZh}: ${pm.descZh}", color = TextPrimary, style = MaterialTheme.typography.bodySmall)
                                        }
                                    }
                                }
                            }

                            // 4. Duviri Circuit (无尽回廊)
                            secKey == "sec_circuit" -> data.circuit?.let { cir ->
                                val taskKey = "circuit_$weeklyResetKey"
                                val done = taskKey in completedTasks
                                val collapsed = done || ("sec_circuit" !in expandedSections)
                                CollapsibleSection(
                                    title = tr("无尽回廊 (The Circuit)", "The Circuit"),
                                    collapsed = collapsed,
                                    onToggle = {
                                        if (done) toggleTaskCompletion(taskKey, "sec_circuit", nextWeeklyExp)
                                        else toggleSection("sec_circuit")
                                    },
                                    dimmed = done,
                                    trailingHeaderContent = {
                                        if (done) CompactBadge(tr("✓ 已完成", "✓ Done"), EmeraldOk)
                                        TaskCompleteButton(done = done) {
                                            toggleTaskCompletion(taskKey, "sec_circuit", nextWeeklyExp)
                                        }
                                    }
                                ) {
                                    if (cir.normalFrames.isNotEmpty()) {
                                        Text(tr("普通战甲 (3 选 1 · 按获取难度排序)", "Normal Warframes (Pick 1 of 3 · by farm difficulty)"), style = MaterialTheme.typography.bodySmall, color = VoidCyan)
                                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                            cir.normalFrames.forEachIndexed { idx, item ->
                                                val border = when (idx) {
                                                    0 -> OrokinGold
                                                    1 -> if (IsLightTheme) Color(0xFF64748B) else Color(0xFFC0C0C0)
                                                    else -> Color(0xFFCD7F32)
                                                }
                                                Surface(
                                                    color = SurfaceElevated,
                                                    shape = RoundedCornerShape(8.dp),
                                                    border = BorderStroke(1.5.dp, border),
                                                    modifier = Modifier.weight(1f)
                                                ) {
                                                    Text(item.nameZh, Modifier.padding(8.dp), fontWeight = FontWeight.SemiBold, color = TextPrimary)
                                                }
                                            }
                                        }
                                    }
                                    if (cir.steelPathIncarnons.isNotEmpty()) {
                                        Text(tr("钢铁灵化之源 (5 选 2 · 按热门度排序)", "Steel Path Incarnons (Pick 2 of 5 · by popularity)"), style = MaterialTheme.typography.bodySmall, color = PurpleRiven)
                                        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                            cir.steelPathIncarnons.forEachIndexed { idx, item ->
                                                val border = when (idx) {
                                                    0 -> PurpleRiven
                                                    1 -> OrokinGold
                                                    2 -> if (IsLightTheme) Color(0xFF64748B) else Color(0xFFC0C0C0)
                                                    3 -> Color(0xFFCD7F32)
                                                    else -> TextSecondary
                                                }
                                                Surface(
                                                    color = SurfaceElevated,
                                                    shape = RoundedCornerShape(6.dp),
                                                    border = BorderStroke(1.2.dp, border)
                                                ) {
                                                    Row(Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = 6.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                                                        Text("#${idx + 1} ${item.nameZh}", fontWeight = FontWeight.SemiBold, color = TextPrimary)
                                                        Text(
                                                            when (idx) {
                                                                0 -> tr("首选推荐", "Top Pick")
                                                                1 -> tr("强力推荐", "Strong Pick")
                                                                else -> tr("可选", "Optional")
                                                            },
                                                            color = border,
                                                            style = MaterialTheme.typography.labelSmall
                                                        )
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }

                            // 5. 1999 Calendar (1999 日历 — 对齐桌面端极简 6 组 2 选 1 奖励矩阵)
                            secKey == "sec_calendar" -> data.calendar?.let { cal ->
                                val taskKey = "calendar_$weeklyResetKey"
                                val done = taskKey in completedTasks
                                val collapsed = done || ("sec_calendar" !in expandedSections)
                                val calExp = if (cal.expiryEpochSec > 0L) cal.expiryEpochSec else nextWeeklyExp
                                val calTitle = if (cal.seasonZh.isNotBlank() && cal.seasonZh != "1999 日历") {
                                    "${tr("1999 日历", "1999 Calendar")} · ${cal.seasonZh}"
                                } else {
                                    tr("1999 日历", "1999 Calendar")
                                }
                                val prizeGroups = remember(cal.days) {
                                    cal.days.map { d ->
                                        d.events.filter { it.eventType == "大奖奖励" }
                                    }.filter { it.isNotEmpty() }
                                }
                                CollapsibleSection(
                                    title = calTitle,
                                    collapsed = collapsed,
                                    onToggle = {
                                        if (done) toggleTaskCompletion(taskKey, "sec_calendar", calExp)
                                        else toggleSection("sec_calendar")
                                    },
                                    titleColor = EmeraldOk,
                                    dimmed = done,
                                    trailingHeaderContent = if (done) {
                                        {
                                            CompactBadge(tr("✓ 已完成", "✓ Done"), EmeraldOk)
                                            TaskCompleteButton(done = true) {
                                                toggleTaskCompletion(taskKey, "sec_calendar", calExp)
                                            }
                                        }
                                    } else null
                                ) {
                                    // Top meta row: [Season] [Cycle] ... [Countdown] [✓ 完成]
                                    Row(
                                        modifier = Modifier.fillMaxWidth(),
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(5.dp)
                                    ) {
                                        CompactBadge(cal.seasonZh.ifBlank { tr("1999 日历", "1999 Calendar") }, Color(0xFF0D9488))
                                        if (cal.yearIteration > 0) {
                                            CompactBadge(tr("第 ${cal.yearIteration} 轮", "Cycle ${cal.yearIteration}"), Color(0xFF334155))
                                        }
                                        Spacer(Modifier.weight(1f))
                                        Text(
                                            text = "${tr("换季重置", "Season Reset")}: ${WorldStateClient.formatCountdown(calExp - nowEpoch)}",
                                            color = CrimsonAlert,
                                            style = MaterialTheme.typography.labelSmall,
                                            fontWeight = FontWeight.SemiBold,
                                            maxLines = 1,
                                            softWrap = false
                                        )
                                        TaskCompleteButton(done = false) {
                                            toggleTaskCompletion(taskKey, "sec_calendar", calExp)
                                        }
                                    }

                                    if (prizeGroups.isEmpty()) {
                                        Text(tr("暂无本周奖励数据", "No weekly prize data available"), style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                                    } else {
                                        Surface(
                                            color = SurfaceElevated,
                                            shape = RoundedCornerShape(8.dp),
                                            modifier = Modifier.fillMaxWidth()
                                        ) {
                                            Column(
                                                modifier = Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 6.dp),
                                                verticalArrangement = Arrangement.spacedBy(6.dp)
                                            ) {
                                                CompactBadge(tr("本周奖励 (每组 2 选 1)", "Weekly Prizes (Pick 1 of 2)"), Color(0xFFD97706))
                                                prizeGroups.forEachIndexed { idx, opts ->
                                                    Row(
                                                        modifier = Modifier.fillMaxWidth(),
                                                        verticalAlignment = Alignment.CenterVertically,
                                                        horizontalArrangement = Arrangement.spacedBy(5.dp)
                                                    ) {
                                                        CompactBadge("#${idx + 1}", Color(0xFF334155))
                                                        opts.forEachIndexed { oIdx, ev ->
                                                            if (oIdx > 0) {
                                                                Text(
                                                                    text = tr("或", "or"),
                                                                    color = TextSecondary,
                                                                    style = MaterialTheme.typography.labelSmall,
                                                                    maxLines = 1,
                                                                    softWrap = false
                                                                )
                                                            }
                                                            Surface(
                                                                color = SurfaceCard,
                                                                shape = RoundedCornerShape(6.dp),
                                                                border = BorderStroke(1.dp, BorderInk.copy(alpha = 0.65f)),
                                                                modifier = Modifier.weight(1f)
                                                            ) {
                                                                Row(
                                                                    modifier = Modifier
                                                                        .fillMaxWidth()
                                                                        .padding(horizontal = 6.dp, vertical = 6.dp),
                                                                    verticalAlignment = Alignment.CenterVertically,
                                                                    horizontalArrangement = Arrangement.spacedBy(4.dp, Alignment.CenterHorizontally)
                                                                ) {
                                                                    if (!ev.iconAsset.isNullOrBlank()) {
                                                                        WorldStateAssetIcon(ev.iconAsset, 16.dp)
                                                                    }
                                                                    Text(
                                                                        text = ev.titleZh,
                                                                        color = TextPrimary,
                                                                        style = MaterialTheme.typography.labelSmall,
                                                                        fontWeight = FontWeight.SemiBold,
                                                                        maxLines = 2,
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
                                }
                            }

                            // 6. Timed Events (限时活动 — 默认折叠)
                            secKey == "sec_events" -> {
                                val isEmpty = data.events.isEmpty()
                                val collapsed = "sec_events" !in expandedSections
                                CollapsibleSection(
                                    title = tr("限时活动 (${data.events.size})", "Timed Events (${data.events.size})"),
                                    collapsed = collapsed,
                                    onToggle = { toggleSection("sec_events") }
                                ) {
                                    if (isEmpty) {
                                        Text(tr("当前暂无限时活动。", "No active timed events."), style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                                    } else {
                                        data.events.forEach { ev ->
                                            Surface(color = SurfaceElevated, shape = RoundedCornerShape(8.dp), modifier = Modifier.fillMaxWidth()) {
                                                Row(Modifier.fillMaxWidth().padding(10.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                                                    WorldStateAssetIcon(ev.iconAsset, 30.dp)
                                                    Column(Modifier.weight(1f)) {
                                                        Text(ev.titleZh, fontWeight = FontWeight.Bold, color = OrokinGold)
                                                        if (ev.tooltipZh.isNotEmpty() && ev.tooltipZh != ev.titleZh) {
                                                            Text(ev.tooltipZh, style = MaterialTheme.typography.bodySmall, color = TextPrimary)
                                                        }
                                                        if (ev.nodeZh.isNotEmpty()) {
                                                            Text("${tr("节点", "Node")}: ${ev.nodeZh}", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                                                        }
                                                        if (ev.rewardsZh.isNotEmpty()) {
                                                            Text("${tr("奖励", "Rewards")}: ${ev.rewardsZh}", style = MaterialTheme.typography.bodySmall, color = EmeraldOk)
                                                        }
                                                    }
                                                    Text(WorldStateClient.formatCountdown(ev.expiryEpochSec - nowEpoch), color = VoidCyan, style = MaterialTheme.typography.labelSmall)
                                                }
                                            }
                                        }
                                    }
                                }
                            }

                            // 7. Alerts (警报任务 — 默认折叠)
                            secKey == "sec_alerts" -> {
                                val isEmpty = data.alerts.isEmpty()
                                val collapsed = "sec_alerts" !in expandedSections
                                CollapsibleSection(
                                    title = tr("警报任务 (${data.alerts.size})", "Alerts (${data.alerts.size})"),
                                    collapsed = collapsed,
                                    onToggle = { toggleSection("sec_alerts") },
                                    titleColor = EmeraldOk
                                ) {
                                    if (isEmpty) {
                                        Text(tr("当前暂无警报任务。", "No active alerts."), style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                                    } else {
                                        data.alerts.forEach { al ->
                                            Surface(color = SurfaceElevated, shape = RoundedCornerShape(8.dp), modifier = Modifier.fillMaxWidth()) {
                                                Row(Modifier.fillMaxWidth().padding(10.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                                                    WorldStateAssetIcon(al.iconAsset, 30.dp)
                                                    Column(Modifier.weight(1f)) {
                                                        Text("${al.titleZh} · 【${fissureMissionDisplay(al.missionTypeZh)}】", fontWeight = FontWeight.Bold, color = TextPrimary)
                                                        Text("${tr("节点", "Node")}: ${al.nodeZh} (${al.factionZh})", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                                                        Text("${tr("奖励", "Reward")}: ${al.rewardZh}", style = MaterialTheme.typography.bodySmall, color = OrokinGold, fontWeight = FontWeight.SemiBold)
                                                    }
                                                    Text(WorldStateClient.formatCountdown(al.expiryEpochSec - nowEpoch), color = VoidCyan, style = MaterialTheme.typography.labelSmall)
                                                }
                                            }
                                        }
                                    }
                                }
                            }

                            // 8. Invasions (进行中入侵 — 默认折叠 + 单项 ✓ 完成打卡沉底排序)
                            secKey == "sec_invasions" -> {
                                val isEmpty = data.invasions.isEmpty()
                                val collapsed = "sec_invasions" !in expandedSections
                                CollapsibleSection(
                                    title = tr("进行中入侵 (${data.invasions.size})", "Invasions (${data.invasions.size})"),
                                    collapsed = collapsed,
                                    onToggle = { toggleSection("sec_invasions") },
                                    titleColor = VoidCyan
                                ) {
                                    if (isEmpty) {
                                        Text(tr("当前暂无进行中的入侵任务。", "No active invasions."), style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                                    } else {
                                        val sortedInvasions = remember(data.invasions, completedTasks) {
                                            data.invasions.sortedBy { if ("inv_${it.id}" in completedTasks) 1 else 0 }
                                        }
                                        sortedInvasions.forEach { inv ->
                                            val invKey = "inv_${inv.id}"
                                            val invDone = invKey in completedTasks
                                            Surface(
                                                color = if (invDone) ObsidianBg else SurfaceElevated,
                                                shape = RoundedCornerShape(8.dp),
                                                border = if (invDone) BorderStroke(1.dp, SurfaceElevated) else null,
                                                modifier = Modifier.fillMaxWidth()
                                            ) {
                                                Column(Modifier.fillMaxWidth().padding(10.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                                    Row(
                                                        Modifier.fillMaxWidth(),
                                                        horizontalArrangement = Arrangement.SpaceBetween,
                                                        verticalAlignment = Alignment.CenterVertically
                                                    ) {
                                                        Row(
                                                            modifier = Modifier.weight(1f),
                                                            verticalAlignment = Alignment.CenterVertically,
                                                            horizontalArrangement = Arrangement.spacedBy(6.dp)
                                                        ) {
                                                            if (invDone) CompactBadge(tr("✓ 已完成", "✓ Done"), EmeraldOk)
                                                            Text(
                                                                "${inv.nodeZh}${if (inv.descZh.isNotEmpty()) " · ${inv.descZh}" else ""}",
                                                                fontWeight = FontWeight.SemiBold,
                                                                color = if (invDone) TextSecondary else TextPrimary,
                                                                textDecoration = if (invDone) TextDecoration.LineThrough else TextDecoration.None
                                                            )
                                                        }
                                                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                                            Text("${"%.0f".format(inv.completionPct)}%", color = VoidCyan, style = MaterialTheme.typography.labelMedium)
                                                            TaskCompleteButton(done = invDone) {
                                                                completedTasks = prefsStore.toggleCompletedTask(invKey, nowEpoch + 7 * 86400L, nowEpoch)
                                                            }
                                                        }
                                                    }
                                                    if (!invDone) {
                                                        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                                            WorldStateAssetIcon(inv.attackerIcon, 22.dp)
                                                            Text("${tr("攻", "Atk")}(${inv.attackerFactionZh}): ${inv.attackerRewardZh.ifEmpty { tr("无", "None") }}", style = MaterialTheme.typography.bodySmall, color = OrokinGold, modifier = Modifier.weight(1f))
                                                        }
                                                        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                                            WorldStateAssetIcon(inv.defenderIcon, 22.dp)
                                                            Text("${tr("守", "Def")}(${inv.defenderFactionZh}): ${inv.defenderRewardZh.ifEmpty { tr("无", "None") }}", style = MaterialTheme.typography.bodySmall, color = EmeraldOk, modifier = Modifier.weight(1f))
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
                }
            }

            // ======================== 3. 每周兑换 (1:1 对齐 PC 21 项 + 勾选即隐藏 + 终幕/信条武器轮换) ========================
            3 -> {
                val allWeeklyItems = remember(data.steelPathReward, data.acrithisItems, data.bird3ShardKey) {
                    WorldStateClient.buildWeeklyVendorItems(
                        teshinRewardZh = data.steelPathReward?.rewardNameZh.orEmpty(),
                        teshinCost = data.steelPathReward?.cost ?: 0,
                        acrithisItems = data.acrithisItems,
                        bird3ShardKey = data.bird3ShardKey,
                        nowSec = nowEpoch
                    )
                }
                val hasLiveAcrithis = data.acrithisItems.isNotEmpty()
                val claimedCount = allWeeklyItems.count { it.key in claimedKeys }
                val remainingCount = allWeeklyItems.size - claimedCount
                val nextResetRemaining = WorldStateClient.computeNextWeeklyResetEpochSec(nowEpoch) - nowEpoch

                // Group by vendor preserving PC deterministic order
                val vendorGroups = remember(allWeeklyItems, hasLiveAcrithis) {
                    val map = LinkedHashMap<String, MutableList<WeeklyVendorItem>>()
                    for (item in allWeeklyItems) {
                        map.getOrPut(item.vendorKey) { mutableListOf() }.add(item)
                    }
                    val list = map.entries.map { Pair(it.key, it.value.toList()) }.toMutableList()
                    if (!hasLiveAcrithis && !map.containsKey("acrithis")) {
                        val insertIdx = if (list.isNotEmpty() && list[0].first == "ironwake") 1 else 0
                        list.add(insertIdx, Pair("acrithis_unupdated", emptyList()))
                    }
                    list.toList()
                }

                LazyColumn(
                    modifier = Modifier.fillMaxSize(),
                    verticalArrangement = Arrangement.spacedBy(listSpacing)
                ) {
                    // Section 1: Weekly-Limited Vendor Exchanges
                    item(key = "sec_weekly_vendors") {
                        CollapsibleSection(
                            title = tr(
                                "每周限购兑换 (待换 $remainingCount/${allWeeklyItems.size})",
                                "Weekly Vendors ($remainingCount/${allWeeklyItems.size} left)"
                            ),
                            collapsed = "sec_weekly_vendors" !in expandedSections,
                            onToggle = { toggleSection("sec_weekly_vendors") }
                        ) {
                            // Top management bar
                            Surface(color = SurfaceElevated, shape = RoundedCornerShape(8.dp), modifier = Modifier.fillMaxWidth()) {
                                Column(Modifier.fillMaxWidth().padding(10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                    FlowRow(
                                        modifier = Modifier.fillMaxWidth(),
                                        horizontalArrangement = Arrangement.SpaceBetween,
                                        verticalArrangement = Arrangement.spacedBy(6.dp)
                                    ) {
                                        Text(
                                            "${tr("下周一刷新", "Resets Mon UTC")}: ${WorldStateClient.formatWeeklyResetCountdown(nextResetRemaining)}",
                                            color = VoidCyan,
                                            fontWeight = FontWeight.SemiBold,
                                            style = MaterialTheme.typography.bodySmall,
                                            modifier = Modifier.align(Alignment.CenterVertically)
                                        )
                                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                            OutlinedButton(
                                                onClick = { showClaimedVendors = !showClaimedVendors },
                                                contentPadding = PaddingValues(horizontal = 8.dp, vertical = 4.dp),
                                                border = BorderStroke(1.dp, BorderInk.copy(alpha = 0.5f)),
                                                modifier = Modifier.heightIn(min = 32.dp)
                                            ) {
                                                Text(
                                                    if (showClaimedVendors) tr("隐藏已兑换 ($claimedCount)", "Hide Claimed ($claimedCount)") else tr("显示已兑换 ($claimedCount)", "Show Claimed ($claimedCount)"),
                                                    style = MaterialTheme.typography.labelSmall,
                                                    color = TextPrimary,
                                                    maxLines = 1,
                                                    softWrap = false
                                                )
                                            }
                                            if (claimedCount > 0) {
                                                OutlinedButton(
                                                    onClick = { claimedKeys = prefsStore.resetAllWeeklyVendorClaims(nowEpoch) },
                                                    contentPadding = PaddingValues(horizontal = 8.dp, vertical = 4.dp),
                                                    border = BorderStroke(1.dp, BorderInk.copy(alpha = 0.5f)),
                                                    modifier = Modifier.heightIn(min = 32.dp)
                                                ) {
                                                    Text(
                                                        tr("↺ 全部恢复", "↺ Reset All"),
                                                        style = MaterialTheme.typography.labelSmall,
                                                        color = AmberWarn,
                                                        maxLines = 1,
                                                        softWrap = false
                                                    )
                                                }
                                            }
                                        }
                                    }
                                    Text(
                                        tr(
                                            "点击任意兑换项右侧「✓ 已兑换」即可立即隐藏，下周一 00:00 UTC 自动清空恢复；误点可点上方「显示已兑换」找回。",
                                            "Tap '✓ Claimed' on any item to hide it until Monday 00:00 UTC reset; tap 'Show Claimed' above to restore."
                                        ),
                                        style = MaterialTheme.typography.labelSmall,
                                        color = TextSecondary
                                    )
                                }
                            }

                            var visibleVendorCards = 0
                            vendorGroups.forEach { (vkey, groupItems) ->
                                if (vkey == "acrithis_unupdated") {
                                    visibleVendorCards++
                                    Surface(color = SurfaceElevated, shape = RoundedCornerShape(10.dp), modifier = Modifier.fillMaxWidth()) {
                                        Row(
                                            Modifier.fillMaxWidth().padding(10.dp),
                                            horizontalArrangement = Arrangement.SpaceBetween,
                                            verticalAlignment = Alignment.CenterVertically
                                        ) {
                                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                                Text(tr("言录使", "Acrithis"), fontWeight = FontWeight.Bold, color = OrokinGold)
                                                CompactBadge(tr("未更新", "Pending"), TextSecondary.copy(alpha = 0.22f), TextSecondary)
                                            }
                                            Text(tr("双衍王境 / 居住舱", "Duviri / Dormizone"), style = MaterialTheme.typography.labelSmall, color = TextSecondary)
                                        }
                                    }
                                } else {
                                    val shown = groupItems.filter { showClaimedVendors || it.key !in claimedKeys }
                                    if (shown.isNotEmpty()) {
                                        visibleVendorCards++
                                        val first = shown.first()
                                        Surface(
                                            color = SurfaceElevated,
                                            shape = RoundedCornerShape(10.dp),
                                            modifier = Modifier.fillMaxWidth()
                                        ) {
                                            Column(
                                                Modifier.fillMaxWidth().padding(10.dp),
                                                verticalArrangement = Arrangement.spacedBy(6.dp)
                                            ) {
                                                Row(
                                                    Modifier.fillMaxWidth(),
                                                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                                                    verticalAlignment = Alignment.CenterVertically
                                                ) {
                                                    Text(
                                                        first.vendorZh,
                                                        fontWeight = FontWeight.Bold,
                                                        color = OrokinGold,
                                                        maxLines = 1,
                                                        overflow = TextOverflow.Ellipsis,
                                                        modifier = Modifier.weight(1f)
                                                    )
                                                    Text(
                                                        first.locationZh,
                                                        style = MaterialTheme.typography.labelSmall,
                                                        color = TextSecondary,
                                                        maxLines = 1,
                                                        softWrap = false
                                                    )
                                                }

                                                shown.forEach { item ->
                                                    val isDone = item.key in claimedKeys
                                                    Surface(
                                                        color = if (isDone) ObsidianBg else SurfaceCard,
                                                        shape = RoundedCornerShape(8.dp),
                                                        modifier = Modifier.fillMaxWidth()
                                                    ) {
                                                        Column(
                                                            Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 7.dp),
                                                            verticalArrangement = Arrangement.spacedBy(5.dp)
                                                        ) {
                                                            // Row 1: [Icon] + Item Name (weight 1f) + compact [✓ 已兑换] / [↩ 恢复] button
                                                            Row(
                                                                modifier = Modifier.fillMaxWidth(),
                                                                verticalAlignment = Alignment.CenterVertically,
                                                                horizontalArrangement = Arrangement.spacedBy(8.dp)
                                                            ) {
                                                                Row(
                                                                    modifier = Modifier.weight(1f),
                                                                    verticalAlignment = Alignment.CenterVertically,
                                                                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                                                                ) {
                                                                    WorldStateAssetIcon(item.iconAsset, 22.dp)
                                                                    Text(
                                                                        text = item.itemZh,
                                                                        color = if (isDone) TextSecondary else TextPrimary,
                                                                        fontWeight = FontWeight.SemiBold,
                                                                        style = MaterialTheme.typography.bodyMedium,
                                                                        textDecoration = if (isDone) TextDecoration.LineThrough else TextDecoration.None,
                                                                        modifier = Modifier.weight(1f)
                                                                    )
                                                                }
                                                                if (isDone) {
                                                                    OutlinedButton(
                                                                        onClick = { claimedKeys = prefsStore.unmarkWeeklyVendorClaimed(item.key, nowEpoch) },
                                                                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 4.dp),
                                                                        border = BorderStroke(1.dp, BorderInk.copy(alpha = 0.5f)),
                                                                        modifier = Modifier.heightIn(min = 32.dp)
                                                                    ) {
                                                                        Text(
                                                                            tr("↩ 恢复", "↩ Undo"),
                                                                            style = MaterialTheme.typography.labelSmall,
                                                                            color = VoidCyan,
                                                                            maxLines = 1,
                                                                            softWrap = false
                                                                        )
                                                                    }
                                                                } else {
                                                                    FilledTonalButton(
                                                                        onClick = { claimedKeys = prefsStore.markWeeklyVendorClaimed(item.key, nowEpoch) },
                                                                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 4.dp),
                                                                        colors = ButtonDefaults.filledTonalButtonColors(
                                                                            containerColor = EmeraldOk.copy(alpha = 0.16f),
                                                                            contentColor = EmeraldOk
                                                                        ),
                                                                        modifier = Modifier.heightIn(min = 32.dp)
                                                                    ) {
                                                                        Text(
                                                                            tr("✓ 已兑换", "✓ Claimed"),
                                                                            style = MaterialTheme.typography.labelSmall,
                                                                            color = EmeraldOk,
                                                                            fontWeight = FontWeight.Bold,
                                                                            maxLines = 1,
                                                                            softWrap = false
                                                                        )
                                                                    }
                                                                }
                                                            }
                                                            // Row 2: [限 X 次/周] badge + 兑换消耗：...
                                                            Row(
                                                                modifier = Modifier.fillMaxWidth(),
                                                                verticalAlignment = Alignment.CenterVertically,
                                                                horizontalArrangement = Arrangement.spacedBy(6.dp)
                                                            ) {
                                                                CompactBadge(
                                                                    text = item.limitZh,
                                                                    bgColor = if (isDone) TextSecondary.copy(alpha = 0.2f) else PurpleRiven,
                                                                    fgColor = if (isDone) TextSecondary else Color.White
                                                                )
                                                                Text(
                                                                    text = "${tr("兑换消耗", "Cost")}: ${item.costZh}",
                                                                    color = TextSecondary,
                                                                    style = MaterialTheme.typography.labelSmall,
                                                                    modifier = Modifier.weight(1f)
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

                            if (visibleVendorCards == 0) {
                                Surface(
                                    color = SurfaceElevated,
                                    shape = RoundedCornerShape(10.dp),
                                    border = BorderStroke(1.dp, EmeraldOk),
                                    modifier = Modifier.fillMaxWidth()
                                ) {
                                    Text(
                                        tr(
                                            "本周全部限购兑换均已完成！将于下周一 00:00 UTC 自动刷新并恢复显示。",
                                            "All weekly vendor exchanges completed! Auto-resets Monday 00:00 UTC."
                                        ),
                                        color = EmeraldOk,
                                        fontWeight = FontWeight.Bold,
                                        style = MaterialTheme.typography.bodyMedium,
                                        modifier = Modifier.padding(12.dp)
                                    )
                                }
                            }
                        }
                    }

                    // Section 2: Coda & Tenet Valence % Shop Rotation
                    item(key = "sec_coda_tenet") {
                        CollapsibleSection(
                            title = tr("终幕武器 & 信条武器 (当前属性 %)", "Coda & Tenet Weapons (Current Valence %)"),
                            collapsed = "sec_coda_tenet" !in expandedSections,
                            onToggle = { toggleSection("sec_coda_tenet") },
                            titleColor = PurpleRiven
                        ) {
                            listOfNotNull(data.codaRotation, data.tenetRotation).forEach { rot ->
                                ValenceShopCard(rot, nowEpoch)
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

        if (!isCompactHeight) {
        // Compact single-row Sub-Tab Bottom Dock anchored above the NavigationBar (Portrait only, swipe-on-bar)
        Surface(
            color = SurfaceCard,
            shape = RoundedCornerShape(10.dp),
            border = BorderStroke(1.dp, BorderInk),
            modifier = Modifier
                .fillMaxWidth()
                .padding(top = 4.dp)
        ) {
            val tabs = listOf(
                tr("总览", "Overview"),
                tr("裂缝", "Fissures"),
                tr("周常", "Weekly"),
                tr("兑换", "Vendors")
            )
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 6.dp, vertical = 5.dp)
                    .then(subTabSwipeModifier),
                horizontalArrangement = Arrangement.spacedBy(4.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                tabs.forEachIndexed { idx, title ->
                    val selected = selectedSubTab == idx
                    Surface(
                        color = if (selected) OrokinGold else ObsidianBg,
                        shape = RoundedCornerShape(8.dp),
                        border = BorderStroke(
                            width = 1.dp,
                            color = if (selected) BorderInk else BorderInk.copy(alpha = 0.4f)
                        ),
                        modifier = Modifier
                            .weight(1f)
                            .heightIn(min = 32.dp)
                            .clickable { scope.launch { subPagerState.animateScrollToPage(idx) } }
                    ) {
                        Box(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 2.dp, vertical = 5.dp),
                            contentAlignment = Alignment.Center
                        ) {
                            Text(
                                text = title,
                                color = if (selected) OnAccentText else TextPrimary,
                                style = MaterialTheme.typography.labelMedium,
                                fontWeight = if (selected) FontWeight.Bold else FontWeight.Medium,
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
}

@Composable
private fun CycleItemCard(cy: CycleStatus, nowEpoch: Long, modifier: Modifier = Modifier) {
    val compact = LocalCompactLayout.current
    Surface(
        color = SurfaceElevated,
        shape = RoundedCornerShape(10.dp),
        modifier = modifier
    ) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = if (compact) 8.dp else 10.dp)) {
            Row(
                Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Row(
                    modifier = Modifier.weight(1f),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    WorldStateAssetIcon(cy.iconAsset, 20.dp)
                    Text(
                        text = cy.titleZh,
                        fontWeight = FontWeight.SemiBold,
                        color = TextPrimary,
                        style = MaterialTheme.typography.bodyMedium,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }
                val compactState = remember(cy.stateZh) {
                    cy.stateZh
                        .replace(" (活跃)", "")
                        .replace("（活跃）", "")
                        .replace(" (休眠)", "")
                        .replace("（休眠）", "")
                        .trim()
                }
                CompactBadge(
                    text = compactState.ifEmpty { cy.stateZh },
                    bgColor = if (cy.isHighlight) OrokinGold.copy(alpha = 0.2f) else VoidCyan.copy(alpha = 0.16f),
                    fgColor = if (cy.isHighlight) OrokinGold else VoidCyan
                )
            }
            Spacer(Modifier.height(6.dp))
            LinearProgressIndicator(
                progress = { cy.progress(nowEpoch) },
                modifier = Modifier.fillMaxWidth().height(6.dp),
                color = if (cy.isHighlight) OrokinGold else VoidCyan,
                trackColor = ObsidianBg
            )
            Spacer(Modifier.height(4.dp))
            Text(
                "${tr("剩余", "Left")} ${WorldStateClient.formatCountdown(cy.remainingSec(nowEpoch))}",
                style = MaterialTheme.typography.bodySmall,
                color = TextSecondary
            )
        }
    }
}

@Composable
private fun TaskCompleteButton(done: Boolean, onClick: () -> Unit) {
    Surface(
        color = Color.Transparent,
        shape = RoundedCornerShape(5.dp),
        modifier = Modifier.clickable(onClick = onClick)
    ) {
        Text(
            text = if (done) tr("↩ 恢复", "↩ Undo") else tr("✓ 完成", "✓ Done"),
            color = if (done) TextSecondary else EmeraldOk,
            style = MaterialTheme.typography.labelSmall,
            fontWeight = FontWeight.Bold,
            maxLines = 1,
            softWrap = false,
            modifier = Modifier.padding(horizontal = 5.dp, vertical = 2.dp)
        )
    }
}

@Composable
private fun ValenceShopCard(rot: ValenceShopRotation, nowEpoch: Long) {
    val compact = LocalCompactLayout.current
    Surface(
        color = SurfaceElevated,
        shape = RoundedCornerShape(10.dp),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = if (compact) 8.dp else 10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(
                Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Row(
                    modifier = Modifier.weight(1f),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    Text(
                        rot.vendorZh,
                        fontWeight = FontWeight.Bold,
                        color = if (rot.shopKey == "coda") PurpleRiven else VoidCyan,
                        style = MaterialTheme.typography.bodyMedium,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f, fill = false)
                    )
                    if (rot.batchLabelZh.isNotEmpty()) {
                        CompactBadge(rot.batchLabelZh, PurpleRiven, Color.White)
                    }
                }
                Text(
                    "${tr("轮换", "Rotates")}: ${WorldStateClient.formatCountdown(rot.expiryEpochSec - nowEpoch)}",
                    color = TextSecondary,
                    style = MaterialTheme.typography.labelSmall,
                    maxLines = 1,
                    softWrap = false
                )
            }

            if (!rot.hasLivePct) {
                Text(
                    tr(
                        "暂未获取到 Wiki 实时属性 %，以下为当前 4 天周期固定轮换武器：",
                        "Live Wiki valence % unavailable — showing current 4-day fixed weapon rotation:"
                    ),
                    color = TextSecondary,
                    style = MaterialTheme.typography.labelSmall
                )
            }

            rot.weapons.forEach { w ->
                val pct = w.bonusPct
                val isMax = pct != null && pct >= 60.0
                val isHigh = pct != null && pct >= 50.0 && !isMax
                val border = when {
                    isMax -> BorderStroke(2.dp, PurpleRiven)
                    isHigh -> BorderStroke(1.5.dp, OrokinGold)
                    else -> BorderStroke(1.dp, BorderInk.copy(alpha = 0.25f))
                }
                val bg = when {
                    isMax -> PurpleRiven.copy(alpha = 0.14f)
                    isHigh -> OrokinGold.copy(alpha = 0.12f)
                    else -> SurfaceCard
                }
                Surface(
                    color = bg,
                    shape = RoundedCornerShape(8.dp),
                    border = border,
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Row(
                        Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = 6.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(
                            text = w.weaponZh,
                            color = if (isMax) PurpleRiven else if (isHigh) OrokinGold else TextPrimary,
                            fontWeight = if (isMax || isHigh) FontWeight.Bold else FontWeight.Medium,
                            style = MaterialTheme.typography.bodySmall,
                            modifier = Modifier.weight(1f)
                        )
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp)
                        ) {
                            if (w.elementZh.isNotEmpty()) {
                                CompactBadge(
                                    text = w.elementZh,
                                    bgColor = Color(w.elementBgHex),
                                    fgColor = Color(w.elementFgHex)
                                )
                            }
                            if (pct != null) {
                                val pctLabel = if (isMax) tr("${"%.1f".format(pct)}% 满值", "${"%.1f".format(pct)}% MAX") else "${"%.1f".format(pct)}%"
                                CompactBadge(
                                    text = pctLabel,
                                    bgColor = when {
                                        isMax -> PurpleRiven
                                        isHigh -> OrokinGold
                                        else -> if (IsLightTheme) BorderInk else SurfaceElevated
                                    },
                                    fgColor = when {
                                        isMax -> Color.White
                                        isHigh -> OnAccentText
                                        else -> if (IsLightTheme) Color.White else TextPrimary
                                    }
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}

private fun fissureMissionDisplay(missionZh: String): String = when (missionZh) {
    "捕获" -> tr("捕获", "Capture")
    "歼灭" -> tr("歼灭", "Exterminate")
    "救援" -> tr("救援", "Rescue")
    "破坏" -> tr("破坏", "Sabotage")
    "生存" -> tr("生存", "Survival")
    "防御" -> tr("防御", "Defense")
    "移动防御" -> tr("移动防御", "Mobile Defense")
    "拦截" -> tr("拦截", "Interception")
    "挖掘" -> tr("挖掘", "Excavation")
    "中断" -> tr("中断", "Disruption")
    "间谍" -> tr("间谍", "Spy")
    "元素转换" -> tr("元素转换", "Alchemy")
    "虚空洪流" -> tr("虚空洪流", "Void Flood")
    "虚空覆涌" -> tr("虚空覆涌", "Void Cascade")
    "刺杀" -> tr("刺杀", "Assassination")
    "叛逃" -> tr("叛逃", "Defection")
    "清巢" -> tr("清巢", "Hive")
    "劫持" -> tr("劫持", "Hijack")
    "镜像防御" -> tr("镜像防御", "Mirror Defense")
    "虚空决战" -> tr("虚空决战", "Void Armageddon")
    "前哨战" -> tr("前哨战", "Skirmish")
    "爆发" -> tr("爆发", "Volatile")
    "奥影" -> tr("奥影", "Orphix")
    else -> missionZh
}
