"""Assemble a self-contained Windows x64 portable test package.

The package is built from the existing, already-verified development tree:

* the locked CPython from ``.tools/python`` (version pinned by ``.python-version``);
* the locked third-party packages from the project virtual environment
  (versions pinned by ``uv.lock`` and ``pyproject.toml``);
* the native engines from ``.tools/bin`` (versions and SHA-256 by ``engines.lock.json``);
* the ``link_downloader`` package from this checkout.

Nothing is written back into ``.venv``, ``.tools``, the engine lock file or the
per-user data directory. The only outputs are the staging tree and the ZIP under
``build/portable``. Set ``SOURCE_DATE_EPOCH`` to keep the manifest timestamp
stable; ZIP entry timestamps are always normalised to a fixed epoch, so the same
inputs produce the same archive bytes.

PySide6's QML module tree (``PySide6/qml``) and the qmake ``objects-*`` object
directories inside it are left out: the application is QtWidgets-only and never
imports QtQml/QtQuick, and those object folders are upstream build leftovers.
Dropping them keeps the deepest extracted path inside the Windows 260-character
limit even under a deep temporary directory, and leaves every Qt runtime DLL and
plugin in place.

Usage::

    .\\.venv\\Scripts\\python.exe scripts\\build_portable.py
    .\\.venv\\Scripts\\python.exe scripts\\build_portable.py --out build\\portable
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from importlib.metadata import distributions
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from link_downloader import release_meta  # noqa: E402

ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)
SKIP_DIRS = {"__pycache__", ".git", ".temp", "node_modules", ".mypy_cache", ".pytest_cache"}
SKIP_SUFFIXES = (".pyc", ".pyo")
SKIP_FILES = {".lock", ".gitignore", "CACHEDIR.TAG"}

# Repository-root assets shipped next to ``link_downloader/``. The browser
# extension (Manifest V3) is loaded manually from the bundle by the user; it
# is not imported by the Python app, so it lives outside the package tree.
EXTRA_ASSETS = (("extension", "extension"),)

# Optional WeChat Channels authorization windows. They are copied only when
# ``--include-next-ui`` is passed and ``.tools/channels`` exists; the nupkg
# members are pinned to the checksum used by ``scripts/build_channels.ps1``.
CHANNELS_FILES = (
    "LumaChannels.exe",
    "LumaSites.exe",
    "Microsoft.Web.WebView2.Core.dll",
    "Microsoft.Web.WebView2.WinForms.dll",
    "WebView2Loader.dll",
    "LICENSE.txt",
    "NOTICE.txt",
)
CHANNELS_COMPILED = ("LumaChannels.exe", "LumaSites.exe")
CHANNELS_NUPKG = "microsoft.web.webview2.1.0.3537.50.nupkg"
CHANNELS_NUPKG_SHA256 = "5ea526bbd728adda0da4d31219267e96460494a427e4894c4e09d9f320f4b9aa"
CHANNELS_NUPKG_MEMBERS = {
    "Microsoft.Web.WebView2.Core.dll": "lib/net462/Microsoft.Web.WebView2.Core.dll",
    "Microsoft.Web.WebView2.WinForms.dll": "lib/net462/Microsoft.Web.WebView2.WinForms.dll",
    "WebView2Loader.dll": "runtimes/win-x64/native/WebView2Loader.dll",
    "LICENSE.txt": "LICENSE.txt",
    "NOTICE.txt": "NOTICE.txt",
}

# Pinned verified base package (portable-build-report.md, 2026-12-09). Its
# engine bytes are checked against that package's own manifest and the lock
# shipped inside it; the current checkout must still pin the same binaries.
VERIFIED_BASE_ZIP_SHA256 = "11069bd8f6727ac82c9873cdaddff93192e4fb40eca85ca4d1c71570e8fa26df"
VERIFIED_BASE_ROOT = "LinkDownload-0.0.0-win64-portable/"

# The default application imports only QtCore/QtGui/QtWidgets: it never imports
# QtQml or QtQuick, so PySide6's ``qml`` directory carries the entire Qt QML
# module tree for nothing. This repository does ship QML files under
# ``link_downloader/next_ui/qml``; they are only packaged when the opt-in
# ``--include-next-ui`` flag is passed, which retains a minimal whitelist of
# ``PySide6/qml`` (see NEXT_UI_* below) instead of the whole tree. PySide6's
# ``objects-Debug``/``objects-RelWithDebInfo`` subfolders are qmake build
# intermediates left in the wheel by upstream and are always dropped: that
# removes the deepest entries (they exceed the 260-character Windows MAX_PATH
# once the archive is unpacked into a deep temporary directory) and shrinks the
# bundle. Qt runtime DLLs and ``PySide6/plugins`` are kept untouched.
PYSIDE6_DIR = "PySide6"
PYSIDE6_UNUSED_DIRS = {"qml"}
BUILD_OBJECT_DIRS = {"objects-Debug", "objects-RelWithDebInfo"}

# Minimal QML directory whitelist when ``--include-next-ui`` is explicitly passed.
# Relative POSIX paths beneath ``PySide6/qml``. Drops VirtualKeyboard, unused
# Controls themes, Dialogs, Pdf, 3D, Particles, QtTest and qmake build objects.
NEXT_UI_QML_TOP_KEEP = {"QtQml", "QtQuick"}
NEXT_UI_QTQUICK_KEEP = {"Effects", "Window", "Layouts", "Shapes", "Templates", "Controls"}
NEXT_UI_CONTROLS_KEEP = {"Basic", "impl"}
NEXT_UI_DROP_SUBDIRS = {"designer", "tooling"}

# Provably unused CPython stdlib / dev folders never imported by Luma or its
# locked runtime dependencies (verified by full verify_portable.py + QML checks).
PYTHON_ROOT_PRUNE = {"site-packages", "Scripts", "tcl", "include", "libs"}
PYTHON_LIB_PRUNE = {"ensurepip", "idlelib", "venv", "tkinter", "pydoc_data", "lib2to3", "test", "turtledemo"}

# Unused PySide6 dev metadata, non-zh/en translations, and pre-pruned module DLLs/PYDs.
PYSIDE6_DROP_SUBDIRS = {"metatypes", "typesystems", "include", "scripts", "glue", "doc", "lib"}
PYSIDE6_TRANSLATIONS_KEEP = {"qt_zh_CN.qm", "qtbase_zh_CN.qm", "qt_en.qm", "qtbase_en.qm"}
PYSIDE6_DROP_FILES = {
    # Qt developer utilities; runtime QML loading and software rendering stay intact.
    "designer.exe", "assistant.exe", "linguist.exe", "lrelease.exe", "lupdate.exe",
    "qmlcachegen.exe", "qmlformat.exe", "qmlimportscanner.exe", "qmllint.exe",
    "qmlls.exe", "qmltyperegistrar.exe", "rcc.exe", "svgtoqml.exe", "uic.exe",
    # No QML Dialogs or Particles imports in the shipped module whitelist.
    "Qt6QuickDialogs2.dll", "Qt6QuickDialogs2QuickImpl.dll",
    "Qt6QuickDialogs2Utils.dll", "Qt6QuickParticles.dll",
    "Qt6Designer.dll", "Qt6DesignerComponents.dll", "QtDesigner.pyd",
    "Qt6QuickControls2FluentWinUI3.dll", "Qt6QuickControls2FluentWinUI3StyleImpl.dll",
    "Qt6QuickControls2Imagine.dll", "Qt6QuickControls2ImagineStyleImpl.dll",
    "Qt6QuickControls2Material.dll", "Qt6QuickControls2MaterialStyleImpl.dll",
    "Qt6QuickControls2Universal.dll", "Qt6QuickControls2UniversalStyleImpl.dll",
    "Qt6QuickControls2Fusion.dll", "Qt6QuickControls2FusionStyleImpl.dll",
    "Qt6LabsStyleKit.dll", "Qt6LabsStyleKitImpl.dll", "QtLabsStyleKit.pyd",
    "Qt6QmlCompiler.dll",
    "Qt6Help.dll", "QtHelp.pyd",
    "Qt6Test.dll", "QtTest.pyd", "Qt6QuickTest.dll", "QtQuickTest.pyd",
    "Qt6Sql.dll", "QtSql.pyd",
    "Qt6DBus.dll", "QtDBus.pyd",
    "Qt6PrintSupport.dll", "QtPrintSupport.pyd",
    "Qt6Xml.dll", "QtXml.pyd",
}

LAUNCHER = (
    "@echo off\r\n"
    "rem Portable launcher: default entry is the Luma workbench (Qt 6 QML).\r\n"
    "setlocal\r\n"
    "set \"APP_ROOT=%~dp0\"\r\n"
    "set \"PYTHONHOME=\"\r\n"
    "set \"PYTHONPATH=\"\r\n"
    "set \"PYTHONNOUSERSITE=1\"\r\n"
    "set \"PYTHONDONTWRITEBYTECODE=1\"\r\n"
    "cd /d \"%APP_ROOT%\"\r\n"
    "if errorlevel 1 goto :broken\r\n"
    "if not exist \"%APP_ROOT%runtime\\python\\pythonw.exe\" goto :broken\r\n"
    "start \"\" \"%APP_ROOT%runtime\\python\\pythonw.exe\" -E -s -B -m link_downloader --next-ui\r\n"
    "exit /b 0\r\n"
    ":broken\r\n"
    "echo Cannot start: this folder must stay complete and in place.\r\n"
    "pause\r\n"
    "exit /b 1\r\n"
)

CLASSIC_LAUNCHER = (
    "@echo off\r\n"
    "rem Classic five-page QWidget entry (fallback for the default workbench).\r\n"
    "setlocal\r\n"
    "set \"APP_ROOT=%~dp0\"\r\n"
    "set \"PYTHONHOME=\"\r\n"
    "set \"PYTHONPATH=\"\r\n"
    "set \"PYTHONNOUSERSITE=1\"\r\n"
    "set \"PYTHONDONTWRITEBYTECODE=1\"\r\n"
    "cd /d \"%APP_ROOT%\"\r\n"
    "if errorlevel 1 goto :broken\r\n"
    "if not exist \"%APP_ROOT%runtime\\python\\pythonw.exe\" goto :broken\r\n"
    "start \"\" \"%APP_ROOT%runtime\\python\\pythonw.exe\" -E -s -B -m link_downloader --classic\r\n"
    "exit /b 0\r\n"
    ":broken\r\n"
    "echo Cannot start: this folder must stay complete and in place.\r\n"
    "pause\r\n"
    "exit /b 1\r\n"
)

DIAGNOSTIC_LAUNCHER = (
    "@echo off\r\n"
    "rem Console launcher for troubleshooting; same runtime as the normal entry.\r\n"
    "setlocal\r\n"
    "set \"APP_ROOT=%~dp0\"\r\n"
    "set \"PYTHONHOME=\"\r\n"
    "set \"PYTHONPATH=\"\r\n"
    "set \"PYTHONNOUSERSITE=1\"\r\n"
    "set \"PYTHONDONTWRITEBYTECODE=1\"\r\n"
    "set \"PYTHONIOENCODING=utf-8\"\r\n"
    "cd /d \"%APP_ROOT%\"\r\n"
    "if errorlevel 1 goto :broken\r\n"
    "if not exist \"%APP_ROOT%runtime\\python\\python.exe\" goto :broken\r\n"
    "\"%APP_ROOT%runtime\\python\\python.exe\" -E -s -B -m link_downloader\r\n"
    "set \"CODE=%ERRORLEVEL%\"\r\n"
    "echo Exit code: %CODE%\r\n"
    "if not \"%CODE%\"==\"0\" pause\r\n"
    "exit /b %CODE%\r\n"
    ":broken\r\n"
    "echo Cannot start: this folder must stay complete and in place.\r\n"
    "pause\r\n"
    "exit /b 1\r\n"
)

NEXT_UI_LAUNCHER = (
    "@echo off\r\n"
    "rem Compatibility alias for the Luma workbench (same entry as Luma.cmd).\r\n"
    "setlocal\r\n"
    "set \"APP_ROOT=%~dp0\"\r\n"
    "set \"PYTHONHOME=\"\r\n"
    "set \"PYTHONPATH=\"\r\n"
    "set \"PYTHONNOUSERSITE=1\"\r\n"
    "set \"PYTHONDONTWRITEBYTECODE=1\"\r\n"
    "cd /d \"%APP_ROOT%\"\r\n"
    "if errorlevel 1 goto :broken\r\n"
    "if not exist \"%APP_ROOT%runtime\\python\\pythonw.exe\" goto :broken\r\n"
    "start \"\" \"%APP_ROOT%runtime\\python\\pythonw.exe\" -E -s -B -m link_downloader --next-ui\r\n"
    "exit /b 0\r\n"
    ":broken\r\n"
    "echo Cannot start: this folder must stay complete and in place.\r\n"
    "pause\r\n"
    "exit /b 1\r\n"
)

README = """Luma Downloader · 微光下载器 便携测试包（Windows x64）
=====================================

启动
----
双击「Luma.cmd」即可打开 Luma 微光工作台（Qt 6 QML）。启动器只使用本包内的相对路径，
不依赖项目目录、系统 Python、PATH 或已激活的虚拟环境。
如需经典五页界面，运行「Luma-Classic.cmd」；「Luma-Workbench.cmd」是与 Luma.cmd 等价的兼容别名。
如需看控制台输出排查启动问题，运行「启动诊断.cmd」。

首次运行会在 %LOCALAPPDATA%\\LinkDownloadDesktop 下创建任务记录、
历史数据库和网盘凭据（网盘凭据由引擎使用 Windows DPAPI 加密）。
这是应用本来的数据目录，卸载或更换版本时不会自动删除。

目录说明
--------
Luma.cmd               微光工作台，隐藏控制台启动（默认入口）
Luma-Classic.cmd       经典五页界面，隐藏控制台启动（备用）
Luma-Workbench.cmd     微光工作台兼容别名（与 Luma.cmd 相同）
启动诊断.cmd           带控制台的同一入口，仅用于排查
link_downloader\\       客户端代码
extension\\            浏览器扩展（Manifest V3）源码，需在浏览器中手动加载
runtime\\python\\        随包的 CPython 解释器与已安装依赖
.tools\\bin\\            FFmpeg、FFprobe、Deno、pan-engine 及配套 DLL
engines.lock.json      各引擎的来源、版本和 SHA-256
build-info.json        本次打包的组件版本与校验记录
SHA256SUMS.txt         包内全部文件的 SHA-256，可逐项核对
third_party\\            第三方许可证材料

迁移与限制
----------
整个文件夹可以复制或移动到任意位置（路径可含空格和中文），
但必须保持目录结构完整，且不要只复制 ZIP 中的单个文件。
解压后的完整路径总长需在 Windows 的 260 字符上限内；本包在
类似 C:\\Users\\<用户>\\AppData\\Local\\Temp\\orca-link-portable-review-<32位GUID>\\
解压 目录 空格\\ 这样的深层临时目录下仍可正常解压和运行。
不要同时运行两个从同一目录启动的实例；视频队列用锁文件互斥。
"""

README_CLASSIC_ONLY = """Luma Downloader · 微光下载器 便携测试包（Windows x64）
=====================================

启动
----
双击「Luma.cmd」即可（本包只含经典五页 QWidget 界面）。启动器只使用本包内的相对路径，
不依赖项目目录、系统 Python、PATH 或已激活的虚拟环境。
如需看控制台输出排查启动问题，运行「启动诊断.cmd」。

首次运行会在 %LOCALAPPDATA%\\LinkDownloadDesktop 下创建任务记录、
历史数据库和网盘凭据（网盘凭据由引擎使用 Windows DPAPI 加密）。
这是应用本来的数据目录，卸载或更换版本时不会自动删除。

目录说明
--------
Luma.cmd               经典五页界面，隐藏控制台启动
启动诊断.cmd           带控制台的同一入口，仅用于排查
link_downloader\\       客户端代码
extension\\            浏览器扩展（Manifest V3）源码，需在浏览器中手动加载
runtime\\python\\        随包的 CPython 解释器与已安装依赖（Qt 只保留 QtWidgets
                       运行所需的库与插件，未随包 QML 模块）
.tools\\bin\\            FFmpeg、FFprobe、Deno、pan-engine 及配套 DLL
engines.lock.json      各引擎的来源、版本和 SHA-256
build-info.json        本次打包的组件版本与校验记录
SHA256SUMS.txt         包内全部文件的 SHA-256，可逐项核对
third_party\\            第三方许可证材料

迁移与限制
----------
整个文件夹可以复制或移动到任意位置（路径可含空格和中文），
但必须保持目录结构完整，且不要只复制 ZIP 中的单个文件。
解压后的完整路径总长需在 Windows 的 260 字符上限内；本包在
类似 C:\\Users\\<用户>\\AppData\\Local\\Temp\\orca-link-portable-review-<32位GUID>\\
解压 目录 空格\\ 这样的深层临时目录下仍可正常解压和运行。
不要同时运行两个从同一目录启动的实例；视频队列用锁文件互斥。
"""

THIRD_PARTY_TEMPLATE = """# Third-party components in this portable package

| Component | Version | Source | Integrity |
| --- | --- | --- | --- |
{engine_rows}

The Python runtime, PySide6/Qt and the Python packages are redistributed under
their upstream licences as recorded in `runtime/python/LICENSE.txt` and the
`*.dist-info` metadata next to each package. `third_party/ffmpeg-LICENSE.txt`
is the licence text shipped with the upstream FFmpeg build.

Engine archives, versions and SHA-256 values are recorded in `engines.lock.json`.
"""


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def text_sha256(path):
    return sha256(path)


def skip(name, suffix=""):
    return name in SKIP_DIRS or name in SKIP_FILES or name.endswith(SKIP_SUFFIXES)


def copy_tree(source, destination, *, extra_skip=(), prune=None):
    """Copy a tree without caches, then normalise timestamps for a stable ZIP."""
    source = Path(source)
    destination = Path(destination)
    if not source.is_dir():
        raise SystemExit(f"Missing source directory: {source}")
    total = 0
    for entry in sorted(source.iterdir()):
        if skip(entry.name) or entry.name in extra_skip:
            continue
        if prune is not None and prune(entry):
            continue
        target = destination / entry.name
        if entry.is_dir():
            total += copy_tree(entry, target, prune=prune)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(entry, target)
            total += 1
    return total


def count_files(path):
    return sum(1 for item in Path(path).rglob("*") if item.is_file())


def qt_prune(directory, *, include_next_ui=False):
    """True for PySide6 content this build configuration never loads."""
    entry = Path(directory)
    if entry.name in BUILD_OBJECT_DIRS or (include_next_ui and entry.name in NEXT_UI_DROP_SUBDIRS):
        return True
    parts = entry.parts
    if PYSIDE6_DIR not in parts:
        # Also trim shiboken6 C++ headers and .pyi type stubs (zero runtime use).
        if "shiboken6" in parts:
            s_idx = len(parts) - 1 - parts[::-1].index("shiboken6")
            s_rel = parts[s_idx + 1 :]
            if entry.is_dir() and s_rel == ("include",):
                return True
            if entry.is_file() and entry.suffix == ".pyi":
                return True
        return False
    idx = len(parts) - 1 - parts[::-1].index(PYSIDE6_DIR)
    rel = parts[idx + 1 :]
    if not rel:
        return False
    if entry.is_file():
        if len(rel) == 1 and (entry.suffix == ".pyi" or entry.name in PYSIDE6_DROP_FILES):
            return True
        # No Qt WebEngine or Qt SQL in this distribution.
        if rel == ("resources", "icudtl.dat") or rel[:2] == ("plugins", "sqldrivers"):
            return True
        if len(rel) == 2 and rel[0] == "translations" and entry.name not in PYSIDE6_TRANSLATIONS_KEEP:
            return True
        return False
    if len(rel) == 1 and rel[0] in PYSIDE6_DROP_SUBDIRS:
        return True
    if not include_next_ui:
        return rel == ("qml",)
    if rel[0] != "qml":
        return False
    if len(rel) == 2:
        return rel[1] not in NEXT_UI_QML_TOP_KEEP
    if len(rel) == 3 and rel[1] == "QtQuick":
        return rel[2] not in NEXT_UI_QTQUICK_KEEP
    if len(rel) == 4 and rel[1] == "QtQuick" and rel[2] == "Controls":
        return rel[3] not in NEXT_UI_CONTROLS_KEEP
    return False


def normalise_times(root):
    epoch = time.mktime(ZIP_EPOCH + (0, 0, -1))
    for path in sorted(Path(root).rglob("*")):
        try:
            os.utime(path, (epoch, epoch), follow_symlinks=False)
        except (OSError, NotImplementedError):
            pass


def package_versions(site_packages):
    found = {}
    for distribution in distributions(path=[str(site_packages)]):
        name = distribution.metadata["Name"]
        if name:
            found[name] = distribution.version
    return dict(sorted(found.items(), key=lambda item: item[0].lower()))


def find_version(versions, *candidates):
    lowered = {name.lower().replace("_", "-"): value for name, value in versions.items()}
    for candidate in candidates:
        value = lowered.get(candidate.lower().replace("_", "-"))
        if value:
            return value
    return None


def bundled_python_version(python_dir):
    executable = Path(python_dir) / "python.exe"
    if not executable.is_file():
        return None
    try:
        completed = subprocess.run(
            [str(executable), "-E", "-s", "-c",
             "import sys; print('.'.join(str(p) for p in sys.version_info[:3]))"],
            capture_output=True, text=True, timeout=30, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return completed.stdout.strip() or None


def engine_records(lock_path, bin_dir, *, base_records=None):
    """Verify the selected engine binaries against the lock or the verified base.

    With ``base_records`` (from :func:`restore_engines`) each extracted file
    must match the pinned base manifest; otherwise every locked archive and
    member is checked against ``.tools/downloads`` and ``bin_dir`` through
    :func:`link_downloader.release_meta.verify_engine_files`.
    """
    archives = json.loads(Path(lock_path).read_text(encoding="utf-8"))
    cache = ROOT / ".tools" / "downloads"
    names = set()
    for archive in archives:
        for member in archive.get("members") or []:
            names.add(PurePosixPath(member).name)
    if base_records is not None:
        errors = []
        for name in sorted(names):
            record = base_records.get(name)
            target = Path(bin_dir) / name
            if record is None or not target.is_file():
                errors.append(f"{name}:missing_or_unreadable")
            elif sha256(target) != record["sha256"] or target.stat().st_size != record["bytes"]:
                errors.append(f"{name}:sha256")
        if errors:
            raise SystemExit("Engine files do not match the verified base: " + ", ".join(errors))
    else:
        missing = sorted(name for name in names if not (Path(bin_dir) / name).is_file())
        if missing:
            raise SystemExit(
                "Missing engine files in .tools/bin: " + ", ".join(missing)
                + "\nRun setup.ps1 first."
            )
        for archive in archives:
            cached = cache / archive["name"]
            if not cached.is_file():
                raise SystemExit(f"Cached archive is missing: {cached}")
        _, _, errors = release_meta.verify_engine_files(archives, bin_dir, cache)
        if errors:
            raise SystemExit("Engine files do not match the lock: " + ", ".join(errors))
    records = []
    for archive in archives:
        for member in archive["members"]:
            name = PurePosixPath(member).name
            records.append({
                "file": name,
                "bytes": (Path(bin_dir) / name).stat().st_size,
                "sha256": sha256(Path(bin_dir) / name),
                "archive": archive["name"],
                "archive_sha256": archive["sha256"],
                "url": archive["url"],
                "version_hint": archive["name"],
            })
    return archives, records


def write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def restore_engines(base, bin_dir):
    """Reuse only the locked binaries and licence from the recorded December 9 build.

    Returns ``(licence_bytes, records)`` where ``records`` maps each locked
    engine file name to its verified byte size and SHA-256 from the base
    package manifest.  The base package must be the pinned archive, carry the
    same engine lock as this checkout, and every extracted binary must match
    the manifest entry for the lock archive it came from.
    """
    with Path(base).open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != VERIFIED_BASE_ZIP_SHA256:
            raise SystemExit("Base ZIP differs from portable-build-report.md")
        stream.seek(0)
        try:
            with zipfile.ZipFile(stream) as package:
                root = VERIFIED_BASE_ROOT
                lock = (ROOT / "engines.lock.json").read_bytes()
                if package.read(root + "engines.lock.json") != lock:
                    raise SystemExit("Base engine lock differs from this checkout")
                entries = json.loads(lock)
                by_member = {}
                for archive in entries:
                    for member in archive.get("members", []):
                        by_member[PurePosixPath(member).name] = archive
                manifest = json.loads(package.read(root + "build-info.json"))
                manifest_engines = manifest.get("engines") or []
                if len(manifest_engines) != len({record.get("file") for record in manifest_engines}):
                    raise SystemExit("Base engine manifest lists duplicate files")
                listed = {}
                for record in manifest_engines:
                    name = record.get("file")
                    archive = by_member.get(name)
                    if (archive is None or record.get("archive") != archive["name"]
                            or record.get("archive_sha256") != archive["sha256"]):
                        raise SystemExit(f"Base engine record differs from this checkout: {name}")
                    if not isinstance(record.get("bytes"), int) or not isinstance(record.get("sha256"), str):
                        raise SystemExit(f"Base engine record is malformed: {name}")
                    listed[name] = record
                if set(listed) != set(by_member):
                    missing = sorted(set(by_member) - set(listed))
                    extra = sorted(set(listed) - set(by_member))
                    raise SystemExit(
                        "Base engine manifest does not match the lock: "
                        f"missing {missing}, extra {extra}"
                    )
                records = {}
                for name in sorted(by_member):
                    target = Path(bin_dir) / name
                    with package.open(root + ".tools/bin/" + name) as src, target.open("xb") as dst:
                        shutil.copyfileobj(src, dst)
                    record = listed[name]
                    if target.stat().st_size != record["bytes"] or sha256(target) != record["sha256"]:
                        raise SystemExit(f"Base engine hash mismatch: {name}")
                    records[name] = {"bytes": record["bytes"], "sha256": record["sha256"]}
                return package.read(root + "third_party/ffmpeg-LICENSE.txt"), records
        except (KeyError, zipfile.BadZipFile) as error:
            raise SystemExit(f"Base ZIP is missing a required entry: {error}") from error


def channels_errors():
    """Validate the optional WeChat Channels component when it is present.

    Returns ``(directory_or_None, errors)``.  The component is optional, but
    once any of its files exists the complete set must be present, compiled
    executables must be PE files, and the copied WebView2 SDK files must match
    the pinned NuGet package byte for byte.
    """
    root = ROOT / ".tools" / "channels"
    if not root.is_dir():
        return None, []
    present = [name for name in CHANNELS_FILES if (root / name).is_file()]
    if not present:
        return None, []
    errors = []
    missing = [name for name in CHANNELS_FILES if name not in present]
    if missing:
        errors.append("channels:missing_files:" + ",".join(missing))
    for name in CHANNELS_COMPILED:
        path = root / name
        if path.is_file():
            try:
                with path.open("rb") as handle:
                    head = handle.read(2)
            except OSError:
                errors.append(f"channels:{name}:unreadable")
                continue
            if head != b"MZ":
                errors.append(f"channels:{name}:not_pe")
    nupkg = ROOT / ".tools" / "downloads" / CHANNELS_NUPKG
    if not nupkg.is_file():
        errors.append(f"channels:{CHANNELS_NUPKG}:missing")
    elif sha256(nupkg) != CHANNELS_NUPKG_SHA256:
        errors.append(f"channels:{CHANNELS_NUPKG}:sha256")
    else:
        try:
            with zipfile.ZipFile(nupkg) as package:
                for name, member in CHANNELS_NUPKG_MEMBERS.items():
                    path = root / name
                    if not path.is_file():
                        continue
                    try:
                        expected = package.read(member)
                    except KeyError:
                        errors.append(f"channels:{CHANNELS_NUPKG}:{member}:missing")
                        continue
                    try:
                        actual = path.read_bytes()
                    except OSError:
                        errors.append(f"channels:{name}:unreadable")
                        continue
                    if actual != expected:
                        errors.append(f"channels:{name}:sha256")
        except (OSError, zipfile.BadZipFile):
            errors.append(f"channels:{CHANNELS_NUPKG}:unreadable")
    return (None if errors else root), errors


def validate_build_inputs(python_dir, site_packages, bin_dir, *,
                          include_next_ui=False, base_records=None):
    """Verify the selected runtime, dependencies, engines and optional assets.

    All checks run before the output directory is touched.  The locked source
    inputs are read through :mod:`link_downloader.release_meta`, but the
    runtime and dependency checks target the directories actually passed to
    the build rather than the interpreter running this script.
    """
    python_dir = Path(python_dir)
    site_packages = Path(site_packages)
    bin_dir = Path(bin_dir)
    errors = []
    hashes, trusted, lock_errors = release_meta.read_locks(ROOT)
    errors.extend(lock_errors)
    if "pyproject.toml" in trusted or "uv.lock" in trusted:
        errors.extend(release_meta.lock_version_errors(trusted))
    version_file = ROOT / ".python-version"
    try:
        expected_python = version_file.read_text(encoding="utf-8").strip()
    except OSError:
        expected_python = ""
        errors.append(".python-version:missing_or_unreadable")
    runtime_info, runtime_errors = release_meta.verify_runtime(python_dir, expected_python)
    errors.extend(runtime_errors)

    if site_packages.is_dir():
        installed = release_meta.installed_versions(site_packages)
    else:
        installed = {}
        errors.append("site-packages:missing_directory")
    locked = release_meta.locked_dependencies(trusted["uv.lock"]) if "uv.lock" in trusted else []
    dependencies, dependency_errors = release_meta.dependency_report(locked, installed)
    errors.extend(dependency_errors)

    entries = json.loads(trusted["engines.lock.json"]) if "engines.lock.json" in trusted else []
    expected_engines = []
    for archive in entries:
        for member in archive.get("members", []):
            name = PurePosixPath(member).name
            if name not in expected_engines:
                expected_engines.append(name)
    if base_records is not None:
        for name in expected_engines:
            record = base_records.get(name)
            target = bin_dir / name
            if record is None or not target.is_file():
                errors.append(f"{name}:missing_or_unreadable")
            elif sha256(target) != record["sha256"] or target.stat().st_size != record["bytes"]:
                errors.append(f"{name}:sha256")
    elif entries:
        _, _, engine_errors = release_meta.verify_engine_files(
            entries, bin_dir, ROOT / ".tools" / "downloads"
        )
        errors.extend(engine_errors)

    channels_dir, channels_problems = (channels_errors() if include_next_ui else (None, []))
    errors.extend(channels_problems)

    for name, source in (("link_downloader", ROOT / "link_downloader"),
                         *((relative, ROOT / relative) for _, relative in EXTRA_ASSETS)):
        if not source.is_dir():
            errors.append(f"{name}:missing_directory")
        else:
            files = [path for path in source.rglob("*")
                     if path.is_file() and not skip(path.name)
                     and "__pycache__" not in path.parts]
            if not files:
                errors.append(f"{name}:no_files")

    if errors:
        raise SystemExit(
            "Build inputs failed validation; existing outputs were left untouched: "
            + "; ".join(errors[:12])
        )
    return {
        "python": runtime_info,
        "dependencies": dependencies,
        "channels": channels_dir,
        "locks": hashes,
    }


def copy_assets(stage):
    """Copy repository-root assets shipped beside ``link_downloader/``."""
    for source, relative in EXTRA_ASSETS:
        asset = ROOT / source
        if not asset.is_dir():
            raise SystemExit(f"Missing packaged asset directory: {asset}")
        copy_tree(asset, Path(stage) / relative)


def write_launchers(stage, include_next_ui):
    """Write the bundle's .cmd entry points and the matching readme."""
    diagnostic = (
        DIAGNOSTIC_LAUNCHER.replace(
            "-B -m link_downloader\r\n", "-B -m link_downloader --classic\r\n"
        )
        if not include_next_ui
        else DIAGNOSTIC_LAUNCHER
    )
    write_text(stage / "启动诊断.cmd", diagnostic)
    if include_next_ui:
        write_text(stage / "Luma.cmd", LAUNCHER)
        write_text(stage / "Luma-Workbench.cmd", NEXT_UI_LAUNCHER)
        write_text(stage / "Luma-Classic.cmd", CLASSIC_LAUNCHER)
        write_text(stage / "使用说明.txt", README)
    else:
        # Without the QML whitelist the workbench cannot start, so the only
        # usable entry in this build is the classic five-page QWidget shell.
        write_text(stage / "Luma.cmd", CLASSIC_LAUNCHER)
        write_text(stage / "使用说明.txt", README_CLASSIC_ONLY)


def build(out_dir, python_dir, site_packages, bin_dir, *, base_license=None, include_next_ui=False,
          base_records=None):
    lock_path = ROOT / "engines.lock.json"
    pyproject = ROOT / "pyproject.toml"
    uv_lock = ROOT / "uv.lock"
    python_dir = Path(python_dir)
    site_packages = Path(site_packages)
    bin_dir = Path(bin_dir)
    if base_license is not None and base_records is None:
        raise SystemExit("Verified base mode requires the restored base engine records")

    # Validate every selected input before the output folder is touched, so a
    # bad runtime, dependency, engine or optional component can never replace
    # an already accepted package.
    validated = validate_build_inputs(
        python_dir, site_packages, bin_dir,
        include_next_ui=include_next_ui, base_records=base_records,
    )
    expected_python = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
    archives, engines = engine_records(lock_path, bin_dir, base_records=base_records)
    versions = package_versions(site_packages)
    version = "0.0.0"
    for line in pyproject.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("version ="):
            version = line.split("=", 1)[1].strip().strip('"')
            break

    archive_name = f"LumaDownloader-{version}-win64-portable"
    out_dir = Path(out_dir).resolve()
    stage = out_dir / archive_name
    zip_path = out_dir / f"{archive_name}.zip"
    if stage.exists():
        shutil.rmtree(stage)
    if zip_path.exists():
        zip_path.unlink()
    stage.mkdir(parents=True)

    print(f"Staging {stage}", flush=True)
    pruned = []

    def prune_qt(entry):
        if not qt_prune(entry, include_next_ui=include_next_ui):
            return False
        pruned.append({
            "path": entry.relative_to(site_packages).as_posix(),
            "files": count_files(entry) if entry.is_dir() else 1,
        })
        return True

    def prune_python(entry):
        rel = entry.relative_to(python_dir)
        if len(rel.parts) == 2 and rel.parts[0] == "Lib" and rel.parts[1] in PYTHON_LIB_PRUNE:
            pruned.append({
                "path": f"runtime/python/{rel.as_posix()}",
                "files": count_files(entry) if entry.is_dir() else 1,
            })
            return True
        return False

    print("  runtime/python", flush=True)
    copy_tree(python_dir, stage / "runtime" / "python",
              extra_skip=PYTHON_ROOT_PRUNE, prune=prune_python)
    print("  runtime/python/Lib/site-packages", flush=True)
    copy_tree(site_packages, stage / "runtime" / "python" / "Lib" / "site-packages",
              prune=prune_qt)
    print(f"    pruned {sum(r['files'] for r in pruned)} unused files across {len(pruned)} entries", flush=True)
    print("  link_downloader", flush=True)
    copy_tree(ROOT / "link_downloader", stage / "link_downloader")
    print("  extension", flush=True)
    copy_assets(stage)
    print("  .tools/bin", flush=True)
    copy_tree(bin_dir, stage / ".tools" / "bin")
    channels_dir = validated["channels"]
    if include_next_ui and channels_dir is not None:
        dest = stage / ".tools" / "channels"
        dest.mkdir(parents=True, exist_ok=True)
        for file in CHANNELS_FILES:
            shutil.copy2(channels_dir / file, dest / file)
    shutil.copy2(lock_path, stage / "engines.lock.json")

    write_launchers(stage, include_next_ui)

    third_party = stage / "third_party"
    upstream = None
    for archive in archives:
        if any(PurePosixPath(member).name == "pan-engine.exe"
               for member in archive.get("members", [])):
            upstream = ROOT / ".tools" / "downloads" / archive["name"]
            break
    if base_license is not None:
        third_party.mkdir(parents=True, exist_ok=True)
        (third_party / "ffmpeg-LICENSE.txt").write_bytes(base_license)
    elif upstream is not None and upstream.is_file():
        with zipfile.ZipFile(upstream) as package:
            member = next(
                (name for name in package.namelist()
                 if name.endswith("ffmpeg/LICENSE.txt")),
                None,
            )
            if member:
                third_party.mkdir(parents=True, exist_ok=True)
                (third_party / "ffmpeg-LICENSE.txt").write_bytes(package.read(member))
    rows = "\n".join(
        f"| {record['file']} | {record['version_hint']} | {record['url']} | "
        f"`{record['sha256']}` |"
        for record in engines
    )
    notices = THIRD_PARTY_TEMPLATE.format(engine_rows=rows)
    if (stage / ".tools/channels/LumaChannels.exe").is_file():
        notices += "\nMicrosoft.Web.WebView2 1.0.3537.50 (NuGet) · see .tools/channels/LICENSE.txt and NOTICE.txt.\n"
    write_text(third_party / "THIRD-PARTY.md", notices)

    # Bundle top-level licenses/ with project LICENSE, THIRD-PARTY-NOTICES and
    # discoverable Python package license texts for clean GPLv3 distribution.
    licenses_dir = stage / "licenses"
    licenses_dir.mkdir(parents=True, exist_ok=True)
    for doc_name in ("LICENSE", "THIRD-PARTY-NOTICES.md"):
        src_doc = ROOT / doc_name
        if src_doc.is_file():
            shutil.copy2(src_doc, licenses_dir / doc_name)
    # Keep an identical top-level LICENSE too: scripts/build_inno_setup.py
    # (_verify_source_layout) and scripts/luma_installer.iss (LicenseFile)
    # expect <bundle>/LICENSE when building the installer from this ZIP.
    root_license = ROOT / "LICENSE"
    if root_license.is_file():
        shutil.copy2(root_license, stage / "LICENSE")
    bundled_lic_dir = ROOT / "third_party" / "license_texts"
    if bundled_lic_dir.is_dir():
        for lic_file in sorted(bundled_lic_dir.iterdir()):
            if lic_file.is_file():
                shutil.copy2(lic_file, licenses_dir / lic_file.name)
    if (third_party / "ffmpeg-LICENSE.txt").is_file():
        shutil.copy2(third_party / "ffmpeg-LICENSE.txt", licenses_dir / "ffmpeg-LICENSE.txt")
    pkg_lic_count = 0
    for dist_info in sorted(site_packages.glob("*.dist-info")):
        if not dist_info.is_dir():
            continue
        pkg_out = licenses_dir / "python" / dist_info.name
        for candidate in dist_info.rglob("*"):
            if not candidate.is_file():
                continue
            upper = candidate.name.upper()
            if any(tok in upper for tok in ("LICENSE", "LICENCE", "COPYING", "NOTICE")):
                rel = candidate.relative_to(dist_info)
                dest = pkg_out / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(candidate, dest)
                pkg_lic_count += 1
    write_text(
        licenses_dir / "README.txt",
        "Luma Downloader third-party license bundle\n"
        "==========================================\n"
        "- Project license: LICENSE (GNU GPL v3.0 or later)\n"
        "- Full inventory:  THIRD-PARTY-NOTICES.md\n"
        f"- Collected Python dist-info license files: {pkg_lic_count}\n"
        "- FFmpeg / ffprobe (GPL-3.0-or-later): ffmpeg-LICENSE.txt, ffmpeg-build-info.txt\n"
        "  FFmpeg source commit: https://github.com/FFmpeg/FFmpeg/tree/5993347a1b84a88892ac66a8ef981f7f18e9997c\n"
        "  Upstream binary distribution (v2.8.1, commit 55027f1f05deae12796dea7dd0111db15f23f673):\n"
        "  https://github.com/MoyerZhang-Claude/link-downloader/releases/tag/v2.8.1\n"
        "- pan-engine.exe (GPL-3.0): commit 55027f1f05deae12796dea7dd0111db15f23f673 (pan/cmd/pan-engine)\n"
        "  https://github.com/MoyerZhang-Claude/link-downloader/tree/55027f1f05deae12796dea7dd0111db15f23f673/pan\n"
        "- Deno (MIT): Deno-LICENSE.md, https://github.com/denoland/deno/releases/tag/v2.9.8\n"
        "- Qt / PySide6 (LGPL-3.0-only or GPL): Qt-LGPL-3.0-only.txt, GPL-3.0-only.txt\n"
        "- CPython (PSF-2.0): CPython-LICENSE.txt\n",
    )

    python_version = validated["python"]["actual"]
    manifest = {
        "product": "Luma Downloader · 微光下载器",
        "version": version,
        "target": "windows-x64",
        "format": "portable-zip",
        "entry": "Luma.cmd",
        "created_utc": time.strftime(
            "%Y-%m-%dT%H:%M:%SZ",
            time.gmtime(int(os.environ.get("SOURCE_DATE_EPOCH", time.time()))),
        ),
        "python": {
            "version": expected_python,
            "build": python_dir.name,
            "actual": python_version,
        },
        "qt": {
            "pyside6": find_version(versions, "PySide6-Essentials"),
            "qt": "6.12.0",
            "qml_included": bool(include_next_ui),
        },
        "packages": versions,
        "locks": {
            "engines.lock.json": sha256(lock_path),
            "uv.lock": sha256(uv_lock),
            "pyproject.toml": sha256(pyproject),
            ".python-version": sha256(ROOT / ".python-version"),
        },
        "engines": engines,
        "pruned": {
            "reason": (
                "Dropped unused PySide6 QML modules (VirtualKeyboard, extra Controls styles, "
                "Dialogs, Pdf, 3D, Particles, QtTest) and qmake build objects while retaining "
                "minimal Optical Media Workbench QML whitelist"
                if include_next_ui
                else "PySide6 QML modules and qmake object directories are never "
                     "loaded by this QtWidgets-only application"
            ),
            "entries": pruned,
        },
    }
    write_text(stage / "build-info.json", json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")

    normalise_times(stage)

    files = [path for path in sorted(stage.rglob("*")) if path.is_file()]
    lines = []
    for path in files:
        relative = path.relative_to(stage).as_posix()
        lines.append(f"{sha256(path)}  {relative}")
    write_text(stage / "SHA256SUMS.txt", "\n".join(lines) + "\n")
    files.append(stage / "SHA256SUMS.txt")

    print(f"Zipping {zip_path.name} ({len(files)} files)", flush=True)
    entries = sorted(files, key=lambda item: item.relative_to(stage).as_posix())
    longest = max(entries, key=lambda item: len(item.relative_to(stage).as_posix()))
    longest_relative = longest.relative_to(stage).as_posix()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in entries:
            arcname = f"{archive_name}/{path.relative_to(stage).as_posix()}"
            info = zipfile.ZipInfo(arcname, ZIP_EPOCH)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            with path.open("rb") as source, archive.open(info, "w") as target:
                shutil.copyfileobj(source, target, 1024 * 1024)

    result = {
        "zip": str(zip_path),
        "bytes": zip_path.stat().st_size,
        "sha256": sha256(zip_path),
        "tree": str(stage),
        "files": len(entries),
        "longest_entry": longest_relative,
        "longest_entry_chars": len(longest_relative),
        "pruned_files": sum(record["files"] for record in pruned),
    }
    print(json.dumps(result, indent=2, ensure_ascii=False), flush=True)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(ROOT / "build" / "portable"))
    parser.add_argument(
        "--python",
        default=str(ROOT / ".tools" / "python"
                    / f"cpython-3.12.16-windows-x86_64-none"),
    )
    parser.add_argument("--site-packages", default=str(ROOT / ".venv" / "Lib" / "site-packages"))
    parser.add_argument(
        "--include-next-ui",
        action="store_true",
        help="Keep minimal PySide6/qml whitelist for --next-ui Optical Media Workbench",
    )
    sources = parser.add_mutually_exclusive_group()
    sources.add_argument("--engines", default=str(ROOT / ".tools" / "bin"))
    sources.add_argument("--verified-base", help="Reuse engines from the pinned December 9 portable ZIP")
    arguments = parser.parse_args(argv)
    if arguments.verified_base:
        if Path(arguments.verified_base).resolve().is_relative_to(Path(arguments.out).resolve()):
            parser.error("Use a separate --out folder to preserve the base ZIP")
        with tempfile.TemporaryDirectory() as tmp:
            licence, records = restore_engines(arguments.verified_base, Path(tmp))
            build(arguments.out, Path(arguments.python), Path(arguments.site_packages),
                  Path(tmp), base_license=licence, include_next_ui=arguments.include_next_ui,
                  base_records=records)
        return 0
    build(arguments.out, Path(arguments.python), Path(arguments.site_packages),
          Path(arguments.engines), include_next_ui=arguments.include_next_ui)
    return 0


if __name__ == "__main__":
    sys.exit(main())
