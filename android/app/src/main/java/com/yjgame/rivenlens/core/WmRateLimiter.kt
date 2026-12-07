package com.yjgame.rivenlens.core

import kotlinx.coroutines.delay
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import java.util.concurrent.TimeUnit

/**
 * Process-wide serial rate limiter for api.warframe.market.
 * Enforces >= 400ms interval (<= 2.5 req/s), automatic HTTP 429 cooldown,
 * and standard User-Agent. Zero WM authentication or tokens.
 */
object WmRateLimiter {
    const val USER_AGENT = "RivenLens-Android/3.0.0 (+https://github.com/YJGame/Riven-Lens)"
    private const val MIN_INTERVAL_MS = 400L
    private const val RATE_LIMIT_COOLDOWN_MS = 3000L

    private val mutex = Mutex()
    @Volatile
    private var lastRequestAtMs: Long = 0L
    @Volatile
    private var cooldownUntilMs: Long = 0L

    val httpClient: OkHttpClient by lazy {
        OkHttpClient.Builder()
            .connectTimeout(12, TimeUnit.SECONDS)
            .readTimeout(15, TimeUnit.SECONDS)
            .writeTimeout(12, TimeUnit.SECONDS)
            .followRedirects(true)
            .build()
    }

    suspend fun <T> executeWmGet(
        url: String,
        extraHeaders: Map<String, String> = emptyMap(),
        parser: (Response) -> T
    ): T {
        return mutex.withLock {
            val now = System.currentTimeMillis()
            val waitUntil = maxOf(lastRequestAtMs + MIN_INTERVAL_MS, cooldownUntilMs)
            if (waitUntil > now) {
                delay(waitUntil - now)
            }
            lastRequestAtMs = System.currentTimeMillis()

            val reqBuilder = Request.Builder()
                .url(url)
                .header("User-Agent", USER_AGENT)
                .header("Accept", "application/json")
                .header("Platform", "pc")
                .header("Language", "zh-hans")
            extraHeaders.forEach { (k, v) -> reqBuilder.header(k, v) }

            httpClient.newCall(reqBuilder.build()).execute().use { resp ->
                if (resp.code == 429) {
                    val retryAfterSec = resp.header("Retry-After")?.toLongOrNull() ?: 3L
                    cooldownUntilMs = System.currentTimeMillis() + maxOf(retryAfterSec * 1000L, RATE_LIMIT_COOLDOWN_MS)
                }
                parser(resp)
            }
        }
    }

    fun executePlainGet(url: String, extraHeaders: Map<String, String> = emptyMap()): Response {
        val reqBuilder = Request.Builder()
            .url(url)
            .header("User-Agent", USER_AGENT)
        extraHeaders.forEach { (k, v) -> reqBuilder.header(k, v) }
        return httpClient.newCall(reqBuilder.build()).execute()
    }

    /** For unit tests to verify rate limiter timing guarantees. */
    internal fun resetForTest() {
        lastRequestAtMs = 0L
        cooldownUntilMs = 0L
    }
}
