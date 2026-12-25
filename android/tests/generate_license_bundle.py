"""Build or verify the APK-bundled third-party license text from the runtime inventory and cached artifacts."""
import argparse
import hashlib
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


def load_apache_text():
    aar = next((cache / "androidx.core/core/1.18.0").glob("*/core-1.18.0.aar"))
    with zipfile.ZipFile(aar) as z:
        raw = z.read("META-INF/androidx/core/core/LICENSE.txt").decode("utf-8").strip()
    compact = "\n".join(line.rstrip() for line in raw.splitlines())
    compact = re.sub(r"\n{3,}", "\n\n", compact)
    assert compact.startswith("Apache License") and "Version 2.0, January 2004" in compact
    assert len(compact) > 9000
    return compact


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    coords = INVENTORY.read_text(encoding="utf-8").splitlines()
    if not coords or coords != sorted(set(coords)):
        raise SystemExit("Invalid runtimeInventory output")
    apache = load_apache_text()

    groups = {}
    embedded_paths = set()
    non_apache = []
    for coord in coords:
        g, a, v = coord.split(":")
        poms = list((cache / g / a / v).glob("*/*.pom"))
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
        joined = ", ".join(sorted(set(lic_names)))
        if "Apache" not in joined:
            non_apache.append((coord, joined))
        holder = next((v for k, v in COPYRIGHT.items() if g == k), "The Android Open Source Project / AndroidX contributors")
        groups.setdefault(holder, []).append(f"{coord} ({joined})")

        art_dir = cache / g / a / v
        for art in list(art_dir.glob("*/*.aar")) + list(art_dir.glob("*/*.jar")):
            if art.name.endswith(("-sources.jar", "-javadoc.jar")):
                continue
            with zipfile.ZipFile(art) as z:
                for n in z.namelist():
                    low = n.lower()
                    if low.startswith("meta-inf/") and ("license" in low or "notice" in low) and low.endswith((".txt", ".md")):
                        embedded_paths.add(f"{coord}: META-INF/{n[9:]}")

    parts = [
        "微光下载器（Luma Downloader）Android 端第三方组件许可证正文与声明",
        "",
        "本应用主体代码遵循 GPL-3.0-or-later 开源许可证。以下第三方运行时组件按其各自声明的 Apache License 2.0 提供。",
        f"运行时依赖坐标总数（releaseRuntimeClasspath）：{len(coords)}。非 Apache-2.0 条目数：{len(non_apache)}。",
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
        "三、已随包附带的 META-INF 许可/NOTICE 条目索引",
        "=" * 72,
    ]
    parts.extend("  - " + p for p in sorted(embedded_paths))
    parts.append("")

    report = "\n".join(parts)
    print(f"license_bundle: coords={len(coords)} non_apache={len(non_apache)} bytes={len(report.encode('utf-8'))} sha256={hashlib.sha256(report.encode('utf-8')).hexdigest()[:16]}")
    if non_apache:
        raise SystemExit(f"Unexpected non-Apache runtime license entries: {non_apache}")
    if args.check:
        if not OUT.is_file() or OUT.read_text(encoding="utf-8") != report:
            raise SystemExit("Bundled license text differs; run without --check to regenerate")
    else:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(report, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
