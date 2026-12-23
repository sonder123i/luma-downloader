"""C29 independent acceptance for the merged C26-C28 portable package.

This script never modifies production code, existing tests, packages,
dependencies, docs or user data. It unpacks build/c29 into an isolated tree
under .tmp/c29, checks the archive and every file against SHA256SUMS.txt,
runs fifteen silent (offscreen-only) checks including a local loopback
download and a restart/reopen retry, then runs four targeted test modules
with the bundle's own Python and asserts every imported module really comes
from the unpacked package. Qt screenshots are grabbed offscreen by that same
bundled Qt and copied into .tmp/c29/shots/.

It deliberately does not call scripts.verify_portable.main(), does not open a
visible desktop, does not touch real %LOCALAPPDATA%\\LinkDownloadDesktop, and
does not use the network beyond a 127.0.0.1 fixture.

Usage::

    .\\.venv\\Scripts\\python.exe scripts\\check_c29_portable.py
"""

from __future__ import annotations

import functools
import hashlib
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build" / "c29"
TMP = ROOT / ".tmp" / "c29"
ZIP_PATH = BUILD / "LinkDownload-0.0.0-win64-portable.zip"
EXTRACTED = TMP / "extracted" / "解压 目录 空格"
SUITE = TMP / "suite"
SHOTS = TMP / "shots"
CHECKS = TMP / "runner"
REPORT = TMP / "report.md"
REPORT_JSON = TMP / "c29-report.json"
WINDOWS = "C:\\Windows"

TEST_MODULES = [
    "tests.test_qt_labels",
    "tests.test_video_directory_core",
    "tests.test_video_directory_ui",
    "tests.test_default_output_core",
    "tests.test_default_output_ui",
]
TEST_FILES = [
    "test_qt_labels.py",
    "test_video_directory_core.py",
    "test_video_directory_ui.py",
    "test_default_output_core.py",
    "test_default_output_ui.py",
    "test_audio_extract.py",
]
SHOT_NAMES = {
    "c26": ["question.png", "standard_buttons.png"],
    "c27": ["shallow_narrow_light.png", "shallow_narrow_dark.png",
            "deep_narrow_light.png", "deep_narrow_dark.png"],
    "c28": ["c28_shallow_narrow_light.png", "c28_shallow_narrow_dark.png",
            "c28_deep_narrow_light.png", "c28_deep_narrow_dark.png"],
}

RESULTS: list[dict] = []
FAILURES: list[str] = []
SKIPS: list[str] = []


def emit(status, name, detail=""):
    line = f"[{status}] {name}" + (f" - {detail}" if detail else "")
    print(line, flush=True)
    RESULTS.append({"status": status, "name": name, "detail": detail})
    if status == "FAIL":
        FAILURES.append(name)
    elif status == "SKIP":
        SKIPS.append(name)


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def clean_env(**extra):
    environment = {
        "SystemRoot": WINDOWS,
        "WINDIR": WINDOWS,
        "TEMP": tempfile.gettempdir(),
        "TMP": tempfile.gettempdir(),
        "PATH": f"{WINDOWS}\\system32;{WINDOWS}",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "NO_PROXY": "127.0.0.1,localhost",
        "no_proxy": "127.0.0.1,localhost",
        "QT_QPA_PLATFORM": "offscreen",
    }
    if "USERPROFILE" in os.environ:
        environment["USERPROFILE"] = os.environ["USERPROFILE"]
    environment.update(extra)
    return environment


def run(command, *, env=None, cwd=None, timeout=300, input_text=None):
    environment = dict(env) if env is not None else clean_env()
    return subprocess.run(
        [str(part) for part in command],
        cwd=str(cwd) if cwd else None,
        env=environment,
        input=input_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="backslashreplace",
        timeout=timeout,
    )


def python_utf8(executable, *arguments):
    return [str(executable), "-X", "utf8", *(str(item) for item in arguments)]


def make_junction(link, target):
    completed = run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                    env=dict(os.environ, PATH=f"{WINDOWS}\\system32;{WINDOWS}"))
    if completed.returncode:
        raise RuntimeError((completed.stderr or completed.stdout).strip()[:300])


def snapshot_appdata():
    base = Path(os.environ.get("LOCALAPPDATA", "")) / "LinkDownloadDesktop"
    if not base.exists():
        return None
    return {
        path.relative_to(base).as_posix(): (path.stat().st_mtime_ns, path.stat().st_size)
        for path in base.rglob("*") if path.is_file()
    }


def png_size(path):
    data = Path(path).read_bytes()
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def build_record():
    log = (TMP / "build.log").read_text(encoding="utf-8")
    start = log.find("{")
    if start < 0:
        raise ValueError("build log has no JSON result")
    return json.loads(log[start:])


def collect_files(root):
    return {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}


def check_archive():
    if not ZIP_PATH.is_file():
        raise SystemExit(f"missing archive: {ZIP_PATH}")
    digest = sha256(ZIP_PATH)
    size = ZIP_PATH.stat().st_size
    problems = []
    record = build_record()
    if record.get("sha256") != digest:
        problems.append(f"build log sha256 {record.get('sha256')}")
    if record.get("bytes") != size:
        problems.append(f"build log bytes {record.get('bytes')}")
    if record.get("files") != 5523:
        problems.append(f"build log files {record.get('files')}")
    if problems:
        emit("FAIL", "01 package archive", "; ".join(problems))
    else:
        emit("PASS", "01 package archive",
             f"{ZIP_PATH.name}, {size} bytes, sha256 {digest}, build log agrees")
    return digest, size


def extract_archive():
    if EXTRACTED.exists():
        shutil.rmtree(EXTRACTED)
    EXTRACTED.mkdir(parents=True)
    with zipfile.ZipFile(ZIP_PATH) as archive:
        archive.extractall(EXTRACTED)
    tops = list(EXTRACTED.iterdir())
    if len(tops) != 1 or not tops[0].is_dir():
        raise SystemExit(f"ZIP must contain one root folder, found {tops}")
    root = tops[0]
    longest = max((len(str(path)) for path in root.rglob("*")), default=0)
    text = str(root)
    if " " not in text or not any("\u4e00" <= char <= "\u9fff" for char in text):
        emit("FAIL", "02 extraction path", f"expected spaces and Chinese, got {root}")
    elif longest >= 260:
        emit("FAIL", "02 extraction path", f"longest path {longest} >= 260")
    else:
        emit("PASS", "02 extraction path", f"{root} (longest {longest} chars)")
    return root


def check_sums(root):
    sums = root / "SHA256SUMS.txt"
    lines = [line for line in sums.read_text(encoding="utf-8").splitlines() if line.strip()]
    listed = []
    bad = []
    for line in lines:
        digest, _, relative = line.partition("  ")
        listed.append(relative)
        path = root / relative
        if not path.is_file() or sha256(path) != digest:
            bad.append(relative)
    actual = collect_files(root)
    missing = sorted(actual - set(listed) - {"SHA256SUMS.txt"})
    extra = sorted(set(listed) - actual)
    duplicates = len(listed) - len(set(listed))
    problems = []
    if bad:
        problems.append(f"{len(bad)} hash mismatch: {bad[:4]}")
    if missing:
        problems.append(f"files not listed: {missing[:4]}")
    if extra:
        problems.append(f"listed but absent: {extra[:4]}")
    if duplicates:
        problems.append(f"{duplicates} duplicate entries")
    if problems:
        emit("FAIL", "03 SHA256SUMS.txt", "; ".join(problems))
    else:
        emit("PASS", "03 SHA256SUMS.txt",
             f"{len(lines)} entries cover every file byte-for-byte")


def check_manifest(root):
    import time as timemod
    build = json.loads((root / "build-info.json").read_text(encoding="utf-8"))
    lines = [line for line in (root / "SHA256SUMS.txt").read_text(
        encoding="utf-8").splitlines() if line.strip()]
    expected_version = "0.0.0"
    for line in (ROOT / "pyproject.toml").read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("version ="):
            expected_version = line.split("=", 1)[1].strip().strip('"')
            break
    packages = {name.lower().replace("_", "-"): version
                for name, version in (build.get("packages") or {}).items()}
    problems = []
    if build.get("version") != expected_version:
        problems.append(f"version {build.get('version')} (source {expected_version})")
    if build.get("target") != "windows-x64" or build.get("format") != "portable-zip":
        problems.append(f"target/format {build.get('target')}/{build.get('format')}")
    if build.get("entry") != "启动链接下载.cmd":
        problems.append(f"entry {build.get('entry')}")
    python = build.get("python") or {}
    if python.get("version") != "3.12.16" or python.get("actual") != "3.12.16":
        problems.append(f"python {python.get('version')}/{python.get('actual')}")
    if not str((build.get("qt") or {}).get("pyside6") or "").startswith("6.12."):
        problems.append(f"pyside6 {(build.get('qt') or {}).get('pyside6')}")
    for name in ("pyside6-essentials", "yt-dlp", "yt-dlp-ejs"):
        if name not in packages:
            problems.append(f"package {name} missing")
    if not any(engine.get("file") == "pan-engine.exe" for engine in build.get("engines") or []):
        problems.append("pan-engine.exe missing from engines")
    created = str(build.get("created_utc", ""))
    try:
        timemod.strptime(created, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        problems.append(f"created_utc not ISO UTC: {created!r}")
    if len(lines) < 5_000:
        problems.append(f"only {len(lines)} manifest entries")
    locks = build.get("locks") or {}
    for name, path in (("engines.lock.json", ROOT / "engines.lock.json"),
                       ("uv.lock", ROOT / "uv.lock"),
                       ("pyproject.toml", ROOT / "pyproject.toml"),
                       (".python-version", ROOT / ".python-version")):
        if locks.get(name) != sha256(path):
            problems.append(f"{name} lock hash differs from checkout")
    engine_problems = []
    for engine in build.get("engines") or []:
        path = root / ".tools" / "bin" / engine["file"]
        if not path.is_file() or sha256(path) != engine["sha256"]:
            engine_problems.append(engine["file"])
    if engine_problems:
        problems.append(f"engine hashes differ: {engine_problems[:4]}")
    if problems:
        emit("FAIL", "04 bundle manifest", "; ".join(problems[:6]))
    else:
        emit("PASS", "04 bundle manifest",
             f"{build['product']} {build['version']} win-x64, CPython {python['actual']}, "
             f"PySide6 {build['qt']['pyside6']}, {len(lines)} SHA-256 entries, "
             f"{len(build.get('engines') or [])} engine records")


def check_layout(root):
    failures = []
    package = root / "link_downloader"
    for name in ("__init__.py", "__main__.py", "worker.py", "download_job.py",
                 "pan_engine.py", "video_queue.py", "history.py",
                 "ui/qt_labels.py", "settings_page.py"):
        if not (package / name).is_file():
            failures.append(f"link_downloader/{name}")
    python = root / "runtime" / "python"
    for name in ("python.exe", "pythonw.exe", "python312.dll"):
        if not (python / name).is_file():
            failures.append(f"runtime/python/{name}")
    if (python / "pyvenv.cfg").exists():
        failures.append("runtime/python/pyvenv.cfg must not exist")
    site = python / "Lib" / "site-packages"
    for name in ("PySide6", "yt_dlp", "shiboken6", "curl_cffi"):
        if not (site / name).is_dir():
            failures.append(f"site-packages/{name}")
    platform = site / "PySide6" / "plugins" / "platforms" / "qwindows.dll"
    if not platform.is_file():
        failures.append("PySide6/plugins/platforms/qwindows.dll")
    bin_dir = root / ".tools" / "bin"
    lock = json.loads((root / "engines.lock.json").read_text(encoding="utf-8"))
    engines = {"ffmpeg.exe", "ffprobe.exe", "deno.exe", "pan-engine.exe"}
    for archive in lock:
        engines.update(Path(member).name for member in archive["members"])
    for name in sorted(engines):
        if not (bin_dir / name).is_file():
            failures.append(f".tools/bin/{name}")
    for name in ("启动链接下载.cmd", "启动诊断.cmd", "使用说明.txt", "build-info.json",
                 "SHA256SUMS.txt", "engines.lock.json"):
        if not (root / name).is_file():
            failures.append(name)

    source = ROOT / "link_downloader"
    bundle_files = {
        path.relative_to(package).as_posix(): sha256(path)
        for path in package.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
    }
    source_files = {
        path.relative_to(source).as_posix(): sha256(path)
        for path in source.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
    }
    if bundle_files != source_files:
        differing = sorted(set(bundle_files) ^ set(source_files)
                           | {name for name in set(bundle_files) & set(source_files)
                              if bundle_files[name] != source_files[name]})
        failures.append(f"bundle package differs from checkout: {differing[:4]}")

    if failures:
        emit("FAIL", "05 bundle layout", ", ".join(failures[:8]))
    else:
        emit("PASS", "05 bundle layout",
             f"package, embedded CPython, Qt plugins, engines; "
             f"{len(bundle_files)} link_downloader files identical to the checkout")


def check_no_host_paths(root):
    site = root / "runtime" / "python" / "Lib" / "site-packages"
    leaks = []
    for launcher in ("启动链接下载.cmd", "启动诊断.cmd"):
        text = (root / launcher).read_text(encoding="utf-8", errors="replace")
        if "E:\\" in text or str(ROOT) in text:
            leaks.append(launcher)
    for pth in site.glob("*.pth"):
        text = pth.read_text(encoding="utf-8", errors="replace")
        if "E:\\" in text:
            leaks.append(pth.name)
    if leaks:
        emit("FAIL", "06 no host paths", ", ".join(leaks))
    else:
        emit("PASS", "06 no host paths", "launchers and .pth files are relocation-safe")


def check_no_user_data(root):
    forbidden_names = {
        "linkdownloaddesktop", "video-tasks.json", "video-tasks.lock",
        "history.sqlite3", "history.sqlite3-wal", "history.sqlite3-shm",
        "tasks.json", "tasks.json.tmp", "accounts.json", "accounts.dat",
        "cookies.txt", "cookies.sqlite",
    }
    forbidden_suffixes = (".pandl", ".part", ".ytdl", ".download")
    hits = []
    for path in root.rglob("*"):
        name = path.name.lower()
        if name in forbidden_names or name.endswith(forbidden_suffixes):
            hits.append(path.relative_to(root).as_posix())
        elif any(part.lower() == "linkdownloaddesktop" for part in path.parts):
            hits.append(path.relative_to(root).as_posix())
    if hits:
        emit("FAIL", "07 no accounts/user data/downloads", ", ".join(hits[:8]))
    else:
        emit("PASS", "07 no accounts/user data/downloads",
             "no accounts.dat/accounts.json, AppData tree, SQLite WAL/SHM, "
             "task records or partial downloads")


def check_runtime(root):
    python = root / "runtime" / "python" / "python.exe"
    code = (
        "import json,sys,os\n"
        "from PySide6.QtCore import QLibraryInfo,qVersion\n"
        "import yt_dlp\n"
        "print(json.dumps({'version':sys.version.split()[0],'prefix':sys.prefix,"
        "'base':sys.base_prefix,'qt':qVersion(),"
        "'plugins':QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath),"
        "'ytdlp':yt_dlp.version.__version__,'executable':sys.executable,"
        "'env_pythonpath':os.environ.get('PYTHONPATH',''),"
        "'env_pythonhome':os.environ.get('PYTHONHOME','')}))\n"
    )
    completed = run(python_utf8(python, "-c", code), cwd=root)
    if completed.returncode:
        emit("FAIL", "08 bundled CPython", (completed.stderr or completed.stdout)[-300:])
        return
    data = json.loads(completed.stdout.strip().splitlines()[-1])
    problems = []
    if data["version"] != "3.12.16":
        problems.append(f"python {data['version']}")
    if Path(data["prefix"]).resolve() != (root / "runtime" / "python").resolve():
        problems.append(f"prefix {data['prefix']}")
    if data["env_pythonpath"] or data["env_pythonhome"]:
        problems.append("environment leaked PYTHONPATH/PYTHONHOME")
    if Path(data["executable"]).name != "python.exe":
        problems.append(f"executable {data['executable']}")
    if problems:
        emit("FAIL", "08 bundled CPython", "; ".join(problems))
    else:
        emit("PASS", "08 bundled CPython",
             f"{data['version']} from runtime/python, PySide6/Qt {data['qt']}, "
             f"yt-dlp {data['ytdlp']}")

    plugins = Path(data["plugins"])
    platform = plugins / "platforms" / "qwindows.dll"
    if platform.is_file() and str(platform).lower().startswith(str(root).lower()):
        emit("PASS", "09 Qt plugins", f"qwindows.dll under {plugins}")
    else:
        emit("FAIL", "09 Qt plugins", f"qwindows.dll not found under {plugins}")


def check_import_origin(root):
    python = root / "runtime" / "python" / "python.exe"
    code = (
        "import json,sys\n"
        "import link_downloader\n"
        "from link_downloader import history,link_input,pan_engine,settings\n"
        "from link_downloader.ui import qt_labels\n"
        "print(json.dumps({'file':link_downloader.__file__,'prefix':sys.prefix,"
        "'label':getattr(link_input,'PROVIDER_LABELS',{}).get('pan123'),"
        "'provider':getattr(pan_engine,'PROVIDERS',{}).get('pan123'),"
        "'sources':list(getattr(history,'SOURCES',[])),"
        "'video_download_dir':settings.DEFAULTS.get('video_download_dir'),"
        "'video_default_output':settings.DEFAULTS.get('video_default_output'),"
        "'qt_labels':callable(getattr(qt_labels,'install_qt_labels',None))}))\n"
    )
    completed = run(python_utf8(python, "-c", code), cwd=root)
    if completed.returncode:
        emit("FAIL", "10 bundled app import (C26-C28)", (completed.stderr or completed.stdout)[-300:])
        return
    data = json.loads(completed.stdout.strip().splitlines()[-1])
    source = Path(data["file"]).resolve()
    problems = []
    try:
        source.relative_to(root.resolve())
    except ValueError:
        problems.append(f"link_downloader imported from {source}")
    if Path(data["prefix"]).resolve() != (root / "runtime" / "python").resolve():
        problems.append(f"sys.prefix {data['prefix']}")
    if data.get("label") != "123云盘":
        problems.append(f"provider label {data.get('label')}")
    if data.get("provider") != "123云盘":
        problems.append(f"provider registry {data.get('provider')}")
    if "pan123" not in (data.get("sources") or []):
        problems.append(f"history sources {data.get('sources')}")
    if data.get("video_download_dir") != "":
        problems.append(f"C27 default video dir {data.get('video_download_dir')!r}")
    if data.get("video_default_output") != "video":
        problems.append(f"C28 default output {data.get('video_default_output')!r}")
    if not data.get("qt_labels"):
        problems.append("C26 install_qt_labels missing")
    if problems:
        emit("FAIL", "10 bundled app import (C26-C28)", "; ".join(problems))
    else:
        emit("PASS", "10 bundled app import (C26-C28)",
             f"link_downloader from {source}; pan123 present; C26 qt labels, "
             "C27 empty video dir, C28 video default")


def check_engines(root):
    bin_dir = root / ".tools" / "bin"
    failures = 0
    details = []
    for name, arguments in (("ffmpeg.exe", ("-version",)), ("ffprobe.exe", ("-version",)),
                            ("deno.exe", ("--version",))):
        completed = run([bin_dir / name, *arguments])
        if completed.returncode:
            failures += 1
            emit("FAIL", name, completed.stderr.strip()[:160])
        else:
            line = completed.stdout.strip().splitlines()[0][:120]
            details.append(line)
    if not failures:
        emit("PASS", "11 bundled engines", "; ".join(details))

    with tempfile.TemporaryDirectory(prefix="c29-pan-") as directory:
        work = Path(directory)
        requests = [
            {"id": 1, "method": "ping"},
            {"id": 2, "method": "detect",
             "params": {"text": "https://pan.baidu.com/s/1Portable https://pan.quark.cn/s/portable"}},
            {"id": 4, "method": "detect",
             "params": {"text": "https://www.123pan.com/s/K1-portable?pwd=4321"}},
            {"id": 3, "method": "shutdown"},
        ]
        completed = run(
            [bin_dir / "pan-engine.exe", "-data", work / "pan", "-download", work / "dl"],
            input_text="".join(json.dumps(item) + "\n" for item in requests), timeout=60,
        )
        frames = []
        for line in completed.stdout.splitlines():
            try:
                frames.append(json.loads(line))
            except ValueError:
                continue
        ready = next((frame for frame in frames if frame.get("event") == "ready"), None)
        replies = {frame.get("id"): frame.get("result") for frame in frames if "id" in frame}
        providers = {share["provider"] for share in (replies.get(2) or {}).get("shares", [])}
        shares123 = (replies.get(4) or {}).get("shares") or []
        share = shares123[0] if len(shares123) == 1 else {}
        problems = []
        if completed.returncode or not ready:
            problems.append((completed.stderr or completed.stdout)[-200:])
        if replies.get(1) != (ready or {}).get("data", {}).get("version"):
            problems.append("ping/version mismatch")
        if replies.get(3) is not True:
            problems.append("shutdown reply missing")
        if providers != {"baidu", "quark"}:
            problems.append(f"detect providers {providers}")
        if (share.get("provider") != "pan123" or share.get("id") != "K1-portable"
                or share.get("pwd") != "4321"
                or share.get("url") != "https://www.123pan.com/s/K1-portable"):
            problems.append(f"pan123 reply {replies.get(4)!r}"[:200])
        if problems:
            emit("FAIL", "12 pan-engine.exe", "; ".join(problems))
        else:
            emit("PASS", "12 pan-engine.exe",
                 f"version {ready['data']['version']}, ping/detect(+123)/shutdown over stdio")


def check_worker(root):
    python = root / "runtime" / "python" / "python.exe"
    completed = run(python_utf8(python, "-m", "link_downloader.worker"), cwd=root,
                    input_text="", timeout=60)
    frame = None
    for line in completed.stdout.splitlines():
        if line.strip():
            frame = json.loads(line)
            break
    if completed.returncode or not frame or frame.get("kind") != "ready" or not frame.get("pid"):
        emit("FAIL", "13 video worker entry", (completed.stderr or completed.stdout)[-200:])
    else:
        emit("PASS", "13 video worker entry",
             f"python.exe -m link_downloader.worker (pid {frame['pid']})")


class FixtureHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


def start_fixture(root):
    bin_dir = root / ".tools" / "bin"
    fixtures = TMP / "media" / "fixture"
    fixtures.mkdir(parents=True, exist_ok=True)
    sample = fixtures / "sample.mp4"
    completed = run([bin_dir / "ffmpeg.exe", "-v", "error", "-y", "-f", "lavfi", "-i",
                     "color=c=blue:s=64x64:r=10", "-t", "0.6", "-c:v", "mpeg4", sample])
    if completed.returncode or not sample.is_file():
        raise RuntimeError(f"fixture generation failed: {completed.stderr[-300:]}")
    handler = functools.partial(FixtureHandler, directory=str(fixtures))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, sample, f"http://127.0.0.1:{server.server_port}/{sample.name}"


def check_media(root, server, sample, url):
    python = root / "runtime" / "python" / "python.exe"
    state = TMP / "media" / "state"
    if state.exists():
        shutil.rmtree(state)
    data = state / "数据 目录"
    save = state / "下载 目录"
    data.mkdir(parents=True, exist_ok=True)
    save.mkdir(parents=True, exist_ok=True)
    report_path = state / "download-report.json"
    completed = run(python_utf8(python, CHECKS / "queue_reopen.py", "download", data, save,
                                report_path, url),
                    cwd=root, env=clean_env(PYTHONPATH=str(root)), timeout=300)
    if completed.returncode or not report_path.is_file():
        emit("FAIL", "14 queue download", (completed.stderr or completed.stdout)[-300:])
        return False
    report = json.loads(report_path.read_text(encoding="utf-8"))
    task = report["task"]
    problems = []
    if task.get("status") != "completed":
        problems.append(f"status {task.get('status')} {task.get('error', '')}")
    saved = Path(task.get("filePath") or "")
    if not saved.is_file():
        problems.append("no saved file")
    elif saved.read_bytes() != sample.read_bytes():
        problems.append("saved file differs from the fixture")
    if report["stage_leftovers"]:
        problems.append(f"stage leftovers {report['stage_leftovers']}")
    if problems:
        emit("FAIL", "14 queue download", "; ".join(problems))
        return False
    emit("PASS", "14 queue download",
         f"worker downloaded loopback fixture, saved {saved.name} "
         f"({saved.stat().st_size} bytes), no staging leftovers")
    return True


def check_reopen(root):
    python = root / "runtime" / "python" / "python.exe"
    state = TMP / "media" / "state"
    data = state / "数据 目录"
    save = state / "下载 目录"
    record = data / "video-tasks.json"
    if not record.is_file():
        emit("FAIL", "15 task record reopen", f"missing {record}")
        return
    payload = json.loads(record.read_text(encoding="utf-8"))
    if len(payload["tasks"]) != 1:
        emit("FAIL", "15 task record reopen", f"unexpected task count {len(payload['tasks'])}")
        return
    task = payload["tasks"][0]
    first_path = Path(task.get("filePath") or "")
    task.update(status="running", percent=None, phase="下载中…")
    task.pop("filePath", None)
    record.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    if first_path.is_file():
        first_path.unlink()
    report_path = state / "reopen-report.json"
    completed = run(python_utf8(python, CHECKS / "queue_reopen.py", "reopen", data, save,
                                report_path),
                    cwd=root, env=clean_env(PYTHONPATH=str(root)), timeout=300)
    if completed.returncode or not report_path.is_file():
        emit("FAIL", "15 task record reopen", (completed.stderr or completed.stdout)[-300:])
        return
    report = json.loads(report_path.read_text(encoding="utf-8"))
    problems = []
    if report.get("paused_after_load") != 1:
        problems.append(f"paused after load = {report.get('paused_after_load')}")
    if any(item["status"] != "paused" for item in report["before"].values()):
        problems.append(f"reopened statuses {[item['status'] for item in report['before'].values()]}")
    task = report["task"]
    if task.get("status") != "completed":
        problems.append(f"retry status {task.get('status')} {task.get('error', '')}")
    saved = Path(task.get("filePath") or "")
    if not saved.is_file():
        problems.append("retry produced no file")
    if problems:
        emit("FAIL", "15 task record reopen", "; ".join(problems))
    else:
        emit("PASS", "15 task record reopen",
             "interrupted task showed paused after restart and re-downloaded on retry")


def prepare_runner(root):
    if SUITE.exists():
        shutil.rmtree(SUITE)
    (SUITE / "tests").mkdir(parents=True)
    (SUITE / ".tmp").mkdir()
    for name in TEST_FILES:
        shutil.copy2(ROOT / "tests" / name, SUITE / "tests" / name)
    make_junction(SUITE / ".tools", root / ".tools")
    (SUITE / "run_tests.py").write_text(RUNNER_SOURCE, encoding="utf-8", newline="\n")


RUNNER_SOURCE = '''\
"""Run the four C29 target modules with the bundle's Python, offscreen only."""
import json
import sys
import unittest
from pathlib import Path

SUITE = Path(__file__).resolve().parent
BUNDLE = Path(sys.argv[1]).resolve()
REPORT = Path(sys.argv[2]).resolve()
MODULES = [
    "tests.test_qt_labels",
    "tests.test_video_directory_core",
    "tests.test_video_directory_ui",
    "tests.test_default_output_core",
    "tests.test_default_output_ui",
]
ORIGIN_ROOTS = ("link_downloader", "PySide6", "shiboken6", "yt_dlp")


def bad_origins():
    bad = []
    generated = (SUITE / "shibokensupport").resolve()
    for name, module in tuple(sys.modules.items()):
        if name.split(".")[0] not in ORIGIN_ROOTS:
            continue
        filename = getattr(module, "__file__", None)
        if not filename:
            continue
        path = Path(filename).resolve()
        # PySide6's shiboken bootstrap writes its support package next to the
        # running script; those generated helpers are not shipped application
        # modules and are expected to live outside the bundle.
        if name.startswith("PySide6.support.") or path.is_relative_to(generated):
            continue
        if not path.is_relative_to(BUNDLE):
            bad.append(f"{name}={path}")
    return sorted(bad)


def main():
    problems = []
    if Path.cwd().resolve() != SUITE:
        problems.append(f"cwd {Path.cwd()}")
    for entry in sys.path:
        if entry and Path(entry).resolve() == Path(r"%s"):
            problems.append("checkout on sys.path")

    entries = []
    loader = unittest.TestLoader()
    for module in MODULES:
        suite = loader.loadTestsFromName(module)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        entries.append({
            "module": module,
            "tests": result.testsRun,
            "failures": [str(item[0]) for item in result.failures],
            "errors": [str(item[0]) for item in result.errors],
            "skipped": [str(item[0]) for item in result.skipped],
            "success": result.wasSuccessful(),
        })
        problems.extend(f"{module} failed: {item}" for item in result.failures)
        problems.extend(f"{module} error: {item}" for item in result.errors)
        problems.extend(f"{module} skipped: {item}" for item in result.skipped)

    origins = {
        name: Path(sys.modules[name].__file__).resolve().as_posix()
        for name in ("link_downloader", "link_downloader.ui.qt_labels",
                     "link_downloader.settings", "PySide6", "PySide6.QtCore",
                     "PySide6.QtWidgets", "shiboken6", "yt_dlp")
        if name in sys.modules and getattr(sys.modules[name], "__file__", None)
    }
    bad = bad_origins()
    if bad:
        problems.append("modules outside bundle: " + ", ".join(bad[:5]))
    if Path.cwd().is_relative_to(BUNDLE):
        problems.append("runner cwd is inside the bundle")

    shots = {}
    for sub in ("c26", "c27", "c28"):
        folder = SUITE / ".tmp" / sub
        shots[sub] = sorted(path.name for path in folder.glob("*.png")) if folder.is_dir() else []

    report = {
        "modules": entries,
        "tests_run": sum(item["tests"] for item in entries),
        "origins": origins,
        "origin_bad": bad,
        "screenshots": shots,
        "problems": problems,
        "success": not problems,
        "python": sys.executable,
        "prefix": sys.prefix,
        "cwd": str(Path.cwd()),
    }
    REPORT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
''' % str(ROOT)


def check_tests(root):
    prepare_runner(root)
    python = root / "runtime" / "python" / "python.exe"
    report_path = TMP / "tests-report.json"
    completed = run(
        python_utf8(python, SUITE / "run_tests.py", root, report_path),
        cwd=SUITE, env=clean_env(PYTHONPATH=str(root)), timeout=900,
    )
    if not report_path.is_file():
        emit("FAIL", "bundled test suites", (completed.stderr or completed.stdout)[-500:])
        return None
    report = json.loads(report_path.read_text(encoding="utf-8"))
    for entry in report["modules"]:
        name = entry["module"].rsplit(".", 1)[-1]
        detail = f"{entry['tests']} tests"
        if entry["failures"] or entry["errors"] or entry["skipped"]:
            detail += (f", {len(entry['failures'])} failures, {len(entry['errors'])} errors, "
                       f"{len(entry['skipped'])} skipped")
            emit("FAIL", f"suite {name}", detail)
        else:
            emit("PASS", f"suite {name}", detail)
    origins = report.get("origins") or {}
    emit("PASS" if not report.get("origin_bad") else "FAIL", "module origin (bundle)",
         "; ".join(f"{key}={value}" for key, value in sorted(origins.items())) or "none")
    total = report.get("tests_run", 0)
    if total < 25:
        emit("FAIL", "targeted suites total", f"only {total} tests ran")
    elif not report.get("success"):
        emit("FAIL", "targeted suites total", "; ".join(report.get("problems") or [])[:400])
    else:
        emit("PASS", "targeted suites total",
             f"{total} tests, 0 failures, 0 errors, 0 skipped, modules from the extracted bundle")
    return report


def check_screenshots(report):
    if not report:
        emit("FAIL", "offscreen screenshots", "test report missing")
        return []
    produced = []
    problems = []
    for sub, names in SHOT_NAMES.items():
        folder = SUITE / ".tmp" / sub
        destination = SHOTS / sub
        destination.mkdir(parents=True, exist_ok=True)
        for name in names:
            source = folder / name
            if not source.is_file():
                problems.append(f"{sub}/{name} missing")
                continue
            size = png_size(source)
            if size is None or size[0] <= 0 or size[1] <= 0:
                problems.append(f"{sub}/{name} not a PNG")
                continue
            shutil.copy2(source, destination / name)
            produced.append({
                "path": (destination / name).relative_to(TMP).as_posix(),
                "width": size[0], "height": size[1],
                "bytes": source.stat().st_size,
            })
    if problems:
        emit("FAIL", "offscreen screenshots", "; ".join(problems))
    else:
        emit("PASS", "offscreen screenshots",
             f"{len(produced)} PNGs grabbed by the bundled offscreen Qt: "
             "Chinese confirmation dialog, C27 and C28 narrow settings")
    return produced


def check_integrity(root, tree_before, appdata_before):
    tree_after = collect_files(root)
    problems = []
    if tree_after != tree_before:
        problems.append(f"file set changed: +{sorted(tree_after - tree_before)[:3]} "
                        f"-{sorted(tree_before - tree_after)[:3]}")
    try:
        sums = root / "SHA256SUMS.txt"
        lines = [line for line in sums.read_text(encoding="utf-8").splitlines() if line.strip()]
        bad = []
        for line in lines:
            digest, _, relative = line.partition("  ")
            path = root / relative
            if not path.is_file() or sha256(path) != digest:
                bad.append(relative)
        if bad:
            problems.append(f"{len(bad)} files changed: {bad[:3]}")
    except Exception as error:  # noqa: BLE001
        problems.append(f"re-hash failed: {error}")
    appdata_after = snapshot_appdata()
    if appdata_before is None and appdata_after is None:
        appdata_note = "no %LOCALAPPDATA%\\LinkDownloadDesktop before or after"
    elif appdata_before == appdata_after:
        appdata_note = (f"{len(appdata_before or {})} files unchanged "
                        "(path/mtime/size metadata only; contents never read)")
    else:
        problems.append("real AppData metadata changed during the checks")
        appdata_note = "AppData changed"
    if problems:
        emit("FAIL", "final bundle and host unchanged", "; ".join(problems))
    else:
        emit("PASS", "final bundle and host unchanged",
             f"{len(tree_after)} files still match SHA256SUMS.txt; {appdata_note}")
    return appdata_after


def write_report(archive, root, tests_report, shots):
    lines = []
    lines.append("# C29 独立便携版打包验收\n")
    lines.append("## 结论\n")
    numbered = [item for item in RESULTS if item["name"][:2].isdigit()]
    numbered_pass = sum(1 for item in numbered if item["status"] == "PASS")
    lines.append(("**通过**" if not FAILURES else "**失败**") +
                 f"：15 项静默检查中 {numbered_pass}/15 通过，"
                 f"总计 {sum(1 for item in RESULTS if item['status'] == 'PASS')} 项 PASS，"
                 f"{len(FAILURES)} 项 FAIL，{len(SKIPS)} 项 SKIP。"
                 f"完整离屏验收，未启动真实窗口。\n")
    lines.append("## 命令\n")
    lines.append("```sh")
    lines.append(".venv/Scripts/python.exe -m scripts.build_portable "
                 "--out build/c29 "
                 "--verified-base build/portable/LinkDownload-0.0.0-win64-portable.zip")
    lines.append(".venv/Scripts/python.exe scripts/check_c29_portable.py")
    lines.append("```\n")
    lines.append("## 包与哈希\n")
    lines.append(f"- 包路径：`{ZIP_PATH}`")
    lines.append(f"- ZIP SHA256：`{archive[0]}`，{archive[1]} bytes")
    lines.append(f"- 解压路径：`{root}`")
    lines.append(f"- 构建日志：`.tmp/c29/build.log`\n")
    lines.append("## 15 项静默检查\n")
    lines.append("| 状态 | 检查 | 说明 |")
    lines.append("| --- | --- | --- |")
    for item in [entry for entry in RESULTS if entry["name"][:2].isdigit()]:
        detail = item["detail"].replace("|", "\\|")
        lines.append(f"| {item['status']} | {item['name']} | {detail} |")
    lines.append("")
    lines.append("## 终态不变量与包内测试\n")
    lines.append("| 状态 | 检查 | 说明 |")
    lines.append("| --- | --- | --- |")
    for item in [entry for entry in RESULTS if not entry["name"][:2].isdigit()]:
        detail = item["detail"].replace("|", "\\|")
        lines.append(f"| {item['status']} | {item['name']} | {detail} |")
    lines.append("")
    lines.append("## 包内测试与模块来源\n")
    if tests_report:
        lines.append(f"- 解释器：`{tests_report.get('python')}`")
        lines.append(f"- sys.prefix：`{tests_report.get('prefix')}`")
        lines.append(f"- 工作目录：`{tests_report.get('cwd')}`")
        lines.append("- 模块来源：")
        for key, value in sorted((tests_report.get("origins") or {}).items()):
            lines.append(f"  - `{key}` -> `{value}`")
        lines.append("")
        lines.append("| 模块 | 用例 | 失败 | 错误 | 跳过 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for entry in tests_report["modules"]:
            lines.append(f"| {entry['module']} | {entry['tests']} | "
                         f"{len(entry['failures'])} | {len(entry['errors'])} | "
                         f"{len(entry['skipped'])} |")
        lines.append("")
        lines.append("覆盖点：C26 中文标准按钮与默认按钮为“否”、C27 视频独立目录隔离与"
                     "跟随全局、C28 单视频默认输出重启后保持且批量仍按视频下载。\n")
    lines.append("## 截图\n")
    if shots:
        lines.append("| 文件 | 尺寸 | 字节 |")
        lines.append("| --- | --- | --- |")
        for shot in shots:
            lines.append(f"| `.tmp/c29/{shot['path']}` | {shot['width']}x{shot['height']} | "
                         f"{shot['bytes']} |")
        lines.append("")
    lines.append("<!-- VISUAL-CHECK -->\n")
    lines.append("## 边界与交接\n")
    lines.append("- 未运行完整 `scripts/verify_portable.py`，未启动真实窗口、系统通知、"
                 "剪贴板、外网账号或真实 AppData 写入。")
    lines.append("- 仅有 127.0.0.1 本地回环夹具下载；下载与重开均在 `.tmp/c29/media`。")
    lines.append("- 测试证据隔离在 `.tmp/c29/suite`，未覆写 `.tmp/c26`、`.tmp/c27`、"
                 "`.tmp/c28` 既有截图。")
    lines.append("- 产物：`build/c29/LinkDownload-0.0.0-win64-portable.zip` 与同名解压目录；"
                 "过程证据在 `.tmp/c29/`。")
    lines.append("")
    REPORT.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
        except (AttributeError, ValueError, OSError):
            pass
    TMP.mkdir(parents=True, exist_ok=True)
    CHECKS.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    started = time.time()
    appdata_before = snapshot_appdata()

    archive = check_archive()
    root = extract_archive()
    tree_before = collect_files(root)
    check_sums(root)
    check_manifest(root)
    check_layout(root)
    check_no_host_paths(root)
    check_no_user_data(root)
    check_runtime(root)
    check_import_origin(root)
    check_engines(root)
    check_worker(root)

    shutil.copy2(ROOT / "scripts" / "portable_checks" / "queue_reopen.py",
                 CHECKS / "queue_reopen.py")
    server, thread, sample, url = start_fixture(root)
    try:
        if check_media(root, server, sample, url):
            check_reopen(root)
        else:
            emit("SKIP", "15 task record reopen", "download did not complete")
    finally:
        server.shutdown()
        thread.join()
        server.server_close()

    tests_report = check_tests(root)
    shots = check_screenshots(tests_report)
    check_integrity(root, tree_before, appdata_before)

    write_report(archive, root, tests_report, shots)
    payload = {
        "zip": str(ZIP_PATH),
        "sha256": archive[0],
        "bytes": archive[1],
        "extracted_to": str(root),
        "results": RESULTS,
        "failures": FAILURES,
        "skipped": SKIPS,
        "tests": tests_report,
        "screenshots": shots,
        "seconds": round(time.time() - started, 1),
    }
    REPORT_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                           encoding="utf-8")
    print(f"\nReport: {REPORT}")
    print(f"JSON:   {REPORT_JSON}")
    if FAILURES:
        print(f"{len(FAILURES)} check(s) failed: {', '.join(FAILURES)}")
        return 1
    print(f"All C29 checks passed in {payload['seconds']}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
