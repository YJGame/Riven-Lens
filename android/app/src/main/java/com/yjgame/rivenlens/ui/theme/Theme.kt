package com.yjgame.rivenlens.ui.theme

import androidx.compose.material3.ColorScheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.Density

data class RivenPalette(
    val bg: Color,
    val surface: Color,
    val surfaceElevated: Color,
    val primary: Color,
    val secondary: Color,
    val textPrimary: Color,
    val textSecondary: Color,
    val emerald: Color,
    val amber: Color,
    val crimson: Color,
    val purple: Color,
    val borderInk: Color,
    val onAccent: Color,
    val isLight: Boolean
)

data class ThemeOption(
    val id: String,
    val labelZh: String,
    val labelEn: String,
    val previewAccent: Color,
    val previewBg: Color
)

val PaperBrutalPalette = RivenPalette(
    bg = Color(0xFFF7F3EC),
    surface = Color(0xFFFFFFFF),
    surfaceElevated = Color(0xFFEFEAE1),
    primary = Color(0xFFD62828),
    secondary = Color(0xFF0284C7),
    textPrimary = Color(0xFF181818),
    textSecondary = Color(0xFF52525B),
    emerald = Color(0xFF047857),
    amber = Color(0xFFB45309),
    crimson = Color(0xFFD62828),
    purple = Color(0xFF7E22CE),
    borderInk = Color(0xFF181818),
    onAccent = Color(0xFFFFFFFF),
    isLight = true
)

val DarkGoldPalette = RivenPalette(
    bg = Color(0xFF0F1419),
    surface = Color(0xFF1A222C),
    surfaceElevated = Color(0xFF232D3B),
    primary = Color(0xFFF0B90B),
    secondary = Color(0xFF38BDF8),
    textPrimary = Color(0xFFF3F4F6),
    textSecondary = Color(0xFF9CA3AF),
    emerald = Color(0xFF10B981),
    amber = Color(0xFFF59E0B),
    crimson = Color(0xFFEF4444),
    purple = Color(0xFFA855F7),
    borderInk = Color(0xFF2E3B4E),
    onAccent = Color(0xFF0F1419),
    isLight = false
)

val OrokinVoidPalette = RivenPalette(
    bg = Color(0xFF120C20),
    surface = Color(0xFF1B132E),
    surfaceElevated = Color(0xFF261C40),
    primary = Color(0xFFFFD166),
    secondary = Color(0xFFA876FF),
    textPrimary = Color(0xFFEFE4FF),
    textSecondary = Color(0xFFB3A1D1),
    emerald = Color(0xFF34D399),
    amber = Color(0xFFFBBF24),
    crimson = Color(0xFFF87171),
    purple = Color(0xFFC084FC),
    borderInk = Color(0xFF4C3575),
    onAccent = Color(0xFF120C20),
    isLight = false
)

val OrokinPrimePalette = RivenPalette(
    bg = Color(0xFF17140D),
    surface = Color(0xFF221D13),
    surfaceElevated = Color(0xFF2E271A),
    primary = Color(0xFFF5C542),
    secondary = Color(0xFFFFE58F),
    textPrimary = Color(0xFFFFFBEB),
    textSecondary = Color(0xFFC7BCA0),
    emerald = Color(0xFF10B981),
    amber = Color(0xFFF59E0B),
    crimson = Color(0xFFEF4444),
    purple = Color(0xFFC084FC),
    borderInk = Color(0xFF5A4B28),
    onAccent = Color(0xFF17140D),
    isLight = false
)

val CorpusCyberPalette = RivenPalette(
    bg = Color(0xFF0B1726),
    surface = Color(0xFF112236),
    surfaceElevated = Color(0xFF182F4A),
    primary = Color(0xFF22D3EE),
    secondary = Color(0xFF38BDF8),
    textPrimary = Color(0xFFE0F2FE),
    textSecondary = Color(0xFF94B8D4),
    emerald = Color(0xFF34D399),
    amber = Color(0xFFFBBF24),
    crimson = Color(0xFFFB7185),
    purple = Color(0xFFA78BFA),
    borderInk = Color(0xFF234E73),
    onAccent = Color(0xFF0B1726),
    isLight = false
)

val KuvaCrimsonPalette = RivenPalette(
    bg = Color(0xFF1D0B12),
    surface = Color(0xFF2A111B),
    surfaceElevated = Color(0xFF381825),
    primary = Color(0xFFFB7185),
    secondary = Color(0xFFF43F5E),
    textPrimary = Color(0xFFFFE4E6),
    textSecondary = Color(0xFFCDA0AA),
    emerald = Color(0xFF34D399),
    amber = Color(0xFFFBBF24),
    crimson = Color(0xFFF43F5E),
    purple = Color(0xFFC084FC),
    borderInk = Color(0xFF632437),
    onAccent = Color(0xFF1D0B12),
    isLight = false
)

val JadeEmeraldPalette = RivenPalette(
    bg = Color(0xFF0A1A16),
    surface = Color(0xFF102620),
    surfaceElevated = Color(0xFF17342C),
    primary = Color(0xFF34D399),
    secondary = Color(0xFF6EE7B7),
    textPrimary = Color(0xFFECFDF5),
    textSecondary = Color(0xFF94C5B6),
    emerald = Color(0xFF34D399),
    amber = Color(0xFFFBBF24),
    crimson = Color(0xFFF87171),
    purple = Color(0xFFA78BFA),
    borderInk = Color(0xFF215747),
    onAccent = Color(0xFF0A1A16),
    isLight = false
)

val AllThemeOptions: List<ThemeOption> = listOf(
    ThemeOption("paper_brutal", "复古纸刊", "Paper Brutal", PaperBrutalPalette.primary, PaperBrutalPalette.bg),
    ThemeOption("dark_gold", "深黑金", "Dark Gold", DarkGoldPalette.primary, DarkGoldPalette.bg),
    ThemeOption("orokin_void", "虚空紫", "Orokin Void", OrokinVoidPalette.primary, OrokinVoidPalette.bg),
    ThemeOption("orokin_prime", "奥罗金", "Orokin Prime", OrokinPrimePalette.primary, OrokinPrimePalette.bg),
    ThemeOption("corpus_cyber", "科普斯赛博", "Corpus Cyber", CorpusCyberPalette.primary, CorpusCyberPalette.bg),
    ThemeOption("kuva_crimson", "赤毒绯红", "Kuva Crimson", KuvaCrimsonPalette.primary, KuvaCrimsonPalette.bg),
    ThemeOption("jade_emerald", "翠玉", "Jade Emerald", JadeEmeraldPalette.primary, JadeEmeraldPalette.bg)
)

fun resolvePalette(themeMode: String): RivenPalette = when (themeMode) {
    "dark_gold" -> DarkGoldPalette
    "orokin_void" -> OrokinVoidPalette
    "orokin_prime" -> OrokinPrimePalette
    "corpus_cyber" -> CorpusCyberPalette
    "kuva_crimson" -> KuvaCrimsonPalette
    "jade_emerald" -> JadeEmeraldPalette
    else -> PaperBrutalPalette
}

private val activePaletteState = mutableStateOf(PaperBrutalPalette)

val ObsidianBg: Color get() = activePaletteState.value.bg
val SurfaceCard: Color get() = activePaletteState.value.surface
val SurfaceElevated: Color get() = activePaletteState.value.surfaceElevated
val OrokinGold: Color get() = activePaletteState.value.primary
val VoidCyan: Color get() = activePaletteState.value.secondary
val TextPrimary: Color get() = activePaletteState.value.textPrimary
val TextSecondary: Color get() = activePaletteState.value.textSecondary
val EmeraldOk: Color get() = activePaletteState.value.emerald
val AmberWarn: Color get() = activePaletteState.value.amber
val CrimsonAlert: Color get() = activePaletteState.value.crimson
val PurpleRiven: Color get() = activePaletteState.value.purple
val BorderInk: Color get() = activePaletteState.value.borderInk
val OnAccentText: Color get() = activePaletteState.value.onAccent
val IsLightTheme: Boolean get() = activePaletteState.value.isLight

private val PaperBrutalColorScheme = lightColorScheme(
    primary = PaperBrutalPalette.primary,
    onPrimary = PaperBrutalPalette.onAccent,
    primaryContainer = Color(0xFFFEE2E2),
    onPrimaryContainer = PaperBrutalPalette.primary,
    secondary = PaperBrutalPalette.secondary,
    onSecondary = Color(0xFFFFFFFF),
    secondaryContainer = Color(0xFFE0F2FE),
    onSecondaryContainer = PaperBrutalPalette.secondary,
    tertiary = PaperBrutalPalette.purple,
    onTertiary = Color(0xFFFFFFFF),
    background = PaperBrutalPalette.bg,
    onBackground = PaperBrutalPalette.textPrimary,
    surface = PaperBrutalPalette.surface,
    onSurface = PaperBrutalPalette.textPrimary,
    surfaceVariant = PaperBrutalPalette.surfaceElevated,
    onSurfaceVariant = PaperBrutalPalette.textSecondary,
    surfaceContainerLowest = PaperBrutalPalette.surface,
    surfaceContainerLow = PaperBrutalPalette.bg,
    surfaceContainer = PaperBrutalPalette.surfaceElevated,
    surfaceContainerHigh = Color(0xFFE7E0D5),
    surfaceContainerHighest = Color(0xFFDFD7CA),
    outline = PaperBrutalPalette.borderInk,
    outlineVariant = Color(0xFFD4CCC0),
    error = PaperBrutalPalette.crimson,
    onError = Color(0xFFFFFFFF)
)

private fun buildDarkColorScheme(palette: RivenPalette): ColorScheme = darkColorScheme(
    primary = palette.primary,
    onPrimary = palette.onAccent,
    primaryContainer = palette.surfaceElevated,
    onPrimaryContainer = palette.primary,
    secondary = palette.secondary,
    onSecondary = palette.bg,
    secondaryContainer = palette.surfaceElevated,
    onSecondaryContainer = palette.secondary,
    tertiary = palette.purple,
    onTertiary = palette.bg,
    background = palette.bg,
    onBackground = palette.textPrimary,
    surface = palette.surface,
    onSurface = palette.textPrimary,
    surfaceVariant = palette.surfaceElevated,
    onSurfaceVariant = palette.textSecondary,
    surfaceContainerLowest = palette.bg,
    surfaceContainerLow = palette.surface,
    surfaceContainer = palette.surface,
    surfaceContainerHigh = palette.surfaceElevated,
    surfaceContainerHighest = palette.surfaceElevated,
    outline = palette.borderInk,
    outlineVariant = palette.borderInk.copy(alpha = 0.65f),
    error = palette.crimson,
    onError = Color(0xFFFFFFFF)
)

@Composable
fun RivenLensTheme(
    themeMode: String = "paper_brutal",
    fontScale: Float = 1.0f,
    content: @Composable () -> Unit
) {
    val palette = resolvePalette(themeMode)
    if (activePaletteState.value != palette) {
        activePaletteState.value = palette
    }
    val colorScheme = if (palette.isLight) PaperBrutalColorScheme else buildDarkColorScheme(palette)
    val clampedScale = fontScale.coerceIn(0.85f, 1.30f)
    val baseDensity = LocalDensity.current

    CompositionLocalProvider(
        LocalDensity provides Density(
            density = baseDensity.density,
            fontScale = baseDensity.fontScale * clampedScale
        )
    ) {
        MaterialTheme(
            colorScheme = colorScheme,
            content = content
        )
    }
}
