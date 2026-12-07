package com.yjgame.rivenlens

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.media.projection.MediaProjectionManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.CameraEnhance
import androidx.compose.material.icons.filled.Public
import androidx.compose.material.icons.filled.Schedule
import androidx.compose.material.icons.filled.Storefront
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import com.yjgame.rivenlens.core.RivenStatInput
import com.yjgame.rivenlens.overlay.FloatingBubbleService
import com.yjgame.rivenlens.ui.screens.ArbitrationScreen
import com.yjgame.rivenlens.ui.screens.MyOrdersScreen
import com.yjgame.rivenlens.ui.screens.OcrHubScreen
import com.yjgame.rivenlens.ui.screens.RivenToolsScreen
import com.yjgame.rivenlens.ui.screens.WorldStateScreen
import com.yjgame.rivenlens.ui.theme.ObsidianBg
import com.yjgame.rivenlens.ui.theme.OrokinGold
import com.yjgame.rivenlens.ui.theme.RivenLensTheme
import com.yjgame.rivenlens.ui.theme.SurfaceCard
import java.io.File

private enum class MainTab(val label: String, val icon: ImageVector) {
    WORLD("世界", Icons.Default.Public),
    ARBITRATION("仲裁", Icons.Default.Schedule),
    ORDERS("挂单", Icons.Default.Storefront),
    TOOLS("查价配装", Icons.Default.Build),
    OCR("识图", Icons.Default.CameraEnhance)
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

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val app = application as RivenLensApp

        setContent {
            RivenLensTheme {
                var currentTab by remember { mutableStateOf(MainTab.WORLD) }
                var importedWeapon by remember { mutableStateOf<String?>(null) }
                var importedRank by remember { mutableIntStateOf(8) }
                var importedStats by remember { mutableStateOf<List<RivenStatInput>>(emptyList()) }

                Scaffold(
                    containerColor = ObsidianBg,
                    bottomBar = {
                        NavigationBar(containerColor = SurfaceCard) {
                            MainTab.entries.forEach { tab ->
                                NavigationBarItem(
                                    selected = currentTab == tab,
                                    onClick = { currentTab = tab },
                                    icon = { Icon(tab.icon, contentDescription = tab.label) },
                                    label = { Text(tab.label, maxLines = 1) },
                                    colors = NavigationBarItemDefaults.colors(
                                        selectedIconColor = OrokinGold,
                                        selectedTextColor = OrokinGold
                                    )
                                )
                            }
                        }
                    }
                ) { innerPadding ->
                    Box(Modifier.fillMaxSize().padding(innerPadding)) {
                        when (currentTab) {
                            MainTab.WORLD -> WorldStateScreen(app.assetStore, app.prefsStore)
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
                                importedStats = importedStats
                            )
                            MainTab.OCR -> OcrHubScreen(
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
                                }
                            )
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
