package com.yjgame.rivenlens

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.media.projection.MediaProjectionManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.MenuBook
import androidx.compose.material.icons.filled.Public
import androidx.compose.material.icons.filled.Schedule
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Storefront
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import com.yjgame.rivenlens.core.AlertWorker
import com.yjgame.rivenlens.core.RivenStatInput
import com.yjgame.rivenlens.overlay.FloatingBubbleService
import com.yjgame.rivenlens.ui.i18n.setAppLanguage
import com.yjgame.rivenlens.ui.i18n.tr
import com.yjgame.rivenlens.ui.screens.ArbitrationScreen
import com.yjgame.rivenlens.ui.screens.CodexHubScreen
import com.yjgame.rivenlens.ui.screens.MyOrdersScreen
import com.yjgame.rivenlens.ui.screens.OcrHubScreen
import com.yjgame.rivenlens.ui.screens.RivenToolsScreen
import com.yjgame.rivenlens.ui.screens.WorldStateScreen
import com.yjgame.rivenlens.ui.theme.BorderInk
import com.yjgame.rivenlens.ui.theme.DarkGoldPalette
import com.yjgame.rivenlens.ui.theme.ObsidianBg
import com.yjgame.rivenlens.ui.theme.OrokinGold
import com.yjgame.rivenlens.ui.theme.RivenLensTheme
import com.yjgame.rivenlens.ui.theme.SurfaceCard
import com.yjgame.rivenlens.ui.theme.SurfaceElevated
import com.yjgame.rivenlens.ui.theme.TextPrimary
import com.yjgame.rivenlens.ui.theme.TextSecondary
import com.yjgame.rivenlens.ui.theme.resolvePalette
import java.io.File
import kotlin.math.abs
import kotlinx.coroutines.launch

private enum class MainTab(
    val labelZh: String,
    val labelEn: String,
    val labelTw: String,
    val icon: ImageVector
) {
    WORLD("世界", "World", "世界", Icons.Default.Public),
    CODEX("百科", "Codex", "百科", Icons.Default.MenuBook),
    ARBITRATION("仲裁", "Arbi", "仲裁", Icons.Default.Schedule),
    ORDERS("挂单", "Orders", "掛單", Icons.Default.Storefront),
    TOOLS("工具", "Tools", "工具", Icons.Default.Build),
    SETTINGS("设置", "Settings", "設定", Icons.Filled.Settings);

    fun localizedLabel(): String = tr(labelZh, labelEn, labelTw)
}

class MainActivity : ComponentActivity() {

    private var pendingOcrBitmapState = mutableStateOf<Bitmap?>(null)
    private var cameraPhotoUri: Uri? = null

    private val mediaProjectionLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { res ->
        if (res.resultCode == Activity.RESULT_OK && res.data != null) {
            val svcIntent = Intent(this, FloatingBubbleService::class.java).apply {
                action = FloatingBubbleService.ACTION_START
                putExtra(FloatingBubbleService.EXTRA_RESULT_CODE, res.resultCode)
                putExtra(FloatingBubbleService.EXTRA_RESULT_DATA, res.data)
            }
            ContextCompat.startForegroundService(this, svcIntent)
        }
    }

    private val notificationPermLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { _ ->
        val mgr = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        mediaProjectionLauncher.launch(mgr.createScreenCaptureIntent())
    }

    private val galleryLauncher = registerForActivityResult(
        ActivityResultContracts.GetContent()
    ) { uri ->
        if (uri != null) {
            pendingOcrBitmapState.value = decodeSampledBitmap(uri, maxDim = 2048)
        }
    }

    private val cameraLauncher = registerForActivityResult(
        ActivityResultContracts.TakePicture()
    ) { ok ->
        val uri = cameraPhotoUri
        if (ok && uri != null) {
            pendingOcrBitmapState.value = decodeSampledBitmap(uri, maxDim = 2048)
        }
    }

    private fun applySystemBars(themeMode: String) {
        val palette = resolvePalette(themeMode)
        if (palette.isLight) {
            enableEdgeToEdge(
                statusBarStyle = SystemBarStyle.light(
                    palette.bg.toArgb(),
                    DarkGoldPalette.bg.toArgb()
                ),
                navigationBarStyle = SystemBarStyle.light(
                    palette.surface.toArgb(),
                    DarkGoldPalette.surface.toArgb()
                )
            )
        } else {
            enableEdgeToEdge(
                statusBarStyle = SystemBarStyle.dark(palette.bg.toArgb()),
                navigationBarStyle = SystemBarStyle.dark(palette.surface.toArgb())
            )
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val app = application as RivenLensApp
        setAppLanguage(app.prefsStore.languageMode)
        AlertWorker.ensureChannel(this)
        AlertWorker.syncSchedule(this, app.prefsStore)
        applySystemBars(app.prefsStore.themeMode)

        setContent {
            var themeMode by remember { mutableStateOf(app.prefsStore.themeMode) }
            var languageMode by remember { mutableStateOf(app.prefsStore.languageMode) }
            var fontScale by remember { mutableFloatStateOf(app.prefsStore.fontScale) }

            LaunchedEffect(themeMode) {
                applySystemBars(themeMode)
            }
            LaunchedEffect(languageMode) {
                setAppLanguage(languageMode)
            }

            RivenLensTheme(themeMode = themeMode, fontScale = fontScale) {
                val config = LocalConfiguration.current
                val isCompactHeight =
                    config.orientation == Configuration.ORIENTATION_LANDSCAPE ||
                        config.screenHeightDp < 500
                val tabs = MainTab.entries
                val pagerState = rememberPagerState(initialPage = 0, pageCount = { tabs.size })
                val coroutineScope = rememberCoroutineScope()
                var currentTab by remember { mutableStateOf(MainTab.WORLD) }
                var importedWeapon by remember { mutableStateOf<String?>(null) }
                var importedRank by remember { mutableIntStateOf(8) }
                var importedStats by remember { mutableStateOf<List<RivenStatInput>>(emptyList()) }
                var pendingPriceQuery by remember { mutableStateOf("") }

                LaunchedEffect(pagerState.currentPage) {
                    currentTab = tabs[pagerState.currentPage]
                }

                val pagerContent: @Composable () -> Unit = {
                    HorizontalPager(
                        state = pagerState,
                        modifier = Modifier.fillMaxSize(),
                        beyondViewportPageCount = 1,
                        userScrollEnabled = false
                    ) { page ->
                        when (tabs[page]) {
                            MainTab.WORLD -> WorldStateScreen(app.assetStore, app.prefsStore)
                            MainTab.CODEX -> CodexHubScreen(
                                onJumpToPriceSearch = { query ->
                                    pendingPriceQuery = query
                                    currentTab = MainTab.TOOLS
                                    coroutineScope.launch {
                                        pagerState.animateScrollToPage(MainTab.TOOLS.ordinal)
                                    }
                                }
                            )
                            MainTab.ARBITRATION -> ArbitrationScreen(app.arbitrationClient)
                            MainTab.ORDERS -> MyOrdersScreen(app.wmOrdersClient, app.prefsStore)
                            MainTab.TOOLS -> RivenToolsScreen(
                                assetStore = app.assetStore,
                                evaluator = app.rivenEvaluator,
                                primeMatcher = app.primeMatcher,
                                buildOptimizer = app.buildOptimizer,
                                wmOrdersClient = app.wmOrdersClient,
                                importedWeaponName = importedWeapon,
                                importedRank = importedRank,
                                importedStats = importedStats,
                                initialPriceQuery = pendingPriceQuery,
                                onConsumedPriceQuery = { pendingPriceQuery = "" },
                                fontScale = fontScale,
                                onFontScaleChange = { newScale ->
                                    val clamped = newScale.coerceIn(0.85f, 1.30f)
                                    fontScale = clamped
                                    app.prefsStore.fontScale = clamped
                                }
                            )
                            MainTab.SETTINGS -> OcrHubScreen(
                                prefsStore = app.prefsStore,
                                evaluator = app.rivenEvaluator,
                                primeMatcher = app.primeMatcher,
                                pendingBitmap = pendingOcrBitmapState.value,
                                onConsumePendingBitmap = { pendingOcrBitmapState.value = null },
                                onRequestStartOverlay = { requestMediaProjection() },
                                onRequestStopOverlay = {
                                    startService(
                                        Intent(this@MainActivity, FloatingBubbleService::class.java).apply {
                                            action = FloatingBubbleService.ACTION_STOP
                                        }
                                    )
                                },
                                onPickGallery = { galleryLauncher.launch("image/*") },
                                onTakePhoto = { launchCamera() },
                                onImportRivenToTools = { wName, rnk, sts ->
                                    importedWeapon = wName
                                    importedRank = rnk
                                    importedStats = sts
                                    currentTab = MainTab.TOOLS
                                    coroutineScope.launch {
                                        pagerState.animateScrollToPage(MainTab.TOOLS.ordinal)
                                    }
                                },
                                themeMode = themeMode,
                                onThemeChange = { newMode ->
                                    themeMode = newMode
                                    app.prefsStore.themeMode = newMode
                                },
                                languageMode = languageMode,
                                onLanguageChange = { newLang ->
                                    languageMode = newLang
                                    app.prefsStore.languageMode = newLang
                                    setAppLanguage(newLang)
                                },
                                fontScale = fontScale,
                                onFontScaleChange = { newScale ->
                                    val clamped = newScale.coerceIn(0.85f, 1.30f)
                                    fontScale = clamped
                                    app.prefsStore.fontScale = clamped
                                }
                            )
                        }
                    }
                }

                Surface(
                    modifier = Modifier.fillMaxSize(),
                    color = MaterialTheme.colorScheme.background
                ) {
                    if (isCompactHeight) {
                        Row(
                            modifier = Modifier
                                .fillMaxSize()
                                .windowInsetsPadding(WindowInsets.safeDrawing)
                        ) {
                            NavigationRail(
                                modifier = Modifier.width(68.dp),
                                containerColor = SurfaceCard,
                                contentColor = TextPrimary,
                                windowInsets = WindowInsets(0)
                            ) {
                                Column(
                                    modifier = Modifier
                                        .fillMaxHeight()
                                        .verticalScroll(rememberScrollState())
                                        .padding(vertical = 4.dp),
                                    horizontalAlignment = Alignment.CenterHorizontally,
                                    verticalArrangement = Arrangement.spacedBy(2.dp)
                                ) {
                                    tabs.forEachIndexed { index, tab ->
                                        val label = tab.localizedLabel()
                                        NavigationRailItem(
                                            selected = currentTab == tab,
                                            onClick = {
                                                currentTab = tab
                                                if (pagerState.currentPage != index) {
                                                    coroutineScope.launch {
                                                        pagerState.animateScrollToPage(index)
                                                    }
                                                }
                                            },
                                            icon = { Icon(tab.icon, contentDescription = label) },
                                            label = {
                                                Text(
                                                    text = label,
                                                    maxLines = 1,
                                                    softWrap = false,
                                                    fontSize = 10.sp
                                                )
                                            },
                                            colors = NavigationRailItemDefaults.colors(
                                                selectedIconColor = OrokinGold,
                                                selectedTextColor = OrokinGold,
                                                unselectedIconColor = TextSecondary,
                                                unselectedTextColor = TextSecondary,
                                                indicatorColor = SurfaceElevated
                                            )
                                        )
                                    }
                                }
                            }
                            VerticalDivider(thickness = 1.dp, color = BorderInk)
                            Box(
                                modifier = Modifier
                                    .weight(1f)
                                    .fillMaxHeight()
                            ) {
                                pagerContent()
                            }
                        }
                    } else {
                        Scaffold(
                            containerColor = ObsidianBg,
                            contentWindowInsets = WindowInsets.safeDrawing,
                            bottomBar = {
                                val navDragThresholdPx = with(LocalDensity.current) { 48.dp.toPx() }
                                Column(
                                    modifier = Modifier.pointerInput(pagerState, navDragThresholdPx) {
                                        var totalDrag = 0f
                                        detectHorizontalDragGestures(
                                            onDragStart = { totalDrag = 0f },
                                            onDragCancel = { totalDrag = 0f },
                                            onDragEnd = {
                                                if (abs(totalDrag) > navDragThresholdPx) {
                                                    val current = pagerState.currentPage
                                                    val next = if (totalDrag < 0f) {
                                                        (current + 1).coerceAtMost(tabs.lastIndex)
                                                    } else {
                                                        (current - 1).coerceAtLeast(0)
                                                    }
                                                    if (next != current) {
                                                        currentTab = tabs[next]
                                                        coroutineScope.launch {
                                                            pagerState.animateScrollToPage(next)
                                                        }
                                                    }
                                                }
                                                totalDrag = 0f
                                            },
                                            onHorizontalDrag = { _, dragAmount ->
                                                totalDrag += dragAmount
                                            }
                                        )
                                    }
                                ) {
                                    HorizontalDivider(thickness = 1.dp, color = BorderInk)
                                    NavigationBar(
                                        containerColor = SurfaceCard,
                                        contentColor = TextPrimary
                                    ) {
                                        tabs.forEachIndexed { index, tab ->
                                            val label = tab.localizedLabel()
                                            NavigationBarItem(
                                                selected = currentTab == tab,
                                                onClick = {
                                                    currentTab = tab
                                                    if (pagerState.currentPage != index) {
                                                        coroutineScope.launch {
                                                            pagerState.animateScrollToPage(index)
                                                        }
                                                    }
                                                },
                                                icon = { Icon(tab.icon, contentDescription = label) },
                                                label = {
                                                    Text(
                                                        text = label,
                                                        style = MaterialTheme.typography.labelSmall,
                                                        maxLines = 1,
                                                        softWrap = false
                                                    )
                                                },
                                                colors = NavigationBarItemDefaults.colors(
                                                    selectedIconColor = OrokinGold,
                                                    selectedTextColor = OrokinGold,
                                                    unselectedIconColor = TextSecondary,
                                                    unselectedTextColor = TextSecondary,
                                                    indicatorColor = SurfaceElevated
                                                )
                                            )
                                        }
                                    }
                                }
                            }
                        ) { innerPadding ->
                            Box(
                                modifier = Modifier
                                    .fillMaxSize()
                                    .padding(innerPadding)
                                    .consumeWindowInsets(innerPadding)
                                    .imePadding()
                            ) {
                                pagerContent()
                            }
                        }
                    }
                }
            }
        }
    }

    private fun requestMediaProjection() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            notificationPermLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
            return
        }
        val mgr = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        mediaProjectionLauncher.launch(mgr.createScreenCaptureIntent())
    }

    private fun decodeSampledBitmap(uri: Uri, maxDim: Int): Bitmap? {
        return try {
            val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            contentResolver.openInputStream(uri)?.use { BitmapFactory.decodeStream(it, null, bounds) }
            var sample = 1
            while (bounds.outWidth / sample > maxDim || bounds.outHeight / sample > maxDim) {
                sample *= 2
            }
            val opts = BitmapFactory.Options().apply { inSampleSize = sample }
            contentResolver.openInputStream(uri)?.use { BitmapFactory.decodeStream(it, null, opts) }
        } catch (_: Exception) {
            null
        }
    }

    private fun launchCamera() {
        val dir = File(cacheDir, "camera").apply { mkdirs() }
        val file = File(dir, "capture_${System.currentTimeMillis()}.jpg")
        val uri = FileProvider.getUriForFile(this, "${packageName}.fileprovider", file)
        cameraPhotoUri = uri
        cameraLauncher.launch(uri)
    }
}
