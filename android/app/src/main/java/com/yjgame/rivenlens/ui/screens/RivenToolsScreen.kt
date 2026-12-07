package com.yjgame.rivenlens.ui.screens

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.OpenInNew
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.yjgame.rivenlens.core.BuildOptimizer
import com.yjgame.rivenlens.core.PrimePriceMatcher
import com.yjgame.rivenlens.core.RivenEvaluator
import com.yjgame.rivenlens.core.RivenStatInput
import com.yjgame.rivenlens.core.Top10MarketSummary
import com.yjgame.rivenlens.core.WmOrdersClient
import com.yjgame.rivenlens.data.AssetDataStore
import com.yjgame.rivenlens.data.RivenWeaponInfo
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
    importedStats: List<RivenStatInput> = emptyList()
) {
    var subTab by remember { mutableIntStateOf(if (importedWeaponName != null) 1 else 0) }
    val tabs = listOf("查价数据库", "紫卡估值", "配装优化")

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
            subTab = 1
        }
    }

    Column(Modifier.fillMaxSize().padding(horizontal = 12.dp, vertical = 8.dp)) {
        Text("查价 · 紫卡估值 · 本地配装", style = MaterialTheme.typography.titleLarge, color = OrokinGold, fontWeight = FontWeight.Bold)
        TabRow(selectedTabIndex = subTab, containerColor = ObsidianBg, contentColor = OrokinGold) {
            tabs.forEachIndexed { i, title ->
                Tab(selected = subTab == i, onClick = { subTab = i }, text = { Text(title) })
            }
        }
        Spacer(Modifier.height(8.dp))

        when (subTab) {
            0 -> PriceDatabaseSubTab(primeMatcher, wmOrdersClient)
            1 -> RivenCalculatorSubTab(
                assetStore = assetStore,
                evaluator = evaluator,
                weapon = selectedWeapon,
                onWeaponChange = { selectedWeapon = it },
                rank = rivenRank,
                onRankChange = { rivenRank = it },
                stats = currentStats,
                onStatsChange = { currentStats = it },
                onGoOptimizer = { subTab = 2 }
            )
            2 -> BuildOptimizerSubTab(
                buildOptimizer = buildOptimizer,
                weapon = selectedWeapon,
                onWeaponChange = { selectedWeapon = it },
                stats = currentStats
            )
        }
    }
}

@Composable
private fun PriceDatabaseSubTab(primeMatcher: PrimePriceMatcher, wmOrdersClient: WmOrdersClient) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var query by remember { mutableStateOf("") }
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
            if (summary != null && summary.orders.isNotEmpty()) {
                expandedSlugs = expandedSlugs + slug
            }
            loadingSlugs = loadingSlugs - slug
        }
    }

    fun copyWhisper(sellerName: String, enItemName: String, platinum: Int) {
        val cmd = WmOrdersClient.buildWhisperCommand(sellerName, enItemName, platinum)
        val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText("WM Whisper", cmd))
        Toast.makeText(context, "已复制私聊：$sellerName (${platinum}p)", Toast.LENGTH_SHORT).show()
    }

    Column(Modifier.fillMaxSize()) {
        OutlinedTextField(
            value = query,
            onValueChange = { query = it },
            placeholder = { Text("搜索 Prime 部件或 3,893 条 WM 物品 (中/英)...") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth()
        )
        Spacer(Modifier.height(8.dp))

        LazyColumn(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            if (primeResults.isNotEmpty()) {
                item { Text("Prime 部件 (${primeResults.size})", color = OrokinGold, fontWeight = FontWeight.Bold) }
                items(primeResults, key = { "p_${it.slug}" }) { item ->
                    val isLoading = item.slug in loadingSlugs
                    val isQueried = item.slug in queriedSlugs
                    val summary = liveSummaries[item.slug]
                    val isExpanded = item.slug in expandedSlugs
                    Card(colors = CardDefaults.cardColors(containerColor = SurfaceCard)) {
                        Column(Modifier.fillMaxWidth().padding(10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Row(
                                Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Column(Modifier.weight(1f)) {
                                    val vault = if (item.vaulted) " [入库]" else ""
                                    Text("${item.zhName}$vault", fontWeight = FontWeight.SemiBold, color = TextPrimary)
                                    Text(item.enName, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                                }
                                Column(horizontalAlignment = Alignment.End) {
                                    Text("${"%.1f".format(item.platPrice)} 白金", color = OrokinGold, fontWeight = FontWeight.Bold)
                                    Text("${item.ducats} 杜卡 · 量 ${item.volume}", style = MaterialTheme.typography.labelSmall, color = VoidCyan)
                                    TextButton(
                                        onClick = { queryLivePrice(item.slug) },
                                        enabled = !isLoading,
                                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 0.dp),
                                        modifier = Modifier.height(30.dp)
                                    ) {
                                        Text(if (isLoading) "查询中..." else "查实时价", style = MaterialTheme.typography.labelSmall)
                                    }
                                }
                            }
                            if (isQueried) {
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
                item { Text("WM 全量词典 (${wmResults.size})", color = VoidCyan, fontWeight = FontWeight.Bold) }
                items(wmResults, key = { "w_${it.slug}" }) { item ->
                    val isLoading = item.slug in loadingSlugs
                    val isQueried = item.slug in queriedSlugs
                    val summary = liveSummaries[item.slug]
                    val isExpanded = item.slug in expandedSlugs
                    Card(colors = CardDefaults.cardColors(containerColor = SurfaceCard)) {
                        Column(Modifier.fillMaxWidth().padding(10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Row(
                                Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Column(Modifier.weight(1f)) {
                                    Text(item.zhName.ifEmpty { item.enName }, fontWeight = FontWeight.SemiBold)
                                    Text(item.enName, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                                }
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    TextButton(
                                        onClick = { queryLivePrice(item.slug) },
                                        enabled = !isLoading
                                    ) { Text(if (isLoading) "查询中..." else "查价") }
                                    IconButton(onClick = {
                                        context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://warframe.market/items/${item.slug}")))
                                    }) {
                                        Icon(Icons.AutoMirrored.Filled.OpenInNew, contentDescription = null, tint = VoidCyan)
                                    }
                                }
                            }
                            if (isQueried) {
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
        Text("暂无在线 (ingame) 卖单", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        return
    }
    Surface(
        color = SurfaceElevated,
        shape = RoundedCornerShape(8.dp),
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
                    "实时在线最低 ${summary.minPrice}p · Top${summary.sampleCount}均 ${"%.1f".format(summary.avgPrice)}p",
                    style = MaterialTheme.typography.bodySmall,
                    color = EmeraldOk,
                    fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.weight(1f)
                )
                Text(
                    if (expanded) "[▼ 收起前${summary.orders.size}低价]" else "[▶ 展开前${summary.orders.size}低价]",
                    style = MaterialTheme.typography.labelSmall,
                    color = VoidCyan,
                    fontWeight = FontWeight.Bold
                )
            }
            if (expanded) {
                HorizontalDivider(color = ObsidianBg, thickness = 1.dp)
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
                            FilledTonalButton(
                                onClick = { onCopyWhisper(order.ingameName, order.platinum) },
                                contentPadding = PaddingValues(horizontal = 8.dp, vertical = 0.dp),
                                modifier = Modifier.height(28.dp)
                            ) {
                                Text("复制私聊", style = MaterialTheme.typography.labelSmall, color = VoidCyan)
                            }
                        }
                    }
                    Text(
                        "指令格式：/w <卖家> Hi! I want to buy: \"$enItemName\" for <价> platinum. (warframe.market)",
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
    onGoOptimizer: () -> Unit
) {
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

    LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item {
            OutlinedTextField(
                value = weaponQuery,
                onValueChange = { weaponQuery = it },
                placeholder = { Text("搜索武器（当前：${curWeapon.zhName} · 倾向 ${"%.2f".format(curWeapon.disposition)}）") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )
            if (weaponQuery.isNotBlank()) {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.padding(top = 4.dp)) {
                    matchedWeapons.take(4).forEach { w ->
                        SuggestionChip(
                            onClick = {
                                onWeaponChange(w)
                                weaponQuery = ""
                            },
                            label = { Text(w.zhName) }
                        )
                    }
                }
            }
        }

        item {
            Card(colors = CardDefaults.cardColors(containerColor = SurfaceCard)) {
                Column(Modifier.fillMaxWidth().padding(12.dp)) {
                    Text(evalResult.summaryText, color = OrokinGold, fontWeight = FontWeight.Bold)
                    Spacer(Modifier.height(4.dp))
                    Text("紫卡等级：$rank / 8（按 (等级+1)/9 动态折算上下限）", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                    Slider(
                        value = rank.toFloat(),
                        onValueChange = { onRankChange(it.roundToInt()) },
                        valueRange = 0f..8f,
                        steps = 7
                    )
                    evalResult.recommendedTier?.let { tier ->
                        Text("推荐正词条：${tier.positives.joinToString(" / ")}", style = MaterialTheme.typography.bodySmall, color = EmeraldOk)
                        if (tier.negatives.isNotEmpty()) {
                            Text("推荐负词条：${tier.negatives.joinToString(" / ")}", style = MaterialTheme.typography.bodySmall, color = VoidCyan)
                        }
                    }
                }
            }
        }

        item {
            Card(colors = CardDefaults.cardColors(containerColor = SurfaceCard)) {
                Column(Modifier.fillMaxWidth().padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("添加词条 (最多 3 正 1 负)", fontWeight = FontWeight.SemiBold)
                    val curAttr = classAttrs.getOrNull(selectedAttrIdx)
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        OutlinedButton(onClick = {
                            if (classAttrs.isNotEmpty()) selectedAttrIdx = (selectedAttrIdx + 1) % classAttrs.size
                        }) {
                            Text(curAttr?.zhName ?: "选择词条")
                        }
                        OutlinedTextField(
                            value = valInput,
                            onValueChange = { valInput = it },
                            label = { Text("数值") },
                            singleLine = true,
                            modifier = Modifier.width(90.dp)
                        )
                        FilterChip(selected = isNegInput, onClick = { isNegInput = !isNegInput }, label = { Text(if (isNegInput) "负" else "正") })
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(onClick = {
                            val num = valInput.toDoubleOrNull() ?: return@Button
                            val attr = curAttr ?: return@Button
                            if (stats.size < 4) {
                                val signed = if (isNegInput) -kotlin.math.abs(num) else kotlin.math.abs(num)
                                onStatsChange(stats + RivenStatInput(attr.slug, attr.zhName, signed, isNegInput))
                            }
                        }) { Text("添加词条") }
                        OutlinedButton(onClick = { onStatsChange(emptyList()) }) { Text("清空") }
                        Button(onClick = onGoOptimizer) { Text("去配装优化") }
                    }
                }
            }
        }

        if (evalResult.statResults.isNotEmpty()) {
            item {
                Card(colors = CardDefaults.cardColors(containerColor = SurfaceElevated)) {
                    Column(Modifier.fillMaxWidth().padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text(
                            "综合评级：${evalResult.overallGrade} 级 (${evalResult.overallScore.roundToInt()} 分)",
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
                                "  理论区间：${RivenEvaluator.formatStatRange(r)}",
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
private fun BuildOptimizerSubTab(
    buildOptimizer: BuildOptimizer,
    weapon: RivenWeaponInfo?,
    onWeaponChange: (RivenWeaponInfo) -> Unit,
    stats: List<RivenStatInput>
) {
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

    LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item {
            Card(colors = CardDefaults.cardColors(containerColor = SurfaceCard)) {
                Column(Modifier.fillMaxWidth().padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("选择武器（仅展示具备完整白值的 ${supportedWeapons.size} 把武器）", style = MaterialTheme.typography.labelMedium, color = VoidCyan)
                    LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        items(categories) { cat ->
                            FilterChip(
                                selected = selectedCategory == cat,
                                onClick = { selectedCategory = cat },
                                label = { Text(cat) }
                            )
                        }
                    }
                    OutlinedTextField(
                        value = weaponQuery,
                        onValueChange = { weaponQuery = it },
                        placeholder = { Text("搜索武器（当前：${curWeapon.zhName} · ${buildOptimizer.weaponCategoryLabel(curWeapon)}）") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    if (weaponQuery.isNotBlank() || selectedCategory != "全部") {
                        LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            items(filteredWeapons.take(16), key = { it.slug.ifBlank { it.zhName } }) { w ->
                                val isCur = w.slug == curWeapon.slug && w.zhName == curWeapon.zhName
                                FilterChip(
                                    selected = isCur,
                                    onClick = {
                                        onWeaponChange(w)
                                        weaponQuery = ""
                                    },
                                    label = { Text(w.zhName) }
                                )
                            }
                        }
                        if (filteredWeapons.isEmpty()) {
                            Text("无匹配的可用配装武器（已过滤无白值条目）", style = MaterialTheme.typography.labelSmall, color = AmberWarn)
                        }
                    }
                }
            }
        }

        item {
            Card(colors = CardDefaults.cardColors(containerColor = SurfaceCard)) {
                Column(Modifier.fillMaxWidth().padding(12.dp)) {
                    Text("${curWeapon.zhName} · 避稀释 7 卡 + 赋能推荐", fontWeight = FontWeight.Bold, color = OrokinGold)
                    Text("预估 DPS 倍率：${"%.2f".format(rec.estimatedDpsMultiplier)}x", color = EmeraldOk, fontWeight = FontWeight.SemiBold)
                    if (supportsValence) {
                        Spacer(Modifier.height(6.dp))
                        Text(
                            "效价加成（赤毒/信条/终幕）：${valencePct.roundToInt()}%（范围 25% ~ 60%）",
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
                    Spacer(Modifier.height(6.dp))
                    Button(
                        onClick = {
                            context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(rec.wfsimShareUrl)))
                        },
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Icon(Icons.AutoMirrored.Filled.OpenInNew, contentDescription = null)
                        Spacer(Modifier.width(6.dp))
                        Text("一键导入 WFSim (wfsim.app)")
                    }
                }
            }
        }

        rec.selectedArcane?.let { arc ->
            item {
                Card(colors = CardDefaults.cardColors(containerColor = SurfaceElevated)) {
                    Column(Modifier.fillMaxWidth().padding(12.dp)) {
                        Text("推荐武器赋能", style = MaterialTheme.typography.labelMedium, color = VoidCyan)
                        Text("${arc.nameZh} (${arc.nameEn})", fontWeight = FontWeight.Bold, color = OrokinGold)
                    }
                }
            }
        }

        item { Text("推荐 7 张 Mod（第 8 槽为当前紫卡）", color = VoidCyan, fontWeight = FontWeight.Bold) }
        items(rec.selectedMods, key = { it.id }) { mod ->
            Card(colors = CardDefaults.cardColors(containerColor = SurfaceCard)) {
                Row(
                    Modifier.fillMaxWidth().padding(10.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column {
                        Text(mod.nameZh, fontWeight = FontWeight.SemiBold, color = TextPrimary)
                        Text(mod.nameEn, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                    }
                    if (mod.exclusiveGroup.isNotEmpty()) {
                        Text(mod.exclusiveGroup, style = MaterialTheme.typography.labelSmall, color = OrokinGold)
                    }
                }
            }
        }
    }
}
