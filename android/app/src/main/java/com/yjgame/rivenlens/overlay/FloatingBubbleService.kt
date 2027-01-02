package com.yjgame.rivenlens.overlay

import android.annotation.SuppressLint
import android.app.Activity
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.content.res.Configuration
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.PixelFormat
import android.graphics.RectF
import android.graphics.drawable.GradientDrawable
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.util.DisplayMetrics
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.core.app.NotificationCompat
import com.yjgame.rivenlens.MainActivity
import com.yjgame.rivenlens.R
import com.yjgame.rivenlens.RivenLensApp
import com.yjgame.rivenlens.core.LocalOcrEngine
import com.yjgame.rivenlens.data.OcrScanMode
import com.yjgame.rivenlens.ui.i18n.pickLang
import com.yjgame.rivenlens.ui.i18n.tr
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * Foreground MediaProjection service providing a draggable floating bubble
 * over Warframe Mobile (or any app) with:
 * - Single tap: instant frame capture using saved default ROI (or mode safe area)
 * - Long press (or Inventory Snip tap / card "✂ 框选"): full-screen freeze-frame manual crop & ROI calibration
 * - Offline ML Kit OCR + collapsible debug panel (cropped thumbnail & raw lines)
 */
class FloatingBubbleService : Service() {

    companion object {
        const val ACTION_START = "com.yjgame.rivenlens.action.START_OVERLAY"
        const val ACTION_STOP = "com.yjgame.rivenlens.action.STOP_OVERLAY"
        const val EXTRA_RESULT_CODE = "extra_result_code"
        const val EXTRA_RESULT_DATA = "extra_result_data"
        private const val CHANNEL_ID = "riven_lens_overlay"
        private const val NOTIF_ID = 1001
        private const val LONG_PRESS_MS = 420L

        @Volatile
        var isRunning: Boolean = false
            private set

        /**
         * Computes target upscaled dimensions for small cropped bitmaps (< 1000px on either side),
         * scaling proportionally by 1.5x ~ 2.0x (capped at 2400px max side to prevent OOM).
         */
        fun computeOcrUpscaledSize(width: Int, height: Int): Pair<Int, Int> {
            val w = width.coerceAtLeast(1)
            val h = height.coerceAtLeast(1)
            if (w >= 1000 && h >= 1000) return w to h
            val minSide = min(w, h).toFloat()
            val desiredScale = (1000f / minSide).coerceIn(1.5f, 2.0f)
            val maxSide = max(w, h).toFloat()
            val safeScale = if (maxSide * desiredScale > 2400f) {
                (2400f / maxSide).coerceAtLeast(1.0f)
            } else {
                desiredScale
            }
            return (w * safeScale).roundToInt().coerceAtLeast(1) to (h * safeScale).roundToInt().coerceAtLeast(1)
        }
    }

    private lateinit var windowManager: WindowManager
    private var mediaProjection: MediaProjection? = null
    private var projectionCallback: MediaProjection.Callback? = null
    private var virtualDisplay: VirtualDisplay? = null
    private var imageReader: ImageReader? = null
    private var captureWidth: Int = 1080
    private var captureHeight: Int = 1920
    private var lastCapturedFrame: Bitmap? = null
    private var debugThumbBitmap: Bitmap? = null
    private var frozenCropBitmap: Bitmap? = null

    @Volatile
    private var isCapturing: Boolean = false
    private var bubbleView: View? = null
    private var resultCardView: View? = null
    private var freezeCropRootView: View? = null
    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private val mainHandler = Handler(Looper.getMainLooper())

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        windowManager = getSystemService(Context.WINDOW_SERVICE) as WindowManager
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        mediaProjection?.let { mp ->
            ensureCaptureSessionMatchesDisplay(mp)
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopSelf()
            return START_NOT_STICKY
        }

        startForegroundCompat()

        val resultCode = intent?.getIntExtra(EXTRA_RESULT_CODE, Activity.RESULT_CANCELED) ?: Activity.RESULT_CANCELED
        val resultData: Intent? = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            intent?.getParcelableExtra(EXTRA_RESULT_DATA, Intent::class.java)
        } else {
            @Suppress("DEPRECATION")
            intent?.getParcelableExtra(EXTRA_RESULT_DATA)
        }

        if (resultCode == Activity.RESULT_OK && resultData != null) {
            val mgr = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
            unregisterProjection()
            val mp = mgr.getMediaProjection(resultCode, resultData)
            if (mp != null) {
                val cb = object : MediaProjection.Callback() {
                    override fun onStop() {
                        mainHandler.post {
                            releaseCaptureSession()
                            mediaProjection = null
                            projectionCallback = null
                            showResultCard(
                                tr("录屏授权已结束", "Screen Capture Ended"),
                                tr("如需继续截屏识图，请返回裂罅透镜重新开启悬浮球。", "Return to Riven Lens to restart the floating bubble for screen OCR.")
                            )
                        }
                    }
                }
                mp.registerCallback(cb, mainHandler)
                mediaProjection = mp
                projectionCallback = cb
                initPersistentCaptureSession(mp)
            }
        }

        showFloatingBubble()
        isRunning = true
        return START_STICKY
    }

    private fun startForegroundCompat() {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (nm.getNotificationChannel(CHANNEL_ID) == null) {
            val ch = NotificationChannel(
                CHANNEL_ID,
                getString(R.string.overlay_channel_name),
                NotificationManager.IMPORTANCE_LOW
            )
            nm.createNotificationChannel(ch)
        }
        val openIntent = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE
        )
        val stopIntent = PendingIntent.getService(
            this,
            1,
            Intent(this, FloatingBubbleService::class.java).apply { action = ACTION_STOP },
            PendingIntent.FLAG_IMMUTABLE
        )
        val notif: Notification = NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_menu_search)
            .setContentTitle(getString(R.string.overlay_notif_title))
            .setContentText(getString(R.string.overlay_notif_text))
            .setContentIntent(openIntent)
            .addAction(android.R.drawable.ic_menu_close_clear_cancel, tr("关闭悬浮球", "Stop Bubble"), stopIntent)
            .setOngoing(true)
            .build()

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(NOTIF_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)
        } else {
            startForeground(NOTIF_ID, notif)
        }
    }

    @SuppressLint("ClickableViewAccessibility")
    private fun showFloatingBubble() {
        if (bubbleView != null) return
        val density = resources.displayMetrics.density
        val sizePx = (52 * density).toInt()

        val tv = TextView(this).apply {
            text = tr("透镜", "Lens")
            textSize = 12f
            setTextColor(Color.parseColor("#FFD4AF37"))
            gravity = Gravity.CENTER
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(Color.parseColor("#DD161B22"))
                setStroke((2 * density).toInt(), Color.parseColor("#FFD4AF37"))
            }
        }

        val params = WindowManager.LayoutParams(
            sizePx,
            sizePx,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE,
            PixelFormat.TRANSLUCENT
        ).apply {
            gravity = Gravity.TOP or Gravity.START
            x = (16 * density).toInt()
            y = (220 * density).toInt()
        }

        var initX = 0
        var initY = 0
        var touchX = 0f
        var touchY = 0f
        var moved = false
        var longPressTriggered = false

        val longPressRunnable = Runnable {
            if (!moved) {
                longPressTriggered = true
                tv.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
                onBubbleLongPressed()
            }
        }

        tv.setOnTouchListener { _, ev ->
            when (ev.action) {
                MotionEvent.ACTION_DOWN -> {
                    initX = params.x
                    initY = params.y
                    touchX = ev.rawX
                    touchY = ev.rawY
                    moved = false
                    longPressTriggered = false
                    mainHandler.postDelayed(longPressRunnable, LONG_PRESS_MS)
                    true
                }
                MotionEvent.ACTION_MOVE -> {
                    val dx = (ev.rawX - touchX).toInt()
                    val dy = (ev.rawY - touchY).toInt()
                    if (abs(dx) > 10 || abs(dy) > 10) {
                        moved = true
                        mainHandler.removeCallbacks(longPressRunnable)
                    }
                    params.x = initX + dx
                    params.y = initY + dy
                    windowManager.updateViewLayout(tv, params)
                    true
                }
                MotionEvent.ACTION_UP -> {
                    mainHandler.removeCallbacks(longPressRunnable)
                    if (!moved && !longPressTriggered) {
                        onBubbleClicked()
                    }
                    true
                }
                MotionEvent.ACTION_CANCEL -> {
                    mainHandler.removeCallbacks(longPressRunnable)
                    true
                }
                else -> false
            }
        }

        windowManager.addView(tv, params)
        bubbleView = tv
    }

    private fun onBubbleClicked() {
        val app = application as RivenLensApp
        val mode = app.prefsStore.ocrMode
        dismissResultCard()
        if (mode == OcrScanMode.INVENTORY_SNIP) {
            startFreezeCropFlow(mode)
        } else {
            captureAndRecognize(mode)
        }
    }

    private fun onBubbleLongPressed() {
        val app = application as RivenLensApp
        val mode = app.prefsStore.ocrMode
        startFreezeCropFlow(mode)
    }

    /**
     * Step 1 of freeze-frame manual crop:
     * Hide bubble & result card -> wait 80ms -> capture full physical screen -> show full-screen freeze crop overlay.
     */
    private fun startFreezeCropFlow(mode: OcrScanMode) {
        if (isCapturing) return
        val mp = mediaProjection
        if (mp == null) {
            showResultCard(
                tr("未授予录屏权限", "Screen Capture Permission Missing"),
                tr("请返回裂罅透镜 App 重新开启悬浮球录屏授权。", "Return to Riven Lens to grant screen capture permission.")
            )
            return
        }

        isCapturing = true
        dismissResultCard()
        dismissFreezeCropOverlay()
        bubbleView?.visibility = View.INVISIBLE

        mainHandler.postDelayed({
            captureSingleFrame(mp) { bitmap ->
                isCapturing = false
                if (bitmap == null) {
                    bubbleView?.visibility = View.VISIBLE
                    showResultCard(
                        tr("截屏失败", "Capture Failed"),
                        tr("无法获取当前屏幕帧，请稍微滑动画面后重试。", "Unable to capture screen frame. Slightly scroll and retry.")
                    )
                    return@captureSingleFrame
                }
                showFreezeCropOverlay(mode, bitmap)
            }
        }, 80L)
    }

    /**
     * Full-screen freeze-frame crop overlay with FIT_XY 1:1 frozen screenshot canvas,
     * interactive box drawing / dragging / 4-corner resizing, and bottom action bar.
     */
    private fun showFreezeCropOverlay(mode: OcrScanMode, frozenBitmap: Bitmap) {
        dismissFreezeCropOverlay()
        frozenCropBitmap = frozenBitmap
        val app = application as RivenLensApp
        val isLandscape = frozenBitmap.width > frozenBitmap.height
        val savedNormRoi = app.prefsStore.getSavedRoi(mode, isLandscape)
        val density = resources.displayMetrics.density

        val root = FrameLayout(this)

        // Layer 0: Full-screen frozen screenshot canvas (FIT_XY aligns 1:1 with physical screen bounds)
        val bgImageView = ImageView(this).apply {
            setImageBitmap(frozenBitmap)
            scaleType = ImageView.ScaleType.FIT_XY
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
        }
        root.addView(bgImageView)

        // Layer 1: Interactive crop mask & corner handles
        val cropView = FreezeCropOverlayView(
            context = this,
            initialNormalizedRoi = savedNormRoi,
            modeLabel = mode.localizedLabel()
        ).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
        }
        root.addView(cropView)

        // Layer 2: Bottom action bar ("取消" | "立即识别" | "存为默认并识别")
        val actionBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            val hPad = (12 * density).toInt()
            val vPad = (8 * density).toInt()
            setPadding(hPad, vPad, hPad, vPad)
            background = GradientDrawable().apply {
                cornerRadius = 16 * density
                setColor(Color.parseColor("#E60D1117"))
                setStroke((1.2f * density).toInt(), Color.parseColor("#FFD4AF37"))
            }
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL
            ).apply {
                bottomMargin = (28 * density).toInt()
            }
        }

        fun makeActionButton(label: String, bgHex: String, fgHex: String, onClick: () -> Unit): TextView {
            return TextView(this).apply {
                text = label
                textSize = 13f
                setTextColor(Color.parseColor(fgHex))
                gravity = Gravity.CENTER
                val hp = (14 * density).toInt()
                val vp = (9 * density).toInt()
                setPadding(hp, vp, hp, vp)
                background = GradientDrawable().apply {
                    cornerRadius = 10 * density
                    setColor(Color.parseColor(bgHex))
                }
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT
                ).apply {
                    marginStart = (4 * density).toInt()
                    marginEnd = (4 * density).toInt()
                }
                setOnClickListener { onClick() }
            }
        }

        val btnCancel = makeActionButton(tr("取消", "Cancel"), "#334155", "#E2E8F0") {
            dismissFreezeCropOverlay()
            bubbleView?.visibility = View.VISIBLE
        }

        fun runCropOcr(saveAsDefault: Boolean) {
            val normRect = cropView.getNormalizedSelection()
            if (normRect == null) {
                Toast.makeText(this, tr("请先在屏幕上拖动画出识别选框", "Drag on screen to draw a selection box first"), Toast.LENGTH_SHORT).show()
                return
            }
            if (saveAsDefault) {
                app.prefsStore.saveRoi(mode, isLandscape, normRect)
                Toast.makeText(
                    this,
                    tr("已存为「${mode.labelZh}」默认识别区域", "Saved as default ROI for ${mode.localizedLabel()}"),
                    Toast.LENGTH_SHORT
                ).show()
            }
            // Detach bitmap ownership from overlay before dismissing so we can crop safely
            val bmpToProcess = frozenCropBitmap
            frozenCropBitmap = null
            dismissFreezeCropOverlay()
            bubbleView?.visibility = View.VISIBLE
            if (bmpToProcess != null && !bmpToProcess.isRecycled) {
                recognizeFromBitmapWithNormalizedRoi(bmpToProcess, mode, normRect)
            }
        }

        val btnRecognize = makeActionButton(tr("立即识别", "Scan Now"), "#0284C7", "#FFFFFF") {
            runCropOcr(saveAsDefault = false)
        }
        val btnSaveAndRecognize = makeActionButton(tr("存为默认并识别", "Save ROI & Scan"), "#D4AF37", "#0B0F19") {
            runCropOcr(saveAsDefault = true)
        }

        actionBar.addView(btnCancel)
        actionBar.addView(btnRecognize)
        actionBar.addView(btnSaveAndRecognize)
        root.addView(actionBar)

        val params = WindowManager.LayoutParams(
            WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or
                WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS or
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE,
            PixelFormat.TRANSLUCENT
        ).apply {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
            }
        }

        windowManager.addView(root, params)
        freezeCropRootView = root
    }

    private fun dismissFreezeCropOverlay() {
        freezeCropRootView?.let {
            runCatching { windowManager.removeView(it) }
            freezeCropRootView = null
        }
        frozenCropBitmap?.let {
            if (!it.isRecycled) it.recycle()
            frozenCropBitmap = null
        }
    }

    private fun captureAndRecognize(mode: OcrScanMode) {
        if (isCapturing) return
        val mp = mediaProjection
        if (mp == null) {
            showResultCard(
                tr("未授予录屏权限", "Screen Capture Permission Missing"),
                tr("请返回裂罅透镜 App 重新开启悬浮球录屏授权。", "Return to Riven Lens to grant screen capture permission.")
            )
            return
        }

        isCapturing = true
        bubbleView?.visibility = View.INVISIBLE
        mainHandler.postDelayed({
            captureSingleFrame(mp) { bitmap ->
                bubbleView?.visibility = View.VISIBLE
                if (bitmap == null) {
                    isCapturing = false
                    showResultCard(
                        tr("截屏失败", "Capture Failed"),
                        tr("无法获取当前屏幕帧，请稍微滑动画面后重试。", "Unable to capture screen frame. Slightly scroll and retry.")
                    )
                    return@captureSingleFrame
                }
                val app = application as RivenLensApp
                val isLandscape = bitmap.width > bitmap.height
                val savedRoi = app.prefsStore.getSavedRoi(mode, isLandscape)
                val fallbackRoi = if (savedRoi == null && mode == OcrScanMode.RIVEN && isLandscape) {
                    RectF(0.12f, 0.06f, 0.88f, 0.94f)
                } else {
                    savedRoi
                }
                recognizeFromBitmapWithNormalizedRoi(bitmap, mode, fallbackRoi)
            }
        }, 80L)
    }

    /**
     * Crops [bitmap] by [normalizedRoi] (if non-null), upscales 1.5x~2.0x when < 1000px for crisp ML Kit OCR,
     * and displays the result card with collapsible debug thumbnail & raw OCR lines.
     */
    private fun recognizeFromBitmapWithNormalizedRoi(
        bitmap: Bitmap,
        mode: OcrScanMode,
        normalizedRoi: RectF?
    ) {
        isCapturing = true
        serviceScope.launch {
            var croppedBmp: Bitmap? = null
            var ocrInputBmp: Bitmap? = null
            try {
                croppedBmp = if (normalizedRoi != null) {
                    val x = (normalizedRoi.left * bitmap.width).roundToInt().coerceIn(0, bitmap.width - 1)
                    val y = (normalizedRoi.top * bitmap.height).roundToInt().coerceIn(0, bitmap.height - 1)
                    val r = (normalizedRoi.right * bitmap.width).roundToInt().coerceIn(x + 1, bitmap.width)
                    val b = (normalizedRoi.bottom * bitmap.height).roundToInt().coerceIn(y + 1, bitmap.height)
                    Bitmap.createBitmap(bitmap, x, y, r - x, b - y)
                } else {
                    bitmap
                }

                val (upW, upH) = computeOcrUpscaledSize(croppedBmp.width, croppedBmp.height)
                ocrInputBmp = if (upW != croppedBmp.width || upH != croppedBmp.height) {
                    Bitmap.createScaledBitmap(croppedBmp, upW, upH, true)
                } else {
                    croppedBmp
                }

                val thumb = createDebugThumbnail(croppedBmp)
                val ocr = LocalOcrEngine.recognizeBitmap(ocrInputBmp)
                val app = application as RivenLensApp
                val (title, body) = withContext(Dispatchers.Default) {
                    formatOverlayResult(app, mode, ocr.lines, ocr.boxes)
                }
                val rawDebugText = if (ocr.lines.isEmpty()) {
                    tr("（ML Kit 未返回任何文字）", "(ML Kit returned no text)")
                } else {
                    ocr.lines.mapIndexed { i, ln -> "${i + 1}. $ln" }.joinToString("\n")
                }
                val scaleInfo = if (ocrInputBmp !== croppedBmp) {
                    tr(" → 放大至 ${ocrInputBmp.width}×${ocrInputBmp.height}", " -> upscaled ${ocrInputBmp.width}×${ocrInputBmp.height}")
                } else ""
                showResultCard(
                    title = title,
                    body = body,
                    debugThumb = thumb,
                    debugRawText = tr(
                        "裁剪：${croppedBmp.width}×${croppedBmp.height}$scaleInfo（全屏 ${bitmap.width}×${bitmap.height}）\n$rawDebugText",
                        "Crop: ${croppedBmp.width}×${croppedBmp.height}$scaleInfo (Full ${bitmap.width}×${bitmap.height})\n$rawDebugText"
                    )
                )
            } catch (e: Exception) {
                showResultCard(tr("识别出错", "OCR Error"), e.message ?: tr("未知错误", "Unknown error"))
            } finally {
                if (ocrInputBmp != null && ocrInputBmp !== croppedBmp && !ocrInputBmp.isRecycled) {
                    ocrInputBmp.recycle()
                }
                if (croppedBmp != null && croppedBmp !== bitmap && !croppedBmp.isRecycled) {
                    croppedBmp.recycle()
                }
                if (!bitmap.isRecycled) {
                    bitmap.recycle()
                }
                isCapturing = false
            }
        }
    }

    private fun createDebugThumbnail(src: Bitmap): Bitmap? {
        return runCatching {
            val maxW = 540
            if (src.width <= maxW) {
                src.copy(Bitmap.Config.ARGB_8888, false)
            } else {
                val scale = maxW.toFloat() / src.width.toFloat()
                val dstH = (src.height * scale).toInt().coerceAtLeast(1)
                Bitmap.createScaledBitmap(src, maxW, dstH, true)
            }
        }.getOrNull()
    }

    private fun formatOverlayResult(
        app: RivenLensApp,
        mode: OcrScanMode,
        lines: List<String>,
        boxes: List<com.yjgame.rivenlens.core.OcrTextBox>
    ): Pair<String, String> {
        return when (mode) {
            OcrScanMode.RIVEN -> {
                val parsed = app.rivenEvaluator.parseRivenOcrLines(lines)
                val weapon = parsed.weaponName?.let { app.rivenEvaluator.findWeapon(it) }
                if (weapon == null) {
                    tr("紫卡识别 · 未匹配武器", "Riven OCR · Weapon Not Matched") to
                        "${tr("识别文本", "OCR Text")}: ${lines.take(4).joinToString(" / ")}"
                } else {
                    val eval = app.rivenEvaluator.evaluate(weapon, parsed.stats, parsed.rank)
                    val detail = eval.statResults.joinToString("\n") { r ->
                        val sign = if (r.value >= 0) "+" else ""
                        val star = if (r.isRecommended) "★ " else ""
                        "$star$sign${"%.1f".format(r.value)} ${r.zhName}  [${r.grade} · ${r.percent.toInt()}%]"
                    }.ifEmpty { tr("未识别到词条数值，可长按悬浮球手动框选紫卡区域", "No stat values detected. Long-press bubble to crop the Riven card.") }
                    val wName = pickLang(weapon.zhName, weapon.enName)
                    tr(
                        "$wName · 总评 ${eval.overallGrade} (${eval.overallScore.toInt()}分) · Lv.${eval.rank}/8",
                        "$wName · Grade ${eval.overallGrade} (${eval.overallScore.toInt()} pts) · Lv.${eval.rank}/8"
                    ) to detail
                }
            }
            OcrScanMode.RELIC, OcrScanMode.INVENTORY_SNIP -> {
                val matches = app.primeMatcher.matchBoxes(boxes)
                    .ifEmpty { app.primeMatcher.matchLines(lines) }
                if (matches.isEmpty()) {
                    tr("${mode.labelZh} · 未识别到 Prime 部件", "${mode.localizedLabel()} · No Prime Parts Found") to
                        tr("请确保画面清晰包含物品名称，或长按悬浮球框选", "Ensure item names are clearly visible, or long-press bubble to crop.")
                } else {
                    val sorted = matches.sortedByDescending { it.item?.platPrice ?: 0.0 }
                    val totalPlat = sorted.sumOf { it.item?.platPrice ?: 0.0 }
                    val totalDucats = sorted.sumOf { it.item?.ducats ?: 0 }
                    val topItem = sorted.first().item
                    val topName = topItem?.let { pickLang(it.zhName, it.enName) }.orEmpty()
                    val title = if (mode == OcrScanMode.RELIC) {
                        tr("开核桃推荐 · 首选 $topName", "Relic Pick · Best: $topName")
                    } else {
                        tr(
                            "仓库查价 (${sorted.size} 项 · 合计 ${"%.0f".format(totalPlat)}p / ${totalDucats}杜卡)",
                            "Inventory (${sorted.size} items · Total ${"%.0f".format(totalPlat)}p / ${totalDucats} Ducats)"
                        )
                    }
                    val body = sorted.joinToString("\n") { m ->
                        val it = m.item!!
                        val vault = if (it.vaulted) tr(" [入库]", " [Vaulted]") else ""
                        val name = pickLang(it.zhName, it.enName)
                        tr(
                            "$name$vault  ·  ${"%.1f".format(it.platPrice)} 白金 | ${it.ducats} 杜卡",
                            "$name$vault  ·  ${"%.1f".format(it.platPrice)}p | ${it.ducats} Ducats"
                        )
                    }
                    title to body
                }
            }
        }
    }

    private fun currentDisplayMetrics(): Triple<Int, Int, Int> {
        val density = resources.displayMetrics.densityDpi
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val bounds = windowManager.currentWindowMetrics.bounds
            Triple(bounds.width().coerceAtLeast(1), bounds.height().coerceAtLeast(1), density)
        } else {
            val dm = DisplayMetrics()
            @Suppress("DEPRECATION")
            windowManager.defaultDisplay.getRealMetrics(dm)
            Triple(dm.widthPixels.coerceAtLeast(1), dm.heightPixels.coerceAtLeast(1), density)
        }
    }

    @SuppressLint("WrongConstant")
    private fun initPersistentCaptureSession(mp: MediaProjection) {
        releaseCaptureSession()
        val (w, h, density) = currentDisplayMetrics()
        captureWidth = w
        captureHeight = h
        val reader = ImageReader.newInstance(captureWidth, captureHeight, PixelFormat.RGBA_8888, 3)
        val vDisplay = mp.createVirtualDisplay(
            "RivenLensCapture",
            captureWidth,
            captureHeight,
            density,
            DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
            reader.surface,
            null,
            mainHandler
        )
        imageReader = reader
        virtualDisplay = vDisplay
    }

    @SuppressLint("WrongConstant")
    private fun ensureCaptureSessionMatchesDisplay(mp: MediaProjection) {
        val (w, h, density) = currentDisplayMetrics()
        val existingVd = virtualDisplay
        val existingReader = imageReader
        if (existingVd == null || existingReader == null) {
            runCatching { initPersistentCaptureSession(mp) }
            return
        }
        if (w != captureWidth || h != captureHeight) {
            runCatching {
                val newReader = ImageReader.newInstance(w, h, PixelFormat.RGBA_8888, 3)
                existingVd.resize(w, h, density)
                existingVd.surface = newReader.surface
                runCatching { existingReader.close() }
                imageReader = newReader
                captureWidth = w
                captureHeight = h
                lastCapturedFrame?.let { if (!it.isRecycled) it.recycle() }
                lastCapturedFrame = null
            }
        }
    }

    private fun releaseCaptureSession() {
        runCatching { virtualDisplay?.release() }
        virtualDisplay = null
        runCatching { imageReader?.close() }
        imageReader = null
        lastCapturedFrame?.let { if (!it.isRecycled) it.recycle() }
        lastCapturedFrame = null
    }

    private fun captureSingleFrame(mp: MediaProjection, callback: (Bitmap?) -> Unit) {
        ensureCaptureSessionMatchesDisplay(mp)
        val reader = imageReader
        if (reader == null) {
            callback(null)
            return
        }

        fun tryAcquire(retriesLeft: Int) {
            val img = runCatching { reader.acquireLatestImage() }.getOrNull()
            if (img == null) {
                if (retriesLeft > 0) {
                    mainHandler.postDelayed({ tryAcquire(retriesLeft - 1) }, 60L)
                } else {
                    val cached = lastCapturedFrame
                    val fallback = if (cached != null && !cached.isRecycled) {
                        runCatching { cached.copy(Bitmap.Config.ARGB_8888, false) }.getOrNull()
                    } else null
                    callback(fallback)
                }
                return
            }
            val resultBmp: Bitmap? = try {
                img.use { image ->
                    val plane = image.planes[0]
                    val buffer = plane.buffer
                    val pixelStride = plane.pixelStride
                    val rowStride = plane.rowStride
                    val imgW = image.width.coerceAtLeast(1)
                    val imgH = image.height.coerceAtLeast(1)
                    val rowPadding = rowStride - pixelStride * imgW
                    val fullBmp = Bitmap.createBitmap(
                        imgW + rowPadding / pixelStride,
                        imgH,
                        Bitmap.Config.ARGB_8888
                    )
                    try {
                        fullBmp.copyPixelsFromBuffer(buffer)
                        Bitmap.createBitmap(fullBmp, 0, 0, imgW, imgH)
                    } finally {
                        fullBmp.recycle()
                    }
                }
            } catch (_: Exception) {
                null
            }
            if (resultBmp != null) {
                lastCapturedFrame?.let { if (!it.isRecycled) it.recycle() }
                lastCapturedFrame = runCatching { resultBmp.copy(Bitmap.Config.ARGB_8888, false) }.getOrNull()
            }
            callback(resultBmp)
        }

        tryAcquire(retriesLeft = 3)
    }

    private fun showResultCard(
        title: String,
        body: String,
        debugThumb: Bitmap? = null,
        debugRawText: String? = null
    ) {
        dismissResultCard()
        debugThumbBitmap = debugThumb
        val density = resources.displayMetrics.density
        val pad = (12 * density).toInt()

        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad, pad, pad)
            background = GradientDrawable().apply {
                cornerRadius = 14 * density
                setColor(Color.parseColor("#EB0D1117"))
                setStroke((1.5f * density).toInt(), Color.parseColor("#FFD4AF37"))
            }
        }

        // Header row: title + "✂ 框选" quick entry + "✕ 关闭"
        val headerRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val titleTv = TextView(this).apply {
            text = getString(R.string.overlay_card_title_fmt, title)
            textSize = 14f
            setTextColor(Color.parseColor("#FFD4AF37"))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener { dismissResultCard() }
        }
        val manualCropTv = TextView(this).apply {
            text = tr("✂ 框选", "✂ Crop")
            textSize = 12f
            setTextColor(Color.parseColor("#FF38BDF8"))
            setPadding((8 * density).toInt(), (4 * density).toInt(), (8 * density).toInt(), (4 * density).toInt())
            setOnClickListener {
                val app = application as RivenLensApp
                startFreezeCropFlow(app.prefsStore.ocrMode)
            }
        }
        val closeTv = TextView(this).apply {
            text = tr("✕ 关闭", "✕ Close")
            textSize = 12f
            setTextColor(Color.parseColor("#FF94A3B8"))
            setPadding((6 * density).toInt(), (4 * density).toInt(), (4 * density).toInt(), (4 * density).toInt())
            setOnClickListener { dismissResultCard() }
        }
        headerRow.addView(titleTv)
        headerRow.addView(manualCropTv)
        headerRow.addView(closeTv)
        container.addView(headerRow)

        val bodyTv = TextView(this).apply {
            text = body
            textSize = 13f
            setTextColor(Color.parseColor("#FFF0F6FC"))
            setPadding(0, (6 * density).toInt(), 0, 0)
            setOnClickListener { dismissResultCard() }
        }
        container.addView(bodyTv)

        if (debugThumb != null || !debugRawText.isNullOrBlank()) {
            var debugExpanded = false
            val debugPanel = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                visibility = View.GONE
                setPadding(0, (8 * density).toInt(), 0, 0)
            }
            if (debugThumb != null && !debugThumb.isRecycled) {
                val iv = ImageView(this).apply {
                    setImageBitmap(debugThumb)
                    adjustViewBounds = true
                    scaleType = ImageView.ScaleType.FIT_CENTER
                    layoutParams = LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.MATCH_PARENT,
                        (160 * density).toInt()
                    )
                }
                debugPanel.addView(iv)
            }
            if (!debugRawText.isNullOrBlank()) {
                val scroll = ScrollView(this).apply {
                    layoutParams = LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.MATCH_PARENT,
                        (130 * density).toInt()
                    )
                }
                val rawTv = TextView(this).apply {
                    text = debugRawText
                    textSize = 11f
                    setTextColor(Color.parseColor("#FF94A3B8"))
                    setPadding(0, (6 * density).toInt(), 0, 0)
                }
                scroll.addView(rawTv)
                debugPanel.addView(scroll)
            }

            val toggleTv = TextView(this).apply {
                text = tr("▶ 🔍 调试：查看裁剪图与原始文本", "▶ 🔍 Debug: View Crop & Raw OCR")
                textSize = 12f
                setTextColor(Color.parseColor("#FF38BDF8"))
                setPadding(0, (8 * density).toInt(), 0, (2 * density).toInt())
                setOnClickListener {
                    debugExpanded = !debugExpanded
                    debugPanel.visibility = if (debugExpanded) View.VISIBLE else View.GONE
                    text = if (debugExpanded) {
                        tr("▼ 🔍 调试：收起裁剪图与原始文本", "▼ 🔍 Debug: Hide Crop & Raw OCR")
                    } else {
                        tr("▶ 🔍 调试：查看裁剪图与原始文本", "▶ 🔍 Debug: View Crop & Raw OCR")
                    }
                }
            }
            container.addView(toggleTv)
            container.addView(debugPanel)
        }

        val params = WindowManager.LayoutParams(
            WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE,
            PixelFormat.TRANSLUCENT
        ).apply {
            gravity = Gravity.TOP or Gravity.CENTER_HORIZONTAL
            y = (36 * density).toInt()
        }

        windowManager.addView(container, params)
        resultCardView = container
    }

    private fun dismissResultCard() {
        resultCardView?.let {
            runCatching { windowManager.removeView(it) }
            resultCardView = null
        }
        debugThumbBitmap?.let {
            if (!it.isRecycled) it.recycle()
            debugThumbBitmap = null
        }
    }

    private fun unregisterProjection() {
        releaseCaptureSession()
        val mp = mediaProjection
        val cb = projectionCallback
        if (mp != null && cb != null) {
            runCatching { mp.unregisterCallback(cb) }
        }
        runCatching { mp?.stop() }
        mediaProjection = null
        projectionCallback = null
    }

    override fun onDestroy() {
        isRunning = false
        serviceScope.cancel()
        dismissFreezeCropOverlay()
        dismissResultCard()
        bubbleView?.let { runCatching { windowManager.removeView(it) } }
        bubbleView = null
        unregisterProjection()
        super.onDestroy()
    }
}

/**
 * Interactive full-screen crop mask drawn over the frozen screenshot:
 * - Transparent inside selection rectangle (crisp original image), semi-transparent dark scrim outside
 * - Drag outside to draw a new box; drag inside to move; drag any of the 4 corner handles to resize (>= 80px)
 * - Pre-highlights saved default ROI if present
 */
@SuppressLint("ViewConstructor")
private class FreezeCropOverlayView(
    context: Context,
    private val initialNormalizedRoi: RectF?,
    private val modeLabel: String
) : View(context) {

    private enum class DragMode { NONE, DRAW_NEW, MOVE, RESIZE_TL, RESIZE_TR, RESIZE_BL, RESIZE_BR }

    private val density = context.resources.displayMetrics.density
    private val handleRadius = 10f * density
    private val handleHitRadius = 34f * density
    private val minBoxPx = 80f

    private var hasSelection = false
    private val selRect = RectF()
    private val drawTempRect = RectF()

    private var dragMode = DragMode.NONE
    private var startX = 0f
    private var startY = 0f
    private var lastX = 0f
    private var lastY = 0f

    private val scrimPaint = Paint().apply {
        color = Color.parseColor("#8C000000")
        style = Paint.Style.FILL
    }
    private val borderPaint = Paint().apply {
        color = Color.parseColor("#FFD4AF37")
        style = Paint.Style.STROKE
        strokeWidth = 2.5f * density
        isAntiAlias = true
    }
    private val handleFillPaint = Paint().apply {
        color = Color.parseColor("#FFD4AF37")
        style = Paint.Style.FILL
        isAntiAlias = true
    }
    private val handleStrokePaint = Paint().apply {
        color = Color.parseColor("#FF0B0F19")
        style = Paint.Style.STROKE
        strokeWidth = 2f * density
        isAntiAlias = true
    }
    private val hintBgPaint = Paint().apply {
        color = Color.parseColor("#CC0D1117")
        style = Paint.Style.FILL
        isAntiAlias = true
    }
    private val hintTextPaint = Paint().apply {
        color = Color.parseColor("#FFF0F6FC")
        textSize = 13f * density
        textAlign = Paint.Align.CENTER
        isAntiAlias = true
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        if (!hasSelection && w > 0 && h > 0 && initialNormalizedRoi != null) {
            selRect.set(
                (initialNormalizedRoi.left * w).coerceIn(0f, w.toFloat()),
                (initialNormalizedRoi.top * h).coerceIn(0f, h.toFloat()),
                (initialNormalizedRoi.right * w).coerceIn(0f, w.toFloat()),
                (initialNormalizedRoi.bottom * h).coerceIn(0f, h.toFloat())
            )
            if (selRect.width() >= minBoxPx && selRect.height() >= minBoxPx) {
                hasSelection = true
            }
        }
    }

    fun getNormalizedSelection(): RectF? {
        if (!hasSelection || width <= 0 || height <= 0) return null
        if (selRect.width() < minBoxPx || selRect.height() < minBoxPx) return null
        val wf = width.toFloat()
        val hf = height.toFloat()
        return RectF(
            (selRect.left / wf).coerceIn(0f, 1f),
            (selRect.top / hf).coerceIn(0f, 1f),
            (selRect.right / wf).coerceIn(0f, 1f),
            (selRect.bottom / hf).coerceIn(0f, 1f)
        )
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val w = width.toFloat()
        val h = height.toFloat()

        if (!hasSelection) {
            canvas.drawRect(0f, 0f, w, h, scrimPaint)
        } else {
            // Draw 4 scrim rects around selRect so the interior stays 100% transparent
            canvas.drawRect(0f, 0f, w, selRect.top, scrimPaint)
            canvas.drawRect(0f, selRect.bottom, w, h, scrimPaint)
            canvas.drawRect(0f, selRect.top, selRect.left, selRect.bottom, scrimPaint)
            canvas.drawRect(selRect.right, selRect.top, w, selRect.bottom, scrimPaint)

            // Golden selection border
            canvas.drawRect(selRect, borderPaint)

            // 4 corner handles
            drawHandle(canvas, selRect.left, selRect.top)
            drawHandle(canvas, selRect.right, selRect.top)
            drawHandle(canvas, selRect.left, selRect.bottom)
            drawHandle(canvas, selRect.right, selRect.bottom)
        }

        // Top instruction pill
        val hint = if (hasSelection) {
            tr(
                "「$modeLabel」拖动框内平移 · 拖动四角微调 · 框外重划",
                "[$modeLabel] Drag inside to move · Corners to resize · Outside to redraw"
            )
        } else {
            tr(
                "「$modeLabel」按住屏幕任意位置拖动，框选需要识别的区域",
                "[$modeLabel] Drag anywhere on screen to select OCR region"
            )
        }
        val textW = hintTextPaint.measureText(hint)
        val pillPadH = 14f * density
        val pillTop = 24f * density
        val pillBottom = pillTop + 30f * density
        drawTempRect.set(
            w / 2f - textW / 2f - pillPadH,
            pillTop,
            w / 2f + textW / 2f + pillPadH,
            pillBottom
        )
        canvas.drawRoundRect(drawTempRect, 14f * density, 14f * density, hintBgPaint)
        canvas.drawText(hint, w / 2f, pillTop + 20f * density, hintTextPaint)
    }

    private fun drawHandle(canvas: Canvas, cx: Float, cy: Float) {
        canvas.drawCircle(cx, cy, handleRadius, handleFillPaint)
        canvas.drawCircle(cx, cy, handleRadius, handleStrokePaint)
    }

    @SuppressLint("ClickableViewAccessibility")
    override fun onTouchEvent(event: MotionEvent): Boolean {
        val x = event.x.coerceIn(0f, width.toFloat())
        val y = event.y.coerceIn(0f, height.toFloat())

        when (event.action) {
            MotionEvent.ACTION_DOWN -> {
                startX = x
                startY = y
                lastX = x
                lastY = y
                dragMode = resolveDragMode(x, y)
                if (dragMode == DragMode.DRAW_NEW) {
                    selRect.set(x, y, x, y)
                    hasSelection = true
                }
                invalidate()
                return true
            }
            MotionEvent.ACTION_MOVE -> {
                val maxW = width.toFloat()
                val maxH = height.toFloat()
                when (dragMode) {
                    DragMode.DRAW_NEW -> {
                        selRect.set(
                            min(startX, x).coerceIn(0f, maxW),
                            min(startY, y).coerceIn(0f, maxH),
                            max(startX, x).coerceIn(0f, maxW),
                            max(startY, y).coerceIn(0f, maxH)
                        )
                    }
                    DragMode.MOVE -> {
                        val dx = x - lastX
                        val dy = y - lastY
                        val rw = selRect.width()
                        val rh = selRect.height()
                        val newLeft = (selRect.left + dx).coerceIn(0f, (maxW - rw).coerceAtLeast(0f))
                        val newTop = (selRect.top + dy).coerceIn(0f, (maxH - rh).coerceAtLeast(0f))
                        selRect.set(newLeft, newTop, newLeft + rw, newTop + rh)
                    }
                    DragMode.RESIZE_TL -> {
                        selRect.left = x.coerceIn(0f, selRect.right - minBoxPx)
                        selRect.top = y.coerceIn(0f, selRect.bottom - minBoxPx)
                    }
                    DragMode.RESIZE_TR -> {
                        selRect.right = x.coerceIn(selRect.left + minBoxPx, maxW)
                        selRect.top = y.coerceIn(0f, selRect.bottom - minBoxPx)
                    }
                    DragMode.RESIZE_BL -> {
                        selRect.left = x.coerceIn(0f, selRect.right - minBoxPx)
                        selRect.bottom = y.coerceIn(selRect.top + minBoxPx, maxH)
                    }
                    DragMode.RESIZE_BR -> {
                        selRect.right = x.coerceIn(selRect.left + minBoxPx, maxW)
                        selRect.bottom = y.coerceIn(selRect.top + minBoxPx, maxH)
                    }
                    DragMode.NONE -> Unit
                }
                lastX = x
                lastY = y
                invalidate()
                return true
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                if (dragMode == DragMode.DRAW_NEW && (selRect.width() < minBoxPx || selRect.height() < minBoxPx)) {
                    // Enforce minimum box size if user tapped briefly or drew tiny box
                    val maxW = width.toFloat()
                    val maxH = height.toFloat()
                    val cx = (selRect.left + selRect.right) / 2f
                    val cy = (selRect.top + selRect.bottom) / 2f
                    val half = minBoxPx / 2f
                    val l = (cx - half).coerceIn(0f, (maxW - minBoxPx).coerceAtLeast(0f))
                    val t = (cy - half).coerceIn(0f, (maxH - minBoxPx).coerceAtLeast(0f))
                    selRect.set(l, t, min(l + minBoxPx, maxW), min(t + minBoxPx, maxH))
                }
                dragMode = DragMode.NONE
                invalidate()
                return true
            }
        }
        return super.onTouchEvent(event)
    }

    private fun resolveDragMode(x: Float, y: Float): DragMode {
        if (!hasSelection) return DragMode.DRAW_NEW
        if (hypot(x - selRect.left, y - selRect.top) <= handleHitRadius) return DragMode.RESIZE_TL
        if (hypot(x - selRect.right, y - selRect.top) <= handleHitRadius) return DragMode.RESIZE_TR
        if (hypot(x - selRect.left, y - selRect.bottom) <= handleHitRadius) return DragMode.RESIZE_BL
        if (hypot(x - selRect.right, y - selRect.bottom) <= handleHitRadius) return DragMode.RESIZE_BR
        if (selRect.contains(x, y)) return DragMode.MOVE
        return DragMode.DRAW_NEW
    }
}
