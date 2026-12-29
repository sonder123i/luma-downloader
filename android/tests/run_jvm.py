"""Offline entry point for the three Android JVM checks.

Runs check_parser.py -> check_a09.py -> check_range.py in a fixed order with a
verified, matched java/javac pair, an isolated temporary directory and no
shell. Also provides read-only environment diagnostics. Never runs Gradle,
builds an APK, signs anything or touches devices/emulators.
"""
from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
TMP_BASE = ROOT / ".tmp" / "batch-1" / "003"

FIXTURE_MIN_JDK = 11
ANDROID_BUILD_JDK = 21
GRADLE_VERSION = "9.4.1"
BUILD_TOOLS_VERSION = "36.0.0"
COMPILE_SDK = 37
TOOL_TIMEOUT = 10.0

SUITES = ("parser", "a09", "range")
SUITE_CONFIG = {
    "parser": {
        "script": "android/tests/check_parser.py",
        "timeout": 120.0,
        "description": "共享 10 行夹具与 6 个路由用例（纯 JVM）",
    },
    "a09": {
        "script": "android/tests/check_a09.py",
        "timeout": 180.0,
        "description": "A08/A09 六组纯 Java 套件（参考 269 项断言）",
    },
    "range": {
        "script": "android/tests/check_range.py",
        "timeout": 180.0,
        "description": "续传/拒绝拼接 20 个场景（JVM + 127.0.0.1 回环，固定最后运行）",
    },
}

PARSER_REFERENCE = (10, 6)
RANGE_REFERENCE = 20
A09_SUITE_REFERENCE = (
    ("core", 51),
    ("batch", 33),
    ("queue", 123),
    ("index", 16),
    ("exit", 27),
    ("document", 19),
)
A09_TOTAL_REFERENCE = 269
A09_OUTPUT_LABELS = {
    "core": "A09 core checks",
    "batch": "batch selection checks",
    "queue": "queue state checks",
    "index": "task index clearing checks",
    "exit": "service exit checks",
    "document": "document checks",
}
A09_EXPECTED_LINES = {
    name: f"PASS {count} {A09_OUTPUT_LABELS[name]}"
    for name, count in A09_SUITE_REFERENCE
}

RANGE_MODE_PATTERN = re.compile(r"^PASS mode ([0-7]) \[.*\]$")
RANGE_SCENARIO_PATTERNS = (
    ("retry after", re.compile(r"^PASS Retry-After integer/HTTP-date/invalid parsing$")),
    ("429 fallback", re.compile(r"^PASS 429 HTTP-date and invalid Retry-After parsing/fallback$")),
    ("416 recovery", re.compile(
        r"^PASS 416 complete verification, oversize stale reset and ETag-change redownload$")),
    ("crash snapshot", re.compile(
        r"^PASS crash snapshot, cancel verification and reuse \[.*\]$")),
    ("65 MiB checkpoint spacing", re.compile(
        r"^PASS 65 MiB checkpoint spacing, largest gap \d+$")),
    ("pause is not retried", re.compile(r"^PASS pause is not retried \[.*\]$")),
    ("redirect resumes", re.compile(
        r"^PASS redirect keeps Range and checkpointProgress \[.*\]$")),
    ("dangerous redirect rejected", re.compile(
        r"^PASS redirect downgrade and userinfo rejected$")),
    ("signed URL change", re.compile(
        r"^PASS stable representation identity resumes across signed URL change \[.*\]$")),
    ("socket timeout", re.compile(
        r"^PASS SocketTimeout retries and probe timeout single-stream fallback$")),
    ("transient vs non-retry", re.compile(
        r"^PASS transient 503 retry vs non-retry 403/404/LowSpace$")),
    ("A01 delayed fallback truncation", re.compile(
        r"^PASS A01 delayed truncation preserves checkpoint on failed fallback and replaces cleanly$")),
)
RANGE_EXPECTED_ORDER = (
    ("retry after",) + tuple(f"mode {index}" for index in range(8))
    + tuple(label for label, _pattern in RANGE_SCENARIO_PATTERNS[1:])
)

WRAPPER_FILES = (
    "android/gradlew",
    "android/gradlew.bat",
    "android/gradle/wrapper/gradle-wrapper.jar",
    "android/gradle/wrapper/gradle-wrapper.properties",
)


# ---------------------------------------------------------------------------
# JDK probing and selection


@dataclass
class JdkCandidate:
    source: str
    ok: bool = False
    major: int | None = None
    version: str = ""
    home: str | None = None
    reason: str = ""


@dataclass
class EnvironmentSelection:
    java_home: JdkCandidate
    path: JdkCandidate
    jdk: JdkCandidate | None
    notes: list[str] = field(default_factory=list)

    @property
    def jvm_ready(self) -> bool:
        return self.jdk is not None

    @property
    def android_ready(self) -> bool:
        return self.jdk is not None and (self.jdk.major or 0) >= ANDROID_BUILD_JDK

    def summary(self) -> str:
        if self.jdk is None:
            return "无可用 JDK"
        return f"JDK {self.jdk.version}（来源 {self.jdk.source}，主版本 {self.jdk.major}）"


def _exe_names() -> tuple[str, str]:
    if os.name == "nt":
        return "java.exe", "javac.exe"
    return "java", "javac"


def parse_version(text: str) -> tuple[str, int | None]:
    """Return (version string, major) from java -version / javac -version."""
    version = ""
    m = re.search(r'version\s+"([^"]+)"', text)
    if m:
        version = m.group(1)
    else:
        m = re.search(r"\bjavac\s+([^\s]+)", text)
        if m:
            version = m.group(1)
        else:
            m = re.search(r"\bopenjdk\s+([^\s]+)", text)
            if m:
                version = m.group(1)
    if not version:
        return "", None
    mm = re.match(r"^(\d+)(?:\.(\d+))?", version)
    if not mm:
        return version, None
    major = int(mm.group(1))
    if major == 1 and mm.group(2):
        major = int(mm.group(2))
    return version, major


def _run_version(exe: Path, flag: str, env: dict[str, str]) -> tuple[bool, str, str]:
    try:
        proc = subprocess.run(
            [str(exe), flag],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TOOL_TIMEOUT,
            env=dict(env),
            shell=False,
            cwd=str(ROOT),
        )
    except subprocess.TimeoutExpired:
        return False, "", f"版本检查超时（{TOOL_TIMEOUT:g}s）"
    except OSError:
        return False, "", "无法启动版本检查"
    text = f"{proc.stdout or ''}\n{proc.stderr or ''}"
    if proc.returncode != 0:
        return False, text, f"版本检查退出码 {proc.returncode}"
    return True, text, ""


def _verify_pair(source: str, home: Path, java_exe: Path, javac_exe: Path,
                 env: dict[str, str]) -> JdkCandidate:
    ok, java_text, reason = _run_version(java_exe, "-version", env)
    if not ok:
        return JdkCandidate(source, reason=f"java -version 失败：{reason}")
    java_version, java_major = parse_version(java_text)
    if not java_version or java_major is None:
        return JdkCandidate(source, reason="无法解析 java 主版本")
    ok, javac_text, reason = _run_version(javac_exe, "-version", env)
    if not ok:
        return JdkCandidate(source, reason=f"javac -version 失败：{reason}")
    javac_version, javac_major = parse_version(javac_text)
    if not javac_version or javac_major is None:
        return JdkCandidate(source, reason="无法解析 javac 主版本")
    if java_major != javac_major or java_version != javac_version:
        return JdkCandidate(
            source,
            reason=(f"java 与 javac 不配套（java {java_version}，javac {javac_version}），拒绝混用"),
        )
    return JdkCandidate(
        source,
        ok=True,
        major=java_major,
        version=java_version,
        home=str(home),
    )


def probe_java_home(env: dict[str, str]) -> JdkCandidate:
    raw = env.get("JAVA_HOME")
    if not raw or not str(raw).strip():
        return JdkCandidate("JAVA_HOME", reason="未设置")
    home = Path(raw)
    bin_dir = home / "bin"
    java_name, javac_name = _exe_names()
    java_exe = bin_dir / java_name
    javac_exe = bin_dir / javac_name
    missing = [name for name, path in ((java_name, java_exe), (javac_name, javac_exe))
               if not path.is_file()]
    if missing:
        return JdkCandidate("JAVA_HOME", reason=f"bin 下缺少 {' / '.join(missing)}")
    return _verify_pair("JAVA_HOME", home, java_exe, javac_exe, env)


def probe_path_jdk(env: dict[str, str]) -> JdkCandidate:
    path_value = env.get("PATH", "")
    java = shutil.which("java", path=path_value)
    javac = shutil.which("javac", path=path_value)
    if not java and not javac:
        return JdkCandidate("PATH", reason="PATH 中未找到 java/javac")
    if not java:
        return JdkCandidate("PATH", reason="PATH 中缺少 java")
    if not javac:
        return JdkCandidate("PATH", reason="PATH 中缺少 javac")
    java_path = Path(java).resolve()
    javac_path = Path(javac).resolve()
    if java_path.parent != javac_path.parent:
        return JdkCandidate("PATH", reason="PATH 中 java 与 javac 不在同一 JDK 目录，拒绝混用")
    home = java_path.parent.parent
    return _verify_pair("PATH", home, java_path, javac_path, env)


def build_selection(java_home: JdkCandidate, path_jdk: JdkCandidate) -> EnvironmentSelection:
    notes: list[str] = []

    def eligible(c: JdkCandidate) -> bool:
        return c.ok and (c.major or 0) >= FIXTURE_MIN_JDK

    chosen: JdkCandidate | None = None
    if eligible(java_home) and (java_home.major or 0) >= ANDROID_BUILD_JDK:
        chosen = java_home
    elif eligible(path_jdk) and (path_jdk.major or 0) >= ANDROID_BUILD_JDK:
        chosen = path_jdk
    elif eligible(java_home):
        chosen = java_home
    elif eligible(path_jdk):
        chosen = path_jdk

    if chosen is path_jdk:
        if java_home.ok:
            notes.append(
                f"JAVA_HOME 为 JDK {java_home.major}，PATH 提供已核验的 JDK {path_jdk.major}；"
                f"两者不一致，子进程优先使用 PATH 的 JDK {path_jdk.major}（满足 Android 构建建议 JDK 21）"
            )
        else:
            notes.append(
                f"JAVA_HOME 不可用（{java_home.reason}），子进程改用 PATH 已核验的 JDK {path_jdk.version}"
            )
    elif chosen is java_home:
        if path_jdk.ok and path_jdk.major != java_home.major:
            notes.append(
                f"PATH 中的 JDK {path_jdk.major} 与 JAVA_HOME 的 JDK {java_home.major} 不一致；"
                f"子进程沿用 JAVA_HOME 的 JDK {java_home.major}"
            )
        elif not path_jdk.ok:
            notes.append(
                f"PATH 中无可用成对 JDK（{path_jdk.reason}）；子进程使用 JAVA_HOME 的 JDK {java_home.major}"
            )
        elif path_jdk.ok and java_home.home and path_jdk.home:
            try:
                if Path(path_jdk.home).resolve() != Path(java_home.home).resolve():
                    notes.append("PATH 与 JAVA_HOME 指向不同安装目录；子进程使用 JAVA_HOME 的成对 JDK")
            except OSError:
                pass

    if chosen is not None and (chosen.major or 0) < ANDROID_BUILD_JDK:
        notes.append(
            f"JDK {chosen.major} 可执行纯 JVM 夹具（最低 JDK {FIXTURE_MIN_JDK}），"
            f"但不满足 Android 构建建议 JDK 21（AGP 9.1 / Gradle 9.4）"
        )
    if java_home.ok and (java_home.major or 0) < FIXTURE_MIN_JDK:
        notes.append(f"JAVA_HOME 的 JDK {java_home.major} 低于 JVM 夹具最低要求 JDK {FIXTURE_MIN_JDK}")
    if path_jdk.ok and (path_jdk.major or 0) < FIXTURE_MIN_JDK and chosen is not path_jdk:
        notes.append(f"PATH 的 JDK {path_jdk.major} 低于 JVM 夹具最低要求 JDK {FIXTURE_MIN_JDK}")

    if chosen is None and not notes:
        notes.append(f"未找到成对的 java+javac JDK（JVM 夹具要求 JDK >= {FIXTURE_MIN_JDK}）")

    return EnvironmentSelection(java_home, path_jdk, chosen, notes)


def probe_environment(env: dict[str, str] | None = None) -> EnvironmentSelection:
    env = os.environ if env is None else env
    return build_selection(probe_java_home(env), probe_path_jdk(env))


def describe_candidate(candidate: JdkCandidate) -> str:
    if candidate.ok:
        return (f"OK JDK {candidate.version}（主版本 {candidate.major}；"
                f"java 与 javac 同目录且版本一致）")
    return f"不可用（{candidate.reason or '未知原因'}）"


# ---------------------------------------------------------------------------
# Build declarations and read-only local probe for --doctor


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _grab(pattern: str, text: str, default: str = "未声明") -> str:
    m = re.search(pattern, text)
    return m.group(1) if m else default


def read_build_declarations(root: Path = ROOT) -> dict:
    gradle = _read_text(root / "android/build.gradle.kts")
    build_py = _read_text(root / "android/build.py")
    catalog = _read_text(root / "android/gradle/libs.versions.toml")
    wrapper = _read_text(root / "android/gradle/wrapper/gradle-wrapper.properties")
    lint_block = re.search(r"lint\s*\{([^}]*)\}", gradle, re.S)
    abort_raw = _grab(r"abortOnError\s*=\s*(true|false)", lint_block.group(1) if lint_block else "")
    baseline_declared = _grab(r"baseline\s*=\s*file\(\"([^\"]+)\"\)", gradle, "")
    return {
        "agp": _grab(r'agp\s*=\s*"([^"]+)"', catalog) if catalog else _grab(r'id\("com\.android\.application"\)\s+version\s+"([^"]+)"', gradle),
        "kotlin_compose": _grab(r'kotlin\s*=\s*"([^"]+)"', catalog) if catalog else _grab(
            r'id\("org\.jetbrains\.kotlin\.plugin\.compose"\)\s+version\s+"([^"]+)"', gradle),
        "compile_sdk": _grab(r"compileSdk\s*=\s*(\d+)", gradle) if "compileSdk =" in gradle else _grab(
            r"compileSdk\s*\{\s*version\s*=\s*release\((\d+)\)\s*\{\s*minorApiLevel\s*=\s*\d+\s*\}\s*\}", gradle),
        "min_sdk": _grab(r"minSdk\s*=\s*(\d+)", gradle),
        "target_sdk": _grab(r"targetSdk\s*=\s*(\d+)", gradle),
        "version_code": _grab(r"versionCode\s*=\s*(\d+)", gradle),
        "version_name": _grab(r'versionName\s*=\s*"([^"]+)"', gradle),
        "java_target": _grab(r"targetCompatibility\s*=\s*JavaVersion\.VERSION_(\d+)", gradle),
        "lint_abort_raw": abort_raw,
        "lint_abort_on_error": {"true": True, "false": False}.get(abort_raw),
        "lint_baseline_declared": baseline_declared,
        "gradle_version": _grab(r"gradle-([0-9.]+)-bin", wrapper or build_py),
        "build_tools": _grab(r"build-tools/([0-9.]+)", build_py),
        "build_jdk": _grab(r"JDK\s+(\d+)", build_py),
    }


def probe_wrapper(root: Path = ROOT) -> dict:
    missing = [rel for rel in WRAPPER_FILES if not (root / rel).is_file()]
    present = [rel for rel in WRAPPER_FILES if rel not in missing]
    return {"present": present, "missing": missing, "complete": not missing}


def probe_gradle(root: Path = ROOT, env: dict[str, str] | None = None,
                 home: Path | None = None, gradle_version: str = GRADLE_VERSION) -> dict:
    env = os.environ if env is None else env
    home = Path.home() if home is None else home
    exe = "gradle.bat" if os.name == "nt" else "gradle"
    wrapper_name = "gradlew.bat" if os.name == "nt" else "gradlew"
    routes: list[tuple[str, bool]] = []
    wrapper = root / "android" / wrapper_name
    routes.append((f"Wrapper（android/{wrapper_name}）", wrapper.is_file()))
    gradle_home = env.get("GRADLE_HOME")
    ghc = (Path(gradle_home) / "bin" / exe) if gradle_home else None
    routes.append(("GRADLE_HOME/bin/gradle", bool(ghc and ghc.is_file())))
    cache = sorted(home.glob(
        f".gradle/wrapper/dists/gradle-{gradle_version}-bin/*/gradle-{gradle_version}/bin/{exe}"))
    routes.append((f"~/.gradle/wrapper 缓存 gradle-{gradle_version}", bool(cache)))
    routes.append(("PATH gradle", bool(shutil.which(exe, path=env.get("PATH", "")))))
    found = next((label for label, present in routes if present), None)
    return {"routes": routes, "found": found}


def probe_sdk(root: Path = ROOT, env: dict[str, str] | None = None,
              compile_sdk: str = str(COMPILE_SDK),
              build_tools: str = BUILD_TOOLS_VERSION) -> dict:
    env = os.environ if env is None else env
    raw: str | None = None
    source: str | None = None
    if env.get("ANDROID_HOME"):
        raw, source = env["ANDROID_HOME"], "ANDROID_HOME"
    elif env.get("ANDROID_SDK_ROOT"):
        raw, source = env["ANDROID_SDK_ROOT"], "ANDROID_SDK_ROOT"
    else:
        local_props = root / "android/local.properties"
        if local_props.is_file():
            for line in _read_text(local_props).splitlines():
                if line.strip().startswith("sdk.dir="):
                    raw = line.split("=", 1)[1].strip().replace("\\:", ":").replace("\\\\", "\\")
                    source = "android/local.properties"
                    break
    if not raw:
        return {"configured": False, "source": None, "platform": False,
                "build_tools": False, "zipalign": False}
    sdk = Path(raw)
    platform_dir = sdk / "platforms" / f"android-{compile_sdk}"
    tools_dir = sdk / "build-tools" / build_tools
    signer = "apksigner.bat" if os.name == "nt" else "apksigner"
    aligner = "zipalign.exe" if os.name == "nt" else "zipalign"
    return {
        "configured": True,
        "source": source,
        "platform": platform_dir.is_dir(),
        "build_tools": (tools_dir / signer).is_file(),
        "zipalign": (tools_dir / aligner).is_file(),
    }


def probe_lint(root: Path = ROOT, declarations: dict | None = None) -> dict:
    declarations = declarations or read_build_declarations(root)
    declared = declarations.get("lint_baseline_declared") or ""
    baseline_file = (root / "android" / declared).is_file() if declared else (
        (root / "android/lint-baseline.xml").is_file())
    return {
        "abort_on_error": declarations.get("lint_abort_on_error"),
        "baseline_declared": declared or None,
        "baseline_file": baseline_file,
        "ran": False,
    }


def collect_build_probe(root: Path = ROOT, env: dict[str, str] | None = None) -> dict:
    env = os.environ if env is None else env
    declarations = read_build_declarations(root)
    return {
        "declarations": declarations,
        "wrapper": probe_wrapper(root),
        "gradle": probe_gradle(root, env, gradle_version=declarations["gradle_version"]),
        "sdk": probe_sdk(root, env, declarations["compile_sdk"], declarations["build_tools"]),
        "lint": probe_lint(root, declarations),
    }


def android_blockers(selection: EnvironmentSelection, build_probe: dict) -> list[str]:
    blockers: list[str] = []
    decl = build_probe["declarations"]
    if not build_probe["wrapper"]["complete"]:
        blockers.append(f"Gradle Wrapper 缺少 {len(build_probe['wrapper']['missing'])} 个文件")
    if not build_probe["gradle"]["found"]:
        blockers.append(f"未找到 Gradle {decl['gradle_version']}")
    sdk = build_probe["sdk"]
    if not sdk["configured"]:
        blockers.append("Android SDK 未配置（ANDROID_HOME/ANDROID_SDK_ROOT/local.properties）")
    else:
        if not sdk["platform"]:
            blockers.append(f"SDK 平台 android-{decl['compile_sdk']} 缺失")
        if not (sdk["build_tools"] and sdk["zipalign"]):
            blockers.append(f"Build Tools {decl['build_tools']} 不完整")
    if not selection.android_ready:
        chosen = selection.summary()
        blockers.append(f"JDK 21 未满足（当前选择：{chosen}）")
    return blockers


def format_doctor(selection: EnvironmentSelection, build_probe: dict,
                  env: dict[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    decl = build_probe["declarations"]
    wrapper = build_probe["wrapper"]
    gradle = build_probe["gradle"]
    sdk = build_probe["sdk"]
    lint = build_probe["lint"]
    blockers = android_blockers(selection, build_probe)
    lines: list[str] = []

    lines.append("== JVM 可用性 ==")
    lines.append(f"  JAVA_HOME : {describe_candidate(selection.java_home)}")
    lines.append(f"  PATH      : {describe_candidate(selection.path)}")
    lines.append(f"  子进程选择: {selection.summary()}")
    for note in selection.notes:
        lines.append(f"  说明      : {note}")
    if selection.jvm_ready:
        lines.append(f"  JVM 夹具  : 可执行（仅需成对 java+javac，最低 JDK {FIXTURE_MIN_JDK}；不需要 SDK/设备）")
    else:
        lines.append(f"  JVM 夹具  : 受阻（未找到 >= {FIXTURE_MIN_JDK} 的可用成对 java+javac）")
    lines.append(
        f"  Android构建: 需要 JDK {decl['build_jdk']}（build.py / AGP {decl['agp']} / Gradle {decl['gradle_version']}）；"
        f"当前选择{'满足' if selection.android_ready else '不满足'}"
    )

    lines.append("")
    lines.append("== Android 构建配置声明（只读） ==")
    lines.append(
        f"  AGP {decl['agp']} / Kotlin Compose 插件 {decl['kotlin_compose']} / "
        f"compileSdk {decl['compile_sdk']} / minSdk {decl['min_sdk']} / targetSdk {decl['target_sdk']}"
    )
    lines.append(
        f"  应用 versionCode {decl['version_code']} / versionName {decl['version_name']}；"
        f"Java 目标 {decl['java_target']}；Gradle {decl['gradle_version']}；Build Tools {decl['build_tools']}"
    )
    abort_text = {True: "true（阻断）", False: "false（不阻断）", None: "未声明"}.get(
        lint["abort_on_error"], "未声明")
    baseline_text = "已声明" if lint["baseline_declared"] else "未声明 baseline"
    lines.append(f"  Lint 声明 : abortOnError={abort_text}；{baseline_text}；本地基线文件={'存在' if lint['baseline_file'] else '不存在'}")

    lines.append("")
    lines.append("== 本机已发现条件（只读探测，不执行 Gradle/构建） ==")
    lines.append(
        f"  Gradle Wrapper: {'齐全' if wrapper['complete'] else '缺失 ' + str(len(wrapper['missing'])) + '/' + str(len(WRAPPER_FILES))}"
        + ("" if wrapper["complete"] else "（" + ", ".join(wrapper["missing"]) + "）")
    )
    route_text = "；".join(f"{label}={'存在' if present else '缺失'}" for label, present in gradle["routes"])
    lines.append(f"  Gradle 查找   : {route_text}")
    lines.append(
        "  Gradle 结论   : " + (f"按查找顺序可由 {gradle['found']} 找到（未执行）"
                              if gradle["found"] else "未找到 Gradle（未执行）")
    )
    if sdk["configured"]:
        lines.append(f"  Android SDK   : 已声明（来源 {sdk['source']}）")
        lines.append(f"    platform android-{decl['compile_sdk']}: {'存在' if sdk['platform'] else '缺失'}")
        tools_ok = sdk["build_tools"] and sdk["zipalign"]
        lines.append(
            f"    build-tools {decl['build_tools']}: {'可用（apksigner + zipalign）' if tools_ok else '缺失或不完整'}"
        )
    else:
        lines.append("  Android SDK   : 未配置（ANDROID_HOME/ANDROID_SDK_ROOT 为空，android/local.properties 缺失）")
        lines.append("    平台与 Build Tools 本地可用性未核对（缺少 SDK 不阻止纯 JVM 检查）")
    lines.append(
        "  Lint 现状     : 未运行（本脚本不执行 Gradle）；"
        + ("配置为不阻断" if lint["abort_on_error"] is False else "阻断策略见声明")
        + "，无基线可阻断新增问题"
    )
    lines.append("  设备/模拟器   : 未探测（不阻塞 JVM 检查；设备与 APK 证据属 TASK-012）")
    lines.append(
        "  Android 构建条件: "
        + ("未满足：" + "；".join(blockers) if blockers else "探测未见明显缺口（仍需实际构建验证）")
    )
    if env.get("JAVA_HOME"):
        lines.append("  提示          : android/build.py 直接读取 JAVA_HOME，不走本脚本的子进程选择；如需构建请先将 JAVA_HOME 指向 JDK 21（不全局修改）")

    lines.append("")
    lines.append("== 后续前置工作核对表（只读，build.py 仅用项目 Wrapper） ==")
    lines.append("  1. 固定 Gradle Wrapper：提交 gradlew、gradlew.bat、gradle-wrapper.jar、gradle-wrapper.properties 并锁定版本")
    lines.append("  2. 校验分发包摘要：在 gradle-wrapper.properties 固定 distributionSha256Sum")
    lines.append("  3. CI 最少权限：contents: read、无密钥、只读 Android job")
    lines.append("  4. Lint 基线：核对 baseline 与新增问题阻断配置")

    lines.append("")
    lines.append(
        "结论：仅只读探测；未运行 Gradle、未构建 APK、未签名、未运行设备/模拟器，不能据此声称构建通过。"
        f" JVM 检查：{'可执行' if selection.jvm_ready else '受阻'}。"
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Suite analysis


def _path_pattern(path_text: str) -> str | None:
    parts = [re.escape(part) for part in re.split(r"[\\/]+", path_text) if part]
    if not parts:
        return None
    sep = r"(?:\\\\|\\|/)"
    return sep.join(parts)


def _is_broad_path(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z]:[\\/]?", value)) or value in ("/", "\\")


def _redact_paths(text: str, root: Path, temp_dir: str | None,
                  env: dict[str, str], selection=None) -> str:
    if not text:
        return text
    entries: list[tuple[int, str, str]] = []
    seen: set[str] = set()

    def add(path_value: object, label: str) -> None:
        if not path_value:
            return
        value = str(path_value)
        candidates = [value]
        stripped = value.rstrip("\\/")
        if stripped and stripped != value:
            candidates.append(stripped)
        for candidate in candidates:
            if not candidate or _is_broad_path(candidate):
                continue
            pattern = _path_pattern(candidate)
            if not pattern:
                continue
            key = candidate.replace("/", "\\").casefold()
            if key in seen:
                continue
            seen.add(key)
            entries.append((len(candidate), pattern, label))

    add(temp_dir, "<tmp>")
    add(str(root), "<repo>")
    try:
        home = str(Path.home())
    except RuntimeError:
        home = ""
    if home:
        add(home, "~")
    for key in ("JAVA_HOME", "ANDROID_HOME", "ANDROID_SDK_ROOT", "GRADLE_HOME"):
        add(env.get(key), f"<{key}>")
    if selection is not None:
        for candidate in (getattr(selection, "java_home", None),
                          getattr(selection, "path", None),
                          getattr(selection, "jdk", None)):
            add(getattr(candidate, "home", None), "<jdk>")
    entries.sort(key=lambda item: item[0], reverse=True)
    for _length, pattern, label in entries:
        text = re.sub(pattern, lambda _m, label=label: label, text, flags=re.I)
    return text


def _error_detail(text: str, width: int = 220) -> str:
    """Keep the exception/compile category from the head and the last frames."""
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    if len(lines) > 7:
        lines = lines[:4] + ["..."] + lines[-2:]
    return "\n".join(line[:width] for line in lines)


def analyze_parser_output(returncode: int, stdout: str, stderr: str,
                          timed_out: bool = False) -> tuple[str, str, str]:
    if timed_out:
        return "FAIL", "超时（未确认环境受阻，不计 BLOCKED）", ""
    if returncode != 0:
        return "FAIL", f"退出码 {returncode}", _error_detail(stderr or stdout)
    lines = [line.strip() for line in stdout.splitlines() if line.strip()]
    if not lines:
        return "FAIL", "异常：空输出（未执行或摘要缺失）", _error_detail(stderr)
    matches = [m for line in lines
               if (m := re.match(r"^PASS shared (\d+)-line fixture and (\d+) routing cases$", line))]
    if len(matches) != 1:
        return "FAIL", "异常：缺少唯一期望摘要行", _error_detail(stdout)
    if len(lines) != 1:
        return "FAIL", "异常：输出结构不符（存在多余输出行）", _error_detail(stdout)
    n_lines, n_routes = (int(matches[0].group(1)), int(matches[0].group(2)))
    if (n_lines, n_routes) != PARSER_REFERENCE:
        return "FAIL", (
            f"异常：摘要与参考不一致（{n_lines} 行/{n_routes} 用例，"
            f"参考 {PARSER_REFERENCE[0]}/{PARSER_REFERENCE[1]}）"
        ), ""
    return "PASS", f"脚本摘要：{n_lines} 行夹具与 {n_routes} 个路由用例", ""


def _range_scenario_id(line: str) -> str | None:
    match = RANGE_MODE_PATTERN.match(line)
    if match:
        return f"mode {match.group(1)}"
    for label, pattern in RANGE_SCENARIO_PATTERNS:
        if pattern.match(line):
            return label
    return None


def analyze_range_output(returncode: int, stdout: str, stderr: str,
                         timed_out: bool = False) -> tuple[str, str, str]:
    if timed_out:
        return "FAIL", "超时（未确认环境受阻，不计 BLOCKED）", ""
    if returncode != 0:
        combined = f"{stdout}\n{stderr}"
        if classify_loopback_blocked(combined):
            kind = loopback_permission_kind(combined)
            label = {
                "bind": "回环 bind（绑定）被权限拒绝",
                "connect": "回环 connect（连接）被权限拒绝",
            }.get(kind or "", "回环权限受限")
            return "BLOCKED", (
                f"127.0.0.1 回环场景受阻（已确认{label}，退出码 {returncode}）"
            ), _error_detail(stderr or stdout)
        return "FAIL", f"退出码 {returncode}", _error_detail(stderr or stdout)
    lines = [line.strip() for line in stdout.splitlines() if line.strip()]
    if not lines:
        return "FAIL", "异常：空输出（未执行或摘要缺失）", _error_detail(stderr)
    pass_lines = [line for line in lines if line.startswith("PASS ")]
    if len(pass_lines) != len(lines):
        return "FAIL", "异常：输出结构不符（存在非 PASS 行）", _error_detail(stdout)
    actual = [_range_scenario_id(line) for line in lines]
    if any(item is None for item in actual):
        return "FAIL", (
            "异常：存在未识别的场景输出行（参考为 8 个模式与 12 项固定场景）"
        ), ""
    if len(lines) != RANGE_REFERENCE:
        return "FAIL", (
            f"异常：场景数与参考不一致（实际 {len(lines)}，参考 {RANGE_REFERENCE}）"
        ), ""
    if tuple(actual) != RANGE_EXPECTED_ORDER:
        return "FAIL", (
            "异常：场景标识或顺序不符（每项应恰好出现一次，"
            "按 Retry-After、mode 0..7、429、416、崩溃快照、65 MiB 间距、暂停、重定向续传、"
            "拒绝危险重定向、签名地址变化、超时、暂时错误与不可重试错误顺序）"
        ), ""
    return "PASS", f"{len(pass_lines)} 个场景（脚本摘要）", ""


_PERMISSION_PHRASES = r"(?:Permission denied|Operation not permitted|Access is denied)"
LOOPBACK_PERMISSION_PATTERNS = (
    (re.compile(r"java\.net\.BindException[^\n]*" + _PERMISSION_PHRASES, re.I), "bind"),
    (re.compile(r"java\.net\.ConnectException[^\n]*" + _PERMISSION_PHRASES, re.I), "connect"),
    (re.compile(r"java\.net\.SocketException[^\n]*" + _PERMISSION_PHRASES, re.I), "socket"),
    (re.compile(r"Failed to bind[^\n]*" + _PERMISSION_PHRASES, re.I), "bind"),
)
_COMPILE_ERROR_PATTERNS = (
    re.compile(r"\.java:\d+:\s*error:"),
    re.compile(r"(?m)^\s*error:\s"),
    re.compile(r"\berror:\s+cannot find symbol\b"),
    re.compile(r"\berror:\s+compilation failed\b"),
)
_JAVA_THREAD_EXCEPTION = re.compile(r'^Exception in thread "[^"]*"\s+\S')
_CAUSED_BY = re.compile(r"^Caused by:\s+\S")


def _loopback_permission_kinds(text: str) -> set[str]:
    kinds: set[str] = set()
    for pattern, base_kind in LOOPBACK_PERMISSION_PATTERNS:
        for match in pattern.finditer(text):
            kind = base_kind
            if base_kind == "socket":
                line_start = text.rfind("\n", 0, match.start()) + 1
                line_end = text.find("\n", match.end())
                if line_end == -1:
                    line_end = len(text)
                line = text[line_start:line_end]
                has_connect = re.search(r"\bconnect(?:ion|ed|ing)?\b", line, re.I)
                has_bind = re.search(r"\bbind(?:ing)?\b", line, re.I)
                if has_connect and not has_bind:
                    kind = "connect"
                elif has_bind and not has_connect:
                    kind = "bind"
                else:
                    kind = "ambiguous"
            kinds.add(kind)
    return kinds


def loopback_permission_kind(text: str) -> str | None:
    kinds = _loopback_permission_kinds(text)
    if not kinds:
        return None
    if len(kinds) == 1:
        return next(iter(kinds))
    return "ambiguous"


def _is_loopback_permission_line(line: str) -> bool:
    return any(pattern.search(line) for pattern, _kind in LOOPBACK_PERMISSION_PATTERNS)


def has_business_failure(text: str) -> bool:
    if re.search(r"\bAssertionError\b", text):
        return True
    for pattern in _COMPILE_ERROR_PATTERNS:
        if pattern.search(text):
            return True
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or "CalledProcessError" in stripped:
            continue
        if _JAVA_THREAD_EXCEPTION.match(stripped) or _CAUSED_BY.match(stripped):
            if not _is_loopback_permission_line(stripped):
                return True
    return False


def classify_loopback_blocked(text: str) -> bool:
    """Only a clearly permission-denied loopback failure with no real test failure."""
    return bool(_loopback_permission_kinds(text)) and not has_business_failure(text)


def analyze_a09_output(returncode: int, stdout: str, stderr: str,
                       timed_out: bool = False) -> tuple[str, str, str]:
    if timed_out:
        return "FAIL", "超时（未确认环境受阻，不计 BLOCKED）", ""
    payload = None
    json_error = ""
    if stdout.strip():
        try:
            payload = json.loads(stdout)
        except json.JSONDecodeError as exc:
            json_error = f"JSON 解析失败：{exc.msg}"
    failed_detail = ""
    if isinstance(payload, dict) and isinstance(payload.get("suites"), list):
        failed_names = []
        for entry in payload["suites"]:
            if isinstance(entry, dict) and entry.get("status") == "failed":
                err = str(entry.get("error") or "").splitlines()
                first = next((line.strip() for line in err if line.strip()), "")[:160]
                failed_names.append(f"{entry.get('suite')}: {first}".strip())
        if failed_names:
            failed_detail = "; ".join(failed_names)
    if returncode != 0:
        detail = failed_detail or _error_detail(stderr or stdout)
        return "FAIL", f"退出码 {returncode}", detail
    if payload is None:
        return "FAIL", f"异常：{json_error or '空输出（未执行或摘要缺失）'}", _error_detail(stderr)
    if not isinstance(payload, dict):
        return "FAIL", "异常：JSON 结构不是对象", ""
    suites = payload.get("suites")
    passed = payload.get("passed")
    failed = payload.get("failed")
    anomalies: list[str] = []
    if not isinstance(suites, list):
        anomalies.append("缺少 suites 列表")
        suites = []
    if not isinstance(passed, int) or isinstance(passed, bool) or \
            not isinstance(failed, int) or isinstance(failed, bool):
        anomalies.append("passed/failed 不是整数")
        passed = passed if isinstance(passed, int) and not isinstance(passed, bool) else None
        failed = failed if isinstance(failed, int) and not isinstance(failed, bool) else None

    expected_names = [name for name, _ in A09_SUITE_REFERENCE]
    names = [entry.get("suite") if isinstance(entry, dict) else None for entry in suites]
    if names != expected_names:
        anomalies.append(f"套件名称/顺序异常（实际 {names}，参考 {expected_names}）")

    # Validate the six script-reported summary lines; this is not a re-run of
    # every Java assertion inside the check classes.
    counts: dict[str, int] = {}
    status_passed = 0
    status_failed = 0
    for entry in suites:
        if not isinstance(entry, dict):
            anomalies.append("套件条目不是对象")
            continue
        name = entry.get("suite")
        status = entry.get("status")
        output = entry.get("output")
        error = entry.get("error")
        if status == "passed":
            status_passed += 1
            if error not in (None, "") and str(error).strip():
                anomalies.append(f"{name}: passed 却带有非空 error 信息")
            if not isinstance(output, str):
                anomalies.append(f"{name}: passed 输出不是字符串")
                continue
            output_text = output.strip()
            expected_line = A09_EXPECTED_LINES.get(str(name))
            if not re.fullmatch(r"PASS \d+ .+", output_text):
                anomalies.append(f"{name}: 摘要缺失或格式异常")
            elif expected_line is None:
                anomalies.append(f"{name}: 未知套件输出")
            elif output_text != expected_line:
                anomalies.append(
                    f"{name}: passed 输出摘要与脚本约定不符（参考 {expected_line}）")
            else:
                counts[str(name)] = int(re.match(r"PASS (\d+)", output_text).group(1))
        elif status == "failed":
            status_failed += 1
            err = [line.strip() for line in str(error or "").splitlines() if line.strip()]
            anomalies.append(f"{name}: 状态 failed{('（' + err[0][:80] + '）') if err else ''}")
        else:
            anomalies.append(f"{name}: 未知状态 {status!r}")

    if failed is not None and failed != 0:
        anomalies.append(f"failed={failed}")
    if passed is not None and failed is not None:
        if passed != status_passed or failed != status_failed or passed + failed != len(expected_names):
            anomalies.append(
                f"passed/failed 与套件状态矛盾（passed={passed}, failed={failed}, "
                f"套件通过 {status_passed}、失败 {status_failed}）"
            )
    if passed is not None and passed != len(expected_names):
        anomalies.append(f"passed={passed}，参考应为 {len(expected_names)}")

    for name, reference in A09_SUITE_REFERENCE:
        actual = counts.get(name)
        if actual is not None and actual != reference:
            anomalies.append(f"{name}: {actual} 项与参考 {reference} 不一致")

    total = sum(counts.values())
    if not anomalies and total != A09_TOTAL_REFERENCE:
        anomalies.append(f"断言总数 {total} 与参考 {A09_TOTAL_REFERENCE} 不一致")

    if anomalies:
        return "FAIL", "异常：" + "；".join(anomalies[:4]), ""
    return "PASS", f"6 组脚本摘要 / 参考 {total} 项断言", ""


def analyze_suite(name: str, returncode: int, stdout: str, stderr: str,
                  timed_out: bool = False) -> tuple[str, str, str]:
    if name == "parser":
        return analyze_parser_output(returncode, stdout, stderr, timed_out)
    if name == "a09":
        return analyze_a09_output(returncode, stdout, stderr, timed_out)
    if name == "range":
        return analyze_range_output(returncode, stdout, stderr, timed_out)
    raise ValueError(f"unknown suite {name}")


# ---------------------------------------------------------------------------
# Suite execution


@dataclass
class SuiteResult:
    name: str
    status: str
    elapsed: float
    summary: str
    detail: str = ""
    returncode: int | None = None


def _expand_suite_keys(suite: str) -> tuple[str, ...]:
    return SUITES if suite == "all" else (suite,)


def run_suites(names: tuple[str, ...], selection: EnvironmentSelection,
               env: dict[str, str], root: Path = ROOT,
               tmp_base: Path | None = None) -> tuple[list[SuiteResult], float]:
    started = time.perf_counter()
    if selection.jdk is None:
        reason = "环境受阻：" + "；".join(selection.notes or ["无可用 JDK"])
        results = [SuiteResult(name, "BLOCKED", 0.0, reason) for name in names]
        return results, time.perf_counter() - started

    base = TMP_BASE if tmp_base is None else tmp_base
    base.mkdir(parents=True, exist_ok=True)
    task_tmp = Path(tempfile.mkdtemp(prefix="run-", dir=str(base)))
    child_env = dict(env)
    if selection.jdk.home:
        child_env["JAVA_HOME"] = selection.jdk.home
    child_env["TEMP"] = str(task_tmp)
    child_env["TMP"] = str(task_tmp)
    child_env["TMPDIR"] = str(task_tmp)
    child_env["PYTHONIOENCODING"] = "utf-8"
    child_env["PYTHONUTF8"] = "1"
    child_env["PYTHONDONTWRITEBYTECODE"] = "1"

    results: list[SuiteResult] = []
    try:
        for name in names:
            config = SUITE_CONFIG[name]
            script = root / config["script"]
            timeout = float(config["timeout"])
            item_start = time.perf_counter()
            timed_out = False
            returncode: int | None = None
            stdout = ""
            stderr = ""
            launch_error = ""
            launch_blocked = False
            try:
                proc = subprocess.run(
                    [sys.executable, "-B", str(script)],
                    cwd=str(root),
                    env=child_env,
                    shell=False,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout,
                )
                returncode = proc.returncode
                stdout = proc.stdout or ""
                stderr = proc.stderr or ""
            except subprocess.TimeoutExpired as exc:
                timed_out = True
                stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
                stderr = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            except OSError as exc:
                if isinstance(exc, FileNotFoundError) or getattr(exc, "errno", None) == 2:
                    launch_blocked = True
                    launch_error = f"环境受阻：缺少可执行工具（{type(exc).__name__}）"
                else:
                    launch_error = f"启动子进程失败：{type(exc).__name__}"
            elapsed = time.perf_counter() - item_start
            if launch_error:
                result = SuiteResult(
                    name, "BLOCKED" if launch_blocked else "FAIL", elapsed, launch_error)
            else:
                stdout = _redact_paths(stdout, root, str(task_tmp), env, selection)
                stderr = _redact_paths(stderr, root, str(task_tmp), env, selection)
                if timed_out:
                    status, summary, detail = "FAIL", f"超时（>{timeout:g}s；未确认环境受阻，不计 BLOCKED）", ""
                else:
                    status, summary, detail = analyze_suite(name, returncode or 0, stdout, stderr, False)
                summary = _redact_paths(summary, root, str(task_tmp), env, selection)
                detail = _redact_paths(detail or "", root, str(task_tmp), env, selection)
                result = SuiteResult(name, status, elapsed, summary, detail, returncode)
            results.append(result)
    finally:
        shutil.rmtree(task_tmp, ignore_errors=True)
    return results, time.perf_counter() - started


def print_results(results: list[SuiteResult], total_elapsed: float) -> None:
    total = len(results)
    for index, result in enumerate(results, 1):
        line = f"[{index}/{total}] {result.name}: {result.status} ({result.elapsed:.2f}s) — {result.summary}"
        print(line)
        if result.detail:
            for detail_line in result.detail.splitlines():
                print(f"    {detail_line}")
    counts = {status: sum(1 for r in results if r.status == status)
              for status in ("PASS", "FAIL", "BLOCKED")}
    print(
        f"结果: {counts['PASS']} PASS / {counts['FAIL']} FAIL / {counts['BLOCKED']} BLOCKED，"
        f"总耗时 {total_elapsed:.2f}s"
    )


def exit_code_for(results: list[SuiteResult]) -> int:
    if any(result.status == "FAIL" for result in results):
        return 1
    if all(result.status == "PASS" for result in results):
        return 0
    if any(result.status == "BLOCKED" for result in results):
        return 3
    return 1


# ---------------------------------------------------------------------------
# CLI


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_jvm.py",
        description="Android JVM 离线入口：顺序运行 parser -> a09 -> range，并提供只读环境诊断。",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--list", action="store_true", help="列出固定顺序的套件名称（不需要 JDK）")
    group.add_argument("--doctor", action="store_true", help="只读检查 JVM 与 Android 构建环境（不执行构建）")
    group.add_argument("--suite", choices=[*SUITES, "all"], help="执行指定套件或 all（parser -> a09 -> range）")
    parser.add_argument("--dry-run", action="store_true", help="仅与 --suite 配合，显示执行计划而不启动进程")
    return parser


def main(argv: list[str] | None = None, env: dict[str, str] | None = None,
         root: Path | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    env = os.environ if env is None else env
    root = ROOT if root is None else root
    parser = build_arg_parser()
    if not argv:
        parser.print_usage(sys.stderr)
        print("错误：缺少参数；使用 --list、--doctor 或 --suite parser|a09|range|all。", file=sys.stderr)
        return 2
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    if args.list:
        if args.dry_run:
            parser.print_usage(sys.stderr)
            print("错误：--dry-run 只能与 --suite 配合。", file=sys.stderr)
            return 2
        for name in SUITES:
            config = SUITE_CONFIG[name]
            print(f"{name:<6} {config['script']:<32} {config['description']}")
        return 0

    if args.doctor:
        if args.dry_run:
            parser.print_usage(sys.stderr)
            print("错误：--dry-run 只能与 --suite 配合。", file=sys.stderr)
            return 2
        selection = probe_environment(env)
        probe = collect_build_probe(root, env)
        print(format_doctor(selection, probe, env))
        return 0

    if not args.suite:
        parser.print_usage(sys.stderr)
        print("错误：--dry-run 需要配合 --suite parser|a09|range|all。", file=sys.stderr)
        return 2

    names = _expand_suite_keys(args.suite)
    if args.dry_run:
        print("执行计划（--dry-run：不启动进程、不探测 JDK；all 顺序 parser -> a09 -> range，回环场景最后）：")
        for index, name in enumerate(names, 1):
            config = SUITE_CONFIG[name]
            print(f"  {index}. {name:<6} -> {config['script']}（{config['description']}；timeout {config['timeout']:g}s）")
        return 0

    selection = probe_environment(env)
    print(f"JDK: {selection.summary()}")
    for note in selection.notes:
        print(f"注意: {note}")
    if selection.jdk is None:
        print("环境受阻：未找到可用的成对 java+javac JDK（JVM 夹具最低要求 JDK "
              f"{FIXTURE_MIN_JDK}，Android 构建建议 JDK {ANDROID_BUILD_JDK}）：")
        print(f"  JAVA_HOME: {describe_candidate(selection.java_home)}")
        print(f"  PATH     : {describe_candidate(selection.path)}")
    results, total_elapsed = run_suites(names, selection, env, root)
    print_results(results, total_elapsed)
    return exit_code_for(results)


if __name__ == "__main__":
    sys.exit(main())
