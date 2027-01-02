package com.yjgame.rivenlens.core

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.Typeface
import android.text.Layout
import android.text.StaticLayout
import android.text.TextPaint
import androidx.core.content.FileProvider
import com.yjgame.rivenlens.ui.i18n.tr
import java.io.File
import java.io.FileOutputStream
import kotlin.math.max

/**
 * Renders a crisp high-DPI Riven evaluation card PNG (1080px wide, dynamic height >= 1350px)
 * using Android Canvas/Paint/Bitmap and shares it via FileProvider + ACTION_SEND chooser.
 */
object RivenCardExporter {

    private const val CARD_WIDTH = 1080
    private const val MIN_CARD_HEIGHT = 1350
    private const val MARGIN_X = 64f
    private const val CARD_PADDING = 48f

    fun exportAndShare(
        context: Context,
        weaponName: String,
        grade: String,
        score: Double,
        summary: String,
        statsLines: List<String>,
        isLightTheme: Boolean = true
    ): Boolean {
        return try {
            val bitmap = renderCardBitmap(
                weaponName = weaponName,
                grade = grade,
                score = score,
                summary = summary,
                statsLines = statsLines,
                isLightTheme = isLightTheme
            )

            val primaryDir = File(context.cacheDir, "shared_cards").apply { mkdirs() }
            val primaryFile = File(primaryDir, "riven_card.png")
            FileOutputStream(primaryFile).use { out ->
                bitmap.compress(Bitmap.CompressFormat.PNG, 100, out)
            }

            val authority = "${context.packageName}.fileprovider"
            val uri = try {
                FileProvider.getUriForFile(context, authority, primaryFile)
            } catch (_: IllegalArgumentException) {
                // Fallback to pre-configured exports/ cache-path if shared_cards/ is not yet in file_paths.xml
                val fallbackDir = File(context.cacheDir, "exports").apply { mkdirs() }
                val fallbackFile = File(fallbackDir, "riven_card.png")
                FileOutputStream(fallbackFile).use { out ->
                    bitmap.compress(Bitmap.CompressFormat.PNG, 100, out)
                }
                FileProvider.getUriForFile(context, authority, fallbackFile)
            } finally {
                bitmap.recycle()
            }

            val shareIntent = Intent(Intent.ACTION_SEND).apply {
                type = "image/png"
                putExtra(Intent.EXTRA_STREAM, uri)
                putExtra(Intent.EXTRA_SUBJECT, tr("裂罅透镜 · $weaponName ($grade)", "Riven Lens · $weaponName ($grade)"))
                putExtra(Intent.EXTRA_TEXT, tr("$weaponName 紫卡评分：$grade (${String.format("%.1f", score)})", "$weaponName Riven Grade: $grade (${String.format("%.1f", score)})"))
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            val chooser = Intent.createChooser(shareIntent, tr("分享紫卡评估卡片", "Share Riven Evaluation Card")).apply {
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                if (context !is Activity) {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
            }
            context.startActivity(chooser)
            true
        } catch (_: Exception) {
            false
        }
    }

    fun renderCardBitmap(
        weaponName: String,
        grade: String,
        score: Double,
        summary: String,
        statsLines: List<String>,
        isLightTheme: Boolean = true
    ): Bitmap {
        val bgColor = if (isLightTheme) Color.parseColor("#F5F0E6") else Color.parseColor("#0D0F14")
        val surfaceColor = if (isLightTheme) Color.parseColor("#FFFDF8") else Color.parseColor("#161A24")
        val elevatedColor = if (isLightTheme) Color.parseColor("#EFE8D8") else Color.parseColor("#1E2433")
        val borderColor = if (isLightTheme) Color.parseColor("#1A1714") else Color.parseColor("#333B4F")
        val accentGold = if (isLightTheme) Color.parseColor("#B8860B") else Color.parseColor("#E5C158")
        val textPrimary = if (isLightTheme) Color.parseColor("#1A1714") else Color.parseColor("#F3F4F6")
        val textSecondary = if (isLightTheme) Color.parseColor("#5C5449") else Color.parseColor("#9CA3AF")
        val posColor = if (isLightTheme) Color.parseColor("#15803D") else Color.parseColor("#34D399")
        val negColor = if (isLightTheme) Color.parseColor("#B91C1C") else Color.parseColor("#F87171")

        val gradeColor = when (grade.trim().uppercase().take(1)) {
            "S" -> if (isLightTheme) Color.parseColor("#B45309") else Color.parseColor("#FBBF24")
            "A" -> if (isLightTheme) Color.parseColor("#6D28D9") else Color.parseColor("#A78BFA")
            "B" -> if (isLightTheme) Color.parseColor("#0369A1") else Color.parseColor("#38BDF8")
            "C" -> if (isLightTheme) Color.parseColor("#15803D") else Color.parseColor("#4ADE80")
            else -> textSecondary
        }

        val innerWidth = (CARD_WIDTH - MARGIN_X * 2 - CARD_PADDING * 2).toInt()
        val summaryTextPaint = TextPaint(Paint.ANTI_ALIAS_FLAG).apply {
            color = textPrimary
            textSize = 34f
            typeface = Typeface.create(Typeface.DEFAULT, Typeface.NORMAL)
        }
        val cleanSummary = summary.trim().ifEmpty { tr("已完成紫卡词条数值与配装价值综合评估。", "Riven stat rolls and build value evaluation complete.") }
        val summaryLayout = StaticLayout.Builder
            .obtain(cleanSummary, 0, cleanSummary.length, summaryTextPaint, innerWidth - 48)
            .setAlignment(Layout.Alignment.ALIGN_NORMAL)
            .setLineSpacing(10f, 1.0f)
            .build()

        val safeStats = statsLines.map { it.trim() }.filter { it.isNotEmpty() }
        val statRowHeight = 86f
        val statGap = 16f
        val statsSectionHeight = if (safeStats.isEmpty()) 96f else safeStats.size * (statRowHeight + statGap)
        val summaryBoxHeight = summaryLayout.height + 76f
        val computedHeight = (540f + statsSectionHeight + summaryBoxHeight + 170f).toInt()
        val cardHeight = max(MIN_CARD_HEIGHT, computedHeight)

        val bitmap = Bitmap.createBitmap(CARD_WIDTH, cardHeight, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(bitmap)
        canvas.drawColor(bgColor)

        val fillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
        val strokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeWidth = if (isLightTheme) 4f else 2.5f
            color = borderColor
        }

        // Main card container
        val cardRect = RectF(MARGIN_X, 64f, CARD_WIDTH - MARGIN_X, cardHeight - 64f)
        if (isLightTheme) {
            fillPaint.color = Color.parseColor("#261A1714")
            canvas.drawRoundRect(
                RectF(cardRect.left + 10f, cardRect.top + 10f, cardRect.right + 10f, cardRect.bottom + 10f),
                28f, 28f, fillPaint
            )
        }
        fillPaint.color = surfaceColor
        canvas.drawRoundRect(cardRect, 28f, 28f, fillPaint)
        canvas.drawRoundRect(cardRect, 28f, 28f, strokePaint)

        // Top gold accent bar
        fillPaint.color = accentGold
        canvas.drawRoundRect(
            RectF(cardRect.left + CARD_PADDING, cardRect.top + 40f, cardRect.left + CARD_PADDING + 120f, cardRect.top + 50f),
            5f, 5f, fillPaint
        )

        var y = cardRect.top + 108f
        val leftX = cardRect.left + CARD_PADDING
        val rightX = cardRect.right - CARD_PADDING

        // Brand header
        val brandPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = accentGold
            textSize = 28f
            typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
            letterSpacing = 0.08f
        }
        canvas.drawText(tr("RIVEN LENS · 裂罅透镜", "RIVEN LENS"), leftX, y, brandPaint)

        val tagPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = textSecondary
            textSize = 24f
            textAlign = Paint.Align.RIGHT
            typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
        }
        canvas.drawText("RIVEN EVALUATION", rightX, y, tagPaint)

        y += 88f

        // Weapon name + Grade badge
        val gradeBoxSize = 156f
        val gradeRect = RectF(rightX - gradeBoxSize, y - 62f, rightX, y - 62f + gradeBoxSize)
        fillPaint.color = gradeColor
        canvas.drawRoundRect(gradeRect, 24f, 24f, fillPaint)

        val gradeTextPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = if (isLightTheme) Color.WHITE else Color.parseColor("#0B0F19")
            textSize = 84f
            textAlign = Paint.Align.CENTER
            typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
        }
        canvas.drawText(
            grade.trim().ifEmpty { "-" },
            gradeRect.centerX(),
            gradeRect.centerY() + 28f,
            gradeTextPaint
        )

        val weaponPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = textPrimary
            textSize = if (weaponName.length > 14) 48f else 60f
            typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
        }
        canvas.drawText(weaponName.ifBlank { tr("未知武器", "Unknown Weapon") }, leftX, y + 8f, weaponPaint)

        y += 74f
        val scorePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = accentGold
            textSize = 42f
            typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
        }
        canvas.drawText(tr("综合评分  ${String.format("%.1f", score)} / 100", "SCORE  ${String.format("%.1f", score)} / 100"), leftX, y, scorePaint)

        y += 56f
        val dividerPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = borderColor
            alpha = if (isLightTheme) 55 else 120
            strokeWidth = 2f
        }
        canvas.drawLine(leftX, y, rightX, y, dividerPaint)

        // Stats section
        y += 54f
        val sectionTitlePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = textSecondary
            textSize = 26f
            typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
        }
        canvas.drawText(tr("词条详情 / RIVEN STATS", "RIVEN STATS"), leftX, y, sectionTitlePaint)
        y += 28f

        val statPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            textSize = 36f
            typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
        }
        if (safeStats.isEmpty()) {
            val rowRect = RectF(leftX, y, rightX, y + statRowHeight)
            fillPaint.color = elevatedColor
            canvas.drawRoundRect(rowRect, 16f, 16f, fillPaint)
            statPaint.color = textSecondary
            canvas.drawText(tr("暂无词条数据", "No stat entries"), leftX + 28f, rowRect.centerY() + 12f, statPaint)
            y += statRowHeight + statGap
        } else {
            for (line in safeStats) {
                val rowRect = RectF(leftX, y, rightX, y + statRowHeight)
                fillPaint.color = elevatedColor
                canvas.drawRoundRect(rowRect, 16f, 16f, fillPaint)

                val isNeg = line.startsWith("-") || line.startsWith("－") || line.contains("负面") || line.contains("负词条")
                fillPaint.color = if (isNeg) negColor else posColor
                canvas.drawRoundRect(
                    RectF(rowRect.left, rowRect.top + 14f, rowRect.left + 10f, rowRect.bottom - 14f),
                    5f, 5f, fillPaint
                )

                statPaint.color = if (isNeg) negColor else textPrimary
                canvas.drawText(line, leftX + 30f, rowRect.centerY() + 13f, statPaint)
                y += statRowHeight + statGap
            }
        }

        // Summary box
        y += 24f
        canvas.drawText(tr("评估总结 / SUMMARY", "SUMMARY"), leftX, y, sectionTitlePaint)
        y += 24f

        val sumRect = RectF(leftX, y, rightX, y + summaryBoxHeight)
        fillPaint.color = elevatedColor
        canvas.drawRoundRect(sumRect, 18f, 18f, fillPaint)
        canvas.save()
        canvas.translate(leftX + 24f, y + 36f)
        summaryLayout.draw(canvas)
        canvas.restore()

        // Footer watermark
        val footerPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = textSecondary
            textSize = 24f
            textAlign = Paint.Align.CENTER
        }
        canvas.drawText(
            tr("Generated by 裂罅透镜 Riven Lens Android", "Generated by Riven Lens Android"),
            CARD_WIDTH / 2f,
            cardRect.bottom - 36f,
            footerPaint
        )

        return bitmap
    }
}
