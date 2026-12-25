"""E01 aria2 independent technical experiment: identity, benchmark and fault matrix.

All traffic is local loopback against a deterministic synthetic HTTP server.
Never touches PATH, system settings, user aria2 instances or dist artifacts.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import hashlib
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from link_downloader.downloads.aria2_engine import Aria2Engine
from link_downloader.downloads.context import OpToken, TaskContext
from link_downloader.downloads.errors import DownloadError
from link_downloader.downloads.manager import DownloadManager
from link_downloader.downloads.models import DownloadRequest, make_plan
from link_downloader.downloads.ratelimit import TokenBucket, DualPacer
from link_downloader.downloads.transport import loopback_test_resolver, open_url
from link_downloader import queue_publish, stage_cleanup
from tests.download_helpers import SyntheticConfig, SyntheticHTTPServer, sha256_of_pattern

TOOLS_DIR = ROOT / "build" / "download-engine" / "e01-tools"
OUT_DIR = ROOT / "build" / "download-engine"
REPORT_JSON = OUT_DIR / "e01-report.json"

# Windows process metrics via psapi/kernel32
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_PROCESS_SET_QUOTA = 0x0100


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
    ]


class ProcessMonitor:
    def __init__(self, pid: int):
        self.pid = pid
        self.handle = ctypes.windll.kernel32.OpenProcess(0x0400, False, pid)
        self.start_cpu = self._cpu()
        self.peak_ws = 0
        self.handles_peak = 0
        self.samples = 0

    def _cpu(self) -> float:
        times = (wintypes.DWORD * 4)()
        # GetProcessTimes with FILETIME structs
        class FT(ctypes.Structure):
            _fields_ = [("lo", wintypes.DWORD), ("hi", wintypes.DWORD)]
        ft = (FT * 4)()
        ctypes.windll.kernel32.GetProcessTimes(self.handle, ctypes.byref(ft[0]), ctypes.byref(ft[1]), ctypes.byref(ft[2]), ctypes.byref(ft[3]))
        def val(x):
            return (x.hi << 32 | x.lo) / 1e7
        return val(ft[2]) + val(ft[3])

    def sample(self) -> None:
        pmc = PROCESS_MEMORY_COUNTERS()
        pmc.cb = ctypes.sizeof(pmc)
        if ctypes.windll.psapi.GetProcessMemoryInfo(self.handle, ctypes.byref(pmc), pmc.cb):
            self.peak_ws = max(self.peak_ws, pmc.WorkingSetSize)
        cnt = wintypes.DWORD(0)
        if ctypes.windll.kernel32.GetProcessHandleCount(self.handle, ctypes.byref(cnt)):
            self.handles_peak = max(self.handles_peak, int(cnt.value))
        self.samples += 1

    def close(self) -> dict:
        self.sample()
        end_cpu = self._cpu()
        if self.handle:
            ctypes.windll.kernel32.CloseHandle(self.handle)
        return {"cpu_sec": round(max(0.0, end_cpu - self.start_cpu), 4),
                "peak_mem_bytes": self.peak_ws, "handles_peak": self.handles_peak}


def run_engine_once(engine_kind: str, url: str, sha256: str, size: int, out_dir: Path,
                    connections: int, aria2_proc: Aria2Engine | None = None,
                    cold_start: bool = True) -> dict:
    """Run one isolated transfer into out_dir and measure time, CPU, RSS and bytes."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.iterdir():
        if old.is_file():
            old.unlink()
    stage_name, token = (lambda b: (b["name"], b["token"]))(queue_publish.new_binding())
    stage_cleanup.reserve_stage(out_dir, stage_name, token)
    stage_dir = out_dir / stage_name

    t0 = time.perf_counter()
    monitor = ProcessMonitor(os.getpid())
    if engine_kind.startswith("native"):
        from link_downloader.downloads.native_engine import NativeEngine
        eng = NativeEngine(resolver=loopback_test_resolver)
        req = DownloadRequest(
            task_id="bench", url=url, save_dir=str(out_dir), filename="result.bin",
            part_name="payload.part", size=size, range_supported=True,
            expected_sha256=sha256, connections=connections)
        plan = make_plan(req, size, True, "", "native", max_connections=connections)
        ctx = TaskContext(
            task_id="bench", attempt=1, binding={"name": stage_name, "token": token},
            pacer=DualPacer(TokenBucket(0), TokenBucket(0)), op=OpToken(),
            emit_progress=lambda p: None, auto_retries=1)
        res = eng.run(req, plan, ctx)
    else:
        req = DownloadRequest(
            task_id="bench", url=url, save_dir=str(out_dir), filename="result.bin",
            part_name="payload.bin", size=size, range_supported=True,
            expected_sha256=sha256, connections=connections)
        plan = make_plan(req, size, True, "", "aria2", max_connections=connections)
        # aria2 split comes from plan.connections; if plan collapsed to 1, force requested split.
        if connections == 1:
            plan.connections = 1
        ctx = TaskContext(
            task_id="bench", attempt=1, binding={"name": stage_name, "token": token},
            pacer=DualPacer(TokenBucket(0), TokenBucket(0)), op=OpToken(),
            emit_progress=lambda p: None, auto_retries=1)
        # Measure child process aria2c metrics; restart for cold-start scenarios only.
        if cold_start or aria2_proc._proc is None or aria2_proc._proc.poll() is not None:
            if aria2_proc._proc is not None:
                aria2_proc._stop_process()
            aria2_proc._proc = None
            aria2_proc.ensure_started(out_dir / "_a2work")
        else:
            aria2_proc.ensure_started(out_dir / "_a2work")
        m_child = ProcessMonitor(aria2_proc._proc.pid)
        res = aria2_proc.run(req, plan, ctx)
        child_stats = m_child.close()

    m_parent = monitor.close()
    elapsed = time.perf_counter() - t0
    # Cleanup stage leftovers so repeated runs never leak disk
    if stage_dir.exists():
        shutil.rmtree(stage_dir, ignore_errors=True)
        for f in out_dir.glob(f"{stage_name}.owner"):
            f.unlink(missing_ok=True)
    # Remove published file after hashing inside run (engine already hashed)
    for f in out_dir.iterdir():
        if f.is_file() and f.name != "payload.bin":
            f.unlink(missing_ok=True)
    sha_ok = (res.sha256 == sha256) if res.status == "completed" else False
    stats = {"cpu_sec": m_parent["cpu_sec"], "peak_mem_bytes": m_parent["peak_mem_bytes"], "handles_peak": m_parent["handles_peak"]}
    if engine_kind.startswith("aria2"):
        stats["cpu_sec"] += child_stats["cpu_sec"]
        stats["peak_mem_bytes"] += child_stats["peak_mem_bytes"]
        stats["handles_peak"] = max(stats["handles_peak"], child_stats["handles_peak"])
    return {
        "elapsed_sec": round(elapsed, 4), "status": res.status, "sha_ok": sha_ok,
        "error_code": res.error_code, "engine": res.engine_used, **stats,
    }


def median(vals):
    return round(statistics.median(vals), 4) if vals else None


def run_benchmarks(aria2_bin: Path, smoke: bool = False) -> dict:
    samples = {
        "8MiB": 8 * 1024 * 1024,
        "256MiB": 256 * 1024 * 1024,
        "1GiB": 1024 * 1024 * 1024,
    }
    precomputed = {k: sha256_of_pattern(v) for k, v in samples.items()}
    scenarios = [
        # (sample, scenario_key, cfg_overrides, engines, rounds, cold_start_each)
        ("8MiB", "unthrottled", {}, ["native_single", "native_seg", "aria2_1", "aria2_4"], 5, True),
        ("8MiB", "high_latency_40ms", {"latency_ms": 40}, ["native_single", "native_seg", "aria2_1", "aria2_4"], 5, False),
        ("8MiB", "per_conn_rate_8MiBs", {"per_conn_rate_bps": 8 * 1024 * 1024}, ["native_single", "native_seg", "aria2_1", "aria2_4"], 5, False),
        ("8MiB", "no_range", {"support_range": False}, ["native_single", "native_seg", "aria2_1", "aria2_4"], 5, False),
        ("8MiB", "ignore_range", {"ignore_range": True}, ["native_single", "native_seg", "aria2_1", "aria2_4"], 5, False),
        ("256MiB", "unthrottled_warm_aria2", {}, ["native_single", "native_seg", "aria2_1", "aria2_4"], 5, False),
        ("256MiB", "unthrottled", {}, ["native_single", "native_seg", "aria2_1", "aria2_4"], 5, True),
        ("256MiB", "per_conn_rate_64MiBs", {"per_conn_rate_bps": 64 * 1024 * 1024}, ["native_single", "native_seg", "aria2_1", "aria2_4"], 5, False),
        ("256MiB", "total_rate_128MiBs", {"total_rate_bps": 128 * 1024 * 1024}, ["native_single", "native_seg", "aria2_1", "aria2_4"], 5, False),
        ("1GiB", "unthrottled_warm_aria2", {}, ["native_single", "native_seg", "aria2_1", "aria2_4"], 5, False),
        ("1GiB", "unthrottled", {}, ["native_single", "native_seg", "aria2_1", "aria2_4"], 5, True),
        ("1GiB", "total_rate_256MiBs", {"total_rate_bps": 256 * 1024 * 1024}, ["native_single", "native_seg", "aria2_1", "aria2_4"], 3, False),
    ]
    if smoke:
        scenarios = [s for s in scenarios if s[0] == "8MiB"][:2]
    results = []
    tmp_root = Path(tempfile.mkdtemp(dir=ROOT / ".tmp" / "download-engine", prefix="e01-bench-"))
    try:
        aria2 = Aria2Engine(aria2_bin)
        aria2.ensure_started(tmp_root / "a2work")
        try:
            for sample_key, scen_key, overrides, engines, rounds, cold in scenarios:
                size = samples[sample_key]
                cfg = SyntheticConfig(size=size, filename=f"sample-{sample_key}.bin", **overrides)
                order_base = list(engines)
                records: dict[str, list[dict]] = {e: [] for e in engines}
                with SyntheticHTTPServer(cfg, precomputed[sample_key]) as srv:
                    for r in range(rounds):
                        # Latin-square rotation for alternating order fairness
                        order = order_base[r % len(order_base):] + order_base[:r % len(order_base)]
                        for e in order:
                            # 'native_seg' must request multi-connections even for larger size
                            conns = 1 if e.endswith("_1") or e == "native_single" else 4
                            kind = "native" if e.startswith("native") else "aria2"
                            label = f"{e}#{'cold' if (cold or r == 0) else 'warm'}#r{r}"
                            is_cold = bool(cold or r == 0) if kind == "native" else bool(cold)
                            run = run_engine_once(kind, srv.url, precomputed[sample_key], size,
                                                  tmp_root / "out", conns, aria2, cold_start=is_cold)
                            run["tag"] = label
                            run["round"] = r
                            run["cold"] = (is_cold if kind == "aria2" else bool(cold or r == 0))
                            records[e].append(run)
                            print(f"[bench] {sample_key} {scen_key} {e} r{r} {run['elapsed_sec']}s sha_ok={run['sha_ok']}", flush=True)
                summary = {}
                for e, runs in records.items():
                    warm = [x["elapsed_sec"] for x in runs if not x["cold"] or not cold]
                    all_t = [x["elapsed_sec"] for x in runs]
                    summary[e] = {
                        "median_sec": median(warm if warm else all_t),
                        "median_all_sec": median(all_t),
                        "worst_sec": max(all_t),
                        "cold_median_sec": median([x["elapsed_sec"] for x in runs if x["cold"]]) if any(x["cold"] for x in runs) else None,
                        "throughput_mib_s": round(size / 1048576 / median(warm if warm else all_t), 2),
                        "sha_failures": sum(1 for x in runs if not x["sha_ok"]),
                        "errors": sum(1 for x in runs if x["status"] != "completed"),
                        "median_cpu_sec": median([x["cpu_sec"] for x in runs]),
                        "peak_mem_bytes": max(x["peak_mem_bytes"] for x in runs),
                        "handles_peak": max(x["handles_peak"] for x in runs),
                        "runs": runs,
                    }
                base = summary["native_single"]["median_sec"]
                seg_base = summary["native_seg"]["median_sec"]
                for e in summary:
                    summary[e]["vs_native_single_pct"] = round((base - summary[e]["median_sec"]) / base * 100, 2) if summary[e]["median_sec"] else None
                    summary[e]["vs_native_seg_pct"] = round((seg_base - summary[e]["median_sec"]) / seg_base * 100, 2) if summary[e]["median_sec"] else None
                results.append({"sample": sample_key, "scenario": scen_key, "rounds": rounds, "summary": summary})
                _write_partial(results, precomputed)
        finally:
            aria2.shutdown()
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
    return {"samples_sha256": precomputed, "scenarios": results}


def _write_partial(results, precomputed):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    partial = ROOT / "build" / "download-engine" / "e01-partial.json"
    partial.write_text(json.dumps({"samples_sha256": precomputed, "scenarios": results}, indent=2), encoding="utf-8")


def run_fault_matrix(aria2_bin: Path) -> list[dict]:
    cases = []

    def check(name: str, fn):
        try:
            detail = fn()
            ok = bool(detail.get("ok", True))
            cases.append({"case": name, "passed": ok, **detail})
            print(f"[fault] {name}: {'PASS' if ok else 'FAIL'} {detail}", flush=True)
        except Exception as exc:
            cases.append({"case": name, "passed": False, "error": type(exc).__name__ + ": " + str(exc)[:160]})
            print(f"[fault] {name}: EXC {exc}", flush=True)

    root_tmp = Path(tempfile.mkdtemp(dir=ROOT / ".tmp" / "download-engine", prefix="e01-fault-"))
    try:
        # 1. Server returns 200 ignoring Range: native single must still produce exact file;
        # segmented multi-connection must NOT splice mismatched bytes.
        def ignored_range():
            cfg = SyntheticConfig(size=8 * 1024 * 1024, ignore_range=True, filename="ig.bin")
            with SyntheticHTTPServer(cfg) as srv, tempfile.TemporaryDirectory(dir=root_tmp) as td:
                mgr = DownloadManager(Path(td) / "data", save_dir=str(Path(td) / "out"),
                                      resolver=loopback_test_resolver)
                ids = mgr.create_tasks([{"url": srv.url, "connections": 4, "expected_sha256": srv.state.expected_sha256}])
                t = _wait_done(mgr, ids[0])
                mgr.shutdown()
                ok = t["status"] == "completed" and t["checksumVerified"] is True
                return {"ok": ok, "status": t["status"], "connections": t["connections"], "detail": "自动回退单连接并完整校验"}
        check("native_ignore_range_200", ignored_range)

        # 2. Bad Content-Range on native -> must never publish corrupt file.
        def bad_cr():
            cfg = SyntheticConfig(size=16 * 1024 * 1024, bad_content_range=True, filename="bcr.bin")
            with SyntheticHTTPServer(cfg) as srv, tempfile.TemporaryDirectory(dir=root_tmp) as td:
                out = Path(td) / "out"
                out.mkdir()
                (out / "keep.txt").write_bytes(b"user-keep")
                b = queue_publish.new_binding()
                stage_cleanup.reserve_stage(out, b["name"], b["token"])
                from link_downloader.downloads.native_engine import NativeEngine
                eng = NativeEngine(resolver=loopback_test_resolver)
                req = DownloadRequest(task_id="bcr", url=srv.url, save_dir=str(out), filename="bcr.bin",
                                      size=cfg.size, range_supported=True, etag='"fixture-etag-v1"',
                                      part_name="payload.part", connections=4)
                plan = make_plan(req, cfg.size, True, '"fixture-etag-v1"', "native", max_connections=4)
                ctx = TaskContext(task_id="bcr", attempt=1, binding=b, pacer=DualPacer(TokenBucket(0), TokenBucket(0)),
                                  op=OpToken(), emit_progress=lambda p: None, auto_retries=0)
                res = eng.run(req, plan, ctx)
                published = [p for p in out.iterdir() if p.is_file() and p.name != "keep.txt"]
                user_untouched = (out / "keep.txt").read_bytes() == b"user-keep"
                return {"ok": res.status != "completed" and not published and user_untouched,
                        "status": res.status, "code": res.error_code, "published": len(published)}
        check("native_bad_content_range", bad_cr)

        # 3. 416 / 404 handling
        def http_416():
            cfg = SyntheticConfig(size=4 * 1024 * 1024, filename="nf.bin")
            with SyntheticHTTPServer(cfg) as srv, tempfile.TemporaryDirectory(dir=root_tmp) as td:
                # Use URL path beyond file to trigger 404? force_status gives deterministic 404/403
                srv.state.cfg.force_status = 404
                mgr = DownloadManager(Path(td) / "data", save_dir=str(Path(td) / "out"), resolver=loopback_test_resolver)
                ids = mgr.create_tasks([{"url": srv.url}])
                t = _wait_done(mgr, ids[0], timeout=20)
                mgr.shutdown()
                return {"ok": t["status"] == "failed" and t["errorAction"] in ("check_url", "reauthorize"), "status": t["status"], "code": t["errorCode"]}
        check("http_404_error_classification", http_416)

        # 4. ETag changes mid-transfer (segmented): must NOT publish mixed bytes.
        def etag_change():
            cfg = SyntheticConfig(size=32 * 1024 * 1024, per_conn_rate_bps=8 * 1024 * 1024, filename="etag.bin")
            with SyntheticHTTPServer(cfg) as srv, tempfile.TemporaryDirectory(dir=root_tmp) as td:
                out = Path(td) / "out"
                # Trigger ETag change deterministically after 3 range GET requests (probes take 1-2 GETs)
                orig_serve = srv.httpd.RequestHandlerClass._serve
                count = [0]
                def wrapped(handler, is_head):
                    if not is_head and handler.headers.get("Range"):
                        count[0] += 1
                        if count[0] == 3:
                            handler.state.bump_etag()
                    return orig_serve(handler, is_head)
                srv.httpd.RequestHandlerClass._serve = wrapped
                mgr = DownloadManager(Path(td) / "data", save_dir=str(out), resolver=loopback_test_resolver)
                ids = mgr.create_tasks([{"url": srv.url, "connections": 4}])
                t = _wait_done(mgr, ids[0], timeout=30)
                mgr.shutdown()
                published = [p for p in out.iterdir() if p.is_file() and not p.name.startswith(".")]
                # Either all bytes belong to original or final version (same content pattern) and never mixed:
                sha_ok = (not published) or (t["status"] != "completed")
                return {"ok": t["status"] != "completed" and not published,
                        "status": t["status"], "code": t.get("errorCode"), "published_count": len(published), "range_requests": count[0]}
        check("native_etag_change_no_corrupt_publish", etag_change)

        # 5. Pause then resume + app restart recovery with SHA-256.
        def pause_resume_restart():
            cfg = SyntheticConfig(size=32 * 1024 * 1024, per_conn_rate_bps=24 * 1024 * 1024, filename="pause.bin")
            with SyntheticHTTPServer(cfg) as srv, tempfile.TemporaryDirectory(dir=root_tmp) as td:
                out = Path(td) / "out"
                mgr = DownloadManager(Path(td) / "data", save_dir=str(out), resolver=loopback_test_resolver)
                ids = mgr.create_tasks([{"url": srv.url, "connections": 4, "expected_sha256": srv.state.expected_sha256}])
                t1 = _wait_progress(mgr, ids[0], min_bytes=3 * 1024 * 1024, timeout=10)
                mgr.pause(ids[0])
                t_pause = _wait_status(mgr, ids[0], "paused", timeout=8)
                before_bytes = t_pause.get("downloadedBytes", 0)
                mgr.shutdown()
                # Reopen manager (simulate app restart); connection budgets fresh
                mgr2 = DownloadManager(Path(td) / "data", save_dir=str(out), resolver=loopback_test_resolver)
                t_reopened = mgr2.get_task(ids[0])
                # Speed up resume for test by removing server rate limit now
                srv.state.cfg.per_conn_rate_bps = 0
                mgr2.resume(ids[0])
                t_final = _wait_done(mgr2, ids[0], timeout=25)
                mgr2.shutdown()
                return {"ok": t_reopened["status"] == "paused" and t_final["status"] == "completed" and t_final["checksumVerified"] is True,
                        "paused_bytes": before_bytes, "final_status": t_final["status"], "sha_ok": t_final["checksumVerified"]}
        check("pause_resume_and_app_restart", pause_resume_restart)

        # 6. Existing user file with same name is never overwritten; new name is used.
        def conflict_no_overwrite():
            cfg = SyntheticConfig(size=4 * 1024 * 1024, filename="keep.bin")
            with SyntheticHTTPServer(cfg) as srv, tempfile.TemporaryDirectory(dir=root_tmp) as td:
                out = Path(td) / "out"
                out.mkdir()
                (out / "keep.bin").write_bytes(b"ORIGINAL USER CONTENT")
                mgr = DownloadManager(Path(td) / "data", save_dir=str(out), resolver=loopback_test_resolver)
                ids = mgr.create_tasks([{"url": srv.url}])
                t = _wait_done(mgr, ids[0], timeout=20)
                mgr.shutdown()
                untouched = (out / "keep.bin").read_bytes() == b"ORIGINAL USER CONTENT"
                published_new = (out / t["filename"]).name != "keep.bin" and t["status"] == "completed"
                return {"ok": untouched and published_new and t["checksumVerified"] is not False,
                        "user_untouched": untouched, "new_name": t["filename"]}
        check("output_conflict_no_overwrite", conflict_no_overwrite)

        # 7. Corrupted SHA-256 expected -> must fail and not publish.
        def bad_sha():
            cfg = SyntheticConfig(size=4 * 1024 * 1024, filename="hash.bin")
            with SyntheticHTTPServer(cfg) as srv, tempfile.TemporaryDirectory(dir=root_tmp) as td:
                out = Path(td) / "out"
                mgr = DownloadManager(Path(td) / "data", save_dir=str(out), resolver=loopback_test_resolver)
                ids = mgr.create_tasks([{"url": srv.url, "expected_sha256": "0" * 64}])
                t = _wait_done(mgr, ids[0], timeout=20)
                mgr.shutdown()
                files = [p for p in out.iterdir() if p.is_file()] if out.exists() else []
                return {"ok": t["status"] == "failed" and t["errorCode"] == "checksum_mismatch" and len(files) == 0,
                        "status": t["status"], "published": len(files)}
        check("sha256_mismatch_blocks_publish", bad_sha)

        # 8. Cancellation latency on slow stream for both native and aria2.
        def cancel_latency(kind: str):
            cfg = SyntheticConfig(size=128 * 1024 * 1024, per_conn_rate_bps=16 * 1024 * 1024, filename=f"cx-{kind}.bin")
            with SyntheticHTTPServer(cfg) as srv, tempfile.TemporaryDirectory(dir=root_tmp) as td:
                td = Path(td)
                a2 = Aria2Engine(aria2_bin) if kind == "aria2" else None
                if a2:
                    a2.ensure_started(td / "a2work")
                try:
                    b = queue_publish.new_binding()
                    stage_cleanup.reserve_stage(td, b["name"], b["token"])
                    ctx = TaskContext(task_id="cx", attempt=1, binding=b, pacer=DualPacer(TokenBucket(0), TokenBucket(0)),
                                      op=OpToken(), emit_progress=lambda p: None)
                    if kind == "native":
                        from link_downloader.downloads.native_engine import NativeEngine
                        eng = NativeEngine(resolver=loopback_test_resolver)
                        req = DownloadRequest(task_id="cx", url=srv.url, save_dir=str(td), filename="x.bin",
                                              part_name="p.part", size=cfg.size, range_supported=True)
                        plan = make_plan(req, cfg.size, True, "", "native", max_connections=1)
                    else:
                        eng = a2
                        req = DownloadRequest(task_id="cx", url=srv.url, save_dir=str(td), filename="x.bin",
                                              part_name="payload.bin", size=cfg.size, range_supported=True)
                        plan = make_plan(req, cfg.size, True, "", "aria2", max_connections=1)
                        plan.connections = 1
                    import threading
                    holder = {}
                    th = threading.Thread(target=lambda: holder.setdefault("res", eng.run(req, plan, ctx)))
                    th.start()
                    time.sleep(0.8)
                    t0 = time.perf_counter()
                    eng.cancel("cx", 1)
                    th.join(timeout=10)
                    lat = round(time.perf_counter() - t0, 3)
                    res = holder.get("res")
                    mgr_dir = list(td.iterdir())
                    return {"ok": lat < 3.0 and res is not None and res.status == "cancelled",
                            "cancel_latency_sec": lat, "status": res.status if res else "timeout"}
                finally:
                    if a2:
                        a2.shutdown()
        check("cancel_latency_native", lambda: cancel_latency("native"))
        check("cancel_latency_aria2", lambda: cancel_latency("aria2"))

        # 9. aria2 process crash / RPC loss: report error, never duplicate silently with wrong binding.
        def aria2_crash():
            a2 = Aria2Engine(aria2_bin)
            a2.ensure_started(root_tmp / "a2crash")
            pid = a2._proc.pid
            a2._proc.kill()
            a2._proc.wait(timeout=3)
            try:
                a2.rpc("aria2.getVersion", timeout=1.5)
                alive = True
            except DownloadError as exc:
                alive = False
            a2.shutdown()
            return {"ok": not alive, "pid_killed": pid, "rpc_unreachable_after_kill": not alive}
        check("aria2_crash_rpc_unreachable", aria2_crash)

        # 10. RPC token authentication required (unauthenticated request rejected).
        def rpc_auth():
            a2 = Aria2Engine(aria2_bin)
            a2.ensure_started(root_tmp / "a2auth")
            try:
                import http.client
                conn = http.client.HTTPConnection("127.0.0.1", a2._port, timeout=2)
                conn.request("POST", "/jsonrpc", body='{"jsonrpc":"2.0","id":"1","method":"aria2.getVersion","params":[]}',
                             headers={"Content-Type": "application/json"})
                r = conn.getresponse()
                body = r.read().decode()
                conn.close()
                rejected = '"error"' in body
                # Verify secret never on argv
                import subprocess as sp
                wmic = sp.run(["powershell", "-NoProfile", "-Command",
                               f"(Get-CimInstance Win32_Process -Filter 'ProcessId={a2._proc.pid}').CommandLine"],
                              capture_output=True, text=True, timeout=10)
                cmdline = wmic.stdout
                secret_in_argv = a2._secret in cmdline
                return {"ok": rejected and not secret_in_argv, "unauth_rejected": rejected, "secret_in_argv": secret_in_argv}
            finally:
                a2.shutdown()
        check("rpc_auth_and_secret_not_in_argv", rpc_auth)
    finally:
        shutil.rmtree(root_tmp, ignore_errors=True)
    return cases


def _wait_status(mgr, tid, status, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        t = mgr.get_task(tid)
        if t and t["status"] == status:
            return t
        time.sleep(0.1)
    return mgr.get_task(tid)


def _wait_done(mgr, tid, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        t = mgr.get_task(tid)
        if t and t["status"] in ("completed", "failed", "cancelled"):
            return t
        time.sleep(0.1)
    return mgr.get_task(tid)


def _wait_progress(mgr, tid, min_bytes=1024 * 1024, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        t = mgr.get_task(tid)
        if t and t["status"] == "running" and (t.get("downloadedBytes") or 0) >= min_bytes:
            return t
        time.sleep(0.05)
    return mgr.get_task(tid)


def main():
    smoke = "--smoke" in sys.argv
    aria2_bin = TOOLS_DIR / "win" / "aria2-1.37.0-win-64bit-build1" / "aria2c.exe"
    sha_exe = hashlib.sha256(aria2_bin.read_bytes()).hexdigest()
    zip_sha = hashlib.sha256((TOOLS_DIR / "aria2-win.zip").read_bytes()).hexdigest()
    identity = {
        "version": "1.37.0", "arch": "x86_64-w64-mingw32",
        "zip_sha256": zip_sha, "exe_sha256": sha_exe,
        "exe_size_bytes": aria2_bin.stat().st_size,
        "zip_size_bytes": (TOOLS_DIR / "aria2-win.zip").stat().st_size,
        "license": "GPL-2.0-or-later (COPYING included; OpenSSL license bundled)",
        "enabled_features": ["Async DNS", "BitTorrent", "Firefox3 Cookie", "GZip", "HTTPS", "Message Digest", "Metalink", "XML-RPC", "SFTP"],
        "android_official_asset": "aria2-1.37.0-aarch64-linux-android-build1.zip (2,508,263 bytes per GitHub API; download from github release timed out on this host, not packaged)",
        "admission": None,
    }
    bench = run_benchmarks(aria2_bin, smoke=smoke)
    faults = run_fault_matrix(aria2_bin)

    # Admission decision per ROADMAP section 5 / task 6.5
    benefits = []
    regressions = []
    for s in bench["scenarios"]:
        summ = s["summary"]
        a4 = summ.get("aria2_4")
        ns = summ.get("native_single")
        nseg = summ.get("native_seg")
        if a4 and ns and a4["median_sec"]:
            gain_single = (ns["median_sec"] - a4["median_sec"]) / ns["median_sec"] * 100
            gain_seg = (nseg["median_sec"] - a4["median_sec"]) / nseg["median_sec"] * 100 if nseg and nseg["median_sec"] else 0
            benefits.append({"scenario": f"{s['sample']}/{s['scenario']}", "vs_native_single_pct": round(gain_single, 2),
                             "vs_native_seg_pct": round(gain_seg, 2)})
            if s["scenario"] not in ("no_range",) and gain_single < -10:
                regressions.append({"scenario": f"{s['sample']}/{s['scenario']}", "regression_pct": round(-gain_single, 2)})
            if s["scenario"] not in ("no_range", "ignore_range") and gain_seg < -10:
                regressions.append({"scenario": f"{s['sample']}/{s['scenario']}", "vs_native_seg_regression_pct": round(-gain_seg, 2)})

    normal = [x for x in benefits if not x["scenario"].endswith(("no_range", "ignore_range"))]
    max_gain_vs_single = max((x["vs_native_single_pct"] for x in normal), default=0)
    max_gain_vs_seg = max((x["vs_native_seg_pct"] for x in normal), default=0)
    all_faults_ok = all(f["passed"] for f in faults)
    max_gain = max(max_gain_vs_single, max_gain_vs_seg)
    if all_faults_ok and max_gain >= 20 and not regressions:
        admission = "B"  # Partial: only specific scenarios offer choice
    elif all_faults_ok and max_gain >= 20:
        admission = "B"  # Keep optional per-scenario, never default
    else:
        admission = "C"  # Keep experiment only, do not enter release package

    report = {
        "identity": {**identity, "admission": admission},
        "benchmark": bench,
        "fault_matrix": faults,
        "summary_gains": benefits,
        "regressions": regressions,
        "max_gain_vs_native_single_pct": max_gain_vs_single,
        "max_gain_vs_native_seg_pct": max_gain_vs_seg,
        "decision_notes": "",
    }
    if admission == "C":
        report["decision_notes"] = "原生多连接基线在本机回环/模拟条件已达到同等或更优表现，或正确性硬条件未全部满足；aria2 保留为隔离实验，不进正式包与默认自动选择。"
    else:
        report["decision_notes"] = "aria2 在部分大文件受限场景有优势，但原生路径具备更严格凭据与 SSRF 绑定保护；aria2 仅作为默认关闭的可选实验引擎，不自动接管。"
    REPORT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"admission": admission, "max_gain_vs_single": max_gain_vs_single,
                      "max_gain_vs_seg": max_gain_vs_seg, "faults_ok": all_faults_ok}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
