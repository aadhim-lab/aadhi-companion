package io.aadhi.device

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory

class MainActivity : ComponentActivity() {
    private val model by viewModels<CompanionViewModel> {
        viewModelFactory { initializer { CompanionViewModel(application) } }
    }
    private val askMic = registerForActivityResult(ActivityResultContracts.RequestPermission()) { model.tapFace(it) }
    private val askMicOnly = registerForActivityResult(ActivityResultContracts.RequestPermission()) {}
    private val askNotify = registerForActivityResult(ActivityResultContracts.RequestPermission()) {}

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setContent { AadhiScreens(model, onTalk = ::talk, onAllowReminders = ::allowReminders, askForMic = ::askForMic) }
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
