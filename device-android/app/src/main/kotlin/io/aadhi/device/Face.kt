package io.aadhi.device

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import io.aadhi.core.Phase
import kotlinx.coroutines.delay
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.sin
import kotlin.random.Random

/** Aadhi's face, drawn on the device. The mouth moves while speaking but does not match exact sounds yet. */
@Composable
fun AadhiFace(phase: Phase, modifier: Modifier = Modifier, level: Float = 0f) {
    val loud by animateFloatAsState(level, tween(90))
    val clock = remember { Animatable(0f) }
    // The face is on screen all day, so when idle only the eyes move and the device stays cool.
    LaunchedEffect(phase == Phase.IDLE) {
        clock.snapTo(0f)
        if (phase != Phase.IDLE) clock.animateTo(1f, infiniteRepeatable(tween(4_000, easing = LinearEasing), RepeatMode.Restart))
    }
    val eyes = remember { Animatable(1f) }
    LaunchedEffect(Unit) {
        while (true) {
            delay(Random.nextLong(2_500, 5_500))
            eyes.animateTo(0.08f, tween(80))
            eyes.animateTo(1f, tween(120))
        }
    }
    Canvas(modifier) {
        val time = clock.value
        fun wave(cycles: Int) = sin(time * cycles * 2 * PI).toFloat()
        val radius = size.minDimension * 0.36f
        val middle = Offset(size.width / 2, size.height / 2 + wave(1) * radius * 0.02f)
        val ring = when (phase) {
            Phase.LISTENING -> Palette.listen
            Phase.THINKING -> Palette.think
            Phase.SPEAKING, Phase.CONFIRMING -> Palette.amber
            Phase.IDLE -> Palette.panel
        }
        // The ring follows the voice, so the person sees that they are heard.
        val pulse = if (phase == Phase.LISTENING) 1.14f + wave(2) * 0.02f + loud * 0.18f else 1.14f
        if (phase == Phase.THINKING) {
            val r = radius * 1.14f
            drawArc(ring, time * 720f, 100f, false, middle - Offset(r, r), Size(r * 2, r * 2),
                style = Stroke(radius * 0.06f, cap = StrokeCap.Round))
        } else {
            if (phase == Phase.LISTENING) drawCircle(ring.copy(alpha = 0.18f), radius * (pulse + 0.1f + loud * 0.1f), middle)
            drawCircle(ring, radius * pulse, middle, style = Stroke(radius * if (phase == Phase.LISTENING) 0.08f else 0.05f))
        }
        drawCircle(Palette.amber, radius, middle)

        val look = if (phase == Phase.THINKING) Offset(radius * 0.05f * wave(1), -radius * 0.06f) else Offset.Zero
        val eye = Size(radius * 0.2f, radius * 0.3f * eyes.value * if (phase == Phase.LISTENING) 1.15f else 1f)
        for (side in listOf(-1, 1)) {
            val at = middle + Offset(side * radius * 0.36f, -radius * 0.2f) + look
            drawOval(Palette.night, at - Offset(eye.width / 2, eye.height / 2), eye)
        }
        val mouth = middle + Offset(0f, radius * 0.36f)
        val half = radius * 0.3f
        if (phase == Phase.SPEAKING) {
            val open = radius * (0.06f + 0.2f * abs(wave(9) * 0.6f + wave(14) * 0.4f))
            drawOval(Palette.night, mouth - Offset(half * 0.8f, open / 2), Size(half * 1.6f, open))
        } else {
            val smile = Path().apply {
                moveTo(mouth.x - half, mouth.y)
                quadraticTo(mouth.x, mouth.y + radius * if (phase == Phase.THINKING) 0.04f else 0.24f, mouth.x + half, mouth.y)
            }
            drawPath(smile, Palette.night, style = Stroke(radius * 0.07f, cap = StrokeCap.Round))
        }
    }
}
