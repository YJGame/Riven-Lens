package com.yjgame.rivenlens.ui.screens

import android.content.Intent
import android.graphics.Bitmap
import android.net.Uri
import android.provider.Settings
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CameraAlt
import androidx.compose.material.icons.filled.Layers
import androidx.compose.material.icons.filled.PhotoLibrary
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.yjgame.rivenlens.core.LocalOcrEngine
import com.yjgame.rivenlens.core.PrimeMatchResult
import com.yjgame.rivenlens.core.PrimePriceMatcher
import com.yjgame.rivenlens.core.RivenEvalResult
import com.yjgame.rivenlens.core.RivenEvaluator
import com.yjgame.rivenlens.core.RivenStatInput
import com.yjgame.rivenlens.data.OcrScanMode
import com.yjgame.rivenlens.data.PrefsStore
import com.yjgame.rivenlens.overlay.FloatingBubbleService
import com.yjgame.rivenlens.ui.theme.*
import kotlinx.coroutines.launch

@Composable
fun OcrHubScreen(
    prefsStore: PrefsStore,
    evaluator: RivenEvaluator,
    primeMatcher: PrimePriceMatcher,
    pendingBitmap: Bitmap?,
    onConsumePendingBitmap: () -> Unit,
    onRequestStartOverlay: () -> Unit,
    onRequestStopOverlay: () -> Unit,
    onPickGallery: () -> Unit,
    onTakePhoto: () -> Unit,
    onImportRivenToTools: (String, Int, List<RivenStatInput>) -> Unit
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var scanMode by remember { mutableStateOf(prefsStore.ocrMode) }
    var overlayActive by remember { mutableStateOf(FloatingBubbleService.isRunning) }
    var hasOverlayPerm by remember { mutableStateOf(Settings.canDrawOverlays(context)) }
    var recognizing by remember { mutableStateOf(false) }
    var ocrRawLines by remember { mutableStateOf<List<String>>(emptyList()) }
    var rivenResult by remember { mutableStateOf<RivenEvalResult?>(null) }
    var rivenStatsParsed by remember { mutableStateOf<List<RivenStatInput>>(emptyList()) }
    var primeResults by remember { mutableStateOf<List<PrimeMatchResult>>(emptyList()) }
    var statusMsg by remember { mutableStateOf("支持 100% 本地离线中英文 OCR 识别（ML Kit 端侧模型）") }

    LaunchedEffect(pendingBitmap) {
        val bmp = pendingBitmap ?: return@LaunchedEffect
        onConsumePendingBitmap()
        scope.launch {
            recognizing = true
            statusMsg = "正在离线 OCR 识别..."
            rivenResult = null
            primeResults = emptyList()
            try {
                val res = LocalOcrEngine.recognizeBitmap(bmp)
                ocrRawLines = res.lines
                when (scanMode) {
                    OcrScanMode.RIVEN -> {
                        val parsed = evaluator.parseRivenOcrLines(res.lines)
                        rivenStatsParsed = parsed.stats
                        val w = parsed.weaponName?.let { evaluator.findWeapon(it) }
                        if (w != null) {
                            rivenResult = evaluator.evaluate(w, parsed.stats, parsed.rank)
                            statusMsg = "已识别紫卡：${w.zhName}"
                        } else {
                            statusMsg = "未匹配到武器名，请确保紫卡名称清晰完整"
                        }
                    }
                    OcrScanMode.RELIC, OcrScanMode.INVENTORY_SNIP -> {
                        val matches = primeMatcher.matchBoxes(res.boxes)
                            .ifEmpty { primeMatcher.matchLines(res.lines) }
                            .sortedByDescending { it.item?.platPrice ?: 0.0 }
                        primeResults = matches
                        statusMsg = if (matches.isNotEmpty()) {
                            "共识别 ${matches.size} 项 Prime 部件"
                        } else {
                            "未匹配到 Prime 部件"
                        }
                    }
                }
            } catch (e: Exception) {
                statusMsg = "识别失败：${e.message}"
            } finally {
                recognizing = false
            }
        }
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize().padding(horizontal = 12.dp, vertical = 8.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        item {
            Text("悬浮球截屏 & 拍照离线识图", style = MaterialTheme.typography.titleLarge, color = OrokinGold, fontWeight = FontWeight.Bold)
            Text(statusMsg, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        }

        // Mode Selector
        item {
            Card(colors = CardDefaults.cardColors(containerColor = SurfaceCard)) {
                Column(Modifier.fillMaxWidth().padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("识别模式（同步作用于悬浮球与拍照/相册）", fontWeight = FontWeight.Bold, color = VoidCyan)
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        OcrScanMode.entries.forEach { mode ->
                            FilterChip(
                                selected = scanMode == mode,
                                onClick = {
                                    scanMode = mode
                                    prefsStore.ocrMode = mode
                                },
                                label = { Text(mode.labelZh) }
                            )
                        }
                    }
                    Text(scanMode.descZh, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                }
            }
        }

        // Floating Overlay Controls (Warframe Mobile)
        item {
            Card(colors = CardDefaults.cardColors(containerColor = SurfaceCard)) {
                Column(Modifier.fillMaxWidth().padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Default.Layers, contentDescription = null, tint = OrokinGold)
                        Spacer(Modifier.width(6.dp))
                        Text("游戏内悬浮球模式 (Warframe 手游)", fontWeight = FontWeight.Bold)
                    }
                    Text(
                        "开启后屏幕边缘显示可拖动悬浮球，切入游戏后点一下即可截屏识别（支持全屏与手动框选），0% 后台常驻占用。",
                        style = MaterialTheme.typography.bodySmall,
                        color = TextSecondary
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        if (!hasOverlayPerm) {
                            Button(onClick = {
                                val intent = Intent(
                                    Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                                    Uri.parse("package:${context.packageName}")
                                )
                                context.startActivity(intent)
                                hasOverlayPerm = Settings.canDrawOverlays(context)
                            }) { Text("1. 授予悬浮窗权限") }
                        }
                        if (!overlayActive) {
                            Button(onClick = {
                                hasOverlayPerm = Settings.canDrawOverlays(context)
                                if (hasOverlayPerm) {
                                    onRequestStartOverlay()
                                    overlayActive = true
                                } else {
                                    context.startActivity(
                                        Intent(
                                            Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                                            Uri.parse("package:${context.packageName}")
                                        )
                                    )
                                }
                            }) { Text("启动悬浮球") }
                        } else {
                            OutlinedButton(onClick = {
                                onRequestStopOverlay()
                                overlayActive = false
                            }) { Text("停止悬浮球") }
                        }
                    }
                }
            }
        }

        // Companion Mode: Camera & Gallery (Zero Overlay Permission)
        item {
            Card(colors = CardDefaults.cardColors(containerColor = SurfaceCard)) {
                Column(Modifier.fillMaxWidth().padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("PC / 主机伴侣模式（拍照 / 相册识图）", fontWeight = FontWeight.Bold, color = EmeraldOk)
                    Text(
                        "无需悬浮窗权限，直接拍电脑/电视屏幕或选游戏截图，离线识别紫卡估值、开核桃 4 选 1 与仓库 Prime 部件。",
                        style = MaterialTheme.typography.bodySmall,
                        color = TextSecondary
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(onClick = onTakePhoto, modifier = Modifier.weight(1f)) {
                            Icon(Icons.Default.CameraAlt, contentDescription = null)
                            Spacer(Modifier.width(6.dp))
                            Text("拍照识图")
                        }
                        OutlinedButton(onClick = onPickGallery, modifier = Modifier.weight(1f)) {
                            Icon(Icons.Default.PhotoLibrary, contentDescription = null)
                            Spacer(Modifier.width(6.dp))
                            Text("相册选图")
                        }
                    }
                }
            }
        }

        if (recognizing) {
            item {
                Box(Modifier.fillMaxWidth().padding(16.dp), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(color = OrokinGold)
                }
            }
        }

        // Riven OCR Result
        rivenResult?.let { ev ->
            item {
                Card(colors = CardDefaults.cardColors(containerColor = SurfaceElevated)) {
                    Column(Modifier.fillMaxWidth().padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text(
                            "${ev.weapon.zhName} · 总评 ${ev.overallGrade} (${ev.overallScore.toInt()}分)",
                            style = MaterialTheme.typography.titleMedium,
                            color = OrokinGold,
                            fontWeight = FontWeight.ExtraBold
                        )
                        Text(ev.summaryText, style = MaterialTheme.typography.bodySmall, color = VoidCyan)
                        ev.statResults.forEach { r ->
                            val sign = if (r.value >= 0) "+" else ""
                            Text(
                                "${if (r.isRecommended) "★ " else ""}$sign${"%.1f".format(r.value)} ${r.zhName} — ${RivenEvaluator.formatStatRange(r)}",
                                color = if (r.isNegative) PurpleRiven else TextPrimary
                            )
                        }
                        Button(
                            onClick = { onImportRivenToTools(ev.weapon.zhName, ev.rank, rivenStatsParsed) },
                            modifier = Modifier.fillMaxWidth()
                        ) { Text("导入到「紫卡估值 & 配装优化」") }
                    }
                }
            }
        }

        // Prime / Relic OCR Results
        if (primeResults.isNotEmpty()) {
            val totalPlat = primeResults.sumOf { it.item?.platPrice ?: 0.0 }
            val totalDucats = primeResults.sumOf { it.item?.ducats ?: 0 }
            item {
                Text(
                    "识别结果 (${primeResults.size} 项 · 合计 ${"%.0f".format(totalPlat)} 白金 / $totalDucats 杜卡)",
                    color = OrokinGold,
                    fontWeight = FontWeight.Bold
                )
            }
            items(primeResults) { m ->
                val it = m.item ?: return@items
                Card(colors = CardDefaults.cardColors(containerColor = SurfaceCard)) {
                    Row(
                        Modifier.fillMaxWidth().padding(10.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(Modifier.weight(1f)) {
                            Text("${it.zhName}${if (it.vaulted) " [入库]" else ""}", fontWeight = FontWeight.Bold)
                            Text(it.enName, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                        }
                        Column(horizontalAlignment = Alignment.End) {
                            Text("${"%.1f".format(it.platPrice)} 白金", color = OrokinGold, fontWeight = FontWeight.Bold)
                            Text("${it.ducats} 杜卡", color = VoidCyan, style = MaterialTheme.typography.labelSmall)
                        }
                    }
                }
            }
        }

        if (ocrRawLines.isNotEmpty()) {
            item {
                Card(colors = CardDefaults.cardColors(containerColor = SurfaceCard)) {
                    Column(Modifier.fillMaxWidth().padding(10.dp)) {
                        Text("原始 OCR 文本 (${ocrRawLines.size} 行)", style = MaterialTheme.typography.labelMedium, color = TextSecondary)
                        Text(ocrRawLines.joinToString("\n"), style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                    }
                }
            }
        }
    }
}
