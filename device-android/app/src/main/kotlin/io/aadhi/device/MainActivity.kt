package io.aadhi.device

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    private val model by viewModels<CompanionViewModel> {
        viewModelFactory { initializer { CompanionViewModel(application) } }
    }
    private val askMic = registerForActivityResult(ActivityResultContracts.RequestPermission()) { model.tapFace(it) }
    private val askMicOnly = registerForActivityResult(ActivityResultContracts.RequestPermission()) {}
    private val askBoth = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { afterAsking?.invoke(); afterAsking = null }
    private var afterAsking: (() -> Unit)? = null
    private val askNotify = registerForActivityResult(ActivityResultContracts.RequestPermission()) {}

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setContent { AadhiScreens(model, onTalk = ::talk, onAllowReminders = ::allowReminders, askForMic = ::askForMic, askAtSetup = ::askAtSetup) }
        if (savedInstanceState == null) readLink(intent)
        lifecycleScope.launch { while (true) { delay(1_000); dimWhenUnused() } }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        readLink(intent)
    }

    /** A link from the platform's site, opened on this device. Nothing happens until the owner has entered the PIN. */
    private fun readLink(intent: Intent?) {
        val link = intent?.data?.takeIf { intent.action == Intent.ACTION_VIEW && it.scheme == "aadhi" && it.host == "link" } ?: return
        model.linkRequest.value = LinkRequest(link.getQueryParameter("url") ?: return, link.getQueryParameter("code") ?: return)
    }

    /** Asks for the microphone and for reminder notices together, once. */
    private fun askAtSetup(then: () -> Unit) {
        afterAsking = then
        askBoth.launch(listOfNotNull(Manifest.permission.RECORD_AUDIO,
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) Manifest.permission.POST_NOTIFICATIONS else null).toTypedArray())
    }

    override fun onUserInteraction() { model.used(); brighten() }

    /** The screen uses most of the battery, so it dims when nobody has used Aadhi for two minutes. */
    private fun dimWhenUnused() {
        val battery = model.battery.value
        if (battery != null && !battery.charging && model.unusedForMs() > 120_000) brightness(0.1f) else brighten()
    }

    private fun brighten() = brightness(WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE)

    private fun brightness(value: Float) {
        if (window.attributes.screenBrightness != value) window.attributes = window.attributes.apply { screenBrightness = value }
    }

    private fun granted(permission: String) = checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED

    private fun talk() {
        if (granted(Manifest.permission.RECORD_AUDIO) || model.micOff.value) model.tapFace(granted(Manifest.permission.RECORD_AUDIO))
        else askMic.launch(Manifest.permission.RECORD_AUDIO)
    }

    private fun askForMic(): Boolean {
        if (granted(Manifest.permission.RECORD_AUDIO)) return true
        askMicOnly.launch(Manifest.permission.RECORD_AUDIO)
        return false
    }

    private fun allowReminders() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && !granted(Manifest.permission.POST_NOTIFICATIONS)) {
            askNotify.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }

    override fun onResume() {
        super.onResume()
        AadhiApplication.from(this).visible = true
        Kiosk.apply(this)
    }

    override fun onPause() {
        AadhiApplication.from(this).visible = false
        model.cancelIfListening()
        super.onPause()
    }
}
