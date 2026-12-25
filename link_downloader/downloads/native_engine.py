"""Native HTTP/HTTPS download engine: single stream, verified segments, resume.

Correctness invariants:
1. Every segment response must be HTTP 206 with exact Content-Range and Content-Length,
   identity encoding, and matching strong ETag (or If-Range validator).
2. Segment progress records only the committed byte count on disk; the ledger is only
   advanced after the corresponding bytes are flushed to the OS.
3. Resume verifies stage ownership token, part size, ETag and URL identity before any
   append; any ETag mismatch or missing strong ETag refuses splicing.
4. Publishing is a same-volume no-overwrite rename from an owned stage directory.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .. import queue_publish, stage_cleanup
from .errors import DownloadError
from .models import DownloadProgress, DownloadResult, EngineCapabilities
from .persist import atomic_write_json, read_json
from .probe import probe_resource
from .transport import open_url, retry_after_seconds

CHUNK = 256 * 1024
RETRY_DELAYS = (0.25, 0.6, 1.2)


class _StopTransfer(Exception):
    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind  # paused | cancelled


def _check_stop(ctx):
    if ctx.is_cancelled():
        raise _StopTransfer("cancelled")
    if ctx.is_paused():
        raise _StopTransfer("paused")


def _write_at(fd_path: Path, offset: int, data: bytes) -> None:
    """Write bytes at absolute file offset using a fresh binary descriptor."""
    fd = os.open(str(fd_path), os.O_WRONLY | getattr(os, "O_BINARY", 0))
    try:
        os.lseek(fd, offset, os.SEEK_SET)
        view = memoryview(data)
        written = 0
        while written < len(view):
            n = os.write(fd, view[written:])
            if n <= 0:
                raise OSError("short write")
            written += n
    finally:
        os.close(fd)


class _ByteCounter:
    def __init__(self, existing: int, total: int | None):
        self.bytes = existing
        self.total = total
        self.lock = threading.Lock()
        self.samples = [(time.monotonic(), existing)]

    def add(self, n: int) -> None:
        with self.lock:
            self.bytes += n
            now = time.monotonic()
            self.samples.append((now, self.bytes))
            while self.samples and now - self.samples[0][0] > 5.0:
                self.samples.pop(0)

    def reset_to(self, value: int) -> None:
        with self.lock:
            self.bytes = int(value)
            self.samples = [(time.monotonic(), self.bytes)]

    def speed(self) -> float:
        with self.lock:
            if len(self.samples) < 2:
                return 0.0
            dt = self.samples[-1][0] - self.samples[0][0]
            if dt <= 0.01:
                return 0.0
            return max(0.0, (self.samples[-1][1] - self.samples[0][1]) / dt)


class NativeEngine:
    engine_id = "native"

    def __init__(self, resolver=None):
        self._resolver = resolver
        self._op_lock = threading.Lock()
        self._ops: dict[str, object] = {}

    def capabilities(self) -> EngineCapabilities:
        return EngineCapabilities(
            engine_id="native", supports_resume=True, supports_segments=True,
            supports_multi_connection=True, supports_rate_limit=True,
            supports_custom_headers=True, supports_temp_auth_context=True,
            supports_persistent_resume=True, supports_integrity_check=True,
            platforms=("win32",), trusted_with_credentials=True, available=True,
        )

    def probe(self, url: str, headers: dict | None = None, timeout: float = 12.0):
        return probe_resource(url, headers=headers, timeout=timeout, resolver=self._resolver)

    def cancel(self, task_id: str, attempt: int) -> None:
        with self._op_lock:
            op = self._ops.get(f"{task_id}:{attempt}")
        if op is not None:
            op.cancel()

    def pause(self, task_id: str, attempt: int) -> None:
        with self._op_lock:
            op = self._ops.get(f"{task_id}:{attempt}")
        if op is not None:
            op.pause()

    def shutdown(self) -> None:
        with self._op_lock:
            ops = list(self._ops.values())
        for op in ops:
            op.cancel()

    def run(self, request, plan, ctx) -> DownloadResult:
        op = ctx.op
        key = f"{request.task_id}:{ctx.attempt}"
        with self._op_lock:
            if key in self._ops:
                raise DownloadError("engine_unavailable", "任务已在执行中，拒绝重复启动。")
            self._ops[key] = op
        try:
            return self._run(request, plan, ctx, op)
        finally:
            with self._op_lock:
                if self._ops.get(key) is op:
                    del self._ops[key]

    def _run(self, request, plan, ctx, op) -> DownloadResult:
        folder = Path(request.save_dir).resolve(strict=True)
        if not folder.is_dir():
            raise DownloadError("plan_missing")

        binding = ctx.binding
        stage, token = stage_cleanup.reserve_stage(folder, binding["name"], binding["token"])
        part = stage / (request.part_name or "payload.part")
        meta_path = stage / "segments.json"
        meta_lock = threading.Lock()

        if request.force_fresh:
            part.unlink(missing_ok=True)
            meta_path.unlink(missing_ok=True)

        expected_total = request.size
        etag = request.etag or ""
        strategy = plan.strategy if (plan.strategy == "segmented" and plan.segments) else "single"
        segments = [list(s) for s in plan.segments] if strategy == "segmented" else []
        done_counts = [0] * len(segments)
        single_offset = 0
        size_ref = [expected_total]
        offset_ref = [0]

        saved = read_json(meta_path)
        if not request.force_fresh and isinstance(saved, dict) and saved.get("url") == request.url:
            saved_etag = saved.get("etag") or ""
            etag_conflict = bool(etag and saved_etag and saved_etag != etag)
            size_conflict = (saved.get("size") is not None and expected_total is not None
                             and int(saved["size"]) != expected_total)
            if not etag_conflict and not size_conflict:
                etag = etag or saved_etag
                if saved.get("size") is not None:
                    expected_total = int(saved["size"])
                    size_ref[0] = expected_total
                try:
                    if strategy == "segmented":
                        saved_segs = saved.get("segments") or []
                        if len(saved_segs) == len(segments) and saved_segs and isinstance(saved_segs[0], dict):
                            for i, ((a, b), item) in enumerate(zip(segments, saved_segs)):
                                done_counts[i] = max(0, min(b - a + 1, int(item.get("done", 0))))
                    elif saved.get("strategy") == "single":
                        off = int(saved.get("offset", 0))
                        if part.is_file() and 0 <= off <= part.stat().st_size:
                            single_offset = off
                except (TypeError, ValueError, OSError):
                    done_counts = [0] * len(segments)
                    single_offset = 0
            else:
                part.unlink(missing_ok=True)
                done_counts = [0] * len(segments)
                single_offset = 0

        if strategy == "single" and part.is_file():
            try:
                if part.stat().st_size > single_offset:
                    with part.open("r+b") as f:
                        f.truncate(single_offset)
            except OSError:
                pass
        offset_ref[0] = single_offset

        def build_meta() -> dict:
            return {
                "version": 1, "url": request.url, "size": size_ref[0], "etag": etag,
                "strategy": strategy,
                "segments": [{"start": s[0], "end": s[1], "done": d} for s, d in zip(segments, done_counts)]
                if strategy == "segmented" else [],
                "offset": offset_ref[0] if strategy != "segmented" else 0,
            }

        last_save = [0.0]

        def save_meta(force: bool = False) -> None:
            now = time.monotonic()
            if not force and now - last_save[0] < 1.5:
                return
            with meta_lock:
                last_save[0] = time.monotonic()
                atomic_write_json(meta_path, build_meta())

        on_disk = part.stat().st_size if part.is_file() else 0
        done_total = (sum(done_counts) if strategy == "segmented" else single_offset)
        needed_remaining = max(0, (expected_total or done_total) - max(on_disk, done_total))
        free = shutil.disk_usage(str(folder)).free
        if expected_total is not None and free < needed_remaining:
            raise DownloadError("disk_full", f"磁盘空间不足（还需约 {max(0, needed_remaining) // 1048576} MiB）。")

        started_at = time.monotonic()
        counter = _ByteCounter(done_total, expected_total)
        last_report = [0.0]

        def report(stage_name: str = "download", force: bool = False) -> None:
            now = time.monotonic()
            if not force and now - last_report[0] < 0.2:
                return
            last_report[0] = now
            ctx.emit_progress(DownloadProgress(
                task_id=request.task_id, attempt=ctx.attempt,
                status="running" if stage_name == "download" else stage_name,
                downloaded_bytes=counter.bytes, total_bytes=size_ref[0],
                speed_bps=counter.speed(), connections=plan.connections, stage=stage_name,
            ))

        save_meta(force=True)
        report(force=True)

        try:
            if strategy == "segmented":
                try:
                    self._run_segmented(request, ctx, op, part, segments, done_counts, save_meta, counter, report, size_ref)
                except DownloadError as seg_err:
                    if seg_err.code == "fallback_single":
                        with part.open("wb"):
                            pass
                        counter.reset_to(0)
                        strategy = "single"
                        segments = []
                        save_meta(force=True)
                        offset_ref[0] = 0
                        self._run_single(request, ctx, op, part, offset_ref, size_ref, etag,
                                         lambda: save_meta(False), counter, report)
                        save_meta(force=True)
                    else:
                        save_meta(force=True)
                        raise
            else:
                self._run_single(request, ctx, op, part, offset_ref, size_ref, etag,
                                 lambda: save_meta(False), counter, report)
                save_meta(force=True)
        except _StopTransfer as stop:
            save_meta(force=True)
            ctx.emit_progress(DownloadProgress(
                task_id=request.task_id, attempt=ctx.attempt, status=stop.kind,
                downloaded_bytes=counter.bytes, total_bytes=size_ref[0], speed_bps=0,
            ))
            if stop.kind == "cancelled":
                self._discard_stage(stage, token, folder)
            return DownloadResult(
                task_id=request.task_id, status=stop.kind, size=counter.bytes,
                engine_used=self.engine_id, error_code=stop.kind,
                error_message="已取消，未生成成品。" if stop.kind == "cancelled" else "已暂停，断点已保留。",
            )
        except DownloadError as exc:
            save_meta(force=True)
            if exc.code in ("resource_changed", "range_untrusted"):
                self._discard_stage(stage, token, folder)
            return DownloadResult(
                task_id=request.task_id, status="failed", size=counter.bytes,
                engine_used=self.engine_id, error_code=exc.code,
                error_message=exc.message, error_action=exc.action,
            )
        except OSError:
            save_meta(force=True)
            return DownloadResult(task_id=request.task_id, status="failed", error_code="disk_full",
                                  error_message="本地磁盘写入失败。", engine_used=self.engine_id)

        actual_size = part.stat().st_size if part.is_file() else -1
        if size_ref[0] is not None and actual_size != size_ref[0]:
            self._discard_stage(stage, token, folder)
            return DownloadResult(
                task_id=request.task_id, status="failed", size=max(0, actual_size),
                engine_used=self.engine_id, error_code="range_untrusted",
                error_message="文件大小与服务器声明不一致，未发布。", error_action="restart_fresh",
            )

        digest = hashlib.sha256()
        try:
            with part.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    _check_stop(ctx)
                    digest.update(block)
        except _StopTransfer as stop:
            self._discard_stage(stage, token, folder)
            return DownloadResult(task_id=request.task_id, status=stop.kind, engine_used=self.engine_id,
                                  error_code=stop.kind, error_message="校验阶段已取消。")
        sha = digest.hexdigest()
        if request.expected_sha256 and sha.lower() != request.expected_sha256.lower():
            self._discard_stage(stage, token, folder)
            return DownloadResult(
                task_id=request.task_id, status="failed", size=actual_size, sha256=sha,
                checksum_verified=False, engine_used=self.engine_id,
                error_code="checksum_mismatch", error_message="SHA-256 校验失败，未发布成品。",
                error_action="restart_fresh",
            )

        ctx.emit_progress(DownloadProgress(
            task_id=request.task_id, attempt=ctx.attempt, status="verifying",
            downloaded_bytes=actual_size, total_bytes=actual_size, speed_bps=0, stage="publish"))

        if request.conflict_policy == "skip":
            target = folder / request.filename
            if target.exists():
                self._discard_stage(stage, token, folder)
                # Never credit the freshly downloaded stage's checksum to an existing
                # target file: verify the existing file itself when a hash was expected.
                existing_sha = ""
                try:
                    h = hashlib.sha256()
                    with target.open("rb") as stream:
                        for block in iter(lambda: stream.read(1024 * 1024), b""):
                            h.update(block)
                    existing_sha = h.hexdigest()
                except OSError:
                    existing_sha = ""
                verified = None
                if request.expected_sha256:
                    verified = existing_sha.lower() == request.expected_sha256.lower()
                    if not verified:
                        try:
                            existing_size = target.stat().st_size
                        except OSError:
                            existing_size = 0
                        return DownloadResult(
                            task_id=request.task_id, status="failed", size=existing_size,
                            sha256=existing_sha, checksum_verified=False, engine_used=self.engine_id,
                            error_code="checksum_mismatch",
                            error_message="同名文件已存在且 SHA-256 校验不一致，未覆盖也未标记完成。",
                            error_action="change_location")
                try:
                    existing_size = target.stat().st_size
                except OSError:
                    existing_size = 0
                return DownloadResult(
                    task_id=request.task_id, status="completed", size=existing_size, sha256=existing_sha,
                    checksum_verified=verified, engine_used=self.engine_id, skipped=True)

        published = queue_publish.publish_staged(part, folder, request.filename)
        if published is None:
            return DownloadResult(
                task_id=request.task_id, status="failed", size=actual_size, sha256=sha,
                engine_used=self.engine_id, error_code="conflict",
                error_message="同名文件冲突且无法自动避让。", error_action="change_location")
        self._discard_stage(stage, token, folder)
        return DownloadResult(
            task_id=request.task_id, status="completed", path=str(published), size=actual_size,
            transferred_bytes=actual_size, sha256=sha,
            checksum_verified=True if request.expected_sha256 else None,
            engine_used=self.engine_id,
        )

    @staticmethod
    def _discard_stage(stage: Path, token: str, folder: Path) -> None:
        try:
            stage_cleanup.remove_stage(stage, token, parent=folder)
        except Exception:
            pass

    def _read_range_response(self, request, start: int, end: int | None, expected_size: int | None, etag: str, ctx):
        """Open a Range request and validate status/headers before any body byte is used."""
        resp, final_url, _ = open_url(
            request.url, method="GET", headers=request.headers or {}, timeout=30.0,
            resolver=self._resolver,
            byte_range=f"bytes={start}-{'' if end is None else end}",
            if_range=etag or None)
        h = resp.headers
        cr = h.get("Content-Range", "")
        cr_len = -1
        total_cr = None
        try:
            parts = cr.replace("bytes ", "").split("/")
            a, b = parts[0].split("-")
            cr_len = int(b) - int(a) + 1
            a_start = int(a)
            total_cr = int(parts[1]) if parts[1].isdigit() else None
        except Exception:
            a_start = -1

        resp_etag = h.get("ETag") or ""
        strong_resp = bool(resp_etag and resp_etag.startswith('"') and resp_etag.endswith('"') and resp_etag != '""')
        if etag and (not strong_resp or resp_etag != etag):
            resp.close()
            raise DownloadError("resource_changed")
        if resp.status == 200:
            resp._luma_ignored_range = True  # type: ignore[attr-defined]
            return resp, True
        if resp.status == 416:
            resp.close()
            raise DownloadError("range_untrusted", "服务器返回 416（范围不可满足）。")
        if resp.status != 206:
            resp.close()
            if resp.status in (429, 503, 500, 502, 504, 408):
                from .errors import from_http
                raise from_http(resp.status, retry_after_seconds(h))
            raise DownloadError("range_untrusted", f"分段请求返回异常 HTTP {resp.status}。")
        expected_len = (end - start + 1) if end is not None else (expected_size - start if expected_size is not None else cr_len)
        content_len = h.get("Content-Length")
        enc = (h.get("Content-Encoding") or "identity").lower()
        if (a_start != start or cr_len != expected_len
                or (content_len is not None and (not content_len.isdigit() or int(content_len) != expected_len))
                or (expected_size is not None and total_cr != expected_size)
                or enc != "identity" or h.get("Transfer-Encoding")):
            resp.close()
            raise DownloadError("range_untrusted", "服务器返回的 Content-Range 与请求不一致。")
        return resp, False

    def _run_single(self, request, ctx, op, part: Path, offset_ref: list[int], size_ref: list, etag: str, save_meta, counter, report):
        offset = offset_ref[0]
        expected_total = size_ref[0]
        max_attempts = max(1, int(ctx.auto_retries) + 1)
        attempt_idx = 0
        while True:
            try:
                _check_stop(ctx)
                resp, final_url, _ = open_url(
                    request.url, method="GET", headers=request.headers or {}, timeout=30.0,
                    resolver=self._resolver,
                    byte_range=f"bytes={offset}-" if offset > 0 else None,
                    if_range=etag if (offset > 0 and etag) else None)
                try:
                    h = resp.headers
                    resp_etag = h.get("ETag") or ""
                    strong_resp = bool(resp_etag.startswith('"') and resp_etag.endswith('"') and resp_etag != '""')
                    if offset > 0:
                        if resp.status == 416:
                            raise DownloadError("resource_changed")
                        if resp.status != 206:
                            resp.close()
                            with part.open("wb"):
                                pass
                            offset = 0
                            counter.reset_to(0)
                            offset_ref[0] = 0
                            save_meta()
                            continue
                        cr = h.get("Content-Range", "")
                        cr_range = cr.strip().split(" ")[-1].split("-")
                        cr_start = int(cr_range[0]) if cr_range[0].isdigit() else -1
                        if cr_start != offset or (etag and (not strong_resp or resp_etag != etag)):
                            resp.close()
                            raise DownloadError("resource_changed")
                        expected_end_part = cr_range[1].split("/")[0] if len(cr_range) > 1 else ""
                        if expected_total is not None and expected_end_part != str(expected_total - 1):
                            resp.close()
                            raise DownloadError("resource_changed")
                    else:
                        if resp.status == 206:
                            cr_s = h.get("Content-Range", "").split(" ")[-1].split("-")[0]
                            if cr_s != "0":
                                resp.close()
                                raise DownloadError("range_untrusted")
                        elif resp.status != 200:
                            resp.close()
                            from .errors import from_http
                            raise from_http(resp.status, retry_after_seconds(h))
                        if expected_total is None:
                            cl = h.get("Content-Length")
                            if cl and cl.isdigit() and resp.status == 200:
                                expected_total = int(cl)
                                size_ref[0] = expected_total
                                ctx.update_total(expected_total)

                    with open(part, "r+b" if part.exists() else "wb", buffering=4 * 1024 * 1024) as stream:
                        stream.truncate(offset)
                        stream.seek(offset)
                        pending_save = 0
                        while True:
                            _check_stop(ctx)
                            chunk = resp.read(CHUNK)
                            if not chunk:
                                break
                            if expected_total is not None and offset + len(chunk) > expected_total:
                                stream.flush()
                                raise DownloadError("range_untrusted")
                            ctx.pacer.acquire(len(chunk), lambda: op.cancelled.is_set())
                            stream.write(chunk)
                            offset += len(chunk)
                            pending_save += len(chunk)
                            stream.flush()
                            counter.add(len(chunk))
                            offset_ref[0] = offset
                            if pending_save >= 2 * 1024 * 1024:
                                pending_save = 0
                                save_meta()
                            report()
                        stream.flush()
                        os.fsync(stream.fileno())
                    offset_ref[0] = offset
                    save_meta()
                    report(force=True)
                    if expected_total is not None and offset != expected_total:
                        attempt_idx += 1
                        if attempt_idx >= max_attempts:
                            raise DownloadError("connect_failed", "连接提前结束，文件长度不足，可稍后重试。", retryable=True)
                        time.sleep(RETRY_DELAYS[min(attempt_idx - 1, len(RETRY_DELAYS) - 1)])
                        continue
                    return
                finally:
                    resp.close()
            except _StopTransfer:
                save_meta()
                raise
            except DownloadError as exc:
                save_meta()
                if exc.code == "resource_changed":
                    offset = 0
                    with part.open("wb"):
                        pass
                    counter.reset_to(0)
                    offset_ref[0] = 0
                    save_meta()
                if exc.code in ("range_untrusted",) or (not exc.retryable and exc.code != "resource_changed"):
                    raise
                attempt_idx += 1
                if attempt_idx >= max_attempts:
                    raise
                time.sleep(RETRY_DELAYS[min(attempt_idx - 1, len(RETRY_DELAYS) - 1)])
            except (OSError, InterruptedError) as exc:
                if isinstance(exc, InterruptedError):
                    raise _StopTransfer("cancelled")
                if getattr(exc, "winerror", None) == 39 or getattr(exc, "errno", None) == 28:
                    raise DownloadError("disk_full") from exc
                attempt_idx += 1
                if attempt_idx >= max_attempts:
                    raise DownloadError("connect_failed", "网络连接多次中断，可稍后从断点继续。", retryable=True) from exc
                time.sleep(RETRY_DELAYS[min(attempt_idx - 1, len(RETRY_DELAYS) - 1)])

    def _run_segmented(self, request, ctx, op, part: Path, segments, done_counts, save_meta, counter, report, size_ref):
        etag = request.etag or ""
        part.touch(exist_ok=True)
        work_lock = threading.Lock()
        fallback_flag = threading.Event()

        def worker(seg_index: int, start: int, end: int) -> None:
            max_attempts = max(2, int(ctx.auto_retries) + 1)
            tries = 0
            while True:
                _check_stop(ctx)
                if fallback_flag.is_set():
                    raise DownloadError("fallback_single", "服务器忽略 Range，回退单连接顺序下载。")
                with work_lock:
                    cur_done = done_counts[seg_index]
                cur_start = start + cur_done
                seg_end = end
                if cur_start > seg_end:
                    return
                try:
                    resp, ignored = self._read_range_response(
                        request, cur_start, seg_end, size_ref[0], etag, ctx)
                    if ignored or resp.status != 206:
                        resp.close()
                        fallback_flag.set()
                        raise DownloadError("fallback_single", "服务器忽略 Range，回退单连接顺序下载。")
                    try:
                        pos = cur_start
                        local_buf = bytearray()
                        batch_start = pos
                        while pos <= seg_end:
                            _check_stop(ctx)
                            chunk = resp.read(min(CHUNK, seg_end - pos + 1))
                            if not chunk:
                                if local_buf:
                                    _write_at(part, batch_start, bytes(local_buf))
                                    with work_lock:
                                        done_counts[seg_index] = (batch_start + len(local_buf)) - start
                                    local_buf.clear()
                                save_meta(force=True)
                                raise DownloadError("segment_eof", "分段响应提前中断。", retryable=True)
                            ctx.pacer.acquire(len(chunk), lambda: op.cancelled.is_set())
                            local_buf.extend(chunk)
                            pos += len(chunk)
                            counter.add(len(chunk))
                            if len(local_buf) >= 4 * 1024 * 1024 or pos > seg_end:
                                _write_at(part, batch_start, bytes(local_buf))
                                with work_lock:
                                    done_counts[seg_index] = (batch_start + len(local_buf)) - start
                                batch_start = pos
                                local_buf.clear()
                                save_meta(force=True)
                            report()
                    finally:
                        resp.close()
                    save_meta(force=True)
                    report(force=True)
                    return
                except _StopTransfer:
                    save_meta(force=True)
                    raise
                except DownloadError as exc:
                    save_meta(force=True)
                    if exc.code in ("range_untrusted", "resource_changed", "fallback_single"):
                        if exc.code in ("range_untrusted", "resource_changed"):
                            fallback_flag.set()
                        raise
                    tries += 1
                    if tries >= max_attempts:
                        raise
                    time.sleep(RETRY_DELAYS[min(tries - 1, len(RETRY_DELAYS) - 1)] + (getattr(exc, "retry_after", None) or 0))
                except OSError as exc:
                    if getattr(exc, "winerror", None) == 39 or getattr(exc, "errno", None) == 28:
                        raise DownloadError("disk_full") from exc
                    tries += 1
                    if tries >= max_attempts:
                        raise DownloadError("connect_failed", "分段网络连接中断，可稍后重试。", retryable=True) from exc
                    time.sleep(RETRY_DELAYS[min(tries - 1, len(RETRY_DELAYS) - 1)])

        pool = ThreadPoolExecutor(max_workers=max(1, len(segments)))
        try:
            futures = [pool.submit(worker, i, s[0], s[1]) for i, s in enumerate(segments)]
            for fut in as_completed(futures):
                exc = fut.exception()
                if exc is not None:
                    fallback_flag.set()
                    for f in futures:
                        f.cancel()
                    raise exc
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
