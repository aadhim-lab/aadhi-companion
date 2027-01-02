package io.aadhi.device

import android.app.AlarmManager
import android.app.NotificationManager
import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.graphics.Bitmap
import androidx.compose.ui.test.*
import androidx.lifecycle.ViewModelProvider
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File

@OptIn(ExperimentalTestApi::class)
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w1280dp-h800dp-land-mdpi")
class AppTest {
    @get:Rule val screen = createAndroidComposeRule<MainActivity>()
    private val app get() = RuntimeEnvironment.getApplication() as AadhiApplication

    private fun waitFor(text: String) = until(text) {
        screen.onAllNodesWithText(text, substring = true).fetchSemanticsNodes().isNotEmpty()
    }

    /** Lets background work and the main thread take turns. */
    private fun until(what: String, condition: () -> Boolean) {
        repeat(200) {
            shadowOf(android.os.Looper.getMainLooper()).idle()
            screen.waitForIdle()
            if (condition()) return
            Thread.sleep(50)
        }
        picture("failed-" + what.take(8).replace(" ", "-"))
        fail("Did not happen: $what")
    }

    private fun picture(name: String) {
        val folder = File("build/screens").apply { mkdirs() }
        screen.runOnUiThread {
            val view = screen.activity.window.decorView
            val image = Bitmap.createBitmap(view.width, view.height, Bitmap.Config.ARGB_8888)
            view.draw(android.graphics.Canvas(image))
            File(folder, "$name.png").outputStream().use { image.compress(Bitmap.CompressFormat.PNG, 100, it) }
        }
    }

    private fun setUp() {
        screen.mainClock.autoAdvance = true
        waitFor("Hello, I am Aadhi")
        picture("1-setup")
        screen.onNodeWithText("Your name").performTextInput("Asha")
        screen.onNodeWithText("Start").performClick()
        screen.onNodeWithText("Choose a PIN (4 to 8 digits)").performTextInput("1234")
        screen.onNodeWithText("Next").performClick()
        waitFor("May I listen?")
        picture("1-listen")
        screen.onNodeWithText("Not now").performClick()
        waitFor("Connect to your Aadhi account")
        picture("1-connect")
        screen.onNodeWithText("Not now").performClick()
        waitFor("Tap my face and speak, Asha")
    }

    private fun say(text: String) {
        screen.onNodeWithText("Or type here").performTextInput(text)
        screen.onNodeWithText("Send").performClick()
    }

    @Test fun setsUpRemembersAndReminds() {
        setUp()
        picture("2-home")
        say("Remind me to drink water at 8 PM")
        waitFor("Drink water")
        picture("3-reminder")
        assertTrue("nothing is saved before Yes", app.reminders.all().isEmpty())
        screen.onNodeWithText("Yes").performClick()
        until("reminder saved") { app.reminders.all().size == 1 }
        val alarms = app.getSystemService(AlarmManager::class.java)
        until("alarm set") { shadowOf(alarms).scheduledAlarms.isNotEmpty() }
        say("Remember that I like filter coffee")
        waitFor("Shall I remember this?")
        screen.onNodeWithText("Yes").performClick()
        waitFor("I will remember that")
        screen.onNodeWithText("Settings").performClick()
        screen.onNodeWithText("PIN").performTextInput("9999")
        screen.onNodeWithText("Open").performClick()
        waitFor("not right")
        screen.onNodeWithText("PIN").performTextInput("1234")
        screen.onNodeWithText("Open").performClick()
        waitFor("I like filter coffee")
        picture("4-settings")
    }

    /** Every language must fit the narrowest and the usual screen, so each one is also saved as a picture. */
    private fun walkThrough(size: String) {
        screen.mainClock.autoAdvance = true
        waitFor("Hello, I am Aadhi")
        val last = io.aadhi.core.Words.of("ta-IN")
        screen.onNodeWithText(last.name).performClick()
        waitFor(last.hello)
        picture("lang-$size-setup")
        screen.onNodeWithText(last.yourName).performScrollTo().performTextInput("Asha")
        screen.onNodeWithText(last.start).performScrollTo().performClick()
        screen.onNodeWithText(last.choosePin).performScrollTo().performTextInput("1234")
        screen.onNodeWithText(last.next).performScrollTo().performClick()
        waitFor(last.mayIListen)
        picture("lang-$size-listen")
        screen.onNodeWithText(last.notNow).performScrollTo().performClick()
        waitFor(last.connect)
        screen.onNodeWithText(last.notNow).performScrollTo().performClick()
        waitFor(last.tapFace("Asha"))
        assertEquals("ta-IN", app.profiles.load()!!.language)
        screen.onNodeWithText(last.settings).performClick()
        screen.onNodeWithText("PIN").performTextInput("1234")
        screen.onNodeWithText(last.open).performClick()
        waitFor(last.backToAadhi)
        for (words in io.aadhi.core.Words.all) {
            screen.onNodeWithText(words.name).performScrollTo().performClick()
            waitFor(words.whatIRemember)
            picture("lang-$size-settings-${words.tag}")
            screen.onNodeWithText(words.backToAadhi).performScrollTo().performClick()
            waitFor(words.tapFace("Asha"))
            screen.onNodeWithText(words.typeHere).performTextInput("Remind me to drink water at 8 PM every day")
            screen.onNodeWithText(words.send).performClick()
            waitFor(words.everyDay)
            screen.onNodeWithText(words.no).assertExists()
            screen.onNodeWithText(words.send).assertIsDisplayed()
            screen.onNodeWithText(words.settings).assertIsDisplayed()
            picture("lang-$size-talk-${words.tag}")
            screen.onNodeWithText(words.settings).performClick()
            screen.onNodeWithText("PIN").performTextInput("1234")
            screen.onNodeWithText(words.open).performClick()
            waitFor(words.backToAadhi)
        }
    }

    @Test fun speaksFiveLanguages() = walkThrough("wide")
    @Test @Config(qualifiers = "w400dp-h800dp-port-mdpi") fun speaksFiveLanguagesOnAPhone() = walkThrough("phone")

    @Test @Config(qualifiers = "w400dp-h800dp-port-mdpi")
    fun fitsAPhone() {
        setUp()
        say("Remind me to take medicine at 9 PM")
        waitFor("Take medicine")
        screen.onNodeWithText("Yes").assertExists()
        screen.onNodeWithText("Send").assertIsDisplayed()
        picture("5-phone")
    }

    @Test fun warnsWhenTheBatteryIsLow() {
        fun battery(percent: Int, plugged: Int) = @Suppress("DEPRECATION") app.sendStickyBroadcast(android.content.Intent(android.content.Intent.ACTION_BATTERY_CHANGED)
            .putExtra("present", true).putExtra("level", percent).putExtra("scale", 100).putExtra("plugged", plugged))
        battery(64, 1)
        assertEquals(Battery(64, true), Battery.read(app))
        battery(18, 0)
        assertTrue(Battery.read(app)!!.low)
        setUp()
        until("battery warning") {
            shadowOf(android.os.Looper.getMainLooper()).idleFor(java.time.Duration.ofSeconds(1))
            screen.onAllNodesWithText("My battery is at 18 percent", substring = true).fetchSemanticsNodes().isNotEmpty()
        }
        screen.onNodeWithText("Battery 18%").assertIsDisplayed()
        picture("6-low-battery")
    }

    /** Lets time pass, because without an installed voice the text is shown for a few seconds instead. */
    private fun untilLater(what: String, condition: () -> Boolean) = until(what) {
        shadowOf(android.os.Looper.getMainLooper()).idleFor(java.time.Duration.ofMillis(500))
        condition()
    }

    @Test fun talksWithoutTappingAgain() {
        setUp()
        // The wake word needs a real device.
        screen.runOnUiThread { screen.activity.let { ViewModelProvider(it)[CompanionViewModel::class.java] }.run { save(profile.value!!.copy(wakeWord = false)) } }
        shadowOf(app).grantPermissions(android.Manifest.permission.RECORD_AUDIO)
        val service = ComponentName("speech", "speech.Service")
        shadowOf(app.packageManager).run { addServiceIfNotPresent(service); addIntentFilterForService(service, android.content.IntentFilter("android.speech.RecognitionService")) }
        fun ears() = org.robolectric.shadows.ShadowSpeechRecognizer.getLatestSpeechRecognizer()
        fun hear(text: String) = screen.runOnUiThread {
            shadowOf(ears()).triggerOnRmsChanged(9f)
            shadowOf(ears()).triggerOnResults(android.os.Bundle().apply { putStringArrayList(android.speech.SpeechRecognizer.RESULTS_RECOGNITION, arrayListOf(text)) })
        }
        screen.onNodeWithContentDescription("Talk to Aadhi", useUnmergedTree = true).performClick()
        waitFor("Listening. Tap to stop.")
        picture("7-listening")
        val first = ears()
        hear("Remind me to drink water at 8 PM")
        waitFor("Shall I set this reminder")
        picture("8-speaking")
        untilLater("listens for yes") { ears() !== first }
        waitFor("Say yes or no, or tap a button.")
        picture("9-yes-or-no")
        val second = ears()
        hear("Yes please")
        until("reminder saved") { app.reminders.all().size == 1 }
        untilLater("listens for the next question") { ears() !== second }
        waitFor("Listening. Tap to stop.")
        hear("Thank you")
        waitFor("Try asking")
        picture("10-home")
    }

    @Test fun aLinkNeedsThePin() {
        setUp()
        val link = android.content.Intent(android.content.Intent.ACTION_VIEW, android.net.Uri.parse("aadhi://link?url=https%3A%2F%2Faadhi.example.com&code=abc"))
        screen.runOnUiThread { androidx.test.platform.app.InstrumentationRegistry.getInstrumentation().callActivityOnNewIntent(screen.activity, link) }
        waitFor("Connect this device to aadhi.example.com?")
        picture("11-link")
        assertNull(app.platform())
        screen.onNodeWithText("Back").performClick()
        waitFor("Tap my face and speak, Asha")
    }

    @Test fun dueReminderNotifiesWhenHidden() {
        app.reminders.add(io.aadhi.core.Proposal.Reminder("Take medicine", "2020-01-01T08:00:00+05:30"))
        app.visible = false
        ReminderReceiver().onReceive(app, android.content.Intent())
        assertEquals(listOf("Reminder: Take medicine"), app.announcements.value)
        assertEquals(1, shadowOf(app.getSystemService(NotificationManager::class.java)).size())
        assertTrue(app.reminders.all().isEmpty())
    }

    @Test fun locksOnlyADedicatedDevice() {
        val policy = app.getSystemService(Context.DEVICE_POLICY_SERVICE) as DevicePolicyManager
        assertFalse(Kiosk.isDedicated(screen.activity))
        shadowOf(policy).setDeviceOwner(ComponentName(app, DeviceOwnerReceiver::class.java))
        screen.activityRule.scenario.onActivity { Kiosk.apply(it) }
        assertArrayEquals(arrayOf(app.packageName), policy.getLockTaskPackages(ComponentName(app, DeviceOwnerReceiver::class.java)))
    }
}
