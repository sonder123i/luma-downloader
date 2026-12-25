"""Inventory the exact Gradle runtime graph. Fetch only public POM metadata on explicit opt-in."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import re
import urllib.request
import xml.etree.ElementTree as ET

android = Path(__file__).resolve().parents[1]
cache = Path(os.environ.get("GRADLE_USER_HOME",Path.home()/".gradle"))/"caches/modules-2/files-2.1"
local = android.parent/".tmp/android-poms"


def pom_info(coord, fetch):
    group, artifact, version = coord.split(":")
    if not all(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*",x) for x in (group,artifact,version)):
        raise ValueError("Invalid module")
    repo = ("https://dl.google.com/dl/android/maven2/" if group.startswith("androidx.")
            else "https://repo.maven.apache.org/maven2/")
    path = "/".join([group.replace(".","/"),artifact,version,f"{artifact}-{version}.pom"])
    cached = list((cache/group/artifact/version).glob("*/*.pom"))
    target = cached[0] if len(cached)==1 else local/path
    if not target.exists() and fetch:
        try:
            with urllib.request.urlopen(repo+path, timeout=12) as response:
                data = response.read(1024*1024)
            ET.fromstring(data)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        except (OSError, ET.ParseError):
            pass
    names = []
    parent = None
    if target.is_file():
        pom = ET.parse(target).getroot()
        parent = tuple(pom.findtext("./{*}parent/{*}"+field)
                       for field in ("groupId", "artifactId", "version"))
        if pom.findtext("{*}artifactId") != artifact:
            raise ValueError("Unexpected artifact ID")
        for item in pom.findall("./{*}licenses/{*}license"):
            name = " ".join(item.findtext("{*}name","").split()).replace("|","/")
            if name:
                names.append(name)
    return repo+path, names, parent


def describe(coord, fetch):
    url, names, parent = pom_info(coord, fetch)
    source = ""
    if (not names and coord == "com.google.guava:listenablefuture:1.0"
            and parent == ("com.google.guava", "guava-parent", "26.0-android")):
        parent_url, names, _ = pom_info(":".join(parent), fetch)
        source = f"（继承自[父 POM]({parent_url})）"
    return f"| [{coord}]({url}) | {', '.join(names) or '待核对'}{source} |", bool(names)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fetch-missing", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    coords = (android/"build/reports/android-runtime.txt").read_text(encoding="utf8").splitlines()
    if not coords or coords!=sorted(set(coords)):
        raise SystemExit("Invalid runtimeInventory output")
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(lambda c: describe(c,args.fetch_missing), coords))
    report = "# Android A11 运行时依赖声明\n\n"
    report += "按 releaseRuntimeClasspath 的解析坐标列示，含传递依赖、BOM 和平台变体。名称取自对应 POM。"
    report += "不代表 R8 后实际打入包的文件清单，正式分发前还需核对许可证正文及 NOTICE。\n\n"
    report += "| 模块与版本 | POM 许可名称 |\n| --- | --- |\n"
    report += "".join(row+"\n" for row,_ in rows)
    out = android/"RUNTIME-NOTICES.md"
    missing = sum(not ok for _,ok in rows)
    print(f"modules={len(rows)} missing={missing}")
    if args.check:
        if out.read_text(encoding="utf8")!=report:
            raise SystemExit("Runtime notice inventory differs")
    elif not missing or not out.exists():
        out.write_text(report, encoding="utf8")
    if missing:
        raise SystemExit(3)


if __name__ == "__main__":
    main()
