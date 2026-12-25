"""R01 low-quota public HTTPS file smoke helper (explicit authorization only).

This prepares the real-environment acceptance step for E02–E06 without touching
any personal media directory. Nothing is fetched unless BOTH ``--authorized`` and
one or two explicit public ``--url`` values are supplied. Output goes into an
isolated work directory under ``.tmp`` (or ``--work-dir``).

Checks per URL:
1. probe/download through the existing general download manager;
2. pause once mid-transfer and resume (when the transfer is still running);
3. verify completed published file exists, report size and SHA-256; compare with
   ``--expect-sha256`` when supplied;
4. create a second task for the same URL with a unique name and cancel it, then
   report whether any product was published (cancelled tasks never publish).

All network failure/slow cases are reported honestly with a non-zero exit code.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            block = f.read(1024 * 1024)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def run_smoke(urls: list[str], work_dir: str | Path, *, resolver=None,
              expect_sha: list[str] | None = None, timeout: int = 120) -> dict:
    """Download each URL into isolated work_dir and return a JSON-able report.

    ``resolver`` is only for offline tests; production callers leave it None so
    the regular public-network resolver is used.
    """
    from link_downloader.downloads.manager import DownloadManager
    from link_downloader.downloads.transport import redact_url

    work = Path(work_dir).resolve()
    out_dir = work / "files"
    out_dir.mkdir(parents=True, exist_ok=True)
    manager = DownloadManager(work / "manager", save_dir=str(out_dir), resolver=resolver)
    manager.update_settings({
        "manager_enabled": True, "max_concurrent_tasks": 1,
        "default_connections": 2, "global_connection_budget": 4,
        "task_connection_budget": 2, "origin_connection_budget": 2,
        "global_speed_bps": 0, "default_engine": "auto",
    })
    report: dict = {"workDir": str(work), "results": [], "ok": True}
    try:
        for idx, url in enumerate(urls):
            entry: dict = {"url": redact_url(url), "status": "not_started"}
            ids = manager.create_tasks([{"url": url}], auto_start=True)
            tid = ids[0]
            paused_once = False
            paused_bytes = 0
            deadline = time.time() + max(10, int(timeout))
            task = None
            while time.time() < deadline:
                task = manager.get_task(tid) or {}
                status = task.get("status")
                if status == "running" and not paused_once and (task.get("transferredBytes") or 0) >= 256 * 1024:
                    manager.pause([tid])
                    time.sleep(0.4)
                    p = manager.get_task(tid) or {}
                    paused_bytes = int(p.get("downloadedBytes") or 0)
                    paused_once = True
                    manager.resume([tid])
                if status in ("completed", "failed", "cancelled"):
                    break
                time.sleep(0.1)
            task = manager.get_task(tid) or task or {}
            entry["status"] = task.get("status")
            entry["pausedMidway"] = paused_once
            entry["pausedBytes"] = paused_bytes
            entry["engineUsed"] = task.get("engineUsed") or ""
            entry["errorCode"] = task.get("errorCode") or ""
            if task.get("status") == "completed":
                path = out_dir / str(task.get("filename") or "")
                if path.is_file():
                    entry["file"] = path.name
                    entry["bytes"] = path.stat().st_size
                    entry["sha256"] = _sha256_file(path)
                    want = (expect_sha[idx] if expect_sha and idx < len(expect_sha) else "") or ""
                    if want.strip():
                        entry["expectedSha256"] = want.strip().lower()
                        entry["sha256Match"] = entry["sha256"] == want.strip().lower()
                        if not entry["sha256Match"]:
                            entry["status"] = "sha256_mismatch"
                            report["ok"] = False
                else:
                    entry["status"] = "missing_product"
                    entry["errorCode"] = "missing_product"
                    report["ok"] = False
            else:
                report["ok"] = False
            # Cancel cleanup: second task for same URL with a distinct target name.
            cancel_entry: dict = {"kind": "cancel_cleanup"}
            try:
                cancel_name = f"r01-cancel-{idx + 1}-{int(time.time())}.bin"
                ids2 = manager.create_tasks([{"url": url, "filename": cancel_name}], auto_start=True)
                tid2 = ids2[0]
                # Give the worker a brief moment, then cancel; never wait for completion.
                time.sleep(0.15)
                manager.cancel([tid2])
                deadline2 = time.time() + 15
                t2 = {}
                while time.time() < deadline2:
                    t2 = manager.get_task(tid2) or {}
                    if t2.get("status") in ("cancelled", "completed", "failed"):
                        break
                    time.sleep(0.05)
                existed = (out_dir / cancel_name).is_file()
                cancel_entry.update({
                    "status": t2.get("status", ""),
                    "publishedProduct": existed,
                    "cleanupOk": not existed or t2.get("status") == "completed",
                })
                if existed and t2.get("status") != "completed":
                    report["ok"] = False
            except Exception as exc:  # noqa: BLE001
                cancel_entry.update({"status": "error", "error": type(exc).__name__})
            entry["cancelCheck"] = cancel_entry
            report["results"].append(entry)
    finally:
        try:
            manager.shutdown()
        except Exception:
            pass
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", action="append", default=[], help="Public HTTPS file URL (1-2; explicit user target)")
    ap.add_argument("--expect-sha256", action="append", default=[], help="Expected SHA-256 in the same order as --url")
    ap.add_argument("--work-dir", default=str(ROOT / ".tmp" / "release-r01" / "public-file"),
                    help="Isolated work directory (default .tmp/release-r01/public-file)")
    ap.add_argument("--timeout", type=int, default=120, help="Per-URL timeout seconds")
    ap.add_argument("--authorized", action="store_true", help="Explicit user authorization to access public URLs")
    ap.add_argument("--clean", action="store_true", help="Remove the isolated work dir before running")
    args = ap.parse_args(argv)
    urls = [u.strip() for u in args.url if u.strip()]
    if not args.authorized:
        print(json.dumps({
            "ok": False, "status": "authorization_required",
            "plan": {"urls": len(urls), "workDir": args.work_dir,
                     "note": "Pass --authorized plus 1-2 explicitly approved public HTTPS URLs; "
                             "never point this at private/authenticated links or personal media dirs."},
        }, ensure_ascii=False, indent=2))
        return 2
    if not urls or len(urls) > 2:
        print(json.dumps({"ok": False, "status": "invalid_urls",
                          "note": "Provide 1-2 explicit public HTTPS file URLs."}, ensure_ascii=False), file=sys.stderr)
        return 2
    work = Path(args.work_dir)
    if args.clean and work.is_dir():
        shutil.rmtree(work)
    report = run_smoke(urls, work, expect_sha=args.expect_sha256, timeout=args.timeout)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
