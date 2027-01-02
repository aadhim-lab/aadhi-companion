plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
}

android {
    namespace = "io.aadhi.device"
    compileSdk = 35
    defaultConfig {
        applicationId = "io.aadhi.device"
        minSdk = 29
        targetSdk = 35
        versionCode = 4
        versionName = "0.4.0"
        // The address shown first when connecting, for example -Paadhi.platform=https://aadhi.example.com
        buildConfigField("String", "PLATFORM", "\"${project.findProperty("aadhi.platform") ?: ""}\"")
        // The wake word library is large, so only real devices are covered. For an emulator add -Pemulator.
        ndk { abiFilters += if (project.hasProperty("emulator")) listOf("x86_64") else listOf("arm64-v8a", "armeabi-v7a") }
    }
    // The key stays outside this repository. Without these settings a release build is left unsigned.
    val keyFile = System.getenv("AADHI_KEY_FILE")
    if (keyFile != null) signingConfigs.create("release") {
        storeFile = file(keyFile)
        storePassword = System.getenv("AADHI_KEY_PASSWORD")
        keyAlias = System.getenv("AADHI_KEY_ALIAS")
        keyPassword = System.getenv("AADHI_KEY_PASSWORD")
    }
    buildTypes { release { signingConfig = signingConfigs.findByName("release") } }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures {
        compose = true
        buildConfig = true
    }
    testOptions { unitTests { isIncludeAndroidResources = true } }
}

dependencies {
    implementation(project(":core"))
    implementation(platform(libs.compose.bom))
    implementation(libs.compose.material3)
    implementation(libs.activity.compose)
    implementation(libs.lifecycle.viewmodel)
    implementation(libs.lifecycle.compose)
    implementation(libs.coroutines.android)
    implementation(libs.onnxruntime.android)
    testImplementation(libs.robolectric)
    testImplementation(platform(libs.compose.bom))
    testImplementation(libs.compose.ui.test)
    debugImplementation(libs.compose.ui.test.manifest)
}
