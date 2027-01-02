package io.aadhi.device

import android.net.Uri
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
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import io.aadhi.core.ConversationState
import io.aadhi.core.Phase
import io.aadhi.core.PinLock
import io.aadhi.core.Profile
import io.aadhi.core.Proposal
import io.aadhi.core.Words
import kotlinx.coroutines.delay
import java.time.Instant
import java.time.LocalDateTime
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.ZoneId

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
/** The language of everything on screen. */
val LocalWords = compositionLocalOf { Words.of("en-IN") }

private enum class Page { HEAR, CONNECT, TALK, LOCK, SETTINGS }

@Composable
fun AadhiScreens(model: CompanionViewModel, onTalk: () -> Unit, onAllowReminders: () -> Unit, askForMic: () -> Boolean,
    askAtSetup: (() -> Unit) -> Unit) {
    MaterialTheme(colorScheme = colors) {
        Surface(Modifier.fillMaxSize()) {
            Box(Modifier.safeDrawingPadding().fillMaxSize()) {
                val profile by model.profile.collectAsStateWithLifecycle()
                var page by rememberSaveable { mutableStateOf(if (profile == null) Page.HEAR else Page.TALK) }
                val link by model.linkRequest.collectAsStateWithLifecycle()
                val role by model.role.collectAsStateWithLifecycle()
                val current = profile
                val host = remember(role?.id) { if (role == null) null else model.roleHost(askForMic) { page = Page.LOCK } }
                if (current == null) SetupPage(model::finishSetup)
                else CompositionLocalProvider(LocalWords provides Words.of(current.language)) { if (link != null) LinkPage(model, link!!) else when (page) {
                    Page.HEAR -> HearPage(onAllow = { askAtSetup { page = Page.CONNECT } }) { page = Page.CONNECT }
                    Page.CONNECT -> ConnectPage(model) { page = Page.TALK }
                    Page.TALK -> if (host != null) RoleScreen(model, host) else TalkPage(model, current, onTalk, onAllowReminders) { model.cancel(); page = Page.LOCK }
                    Page.LOCK -> LockPage(model, { page = Page.SETTINGS }) { page = Page.TALK }
                    Page.SETTINGS -> SettingsPage(model, current) { page = Page.TALK }
                } }
            }
        }
    }
}

@Composable
private fun SetupPage(onDone: (String, String, String) -> Unit) {
    var language by rememberSaveable { mutableStateOf("en-IN") }
    val words = Words.of(language)
    var name by rememberSaveable { mutableStateOf("") }
    var pin by remember { mutableStateOf("") }
    var askPin by rememberSaveable { mutableStateOf(false) }
    var saving by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).imePadding().padding(24.dp),
        Arrangement.spacedBy(16.dp, Alignment.CenterVertically), Alignment.CenterHorizontally) {
        AadhiFace(Phase.IDLE, Modifier.size(180.dp))
        if (askPin) {
            PinField(pin, words.choosePin, {}) { pin = it }
            Text(words.pinProtects, color = Palette.quiet, textAlign = TextAlign.Center)
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                OutlinedButton({ askPin = false }) { Text(words.back) }
                Button({ saving = true; onDone(name, pin, language) }, enabled = pin.length >= 4 && !saving) { Text(words.next) }
            }
            return@Column
        }
        LanguageChoice(Words.all.associate { it.tag to it.name }, language) { language = it }
        Text(words.hello, fontSize = 32.sp)
        Text(words.askName, color = Palette.quiet)
        OutlinedTextField(name, { name = it.take(40) }, Modifier.widthIn(max = 420.dp).fillMaxWidth(), label = { Text(words.yourName) }, singleLine = true)
        Button({ askPin = true }, enabled = name.isNotBlank()) { Text(words.start) }
    }
}

/** One question on a screen, with Aadhi's face above it. */
@Composable
private fun Step(title: String, content: @Composable ColumnScope.() -> Unit) {
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).imePadding().padding(24.dp),
        Arrangement.spacedBy(16.dp, Alignment.CenterVertically), Alignment.CenterHorizontally) {
        AadhiFace(Phase.IDLE, Modifier.size(140.dp))
        Text(title, fontSize = 28.sp, lineHeight = 36.sp, textAlign = TextAlign.Center)
        content()
    }
}

@Composable
private fun HearPage(onAllow: () -> Unit, onSkip: () -> Unit) {
    val words = LocalWords.current
    Step(words.mayIListen) {
        Text(words.whyIListen, Modifier.widthIn(max = 560.dp), color = Palette.quiet, textAlign = TextAlign.Center)
        Button(onAllow) { Text(words.allow) }
        TextButton(onSkip) { Text(words.notNow) }
    }
}

@Composable
private fun ConnectPage(model: CompanionViewModel, onDone: () -> Unit) {
    val words = LocalWords.current
    val demo by model.demo.collectAsStateWithLifecycle()
    LaunchedEffect(demo) { if (!demo) onDone() }
    Step(words.connect) {
        ConnectByCode(model)
        TextButton(onDone) { Text(words.notNow) }
    }
}

/** Shows six digits to type on the platform's site. The long code is the other way, for a site that can't do this yet. */
@Composable
private fun ConnectByCode(model: CompanionViewModel) {
    val words = LocalWords.current
    val state by model.connecting.collectAsStateWithLifecycle()
    val notice by model.notice.collectAsStateWithLifecycle()
    val demo by model.demo.collectAsStateWithLifecycle()
    var url by rememberSaveable { mutableStateOf(BuildConfig.PLATFORM.ifEmpty { "https://" }) }
    var longCode by rememberSaveable { mutableStateOf(false) }
    var code by remember { mutableStateOf("") }
    LaunchedEffect(Unit) { if (BuildConfig.PLATFORM.isNotEmpty() && demo) model.startConnecting(url) }
    DisposableEffect(Unit) { onDispose(model::stopConnecting) }
    Column(Modifier.widthIn(max = 560.dp), Arrangement.spacedBy(12.dp), Alignment.CenterHorizontally) {
        when (val now = state) {
            is Connecting.Code -> {
                Text(words.connectSteps(now.site), fontSize = 18.sp, textAlign = TextAlign.Center)
                Text(now.code.chunked(3).joinToString(" "), color = Palette.amber, fontSize = 56.sp)
                Text(words.waitingForCode, color = Palette.quiet, textAlign = TextAlign.Center)
            }
            Connecting.Starting, Connecting.Done -> CircularProgressIndicator()
            else -> {
                (now as? Connecting.Failed)?.let { Text(it.message, color = Palette.amber, textAlign = TextAlign.Center) }
                OutlinedTextField(url, { url = it }, Modifier.fillMaxWidth(), label = { Text(words.platformAddress) }, singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri))
                if (!longCode) Button({ model.startConnecting(url) }) { Text(words.getCode) }
            }
        }
        if (longCode) {
            OutlinedTextField(code, { code = it }, Modifier.fillMaxWidth(), label = { Text(words.linkCode) }, singleLine = true)
            Button({ model.link(url, code) }, enabled = code.isNotBlank()) { Text(words.link) }
            notice?.let { Text(it, color = Palette.amber, textAlign = TextAlign.Center) }
        } else TextButton({ longCode = true; model.stopConnecting() }) { Text(words.haveLongCode) }
    }
}

/** A link can come from anywhere, so the owner sees the address and enters the PIN first. */
@Composable
private fun LinkPage(model: CompanionViewModel, request: LinkRequest) {
    val words = LocalWords.current
    LockPage(model, { model.linkRequest.value = null; model.link(request.url, request.code) }, words.connectTo(Uri.parse(request.url).host ?: request.url)) {
        model.linkRequest.value = null
    }
}

@Composable
private fun PinField(value: String, label: String, onGo: () -> Unit, onChange: (String) -> Unit) {
    OutlinedTextField(value, { typed -> onChange(typed.filter { it in '0'..'9' }.take(8)) }, Modifier.widthIn(max = 420.dp).fillMaxWidth(),
        label = { Text(label) }, singleLine = true, visualTransformation = PasswordVisualTransformation(),
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword, imeAction = ImeAction.Done),
        keyboardActions = KeyboardActions(onDone = { onGo() }))
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun TalkPage(model: CompanionViewModel, profile: Profile, onTalk: () -> Unit, onAllowReminders: () -> Unit, onSettings: () -> Unit) {
    val words = LocalWords.current
    val state by model.conversation.collectAsStateWithLifecycle()
    val demo by model.demo.collectAsStateWithLifecycle()
    val micOff by model.micOff.collectAsStateWithLifecycle()
    val battery by model.battery.collectAsStateWithLifecycle()
    val listening by model.listeningForName.collectAsStateWithLifecycle()
    val suggestions by model.suggestions.collectAsStateWithLifecycle()
    val level by model.level.collectAsStateWithLifecycle()
    val resting = state.phase == Phase.IDLE && state.reply.isEmpty()
    var typed by rememberSaveable { mutableStateOf("") }
    val send = { if (typed.isNotBlank()) { model.send(typed); typed = "" } }

    Column(Modifier.fillMaxSize().imePadding().padding(horizontal = 24.dp, vertical = 12.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Now(Modifier.weight(1f))
            battery?.let { Text(if (it.charging) words.charging(it.percent) else words.battery(it.percent),
                Modifier.padding(end = 12.dp), color = if (it.low) Palette.amber else Palette.quiet, fontSize = 14.sp) }
            TextButton(model::toggleMic) { Text(if (micOff) words.micIsOff else words.turnMicOff) }
            TextButton(onSettings) { Text(words.settings) }
        }
        if (demo) Text(words.notLinked, Modifier.fillMaxWidth(), color = Palette.quiet, fontSize = 14.sp)
        AadhiFace(state.phase, Modifier.weight(1f).fillMaxWidth().clickable(remember { MutableInteractionSource() }, null,
            onClickLabel = words.talkToAadhi, role = Role.Button, onClick = onTalk).semantics { contentDescription = words.talkToAadhi }, if (state.phase == Phase.LISTENING) level else 0f)
        Status(state)
        Column(Modifier.widthIn(max = 720.dp).fillMaxWidth().heightIn(min = 120.dp, max = 340.dp).verticalScroll(rememberScrollState()),
            Arrangement.spacedBy(8.dp), Alignment.CenterHorizontally) {
            if (state.heard.isNotBlank() && state.phase != Phase.LISTENING) Text("${words.you}: ${state.heard}", color = Palette.quiet, textAlign = TextAlign.Center)
            Text(when (state.phase) {
                Phase.IDLE -> state.reply.ifEmpty { if (listening) words.nameOrTap(profile.name) else words.tapFace(profile.name) }
                Phase.LISTENING -> state.heard.ifBlank { state.reply }
                Phase.THINKING -> ""
                else -> state.reply
            }, fontSize = 24.sp, lineHeight = 32.sp, textAlign = TextAlign.Center)
            if (state.sources.isNotEmpty()) Text(words.source + ": " + state.sources.joinToString { it.title }, color = Palette.quiet, fontSize = 14.sp)
            if (resting && suggestions.isNotEmpty()) {
                Text(words.tryAsking, Modifier.padding(top = 8.dp), color = Palette.quiet, fontSize = 14.sp)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterHorizontally)) {
                    suggestions.forEach { SuggestionChip({ model.send(it) }, { Text(it, Modifier.padding(vertical = 8.dp), fontSize = 16.sp) }) }
                }
            }
            state.proposal?.let { ProposalCard(it) { yes -> if (yes && it is Proposal.Reminder) onAllowReminders(); model.decide(yes) } }
        }
        Spacer(Modifier.height(12.dp))
        Row(Modifier.widthIn(max = 720.dp), verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(typed, { typed = it.take(500) }, Modifier.weight(1f), placeholder = { Text(words.typeHere) }, singleLine = true,
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send), keyboardActions = KeyboardActions(onSend = { send() }))
            Spacer(Modifier.width(12.dp))
            Button(send, enabled = typed.isNotBlank()) { Text(words.send) }
        }
    }
}

@Composable
private fun Now(modifier: Modifier) {
    val words = LocalWords.current
    val now by produceState(LocalDateTime.now()) { while (true) { delay(5_000); value = LocalDateTime.now() } }
    Column(modifier) {
        Text(words.time(now.toLocalTime()), fontSize = 18.sp)
        Text(words.date(now.toLocalDate()), color = Palette.quiet, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}

/** Says in words and colour what Aadhi is doing. It keeps its height, so the screen does not jump. */
@Composable
private fun Status(state: ConversationState) {
    val words = LocalWords.current
    val (text, color) = when (state.phase) {
        Phase.IDLE -> "" to Color.Transparent
        Phase.LISTENING -> words.listening to Palette.listen
        Phase.THINKING -> words.oneMoment to Palette.think
        Phase.SPEAKING -> words.speaking to Palette.amber
        Phase.CONFIRMING -> (if (state.byVoice && state.proposal !is Proposal.Action) words.sayYesOrNo else words.tapYesOrNo) to Palette.listen
    }
    Text(text, Modifier.padding(vertical = 8.dp).background(if (text.isEmpty()) color else color.copy(alpha = 0.16f), RoundedCornerShape(50))
        .padding(horizontal = 16.dp, vertical = 6.dp).semantics { liveRegion = LiveRegionMode.Polite }, color = color, textAlign = TextAlign.Center)
}

/** The platform's page fills the screen, except when staff need to charge the device. */
@Composable
private fun RoleScreen(model: CompanionViewModel, host: RoleHost) {
    val words = LocalWords.current
    val battery by model.battery.collectAsStateWithLifecycle()
    Column(Modifier.fillMaxSize()) {
        battery?.takeIf { it.low }?.let {
            Text(words.chargeForStaff(it.percent), Modifier.fillMaxWidth().background(Palette.amber).padding(8.dp),
                color = Palette.night, textAlign = TextAlign.Center)
        }
        Box(Modifier.weight(1f)) { RolePage(host) }
    }
}

/** Shows exactly what will be saved or done before the user agrees. */
@Composable
private fun ProposalCard(proposal: Proposal, onDecide: (Boolean) -> Unit) {
    val words = LocalWords.current
    val (title, lines) = when (proposal) {
        is Proposal.Memory -> words.remember to listOf(proposal.text)
        is Proposal.Reminder -> words.reminder to listOf(proposal.text,
            words.dayAndTime(OffsetDateTime.parse(proposal.at).atZoneSameInstant(ZoneId.systemDefault())) + if (proposal.daily) ", " + words.everyDay else "")
        is Proposal.Action -> proposal.title to proposal.fields.map { "${it.key}: ${it.value}" }
    }
    Column(Modifier.fillMaxWidth().background(Palette.panel, RoundedCornerShape(16.dp)).padding(16.dp), Arrangement.spacedBy(4.dp)) {
        Text(title, color = Palette.amber)
        lines.forEach { Text(it, fontSize = 18.sp) }
        Row(Modifier.padding(top = 8.dp), Arrangement.spacedBy(12.dp)) {
            Button({ onDecide(true) }) { Text(words.yes) }
            OutlinedButton({ onDecide(false) }) { Text(words.no) }
        }
    }
}

@Composable
private fun LockPage(model: CompanionViewModel, onOpen: () -> Unit, title: String = LocalWords.current.enterPin, onBack: () -> Unit) {
    val words = LocalWords.current
    var pin by remember { mutableStateOf("") }
    var message by remember { mutableStateOf("") }
    val check = {
        model.unlock(pin) { result ->
            pin = ""
            when (result) {
                PinLock.Result.OK -> onOpen()
                PinLock.Result.WRONG -> message = words.wrongPin
                PinLock.Result.LOCKED -> message = words.pinLocked
            }
        }
    }
    BackHandler(onBack = onBack)
    Column(Modifier.fillMaxSize().imePadding().padding(24.dp), Arrangement.spacedBy(16.dp, Alignment.CenterVertically), Alignment.CenterHorizontally) {
        Text(title, fontSize = 28.sp, lineHeight = 36.sp, textAlign = TextAlign.Center)
        PinField(pin, "PIN", check) { pin = it }
        if (message.isNotEmpty()) Text(message, color = Palette.amber)
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            OutlinedButton(onBack) { Text(words.back) }
            Button(check, enabled = pin.length >= 4) { Text(words.open) }
        }
    }
}

@Composable
private fun SettingsPage(model: CompanionViewModel, profile: Profile, onBack: () -> Unit) {
    val words = LocalWords.current
    val languages by model.languages.collectAsStateWithLifecycle()
    val memories by model.memories.collectAsStateWithLifecycle()
    val reminders by model.reminders.collectAsStateWithLifecycle()
    val notice by model.notice.collectAsStateWithLifecycle()
    val demo by model.demo.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { model.loadPrivate() }
    BackHandler(onBack = onBack)

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).imePadding().padding(24.dp), Arrangement.spacedBy(12.dp)) {
        TextButton(onBack) { Text(words.backToAadhi) }
        notice?.let { Text(it, color = Palette.amber) }

        Heading(words.language)
        LanguageChoice(languages, profile.language, model::chooseLanguage)

        Heading(words.whatIRemember)
        if (memories.isEmpty()) Text(words.nothingSaved, color = Palette.quiet)
        memories.forEach { item -> Item(item.text, words.forget) { model.forget(item.id) } }

        Heading(words.reminders)
        if (reminders.isEmpty()) Text(words.noReminders, color = Palette.quiet)
        reminders.forEach { item ->
            val at = words.dayAndTime(Instant.ofEpochSecond(item.dueEpochSeconds).atZone(ZoneId.systemDefault()))
            Item("${item.text}\n$at${if (item.daily) ", " + words.everyDay else ""}", words.delete) { model.removeReminder(item.id) }
        }

        Heading(words.speakingFirst)
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(words.greetDaily, Modifier.weight(1f))
            Switch(profile.greetingEnabled, { model.save(profile.copy(greetingEnabled = it)) })
        }
        TimeRow(words.greetingTime, profile.greetingTime) { model.save(profile.copy(greetingTime = it)) }
        TimeRow(words.quietFrom, profile.quietStart) { model.save(profile.copy(quietStart = it)) }
        TimeRow(words.quietUntil, profile.quietEnd) { model.save(profile.copy(quietEnd = it)) }
        Text(words.quietNote, color = Palette.quiet)

        Heading("Hey Aadhi")
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(words.wakeByName, Modifier.weight(1f))
            Switch(profile.wakeWord, { model.save(profile.copy(wakeWord = it)) })
        }
        Text(words.wakeNote, color = Palette.quiet)

        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(words.keepListening, Modifier.weight(1f))
            Switch(profile.keepListening, { model.save(profile.copy(keepListening = it)) })
        }
        Text(words.keepListeningNote, color = Palette.quiet)

        Heading(words.platform)
        if (demo) {
            Text(words.builtInReplies, color = Palette.quiet)
            ConnectByCode(model)
        } else {
            Text(words.isLinked, color = Palette.quiet)
            OutlinedButton(model::unlink) { Text(words.unlink) }
        }
    }
}

/** Each language is written in its own script, so a person can find theirs whatever is on screen. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun LanguageChoice(languages: Map<String, String>, chosen: String, onChoose: (String) -> Unit) {
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        languages.forEach { (tag, name) -> FilterChip(tag == chosen, { if (tag != chosen) onChoose(tag) }, { Text(name, fontSize = 18.sp) }) }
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
    val words = LocalWords.current
    val time = LocalTime.parse(value)
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(label, Modifier.weight(1f))
        TextButton({ onChange(time.minusMinutes(30).toString()) }) { Text(words.earlier) }
        Text(words.time(time))
        TextButton({ onChange(time.plusMinutes(30).toString()) }) { Text(words.later) }
    }
}
