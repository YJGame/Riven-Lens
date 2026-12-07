package com.yjgame.rivenlens.ui.screens

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.OpenInNew
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.yjgame.rivenlens.core.UserMarketOrder
import com.yjgame.rivenlens.core.WmOrdersClient
import com.yjgame.rivenlens.data.PrefsStore
import com.yjgame.rivenlens.ui.theme.*
import kotlinx.coroutines.launch

@Composable
fun MyOrdersScreen(client: WmOrdersClient, prefsStore: PrefsStore) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var usernameInput by remember { mutableStateOf(prefsStore.wmUsername) }
    var orders by remember { mutableStateOf<List<UserMarketOrder>>(emptyList()) }
    var loading by remember { mutableStateOf(false) }
    var syncingPrices by remember { mutableStateOf(false) }
    var errorMsg by remember { mutableStateOf<String?>(null) }
    var visibleOnly by remember { mutableStateOf(true) }
    var query by remember { mutableStateOf("") }
    var diffFilter by remember { mutableStateOf("ALL") } // ALL / HIGH / LOW

    fun copyText(label: String, text: String) {
        val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText(label, text))
        Toast.makeText(context, "已复制：$text", Toast.LENGTH_SHORT).show()
    }

    fun loadOrders() {
        val name = usernameInput.trim()
        if (name.isEmpty()) {
            errorMsg = "请先输入 Warframe 游戏内 ID（零登录只读）"
            return
        }
        prefsStore.wmUsername = name
        scope.launch {
            loading = true
            errorMsg = null
            try {
                val list = client.fetchUserOrders(name)
                orders = list
                // Background Top-10 price sync (strictly throttled by WmRateLimiter <= 2.5 req/s)
                syncingPrices = true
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
                errorMsg = e.message ?: "拉取挂单失败"
            } finally {
                loading = false
                syncingPrices = false
            }
        }
    }

    LaunchedEffect(Unit) {
        if (usernameInput.isNotBlank()) loadOrders()
    }

    Column(Modifier.fillMaxSize().padding(horizontal = 12.dp, vertical = 8.dp)) {
        Text("我的挂单看板 (零鉴权只读)", style = MaterialTheme.typography.titleLarge, color = OrokinGold, fontWeight = FontWeight.Bold)
        Spacer(Modifier.height(6.dp))

        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedTextField(
                value = usernameInput,
                onValueChange = { usernameInput = it },
                placeholder = { Text("输入游戏内 ID") },
                singleLine = true,
                modifier = Modifier.weight(1f)
            )
            Button(onClick = { loadOrders() }, enabled = !loading) {
                Icon(Icons.Default.Refresh, contentDescription = null)
                Spacer(Modifier.width(4.dp))
                Text("同步")
            }
        }

        Row(
            Modifier.fillMaxWidth().padding(vertical = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp)
        ) {
            FilterChip(selected = visibleOnly, onClick = { visibleOnly = !visibleOnly }, label = { Text("仅可见") })
            FilterChip(selected = diffFilter == "ALL", onClick = { diffFilter = "ALL" }, label = { Text("全部") })
            FilterChip(selected = diffFilter == "HIGH", onClick = { diffFilter = "HIGH" }, label = { Text("▲偏高") })
            FilterChip(selected = diffFilter == "LOW", onClick = { diffFilter = "LOW" }, label = { Text("▼偏低") })
            if (syncingPrices) {
                CircularProgressIndicator(modifier = Modifier.size(16.dp), strokeWidth = 2.dp, color = VoidCyan)
            }
        }

        OutlinedTextField(
            value = query,
            onValueChange = { query = it },
            placeholder = { Text("中/英文筛选物品...") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth().padding(bottom = 6.dp)
        )

        errorMsg?.let { Text(it, color = CrimsonAlert, style = MaterialTheme.typography.bodySmall) }

        if (loading && orders.isEmpty()) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(color = OrokinGold)
            }
            return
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

        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(filtered, key = { it.orderId }) { o ->
                val diff = o.diffPercent
                val diffColor = when {
                    diff == null -> TextSecondary
                    diff > 15.0 -> AmberWarn
                    diff < -15.0 -> CrimsonAlert
                    else -> EmeraldOk
                }
                Card(colors = CardDefaults.cardColors(containerColor = SurfaceCard)) {
                    Column(Modifier.fillMaxWidth().padding(12.dp)) {
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                            Column(Modifier.weight(1f)) {
                                val dirTag = if (o.orderType == "sell") "出售" else "求购"
                                val rankTag = o.rank?.let { " · R$it" } ?: ""
                                Text("[$dirTag] ${o.zhName}$rankTag", fontWeight = FontWeight.Bold, color = TextPrimary)
                                Text(o.enName, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                            }
                            IconButton(onClick = {
                                val intent = Intent(Intent.ACTION_VIEW, Uri.parse("https://warframe.market/items/${o.slug}"))
                                context.startActivity(intent)
                            }) {
                                Icon(Icons.AutoMirrored.Filled.OpenInNew, contentDescription = "打开 WM", tint = VoidCyan)
                            }
                        }

                        Spacer(Modifier.height(6.dp))
                        Row(
                            Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text("我的价格：${o.platinum}p × ${o.quantity}", color = OrokinGold, fontWeight = FontWeight.Bold)
                            if (o.marketMinPrice != null && o.marketAvgTop10 != null) {
                                Text(
                                    "在线最低 ${o.marketMinPrice}p · 均 ${"%.0f".format(o.marketAvgTop10)}p (${"%+.0f%%".format(diff ?: 0.0)})",
                                    color = diffColor,
                                    style = MaterialTheme.typography.bodySmall,
                                    fontWeight = FontWeight.SemiBold
                                )
                            } else {
                                Text("等待均价同步...", color = TextSecondary, style = MaterialTheme.typography.bodySmall)
                            }
                        }

                        o.marketMinPrice?.let { minP ->
                            Spacer(Modifier.height(6.dp))
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                OutlinedButton(onClick = { copyText("price", "${(minP - 1).coerceAtLeast(1)}") }) {
                                    Text("复制 ${ (minP - 1).coerceAtLeast(1) }p (-1)")
                                }
                                OutlinedButton(onClick = { copyText("price", "$minP") }) {
                                    Text("复制 ${minP}p")
                                }
                                OutlinedButton(onClick = { copyText("price", "${minP + 1}") }) {
                                    Text("复制 ${minP + 1}p (+1)")
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
