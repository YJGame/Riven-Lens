package com.yjgame.rivenlens.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.yjgame.rivenlens.core.ArbitrationClient
import com.yjgame.rivenlens.core.ArbitrationScheduleResult
import com.yjgame.rivenlens.core.WorldStateClient
import com.yjgame.rivenlens.ui.theme.*
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

@Composable
fun ArbitrationScreen(client: ArbitrationClient) {
    val scope = rememberCoroutineScope()
    var result by remember { mutableStateOf<ArbitrationScheduleResult?>(null) }
    var loading by remember { mutableStateOf(true) }
    var errorMsg by remember { mutableStateOf<String?>(null) }
    var tierFilter by remember { mutableStateOf("ALL") }
    var nowEpoch by remember { mutableLongStateOf(Instant.now().epochSecond) }

    fun refresh() {
        scope.launch {
            loading = true
            errorMsg = null
            try {
                result = client.fetchUpcoming(hoursAhead = 24)
            } catch (e: Exception) {
                errorMsg = e.message ?: "拉取仲裁数据失败"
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

    Column(Modifier.fillMaxSize().padding(horizontal = 12.dp, vertical = 8.dp)) {
        Row(
            Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column {
                Text("仲裁轮换 & 评级", style = MaterialTheme.typography.titleLarge, color = OrokinGold, fontWeight = FontWeight.Bold)
                val offset = result?.clockOffsetSec ?: 0L
                Text(
                    "browse.wf/arbys.txt · 88 节点评级 · 时差 ${offset}s",
                    style = MaterialTheme.typography.bodySmall,
                    color = TextSecondary
                )
            }
            IconButton(onClick = { refresh() }) {
                Icon(Icons.Default.Refresh, contentDescription = "刷新", tint = VoidCyan)
            }
        }

        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.padding(vertical = 4.dp)) {
            listOf("ALL" to "全部", "S" to "S 级", "A" to "A 级", "B" to "B 级", "C" to "C 级", "D" to "D 级").forEach { (k, label) ->
                FilterChip(selected = tierFilter == k, onClick = { tierFilter = k }, label = { Text(label) })
            }
        }

        if (loading && result == null) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(color = OrokinGold)
            }
            return
        }

        errorMsg?.let {
            Text("加载失败：$it", color = CrimsonAlert, modifier = Modifier.padding(8.dp))
        }

        val slots = result?.slots.orEmpty().filter { tierFilter == "ALL" || it.meta.tier == tierFilter }
        val alignedNow = nowEpoch + (result?.clockOffsetSec ?: 0L)

        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            itemsIndexed(slots) { idx, slot ->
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
                    )
                ) {
                    Row(
                        Modifier.fillMaxWidth().padding(12.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Box(
                            modifier = Modifier
                                .size(40.dp)
                                .background(tierColor, RoundedCornerShape(8.dp)),
                            contentAlignment = Alignment.Center
                        ) {
                            Text(slot.meta.tier, color = Color.White, fontWeight = FontWeight.ExtraBold)
                        }
                        Spacer(Modifier.width(12.dp))
                        Column(Modifier.weight(1f)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                if (isCurrent) {
                                    Text("【当前】", color = EmeraldOk, fontWeight = FontWeight.Bold)
                                }
                                Text(
                                    "${slot.meta.nodeZh} (${slot.meta.planetZh})",
                                    color = TextPrimary,
                                    fontWeight = FontWeight.Bold
                                )
                            }
                            Text(
                                "${if (slot.meta.isDarkSector) "黑暗地带·" else ""}${slot.meta.missionType} · ${slot.meta.faction}",
                                style = MaterialTheme.typography.bodySmall,
                                color = VoidCyan
                            )
                            if (slot.meta.reasonZh.isNotEmpty()) {
                                Text(slot.meta.reasonZh, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                            }
                        }
                        Column(horizontalAlignment = Alignment.End) {
                            if (isCurrent) {
                                Text(
                                    WorldStateClient.formatCountdown(slot.endEpochSec - alignedNow),
                                    color = OrokinGold,
                                    fontWeight = FontWeight.Bold
                                )
                                Text("剩余", style = MaterialTheme.typography.labelSmall, color = TextSecondary)
                            } else {
                                Text(
                                    timeFmt.format(Instant.ofEpochSecond(slot.startEpochSec)),
                                    color = TextPrimary,
                                    fontWeight = FontWeight.SemiBold
                                )
                                Text("+${idx}h", style = MaterialTheme.typography.labelSmall, color = TextSecondary)
                            }
                        }
                    }
                }
            }
        }
    }
}
