import java.security.KeyStore
import java.security.MessageDigest
import java.security.cert.X509Certificate
import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    alias(libs.plugins.application)
    alias(libs.plugins.compose)
}

val linkAppId = providers.gradleProperty("linkAppId").orElse("app.link.mobile")

// Extract only the pinned, prebuilt native Python runtime. Never download silently or trigger WSL/native builds.
val lite = providers.gradleProperty("lumaLite").orNull == "true"
val perAbi = providers.gradleProperty("lumaPerAbi").orNull == "true"
require(!lite || !perAbi) { "Lite has no native ABIs" }
val runtimeArchive = configurations.create("webPythonRuntime") { isTransitive = false }
val engineDir = layout.buildDirectory.dir("generated/webEngine")
val localRuntime = file("../build/android-0.1.0-beta.1/native-linux-api29/luma-ndk-r3.aar")
val runtimeManifest = file("native-runtime/manifest.json")
dependencies {
    if (!lite && !localRuntime.isFile) {
        throw GradleException(
            "Pinned Android native runtime missing at ${localRuntime.absolutePath}. " +
            "Silent download and automatic rebuild are disabled. See docs/ANDROID-NATIVE-MAINTENANCE.md."
        )
    }
    if (!lite) add(runtimeArchive.name, files(localRuntime))
}
val prepareWebEngine = tasks.register<Exec>("prepareWebEngine") {
    inputs.files(runtimeArchive, runtimeManifest, "engine/prepare.py", "engine/extract.py", "../pyproject.toml")
    listOf(
        "../.venv/Lib/site-packages/yt_dlp",
        "../.venv/Lib/site-packages/yt_dlp-2026.11.23.dist-info/licenses",
        "../.venv/Lib/site-packages/yt_dlp_ejs",
        "../.venv/Lib/site-packages/yt_dlp_ejs-0.8.0.dist-info/licenses",
    ).map { file(it) }.filter { it.isDirectory }.forEach { inputs.dir(it) }
    val python = providers.environmentVariable("LUMA_PYTHON").orElse(
        if (file("../.venv/Scripts/python.exe").isFile) file("../.venv/Scripts/python.exe").absolutePath else "python3"
    )
    inputs.property("pythonExecutable", python)
    val reportFile = layout.buildDirectory.file("reports/webEngine-manifest.json")
    outputs.dir(engineDir)
    outputs.file(reportFile)
    doFirst {
        check(runtimeManifest.isFile) {
            "Native runtime manifest missing: ${runtimeManifest.absolutePath}. See docs/ANDROID-NATIVE-MAINTENANCE.md."
        }
        commandLine(
            python.get(), "-B", "engine/prepare.py",
            runtimeArchive.singleFile, engineDir.get().asFile,
            "--manifest", runtimeManifest.absolutePath,
            "--report", reportFile.get().asFile
        )
    }
}
val stageRelease = providers.gradleProperty("stageRelease").orNull.toBoolean()
val internalBuild = providers.gradleProperty("internalCandidate").orNull.toBoolean()
require(!(stageRelease && internalBuild)) { "Conflicting release modes" }
val releaseReadyForNotices = gradle.startParameter.taskNames.any { it.contains("release", ignoreCase = true) }
val liteAssets = layout.buildDirectory.dir("generated/liteNotices")
val liteNotice = liteAssets.get().file("third_party_licenses.txt").asFile
val makeLiteNotices = tasks.register<Exec>("makeLiteNotices") {
    dependsOn("runtimeInventory")
    val py = providers.environmentVariable("LUMA_PYTHON").getOrElse("python")
    commandLine(py, "-B", "tests/generate_license_bundle.py", "--lite", "--out", liteNotice)
    if (stageRelease) args("--stage-release") else if (internalBuild || !releaseReadyForNotices) args("--internal-candidate")
    outputs.file(liteNotice)
    outputs.upToDateWhen { false }
}
tasks.named("preBuild") {
    if (lite) dependsOn(makeLiteNotices) else dependsOn(prepareWebEngine)
}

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
    val notices = if (lite) liteNotice else file("src/main/assets/third_party_licenses.txt")
    val internalCandidate = providers.gradleProperty("internalCandidate").map { it.toBoolean() }.orElse(false)
    doLast {
        val noticeText = notices.readText()
        check(!notices.readText().startsWith("INTERNAL DRAFT")) { "Resolve runtime notices before release" }
        if (!internalCandidate.get()) {
            check(!noticeText.startsWith("INTERNAL RELEASE CANDIDATE")) {
                "Public release blocked by open compliance gaps. Pass -PinternalCandidate=true only for local internal Release candidate."
            }
        }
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
            .joinToString("") { "%02X".format(it.toInt() and 0xFF) }
        val expected = "8FCEF3C80D055929E2A69CBF7A022BEA09C28A55788DC00DE83A444703768E1A"
        check(actual == pin && actual == expected) { "Release certificate SHA-256 mismatch" }
        check(!releaseAlias.equals("androiddebugkey", true) &&
            !cert.subjectX500Principal.name.contains("CN=Android Debug", true) &&
            actual != "A9C2BF81F7472858A066AEFF1C727D7F2751FA24E4BBB28DA14082C616950F6C") {
            "Development signing identity forbidden for release"
        }
    }
}

android {
    namespace = "app.link.mobile"
    compileSdk {
        version = release(37) { minorApiLevel = 2 }
    }

    defaultConfig {
        applicationId = linkAppId.get()
        minSdk = 29
        targetSdk = 35
        buildConfigField("boolean", "WEB_ENGINE", (!lite).toString())
        versionCode = 18
        versionName = "0.1.0-beta.7"
    }

    if (linkAppId.get() == "app.link.mobile.prism") {
        sourceSets["debug"].res.directories.add("prism/res")
    }
    if (linkAppId.get() == "app.link.mobile.glasmio") {
        sourceSets["debug"].res.directories.add("glasmio/res")
        sourceSets.matching { it.name == "dev" }.configureEach {
            res.directories.add("glasmio/res")
        }
    }
    sourceSets["main"].apply {
        manifest.srcFile("AndroidManifest.xml")
        res.directories.clear()
        res.directories.add("res")
        java.directories.clear()
        java.directories.add("src")
        kotlin.directories.clear()
        kotlin.directories.add("compose")
        if (lite) {
            assets.directories.clear()
            assets.directories.add(liteAssets.get().asFile.absolutePath)
        } else {
            assets.directories.add("build/generated/webEngine/assets")
            jniLibs.directories.add("build/generated/webEngine/jni")
        }
    }
    // Glasmio resolves navigation through local Material vectors. No external glyph packs.
    androidResources.ignoreAssetsPatterns.add("*.sfc")
    if (perAbi) {
        splits.abi {
            isEnable = true
            reset()
            include("arm64-v8a", "armeabi-v7a", "x86", "x86_64")
            isUniversalApk = true
        }
    }
    packaging.jniLibs {
        useLegacyPackaging = true
        keepDebugSymbols += setOf("**/libpython.so", "**/libpython.zip.so", "**/libqjs.so")
    }

    val devKey = file("../.tmp/a01/debug.keystore")
    signingConfigs {
        if (releaseReady) {
            create("production") {
                storeFile = File(releaseStore!!)
                keyAlias = releaseAlias
                storePassword = storeSecret
                keyPassword = keySecret
                enableV1Signing = true
                enableV2Signing = true
                enableV3Signing = true
            }
        }
        if (devKey.isFile) {
            create("dev") {
                storeFile = devKey
                storePassword = "android"
                keyAlias = "androiddebugkey"
                keyPassword = "android"
                enableV1Signing = true
                enableV2Signing = true
                enableV3Signing = true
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
        sourceCompatibility = JavaVersion.VERSION_21
        targetCompatibility = JavaVersion.VERSION_21
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
    lint {
        abortOnError = true
        warningsAsErrors = true
        baseline = file("lint-baseline.xml")
        // Version-nag checks query live Maven metadata (versions drift daily, e.g. 1.19.0->1.19.1),
        // which breaks deterministic offline lint. Dependency upgrades are deliberate, not lint failures.
        disable += setOf("GradleDependency", "NewerVersionAvailable")
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(JvmTarget.JVM_21)
    }
}

dependencies {
    implementation(libs.zxing)
    implementation(platform(libs.composeBom))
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
    implementation(libs.glasmioScaffold)
    implementation(libs.glasmioPreference)
    implementation(libs.miuixUi)
    implementation(libs.capsule)
    implementation(libs.coilCompose)
    implementation(libs.telephotoCoil)
    implementation(libs.cascadeCompose)
    implementation(libs.compottie)
    implementation(libs.aboutLibrariesM3)
    implementation(libs.media3Exoplayer)
    implementation(libs.media3Ui)
    implementation(libs.splashscreen)
    implementation(libs.datastorePrefs)
    implementation(libs.okhttp)
    implementation(libs.vicoComposeM3)
    implementation(libs.markdownM3)
    implementation(libs.reorderable)
    implementation(libs.sonner)
    implementation(libs.shimmer)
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

// Recompute the bundled notices from the current dependencies and source plan.
// Checking the heading alone cannot detect a stale or hand-edited public asset.
val verifyReleaseNotices = tasks.register<Exec>("verifyReleaseNotices") {
    if (lite) dependsOn(makeLiteNotices) else dependsOn(prepareWebEngine, "runtimeInventory")
    val python = providers.environmentVariable("LUMA_PYTHON").getOrElse(
        if (file("../.venv/Scripts/python.exe").isFile) file("../.venv/Scripts/python.exe").absolutePath else "python3"
    )
    commandLine(python, "-B", "tests/generate_license_bundle.py", "--check")
    if (lite) args("--lite", "--out", liteNotice)
    if (stageRelease) args("--stage-release") else if (internalBuild) args("--internal-candidate")
}
verifyReleaseIdentity.configure { dependsOn(verifyReleaseNotices) }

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
