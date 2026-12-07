package com.yjgame.rivenlens.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

val OrokinGold = Color(0xFFD4AF37)
val VoidCyan = Color(0xFF38BDF8)
val ObsidianBg = Color(0xFF0D1117)
val SurfaceCard = Color(0xFF161B22)
val SurfaceElevated = Color(0xFF1F2630)
val TextPrimary = Color(0xFFF0F6FC)
val TextSecondary = Color(0xFF8B949E)
val EmeraldOk = Color(0xFF10B981)
val AmberWarn = Color(0xFFF59E0B)
val CrimsonAlert = Color(0xFFEF4444)
val PurpleRiven = Color(0xFFA855F7)

private val RivenDarkScheme = darkColorScheme(
    primary = OrokinGold,
    onPrimary = Color(0xFF111318),
    secondary = VoidCyan,
    onSecondary = Color(0xFF0B1220),
    tertiary = PurpleRiven,
    background = ObsidianBg,
    onBackground = TextPrimary,
    surface = SurfaceCard,
    onSurface = TextPrimary,
    surfaceVariant = SurfaceElevated,
    onSurfaceVariant = TextSecondary,
    error = CrimsonAlert
)

@Composable
fun RivenLensTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = RivenDarkScheme,
        content = content
    )
}
