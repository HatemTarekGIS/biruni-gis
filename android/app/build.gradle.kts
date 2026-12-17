import java.util.Properties

plugins {
    id("com.android.application")
}

// The release key lives outside the repository (D:\Biruni-GIS\_secrets); without it only debug builds are made.
val keyProps = Properties().apply {
    val f = rootProject.file("../_secrets/android-keystore.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}

android {
    namespace = "com.biruni_gis.field"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.biruni_gis.field"
        minSdk = 26
        targetSdk = 36
        versionCode = 8
        versionName = "0.5.0"
    }

    signingConfigs {
        if (keyProps.getProperty("storeFile") != null) {
            create("release") {
                storeFile = rootProject.file(keyProps.getProperty("storeFile"))
                storePassword = keyProps.getProperty("storePassword")
                keyAlias = keyProps.getProperty("keyAlias")
                keyPassword = keyProps.getProperty("keyPassword") ?: keyProps.getProperty("storePassword")
                storeType = "PKCS12"
                enableV3Signing = true      // APK signature scheme v3 (supports key rotation); the key itself is never read here
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            signingConfig = signingConfigs.findByName("release")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        buildConfig = true
    }

    testOptions {
        unitTests.isReturnDefaultValues = true
    }
}

// The JVM tests read the shared vectors in place (tests/vectors) from the repository folder above this project.
tasks.withType<Test>().configureEach {
    systemProperty("biruni.repo", rootProject.projectDir.parentFile.absolutePath)
}

// Before each release: run a dependency vulnerability check (OSV scanner or `gradle dependencyUpdates`) over the
// androidx.webkit / androidx.browser / core-ktx versions below, and re-read their release notes.
dependencies {
    implementation("androidx.core:core-ktx:1.17.0")
    implementation("androidx.webkit:webkit:1.18.0")
    implementation("androidx.browser:browser:1.10.0")   // Auth Tab / Custom Tabs for Google Drive sign-in
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20250517")
}
