package com.yjgame.rivenlens.ui.screens

import android.content.res.Configuration
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.itemsIndexed as gridItemsIndexed
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Star
import androidx.compose.material.icons.outlined.StarBorder
import androidx.compose.material3.*
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.yjgame.rivenlens.core.ArbitrationClient
import com.yjgame.rivenlens.core.ArbitrationScheduleResult
import com.yjgame.rivenlens.core.ArbitrationSlot
import com.yjgame.rivenlens.core.WorldStateClient
import com.yjgame.rivenlens.data.PrefsStore
import com.yjgame.rivenlens.ui.i18n.tr
import com.yjgame.rivenlens.ui.theme.*
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ArbitrationScreen(client: ArbitrationClient) {
    val context = LocalContext.current
    val prefs = remember(context) { PrefsStore(context) }
    val scope = rememberCoroutineScope()
    var result by remember { mutableStateOf<ArbitrationScheduleResult?>(null) }
    var loading by remember { mutableStateOf(true) }
    var errorMsg by remember { mutableStateOf<String?>(null) }
    var tierFilter by remember { mutableStateOf("ALL") }
    var favoritesOnly by remember { mutableStateOf(false) }
    var favoriteNodes by remember { mutableStateOf(prefs.favoriteArbitrationNodes) }
    var nowEpoch by remember { mutableLongStateOf(Instant.now().epochSecond) }

    fun refresh() {
        scope.launch {
            loading = true
            errorMsg = null
            try {
                result = client.fetchUpcoming(hoursAhead = 24)
            } catch (e: Exception) {
                errorMsg = e.message ?: tr("拉取仲裁数据失败", "Failed to fetch arbitration data")
            } finally {
                loading = false
            }
        }
    }

    LaunchedEffect(Unit) { refresh() }
    LaunchedEffect(Unit) {
        while (true) {
            delay(1000L)
            nowEpoch = Instant.now().epochSecond
        }
    }

    val timeFmt = remember { DateTimeFormatter.ofPattern("HH:mm").withZone(ZoneId.systemDefault()) }
    val isCompactHeight = LocalConfiguration.current.let {
        it.orientation == Configuration.ORIENTATION_LANDSCAPE || it.screenHeightDp < 500
    }
    val tierOptions = listOf(
        "ALL" to tr("全部", "All"),
        "S" to tr("S 级", "Tier S"),
        "A" to tr("A 级", "Tier A"),
        "B" to tr("B 级", "Tier B"),
        "C" to tr("C 级", "Tier C"),
        "D" to tr("D 级", "Tier D")
    )
    fun isSlotFav(slot: ArbitrationSlot): Boolean {
        val code = slot.nodeCode
        return code in favoriteNodes || slot.meta.nodeZh in favoriteNodes
    }
    val slots = result?.slots.orEmpty().filter { slot ->
        val tierOk = tierFilter == "ALL" || slot.meta.tier == tierFilter
        val favOk = !favoritesOnly || isSlotFav(slot)
        tierOk && favOk
    }
    val alignedNow = nowEpoch + (result?.clockOffsetSec ?: 0L)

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
                        tr("仲裁", "Arby"),
                        style = MaterialTheme.typography.titleMedium,
                        color = OrokinGold,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1,
                        softWrap = false
                    )
                    Row(
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier
                            .weight(1f)
                            .horizontalScroll(rememberScrollState())
                    ) {
                        FilterChip(
                            selected = favoritesOnly,
                            onClick = { favoritesOnly = !favoritesOnly },
                            modifier = Modifier.heightIn(min = 30.dp),
                            colors = FilterChipDefaults.filterChipColors(
                                selectedContainerColor = OrokinGold,
                                selectedLabelColor = OnAccentText,
                                containerColor = SurfaceElevated,
                                labelColor = TextPrimary
                            ),
                            border = FilterChipDefaults.filterChipBorder(
                                enabled = true,
                                selected = favoritesOnly,
                                borderColor = BorderInk,
                                selectedBorderColor = OrokinGold
                            ),
                            label = {
                                Text(
                                    text = tr("★ 仅收藏", "★ Favs"),
                                    maxLines = 1,
                                    softWrap = false,
                                    style = MaterialTheme.typography.labelMedium
                                )
                            }
                        )
                        tierOptions.forEach { (k, label) ->
                            val isSelected = tierFilter == k
                            FilterChip(
                                selected = isSelected,
                                onClick = { tierFilter = k },
                                modifier = Modifier.heightIn(min = 30.dp),
                                colors = FilterChipDefaults.filterChipColors(
                                    selectedContainerColor = OrokinGold,
                                    selectedLabelColor = OnAccentText,
                                    containerColor = SurfaceElevated,
                                    labelColor = TextPrimary
                                ),
                                border = FilterChipDefaults.filterChipBorder(
                                    enabled = true,
                                    selected = isSelected,
                                    borderColor = BorderInk,
                                    selectedBorderColor = OrokinGold
                                ),
                                label = {
                                    Text(
                                        text = label,
                                        maxLines = 1,
                                        softWrap = false,
                                        style = MaterialTheme.typography.labelMedium
                                    )
                                }
                            )
                        }
                    }
                }
            }
            HorizontalDivider(color = BorderInk)

            errorMsg?.let {
                Text(
                    tr("加载失败：$it", "Load failed: $it"),
                    color = CrimsonAlert,
                    style = MaterialTheme.typography.bodySmall,
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp)
                )
            }

            PullToRefreshBox(
                isRefreshing = loading,
                onRefresh = { refresh() },
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth()
                    .padding(horizontal = 10.dp, vertical = 6.dp)
            ) {
                if (loading && result == null) {
                    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                        CircularProgressIndicator(color = OrokinGold)
                    }
                } else {
                    LazyVerticalGrid(
                        columns = GridCells.Fixed(2),
                        modifier = Modifier.fillMaxSize(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                        contentPadding = PaddingValues(bottom = 8.dp)
                    ) {
                        gridItemsIndexed(slots) { idx, slot ->
                            ArbitrationSlotCard(
                                idx = idx,
                                slot = slot,
                                alignedNow = alignedNow,
                                timeFmt = timeFmt,
                                compact = true,
                                isFavorite = isSlotFav(slot),
                                onToggleFavorite = {
                                    favoriteNodes = prefs.toggleFavoriteArbitration(slot.nodeCode)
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
        val offset = result?.clockOffsetSec ?: 0L
        Text(
            tr(
                "共 ${slots.size} 个时段 · 88 节点评级 · 时差 ${offset}s",
                "${slots.size} slots · 88 nodes · offset ${offset}s"
            ),
            style = MaterialTheme.typography.labelSmall,
            color = TextSecondary,
            maxLines = 1,
            softWrap = false,
            modifier = Modifier.padding(top = 4.dp, bottom = 4.dp)
        )

        errorMsg?.let {
            Text(tr("加载失败：$it", "Load failed: $it"), color = CrimsonAlert, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(bottom = 4.dp))
        }

        PullToRefreshBox(
            isRefreshing = loading,
            onRefresh = { refresh() },
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
        ) {
            if (loading && result == null) {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(color = OrokinGold)
                }
            } else {
                LazyColumn(
                    modifier = Modifier.fillMaxSize(),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                    contentPadding = PaddingValues(bottom = 8.dp)
                ) {
                    itemsIndexed(slots) { idx, slot ->
                        ArbitrationSlotCard(
                            idx = idx,
                            slot = slot,
                            alignedNow = alignedNow,
                            timeFmt = timeFmt,
                            compact = false,
                            isFavorite = isSlotFav(slot),
                            onToggleFavorite = {
                                favoriteNodes = prefs.toggleFavoriteArbitration(slot.nodeCode)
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
            Row(
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState())
                    .padding(horizontal = 8.dp, vertical = 6.dp)
            ) {
                FilterChip(
                    selected = favoritesOnly,
                    onClick = { favoritesOnly = !favoritesOnly },
                    modifier = Modifier.heightIn(min = 34.dp),
                    colors = FilterChipDefaults.filterChipColors(
                        selectedContainerColor = OrokinGold,
                        selectedLabelColor = OnAccentText,
                        containerColor = SurfaceElevated,
                        labelColor = TextPrimary
                    ),
                    border = FilterChipDefaults.filterChipBorder(
                        enabled = true,
                        selected = favoritesOnly,
                        borderColor = BorderInk,
                        selectedBorderColor = OrokinGold
                    ),
                    label = {
                        Text(
                            text = tr("★ 仅收藏", "★ Favs"),
                            maxLines = 1,
                            softWrap = false,
                            style = MaterialTheme.typography.labelMedium
                        )
                    }
                )
                tierOptions.forEach { (k, label) ->
                    val isSelected = tierFilter == k
                    FilterChip(
                        selected = isSelected,
                        onClick = { tierFilter = k },
                        modifier = Modifier.heightIn(min = 34.dp),
                        colors = FilterChipDefaults.filterChipColors(
                            selectedContainerColor = OrokinGold,
                            selectedLabelColor = OnAccentText,
                            containerColor = SurfaceElevated,
                            labelColor = TextPrimary
                        ),
                        border = FilterChipDefaults.filterChipBorder(
                            enabled = true,
                            selected = isSelected,
                            borderColor = BorderInk,
                            selectedBorderColor = OrokinGold
                        ),
                        label = {
                            Text(
                                text = label,
                                maxLines = 1,
                                softWrap = false,
                                style = MaterialTheme.typography.labelMedium
                            )
                        }
                    )
                }
            }
        }
    }
}

@Composable
private fun ArbitrationSlotCard(
    idx: Int,
    slot: ArbitrationSlot,
    alignedNow: Long,
    timeFmt: DateTimeFormatter,
    compact: Boolean,
    isFavorite: Boolean,
    onToggleFavorite: () -> Unit
) {
    val isCurrent = alignedNow in slot.startEpochSec until slot.endEpochSec
    val tierColor = when (slot.meta.tier) {
        "S" -> Color(0xFFD97706)
        "A" -> Color(0xFF7C3AED)
        "B" -> Color(0xFF0284C7)
        "C" -> Color(0xFF475569)
        else -> Color(0xFF991B1B)
    }

    Card(
        colors = CardDefaults.cardColors(
            containerColor = if (isCurrent) SurfaceElevated else SurfaceCard
        ),
        border = BorderStroke(if (isFavorite) 1.5.dp else 1.dp, if (isFavorite) OrokinGold else BorderInk)
    ) {
        Row(
            Modifier
                .fillMaxWidth()
                .padding(horizontal = 10.dp, vertical = if (compact) 8.dp else 10.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Box(
                modifier = Modifier
                    .size(if (compact) 34.dp else 38.dp)
                    .background(tierColor, RoundedCornerShape(8.dp)),
                contentAlignment = Alignment.Center
            ) {
                Text(slot.meta.tier, color = Color.White, fontWeight = FontWeight.ExtraBold)
            }
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    if (isCurrent) {
                        Text(tr("【当前】", "[LIVE] "), color = EmeraldOk, fontWeight = FontWeight.Bold, maxLines = 1, softWrap = false)
                    }
                    Text(
                        "${slot.meta.nodeZh} (${slot.meta.planetZh})",
                        color = TextPrimary,
                        fontWeight = FontWeight.Bold
                    )
                }
                Text(
                    "${if (slot.meta.isDarkSector) tr("黑暗地带·", "Dark Sector · ") else ""}${slot.meta.missionType} · ${slot.meta.faction}",
                    style = MaterialTheme.typography.bodySmall,
                    color = VoidCyan
                )
                if (slot.meta.reasonZh.isNotEmpty()) {
                    Text(slot.meta.reasonZh, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                }
            }
            Spacer(Modifier.width(6.dp))
            Column(horizontalAlignment = Alignment.End) {
                if (isCurrent) {
                    Text(
                        WorldStateClient.formatCountdown(slot.endEpochSec - alignedNow),
                        color = OrokinGold,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1,
                        softWrap = false
                    )
                    Text(tr("剩余", "Left"), style = MaterialTheme.typography.labelSmall, color = TextSecondary, maxLines = 1, softWrap = false)
                } else {
                    Text(
                        timeFmt.format(Instant.ofEpochSecond(slot.startEpochSec)),
                        color = TextPrimary,
                        fontWeight = FontWeight.SemiBold,
                        maxLines = 1,
                        softWrap = false
                    )
                    Text("+${idx}h", style = MaterialTheme.typography.labelSmall, color = TextSecondary, maxLines = 1, softWrap = false)
                }
            }
            Spacer(Modifier.width(2.dp))
            IconButton(
                onClick = onToggleFavorite,
                modifier = Modifier.size(32.dp)
            ) {
                Icon(
                    imageVector = if (isFavorite) Icons.Filled.Star else Icons.Outlined.StarBorder,
                    contentDescription = tr("收藏节点", "Favorite Node"),
                    tint = if (isFavorite) OrokinGold else TextSecondary,
                    modifier = Modifier.size(20.dp)
                )
            }
        }
    }
}
