"""Verify an unpacked portable bundle end to end on this machine.

The checks run with a deliberately minimal environment (no project virtualenv,
no PYTHONPATH/PYTHONHOME, no Python on PATH) from an extraction path that
contains both spaces and Chinese characters. Everything a test writes goes to
scratch directories outside the bundle; the bundle is hashed before and after.

Child Python processes are started with ``-X utf8`` plus ``PYTHONUTF8`` and
``PYTHONIOENCODING``, so their pipes are UTF-8 regardless of the machine's ANSI
code page and this script decodes them as UTF-8. For its own captured output it
aligns stdout/stderr with the attached console's output code page (PowerShell
decodes native commands with that code page), unless the user set
``PYTHONIOENCODING`` or enabled UTF-8 mode; the error handler is always relaxed
so an unrepresentable character becomes an escape instead of a crash.

Usage::

    .\\.venv\\Scripts\\python.exe scripts\\verify_portable.py \\
        --zip build\\portable\\LumaDownloader-0.0.0-win64-portable.zip

The default run stays compatible with packages built before the 123 cloud
drive existed: it checks the app import, engines, GUI, queue and launchers but
does not require ``pan123``.  Pass ``--expect-pan123`` for a package that must
ship 123 support; the run then fails if the bundled application, its tests or
the engine probe do not show it.  The existing ``{baidu, quark}`` detect
assertion is always kept.
"""

from __future__ import annotations

import argparse
import codecs
import functools
import http.server
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
CHECKS = ROOT / "scripts" / "portable_checks"
FAILURES = []
BLOCKED = []
MANIFEST_NAME = "SHA256SUMS.txt"
_DIGEST_LINE = re.compile(r"[0-9a-f]{64}")

WINDOWS = "C:\\Windows"


def console_output_codepage():
    """Return the output code page of the console this process is attached to.

    PowerShell decodes native-command output with ``[Console]::OutputEncoding``,
    which normally mirrors this value; ``0`` means no console is attached.
    """
    if os.name != "nt":
        return None
    try:
        import ctypes
        return ctypes.windll.kernel32.GetConsoleOutputCP() or None
    except (AttributeError, OSError):
        return None


def encoding_for_codepage(code_page):
    if not code_page:
        return None
    name = "utf-8" if code_page == 65001 else f"cp{code_page}"
    try:
        codecs.lookup(name)
    except LookupError:
        return None
    return name


def configure_stdio():
    """Make this verifier's own output match what its consumer decodes.

    On Windows a captured pipe gives Python the ANSI code page (GBK here) even
    when the console's output code page is UTF-8 (65001), so PowerShell decodes
    those bytes as UTF-8 and Chinese paths turn into replacement characters.
    When stdout/stderr are not a terminal, PowerShell is the likely consumer and
    the console code page is queryable, use that code page instead. The user's
    explicit ``PYTHONIOENCODING`` or UTF-8 mode wins; no console, an unknown
    code page or an unsupported encoding all fall back to the stream's current
    encoding. Only the error handler is always relaxed to ``backslashreplace``
    so an unrepresentable character can never raise ``UnicodeEncodeError``.
    """
    code_page = console_output_codepage()
    target = None
    if code_page and not os.environ.get("PYTHONIOENCODING") and not sys.flags.utf8_mode:
        target = encoding_for_codepage(code_page)
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        options = {"errors": "backslashreplace"}
        try:
            captured = not stream.isatty()
        except (AttributeError, OSError):
            captured = True
        if target and captured:
            options["encoding"] = target
        try:
            stream.reconfigure(**options)
        except (AttributeError, ValueError, OSError):
            pass


def emit(status, name, detail=""):
    print(f"[{status}] {name}" + (f" - {detail}" if detail else ""), flush=True)
    if status == "FAIL":
        FAILURES.append(name)
    elif status == "BLOCKED":
        BLOCKED.append(name)


def clean_env(**extra):
    env = {
        "SystemRoot": WINDOWS,
        "WINDIR": WINDOWS,
        "TEMP": tempfile.gettempdir(),
        "TMP": tempfile.gettempdir(),
        "PATH": f"{WINDOWS}\\system32;{WINDOWS}",
        "PYTHONNOUSERSITE": "1",
        # Never let a check write __pycache__ into the unpacked bundle.
        "PYTHONDONTWRITEBYTECODE": "1",
        # Every Python subprocess writes UTF-8 to its pipes regardless of the
        # machine's ANSI code page; run() decodes it as UTF-8 in turn.
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        # The machine may route traffic through a system proxy; keep the local
        # fixture server off that path so the download test stays offline.
        "NO_PROXY": "127.0.0.1,localhost",
        "no_proxy": "127.0.0.1,localhost",
    }
    if "USERPROFILE" in os.environ:
        env["USERPROFILE"] = os.environ["USERPROFILE"]
    env.update(extra)
    return env


def run(command, *, env=None, cwd=None, timeout=120, input_text=None):
    environment = dict(env) if env is not None else clean_env()
    environment["PYTHONUTF8"] = "1"
    environment["PYTHONIOENCODING"] = "utf-8"
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [str(part) for part in command],
        cwd=str(cwd) if cwd else None,
        env=environment,
        input=input_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        # A child that still writes another encoding loses no bytes: they are
        # shown as \xNN escapes instead of being replaced with U+FFFD.
        errors="backslashreplace",
        timeout=timeout,
    )


def python_utf8(executable, *arguments):
    """Prefix a Python invocation with UTF-8 mode so its stdio is UTF-8."""
    return [str(executable), "-X", "utf8", *(str(item) for item in arguments)]


def sha256(path):
    import hashlib
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def extract(zip_path, target):
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    with zipfile.ZipFile(zip_path) as archive:
        archive.extractall(target)
    tops = list(target.iterdir())
    if len(tops) != 1 or not tops[0].is_dir():
        raise SystemExit(f"ZIP should contain one root folder, found {tops}")
    return tops[0]


def manifest_path_problem(relative):
    """Return why a manifest/ZIP member path is unsafe, or ``None``."""
    if not relative:
        return "empty path"
    if "\x00" in relative:
        return "NUL in path"
    if "\\" in relative:
        return "backslash in path"
    if ":" in relative:
        return "colon or drive in path"
    if relative.startswith("/"):
        return "absolute path"
    if any(part in ("", ".", "..") for part in relative.split("/")):
        return "empty, current or parent segment"
    if PurePosixPath(relative).as_posix() != relative:
        return "non-canonical path"
    return None


def validate_zip_members(zip_path):
    """Validate ZIP entry names before anything is extracted or executed.

    Rejects path traversal, absolute/drive/backslash names, non-canonical
    names and duplicate entries (including case-only collisions that would
    overwrite each other on Windows).  Returns a list of problem strings.
    """
    problems = []
    try:
        with zipfile.ZipFile(zip_path) as archive:
            infos = archive.infolist()
    except (OSError, zipfile.BadZipFile) as error:
        return [f"unreadable ZIP: {error}"]
    seen = set()
    folded = {}
    for info in infos:
        name = info.filename
        relative = name[:-1] if name.endswith("/") else name
        problem = manifest_path_problem(relative)
        if problem:
            problems.append(f"{name[:80]}: {problem}")
            continue
        if relative in seen:
            problems.append(f"duplicate ZIP entry: {name[:80]}")
            continue
        seen.add(relative)
        key = relative.casefold()
        if key in folded and folded[key] != relative:
            problems.append(f"case-colliding ZIP entries: {folded[key][:60]} / {relative[:60]}")
        folded[key] = relative
        if len(problems) >= 20:
            break
    return problems


def parse_manifest(root):
    """Parse SHA256SUMS.txt into ``[(digest, relative)]`` plus problems.

    Every line must be ``<64 lowercase hex>  <canonical relative path>``.
    Duplicate entries (also case-only duplicates) and paths that leave the
    bundle root are reported instead of being followed.
    """
    root = Path(root)
    problems = []
    entries = []
    manifest = root / MANIFEST_NAME
    try:
        raw = manifest.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        return entries, [f"manifest unreadable: {error}"]
    seen = {}
    folded = {}
    for number, line in enumerate(raw.splitlines(), 1):
        if not line.strip():
            continue
        digest, separator, relative = line.partition("  ")
        if not separator or not _DIGEST_LINE.fullmatch(digest) or not relative:
            problems.append(f"line {number}: malformed entry")
            continue
        if relative == MANIFEST_NAME:
            problems.append(f"manifest must not list itself: line {number}")
            continue
        problem = manifest_path_problem(relative)
        if problem:
            problems.append(f"line {number} ({relative[:60]}): {problem}")
            continue
        if relative in seen:
            problems.append(f"line {number}: duplicate entry {relative[:80]}")
            continue
        key = relative.casefold()
        if key in folded and folded[key] != relative:
            problems.append(
                f"line {number}: case-colliding entries {folded[key][:60]} / {relative[:60]}"
            )
        seen[relative] = number
        folded[key] = relative
        entries.append((digest, relative))
        if len(problems) >= 20:
            break
    return entries, problems


def _is_link(path):
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    return bool(is_junction and is_junction())


def verify_sums(root):
    """Verify the complete bundle inventory in both directions.

    Every file in the extracted tree except ``SHA256SUMS.txt`` itself must be
    listed with the matching SHA-256, and every listed entry must be a real
    file inside the bundle.  Extra files, missing files, duplicates, malformed
    lines, unsafe paths and hash mismatches all raise ``RuntimeError``.
    """
    root = Path(root)
    entries, problems = parse_manifest(root)
    listed = {relative for _, relative in entries}
    root_resolved = root.resolve()
    bad_hashes = []
    for digest, relative in entries:
        candidate = root / relative
        if _is_link(candidate) or not candidate.is_file():
            problems.append(f"missing or non-regular file: {relative[:80]}")
            continue
        try:
            candidate.resolve().relative_to(root_resolved)
        except (OSError, ValueError):
            problems.append(f"path escapes bundle root: {relative[:80]}")
            continue
        if sha256(candidate) != digest:
            bad_hashes.append(relative)
    if bad_hashes:
        problems.append(f"{len(bad_hashes)} file(s) differ from SHA256SUMS.txt: {bad_hashes[:5]}")
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if _is_link(path):
            problems.append(f"link inside bundle: {relative[:80]}")
            continue
        if path.is_dir():
            continue
        if relative == MANIFEST_NAME:
            continue
        if relative not in listed:
            problems.append(f"file not listed in SHA256SUMS.txt: {relative[:80]}")
        if len(problems) >= 20:
            break
    if problems:
        raise RuntimeError(f"{len(problems)} integrity problem(s): " + "; ".join(problems[:6]))
    return len(entries)


def classic_launcher(root):
    # The default entry changed to the workbench; classic lives in its own
    # launcher on new bundles and in Luma.cmd on archived builds.
    for name in ("Luma-Classic.cmd", "启动链接下载.cmd"):
        if (root / name).is_file():
            return name
    return default_launcher(root)


def default_launcher(root):
    # The verifier also accepts archived builds from before the rebrand.
    return "Luma.cmd" if (root / "Luma.cmd").is_file() else "启动链接下载.cmd"


def workbench_launcher(root):
    name = "Luma-Workbench.cmd"
    return name if (root / name).is_file() else None


def launcher_names(root):
    names = [default_launcher(root), "启动诊断.cmd"]
    for name in ("Luma-Classic.cmd", "Luma-Workbench.cmd"):
        if (root / name).is_file() and name not in names:
            names.append(name)
    return names


def launcher_selector(text):
    """Return the entry flag a launcher passes, for static content assertions."""
    if "--classic" in text:
        return "--classic"
    if "--next-ui" in text:
        return "--next-ui"
    return ""


def entry_selector_ok(arguments, selector):
    """True when the stub saw exactly the expected entry selector."""
    arguments = list(arguments or [])
    if selector:
        return selector in arguments
    return not any(item in ("--classic", "--next-ui") for item in arguments)


# Stage 1-11 additions that must be present in a current portable bundle.
# Kept as plain relative paths so the check stays independent of the build.
REQUIRED_BUNDLE_FILES = (
    "LICENSE",
    "link_downloader/library.py",
    "link_downloader/subscriptions.py",
    "link_downloader/extension_bridge.py",
    "link_downloader/toolbox.py",
    "link_downloader/release_meta.py",
    "link_downloader/diagnostics.py",
    "link_downloader/update_check.py",
    "link_downloader/clipboard_watch.py",
    "link_downloader/next_ui/toolbox.py",
    "link_downloader/next_ui/receipt_ledger.py",
    "link_downloader/next_ui/gallery_preview.py",
    "link_downloader/next_ui/qml/ToolboxPanel.qml",
    "link_downloader/next_ui/qml/SubscriptionPanel.qml",
    "link_downloader/next_ui/qml/InspectorPod.qml",
    "link_downloader/next_ui/qml/OutputConfirmOverlay.qml",
    "link_downloader/next_ui/qml/RoundedImage.qml",
    "link_downloader/next_ui/win_frame.py",
    "link_downloader/next_ui/qml/PanOpticalAxis.qml",
    "link_downloader/next_ui/qml/PanFileRow.qml",
    "extension/manifest.json",
    "extension/background.js",
    "extension/pages.js",
    "extension/popup.html",
    "extension/popup.js",
)

# Launchers generated by build_portable.write_launchers (not source files).
REQUIRED_BUNDLE_LAUNCHERS = (
    "Luma.cmd",
    "Luma-Classic.cmd",
    "Luma-Workbench.cmd",
    "启动诊断.cmd",
)


def check_static(root):
    import json as jsonlib

    failures = []
    package = root / "link_downloader"
    for name in ("__init__.py", "__main__.py", "worker.py", "download_job.py",
                 "pan_engine.py", "video_queue.py", "history.py"):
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
    lock = jsonlib.loads((root / "engines.lock.json").read_text(encoding="utf-8"))
    engines = {"ffmpeg.exe", "ffprobe.exe", "deno.exe", "pan-engine.exe"}
    for archive in lock:
        engines.update(Path(member).name for member in archive["members"])
    for name in sorted(engines):
        if not (bin_dir / name).is_file():
            failures.append(f".tools/bin/{name}")
    for name in (default_launcher(root), classic_launcher(root), "启动诊断.cmd",
                 "使用说明.txt", "build-info.json", "SHA256SUMS.txt", "engines.lock.json"):
        if not (root / name).is_file():
            failures.append(name)
    root_license = root / "LICENSE"
    bundled_license = root / "licenses" / "LICENSE"
    if not root_license.is_file():
        failures.append("LICENSE (installer LicenseFile)")
    elif bundled_license.is_file() and sha256(root_license) != sha256(bundled_license):
        failures.append("LICENSE differs from licenses/LICENSE")
    # A default workbench launcher must ship both the classic fallback and
    # the compatibility alias; archived classic-only builds have neither.
    default_text = (root / default_launcher(root)).read_text(encoding="utf-8", errors="replace")
    if launcher_selector(default_text) == "--next-ui":
        for name in ("Luma-Classic.cmd", "Luma-Workbench.cmd"):
            if not (root / name).is_file():
                failures.append(name)
    if failures:
        emit("FAIL", "bundle layout", ", ".join(failures[:8]))
        return
    emit("PASS", "bundle layout", "package, embedded CPython, Qt plugins and engines")

    # Stage 1-11 modules and assets must all ship; a silent omission here is how
    # a new module or panel disappears from the portable ZIP without a failure.
    required = REQUIRED_BUNDLE_FILES + REQUIRED_BUNDLE_LAUNCHERS
    missing = [relative for relative in required
               if not (root / relative).is_file()]
    if missing:
        emit("FAIL", "bundle modules (Stage 1-11)", ", ".join(missing[:10]))
    else:
        emit("PASS", "bundle modules (Stage 1-11)",
             f"{len(required)} modules, panels, QML, extension assets and launchers present")

    # Launch scripts and .pth files must not smuggle host absolute paths.
    leaks = []
    for launcher in launcher_names(root):
        text = (root / launcher).read_text(encoding="utf-8", errors="replace")
        if "E:\\" in text or str(ROOT) in text:
            leaks.append(launcher)
    for pth in site.glob("*.pth"):
        text = pth.read_text(encoding="utf-8", errors="replace")
        if "E:\\" in text:
            leaks.append(pth.name)
    if leaks:
        emit("FAIL", "host path leakage", ", ".join(leaks))
    else:
        emit("PASS", "no host paths", "launchers and .pth files are relocation-safe")


def check_manifest(root):
    """Check the bundle manifest and the SHA256SUMS inventory."""
    import json as jsonlib

    try:
        build = jsonlib.loads((root / "build-info.json").read_text(encoding="utf-8"))
        lines = [line for line in (root / "SHA256SUMS.txt").read_text(
            encoding="utf-8").splitlines() if line.strip()]
    except (OSError, ValueError) as error:
        emit("FAIL", "bundle manifest", str(error)[:200])
        return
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
    if build.get("entry") != default_launcher(root):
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
        time.strptime(created, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        problems.append(f"created_utc not ISO UTC: {created!r}")
    else:
        epoch = os.environ.get("SOURCE_DATE_EPOCH")
        if epoch:
            expected = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(epoch)))
            if created != expected:
                problems.append(f"created_utc {created} (SOURCE_DATE_EPOCH {expected})")
    # Safe CPython/PySide6 pruning (build_portable.py) removes ~2,455 unused
    # dev/test/non-ZH-EN locale files, leaving ~3,525 runtime manifest entries.
    if len(lines) < 3_000:
        problems.append(f"only {len(lines)} manifest entries")
    if problems:
        emit("FAIL", "bundle manifest", "; ".join(problems[:6]))
    else:
        emit("PASS", "bundle manifest",
             f"{build['product']} {build['version']} win-x64, CPython {python['actual']}, "
             f"PySide6 {build['qt']['pyside6']}, {len(lines)} SHA-256 entries")


def check_import_origin(root, expect_pan123):
    """Prove the application imported by the bundled Python comes from the ZIP.

    ``pan123`` is only required in strict mode; the default keeps the old
    package readable by older checkouts.
    """
    python = root / "runtime" / "python" / "python.exe"
    code = (
        "import json,sys\n"
        "import link_downloader\n"
        "from link_downloader import history,link_input,pan_engine\n"
        "print(json.dumps({'file':link_downloader.__file__,'prefix':sys.prefix,"
        "'label':getattr(link_input,'PROVIDER_LABELS',{}).get('pan123'),"
        "'provider':getattr(pan_engine,'PROVIDERS',{}).get('pan123'),"
        "'sources':list(getattr(history,'SOURCES',[]))}))\n"
    )
    label = "bundled app import (pan123)" if expect_pan123 else "bundled app import"
    completed = run(python_utf8(python, "-c", code), cwd=root)
    if completed.returncode:
        emit("FAIL", label, (completed.stderr or completed.stdout).strip()[-200:])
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
    if expect_pan123:
        if data.get("label") != "123云盘":
            problems.append(f"provider label {data.get('label')}")
        if data.get("provider") != "123云盘":
            problems.append(f"provider registry {data.get('provider')}")
        if "pan123" not in (data.get("sources") or []):
            problems.append(f"history sources {data.get('sources')}")
    if problems:
        emit("FAIL", label, "; ".join(problems))
    elif expect_pan123:
        emit("PASS", label,
             f"link_downloader from {source}, labels/provider/history include pan123")
    else:
        emit("PASS", label,
             f"link_downloader from {source}; pan123 not required in default mode")


def check_no_user_data(root, *, report=True):
    """The bundle must not carry accounts, per-user data or download output.

    ``accounts.dat`` is the pan-engine credential store, not just
    ``accounts.json``; SQLite may leave ``-wal``/``-shm`` sidecars next to the
    history database.  Returns the offending relative paths (empty when clean)
    so a safe synthetic probe can assert the match without a real account.
    """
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
    if report:
        if hits:
            emit("FAIL", "no accounts/user data/downloads", ", ".join(hits[:8]))
        else:
            emit("PASS", "no accounts/user data/downloads",
                 "no accounts.dat/accounts.json, AppData tree, SQLite WAL/SHM, "
                 "task records or partial downloads")
    return hits


def check_check_launch(root):
    completed = run(python_utf8(sys.executable, ROOT / "scripts" / "check_launch.py",
                                "--layout", root),
                    env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
    failures = [line for line in completed.stdout.splitlines() if line.startswith("[FAIL]")]
    if completed.returncode or failures:
        emit("FAIL", "check_launch.py --layout", (failures or [completed.stdout[-300:]])[0])
    else:
        detail = next((line for line in completed.stdout.splitlines()
                       if line.startswith("[PASS] engine layout")), "layout pass")
        emit("PASS", "check_launch.py --layout", detail[7:].strip())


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
        emit("FAIL", "bundled CPython", completed.stderr.strip().splitlines()[-1][:200])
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
        emit("FAIL", "bundled CPython", "; ".join(problems))
    else:
        emit("PASS", "bundled CPython",
             f"{data['version']} from runtime/python, PySide6/Qt {data['qt']}, "
             f"yt-dlp {data['ytdlp']}")

    plugins = Path(data["plugins"])
    platform = plugins / "platforms" / "qwindows.dll"
    if platform.is_file() and str(platform).lower().startswith(str(root).lower()):
        emit("PASS", "Qt plugins", f"qwindows.dll under {plugins}")
    else:
        emit("FAIL", "Qt plugins", f"qwindows.dll not found under {plugins}")


def check_engines(root, expect_pan123):
    bin_dir = root / ".tools" / "bin"
    for name, arguments in (("ffmpeg.exe", ("-version",)), ("ffprobe.exe", ("-version",)),
                            ("deno.exe", ("--version",))):
        completed = run([bin_dir / name, *arguments])
        if completed.returncode:
            emit("FAIL", name, completed.stderr.strip()[:160])
        else:
            emit("PASS", name, completed.stdout.strip().splitlines()[0][:120])

    with tempfile.TemporaryDirectory(prefix="pan-probe-") as directory:
        work = Path(directory)
        requests = [
            {"id": 1, "method": "ping"},
            {"id": 2, "method": "detect",
             "params": {"text": "https://pan.baidu.com/s/1Portable https://pan.quark.cn/s/portable"}},
            {"id": 3, "method": "shutdown"},
        ]
        if expect_pan123:
            # Independent 123 assertion: the original baidu/quark set check
            # below stays exactly as it was, and this request exercises 123
            # alone.  It is only sent in strict mode so the old package check
            # keeps its original request set.
            requests.insert(2, {"id": 4, "method": "detect",
                                "params": {"text":
                                           "https://www.123pan.com/s/K1-portable?pwd=4321"}})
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
        if (completed.returncode or not ready or replies.get(1) != ready["data"]["version"]
                or replies.get(3) is not True or providers != {"baidu", "quark"}):
            emit("FAIL", "pan-engine.exe", (completed.stderr or completed.stdout)[-200:])
        else:
            emit("PASS", "pan-engine.exe",
                 f"version {ready['data']['version']}, ping/detect/shutdown over stdio")

        if not expect_pan123:
            emit("INFO", "pan-engine.exe pan123 detect",
                 "skipped in default compatibility mode; pass --expect-pan123")
            return

        # Separate assertion for 123 so the original {baidu, quark} equality
        # above keeps its exact meaning.
        shares123 = (replies.get(4) or {}).get("shares") or []
        share = shares123[0] if len(shares123) == 1 else {}
        if (share.get("provider") != "pan123" or share.get("id") != "K1-portable"
                or share.get("pwd") != "4321"
                or share.get("url") != "https://www.123pan.com/s/K1-portable"):
            emit("FAIL", "pan-engine.exe pan123 detect",
                 f"reply {replies.get(4)!r}"[:300])
        else:
            emit("PASS", "pan-engine.exe pan123 detect",
                 "bundled engine canonicalised a 123 share with its code separated")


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
        emit("FAIL", "video worker entry", (completed.stderr or completed.stdout)[-200:])
    else:
        emit("PASS", "video worker entry", f"python.exe -m link_downloader.worker (pid {frame['pid']})")


def check_workbench(root, work):
    """Probe the default workbench entry (Qt 6 QML) inside the bundle.

    Bundles built without ``--include-next-ui`` carry neither the QML
    whitelist nor ``link_downloader/next_ui/qml``; those are reported as INFO
    so archived classic-only packages stay verifiable.
    """
    qml_main = root / "link_downloader" / "next_ui" / "qml" / "Main.qml"
    qml_runtime = root / "runtime" / "python" / "Lib" / "site-packages" / "PySide6" / "qml"
    if not qml_main.is_file() or not qml_runtime.is_dir():
        emit("INFO", "workbench startup (QML)",
             "bundle has no next_ui QML/whitelist; classic-only layout")
        return
    python = root / "runtime" / "python" / "python.exe"
    data = work / "workbench-data"
    # Exercise the real Windows style selection. Offscreen + forced Basic can
    # mask a missing QML module and let a broken shortcut pass verification.
    native = run(
        python_utf8(python, "-m", "link_downloader", "--next-ui", "--no-engine",
                    "--data-dir", work / "workbench-native", "--quit-after-ms", "1500"),
        cwd=root, env=clean_env(QT_QPA_PLATFORM="windows", QML_DISABLE_DISK_CACHE="1",
                                QSG_RHI_DISABLE_DISK_CACHE="1", QT_DISABLE_SHADER_DISK_CACHE="1"),
        timeout=60,
    )
    if native.returncode:
        emit("FAIL", "workbench startup (native Windows)", (native.stderr or native.stdout or "")[-400:])
    else:
        emit("PASS", "workbench startup (native Windows)", "default controls style")
    shot = work / "workbench-grab.png"
    shot.unlink(missing_ok=True)
    environment = clean_env(
        PYTHONUNBUFFERED="1",
        QT_QPA_PLATFORM="offscreen",
        QT_QUICK_CONTROLS_STYLE="Basic",
        QML_DISABLE_DISK_CACHE="1",
    )
    completed = run(
        python_utf8(python, "-m", "link_downloader", "--next-ui", "--no-engine",
                    "--data-dir", data, "--render-tier", "safe", "--grab", shot),
        cwd=root, env=environment, timeout=180,
    )
    output = (completed.stdout or "") + (completed.stderr or "")
    problems = []
    if completed.returncode:
        problems.append(f"exit {completed.returncode}: {output.strip()[-260:]}")
    if "NEXT_UI_GRAB ok=True" not in completed.stdout:
        problems.append("no NEXT_UI_GRAB ok=True")
    if "warnings=0" not in completed.stdout:
        problems.append("QML warnings present")
    if not shot.is_file() or shot.stat().st_size == 0:
        problems.append("no grab PNG")
    if problems:
        emit("FAIL", "workbench startup (QML)", "; ".join(problems))
    else:
        emit("PASS", "workbench startup (QML)",
             "default entry loads next_ui Main.qml offscreen, warnings=0, grab saved")


def check_gui(root, work):
    # Classic five-page QWidget shell probe (the --classic entry path).
    python = root / "runtime" / "python" / "python.exe"
    data = work / "gui-data"
    report_path = work / "gui-report.json"
    environment = clean_env(PYTHONPATH=str(root), QT_QPA_PLATFORM="windows")

    before = None
    appdata = Path(os.environ.get("LOCALAPPDATA", "")) / "LinkDownloadDesktop"
    if appdata.exists():
        before = {path.name: path.stat().st_mtime_ns for path in appdata.iterdir()}

    completed = run(python_utf8(python, CHECKS / "gui_smoke.py", data, report_path),
                    cwd=root, env=environment, timeout=180)
    if completed.returncode or not report_path.is_file():
        emit("FAIL", "GUI startup (qwindows)", (completed.stderr or completed.stdout)[-300:])
        return
    report = json.loads(report_path.read_text(encoding="utf-8"))
    problems = []
    if report["platform"] != "windows":
        problems.append(f"platform {report['platform']}")
    if not report["native_handle"]:
        problems.append("no native window handle")
    if report["tabs"] != ["统一入口", "视频下载", "网盘下载", "下载队列", "历史记录"]:
        problems.append(f"tabs {report['tabs']}")
    worker = Path(report["worker_program"]).resolve()
    if worker != (root / "runtime" / "python" / "python.exe").resolve():
        problems.append(f"worker program {worker}")
    if Path(report["worker_cwd"]).resolve() != root.resolve():
        problems.append(f"worker cwd {report['worker_cwd']}")
    if report["worker_arguments"] != ["-m", "link_downloader.worker"]:
        problems.append(f"worker arguments {report['worker_arguments']}")
    pan = Path(report["pan_program"]).resolve() if report["pan_program"] else None
    if pan != (root / ".tools" / "bin" / "pan-engine.exe"):
        problems.append(f"pan-engine {pan}")
    if not report["pan_online"] or not report["pan_stopped"]:
        problems.append("pan-engine did not start or stop cleanly")
    if not report["queue_writable"] or not report["history_available"]:
        problems.append("queue or history store unavailable")
    if problems:
        emit("FAIL", "GUI startup (qwindows)", "; ".join(problems))
    else:
        emit("PASS", "GUI startup (qwindows)",
             f"Qt {report['qt']}, 5 tabs, pan-engine online and stopped, "
             f"worker={worker.name} cwd=bundle root")

    after = None
    if before is not None:
        after = {path.name: path.stat().st_mtime_ns for path in appdata.iterdir()}
        if after != before:
            emit("WARN", "user data dir", f"{appdata} top-level entries changed during the GUI check")
        else:
            emit("INFO", "user data dir",
                 "top-level entries unchanged (metadata only; the final AppData "
                 "check compares every file's path/mtime/size, not contents)")
    if data.exists():
        emit("INFO", "isolated data dir", ", ".join(sorted(path.name for path in data.iterdir())))


def check_pan123_suite(root, work):
    """Run the source 123 suite with the bundle's Python and application code.

    The test file is copied out of the checkout (the bundle intentionally ships
    no tests); its ``ROOT`` is that staging directory, so a junction puts the
    bundle's own ``.tools/bin`` behind ``PAN_BINARY`` and ``.tmp`` stays outside
    the bundle.  ``link_downloader`` is imported from the unpacked ZIP because
    the staging directory contains no copy of it and the bundle root is the
    working directory / ``PYTHONPATH``.
    """
    python = root / "runtime" / "python" / "python.exe"
    stage = work / "pan123-suite"
    if stage.exists():
        shutil.rmtree(stage)
    (stage / "tests").mkdir(parents=True)
    source_test = ROOT / "tests" / "test_pan123.py"
    if not source_test.is_file():
        emit("FAIL", "pan123 suite (bundle app)", f"source test missing: {source_test}")
        return
    shutil.copy2(source_test, stage / "tests" / "test_pan123.py")
    (stage / ".tmp").mkdir()
    make_junction(stage / ".tools", root / ".tools")
    engine = (stage / ".tools" / "bin" / "pan-engine.exe").resolve()
    if not str(engine).lower().startswith(str(root.resolve()).lower()):
        emit("FAIL", "pan123 suite (bundle app)", f"engine not from the bundle: {engine}")
        return

    report_path = work / "pan123-suite-report.json"
    report_path.unlink(missing_ok=True)
    completed = run(
        python_utf8(python, CHECKS / "pan123_suite.py", root, stage, report_path),
        cwd=root, env=clean_env(PYTHONPATH=str(root)), timeout=600,
    )
    payload = None
    if report_path.is_file():
        payload = json.loads(report_path.read_text(encoding="utf-8"))
    if completed.returncode or not payload:
        emit("FAIL", "pan123 suite (bundle app)",
             (completed.stderr or completed.stdout)[-300:])
        return
    problems = []
    imported = Path(payload.get("app_file") or "")
    try:
        imported.resolve().relative_to(root.resolve())
    except ValueError:
        problems.append(f"app imported from {imported}")
    if not payload.get("app_inside_bundle"):
        problems.append(f"app_inside_bundle false ({imported})")
    if not payload.get("engine_inside_bundle"):
        problems.append(f"engine outside bundle ({payload.get('engine_resolved')})")
    if payload.get("tests_run", 0) < 30:
        problems.append(f"only {payload.get('tests_run')} tests ran")
    if payload.get("failures") or payload.get("errors"):
        problems.append(f"{len(payload['failures'])} failure(s), "
                        f"{len(payload['errors'])} error(s): "
                        f"{(payload['failures'] + payload['errors'])[:2]}")
    if payload.get("skipped"):
        problems.append(f"{len(payload['skipped'])} skipped (engine probe must run)")
    if problems:
        emit("FAIL", "pan123 suite (bundle app)", "; ".join(problems))
    else:
        emit("PASS", "pan123 suite (bundle app)",
             f"{payload['tests_run']} synthetic 123 tests ran against {imported} "
             f"with {payload.get('engine_resolved')}")


class FixtureHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


def start_fixture(root, work):
    bin_dir = root / ".tools" / "bin"
    fixtures = work / "fixture"
    fixtures.mkdir(parents=True, exist_ok=True)
    sample = fixtures / "sample.mp4"
    completed = run([bin_dir / "ffmpeg.exe", "-v", "error", "-y", "-f", "lavfi", "-i",
                     "color=c=blue:s=64x64:r=10", "-t", "0.6", "-c:v", "mpeg4", sample])
    if completed.returncode or not sample.is_file():
        raise RuntimeError(f"fixture generation failed: {completed.stderr[-200:]}")
    handler = functools.partial(FixtureHandler, directory=str(fixtures))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, sample, f"http://127.0.0.1:{server.server_port}/{sample.name}"


def check_ssrf_guard(root, work, url):
    python = root / "runtime" / "python" / "python.exe"
    state = work / "ssrf"
    if state.exists():
        shutil.rmtree(state)
    data = state / "data"
    save = state / "downloads"
    data.mkdir(parents=True, exist_ok=True)
    save.mkdir(parents=True, exist_ok=True)
    environment = clean_env(PYTHONPATH=str(root), QT_QPA_PLATFORM="offscreen")
    report_path = state / "ssrf-report.json"

    completed = run(python_utf8(python, CHECKS / "queue_reopen.py", "download", data, save,
                                report_path, url),
                    cwd=root, env=environment, timeout=180)
    if completed.returncode or not report_path.is_file():
        emit("FAIL", "SSRF loopback guard", (completed.stderr or completed.stdout)[-300:])
        return
    report = json.loads(report_path.read_text(encoding="utf-8"))
    task = report["task"]
    saved = Path(task.get("filePath") or "")
    if task.get("status") != "failed" or "该地址不允许访问" not in (task.get("error") or ""):
        emit("FAIL", "SSRF loopback guard",
             f"expected blocked loopback, got {task.get('status')} {task.get('error', '')}")
    elif saved.is_file() or report["saved_files"]:
        emit("FAIL", "SSRF loopback guard", f"unexpected saved files {report['saved_files']}")
    else:
        emit("PASS", "SSRF loopback guard",
             "unmodified worker rejected 127.0.0.1 fixture before download")


def check_media(root, work, server, sample, _url):
    python = root / "runtime" / "python" / "python.exe"
    state = work / "queue"
    if state.exists():
        shutil.rmtree(state)
    data = state / "data"
    save = state / "downloads"
    data.mkdir(parents=True, exist_ok=True)
    save.mkdir(parents=True, exist_ok=True)
    environment = clean_env(PYTHONPATH=str(root), QT_QPA_PLATFORM="offscreen")
    report_path = state / "download-report.json"
    fixture_url = f"http://fixture.public.test:{server.server_port}/{sample.name}"

    completed = run(python_utf8(python, CHECKS / "queue_reopen.py", "download", data, save,
                                report_path, fixture_url, "--fixture-port", str(server.server_port)),
                    cwd=root, env=environment, timeout=300)
    if completed.returncode or not report_path.is_file():
        emit("FAIL", "queue download", (completed.stderr or completed.stdout)[-300:])
        return None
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
        emit("FAIL", "queue download", "; ".join(problems))
        return None
    emit("PASS", "queue download",
         f"worker downloaded fixture, saved {saved.name} ({saved.stat().st_size} bytes), "
         "no staging leftovers")
    return report


def check_reopen(root, work, fixture_port):
    python = root / "runtime" / "python" / "python.exe"
    state = work / "queue"
    data = state / "data"
    save = state / "downloads"
    record = data / "video-tasks.json"
    payload = json.loads(record.read_text(encoding="utf-8"))
    if len(payload["tasks"]) != 1:
        emit("FAIL", "task record reopen", f"unexpected task count {len(payload['tasks'])}")
        return
    task = payload["tasks"][0]
    first_path = Path(task.get("filePath") or "")
    task.update(status="running", percent=None, phase="下载中…")
    task.pop("filePath", None)
    record.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    if first_path.is_file():
        first_path.unlink()
    emit("INFO", "simulated interruption",
         "task record rewritten to running and the saved file removed")

    report_path = state / "reopen-report.json"
    environment = clean_env(PYTHONPATH=str(root), QT_QPA_PLATFORM="offscreen")
    completed = run(python_utf8(python, CHECKS / "queue_reopen.py", "reopen", data, save,
                                report_path, "--fixture-port", str(fixture_port)),
                    cwd=root, env=environment, timeout=300)
    if completed.returncode or not report_path.is_file():
        emit("FAIL", "task record reopen", (completed.stderr or completed.stdout)[-300:])
        return
    report = json.loads(report_path.read_text(encoding="utf-8"))
    problems = []
    if report.get("paused_after_load") != 1:
        problems.append(f"paused after load = {report.get('paused_after_load')}")
    before = report["before"]
    if any(item["status"] != "paused" for item in before.values()):
        problems.append(f"reopened statuses {[item['status'] for item in before.values()]}")
    task = report["task"]
    if task.get("status") != "completed":
        problems.append(f"retry status {task.get('status')} {task.get('error', '')}")
    saved = Path(task.get("filePath") or "")
    if not saved.is_file():
        problems.append("retry produced no file")
    if problems:
        emit("FAIL", "task record reopen", "; ".join(problems))
    else:
        emit("PASS", "task record reopen",
             "interrupted task showed paused after restart and re-downloaded on retry")


def make_junction(link, target):
    completed = run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                    env=dict(os.environ, PATH=f"{WINDOWS}\\system32;{WINDOWS}"))
    if completed.returncode:
        raise RuntimeError((completed.stderr or completed.stdout).strip()[:200])


def check_launchers(root, work):
    # cmd.exe on English-locale Windows (cp437/cp1252 GitHub runners) can fail
    # to execute a .cmd whose path contains non-ASCII characters. Use an
    # ASCII-only probe directory and an ASCII copy of the exact diagnostic
    # launcher bytes, asserting byte equality so the real launcher content is
    # still exercised verbatim instead of bypassing the diagnostic check.
    probe = work / "launcher-probe"
    if probe.exists():
        shutil.rmtree(probe)
    probe.mkdir(parents=True)
    names = launcher_names(root)
    for name in names:
        shutil.copy2(root / name, probe / name)
    diagnostic = root / "启动诊断.cmd"
    diagnostic_copy = probe / "diagnostic.cmd"
    shutil.copy2(diagnostic, diagnostic_copy)
    if diagnostic_copy.read_bytes() != diagnostic.read_bytes():
        raise RuntimeError("diagnostic launcher copy is not byte-identical")
    copy_dir(root / "link_downloader", probe / "link_downloader")
    (probe / "link_downloader" / "__main__.py").write_bytes(
        (CHECKS / "launcher_stub_main.py").read_bytes()
    )
    make_junction(probe / "runtime", root / "runtime")
    make_junction(probe / ".tools", root / ".tools")

    report_path = probe / "launcher-report.json"
    environment = clean_env(PORTABLE_LAUNCHER_REPORT=str(report_path))

    completed = run(["cmd", "/d", "/c", "diagnostic.cmd"], cwd=probe, env=environment, timeout=180)
    payload = None
    if report_path.is_file():
        payload = json.loads(report_path.read_text(encoding="utf-8"))
    problems = []
    if completed.returncode:
        problems.append(f"diagnostic launcher exit {completed.returncode}")
    if "Exit code: 0" not in completed.stdout:
        problems.append("diagnostic launcher did not report exit 0")
    if not payload or payload.get("error"):
        problems.append("stub did not run")
    else:
        problems.extend(launcher_payload_problems(payload, probe))
        expected = launcher_selector(
            (root / "启动诊断.cmd").read_text(encoding="utf-8", errors="replace"))
        if not entry_selector_ok(payload.get("entry_arguments"), expected):
            problems.append(f"diagnostic entry selector {payload.get('entry_arguments')!r} "
                            f"!= {expected or '(default)'}")
    if problems:
        emit("FAIL", "launcher (diagnostic)", "; ".join(problems))
    else:
        emit("PASS", "launcher (diagnostic)",
             "relative paths, bundled python.exe, workbench entry, "
             "empty PYTHONPATH/PYTHONHOME")

    # Normal entry: pythonw.exe started via `start`, so poll for the report file.
    default_name = default_launcher(root)
    report_path.unlink(missing_ok=True)
    completed = run(["cmd", "/c", default_name], cwd=probe, env=environment, timeout=120)
    payload = None
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline and not report_path.is_file():
        time.sleep(0.25)
    if report_path.is_file():
        payload = json.loads(report_path.read_text(encoding="utf-8"))
    problems = []
    if completed.returncode:
        problems.append(f"launcher exit {completed.returncode}")
    if not payload or payload.get("error"):
        problems.append("pythonw entry produced no report")
    else:
        if Path(payload["executable_name"]).name != "pythonw.exe":
            problems.append(f"entry ran {payload['executable_name']}")
        problems.extend(launcher_payload_problems(payload, probe))
        expected = launcher_selector(
            (root / default_name).read_text(encoding="utf-8", errors="replace"))
        if not entry_selector_ok(payload.get("entry_arguments"), expected):
            problems.append(f"default entry selector {payload.get('entry_arguments')!r} "
                            f"!= {expected or '(default)'}")
    if problems:
        emit("FAIL", "launcher (default entry)", "; ".join(problems))
    else:
        emit("PASS", "launcher (default entry)",
             f"{default_name}: pythonw.exe -m link_downloader "
             f"{expected or '(default)'} from the bundle root, worker ready")

    # Classic fallback (new bundles only): same probe with the --classic selector.
    classic = "Luma-Classic.cmd" if (root / "Luma-Classic.cmd").is_file() else None
    if classic:
        report_path.unlink(missing_ok=True)
        completed = run(["cmd", "/c", classic], cwd=probe, env=environment, timeout=120)
        payload = None
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline and not report_path.is_file():
            time.sleep(0.25)
        if report_path.is_file():
            payload = json.loads(report_path.read_text(encoding="utf-8"))
        problems = []
        if completed.returncode:
            problems.append(f"launcher exit {completed.returncode}")
        if not payload or payload.get("error"):
            problems.append("pythonw entry produced no report")
        else:
            if Path(payload["executable_name"]).name != "pythonw.exe":
                problems.append(f"entry ran {payload['executable_name']}")
            problems.extend(launcher_payload_problems(payload, probe))
            if not entry_selector_ok(payload.get("entry_arguments"), "--classic"):
                problems.append(f"classic entry selector {payload.get('entry_arguments')!r}")
        if problems:
            emit("FAIL", "launcher (classic fallback)", "; ".join(problems))
        else:
            emit("PASS", "launcher (classic fallback)",
                 f"{classic}: pythonw.exe -m link_downloader --classic "
                 "from the bundle root, worker ready")
    else:
        emit("INFO", "launcher (classic fallback)",
             "no Luma-Classic.cmd in this bundle; archived layout")


def launcher_payload_problems(payload, probe):
    problems = []
    executable = Path(payload["executable"]).resolve()
    runtime = (probe / "runtime" / "python").resolve()
    if executable.parent != runtime:
        problems.append(f"executable {executable}")
    if Path(payload["prefix"]).resolve() != runtime:
        problems.append(f"prefix {payload['prefix']}")
    if Path(payload["cwd"]).resolve() != probe.resolve():
        problems.append(f"cwd {payload['cwd']}")
    if payload["pythonpath"] or payload["pythonhome"] or payload["virtual_env"]:
        problems.append("environment leaked PYTHONPATH/PYTHONHOME/VIRTUAL_ENV")
    if "python" in payload["path"].lower():
        problems.append("host Python visible on PATH")
    if "pan-engine.exe" not in payload["engines"]:
        problems.append("engines missing through the bundle")
    ready = payload.get("worker_ready") or {}
    if ready.get("kind") != "ready" or not ready.get("pid"):
        problems.append(f"worker not ready: {payload.get('worker_exit')}")
    return problems


def copy_dir(source, target):
    target.mkdir(parents=True, exist_ok=True)
    for entry in source.iterdir():
        if entry.name == "__pycache__":
            continue
        destination = target / entry.name
        if entry.is_dir():
            copy_dir(entry, destination)
        else:
            shutil.copy2(entry, destination)


def snapshot_appdata():
    """Record path + mtime + size only; account files are never opened/read."""
    base = Path(os.environ.get("LOCALAPPDATA", "")) / "LinkDownloadDesktop"
    if not base.exists():
        return None
    return {
        path.relative_to(base).as_posix(): (path.stat().st_mtime_ns, path.stat().st_size)
        for path in base.rglob("*") if path.is_file()
    }


def compare_appdata(before, after):
    """Classify the read-only metadata snapshots (never file contents)."""
    if before is None and after is None:
        return "INFO", "no %LOCALAPPDATA%\\LinkDownloadDesktop before or after; nothing created"
    if before is None:
        return "FAIL", ("%LOCALAPPDATA%\\LinkDownloadDesktop was created during the "
                        f"checks: {sorted(after)[:8]}")
    if after is None:
        return "FAIL", ("%LOCALAPPDATA%\\LinkDownloadDesktop disappeared during the "
                        f"checks (was {len(before)} files)")
    if before == after:
        return "PASS", (f"{len(before)} files under %LOCALAPPDATA%\\LinkDownloadDesktop "
                        "unchanged by path/mtime/size metadata; file contents were "
                        "not read or byte-compared")
    changed = sorted(set(before) ^ set(after)
                     | {name for name in before
                        if name in after and before[name] != after[name]})
    return "FAIL", ("%LOCALAPPDATA%\\LinkDownloadDesktop metadata changed during the "
                    f"checks: {changed[:8]}")


def write_report(work, *, zip_path, size, digest, expect_pan123, root, started):
    report = {
        "zip": str(zip_path),
        "bytes": size,
        "sha256": digest,
        "expect_pan123": expect_pan123,
        "extracted_to": str(root) if root is not None else None,
        "failures": FAILURES,
        "blocked": BLOCKED,
        "seconds": round(time.time() - started, 1),
    }
    (Path(work) / "verify-report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return report


def main(argv=None):
    configure_stdio()
    FAILURES.clear()
    BLOCKED.clear()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", required=True)
    parser.add_argument("--work", default=str(ROOT / "build" / "verify"))
    parser.add_argument(
        "--expect-pan123",
        action="store_true",
        help="fail unless the bundle imports, tests and engine-detects pan123; "
             "the default stays compatible with packages built before 123",
    )
    arguments = parser.parse_args(argv)
    expect_pan123 = arguments.expect_pan123

    zip_path = Path(arguments.zip).resolve()
    work = Path(arguments.work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    started = time.time()
    appdata_before = snapshot_appdata()
    digest = sha256(zip_path)
    size = zip_path.stat().st_size
    print(f"ZIP {zip_path}\n    {size} bytes  sha256 {digest}", flush=True)

    # Integrity gate 1: validate every ZIP member name (traversal, absolute
    # or drive paths, backslashes, duplicates, case collisions) before
    # anything is extracted.  No bundle program is started on failure.
    zip_problems = validate_zip_members(zip_path)
    if zip_problems:
        emit("FAIL", "ZIP member paths", "; ".join(zip_problems[:5]))
        write_report(work, zip_path=zip_path, size=size, digest=digest,
                     expect_pan123=expect_pan123, root=None, started=started)
        print(f"{len(FAILURES)} check(s) failed: {', '.join(FAILURES)}; "
              "no bundled program was started", flush=True)
        return 1

    target = work / "解压 目录 空格"
    try:
        root = extract(zip_path, target)
    except (OSError, zipfile.BadZipFile, SystemExit) as error:
        emit("FAIL", "ZIP extraction", str(error)[:300])
        write_report(work, zip_path=zip_path, size=size, digest=digest,
                     expect_pan123=expect_pan123, root=None, started=started)
        print(f"{len(FAILURES)} check(s) failed: {', '.join(FAILURES)}; "
              "no bundled program was started", flush=True)
        return 1
    print(f"Extracted to {root}", flush=True)
    longest = max((len(str(path)) for path in root.rglob("*")), default=0)
    emit("INFO", "longest extracted path", f"{longest} characters (Windows MAX_PATH is 260)")
    if " " not in str(root) or not any("\u4e00" <= char <= "\u9fff" for char in str(root)):
        emit("FAIL", "extraction path", "expected spaces and Chinese characters in the path")
    else:
        emit("PASS", "extraction path", str(root))

    # Integrity gate 2: the complete manifest inventory in both directions
    # (listed -> file and file -> listed), duplicate and path-boundary checks
    # and every SHA-256.  Any failure stops here, before check_static or any
    # other check can start a bundled program.
    tree_before = {path.relative_to(root).as_posix()
                   for path in root.rglob("*") if path.is_file()}
    try:
        count = verify_sums(root)
        emit("PASS", "SHA256SUMS.txt", f"{count} files match")
    except Exception as error:  # noqa: BLE001
        emit("FAIL", "SHA256SUMS.txt", str(error)[:300])
        write_report(work, zip_path=zip_path, size=size, digest=digest,
                     expect_pan123=expect_pan123, root=root, started=started)
        print(f"{len(FAILURES)} check(s) failed: {', '.join(FAILURES)}; "
              "no bundled program was started", flush=True)
        return 1

    check_static(root)
    check_manifest(root)
    check_no_user_data(root)
    check_check_launch(root)
    check_runtime(root)
    check_import_origin(root, expect_pan123)
    check_engines(root, expect_pan123)
    check_worker(root)
    check_gui(root, work)
    check_workbench(root, work)
    if expect_pan123:
        check_pan123_suite(root, work)
    else:
        emit("INFO", "pan123 suite",
             "skipped in default compatibility mode; pass --expect-pan123 for a 123 package")

    server, thread, sample, url = start_fixture(root, work)
    try:
        check_ssrf_guard(root, work, url)
        if check_media(root, work, server, sample, url):
            check_reopen(root, work, server.server_port)
    finally:
        server.shutdown()
        thread.join()
    check_launchers(root, work)

    emit("INFO", "environment", "Local Windows host only. Clean-machine testing is out of scope.")
    if expect_pan123:
        emit("BLOCKED", "real 123 account flows in this release ZIP",
             "本轮隔离验收未使用真实账号。")

    appdata_after = snapshot_appdata()
    status, detail = compare_appdata(appdata_before, appdata_after)
    emit(status, "real AppData metadata", detail)

    tree_after = {path.relative_to(root).as_posix()
                  for path in root.rglob("*") if path.is_file()}
    if tree_before == tree_after:
        emit("PASS", "bundle file set unchanged",
             f"{len(tree_after)} files, nothing added or removed by the checks")
    else:
        added = sorted(tree_after - tree_before)
        removed = sorted(tree_before - tree_after)
        emit("FAIL", "bundle file set unchanged",
             f"added {added[:4]} removed {removed[:4]}")

    try:
        count = verify_sums(root)
        emit("PASS", "bundle unchanged after tests", f"{count} files still match")
    except Exception as error:  # noqa: BLE001
        emit("FAIL", "bundle changed during tests", str(error)[:300])

    report = write_report(work, zip_path=zip_path, size=size, digest=digest,
                          expect_pan123=expect_pan123, root=root, started=started)
    print()
    if FAILURES:
        print(f"{len(FAILURES)} check(s) failed: {', '.join(FAILURES)}")
        return 1
    print(f"All local checks passed in {report['seconds']}s; "
          f"{len(BLOCKED)} item(s) outside local verification.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
