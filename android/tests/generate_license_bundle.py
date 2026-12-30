"""Build or verify the APK-bundled third-party license text from the runtime inventory and cached artifacts."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile

android = Path(__file__).resolve().parents[1]
cache = Path(os.environ.get("GRADLE_USER_HOME", Path.home() / ".gradle")) / "caches/modules-2/files-2.1"
INVENTORY = android / "build/reports/android-runtime.txt"
OUT = android / "src/main/assets/third_party_licenses.txt"

# Extra copyright notices verified from upstream project statements for modules whose JARs omit LICENSE files.
COPYRIGHT = {
    "org.jetbrains.kotlin": "Copyright 2010-2025 JetBrains s.r.o. and Kotlin Programming Language contributors",
    "org.jetbrains.kotlinx": "Copyright 2016-2025 JetBrains s.r.o. and Kotlinx Coroutines contributors",
    "org.jetbrains": "Copyright 2000-2025 JetBrains s.r.o.",
    "org.jspecify": "Copyright 2020 The JSpecify Authors",
    "com.google.guava": "Copyright (C) 2009 The Guava Authors (listenablefuture)",
}


def load_apache_text(coords):
    versions = [c.removeprefix("androidx.core:core:") for c in coords if c.startswith("androidx.core:core:")]
    if len(versions) != 1 or not versions[0]:
        raise SystemExit("Expected exactly one androidx.core:core version in runtime inventory")
    version = versions[0]
    directory = cache / "androidx.core/core" / version
    aars = sorted(directory.glob(f"*/core-{version}.aar"))
    if not aars:
        raise SystemExit(f"Missing cached AAR for androidx.core:core:{version} in {directory}")
    reference = None
    for aar in aars:
        try:
            with zipfile.ZipFile(aar) as z:
                content = z.read("META-INF/androidx/core/core/LICENSE.txt").decode("utf-8")
        except (OSError, KeyError, UnicodeError, zipfile.BadZipFile) as exc:
            raise SystemExit(f"Unreadable LICENSE for androidx.core:core:{version} in {aar}") from exc
        if reference is not None and content != reference:
            raise SystemExit(f"Conflicting LICENSE for androidx.core:core:{version} in {aars[0]} and {aar}")
        reference = content
    raw = reference.strip()
    compact = "\n".join(line.rstrip() for line in raw.splitlines())
    compact = re.sub(r"\n{3,}", "\n\n", compact)
    if not compact.startswith("Apache License") or "Version 2.0, January 2004" not in compact or len(compact) <= 9000:
        raise SystemExit(f"Invalid Apache LICENSE for androidx.core:core:{version}")
    return compact


def _sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


REQUIRED_REPORT_MARKERS = (
    "Version 2.0, January 2004",
    "GNU GENERAL PUBLIC LICENSE",
    "Version 3",
    "Version 2",
    "CPython 3.12.11",
    "OpenSSL 3.5.2",
    "QuickJS 2025-04-26",
    "libffi-3.4.7",
    "certifi-2026.11.20",
    "sqlite-version-3.50.4",
    "mutagen-release-1.47.0",
    "pycryptodomex-3.23.0",
    "yt_dlp-2026.11.23",
    "yt_dlp_ejs-0.8.0",
)


def verify_native_compliance(manifest_path: Path, engine_dir: Path, sources_lock_path: Path, sources_dir: Path, plan_path: Path, report: str):
    errors = []
    if not manifest_path.is_file():
        errors.append(f"Missing runtime manifest: {manifest_path}")
        return errors, {}
    manifest = json.loads(manifest_path.read_text("utf-8"))
    evidence = android / "native-runtime/linux-evidence.json"
    if manifest.get("rebuilt_from_source") is not True:
        errors.append("Native runtime not rebuilt from source")
    if not evidence.is_file() or _sha256(evidence) != manifest.get("evidence_sha256"):
        errors.append("Native build evidence mismatch")
    elif json.loads(evidence.read_bytes()).get("identical_builds") != 2:
        errors.append("Missing independent native build comparison")
    if manifest.get("schema_version") != 1:
        errors.append(f"Invalid runtime manifest schema_version: {manifest.get('schema_version')!r}")
    for abi in ("arm64-v8a", "armeabi-v7a", "x86", "x86_64"):
        abi_entry = (manifest.get("abis") or {}).get(abi)
        if not isinstance(abi_entry, dict):
            errors.append(f"Missing ABI {abi} in runtime manifest")
            continue
        for name in ("libpython.so", "libpython.zip.so", "libqjs.so"):
            spec = abi_entry.get(name)
            path = engine_dir / "jni" / abi / name
            if not isinstance(spec, dict) or not path.is_file():
                errors.append(f"Missing native binary or manifest entry: {abi}/{name}")
                continue
            if path.stat().st_size != spec.get("bytes") or _sha256(path) != spec.get("sha256"):
                errors.append(f"Native binary mismatch: {abi}/{name}")

    if not sources_lock_path.is_file():
        errors.append(f"Missing native sources lock: {sources_lock_path}")
    else:
        lock = json.loads(sources_lock_path.read_text("utf-8"))
        if not lock:
            errors.append("Empty native sources lock")
        for filename, entry in sorted(lock.items()):
            arc = sources_dir / filename
            if not arc.is_file():
                errors.append(f"Missing source archive: {filename}")
                continue
            if _sha256(arc) != entry.get("sha256"):
                errors.append(f"Source archive SHA-256 mismatch: {filename}")

    if not plan_path.is_file():
        errors.append(f"Missing source release plan: {plan_path}")
        plan = {}
    else:
        plan = json.loads(plan_path.read_text("utf-8"))
        if plan.get("schema_version") != 1:
            errors.append(f"Invalid source release plan schema_version: {plan.get('schema_version')!r}")
        if plan.get("runtime_version") != manifest.get("runtime_version"):
            errors.append(
                f"Runtime version mismatch: manifest={manifest.get('runtime_version')!r} "
                f"plan={plan.get('runtime_version')!r}"
            )
        if not isinstance(plan.get("public_release_gaps"), list):
            errors.append("Missing or invalid explicit public_release_gaps list")
        if sources_lock_path.is_file():
            if plan.get("archive_count") != len(lock):
                errors.append("Source archive count differs from release plan")
            total = sum((sources_dir / name).stat().st_size for name in lock if (sources_dir / name).is_file())
            if plan.get("archive_total_bytes") != total:
                errors.append("Source archive byte count differs from release plan")
        repo_url = plan.get("repository_url", "")
        if not isinstance(repo_url, str) or not repo_url.startswith("https://"):
            errors.append("Missing valid repository_url in source release plan")
        elif repo_url not in report:
            errors.append(f"Source availability URL missing from license report: {repo_url}")

    for marker in REQUIRED_REPORT_MARKERS:
        if marker not in report:
            errors.append(f"Missing required license/component notice marker: {marker}")

    return errors, plan


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--draft", action="store_true", help="Mark unresolved entries for internal draft builds only")
    parser.add_argument(
        "--internal-candidate",
        action="store_true",
        help="Verify all checkable licenses/checksums for local internal Release candidate while keeping public release blocked",
    )
    parser.add_argument("--inventory", type=Path, default=INVENTORY)
    parser.add_argument("--engine-dir", type=Path, default=android / "build/generated/webEngine")
    parser.add_argument("--manifest", type=Path, default=android / "native-runtime/manifest.json")
    parser.add_argument("--sources-lock", type=Path, default=android / "licenses/native-sources.json")
    parser.add_argument("--sources-dir", type=Path, default=android.parent / "build/android-0.1.0-beta.1/native-review")
    parser.add_argument("--source-plan", type=Path, default=android / "licenses/source-release-plan.json")
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--lite", action="store_true", help="Engine-free build")
    parser.add_argument("--stage-release", action="store_true",
                        help="Prepare final notices for private release staging. No public upload claim.")
    args = parser.parse_args()
    if args.stage_release and (args.internal_candidate or args.draft):
        raise SystemExit("Conflicting release modes")
    if args.lite and args.out.resolve() == OUT.resolve():
        raise SystemExit("Lite needs a separate notice output")

    if args.draft and args.internal_candidate:
        raise SystemExit("Cannot combine --draft and --internal-candidate")

    coords = args.inventory.read_text(encoding="utf-8").splitlines()
    if not coords or coords != sorted(set(coords)):
        raise SystemExit("Invalid runtimeInventory output")
    apache = load_apache_text(coords)

    evidence = json.loads((android / "licenses/pom-evidence.json").read_text("utf8"))
    groups = {}
    embedded_paths = set()
    unresolved = []
    for coord in coords:
        g, a, v = coord.split(":")
        def find_poms(group, artifact, version):
            local_dir = android.parent / ".tmp/android-poms" / group.replace(".", "/") / artifact / version
            return list((cache / group / artifact / version).glob("*/*.pom")) + list(local_dir.glob("*.pom"))

        lic_names = []
        seen_poms = set()
        queue = find_poms(g, a, v)
        while queue:
            p = queue.pop(0)
            if p in seen_poms:
                continue
            seen_poms.add(p)
            root = ET.parse(p).getroot()
            for item in root.findall("./{*}licenses/{*}license"):
                name = " ".join(item.findtext("{*}name", "").split())
                if name:
                    lic_names.append(name)
            if not lic_names:
                pg, pa, pv = (root.findtext("./{*}parent/{*}" + f) for f in ("groupId", "artifactId", "version"))
                if pg and pa and pv:
                    queue.extend(find_poms(pg, pa, pv))
        embedded_apache = False
        art_dir = cache / g / a / v
        for art in list(art_dir.glob("*/*.aar")) + list(art_dir.glob("*/*.jar")):
            if art.name.endswith(("-sources.jar", "-javadoc.jar")):
                continue
            with zipfile.ZipFile(art) as z:
                for n in z.namelist():
                    low = n.lower()
                    if low.startswith("meta-inf/") and ("license" in low or "notice" in low) and low.endswith((".txt", ".md")):
                        embedded_paths.add(f"{coord}: META-INF/{n[9:]}")

                        if low.endswith("/license.txt"):
                            text = z.read(n).decode("utf8", "replace")
                            embedded_apache |= text.split() == apache.split()
        if not lic_names and embedded_apache:
            lic_names.append("Apache License 2.0 [META-INF/LICENSE.txt]")
        if not lic_names and coord in evidence:
            lic_names.append(evidence[coord]["license"])
        joined = ", ".join(sorted(set(lic_names)))
        mit = (
            (coord in {"com.materialkolor:material-color-utilities:4.1.1",
                       "com.materialkolor:material-color-utilities-android:4.1.1"} and joined == "The MIT License")
            or (g == "io.github.alexzhirkevich" and joined == "MIT" and a in {
                "compottie", "compottie-android", "compottie-core", "compottie-core-android",
                "keight", "keight-android", "keight-core", "keight-core-android",
            })
        )
        bsd = (coord == "androidx.datastore:datastore-preferences-external-protobuf:1.2.0" and joined == "BSD-3-Clause")
        if not mit and not bsd and ("Apache" not in joined or "2.0" not in joined):
            unresolved.append((coord, joined))
        holder = COPYRIGHT.get(g, "The Android Open Source Project / AndroidX contributors" if g.startswith("androidx.") else g)
        groups.setdefault(holder, []).append(f"{coord} ({joined or '待核对 POM'})")

    plan_obj = {}
    plan_notice = ""
    if args.source_plan.is_file():
        plan_obj = json.loads(args.source_plan.read_text("utf-8"))
        plan_notice = plan_obj.get("source_availability_notice", "")

    parts = [
        "微光下载器（Luma Downloader）Android 端第三方组件许可证正文与声明",
        "",
        "本应用主体代码遵循 GPL-3.0-or-later 开源许可证。以下按本地 POM 或组件内嵌原文列出组件许可，Apache License 2.0 正文仅适用于采用该许可的组件。",
        f"运行时依赖坐标总数（releaseRuntimeClasspath）：{len(coords)}。未确认条目数：{len(unresolved)}。",
        "",
        "一、Apache License 2.0 全文",
        "=" * 72,
        apache,
        "",
        "二、运行时组件版权归属与模块清单",
        "=" * 72,
    ]
    for holder, items in sorted(groups.items()):
        parts.append("")
        parts.append(f"[{holder}]（{len(items)} 个坐标）")
        parts.extend("  - " + item for item in items)
    parts += [
        "",
        "三、依赖归档内的 META-INF 许可/NOTICE 条目索引",
        "=" * 72,
    ]
    parts.extend("  - " + p for p in sorted(embedded_paths))
    parts.append("")

    parts.extend(["MaterialKolor 4.1.1 | https://github.com/jordond/MaterialKolor/blob/4.1.1/LICENSE",
                  (android / "licenses/MaterialKolor-4.1.1.txt").read_text("utf8")])
    if args.lite:
        parts.extend(["四、精简版说明", "本包不含独立 Python 解析引擎及其运行库或 QuickJS。AndroidX、DataStore 与 Glasmio 的界面和存储组件保留。",
                      (android.parent / "third_party/license_texts/GPL-3.0-only.txt").read_text("utf8")])
    else:
        engine = args.engine_dir
        parts.extend(["四、独立打包的解析引擎与原生运行库", "=" * 72,
                      "Luma NDK r3 | Linux NDK 28.2.13676358 | API 29",
                      "libpython.so, libpython.zip.so, libqjs.so"])
        if plan_notice:
            parts.append(plan_notice)
        else:
            parts.append("原生依赖许可及对应源代码材料待复核。")
        libraries = {}
        for abi in ("arm64-v8a", "armeabi-v7a", "x86", "x86_64"):
            with zipfile.ZipFile(engine / "jni" / abi / "libpython.zip.so") as runtime:
                for name in runtime.namelist():
                    if re.search(r"\.so(?:\.\d+)*$", name):
                        libraries.setdefault(name, []).append(abi)
        if not libraries:
            raise SystemExit("Missing native inventory")
        for name, abis in sorted(libraries.items()):
            parts.append(f"  - {name} ({', '.join(abis) if len(abis) < 4 else 'all ABI'})")
        with zipfile.ZipFile(engine / "assets/extractor.pyz") as app:
            for dist in ("yt_dlp-2026.11.23", "yt_dlp_ejs-0.8.0"):
                parts.extend([dist, app.read(dist + ".dist-info/licenses/LICENSE").decode("utf8")])
        texts = android.parent / "third_party/license_texts"
        python_license, marker, _ = (texts / "CPython-LICENSE.txt").read_text("utf8").partition(
            "Additional Conditions for this Windows binary build")
        if not marker:
            raise SystemExit("Recheck CPython license boundary")
        parts.extend([
            "CPython 3.12.11 | https://github.com/python/cpython/blob/v3.12.11/LICENSE",
            python_license.rstrip(),
            "OpenSSL 3.5.2 | https://github.com/openssl/openssl/blob/openssl-3.5.2/LICENSE.txt",
            "Apache License 2.0（见第一节）",
            (texts / "GPL-3.0-only.txt").read_text("utf8"),
            "五、原生运行库和 Python 扩展声明（本地源码构建）",
            (android / "licenses/native-notices.txt").read_text("utf8"),
        ])
    if args.draft:
        parts.insert(0, "INTERNAL DRAFT | 内部候选，许可正文或归属尚未核齐，禁止分发")
    elif args.lite and args.internal_candidate:
        parts.insert(0, "INTERNAL RELEASE CANDIDATE | 精简版 · 仅供内部核验，未公开发布")
    elif args.internal_candidate:
        parts.insert(0, "INTERNAL RELEASE CANDIDATE | 内部候选（已通过可核验许可与摘要检查；未公开发行）")
        parts.insert(2, "项目发布页 " + plan_obj.get("repository_url", "") + "/releases")
    if not args.draft and not args.internal_candidate:
        notice = plan_obj.get("release_notice", "")
        if (not plan_obj.get("repository_url") or not plan_obj.get("release_tag")
                or plan_obj["repository_url"] + "/releases/tag/" + plan_obj["release_tag"] not in notice
                or not plan_obj.get("expected_source_bundle_name")
                or plan_obj["expected_source_bundle_name"] not in notice):
            raise SystemExit("Missing corresponding source information")
        parts.insert(1, ("精简版" if args.lite else "完整版") + " · " + notice)
    report = "\n".join(parts).rstrip() + "\n"
    print(f"license_bundle: coords={len(coords)} unresolved={len(unresolved)} bytes={len(report.encode('utf-8'))} sha256={hashlib.sha256(report.encode('utf-8')).hexdigest()[:16]}")
    if not args.draft:
        if unresolved:
            raise SystemExit(f"Unresolved runtime license entries: {unresolved}")
        if args.lite:
            if "GPL" not in report or "Version 2.0, January 2004" not in report:
                raise SystemExit("Incomplete Lite notices")
        else:
            compliance_errors, plan = verify_native_compliance(
                args.manifest, args.engine_dir, args.sources_lock, args.sources_dir, args.source_plan, report
            )
            if compliance_errors:
                raise SystemExit("Native compliance check failed:\n  - " + "\n  - ".join(compliance_errors))
        if not args.internal_candidate:
            gaps = plan_obj.get("public_release_gaps")
            if not isinstance(gaps, list):
                raise SystemExit("Missing public_release_gaps")
            if args.stage_release:
                # Only public availability can remain pending for private staging.
                pending = [gap for gap in gaps if not gap.startswith("source_availability_pending:")]
            else:
                pending = list(gaps)
                if plan_obj.get("github_release_uploaded") is not True:
                    pending.append("github_release_uploaded must be true before public release")
            if pending:
                raise SystemExit("Public release blocked by open compliance gaps:\n  - " + "\n  - ".join(pending))
    if args.check:
        if not args.out.is_file() or args.out.read_text(encoding="utf-8") != report:
            raise SystemExit("Bundled license text differs; run without --check to regenerate")
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
