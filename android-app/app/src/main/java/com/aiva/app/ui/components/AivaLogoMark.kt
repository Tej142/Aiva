package com.aiva.app.ui.components

import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.aiva.app.ui.theme.LocalAivaColors

enum class VoiceUiState {
    IDLE,
    LISTENING,
    THINKING,
    SPEAKING
}

@Composable
fun AivaLogoMark(
    voiceState: VoiceUiState = VoiceUiState.IDLE,
    size: Dp = 56.dp,
    modifier: Modifier = Modifier
) {
    val colors = LocalAivaColors.current
    val transition = rememberInfiniteTransition(label = "aivaLogoAnim")
    val pulse by transition.animateFloat(
        initialValue = 1.0f,
        targetValue = when (voiceState) {
            VoiceUiState.LISTENING -> 1.24f
            VoiceUiState.SPEAKING -> 1.15f
            VoiceUiState.THINKING -> 1.08f
            VoiceUiState.IDLE -> 1.0f
        },
        animationSpec = infiniteRepeatable(
            animation = tween(
                durationMillis = when (voiceState) {
                    VoiceUiState.LISTENING -> 650
                    VoiceUiState.SPEAKING -> 850
                    VoiceUiState.THINKING -> 1100
                    VoiceUiState.IDLE -> 2400
                },
                easing = FastOutSlowInEasing
            ),
            repeatMode = RepeatMode.Reverse
        ),
        label = "pulse"
    )

    val ringColor = when (voiceState) {
        VoiceUiState.LISTENING -> colors.sunCoral.copy(alpha = 0.28f)
        VoiceUiState.SPEAKING -> colors.accentBrown.copy(alpha = 0.24f)
        VoiceUiState.THINKING -> colors.sunCoral.copy(alpha = 0.16f)
        VoiceUiState.IDLE -> Color.Transparent
    }

    Box(modifier = modifier.size(size * 1.3f), contentAlignment = Alignment.Center) {
        Canvas(modifier = Modifier.size(size * 1.25f)) {
            if (voiceState != VoiceUiState.IDLE) {
                drawCircle(
                    color = ringColor,
                    radius = (this.size.minDimension / 2f) * (pulse / 1.24f)
                )
            }
        }
        Canvas(modifier = Modifier.size(size)) {
            val w = this.size.width
            val h = this.size.height
            val leftSlope = Path().apply {
                moveTo(w * 0.50f, h * 0.125f)
                lineTo(w * 0.156f, h * 0.844f)
                lineTo(w * 0.336f, h * 0.844f)
                lineTo(w * 0.50f, h * 0.484f)
                lineTo(w * 0.664f, h * 0.844f)
                lineTo(w * 0.844f, h * 0.844f)
                close()
            }
            val rightHighlight = Path().apply {
                moveTo(w * 0.50f, h * 0.125f)
                lineTo(w * 0.664f, h * 0.844f)
                lineTo(w * 0.844f, h * 0.844f)
                close()
            }
            val innerPeak = Path().apply {
                moveTo(w * 0.359f, h * 0.664f)
                lineTo(w * 0.641f, h * 0.664f)
                lineTo(w * 0.591f, h * 0.547f)
                lineTo(w * 0.409f, h * 0.547f)
                close()
            }

            val mainInk = if (voiceState == VoiceUiState.LISTENING) colors.sunCoral else Color(0xFF5A423A)
            val shadeInk = if (colors.isDark && voiceState == VoiceUiState.IDLE) colors.accentBrown else Color(0xFF7D6055)
            val barInk = if (colors.isDark) colors.textPrimary else Color(0xFF3A2A25)

            drawPath(leftSlope, color = mainInk)
            drawPath(rightHighlight, color = shadeInk)
            drawPath(innerPeak, color = barInk)
        }
    }
}
