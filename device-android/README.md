# Aadhi device app

Android app for the Aadhi companion device. `core` holds the rules and the platform client and has no Android code. `app` holds the screens, voice, reminders and kiosk mode.

## Build

```
./gradlew -PcoreOnly :core:test   # rules only, no Android SDK needed
./gradlew :app:assembleDebug      # needs the Android SDK, platform 35. Add -Pemulator for an emulator
```

## Try it

Install the APK on any device with Android 10 or newer. Without a platform link it uses simple built-in replies and says so. Try "Remind me to drink water at 8 PM" or "Remember that I like filter coffee".


## Talking and connecting

Aadhi listens again after each spoken answer, until nobody speaks or someone says "stop" or "thank you". A spoken yes or no settles a reminder or a memory. An action for other people always needs a tap. Typed questions never open the microphone. Settings can turn off listening again.

To connect, the device shows six digits for a signed-in person to type on the platform. Build with `-Paadhi.platform=https://your-address` to fill in the address. A long setup code works too, and so does a link `aadhi://link?url=...&code=...`, which asks for the PIN first.

## Languages

The app has its own words in English, Hindi, Tamil, Telugu and Kannada. Choose one at setup or in Settings. A linked device follows the language set on the platform and offers the languages the platform lists. A language the app has no words for uses English on the app's own screens.

To add a language, copy a `Words` file in `core/src/main/kotlin/io/aadhi/core`, translate it, and add it to `Words.all`. The build fails if any text is missing. Add its script to `WordsTest`.

## Make a dedicated device

This locks the device to Aadhi. Use a test device that has been factory reset and has no accounts, then run:

```
adb install app-debug.apk
adb shell dpm set-device-owner io.aadhi.device/.DeviceOwnerReceiver
```

Undoing it needs a factory reset.

## Roles

When the device is linked and the platform gives it a role, such as hospital reception, the app opens the platform's device page full screen. The page can use only the linked address. It reaches the app through `window.AadhiDevice` for speech, listening and leaving. Leaving needs the staff PIN.

## Voice

Say "Hey Aadhi" or tap the face. The name is recognised on the device, and no sound is sent before that. It can be turned off in Settings, and the microphone button stops it too.

When the platform has natural voice connected, the app opens `/v1/voice`: Aadhi answers while listening, stops when interrupted, and waits 8 seconds for a follow-up question. Otherwise the device's own speech service is used.

## Battery and updates

The battery level is on the home screen, sent to the platform every minute, and announced once when it falls to 20%. On battery, the screen dims after two minutes without use.

A dedicated device looks for a new version on the platform every hour. It installs only after 16 minutes without use, and only while charging or above 50%. The file must match the published size and SHA-256 and be signed with the same key.

Every version must be signed with one key, or devices cannot be updated. Make it once, keep two offline copies, and never put it in this repository or on the server:

```
keytool -genkeypair -keystore aadhi.jks -alias aadhi -keyalg RSA -keysize 4096 -validity 10000
AADHI_KEY_FILE=/path/aadhi.jks AADHI_KEY_ALIAS=aadhi AADHI_KEY_PASSWORD=... ./gradlew :app:assembleRelease
```

A test build from `assembleDebug` uses a different key, so a device that has one must be reset before it can take release versions. Raise `versionCode` in `app/build.gradle.kts` for every release.

## Limits of this version

- Tested with automatic tests and a virtual device, not yet on the real hardware. The role page, microphone and sound have not been tried on a real device.
- The Hindi, Tamil, Telugu and Kannada words are Claude's own translation. A native speaker must check each language before real users see it.
- Without a platform link, reminders and memories are understood only in English. Time, date, greetings and help work in all five languages.
- A device needs a voice for its language. If Android has none installed and the platform's voice is not connected, the text is only shown.
- "Hey Aadhi" was trained on computer-made English, Hindi and Malayalam voices. On such voices it had not learned from, it heard 90 to 95 in 100 in quiet and 65 to 90 in 100 in noise. It needs recordings of real people from the real microphone.
- No camera or shared-device mode yet.
- The mouth moves while speaking but is not matched to exact sounds.
- The microphone button on screen is a software control, not a hardware mute.
- The platform token is kept in the app's private storage and is not separately encrypted.

## Third-party parts

- `speech_features.onnx` is Google's speech embedding model (Apache 2.0). It and `spectrogram.onnx` were converted by the openWakeWord project (code Apache 2.0). openWakeWord's own wake word models are not used, because their licence forbids commercial use.
- `hey_aadhi.onnx` was trained for this project with synthetic speech from Piper voices and with [Speech Commands](https://arxiv.org/abs/1804.03209) recordings (CC BY 4.0).
- ONNX Runtime (MIT) and OkHttp (Apache 2.0) are used as libraries.
