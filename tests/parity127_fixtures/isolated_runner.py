"""Run one acceptance case in a fresh, fully isolated interpreter.

Invoked as a subprocess by the thin unittest wrappers so that:
  * the parent test process never mutates its environment (safe under
    `unittest discover` together with the existing suites);
  * every user-writable location is redirected BEFORE PySide6 is imported
    (QStandardPaths caches its resolution on first use);
  * each case gets its own data dir, output dir, worker log and AppData.

    python -B isolated_runner.py --module-file <cases.py> --case <name> \
        --base <isolated dir> [--list]

Prints a single JSON line: {"ok": bool, "case": name, "error": "..."}
Exit code 0 only when the case passed.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"
for entry in (str(ROOT), str(TESTS)):
    if entry not in sys.path:
        sys.path.insert(0, entry)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _norm(path) -> str:
    return str(path).replace("\\", "/").lower()


def _provenance() -> dict:
    """Record which product files this isolated interpreter really imported."""
    live = _norm(ROOT) + "/"
    modules = {}
    for name in ("link_downloader", "link_downloader.next_ui.controller",
                 "link_downloader.next_ui.media_parity",
                 "link_downloader.next_ui.attachment_parity",
                 "link_downloader.next_ui.attachments_queue",
                 "link_downloader.next_ui.desktop_parity",
                 "link_downloader.video_queue", "link_downloader.download_job",
                 "link_downloader.settings", "link_downloader.worker"):
        mod = sys.modules.get(name)
        if mod is None or not getattr(mod, "__file__", None):
            continue
        path = Path(mod.__file__).resolve()
        modules[name] = {"file": str(path), "sha256": _sha256(path),
                         "under_live_root": _norm(path).startswith(live)}
    qml = None
    harness_mod = sys.modules.get("parity127_fixtures.harness")
    if harness_mod is not None and getattr(harness_mod, "MAIN_QML", None):
        qml = Path(harness_mod.MAIN_QML).resolve()
    support_mod = sys.modules.get("parity127_fixtures.support")
    samples = {
        "assets_dir": str(getattr(support_mod, "SAMPLES", "")),
        "certs_dir": str(getattr(support_mod, "CERTS", "")),
        "run_root": os.environ.get("PARITY127_RUN_ROOT"),
    }
    return {
        "parity127_product_root": os.environ.get("PARITY127_PRODUCT_ROOT"),
        "modules": modules,
        "qml_main": str(qml) if qml else None,
        "qml_main_sha256": _sha256(qml) if qml and qml.is_file() else None,
        "qml_under_live_root": bool(qml and _norm(qml).startswith(live)),
        "sample_paths": samples,
        "run_root": os.environ.get("PARITY127_RUN_ROOT"),
        "python": sys.executable,
        "cwd": os.getcwd(),
        "live_root": str(ROOT),
    }


def _load_case_module(path: Path):
    """Import a case module.  Files inside tests/parity127_fixtures are
    imported as package modules; external files (the pending future cases)
    only use absolute imports of the shared fixtures."""
    import importlib
    path = path.resolve()
    pkg_dir = (TESTS / "parity127_fixtures").resolve()
    if path.parent == pkg_dir:
        return importlib.import_module(f"parity127_fixtures.{path.stem}")
    spec = importlib.util.spec_from_file_location(f"parity127_case_{path.stem}", str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--module-file", required=True)
    parser.add_argument("--case", default="")
    parser.add_argument("--base", required=True)
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()

    base = Path(args.base)
    if not str(base.resolve()).lower().startswith(str((ROOT / ".tmp" / "parity127").resolve()).lower()):
        print(json.dumps({"ok": False, "case": args.case, "error": f"refusing base outside group temp: {base}"}, ensure_ascii=False))
        return 2
    # A child must belong to a run tree whose owner lock is alive and matches.
    from parity127_fixtures import runpaths
    run_root = os.environ.get("PARITY127_RUN_ROOT", "").strip()
    if run_root:
        try:
            runpaths.check_owner(run_root)
        except SystemExit as error:
            print(json.dumps({"ok": False, "case": args.case, "error": str(error)}, ensure_ascii=False))
            return 2
        layout_work = (Path(run_root) / "work").resolve()
        if not str(base.resolve()).lower().startswith(str(layout_work).lower()):
            print(json.dumps({"ok": False, "case": args.case,
                              "error": f"base is not below the run work dir: {base} (run {run_root})"}, ensure_ascii=False))
            return 2
    # Isolate BEFORE importing Qt / the product (envsetup only touches env vars).
    from parity127_fixtures import envsetup
    envsetup.prepare(base)
    envsetup.prefer_product_root()

    # Copy/locate the module; import happens below in the isolated env.
    module = _load_case_module(Path(args.module_file))
    cases = dict(getattr(module, "CASES", None) or {
        name: fn for name, fn in vars(module).items()
        if name.startswith("case_") and callable(fn)})
    if args.list:
        print(json.dumps({"cases": sorted(cases)}, ensure_ascii=False))
        return 0
    fn = cases.get(args.case)
    if fn is None:
        print(json.dumps({"ok": False, "case": args.case, "error": f"unknown case; have {sorted(cases)}"}, ensure_ascii=False))
        return 2
    # Each case gets its own sub-directory of files (data/out/worker logs).
    run_dir = base / "run"
    shutil.rmtree(run_dir, ignore_errors=True)
    run_dir.mkdir(parents=True, exist_ok=True)
    os.environ["PARITY127_CASE_RUN_DIR"] = str(run_dir)
    try:
        info = fn() or {}
    except BaseException as error:  # noqa: BLE001 - report every failure to the parent
        tb = traceback.format_exc()
        print(json.dumps({"ok": False, "case": args.case, "error": f"{type(error).__name__}: {error}",
                          "traceback": tb, "provenance": _provenance()}, ensure_ascii=False))
        return 1
    print(json.dumps({"ok": True, "case": args.case, "info": info,
                      "provenance": _provenance()}, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
