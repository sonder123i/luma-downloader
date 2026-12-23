"""Prove the bundle data guard rejects real credential/SQLite sidecar names.

Everything here is synthetic and disposable: three empty files named
``accounts.dat``, ``history.sqlite3-wal`` and ``history.sqlite3-shm`` in a
temporary directory.  No account, AppData or engine data is read or written.

Run with the project interpreter from the repository root:

    .\\.venv\\Scripts\\python.exe scripts\\portable_checks\\data_guard_probe.py
"""

from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import verify_portable as verifier  # noqa: E402


def run_guard(root):
    before = len(verifier.FAILURES)
    stream = io.StringIO()
    with contextlib.redirect_stdout(stream):
        verifier.check_no_user_data(root, report=True)
    output = stream.getvalue()
    added = verifier.FAILURES[before:]
    del verifier.FAILURES[before:]
    return output, added


def main():
    with tempfile.TemporaryDirectory(prefix="link-guard-") as directory:
        base = Path(directory)
        clean = base / "clean"
        clean.mkdir()
        dirty = base / "dirty"
        dirty.mkdir()
        synthetic = ("accounts.dat", "history.sqlite3-wal", "history.sqlite3-shm")
        for name in synthetic:
            (dirty / name).write_bytes(b"synthetic placeholder, not real data")

        clean_output, clean_added = run_guard(clean)
        dirty_output, dirty_added = run_guard(dirty)
        dirty_hits = verifier.check_no_user_data(dirty, report=False)

    created_status, created_detail = verifier.compare_appdata(
        None, {"accounts.dat": (1, 2)})
    unchanged_status, unchanged_detail = verifier.compare_appdata(
        {"history.sqlite3": (1, 2)}, {"history.sqlite3": (1, 2)})

    # Exercise snapshot_appdata itself with a disposable LOCALAPPDATA: it must
    # return None before the app directory exists and non-None once a synthetic
    # file appears (still stat-only, never opening the file).
    previous_localappdata = os.environ.get("LOCALAPPDATA")
    with tempfile.TemporaryDirectory(prefix="link-appdata-") as directory:
        os.environ["LOCALAPPDATA"] = directory
        try:
            snap_before = verifier.snapshot_appdata()
            created = Path(directory) / "LinkDownloadDesktop"
            created.mkdir()
            (created / "accounts.dat").write_bytes(b"synthetic placeholder")
            snap_after = verifier.snapshot_appdata()
        finally:
            if previous_localappdata is None:
                os.environ.pop("LOCALAPPDATA", None)
            else:
                os.environ["LOCALAPPDATA"] = previous_localappdata
    snapshot_status, snapshot_detail = verifier.compare_appdata(snap_before, snap_after)

    checks = {
        "clean bundle passes": "[PASS] no accounts/user data/downloads" in clean_output
                               and not clean_added,
        "accounts.dat blocked": "accounts.dat" in dirty_output
                                and "no accounts/user data/downloads" in dirty_added,
        "wal blocked": "history.sqlite3-wal" in dirty_output,
        "shm blocked": "history.sqlite3-shm" in dirty_output,
        "dirty bundle fails": bool(dirty_added),
        "all three names returned": set(dirty_hits) == set(synthetic),
        "appdata created becomes FAIL": created_status == "FAIL"
                                        and "accounts.dat" in created_detail,
        "appdata unchanged is metadata-only PASS": unchanged_status == "PASS"
                                                   and "metadata" in unchanged_detail
                                                   and "not read or byte-compared" in unchanged_detail,
        "snapshot before-none after-created fails": snap_before is None
                                                    and snap_after is not None
                                                    and snapshot_status == "FAIL"
                                                    and "accounts.dat" in snapshot_detail,
    }
    for name, ok in checks.items():
        print(f"[{'PASS' if ok else 'FAIL'}] {name}", flush=True)
    print(f"blocked paths: {sorted(dirty_hits)}; synthetic files only", flush=True)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
