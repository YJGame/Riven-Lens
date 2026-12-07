package com.yjgame.rivenlens.ui.screens

import android.graphics.BitmapFactory
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.yjgame.rivenlens.core.CycleStatus
import com.yjgame.rivenlens.core.ValenceShopRotation
import com.yjgame.rivenlens.core.WeeklyVendorItem
import com.yjgame.rivenlens.core.WorldStateClient
import com.yjgame.rivenlens.core.WorldStateSnapshot
import com.yjgame.rivenlens.data.AssetDataStore
import com.yjgame.rivenlens.data.PrefsStore
import com.yjgame.rivenlens.ui.theme.*
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.time.Instant

private val iconCache = mutableMapOf<String, ImageBitmap?>()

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
        "grineer" -> Color(0xFFEF4444)
        "corpus" -> Color(0xFF38BDF8)
        "infested" -> Color(0xFF84CC16)
        "orokin" -> Color(0xFFFACC15)
        "murmur" -> Color(0xFFCBD5E1)
        "sentient" -> Color(0xFFE879F9)
        "crossfire" -> Color(0xFFF59E0B)
        else -> Color(0xFFCBD5E1)
    }
    if (factionKey == "crossfire") {
        // Crossed twin swords vector matching PC FactionIconWidget._draw_crossed_swords
        Canvas(modifier = Modifier.size(size)) {
            val w = this.size.width
            val h = this.size.height
            val pad = w * 0.16f
            val bladeW = (w * 0.11f).coerceAtLeast(1.8f)
            val guardW = (w * 0.09f).coerceAtLeast(1.5f)
            drawLine(tint, Offset(pad, h - pad), Offset(w - pad, pad), strokeWidth = bladeW, cap = StrokeCap.Round)
            drawLine(tint, Offset(w - pad, h - pad), Offset(pad, pad), strokeWidth = bladeW, cap = StrokeCap.Round)
            val guardColor = Color(0xFFFDE68A)
            val off = w * 0.11f
            drawLine(guardColor, Offset(w * 0.28f - off, h * 0.72f - off), Offset(w * 0.28f + off, h * 0.72f + off), strokeWidth = guardW, cap = StrokeCap.Round)
            drawLine(guardColor, Offset(w * 0.72f - off, h * 0.72f + off), Offset(w * 0.72f + off, h * 0.72f - off), strokeWidth = guardW, cap = StrokeCap.Round)
            drawCircle(Color(0xFFFEF08A), radius = w * 0.08f, center = Offset(w * 0.5f, h * 0.5f))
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
            modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
        )
    }
}

/**
 * Reusable collapsible section card aligned with PC `worldstate_tab.py`:
 * - Clickable header with `▼ / ▶` arrow and `[收起] / [展开]` indicator
 * - Supports dimmed completed state, summary subtitle, and custom trailing controls (e.g. `✓ 完成` / `[重置]`)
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
    Card(
        modifier = modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(
            containerColor = if (dimmed) ObsidianBg else SurfaceCard
        ),
        border = border ?: if (dimmed) BorderStroke(1.dp, SurfaceElevated) else null
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable { onToggle() }
                    .padding(horizontal = 12.dp, vertical = 10.dp),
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
                    WorldStateAssetIcon(leadingIcon, 20.dp)
                }
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = title,
                        color = if (dimmed) TextSecondary else titleColor,
                        fontWeight = FontWeight.Bold,
                        style = MaterialTheme.typography.titleSmall,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                        textDecoration = if (dimmed) TextDecoration.LineThrough else TextDecoration.None
                    )
                    if (!summaryText.isNullOrBlank()) {
                        Text(
                            text = summaryText,
                            color = TextSecondary,
                            style = MaterialTheme.typography.labelSmall,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis
                        )
                    }
                }
                if (trailingHeaderContent != null) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(4.dp),
                        content = trailingHeaderContent
                    )
                }
                Text(
                    text = if (collapsed) "[展开]" else "[收起]",
                    color = TextSecondary,
                    style = MaterialTheme.typography.labelSmall
                )
            }
            if (!collapsed) {
                HorizontalDivider(color = SurfaceElevated, thickness = 1.dp)
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(12.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                    content = content
                )
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun WorldStateScreen(assetStore: AssetDataStore, prefsStore: PrefsStore) {
    val scope = rememberCoroutineScope()
    var snapshot by remember { mutableStateOf<WorldStateSnapshot?>(null) }
    var loading by remember { mutableStateOf(true) }
    var nowEpoch by remember { mutableLongStateOf(Instant.now().epochSecond) }
    var selectedSubTab by remember { mutableIntStateOf(0) }

    // Fissure filter states
    var fissureMode by remember { mutableIntStateOf(0) } // 0=全部 1=普通 2=钢铁 3=风暴
    var selectedMissions by remember { mutableStateOf<Set<String>>(emptySet()) }
    var fissureQuery by remember { mutableStateOf("") }

    // Persisted states
    var collapsedSections by remember { mutableStateOf(prefsStore.getCollapsedSections()) }
    var completedTasks by remember { mutableStateOf(prefsStore.getCompletedTasks()) }
    var claimedKeys by remember { mutableStateOf(prefsStore.getClaimedWeeklyVendors()) }
    var showClaimedVendors by remember { mutableStateOf(false) }

    fun toggleSection(key: String) {
        val next = if (key in collapsedSections) collapsedSections - key else collapsedSections + key
        collapsedSections = next
        prefsStore.saveCollapsedSections(next)
    }

    fun setSectionCollapsed(key: String, collapse: Boolean) {
        val next = if (collapse) collapsedSections + key else collapsedSections - key
        collapsedSections = next
        prefsStore.saveCollapsedSections(next)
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
            snapshot = WorldStateClient.fetchWorldState(assetStore)
            completedTasks = prefsStore.getCompletedTasks(Instant.now().epochSecond)
            claimedKeys = prefsStore.getClaimedWeeklyVendors(Instant.now().epochSecond)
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

    // Active section keys for the currently visible sub-tab (drives global Collapse All / Expand All)
    val currentTabSectionKeys = remember(selectedSubTab, snapshot) {
        val data = snapshot
        when (selectedSubTab) {
            0 -> buildList {
                add("sec_cycles")
                if (data?.voidTrader != null) add("sec_void_trader")
            }
            1 -> listOf("sec_fissure_filters", "sec_fissure_list")
            2 -> buildList {
                if (data?.sortie != null) add("sec_sortie")
                if (data?.archonHunt != null) add("sec_archon")
                data?.archimedeas?.forEach { add("sec_arch_${it.kind}") }
                if (data?.circuit != null) add("sec_circuit")
                if (data?.calendar != null) add("sec_calendar")
                add("sec_events")
                add("sec_alerts")
                add("sec_kuva")
                add("sec_invasions")
            }
            else -> listOf("sec_weekly_vendors", "sec_coda_tenet")
        }
    }
    val allCurrentCollapsed = currentTabSectionKeys.isNotEmpty() &&
        currentTabSectionKeys.all { it in collapsedSections }

    Column(modifier = Modifier.fillMaxSize().padding(horizontal = 12.dp, vertical = 8.dp)) {
        // Top Toolbar: Title + Global Collapse/Expand All + Refresh
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    "实时世界状态",
                    style = MaterialTheme.typography.titleLarge,
                    color = OrokinGold,
                    fontWeight = FontWeight.Bold
                )
                Text(
                    snapshot?.sourceName ?: "加载中...",
                    style = MaterialTheme.typography.bodySmall,
                    color = TextSecondary
                )
            }
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(4.dp)
            ) {
                OutlinedButton(
                    onClick = {
                        val next = if (allCurrentCollapsed) {
                            collapsedSections - currentTabSectionKeys.toSet()
                        } else {
                            collapsedSections + currentTabSectionKeys.toSet()
                        }
                        collapsedSections = next
                        prefsStore.saveCollapsedSections(next)
                    },
                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                    modifier = Modifier.height(34.dp)
                ) {
                    Text(
                        if (allCurrentCollapsed) "▸ 全部展开" else "▾ 全部收起",
                        style = MaterialTheme.typography.labelMedium,
                        color = VoidCyan
                    )
                }
                IconButton(onClick = { refresh() }) {
                    Icon(Icons.Default.Refresh, contentDescription = "刷新", tint = VoidCyan)
                }
            }
        }

        val tabs = listOf("总览周期", "虚空裂缝", "周常/活动", "每周兑换")
        TabRow(selectedTabIndex = selectedSubTab, containerColor = ObsidianBg, contentColor = OrokinGold) {
            tabs.forEachIndexed { idx, title ->
                Tab(
                    selected = selectedSubTab == idx,
                    onClick = { selectedSubTab = idx },
                    text = { Text(title, maxLines = 1) }
                )
            }
        }

        Spacer(Modifier.height(8.dp))

        if (loading && snapshot == null) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(color = OrokinGold)
            }
            return
        }

        val data = snapshot ?: return

        when (selectedSubTab) {
            // ======================== 0. 总览周期 (含 >=600dp 平板双列网格) ========================
            0 -> BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
                val isWide = maxWidth >= 600.dp
                LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    item(key = "sec_cycles") {
                        CollapsibleSection(
                            title = "开放世界与星球时间周期 (${data.cycles.size})",
                            collapsed = "sec_cycles" in collapsedSections,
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
                                "已抵达 · ${vt.location} (${vt.inventoryCount}件)"
                            } else {
                                "下次到访：${vt.location}"
                            }
                            CollapsibleSection(
                                title = "虚空商人 (Baro Ki'Teer)",
                                collapsed = "sec_void_trader" in collapsedSections,
                                onToggle = { toggleSection("sec_void_trader") },
                                summaryText = if ("sec_void_trader" in collapsedSections) summary else null
                            ) {
                                if (vt.active) {
                                    Text("已抵达：${vt.location}（商品 ${vt.inventoryCount} 件）", color = EmeraldOk, fontWeight = FontWeight.SemiBold)
                                    Text("离开倒计时：${WorldStateClient.formatCountdown(vt.endEpochSec - nowEpoch)}", color = TextSecondary)
                                } else {
                                    Text("下次到访：${vt.location}", color = TextPrimary)
                                    Text("抵达倒计时：${WorldStateClient.formatCountdown(vt.startEpochSec - nowEpoch)}", color = VoidCyan, fontWeight = FontWeight.SemiBold)
                                }
                            }
                        }
                    }
                }
            }

            // ======================== 1. 虚空裂缝 (筛选栏默认折叠 + 摘要 + 重置) ========================
            1 -> {
                val modeLabels = listOf("全部", "普通", "钢铁", "风暴")
                val availableMissions = remember(data.fissures, selectedMissions) {
                    (CANONICAL_FISSURE_MISSIONS + data.fissures.map { it.missionType } + selectedMissions)
                        .filter { it.isNotBlank() }
                        .distinct()
                }
                val hasActiveFilters = fissureMode != 0 || selectedMissions.isNotEmpty() || fissureQuery.isNotBlank()
                val filterSummary = remember(fissureMode, selectedMissions, fissureQuery) {
                    buildList {
                        if (fissureMode != 0) add(modeLabels[fissureMode])
                        if (selectedMissions.isNotEmpty()) add(selectedMissions.sorted().joinToString(" · "))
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
                        f.missionType.lowercase().contains(q) || f.tier.lowercase().contains(q) ||
                        f.enemy.lowercase().contains(q)
                    modeOk && missionOk && qOk
                }

                LazyColumn(
                    modifier = Modifier.fillMaxSize(),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    item(key = "sec_fissure_filters") {
                        val filtersCollapsed = "sec_fissure_filters" in collapsedSections
                        CollapsibleSection(
                            title = "裂缝筛选条件",
                            collapsed = filtersCollapsed,
                            onToggle = { toggleSection("sec_fissure_filters") },
                            titleColor = VoidCyan,
                            summaryText = if (filtersCollapsed && hasActiveFilters) "已选: $filterSummary" else null,
                            trailingHeaderContent = {
                                if (hasActiveFilters) {
                                    TextButton(
                                        onClick = {
                                            fissureMode = 0
                                            selectedMissions = emptySet()
                                            fissureQuery = ""
                                        },
                                        contentPadding = PaddingValues(horizontal = 6.dp, vertical = 0.dp),
                                        modifier = Modifier.height(28.dp)
                                    ) {
                                        Text("[重置]", color = CrimsonAlert, style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold)
                                    }
                                }
                            }
                        ) {
                            Text("难度模式", style = MaterialTheme.typography.labelSmall, color = TextSecondary)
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

                            Text("任务类型多选 (${selectedMissions.size}/${availableMissions.size})", style = MaterialTheme.typography.labelSmall, color = TextSecondary)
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
                                        label = { Text(mType) }
                                    )
                                }
                            }

                            OutlinedTextField(
                                value = fissureQuery,
                                onValueChange = { fissureQuery = it },
                                placeholder = { Text("搜索纪元/任务/星球节点...") },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth()
                            )
                        }
                    }

                    item(key = "sec_fissure_list") {
                        CollapsibleSection(
                            title = "实时裂缝列表 (${filtered.size} / ${data.fissures.size})",
                            collapsed = "sec_fissure_list" in collapsedSections,
                            onToggle = { toggleSection("sec_fissure_list") }
                        ) {
                            if (filtered.isEmpty()) {
                                Text("当前筛选条件下暂无进行中的虚空裂缝。", color = TextSecondary, style = MaterialTheme.typography.bodySmall)
                            } else {
                                filtered.forEach { f ->
                                    Surface(
                                        color = SurfaceElevated,
                                        shape = RoundedCornerShape(8.dp),
                                        modifier = Modifier.fillMaxWidth()
                                    ) {
                                        Row(
                                            Modifier.fillMaxWidth().padding(10.dp),
                                            horizontalArrangement = Arrangement.SpaceBetween,
                                            verticalAlignment = Alignment.CenterVertically
                                        ) {
                                            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                                val tag = when {
                                                    f.isSteelPath -> "【钢铁】"
                                                    f.isStorm -> "【风暴】"
                                                    else -> ""
                                                }
                                                val factionKey = WorldStateClient.resolveFactionIconKey(f.enemy)
                                                Text("$tag${f.tier} · ${f.missionType}", fontWeight = FontWeight.Bold, color = OrokinGold)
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
                                                fontWeight = FontWeight.SemiBold
                                            )
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // ======================== 2. 周常 / 活动 (全局折叠 + ✓ 完成打卡 + 空项默认折叠) ========================
            2 -> {
                val nextWeeklyExp = WorldStateClient.computeNextWeeklyResetEpochSec(nowEpoch)
                LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    // 1. Sortie (每日突击)
                    data.sortie?.let { s ->
                        item(key = "sec_sortie") {
                            val taskKey = "sortie_${s.expiryEpochSec}"
                            val done = taskKey in completedTasks
                            val collapsed = done || ("sec_sortie" in collapsedSections)
                            CollapsibleSection(
                                title = "每日突击 · ${s.boss} (${s.faction})",
                                collapsed = collapsed,
                                onToggle = {
                                    if (done) toggleTaskCompletion(taskKey, "sec_sortie", s.expiryEpochSec)
                                    else toggleSection("sec_sortie")
                                },
                                dimmed = done,
                                trailingHeaderContent = {
                                    if (done) {
                                        CompactBadge("✓ 已完成", EmeraldOk)
                                    } else {
                                        Text(WorldStateClient.formatCountdown(s.expiryEpochSec - nowEpoch), color = VoidCyan, style = MaterialTheme.typography.labelSmall)
                                    }
                                    TaskCompleteButton(done = done) {
                                        toggleTaskCompletion(taskKey, "sec_sortie", s.expiryEpochSec)
                                    }
                                }
                            ) {
                                s.stages.forEachIndexed { idx, st ->
                                    Text("${idx + 1}. 【${st.missionType}】${st.node}", color = TextPrimary, fontWeight = FontWeight.SemiBold)
                                    if (st.modifier.isNotEmpty()) {
                                        Text("   要求/词条：${st.modifier}", style = MaterialTheme.typography.bodySmall, color = AmberWarn)
                                    }
                                }
                            }
                        }
                    }

                    // 2. Archon Hunt (每周执刑官猎杀)
                    data.archonHunt?.let { a ->
                        item(key = "sec_archon") {
                            val taskKey = "archon_${a.expiryEpochSec}"
                            val done = taskKey in completedTasks
                            val collapsed = done || ("sec_archon" in collapsedSections)
                            CollapsibleSection(
                                title = "执刑官猎杀 · ${a.boss}",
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
                                        CompactBadge("✓ 已完成", EmeraldOk)
                                    } else {
                                        Text(WorldStateClient.formatCountdown(a.expiryEpochSec - nowEpoch), color = VoidCyan, style = MaterialTheme.typography.labelSmall)
                                    }
                                    TaskCompleteButton(done = done) {
                                        toggleTaskCompletion(taskKey, "sec_archon", a.expiryEpochSec)
                                    }
                                }
                            ) {
                                a.stages.forEachIndexed { idx, st ->
                                    Text("${idx + 1}. 【${st.missionType}】${st.node}", color = TextPrimary)
                                }
                            }
                        }
                    }

                    // 3. Deep & Temporal Archimedea (深层科研 / 时光科研)
                    items(data.archimedeas, key = { "sec_arch_${it.kind}" }) { ar ->
                        val secKey = "sec_arch_${ar.kind}"
                        val taskKey = "arch_${ar.kind}_${ar.expiryEpochSec}"
                        val done = taskKey in completedTasks
                        val collapsed = done || (secKey in collapsedSections)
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
                                    CompactBadge("✓ 已完成", EmeraldOk)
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
                                        Text("阶段 ${idx + 1} · 任务类型：${st.missionTypeZh}", fontWeight = FontWeight.Bold, color = OrokinGold)
                                        st.deviation?.let { d ->
                                            Text("变异：${d.nameZh}", color = VoidCyan, style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
                                            if (d.descZh.isNotEmpty()) {
                                                Text("  ${d.descZh}", color = TextSecondary, style = MaterialTheme.typography.bodySmall)
                                            }
                                        }
                                        st.risks.forEach { rk ->
                                            val prefix = if (rk.isHard) "【精英风险】" else "【风险】"
                                            Text("$prefix${rk.nameZh}", color = if (rk.isHard) CrimsonAlert else AmberWarn, style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
                                            if (rk.descZh.isNotEmpty()) {
                                                Text("  ${rk.descZh}", color = TextSecondary, style = MaterialTheme.typography.bodySmall)
                                            }
                                        }
                                    }
                                }
                            }
                            if (ar.personalModifiers.isNotEmpty()) {
                                Text("个人限制条件：", fontWeight = FontWeight.Bold, color = AmberWarn, style = MaterialTheme.typography.bodySmall)
                                ar.personalModifiers.forEach { pm ->
                                    Text("• ${pm.nameZh}：${pm.descZh}", color = TextPrimary, style = MaterialTheme.typography.bodySmall)
                                }
                            }
                        }
                    }

                    // 4. Duviri Circuit (无尽回廊)
                    data.circuit?.let { cir ->
                        item(key = "sec_circuit") {
                            val taskKey = "circuit_${WorldStateClient.currentWeeklyResetKey(nowEpoch)}"
                            val done = taskKey in completedTasks
                            val collapsed = done || ("sec_circuit" in collapsedSections)
                            CollapsibleSection(
                                title = "无尽回廊 (The Circuit)",
                                collapsed = collapsed,
                                onToggle = {
                                    if (done) toggleTaskCompletion(taskKey, "sec_circuit", nextWeeklyExp)
                                    else toggleSection("sec_circuit")
                                },
                                dimmed = done,
                                trailingHeaderContent = {
                                    if (done) CompactBadge("✓ 已完成", EmeraldOk)
                                    TaskCompleteButton(done = done) {
                                        toggleTaskCompletion(taskKey, "sec_circuit", nextWeeklyExp)
                                    }
                                }
                            ) {
                                if (cir.normalFrames.isNotEmpty()) {
                                    Text("普通战甲 (3 选 1 · 按获取难度排序)", style = MaterialTheme.typography.bodySmall, color = VoidCyan)
                                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                        cir.normalFrames.forEachIndexed { idx, item ->
                                            val border = when (idx) {
                                                0 -> OrokinGold
                                                1 -> Color(0xFFC0C0C0)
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
                                    Text("钢铁灵化之源 (5 选 2 · 按热门度排序)", style = MaterialTheme.typography.bodySmall, color = PurpleRiven)
                                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                        cir.steelPathIncarnons.forEachIndexed { idx, item ->
                                            val border = when (idx) {
                                                0 -> PurpleRiven
                                                1 -> OrokinGold
                                                2 -> Color(0xFFC0C0C0)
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
                                                    Text(if (idx == 0) "首选推荐" else if (idx == 1) "强力推荐" else "可选", color = border, style = MaterialTheme.typography.labelSmall)
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // 5. 1999 Calendar (1999 日历)
                    data.calendar?.let { cal ->
                        item(key = "sec_calendar") {
                            val taskKey = "calendar_${WorldStateClient.currentWeeklyResetKey(nowEpoch)}"
                            val done = taskKey in completedTasks
                            val collapsed = done || ("sec_calendar" in collapsedSections)
                            CollapsibleSection(
                                title = "1999 日历 · ${cal.seasonZh} (${cal.yearIteration})",
                                collapsed = collapsed,
                                onToggle = {
                                    if (done) toggleTaskCompletion(taskKey, "sec_calendar", nextWeeklyExp)
                                    else toggleSection("sec_calendar")
                                },
                                titleColor = EmeraldOk,
                                dimmed = done,
                                trailingHeaderContent = {
                                    if (done) CompactBadge("✓ 已完成", EmeraldOk)
                                    TaskCompleteButton(done = done) {
                                        toggleTaskCompletion(taskKey, "sec_calendar", nextWeeklyExp)
                                    }
                                }
                            ) {
                                if (cal.days.isEmpty()) {
                                    Text("暂无日历节点数据", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                                } else {
                                    cal.days.forEach { d ->
                                        d.events.forEach { ev ->
                                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                                WorldStateAssetIcon(ev.iconAsset, 22.dp)
                                                Column {
                                                    Text(
                                                        "[${ev.eventType}] ${ev.titleZh}",
                                                        color = if (ev.eventType == "大奖奖励") OrokinGold else TextPrimary,
                                                        style = MaterialTheme.typography.bodySmall,
                                                        fontWeight = FontWeight.SemiBold
                                                    )
                                                    if (ev.descZh.isNotEmpty()) {
                                                        Text("  要求/效果：${ev.descZh}", color = TextSecondary, style = MaterialTheme.typography.labelSmall)
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // 6. Timed Events (限时活动 — 空数量默认自动折叠)
                    item(key = "sec_events") {
                        val isEmpty = data.events.isEmpty()
                        val collapsed = if (isEmpty) ("sec_events_force_open" !in collapsedSections) else ("sec_events" in collapsedSections)
                        CollapsibleSection(
                            title = "限时活动 (${data.events.size})",
                            collapsed = collapsed,
                            onToggle = {
                                if (isEmpty) toggleSection("sec_events_force_open") else toggleSection("sec_events")
                            }
                        ) {
                            if (isEmpty) {
                                Text("当前暂无限时活动。", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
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
                                                    Text("节点：${ev.nodeZh}", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                                                }
                                                if (ev.rewardsZh.isNotEmpty()) {
                                                    Text("奖励：${ev.rewardsZh}", style = MaterialTheme.typography.bodySmall, color = EmeraldOk)
                                                }
                                            }
                                            Text(WorldStateClient.formatCountdown(ev.expiryEpochSec - nowEpoch), color = VoidCyan, style = MaterialTheme.typography.labelSmall)
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // 7. Alerts (警报任务 — 空数量默认自动折叠)
                    item(key = "sec_alerts") {
                        val isEmpty = data.alerts.isEmpty()
                        val collapsed = if (isEmpty) ("sec_alerts_force_open" !in collapsedSections) else ("sec_alerts" in collapsedSections)
                        CollapsibleSection(
                            title = "警报任务 (${data.alerts.size})",
                            collapsed = collapsed,
                            onToggle = {
                                if (isEmpty) toggleSection("sec_alerts_force_open") else toggleSection("sec_alerts")
                            },
                            titleColor = EmeraldOk
                        ) {
                            if (isEmpty) {
                                Text("当前暂无警报任务。", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                            } else {
                                data.alerts.forEach { al ->
                                    Surface(color = SurfaceElevated, shape = RoundedCornerShape(8.dp), modifier = Modifier.fillMaxWidth()) {
                                        Row(Modifier.fillMaxWidth().padding(10.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                                            WorldStateAssetIcon(al.iconAsset, 30.dp)
                                            Column(Modifier.weight(1f)) {
                                                Text("${al.titleZh} · 【${al.missionTypeZh}】", fontWeight = FontWeight.Bold, color = TextPrimary)
                                                Text("节点：${al.nodeZh} (${al.factionZh})", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                                                Text("奖励：${al.rewardZh}", style = MaterialTheme.typography.bodySmall, color = OrokinGold, fontWeight = FontWeight.SemiBold)
                                            }
                                            Text(WorldStateClient.formatCountdown(al.expiryEpochSec - nowEpoch), color = VoidCyan, style = MaterialTheme.typography.labelSmall)
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // 8. Kuva Siphon / Flood (赤毒虹吸器 / 洪潮 — 空数量默认自动折叠)
                    item(key = "sec_kuva") {
                        val isEmpty = data.kuvaMissions.isEmpty()
                        val collapsed = if (isEmpty) ("sec_kuva_force_open" !in collapsedSections) else ("sec_kuva" in collapsedSections)
                        CollapsibleSection(
                            title = "赤毒虹吸器 / 洪潮 (${data.kuvaMissions.size})",
                            collapsed = collapsed,
                            onToggle = {
                                if (isEmpty) toggleSection("sec_kuva_force_open") else toggleSection("sec_kuva")
                            },
                            titleColor = CrimsonAlert,
                            leadingIcon = "kuva.png"
                        ) {
                            if (isEmpty) {
                                Text("当前暂无赤毒虹吸器 / 洪潮数据。", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                            } else {
                                data.kuvaMissions.forEach { km ->
                                    Surface(color = SurfaceElevated, shape = RoundedCornerShape(8.dp), modifier = Modifier.fillMaxWidth()) {
                                        Row(Modifier.fillMaxWidth().padding(10.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                                            WorldStateAssetIcon("kuva.png", 26.dp)
                                            Column(Modifier.weight(1f)) {
                                                val tag = if (km.isFlood) "【赤毒洪潮】" else "【赤毒虹吸器】"
                                                Text("$tag${km.missionTypeZh}", fontWeight = FontWeight.Bold, color = if (km.isFlood) CrimsonAlert else OrokinGold)
                                                Text("${km.nodeZh} · ${km.factionZh}", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                                            }
                                            Text(WorldStateClient.formatCountdown(km.expiryEpochSec - nowEpoch), color = VoidCyan, style = MaterialTheme.typography.labelSmall)
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // 9. Invasions (进行中入侵 — 支持整体折叠 + 单项 ✓ 完成打卡)
                    item(key = "sec_invasions") {
                        val isEmpty = data.invasions.isEmpty()
                        val collapsed = if (isEmpty) ("sec_invasions_force_open" !in collapsedSections) else ("sec_invasions" in collapsedSections)
                        CollapsibleSection(
                            title = "进行中入侵 (${data.invasions.size})",
                            collapsed = collapsed,
                            onToggle = {
                                if (isEmpty) toggleSection("sec_invasions_force_open") else toggleSection("sec_invasions")
                            },
                            titleColor = VoidCyan
                        ) {
                            if (isEmpty) {
                                Text("当前暂无进行中的入侵任务。", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                            } else {
                                data.invasions.forEach { inv ->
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
                                                    if (invDone) CompactBadge("✓ 已完成", EmeraldOk)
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
                                                    Text("攻(${inv.attackerFactionZh})：${inv.attackerRewardZh.ifEmpty { "无" }}", style = MaterialTheme.typography.bodySmall, color = OrokinGold, modifier = Modifier.weight(1f))
                                                }
                                                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                                    WorldStateAssetIcon(inv.defenderIcon, 22.dp)
                                                    Text("守(${inv.defenderFactionZh})：${inv.defenderRewardZh.ifEmpty { "无" }}", style = MaterialTheme.typography.bodySmall, color = EmeraldOk, modifier = Modifier.weight(1f))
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

                LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    // Section 1: Weekly-Limited Vendor Exchanges
                    item(key = "sec_weekly_vendors") {
                        CollapsibleSection(
                            title = "每周限购兑换 (待换 $remainingCount/${allWeeklyItems.size})",
                            collapsed = "sec_weekly_vendors" in collapsedSections,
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
                                            "下周一刷新：${WorldStateClient.formatWeeklyResetCountdown(nextResetRemaining)}",
                                            color = VoidCyan,
                                            fontWeight = FontWeight.SemiBold,
                                            style = MaterialTheme.typography.bodySmall,
                                            modifier = Modifier.align(Alignment.CenterVertically)
                                        )
                                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                            OutlinedButton(
                                                onClick = { showClaimedVendors = !showClaimedVendors },
                                                contentPadding = PaddingValues(horizontal = 10.dp, vertical = 2.dp),
                                                modifier = Modifier.height(32.dp)
                                            ) {
                                                Text(
                                                    if (showClaimedVendors) "隐藏已兑换 ($claimedCount)" else "显示已兑换 ($claimedCount)",
                                                    style = MaterialTheme.typography.labelSmall,
                                                    color = TextPrimary
                                                )
                                            }
                                            if (claimedCount > 0) {
                                                OutlinedButton(
                                                    onClick = { claimedKeys = prefsStore.resetAllWeeklyVendorClaims(nowEpoch) },
                                                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 2.dp),
                                                    modifier = Modifier.height(32.dp)
                                                ) {
                                                    Text("↺ 全部恢复", style = MaterialTheme.typography.labelSmall, color = AmberWarn)
                                                }
                                            }
                                        }
                                    }
                                    Text(
                                        "点击任意兑换项右侧「✓ 已兑换」即可立即隐藏，下周一 00:00 UTC 自动清空恢复；误点可点上方「显示已兑换」找回。",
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
                                                Text("言录使", fontWeight = FontWeight.Bold, color = OrokinGold)
                                                CompactBadge("未更新", Color(0xFF475569))
                                            }
                                            Text("双衍王境 / 居住舱", style = MaterialTheme.typography.labelSmall, color = TextSecondary)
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
                                                    horizontalArrangement = Arrangement.SpaceBetween,
                                                    verticalAlignment = Alignment.CenterVertically
                                                ) {
                                                    Text(first.vendorZh, fontWeight = FontWeight.Bold, color = OrokinGold)
                                                    Text(first.locationZh, style = MaterialTheme.typography.labelSmall, color = TextSecondary)
                                                }

                                                shown.forEach { item ->
                                                    val isDone = item.key in claimedKeys
                                                    Surface(
                                                        color = if (isDone) ObsidianBg else SurfaceCard,
                                                        shape = RoundedCornerShape(8.dp),
                                                        modifier = Modifier.fillMaxWidth()
                                                    ) {
                                                        Row(
                                                            Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 6.dp),
                                                            verticalAlignment = Alignment.CenterVertically,
                                                            horizontalArrangement = Arrangement.spacedBy(8.dp)
                                                        ) {
                                                            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                                                                Row(
                                                                    verticalAlignment = Alignment.CenterVertically,
                                                                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                                                                ) {
                                                                    CompactBadge(
                                                                        text = item.limitZh,
                                                                        bgColor = if (isDone) Color(0xFF475569) else Color(0xFF7C3AED),
                                                                        fgColor = if (isDone) Color(0xFFCBD5E1) else Color.White
                                                                    )
                                                                    WorldStateAssetIcon(item.iconAsset, 24.dp)
                                                                    Text(
                                                                        text = item.itemZh,
                                                                        color = if (isDone) TextSecondary else TextPrimary,
                                                                        fontWeight = FontWeight.SemiBold,
                                                                        style = MaterialTheme.typography.bodyMedium,
                                                                        textDecoration = if (isDone) TextDecoration.LineThrough else TextDecoration.None,
                                                                        modifier = Modifier.weight(1f)
                                                                    )
                                                                }
                                                                Text(
                                                                    text = "兑换消耗：${item.costZh}",
                                                                    color = TextSecondary,
                                                                    style = MaterialTheme.typography.labelSmall
                                                                )
                                                            }
                                                            if (isDone) {
                                                                OutlinedButton(
                                                                    onClick = { claimedKeys = prefsStore.unmarkWeeklyVendorClaimed(item.key, nowEpoch) },
                                                                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 2.dp),
                                                                    modifier = Modifier.height(32.dp)
                                                                ) {
                                                                    Text("↩ 恢复", style = MaterialTheme.typography.labelSmall, color = VoidCyan)
                                                                }
                                                            } else {
                                                                FilledTonalButton(
                                                                    onClick = { claimedKeys = prefsStore.markWeeklyVendorClaimed(item.key, nowEpoch) },
                                                                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 2.dp),
                                                                    modifier = Modifier.height(32.dp)
                                                                ) {
                                                                    Text("✓ 已兑换", style = MaterialTheme.typography.labelSmall, color = EmeraldOk, fontWeight = FontWeight.Bold)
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

                            if (visibleVendorCards == 0) {
                                Surface(
                                    color = SurfaceElevated,
                                    shape = RoundedCornerShape(10.dp),
                                    border = BorderStroke(1.dp, EmeraldOk),
                                    modifier = Modifier.fillMaxWidth()
                                ) {
                                    Text(
                                        "本周全部限购兑换均已完成！将于下周一 00:00 UTC 自动刷新并恢复显示。",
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
                            title = "终幕武器 & 信条武器 (当前属性 %)",
                            collapsed = "sec_coda_tenet" in collapsedSections,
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

@Composable
private fun CycleItemCard(cy: CycleStatus, nowEpoch: Long, modifier: Modifier = Modifier) {
    Surface(
        color = SurfaceElevated,
        shape = RoundedCornerShape(10.dp),
        modifier = modifier
    ) {
        Column(Modifier.fillMaxWidth().padding(12.dp)) {
            Row(
                Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    WorldStateAssetIcon(cy.iconAsset, 22.dp)
                    Text(cy.titleZh, fontWeight = FontWeight.SemiBold, color = TextPrimary)
                }
                Text(
                    cy.stateZh,
                    color = if (cy.isHighlight) OrokinGold else VoidCyan,
                    fontWeight = FontWeight.Bold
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
                "剩余 ${WorldStateClient.formatCountdown(cy.remainingSec(nowEpoch))}",
                style = MaterialTheme.typography.bodySmall,
                color = TextSecondary
            )
        }
    }
}

@Composable
private fun TaskCompleteButton(done: Boolean, onClick: () -> Unit) {
    TextButton(
        onClick = onClick,
        contentPadding = PaddingValues(horizontal = 6.dp, vertical = 0.dp),
        modifier = Modifier.height(28.dp)
    ) {
        Text(
            text = if (done) "↩ 恢复" else "✓ 完成",
            color = if (done) TextSecondary else EmeraldOk,
            style = MaterialTheme.typography.labelMedium,
            fontWeight = FontWeight.Bold
        )
    }
}

@Composable
private fun ValenceShopCard(rot: ValenceShopRotation, nowEpoch: Long) {
    Surface(
        color = SurfaceElevated,
        shape = RoundedCornerShape(10.dp),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(Modifier.fillMaxWidth().padding(10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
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
                    Text(
                        rot.vendorZh,
                        fontWeight = FontWeight.Bold,
                        color = if (rot.shopKey == "coda") PurpleRiven else VoidCyan,
                        style = MaterialTheme.typography.bodyMedium,
                        modifier = Modifier.weight(1f, fill = false)
                    )
                    if (rot.batchLabelZh.isNotEmpty()) {
                        CompactBadge(rot.batchLabelZh, Color(0xFF7C3AED))
                    }
                }
                Text(
                    "轮换：${WorldStateClient.formatCountdown(rot.expiryEpochSec - nowEpoch)}",
                    color = TextSecondary,
                    style = MaterialTheme.typography.labelSmall
                )
            }

            if (!rot.hasLivePct) {
                Text(
                    "暂未获取到 Wiki 实时属性 %，以下为当前 4 天周期固定轮换武器：",
                    color = TextSecondary,
                    style = MaterialTheme.typography.labelSmall
                )
            }

            rot.weapons.forEach { w ->
                val pct = w.bonusPct
                val isMax = pct != null && pct >= 60.0
                val isHigh = pct != null && pct >= 50.0 && !isMax
                val border = when {
                    isMax -> BorderStroke(2.dp, Color(0xFFE879F9))
                    isHigh -> BorderStroke(1.5.dp, OrokinGold)
                    else -> null
                }
                val bg = when {
                    isMax -> Color(0x2AE879F9)
                    isHigh -> Color(0x22F5C542)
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
                            color = if (isMax) Color(0xFFF5D0FE) else if (isHigh) OrokinGold else TextPrimary,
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
                                val pctLabel = if (isMax) "${"%.1f".format(pct)}% 满值" else "${"%.1f".format(pct)}%"
                                CompactBadge(
                                    text = pctLabel,
                                    bgColor = when {
                                        isMax -> Color(0xFFC026D3)
                                        isHigh -> OrokinGold
                                        else -> Color(0xFF334155)
                                    },
                                    fgColor = if (isHigh) Color(0xFF0B0F19) else Color.White
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}
