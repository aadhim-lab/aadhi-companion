package io.aadhi.device

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import io.aadhi.core.Phase
import io.aadhi.core.PinLock
import io.aadhi.core.Profile
import io.aadhi.core.Proposal
import java.time.Instant
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter

object Palette {
    val night = Color(0xFF101826)
    val panel = Color(0xFF24324A)
    val amber = Color(0xFFF2A541)
    val listen = Color(0xFF5FD3A6)
    val think = Color(0xFF8DB4F5)
    val text = Color(0xFFF3F5F9)
    val quiet = Color(0xFFB4BFD0)
}

private val colors = darkColorScheme(primary = Palette.amber, onPrimary = Palette.night, background = Palette.night,
    onBackground = Palette.text, surface = Palette.night, onSurface = Palette.text, onSurfaceVariant = Palette.quiet)
private val dayTime = DateTimeFormatter.ofPattern("EEE d MMM, h:mm a")

private enum class Page { TALK, LOCK, SETTINGS }

@Composable
fun AadhiScreens(model: CompanionViewModel, onTalk: () -> Unit, onAllowReminders: () -> Unit, askForMic: () -> Boolean) {
    MaterialTheme(colorScheme = colors) {
        Surface(Modifier.fillMaxSize()) {
            Box(Modifier.safeDrawingPadding().fillMaxSize()) {
                val profile by model.profile.collectAsStateWithLifecycle()
                var page by remember { mutableStateOf(Page.TALK) }
                val role by model.role.collectAsStateWithLifecycle()
                val current = profile
                val host = remember(role?.id) { if (role == null) null else model.roleHost(askForMic) { page = Page.LOCK } }
                if (current == null) SetupPage(model::finishSetup)
                else when (page) {
                    Page.TALK -> if (host != null) RoleScreen(model, host) else TalkPage(model, current, onTalk, onAllowReminders) { model.cancel(); page = Page.LOCK }
                    Page.LOCK -> LockPage(model, { page = Page.SETTINGS }) { page = Page.TALK }
                    Page.SETTINGS -> SettingsPage(model, current) { page = Page.TALK }
                }
            }
        }
    }
}

@Composable
private fun SetupPage(onDone: (String, String) -> Unit) {
    var name by rememberSaveable { mutableStateOf("") }
    var pin by remember { mutableStateOf("") }
    var saving by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).imePadding().padding(24.dp),
        Arrangement.spacedBy(16.dp, Alignment.CenterVertically), Alignment.CenterHorizontally) {
        AadhiFace(Phase.IDLE, Modifier.size(180.dp))
        Text("Hello, I am Aadhi", fontSize = 32.sp)
        Text("What should I call you?", color = Palette.quiet)
        OutlinedTextField(name, { name = it.take(40) }, Modifier.widthIn(max = 420.dp).fillMaxWidth(), label = { Text("Your name") }, singleLine = true)
        PinField(pin, "Choose a PIN (4 to 8 digits)", {}) { pin = it }
        Text("The PIN protects your memories, reminders and settings.", color = Palette.quiet, textAlign = TextAlign.Center)
        Button({ saving = true; onDone(name, pin) }, enabled = name.isNotBlank() && pin.length >= 4 && !saving) { Text("Start") }
    }
}

@Composable
private fun PinField(value: String, label: String, onGo: () -> Unit, onChange: (String) -> Unit) {
    OutlinedTextField(value, { typed -> onChange(typed.filter { it in '0'..'9' }.take(8)) }, Modifier.widthIn(max = 420.dp).fillMaxWidth(),
        label = { Text(label) }, singleLine = true, visualTransformation = PasswordVisualTransformation(),
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword, imeAction = ImeAction.Done),
        keyboardActions = KeyboardActions(onDone = { onGo() }))
}

@Composable
private fun TalkPage(model: CompanionViewModel, profile: Profile, onTalk: () -> Unit, onAllowReminders: () -> Unit, onSettings: () -> Unit) {
    val state by model.conversation.collectAsStateWithLifecycle()
    val demo by model.demo.collectAsStateWithLifecycle()
    val micOff by model.micOff.collectAsStateWithLifecycle()
    val battery by model.battery.collectAsStateWithLifecycle()
    val listening by model.listeningForName.collectAsStateWithLifecycle()
    var typed by rememberSaveable { mutableStateOf("") }
    val send = { if (typed.isNotBlank()) { model.send(typed); typed = "" } }

    Column(Modifier.fillMaxSize().imePadding().padding(horizontal = 24.dp, vertical = 12.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text(if (demo) "Demo, not linked to the Aadhi platform" else "Aadhi", Modifier.weight(1f), color = Palette.quiet, fontSize = 14.sp)
            battery?.let { Text(if (it.charging) "Charging ${it.percent}%" else "Battery ${it.percent}%",
                Modifier.padding(end = 12.dp), color = if (it.low) Palette.amber else Palette.quiet, fontSize = 14.sp) }
            TextButton(model::toggleMic) { Text(if (micOff) "Microphone is off" else "Turn mic off") }
            TextButton(onSettings) { Text("Settings") }
        }
        AadhiFace(state.phase, Modifier.weight(1f).fillMaxWidth().clickable(remember { MutableInteractionSource() }, null,
            onClickLabel = "Talk to Aadhi", role = Role.Button, onClick = onTalk))
        Column(Modifier.widthIn(max = 720.dp).fillMaxWidth().heightIn(min = 120.dp, max = 260.dp).verticalScroll(rememberScrollState()),
            Arrangement.spacedBy(8.dp), Alignment.CenterHorizontally) {
            if (state.heard.isNotBlank()) Text("You: ${state.heard}", color = Palette.quiet, textAlign = TextAlign.Center)
            Text(when (state.phase) {
                Phase.IDLE -> state.reply.ifEmpty { if (listening) "Say \"Hey Aadhi\", or tap my face, ${profile.name}" else "Tap my face and speak, ${profile.name}" }
                Phase.LISTENING -> if (state.heard.isBlank() && state.reply.isNotBlank()) state.reply else "Listening. Tap to stop."
                Phase.THINKING -> "One moment"
                else -> state.reply
            }, fontSize = 24.sp, lineHeight = 32.sp, textAlign = TextAlign.Center)
            if (state.sources.isNotEmpty()) Text("Source: " + state.sources.joinToString { it.title }, color = Palette.quiet, fontSize = 14.sp)
            state.proposal?.let { ProposalCard(it) { yes -> if (yes && it is Proposal.Reminder) onAllowReminders(); model.decide(yes) } }
        }
        Spacer(Modifier.height(12.dp))
        Row(Modifier.widthIn(max = 720.dp), verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(typed, { typed = it.take(500) }, Modifier.weight(1f), placeholder = { Text("Or type here") }, singleLine = true,
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send), keyboardActions = KeyboardActions(onSend = { send() }))
            Spacer(Modifier.width(12.dp))
            Button(send, enabled = typed.isNotBlank()) { Text("Send") }
        }
    }
}

/** The platform's page fills the screen, except when staff need to charge the device. */
@Composable
private fun RoleScreen(model: CompanionViewModel, host: RoleHost) {
    val battery by model.battery.collectAsStateWithLifecycle()
    Column(Modifier.fillMaxSize()) {
        battery?.takeIf { it.low }?.let {
            Text("Battery ${it.percent}%. Staff: please connect the charger.", Modifier.fillMaxWidth().background(Palette.amber).padding(8.dp),
                color = Palette.night, textAlign = TextAlign.Center)
        }
        Box(Modifier.weight(1f)) { RolePage(host) }
    }
}

/** Shows exactly what will be saved or done before the user agrees. */
@Composable
private fun ProposalCard(proposal: Proposal, onDecide: (Boolean) -> Unit) {
    val (title, lines) = when (proposal) {
        is Proposal.Memory -> "Remember" to listOf(proposal.text)
        is Proposal.Reminder -> "Reminder" to listOf(proposal.text,
            OffsetDateTime.parse(proposal.at).atZoneSameInstant(ZoneId.systemDefault()).format(dayTime) + if (proposal.daily) ", every day" else "")
        is Proposal.Action -> proposal.title to proposal.fields.map { "${it.key}: ${it.value}" }
    }
    Column(Modifier.fillMaxWidth().background(Palette.panel, RoundedCornerShape(16.dp)).padding(16.dp), Arrangement.spacedBy(4.dp)) {
        Text(title, color = Palette.amber)
        lines.forEach { Text(it, fontSize = 18.sp) }
        Row(Modifier.padding(top = 8.dp), Arrangement.spacedBy(12.dp)) {
            Button({ onDecide(true) }) { Text("Yes") }
            OutlinedButton({ onDecide(false) }) { Text("No") }
        }
    }
}

@Composable
private fun LockPage(model: CompanionViewModel, onOpen: () -> Unit, onBack: () -> Unit) {
    var pin by remember { mutableStateOf("") }
    var message by remember { mutableStateOf("") }
    val check = {
        model.unlock(pin) { result ->
            pin = ""
            when (result) {
                PinLock.Result.OK -> onOpen()
                PinLock.Result.WRONG -> message = "That PIN is not right."
                PinLock.Result.LOCKED -> message = "Too many tries. Please wait one minute."
            }
        }
    }
    BackHandler(onBack = onBack)
    Column(Modifier.fillMaxSize().imePadding().padding(24.dp), Arrangement.spacedBy(16.dp, Alignment.CenterVertically), Alignment.CenterHorizontally) {
        Text("Enter your PIN", fontSize = 28.sp)
        PinField(pin, "PIN", check) { pin = it }
        if (message.isNotEmpty()) Text(message, color = Palette.amber)
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            OutlinedButton(onBack) { Text("Back") }
            Button(check, enabled = pin.length >= 4) { Text("Open") }
        }
    }
}

@Composable
private fun SettingsPage(model: CompanionViewModel, profile: Profile, onBack: () -> Unit) {
    val memories by model.memories.collectAsStateWithLifecycle()
    val reminders by model.reminders.collectAsStateWithLifecycle()
    val notice by model.notice.collectAsStateWithLifecycle()
    val demo by model.demo.collectAsStateWithLifecycle()
    var url by rememberSaveable { mutableStateOf("https://") }
    var code by remember { mutableStateOf("") }
    LaunchedEffect(Unit) { model.loadPrivate() }
    BackHandler(onBack = onBack)

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).imePadding().padding(24.dp), Arrangement.spacedBy(12.dp)) {
        TextButton(onBack) { Text("Back to Aadhi") }
        notice?.let { Text(it, color = Palette.amber) }

        Heading("What I remember")
        if (memories.isEmpty()) Text("Nothing saved.", color = Palette.quiet)
        memories.forEach { item -> Item(item.text, "Forget") { model.forget(item.id) } }

        Heading("Reminders")
        if (reminders.isEmpty()) Text("No reminders.", color = Palette.quiet)
        reminders.forEach { item ->
            val at = Instant.ofEpochSecond(item.dueEpochSeconds).atZone(ZoneId.systemDefault()).format(dayTime)
            Item("${item.text}\n$at${if (item.daily) ", every day" else ""}", "Delete") { model.removeReminder(item.id) }
        }

        Heading("Speaking first")
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Greet me once a day", Modifier.weight(1f))
            Switch(profile.greetingEnabled, { model.save(profile.copy(greetingEnabled = it)) })
        }
        TimeRow("Greeting time", profile.greetingTime) { model.save(profile.copy(greetingTime = it)) }
        TimeRow("Quiet from", profile.quietStart) { model.save(profile.copy(quietStart = it)) }
        TimeRow("Quiet until", profile.quietEnd) { model.save(profile.copy(quietEnd = it)) }
        Text("Your own reminders still sound during quiet hours.", color = Palette.quiet)

        Heading("Hey Aadhi")
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Wake me by saying \"Hey Aadhi\"", Modifier.weight(1f))
            Switch(profile.wakeWord, { model.save(profile.copy(wakeWord = it)) })
        }
        Text("I listen for these words on this device only. Nothing is sent until I hear them.", color = Palette.quiet)

        Heading("Aadhi platform")
        if (demo) {
            Text("Not linked. Aadhi is using simple built-in replies.", color = Palette.quiet)
            OutlinedTextField(url, { url = it }, Modifier.widthIn(max = 560.dp).fillMaxWidth(), label = { Text("Platform address") }, singleLine = true,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri))
            OutlinedTextField(code, { code = it }, Modifier.widthIn(max = 560.dp).fillMaxWidth(), label = { Text("One-time link code") }, singleLine = true)
            Button({ model.link(url, code) }, enabled = code.isNotBlank()) { Text("Link this device") }
        } else {
            Text("This device is linked.", color = Palette.quiet)
            OutlinedButton(model::unlink) { Text("Unlink") }
        }
    }
}

@Composable private fun Heading(text: String) = Text(text, Modifier.padding(top = 16.dp), color = Palette.amber, fontSize = 22.sp)

@Composable
private fun Item(text: String, action: String, onAction: () -> Unit) {
    Row(Modifier.fillMaxWidth().background(Palette.panel, RoundedCornerShape(12.dp)).padding(start = 16.dp, end = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(text, Modifier.weight(1f).padding(vertical = 12.dp))
        TextButton(onAction) { Text(action) }
    }
}

/** Moves in half-hour steps, which is easier than a clock dial on a speaker. */
@Composable
private fun TimeRow(label: String, value: String, onChange: (String) -> Unit) {
    val time = LocalTime.parse(value)
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(label, Modifier.weight(1f))
        TextButton({ onChange(time.minusMinutes(30).toString()) }) { Text("Earlier") }
        Text(time.format(DateTimeFormatter.ofPattern("h:mm a")))
        TextButton({ onChange(time.plusMinutes(30).toString()) }) { Text("Later") }
    }
}
