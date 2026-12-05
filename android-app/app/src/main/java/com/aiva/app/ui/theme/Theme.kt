package com.aiva.app.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color

data class AivaExtendedColors(
    val isDark: Boolean,
    val bgPage: Color,
    val bgCard: Color,
    val bgSubtle: Color,
    val userBubble: Color,
    val borderSubtle: Color,
    val borderCard: Color,
    val textPrimary: Color,
    val textSecondary: Color,
    val textMuted: Color,
    val accentBrown: Color,
    val accentText: Color,
    val sunCoral: Color,
    val coralSoftSurface: Color,
    val coralSoftForeground: Color,
    val statusOnline: Color,
    val onlineSoftSurface: Color,
    val statusOffline: Color,
    val statusError: Color,
    val errorSoftSurface: Color
)

private val LightExtended = AivaExtendedColors(
    isDark = false,
    bgPage = AivaColors.BgPage,
    bgCard = AivaColors.BgCard,
    bgSubtle = AivaColors.BgSubtle,
    userBubble = AivaColors.UserBubble,
    borderSubtle = AivaColors.BorderSubtle,
    borderCard = AivaColors.BorderCard,
    textPrimary = AivaColors.TextPrimary,
    textSecondary = AivaColors.TextSecondary,
    textMuted = AivaColors.TextMuted,
    accentBrown = AivaColors.AccentBrown,
    accentText = AivaColors.AccentText,
    sunCoral = AivaColors.SunCoral,
    coralSoftSurface = AivaColors.CoralSoftSurface,
    coralSoftForeground = AivaColors.CoralSoftForeground,
    statusOnline = AivaColors.StatusOnline,
    onlineSoftSurface = AivaColors.OnlineSoftSurface,
    statusOffline = AivaColors.StatusOffline,
    statusError = AivaColors.StatusError,
    errorSoftSurface = AivaColors.ErrorSoftSurface
)

private val DarkExtended = AivaExtendedColors(
    isDark = true,
    bgPage = AivaColors.DarkBgPage,
    bgCard = AivaColors.DarkCard,
    bgSubtle = AivaColors.DarkSubtle,
    userBubble = AivaColors.DarkUserBubble,
    borderSubtle = AivaColors.DarkBorder,
    borderCard = AivaColors.DarkBorderStrong,
    textPrimary = AivaColors.DarkTextPrimary,
    textSecondary = AivaColors.DarkTextSecondary,
    textMuted = AivaColors.DarkTextMuted,
    accentBrown = AivaColors.DarkAccent,
    accentText = AivaColors.DarkAccentText,
    sunCoral = AivaColors.SunCoral,
    coralSoftSurface = AivaColors.DarkCoralSoft,
    coralSoftForeground = AivaColors.DarkCoralText,
    statusOnline = AivaColors.DarkStatusOnline,
    onlineSoftSurface = AivaColors.DarkOnlineSoft,
    statusOffline = AivaColors.DarkTextMuted,
    statusError = AivaColors.StatusError,
    errorSoftSurface = AivaColors.DarkCoralSoft
)

val LocalAivaColors = staticCompositionLocalOf { LightExtended }

private val LightScheme = lightColorScheme(
    primary = AivaColors.AccentBrown,
    onPrimary = AivaColors.AccentText,
    primaryContainer = AivaColors.BgSubtle,
    onPrimaryContainer = AivaColors.TextPrimary,
    secondary = AivaColors.SunCoral,
    onSecondary = AivaColors.AccentText,
    secondaryContainer = AivaColors.CoralSoftSurface,
    onSecondaryContainer = AivaColors.CoralSoftForeground,
    background = AivaColors.BgPage,
    onBackground = AivaColors.TextPrimary,
    surface = AivaColors.BgCard,
    onSurface = AivaColors.TextPrimary,
    surfaceVariant = AivaColors.BgSubtle,
    onSurfaceVariant = AivaColors.TextSecondary,
    outline = AivaColors.BorderCard,
    outlineVariant = AivaColors.BorderSubtle,
    error = AivaColors.StatusError,
    onError = Color.White
)

private val DarkScheme = darkColorScheme(
    primary = AivaColors.DarkAccent,
    onPrimary = AivaColors.DarkAccentText,
    primaryContainer = AivaColors.DarkSubtle,
    onPrimaryContainer = AivaColors.DarkTextPrimary,
    secondary = AivaColors.SunCoral,
    onSecondary = AivaColors.DarkAccentText,
    secondaryContainer = AivaColors.DarkCoralSoft,
    onSecondaryContainer = AivaColors.DarkCoralText,
    background = AivaColors.DarkBgPage,
    onBackground = AivaColors.DarkTextPrimary,
    surface = AivaColors.DarkCard,
    onSurface = AivaColors.DarkTextPrimary,
    surfaceVariant = AivaColors.DarkSubtle,
    onSurfaceVariant = AivaColors.DarkTextSecondary,
    outline = AivaColors.DarkBorderStrong,
    outlineVariant = AivaColors.DarkBorder,
    error = AivaColors.StatusError,
    onError = Color.White
)

@Composable
fun AivaTheme(
    darkTheme: Boolean = false,
    content: @Composable () -> Unit
) {
    val ext = if (darkTheme) DarkExtended else LightExtended
    val scheme = if (darkTheme) DarkScheme else LightScheme

    CompositionLocalProvider(LocalAivaColors provides ext) {
        MaterialTheme(
            colorScheme = scheme,
            typography = AivaTypography,
            content = content
        )
    }
}
