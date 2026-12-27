plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "br.savebridge.companion"
    compileSdk = 34

    defaultConfig {
        applicationId = "br.savebridge.companion"
        minSdk = 26
        targetSdk = 34
        versionCode = 13
        versionName = "1.10.0"
    }
    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    // Sem dependências externas: só Android SDK + Kotlin stdlib.
}
