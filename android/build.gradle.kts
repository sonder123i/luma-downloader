import java.security.KeyStore
import java.security.MessageDigest
import java.security.cert.X509Certificate
import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    alias(libs.plugins.application)
    alias(libs.plugins.compose)
}

val linkAppId = providers.gradleProperty("linkAppId").orElse("app.link.mobile")

// Local release credentials only. Never accept them via -P or project files.
val releaseStore = System.getenv("LUMA_ANDROID_KEYSTORE")
val releaseAlias = System.getenv("LUMA_ANDROID_ALIAS")
val storeSecret = System.getenv("LUMA_ANDROID_STORE_PASSWORD")
val keySecret = System.getenv("LUMA_ANDROID_KEY_PASSWORD")
val pin = System.getenv("LUMA_ANDROID_CERT_SHA256")?.uppercase()
val releaseReady = listOf(releaseStore, releaseAlias, storeSecret, keySecret, pin).all { !it.isNullOrBlank() }

val verifyReleaseIdentity = tasks.register("verifyReleaseIdentity") {
    val projectRoot = rootDir.parentFile.canonicalFile
    val packageName = linkAppId.get()
    doLast {
        check(packageName == "app.link.mobile") { "Release application ID override forbidden" }
        check(releaseReady) { "Release signing not configured. See android/RELEASE.md" }
        check(pin!!.matches(Regex("[0-9A-F]{64}"))) { "Invalid release certificate SHA-256" }
        val store = File(releaseStore!!)
        check(store.isAbsolute && store.isFile &&
            !store.canonicalFile.toPath().startsWith(projectRoot.toPath())) {
            "Release keystore must be an existing absolute path outside the workspace"
        }
        val cert = try {
            val keys = KeyStore.getInstance(store, storeSecret!!.toCharArray())
            check(keys.isKeyEntry(releaseAlias))
            keys.getCertificate(releaseAlias) as X509Certificate
        } catch (_: Exception) {
            throw GradleException("Unable to load release signing identity")
        }
        val actual = MessageDigest.getInstance("SHA-256").digest(cert.encoded)
            .joinToString("") { "%02X".format(it) }
        check(actual == pin) { "Release certificate SHA-256 mismatch" }
        check(!releaseAlias.equals("androiddebugkey", true) &&
            !cert.subjectX500Principal.name.contains("CN=Android Debug", true) &&
            actual != "A9C2BF81F7472858A066AEFF1C727D7F2751FA24E4BBB28DA14082C616950F6C") {
            "Development signing identity forbidden for release"
        }
    }
}

android {
    namespace = "app.link.mobile"
    compileSdk = 37

    defaultConfig {
        applicationId = linkAppId.get()
        minSdk = 29
        targetSdk = 35
        versionCode = 11
        versionName = "0.11.0-a11"
    }

    sourceSets["main"].apply {
        manifest.srcFile("AndroidManifest.xml")
        res.directories.clear()
        res.directories.add("res")
        java.directories.clear()
        java.directories.add("src")
        kotlin.directories.clear()
        kotlin.directories.add("compose")
    }

    val devKey = file("../.tmp/a01/debug.keystore")
    signingConfigs {
        if (releaseReady) {
            create("production") {
                storeFile = File(releaseStore!!)
                keyAlias = releaseAlias
                storePassword = storeSecret
                keyPassword = keySecret
            }
        }
        if (devKey.isFile) {
            create("dev") {
                storeFile = devKey
                storePassword = "android"
                keyAlias = "androiddebugkey"
                keyPassword = "android"
            }
        }
    }
    // Only the built-in debug configuration provisions a fresh SDK debug key.
    val development = signingConfigs.getByName(if (devKey.isFile) "dev" else "debug")

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
            signingConfig = signingConfigs.findByName("production")
        }
        create("dev") {
            initWith(getByName("release"))
            matchingFallbacks += "release"
            signingConfig = development
        }
        debug {
            signingConfig = development
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }
    buildFeatures {
        compose = true
    }
    lint {
        abortOnError = true
        warningsAsErrors = true
        baseline = file("lint-baseline.xml")
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(JvmTarget.JVM_11)
    }
}

dependencies {
    implementation(libs.coreKtx)
    implementation(libs.activityCompose)
    implementation(libs.lifecycleRuntime)
    implementation(libs.lifecycleViewModel)
    implementation(libs.composeUi)
    implementation(libs.graphics)
    implementation(libs.preview)
    implementation(libs.foundation)
    implementation(libs.animation)
    implementation(libs.materialThree)
    implementation(libs.windowSize)
    implementation(libs.icons)
    debugImplementation(libs.tooling)
}

// Fail before packaging even when Gradle is invoked without build.py.
tasks.matching {
    it.name in setOf("preReleaseBuild", "validateSigningRelease", "assembleRelease",
        "packageRelease", "packageReleaseBundle", "signReleaseBundle", "bundleRelease")
}.configureEach { dependsOn(verifyReleaseIdentity) }

tasks.register("runtimeInventory") {
    val components = configurations.named("releaseRuntimeClasspath")
    val output = layout.buildDirectory.file("reports/android-runtime.txt")
    doLast {
        val ids = components.get().incoming.resolutionResult.allComponents
            .mapNotNull { it.id as? org.gradle.api.artifacts.component.ModuleComponentIdentifier }
            .map { it.displayName }.distinct().sorted()
        check(ids.isNotEmpty())
        output.get().asFile.apply {
            parentFile.mkdirs()
            writeText(ids.joinToString("\n", postfix = "\n"))
        }
    }
}

val checks = listOf("test_run_jvm", "run_jvm", "check_share_routing_contract",
    "check_comic_plan_contract", "check_comic_local", "check_comic_online", "check_general_download",
    "check_publication", "check_recovery", "check_bili_selection", "check_batch_and_mux", "check_smart_library",
    "test_build_policy")
val jvmSteps = checks.map { script ->
    tasks.register<Exec>("offline_" + script) {
        workingDir(rootDir.parentFile)
        val python = providers.environmentVariable("LUMA_PYTHON").getOrElse("python")
        commandLine(python, "-B", "android/tests/$script.py")
        if (script == "run_jvm") args("--suite", "all")
    }
}
jvmSteps.zipWithNext().forEach { (a,b) -> b.configure { mustRunAfter(a) } }
tasks.register("offlineJvm") {
    group = "verification"
    dependsOn(jvmSteps)
}
