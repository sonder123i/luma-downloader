"""Check that the current tree / an unpacked bundle resolves every runtime path.

The application is still launched from a Python environment (``python -m
link_downloader``). Its runtime dependencies are found in three ways:

* Qt comes from the installed PySide6 package and its plugins directory;
* ``ffmpeg``, ``ffprobe``, ``deno`` and ``pan-engine`` come from
  ``<root>/.tools/bin`` relative to the package;
* the video worker is a child process started as
  ``<sys.executable> -m link_downloader.worker`` with ``<root>`` as cwd.

Run ``scripts/check_launch.py`` on this machine to execute the local checks.
Run ``scripts/check_launch.py --layout <unpacked-root>`` after producing a
portable artifact to resolve the expected static paths without executing them.
Checks that need a packaged artifact or a clean Windows machine are reported as
BLOCKED instead of FAILED.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
FAILURES = []

PACKAGE_FILES = (
    "__init__.py",
    "__main__.py",
    "worker.py",
    "download_job.py",
    "pan_engine.py",
    "download_queue.py",
    "video_queue.py",
    "storage.py",
)

FALLBACK_ENGINES = ("ffmpeg.exe", "ffprobe.exe", "deno.exe", "pan-engine.exe")


def emit(status, name, detail=""):
    print(f"[{status}] {name}" + (f" - {detail}" if detail else ""))
    if status == "FAIL":
        FAILURES.append(name)


def first_line(text):
    return text.strip().splitlines()[0] if text.strip() else ""


def expected_engine_files(root):
    names = set(FALLBACK_ENGINES)
    lock = root / "engines.lock.json"
    if lock.is_file():
        try:
            archives = json.loads(lock.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            archives = []
        for archive in archives:
            for member in archive.get("members") or []:
                names.add(PurePosixPath(member).name)
    return sorted(names)


def check_static_layout(root):
    package = root / "link_downloader"
    missing_package = [name for name in PACKAGE_FILES if not (package / name).is_file()]
    if missing_package:
        emit("FAIL", "package layout", f"missing {package}: {', '.join(missing_package)}")
    else:
        emit("PASS", "package layout", str(package))

    engine_dir = root / ".tools" / "bin"
    missing_engines = [name for name in expected_engine_files(root)
                       if not (engine_dir / name).is_file()]
    if missing_engines:
        emit("FAIL", "engine layout", f"missing in {engine_dir}: {', '.join(missing_engines)}")
    else:
        emit("PASS", "engine layout", str(engine_dir))

    internal = root / "_internal" / "pan-engine.exe"
    if internal.is_file() and not (engine_dir / "pan-engine.exe").is_file():
        emit("INFO", "alternate engine layout",
             f"found {internal}; current code does not search _internal")


def run_binary(binary, *arguments, timeout=20):
    completed = subprocess.run(
        [str(binary), *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"exit {completed.returncode}: "
            f"{(completed.stderr or completed.stdout).strip().splitlines()[0][:160]}"
        )
    return completed


def check_qt():
    from PySide6 import __version__ as pyside_version
    from PySide6.QtCore import QLibraryInfo, qVersion
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    plugins = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath))
    platform = plugins / "platforms" / "qwindows.dll"
    if not platform.is_file():
        emit("FAIL", "Qt platform plugin", f"missing {platform}")
    else:
        emit("PASS", "Qt runtime", f"PySide6 {pyside_version}, Qt {qVersion()}, {platform.name}")
    emit("INFO", "Qt plugin directory", str(plugins))
    app.processEvents()


def check_engines(root):
    engine_dir = root / ".tools" / "bin"
    for name, arguments in (
        ("ffmpeg.exe", ("-version",)),
        ("ffprobe.exe", ("-version",)),
        ("deno.exe", ("--version",)),
    ):
        binary = engine_dir / name
        if not binary.is_file():
            emit("FAIL", name, "missing")
            continue
        try:
            output = first_line(run_binary(binary, *arguments).stdout)
            emit("PASS", name, output[:160])
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            emit("FAIL", name, str(error).splitlines()[0][:200])

    binary = engine_dir / "pan-engine.exe"
    if not binary.is_file():
        emit("FAIL", "pan-engine.exe", "missing")
        return
    try:
        with tempfile.TemporaryDirectory(prefix="launch-check-") as directory:
            data = Path(directory)
            requests = [{"id": 1, "method": "ping"}, {"id": 2, "method": "shutdown"}]
            completed = subprocess.run(
                [str(binary), "-data", str(data), "-download", str(data / "dl")],
                input="".join(json.dumps(request) + "\n" for request in requests),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=20,
            )
            if completed.returncode != 0:
                raise RuntimeError(completed.stderr.strip().splitlines()[0][:160])
            frames = [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]
            ready = next((frame for frame in frames if frame.get("event") == "ready"), None)
            replies = {frame.get("id"): frame.get("result") for frame in frames if "id" in frame}
            if not ready or replies.get(1) != ready["data"]["version"] or replies.get(2) is not True:
                raise RuntimeError("ready/ping/shutdown handshake did not match")
            emit("PASS", "pan-engine.exe", f"version {ready['data']['version']}, local IPC")
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        emit("FAIL", "pan-engine.exe", str(error).splitlines()[0][:200])


def check_worker(root):
    completed = subprocess.run(
        [sys.executable, "-m", "link_downloader.worker"],
        cwd=str(root),
        input="",
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"exit {completed.returncode}: {(completed.stderr or completed.stdout)[:160]}"
        )
    line = first_line(completed.stdout)
    frame = json.loads(line)
    if frame.get("kind") != "ready" or not frame.get("pid"):
        raise RuntimeError(f"unexpected first message: {line[:160]!r}")
    emit("PASS", "video subprocess entry", f"{Path(sys.executable).name} -m link_downloader.worker")


def check_locators(root):
    from link_downloader import pan_engine, worker
    from link_downloader.download_job import DownloadJob

    expected_bin = root / ".tools" / "bin"
    if worker.ENGINE_DIR != expected_bin:
        raise RuntimeError(f"worker.ENGINE_DIR={worker.ENGINE_DIR}")
    if pan_engine.PAN_BINARY != expected_bin / "pan-engine.exe":
        raise RuntimeError(f"PAN_BINARY={pan_engine.PAN_BINARY}")
    emit("PASS", "engine constants", "worker.ENGINE_DIR and PAN_BINARY match .tools/bin")

    job = DownloadJob()
    try:
        program = Path(job.process.program()).resolve()
        expected = Path(sys.executable).with_name("python.exe").resolve()
        arguments = job.process.arguments()
        working = Path(job.process.workingDirectory()).resolve()
        if program != expected or arguments != ["-m", "link_downloader.worker"] or working != root:
            raise RuntimeError(
                f"program={program}, arguments={arguments}, cwd={working}"
            )
        emit("PASS", "video worker locator", f"{program} | cwd={working}")
    finally:
        job.deleteLater()


def portable_notes():
    frozen = Path(sys.executable).stem.lower() not in {"python", "pythonw"}
    emit(
        "BLOCKED" if frozen else "INFO",
        "frozen video worker",
        "DownloadJob starts sys.executable with -m link_downloader.worker; "
        "a frozen launcher needs a separate worker entry or bundled CPython",
    )
    emit(
        "BLOCKED",
        "packaged launcher",
        "no one-file/_internal launch config exists in this tree; "
        "run --layout <unpacked-root> after building the portable package",
    )
    emit(
        "BLOCKED",
        "clean Windows",
        "Qt plugin/DLL loading, first-run data directory and install-time paths "
        "still require an artifact on a clean Windows machine",
    )


def summary():
    print()
    if FAILURES:
        print(f"{len(FAILURES)} check(s) failed: {', '.join(FAILURES)}")
        return 1
    print("All executable checks passed; BLOCKED items need an artifact or clean Windows.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--layout",
        metavar="ROOT",
        help="only resolve the static expected layout of an unpacked bundle",
    )
    arguments = parser.parse_args(argv)

    if arguments.layout:
        root = Path(arguments.layout).expanduser().resolve()
        print(f"Static layout check: {root}")
        emit("INFO", "engine rule", "<root>/.tools/bin/{ffmpeg,ffprobe,deno,pan-engine}.exe")
        check_static_layout(root)
        return summary()

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    print(f"Development layout check: {ROOT}")
    print(f"Python {sys.version.split()[0]} from {sys.executable}")

    check_static_layout(ROOT)
    try:
        check_qt()
    except Exception as error:  # noqa: BLE001 - report a short diagnostic, not a traceback
        emit("FAIL", "Qt runtime", str(error).splitlines()[0][:200])
    check_engines(ROOT)
    try:
        check_worker(ROOT)
    except Exception as error:  # noqa: BLE001
        emit("FAIL", "video subprocess entry", str(error).splitlines()[0][:200])
    try:
        check_locators(ROOT)
    except Exception as error:  # noqa: BLE001
        emit("FAIL", "engine constants / video worker locator",
             str(error).splitlines()[0][:200])
    portable_notes()
    return summary()


if __name__ == "__main__":
    sys.exit(main())
