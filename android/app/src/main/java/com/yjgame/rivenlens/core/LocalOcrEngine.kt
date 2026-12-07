package com.yjgame.rivenlens.core

import android.graphics.Bitmap
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.chinese.ChineseTextRecognizerOptions
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

data class LocalOcrResult(
    val fullText: String,
    val lines: List<String>,
    val boxes: List<OcrTextBox>
)

/**
 * 100% offline Chinese + English OCR engine powered by ML Kit on-device Chinese Text Recognizer.
 * Collects every Text.Line across all blocks and sorts strictly by bounding-box center Y (then X)
 * so top-to-bottom reading order is preserved even when ML Kit splits cards into separate blocks.
 */
object LocalOcrEngine {
    private val recognizer by lazy {
        TextRecognition.getClient(ChineseTextRecognizerOptions.Builder().build())
    }

    suspend fun recognizeBitmap(bitmap: Bitmap): LocalOcrResult =
        suspendCancellableCoroutine { cont ->
            val image = InputImage.fromBitmap(bitmap, 0)
            recognizer.process(image)
                .addOnSuccessListener { visionText ->
                    val rawEntries = mutableListOf<Triple<Float, Float, Pair<String, OcrTextBox?>>>()
                    for (block in visionText.textBlocks) {
                        for (line in block.lines) {
                            val txt = line.text.trim()
                            if (txt.isEmpty()) continue
                            val rect = line.boundingBox
                            val box = rect?.let {
                                OcrTextBox(
                                    text = txt,
                                    left = it.left.toFloat(),
                                    top = it.top.toFloat(),
                                    right = it.right.toFloat(),
                                    bottom = it.bottom.toFloat()
                                )
                            }
                            val centerY = rect?.exactCenterY() ?: Float.MAX_VALUE
                            val leftX = rect?.left?.toFloat() ?: Float.MAX_VALUE
                            rawEntries.add(Triple(centerY, leftX, txt to box))
                        }
                    }
                    rawEntries.sortWith(compareBy<Triple<Float, Float, Pair<String, OcrTextBox?>>> { it.first }.thenBy { it.second })

                    val lines = ArrayList<String>(rawEntries.size)
                    val boxes = ArrayList<OcrTextBox>(rawEntries.size)
                    for ((_, _, pair) in rawEntries) {
                        lines.add(pair.first)
                        pair.second?.let { boxes.add(it) }
                    }
                    cont.resume(LocalOcrResult(lines.joinToString("\n"), lines, boxes))
                }
                .addOnFailureListener { e ->
                    cont.resumeWithException(e)
                }
        }
}
