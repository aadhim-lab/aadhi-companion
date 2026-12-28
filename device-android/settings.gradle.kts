pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositories {
        google()
        mavenCentral()
    }
}
rootProject.name = "aadhi-device"
include(":core")
// The core module builds without the Android SDK: ./gradlew -PcoreOnly :core:test
if (!providers.gradleProperty("coreOnly").isPresent) include(":app")
