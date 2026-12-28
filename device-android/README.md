# Aadhi device app

Android app for the Aadhi companion device. `core` holds the rules and the platform client and has no Android code. `app` holds the screens, voice, reminders and kiosk mode.

## Build

```
./gradlew -PcoreOnly :core:test   # rules only, no Android SDK needed
./gradlew :app:assembleDebug      # needs the Android SDK, platform 35
```

## Try it

Install the APK on any device with Android 10 or newer. Without a platform link it uses simple built-in English replies and says so. Try "Remind me to drink water at 8 PM" or "Remember that I like filter coffee".

## Make a dedicated device

This locks the device to Aadhi. Use a test device that has been factory reset and has no accounts, then run:

```
adb install app-debug.apk
adb shell dpm set-device-owner io.aadhi.device/.DeviceOwnerReceiver
```

Undoing it needs a factory reset.

## Roles

When the device is linked and the platform gives it a role, such as hospital reception, the app opens the platform's device page full screen. The page can use only the linked address. It reaches the app through `window.AadhiDevice` for speech, listening and leaving. Leaving needs the staff PIN.

## Limits of this version

- Speech uses the device's own services. A panel without them can only be used by touch and typing for now.
- No wake word, live platform voice (`/v1/voice`), camera or shared-device mode yet.
- The mouth moves while speaking but is not matched to exact sounds.
- The microphone button on screen is a software control, not a hardware mute.
- The platform token is kept in the app's private storage and is not separately encrypted.
