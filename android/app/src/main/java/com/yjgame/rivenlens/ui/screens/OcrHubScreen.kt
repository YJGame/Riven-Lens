package com.yjgame.rivenlens.ui.screens

import android.Manifest
import android.content.Intent
import android.content.res.Configuration
import android.graphics.Bitmap
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CameraAlt
import androidx.compose.material.icons.filled.Layers
import androidx.compose.material.icons.filled.PhotoLibrary
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.yjgame.rivenlens.core.AlertWorker
import com.yjgame.rivenlens.core.LocalOcrEngine
import com.yjgame.rivenlens.core.PrimeMatchResult
import com.yjgame.rivenlens.core.PrimePriceMatcher
import com.yjgame.rivenlens.core.RivenEvalResult
import com.yjgame.rivenlens.core.RivenEvaluator
import com.yjgame.rivenlens.core.RivenStatInput
import com.yjgame.rivenlens.data.OcrScanMode
import com.yjgame.rivenlens.data.PrefsStore
import com.yjgame.rivenlens.data.RemoteDataUpdater
import com.yjgame.rivenlens.overlay.FloatingBubbleService
import com.yjgame.rivenlens.ui.i18n.AppLang
import com.yjgame.rivenlens.ui.i18n.isEnglish
import com.yjgame.rivenlens.ui.i18n.pickLang
import com.yjgame.rivenlens.ui.i18n.tr
import com.yjgame.rivenlens.ui.theme.*
import kotlinx.coroutines.launch
import kotlin.math.roundToInt

@OptIn(ExperimentalLayoutApi::class)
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
    onImportRivenToTools: (String, Int, List<RivenStatInput>) -> Unit,
    themeMode: String = prefsStore.themeMode,
    onThemeChange: (String) -> Unit = {},
    languageMode: String = prefsStore.languageMode,
    onLanguageChange: (String) -> Unit = {},
    fontScale: Float = prefsStore.fontScale,
    onFontScaleChange: (Float) -> Unit = {}
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val config = LocalConfiguration.current
    val isCompactHeight = config.orientation == Configuration.ORIENTATION_LANDSCAPE || config.screenHeightDp < 500
    val cardPadV = if (isCompactHeight) 8.dp else 10.dp

    // Global settings state
    var wmUsernameInput by remember { mutableStateOf(prefsStore.wmUsername) }
    var wmSavedNotice by remember { mutableStateOf(false) }
    var updatingData by remember { mutableStateOf(false) }
    var updateProgressMsg by remember { mutableStateOf("") }
    var lastUpdateTime by remember { mutableStateOf(prefsStore.lastDataUpdateTime) }

    var bgNotifyEnabled by remember { mutableStateOf(prefsStore.bgNotifyEnabled) }
    var bgNotifyArb by remember { mutableStateOf(prefsStore.bgNotifyArbitration) }
    var bgNotifyAlerts by remember { mutableStateOf(prefsStore.bgNotifyAlerts) }
    var bgNotifyBaro by remember { mutableStateOf(prefsStore.bgNotifyBaro) }
    var bgNotifyWishlist by remember { mutableStateOf(prefsStore.bgNotifyWishlist) }

    val notifPermLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) {
            bgNotifyEnabled = true
            prefsStore.bgNotifyEnabled = true
            AlertWorker.syncSchedule(context, prefsStore)
        } else {
            bgNotifyEnabled = false
            prefsStore.bgNotifyEnabled = false
            AlertWorker.syncSchedule(context, prefsStore)
            Toast.makeText(context, tr("未授予通知权限，无法开启后台提醒", "Notification permission denied"), Toast.LENGTH_SHORT).show()
        }
    }

    // OCR & Floating bubble state
    var scanMode by remember { mutableStateOf(prefsStore.ocrMode) }
    var overlayActive by remember { mutableStateOf(FloatingBubbleService.isRunning) }
    var hasOverlayPerm by remember { mutableStateOf(Settings.canDrawOverlays(context)) }
    var recognizing by remember { mutableStateOf(false) }
    var ocrRawLines by remember { mutableStateOf<List<String>>(emptyList()) }
    var rivenResult by remember { mutableStateOf<RivenEvalResult?>(null) }
    var rivenStatsParsed by remember { mutableStateOf<List<RivenStatInput>>(emptyList()) }
    var primeResults by remember { mutableStateOf<List<PrimeMatchResult>>(emptyList()) }
    var statusMsg by remember(languageMode) { mutableStateOf(tr("支持 100% 本地离线中英文 OCR 识别（ML Kit 端侧模型）", "100% offline ZH/EN OCR via ML Kit")) }
    var guideExpanded by remember { mutableStateOf(false) }
    var rawOcrExpanded by remember { mutableStateOf(false) }

    fun modeLabel(mode: OcrScanMode): String = when (mode) {
        OcrScanMode.RIVEN -> tr("紫卡估值", "Riven Eval")
        OcrScanMode.RELIC -> tr("开核桃比价", "Relic Compare")
        OcrScanMode.INVENTORY_SNIP -> tr("仓库框选查价", "Inventory Snip")
    }

    LaunchedEffect(pendingBitmap) {
        val bmp = pendingBitmap ?: return@LaunchedEffect
        onConsumePendingBitmap()
        scope.launch {
            recognizing = true
            statusMsg = tr("正在离线 OCR 识别...", "Running offline OCR...")
            rivenResult = null
            primeResults = emptyList()
            rawOcrExpanded = false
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
                            statusMsg = "${tr("已识别紫卡", "Riven matched")}: ${pickLang(w.zhName, w.enName)}"
                        } else {
                            statusMsg = tr("未匹配到武器名，请确保紫卡名称清晰完整", "Weapon name not matched")
                        }
                    }
                    OcrScanMode.RELIC, OcrScanMode.INVENTORY_SNIP -> {
                        val matches = primeMatcher.matchBoxes(res.boxes)
                            .ifEmpty { primeMatcher.matchLines(res.lines) }
                            .sortedByDescending { it.item?.platPrice ?: 0.0 }
                        primeResults = matches
                        statusMsg = if (matches.isNotEmpty()) {
                            "${tr("共识别", "Matched")} ${matches.size} ${tr("项 Prime 部件", "Prime parts")}"
                        } else {
                            tr("未匹配到 Prime 部件", "No Prime parts matched")
                        }
                    }
                }
            } catch (e: Exception) {
                statusMsg = "${tr("识别失败", "OCR failed")}：${e.message}"
            } finally {
                recognizing = false
            }
        }
    }

    val fontPresets = listOf(
        0.85f to tr("小 85%", "85%"),
        1.00f to tr("标准 100%", "100%"),
        1.15f to tr("大 115%", "115%"),
        1.30f to tr("特大 130%", "130%")
    )

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .padding(start = 10.dp, end = 10.dp, top = 6.dp, bottom = 8.dp),
        verticalArrangement = Arrangement.spacedBy(if (isCompactHeight) 6.dp else 8.dp)
    ) {
        // Section 0: Warframe.market In-Game ID (migrated from MyOrdersScreen)
        item {
            fun saveWmUsername() {
                val trimmed = wmUsernameInput.trim()
                wmUsernameInput = trimmed
                prefsStore.wmUsername = trimmed
                wmSavedNotice = true
                Toast.makeText(
                    context,
                    if (trimmed.isNotEmpty()) {
                        tr("已保存游戏内 ID：$trimmed（挂单页将自动同步）", "Saved IGN: $trimmed")
                    } else {
                        tr("已清空游戏内 ID", "Cleared IGN")
                    },
                    Toast.LENGTH_SHORT
                ).show()
            }

            Card(
                colors = CardDefaults.cardColors(containerColor = SurfaceCard),
                border = BorderStroke(1.dp, BorderInk)
            ) {
                Column(
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = cardPadV),
                    verticalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(
                            tr("Warframe.market 游戏内 ID", "Warframe.market In-Game ID"),
                            style = MaterialTheme.typography.titleMedium,
                            color = OrokinGold,
                            fontWeight = FontWeight.Bold
                        )
                        if (wmSavedNotice && wmUsernameInput.trim() == prefsStore.wmUsername && prefsStore.wmUsername.isNotEmpty()) {
                            Text(
                                tr("✓ 已生效", "✓ Active"),
                                style = MaterialTheme.typography.labelSmall,
                                color = EmeraldOk,
                                fontWeight = FontWeight.Bold
                            )
                        }
                    }
                    Text(
                        tr("用于「挂单」页零登录只读同步公开挂单，保存后自动生效。", "Used by Orders tab for read-only public order sync."),
                        style = MaterialTheme.typography.bodySmall,
                        color = TextSecondary
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        OutlinedTextField(
                            value = wmUsernameInput,
                            onValueChange = {
                                wmUsernameInput = it
                                wmSavedNotice = false
                            },
                            placeholder = {
                                Text(
                                    tr("输入游戏内 ID（IGN）", "Enter in-game IGN"),
                                    style = MaterialTheme.typography.bodySmall,
                                    maxLines = 1,
                                    softWrap = false
                                )
                            },
                            textStyle = MaterialTheme.typography.bodySmall,
                            singleLine = true,
                            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
                            keyboardActions = KeyboardActions(onDone = { saveWmUsername() }),
                            modifier = Modifier.weight(1f)
                        )
                        Button(
                            onClick = { saveWmUsername() },
                            colors = ButtonDefaults.buttonColors(
                                containerColor = OrokinGold,
                                contentColor = OnAccentText
                            ),
                            contentPadding = PaddingValues(horizontal = 14.dp, vertical = 10.dp),
                            shape = RoundedCornerShape(8.dp)
                        ) {
                            Text(
                                tr("保存", "Save"),
                                style = MaterialTheme.typography.labelMedium,
                                fontWeight = FontWeight.Bold,
                                maxLines = 1,
                                softWrap = false
                            )
                        }
                    }
                }
            }
        }

        // Section 1: Font Size, Theme & Language (Aa)
        item {
            Card(
                colors = CardDefaults.cardColors(containerColor = SurfaceCard),
                border = BorderStroke(1.dp, BorderInk)
            ) {
                Column(
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = cardPadV),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(
                            tr("字号与外观 (Aa)", "Appearance & Font (Aa)"),
                            style = MaterialTheme.typography.titleMedium,
                            color = OrokinGold,
                            fontWeight = FontWeight.Bold
                        )
                        Text(
                            "${(fontScale.coerceIn(0.85f, 1.30f) * 100).roundToInt()}%",
                            style = MaterialTheme.typography.labelLarge,
                            color = VoidCyan,
                            fontWeight = FontWeight.Bold
                        )
                    }

                    Row(
                        modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        fontPresets.forEach { (scale, label) ->
                            val selected = kotlin.math.abs(fontScale - scale) < 0.02f
                            FilterChip(
                                selected = selected,
                                onClick = { onFontScaleChange(scale) },
                                modifier = Modifier.heightIn(min = 32.dp),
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

                    HorizontalDivider(color = BorderInk.copy(alpha = 0.3f), thickness = 1.dp)

                    Text(
                        tr("主题配色（7 套）", "Themes (7 Presets)"),
                        style = MaterialTheme.typography.labelLarge,
                        color = TextPrimary,
                        fontWeight = FontWeight.SemiBold
                    )
                    FlowRow(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        AllThemeOptions.forEach { opt ->
                            val selected = themeMode == opt.id
                            FilterChip(
                                selected = selected,
                                onClick = { onThemeChange(opt.id) },
                                modifier = Modifier.heightIn(min = 32.dp),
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
                                leadingIcon = {
                                    Box(
                                        modifier = Modifier
                                            .size(10.dp)
                                            .clip(CircleShape)
                                            .background(opt.previewAccent)
                                    )
                                },
                                label = {
                                    Text(
                                        tr(opt.labelZh, opt.labelEn),
                                        style = MaterialTheme.typography.labelMedium,
                                        maxLines = 1,
                                        softWrap = false
                                    )
                                }
                            )
                        }
                    }

                    HorizontalDivider(color = BorderInk.copy(alpha = 0.3f), thickness = 1.dp)

                    Text(
                        tr("界面语言", "Language"),
                        style = MaterialTheme.typography.labelLarge,
                        color = TextPrimary,
                        fontWeight = FontWeight.SemiBold
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        AppLang.entries.forEach { lang ->
                            val selected = languageMode == lang.code
                            FilterChip(
                                selected = selected,
                                onClick = { onLanguageChange(lang.code) },
                                modifier = Modifier.heightIn(min = 32.dp),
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
                                label = { Text(lang.label, style = MaterialTheme.typography.labelMedium, maxLines = 1, softWrap = false) }
                            )
                        }
                    }
                }
            }
        }

        // Section 2: Remote Hot Data Update
        item {
            Card(
                colors = CardDefaults.cardColors(containerColor = SurfaceCard),
                border = BorderStroke(1.dp, BorderInk)
            ) {
                Column(
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = cardPadV),
                    verticalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    Text(
                        tr("远程数据热更新", "Remote Data Hot-Update"),
                        style = MaterialTheme.typography.titleMedium,
                        color = OrokinGold,
                        fontWeight = FontWeight.Bold
                    )
                    Text(
                        "${tr("上次更新", "Last updated")}：${lastUpdateTime.ifBlank { tr("使用内置离线数据包", "Bundled offline data") }}",
                        style = MaterialTheme.typography.bodySmall,
                        color = TextSecondary
                    )
                    if (updateProgressMsg.isNotBlank()) {
                        Text(updateProgressMsg, style = MaterialTheme.typography.bodySmall, color = VoidCyan)
                    }
                    Button(
                        onClick = {
                            if (updatingData) return@Button
                            updatingData = true
                            updateProgressMsg = tr("正在连接数据源...", "Connecting...")
                            scope.launch {
                                val result = runCatching {
                                    RemoteDataUpdater(context).updateAll { done, total, currentFile ->
                                        updateProgressMsg = "${tr("更新中", "Updating")} ($done/$total): $currentFile"
                                    }
                                }.getOrNull()
                                if (result != null) {
                                    lastUpdateTime = prefsStore.lastDataUpdateTime.ifBlank { result.timestamp }
                                    updateProgressMsg = if (result.failed.isEmpty()) {
                                        "${tr("更新完成，共刷新", "Updated")} ${result.updated} ${tr("份数据", "files")}"
                                    } else {
                                        "${tr("成功", "OK")} ${result.updated} · ${tr("失败", "Failed")} ${result.failed.size}"
                                    }
                                } else {
                                    updateProgressMsg = tr("更新失败，请检查网络连接", "Update failed, check network")
                                }
                                updatingData = false
                            }
                        },
                        enabled = !updatingData,
                        modifier = Modifier.fillMaxWidth().heightIn(min = 38.dp),
                        colors = ButtonDefaults.buttonColors(containerColor = OrokinGold, contentColor = OnAccentText),
                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp)
                    ) {
                        Text(
                            if (updatingData) tr("正在更新数据...", "Updating...") else tr("🔄 一键更新数据", "🔄 Update Data Now"),
                            style = MaterialTheme.typography.labelLarge,
                            maxLines = 1,
                            softWrap = false
                        )
                    }
                }
            }
        }

        // Section 3: Background System Alerts
        item {
            Card(
                colors = CardDefaults.cardColors(containerColor = SurfaceCard),
                border = BorderStroke(1.dp, BorderInk)
            ) {
                Column(
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = cardPadV),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(Modifier.weight(1f)) {
                            Text(
                                tr("手机后台系统提醒", "Background System Alerts"),
                                style = MaterialTheme.typography.titleMedium,
                                color = OrokinGold,
                                fontWeight = FontWeight.Bold
                            )
                            Text(
                                tr("WorkManager 低功耗定时检测并推送系统通知", "Low-power periodic WorkManager alerts"),
                                style = MaterialTheme.typography.bodySmall,
                                color = TextSecondary
                            )
                        }
                        Switch(
                            checked = bgNotifyEnabled,
                            onCheckedChange = { wantEnable ->
                                if (wantEnable && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && !AlertWorker.hasNotificationPermission(context)) {
                                    notifPermLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                                } else {
                                    bgNotifyEnabled = wantEnable
                                    prefsStore.bgNotifyEnabled = wantEnable
                                    AlertWorker.syncSchedule(context, prefsStore)
                                }
                            }
                        )
                    }

                    FlowRow(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        val notifyItems = listOf(
                            Triple(tr("仲裁", "Arbitration"), bgNotifyArb) { v: Boolean ->
                                bgNotifyArb = v
                                prefsStore.bgNotifyArbitration = v
                                AlertWorker.syncSchedule(context, prefsStore)
                            },
                            Triple(tr("警报/入侵", "Alerts/Invasions"), bgNotifyAlerts) { v: Boolean ->
                                bgNotifyAlerts = v
                                prefsStore.bgNotifyAlerts = v
                                AlertWorker.syncSchedule(context, prefsStore)
                            },
                            Triple(tr("奸商", "Baro"), bgNotifyBaro) { v: Boolean ->
                                bgNotifyBaro = v
                                prefsStore.bgNotifyBaro = v
                                AlertWorker.syncSchedule(context, prefsStore)
                            },
                            Triple(tr("愿望单", "Wishlist"), bgNotifyWishlist) { v: Boolean ->
                                bgNotifyWishlist = v
                                prefsStore.bgNotifyWishlist = v
                                AlertWorker.syncSchedule(context, prefsStore)
                            }
                        )
                        notifyItems.forEach { (label, checked, onToggle) ->
                            FilterChip(
                                selected = checked,
                                onClick = { onToggle(!checked) },
                                modifier = Modifier.heightIn(min = 32.dp),
                                colors = FilterChipDefaults.filterChipColors(
                                    selectedContainerColor = OrokinGold,
                                    selectedLabelColor = OnAccentText,
                                    containerColor = SurfaceElevated,
                                    labelColor = TextPrimary
                                ),
                                border = FilterChipDefaults.filterChipBorder(
                                    enabled = true,
                                    selected = checked,
                                    borderColor = BorderInk,
                                    selectedBorderColor = BorderInk
                                ),
                                label = { Text(label, style = MaterialTheme.typography.labelMedium, maxLines = 1, softWrap = false) }
                            )
                        }
                    }

                    OutlinedButton(
                        onClick = {
                            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && !AlertWorker.hasNotificationPermission(context)) {
                                notifPermLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                            } else {
                                val sent = AlertWorker.sendTestNotification(context)
                                Toast.makeText(
                                    context,
                                    if (sent) tr("已发送测试通知", "Test notification sent") else tr("发送失败，请检查系统通知权限", "Failed — check notification permission"),
                                    Toast.LENGTH_SHORT
                                ).show()
                            }
                        },
                        modifier = Modifier.fillMaxWidth().heightIn(min = 36.dp),
                        border = BorderStroke(1.dp, BorderInk),
                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp)
                    ) {
                        Text(tr("测试通知", "Send Test Notification"), style = MaterialTheme.typography.labelLarge, color = TextPrimary, maxLines = 1, softWrap = false)
                    }
                }
            }
        }

        // Section 4: OCR & Floating Bubble Tools
        item {
            Card(
                colors = CardDefaults.cardColors(containerColor = SurfaceCard),
                border = BorderStroke(1.dp, BorderInk)
            ) {
                Column(
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = cardPadV),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth().clickable { guideExpanded = !guideExpanded },
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.weight(1f)
                        ) {
                            Icon(Icons.Default.Layers, contentDescription = null, tint = OrokinGold)
                            Spacer(Modifier.width(6.dp))
                            Text(
                                tr("悬浮球与离线识图 (OCR)", "Overlay & Offline OCR"),
                                style = MaterialTheme.typography.titleMedium,
                                fontWeight = FontWeight.Bold,
                                color = OrokinGold,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis
                            )
                        }
                        Text(
                            if (guideExpanded) tr("[▼ 收起说明]", "[▼ Hide]") else tr("[▶ 使用说明]", "[▶ Guide]"),
                            style = MaterialTheme.typography.labelSmall,
                            color = VoidCyan,
                            fontWeight = FontWeight.Bold,
                            maxLines = 1,
                            softWrap = false
                        )
                    }

                    Text(statusMsg, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                    Text("${tr("当前模式", "Mode")}: ${modeLabel(scanMode)} — ${scanMode.localizedDesc()}", style = MaterialTheme.typography.bodySmall, color = VoidCyan)

                    if (guideExpanded) {
                        HorizontalDivider(color = BorderInk.copy(alpha = 0.35f), thickness = 1.dp)
                        Text(
                            tr(
                                "• 游戏内悬浮球 (Warframe 手游)：开启后屏幕边缘显示可拖动悬浮球，切入游戏后点一下即可截屏识别（支持全屏与手动框选），0% 后台常驻占用。",
                                "• In-game Floating Bubble (Warframe Mobile): Shows a draggable edge bubble; tap in-game to capture & OCR (full-screen or manual crop) with 0% background idle load."
                            ),
                            style = MaterialTheme.typography.bodySmall,
                            color = TextSecondary
                        )
                        Text(
                            tr(
                                "• PC / 主机伴侣模式：无需悬浮窗权限，直接拍电脑/电视屏幕或选游戏截图，离线识别紫卡估值、开核桃 4 选 1 与仓库 Prime 部件。",
                                "• PC / Console Companion Mode: No overlay permission required — snap your monitor/TV or pick a screenshot to offline-OCR Rivens, 4-pick Relics, and Prime inventory."
                            ),
                            style = MaterialTheme.typography.bodySmall,
                            color = TextSecondary
                        )
                    }

                    Row(
                        modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        OcrScanMode.entries.forEach { mode ->
                            val isModeSelected = scanMode == mode
                            FilterChip(
                                selected = isModeSelected,
                                onClick = {
                                    scanMode = mode
                                    prefsStore.ocrMode = mode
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
                                    selected = isModeSelected,
                                    borderColor = BorderInk,
                                    selectedBorderColor = BorderInk
                                ),
                                label = {
                                    Text(
                                        text = modeLabel(mode),
                                        style = MaterialTheme.typography.labelMedium,
                                        maxLines = 1,
                                        softWrap = false
                                    )
                                }
                            )
                        }
                    }

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        if (!hasOverlayPerm) {
                            OutlinedButton(
                                onClick = {
                                    val intent = Intent(
                                        Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                                        Uri.parse("package:${context.packageName}")
                                    )
                                    context.startActivity(intent)
                                    hasOverlayPerm = Settings.canDrawOverlays(context)
                                },
                                modifier = Modifier.weight(1f).heightIn(min = 38.dp),
                                border = BorderStroke(1.dp, BorderInk),
                                contentPadding = PaddingValues(horizontal = 8.dp, vertical = 6.dp)
                            ) {
                                Text(tr("1. 授予悬浮窗", "1. Grant Overlay"), style = MaterialTheme.typography.labelLarge, color = TextPrimary, maxLines = 1, softWrap = false)
                            }
                        }
                        if (!overlayActive) {
                            Button(
                                onClick = {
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
                                },
                                modifier = Modifier.weight(1f).heightIn(min = 38.dp),
                                colors = ButtonDefaults.buttonColors(containerColor = OrokinGold, contentColor = OnAccentText),
                                contentPadding = PaddingValues(horizontal = 8.dp, vertical = 6.dp)
                            ) {
                                Text(tr("启动悬浮球", "Start Bubble"), style = MaterialTheme.typography.labelLarge, maxLines = 1, softWrap = false)
                            }
                        } else {
                            OutlinedButton(
                                onClick = {
                                    onRequestStopOverlay()
                                    overlayActive = false
                                },
                                modifier = Modifier.weight(1f).heightIn(min = 38.dp),
                                border = BorderStroke(1.dp, BorderInk),
                                contentPadding = PaddingValues(horizontal = 8.dp, vertical = 6.dp)
                            ) {
                                Text(tr("停止悬浮球", "Stop Bubble"), style = MaterialTheme.typography.labelLarge, color = TextPrimary, maxLines = 1, softWrap = false)
                            }
                        }
                    }

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        Button(
                            onClick = onTakePhoto,
                            modifier = Modifier.weight(1f).heightIn(min = 38.dp),
                            colors = ButtonDefaults.buttonColors(containerColor = OrokinGold, contentColor = OnAccentText),
                            contentPadding = PaddingValues(horizontal = 8.dp, vertical = 6.dp)
                        ) {
                            Icon(Icons.Default.CameraAlt, contentDescription = null)
                            Spacer(Modifier.width(6.dp))
                            Text(tr("拍照识图", "Take Photo"), style = MaterialTheme.typography.labelLarge, maxLines = 1, softWrap = false)
                        }
                        OutlinedButton(
                            onClick = onPickGallery,
                            modifier = Modifier.weight(1f).heightIn(min = 38.dp),
                            border = BorderStroke(1.dp, BorderInk),
                            contentPadding = PaddingValues(horizontal = 8.dp, vertical = 6.dp)
                        ) {
                            Icon(Icons.Default.PhotoLibrary, contentDescription = null, tint = TextPrimary)
                            Spacer(Modifier.width(6.dp))
                            Text(tr("相册选图", "Gallery"), style = MaterialTheme.typography.labelLarge, color = TextPrimary, maxLines = 1, softWrap = false)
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
                Card(
                    colors = CardDefaults.cardColors(containerColor = SurfaceElevated),
                    border = BorderStroke(1.dp, BorderInk)
                ) {
                    Column(Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = cardPadV), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        val wDisplay = pickLang(ev.weapon.zhName, ev.weapon.enName)
                        Text(
                            tr(
                                "$wDisplay · 总评 ${ev.overallGrade} (${ev.overallScore.toInt()}分)",
                                "$wDisplay · Grade ${ev.overallGrade} (${ev.overallScore.toInt()} pts)"
                            ),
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
                            modifier = Modifier.fillMaxWidth().heightIn(min = 38.dp),
                            colors = ButtonDefaults.buttonColors(containerColor = OrokinGold, contentColor = OnAccentText),
                            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 8.dp)
                        ) { Text(tr("导入到「紫卡估值 & 配装优化」", "Import to Riven & Build"), maxLines = 1, softWrap = false) }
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
                    tr(
                        "识别结果 (${primeResults.size} 项 · 合计 ${"%.0f".format(totalPlat)} 白金 / $totalDucats 杜卡)",
                        "OCR Results (${primeResults.size} items · Total ${"%.0f".format(totalPlat)}p / $totalDucats Ducats)"
                    ),
                    color = OrokinGold,
                    fontWeight = FontWeight.Bold
                )
            }
            items(primeResults) { m ->
                val it = m.item ?: return@items
                val vaultTag = if (it.vaulted) tr(" [入库]", " [Vaulted]") else ""
                val primaryName = pickLang(it.zhName, it.enName)
                val secondaryName = if (isEnglish()) it.zhName else it.enName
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
                            Text("$primaryName$vaultTag", fontWeight = FontWeight.Bold, color = TextPrimary)
                            if (secondaryName.isNotBlank() && secondaryName != primaryName) {
                                Text(secondaryName, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                            }
                        }
                        Column(horizontalAlignment = Alignment.End) {
                            Text(tr("${"%.1f".format(it.platPrice)} 白金", "${"%.1f".format(it.platPrice)}p"), color = OrokinGold, fontWeight = FontWeight.Bold, maxLines = 1, softWrap = false)
                            Text(tr("${it.ducats} 杜卡", "${it.ducats} Ducats"), color = VoidCyan, style = MaterialTheme.typography.labelSmall, maxLines = 1, softWrap = false)
                        }
                    }
                }
            }
        }

        // Collapsible Raw OCR text (default collapsed)
        if (ocrRawLines.isNotEmpty()) {
            item {
                Card(
                    colors = CardDefaults.cardColors(containerColor = SurfaceCard),
                    border = BorderStroke(1.dp, BorderInk)
                ) {
                    Column(Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = cardPadV), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth().clickable { rawOcrExpanded = !rawOcrExpanded },
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text(
                                tr("原始 OCR 文本 (${ocrRawLines.size} 行)", "Raw OCR Text (${ocrRawLines.size} lines)"),
                                style = MaterialTheme.typography.labelMedium,
                                color = TextSecondary,
                                modifier = Modifier.weight(1f)
                            )
                            Text(
                                if (rawOcrExpanded) tr("[▼ 收起]", "[▼ Hide]") else tr("[▶ 展开]", "[▶ Open]"),
                                style = MaterialTheme.typography.labelSmall,
                                color = VoidCyan,
                                fontWeight = FontWeight.Bold,
                                maxLines = 1,
                                softWrap = false
                            )
                        }
                        if (rawOcrExpanded) {
                            HorizontalDivider(color = BorderInk.copy(alpha = 0.35f), thickness = 1.dp)
                            Text(ocrRawLines.joinToString("\n"), style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                        }
                    }
                }
            }
        }
    }
}
