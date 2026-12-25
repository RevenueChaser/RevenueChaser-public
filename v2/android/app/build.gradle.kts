plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.kotlin.serialization)
    alias(libs.plugins.roborazzi)
}

android {
    namespace = "com.revenuechaser.v2"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.revenuechaser.v2"
        minSdk = 29
        targetSdk = 36
        // An APK build passes the commit's time in minutes and "0.1.0-<sha>" (rules/android-apps.md §4).
        versionCode = (project.findProperty("rcVersionCode") as String?)?.toInt() ?: 1
        versionName = (project.findProperty("rcVersionName") as String?) ?: "0.1.0-dev"
        // The only server the app talks to: the v2 door behind `tailscale serve --https=8100` (tailnet only).
        buildConfigField("String", "DOOR_BASE", "\"https://homesrv.rhinoceros-dominant.ts.net:8100/\"")
        // The download page home-server's life-android-apk publishes (tailnet only, :8091); the in-app update reads it.
        buildConfigField("String", "UPDATE_BASE", "\"https://homesrv.rhinoceros-dominant.ts.net:8091/\"")
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
    testOptions {
        unitTests.isReturnDefaultValues = true
        // Robolectric needs the resources for the screenshot tests (ScreenShotsTest).
        unitTests.isIncludeAndroidResources = true
    }
}

kotlin { compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17) } }

// The committed baselines (#2246 xs3-32-I1, avo 20 Dec 2026 22:07): CI verifies ScreenShotsTest against these PNGs; a
// pull request labelled `screenshots-changed` records them again instead (.github/workflows/tests.yml, job android).
roborazzi { outputDir.set(file("src/test/screenshots")) }

dependencies {
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(platform(libs.compose.bom))
    implementation(libs.compose.ui)
    implementation(libs.compose.material3)
    implementation(libs.androidx.work.runtime.ktx)
    implementation(libs.okhttp)
    implementation(libs.kotlinx.serialization.json)
    implementation(libs.kotlinx.coroutines.android)
    // The chart benchmark screen (#1768) lives in the debug source set only; no board draws a chart yet.
    debugImplementation(libs.vico.compose.m3)

    testImplementation(libs.junit)
    testImplementation(libs.okhttp.mockwebserver)
    testImplementation(libs.kotlinx.coroutines.test)
    testImplementation(platform(libs.compose.bom))
    testImplementation(libs.compose.ui.test.junit4)
    debugImplementation(libs.compose.ui.test.manifest)
    testImplementation(libs.robolectric)
    testImplementation(libs.roborazzi)
    testImplementation(libs.roborazzi.compose)
}
