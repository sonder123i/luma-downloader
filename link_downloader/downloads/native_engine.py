"""Native HTTP/HTTPS download engine: single stream, verified segments, resume.

Correctness invariants:
1. Every segment response must be HTTP 206 with exact Content-Range and Content-Length,
   identity encoding, and matching strong ETag (or If-Range validator).
2. Segment progress records only the committed byte count on disk; the ledger is only
   advanced after the corresponding bytes are flushed to the OS.
3. Resume also verifies the bytes of every committed prefix before appending.
   Old ledgers without digests must match a fresh, validated range from the source.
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

from .. import stage_cleanup
from ..file_guard import file_identity
from .publication import publish_download
from .errors import DownloadError
from .models import DownloadProgress, DownloadResult, EngineCapabilities
from .persist import atomic_write_json, read_json, source_id
from .probe import probe_resource, strong_tag
from .transport import open_url, retry_after_seconds

CHUNK = 256 * 1024
RETRY_DELAYS = (0.25, 0.6, 1.2)
CHECKPOINT_VERSION = 3


class _StopTransfer(Exception):
    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind  # paused | cancelled


def _check_stop(ctx):
    if ctx.is_cancelled():
        raise _StopTransfer("cancelled")
    if ctx.is_paused():
        raise _StopTransfer("paused")


def _hash_prefix(stream, length, ctx, *, whole=None, remote=False):
    """Hash exactly the committed range, never the holes between segments."""
    digest = hashlib.sha256()
    while length:
        _check_stop(ctx)
        block = stream.read(min(CHUNK, length))
        if not block:
            if remote:
                raise DownloadError("connect_failed", "验证旧断点时网络连接中断，可稍后重试。", retryable=True)
            raise DownloadError("resume_incompatible")
        if len(block) > length:
            raise DownloadError("range_untrusted" if remote else "resume_incompatible")
        if remote and ctx.pacer is not None:
            try:
                ctx.pacer.acquire(len(block), lambda: ctx.is_cancelled() or ctx.is_paused())
            except InterruptedError:
                _check_stop(ctx)
                raise _StopTransfer("cancelled")
            _check_stop(ctx)
        digest.update(block)
        if whole is not None:
            whole.update(block)
        length -= len(block)
    return digest


def _verified_digest(stream, ctx, segments, proofs):
    """Compare disk with the received bytes in the existing final SHA-256 pass."""
    whole = hashlib.sha256()
    if segments:
        for (start, end), proof in zip(segments, proofs, strict=True):
            if stream.tell() != start:
                raise DownloadError("resume_incompatible")
            actual = _hash_prefix(stream, end - start + 1, ctx, whole=whole)
            if actual.digest() != proof.digest():
                raise DownloadError("resume_incompatible")
        if stream.read(1):
            raise DownloadError("resume_incompatible")
    else:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            _check_stop(ctx)
            whole.update(block)
        if whole.digest() != proofs[0].digest():
            raise DownloadError("resume_incompatible")
    _check_stop(ctx)
    return whole.hexdigest()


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
        except OSError as exc:
            # Even the final checkpoint or its temporary file may run out of space.
            if exc.errno != 28 and getattr(exc, "winerror", None) not in (39, 112):
                raise
            return DownloadResult(task_id=request.task_id, status="failed", error_code="disk_full",
                                  error_message="磁盘空间不足，请释放空间后重试。", error_action="change_location",
                                  engine_used=self.engine_id)
        finally:
            with self._op_lock:
                if self._ops.get(key) is op:
                    del self._ops[key]

    def _restore_proofs(self, request, ctx, part, saved, segments, counts):
        proofs = [hashlib.sha256() for _ in counts]
        if not any(counts):
            return proofs
        version = saved.get("version")
        if type(version) is not int or version not in (1, 2, CHECKPOINT_VERSION):
            raise DownloadError("resume_incompatible")
        try:
            local = part.open("rb")
        except OSError as exc:
            raise DownloadError("plan_missing", "无法读取本地断点文件，请检查磁盘或权限后重试。", retryable=True) from exc
        with local:
            for i, count in enumerate(counts):
                if not count:
                    continue
                start = segments[i][0] if segments else 0
                try:
                    local.seek(start)
                    proof = _hash_prefix(local, count, ctx)
                except OSError as exc:
                    raise DownloadError("plan_missing", "无法读取本地断点文件，请检查磁盘或权限后重试。", retryable=True) from exc
                entry = saved["segments"][i] if segments else saved
                if version == CHECKPOINT_VERSION:
                    expected = entry.get("sha256")
                else:
                    # Neither a strong ETag nor the digest of the current disk bytes
                    # proves the integrity of a v1/v2 partial file.
                    _check_stop(ctx)
                    try:
                        response, ignored = self._read_range_response(
                            request, start, start + count - 1, request.size, request.etag, ctx)
                    except TimeoutError as exc:
                        raise DownloadError("timeout", "验证旧断点时连接或读取超时，可稍后重试。", retryable=True) from exc
                    except InterruptedError:
                        _check_stop(ctx)
                        raise _StopTransfer("cancelled")
                    except OSError as exc:
                        raise DownloadError("connect_failed", "验证旧断点时网络连接中断，可稍后重试。", retryable=True) from exc
                    try:
                        if ignored:
                            raise DownloadError("resume_incompatible")
                        expected = _hash_prefix(response, count, ctx, remote=True).hexdigest()
                    except TimeoutError as exc:
                        raise DownloadError("timeout", "验证旧断点时连接或读取超时，可稍后重试。", retryable=True) from exc
                    except InterruptedError:
                        _check_stop(ctx)
                        raise _StopTransfer("cancelled")
                    except OSError as exc:
                        raise DownloadError("connect_failed", "验证旧断点时网络连接中断，可稍后重试。", retryable=True) from exc
                    finally:
                        response.close()
                if proof.hexdigest() != expected:
                    raise DownloadError("resume_incompatible")
                proofs[i] = proof
        return proofs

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
        identity = source_id(request.task_id, request.url)
        same_source = isinstance(saved, dict) and (
            saved.get("sourceId") == identity if "sourceId" in saved else saved.get("url") == request.url
        )
        if not request.force_fresh and same_source:
            if "url" in saved and saved.get("version") in (1, 2):
                saved.pop("url")
                saved.update(version=2, sourceId=identity)
                atomic_write_json(meta_path, saved)
            saved_etag = saved.get("etag") or ""
            etag_conflict = not strong_tag(saved_etag) or saved_etag != etag
            size_conflict = (type(saved.get("size")) is not int or saved["size"] < 0
                             or saved["size"] != expected_total)
            if not etag_conflict and not size_conflict:
                try:
                    if strategy == "segmented":
                        saved_segs = saved.get("segments") or []
                        if (saved.get("strategy") == "segmented" and part.is_file()
                                and part.stat().st_size <= expected_total
                                and len(saved_segs) == len(segments)
                                and all(isinstance(item, dict) and (item.get("start"), item.get("end")) == (a, b)
                                        for (a, b), item in zip(segments, saved_segs))):
                            for i, ((a, b), item) in enumerate(zip(segments, saved_segs)):
                                done = item["done"]
                                if (type(done) is not int or not 0 <= done <= b - a + 1
                                        or (done and a + done > part.stat().st_size)):
                                    raise ValueError("invalid committed range")
                                done_counts[i] = done
                    elif saved.get("strategy") == "single":
                        off = saved.get("offset", 0)
                        if type(off) is int and part.is_file() and 0 <= off <= min(part.stat().st_size, expected_total):
                            single_offset = off
                except (KeyError, TypeError, ValueError, OSError):
                    done_counts = [0] * len(segments)
                    single_offset = 0

        if part.is_file() and part.stat().st_size and not single_offset and not any(done_counts):
            exc = DownloadError("resume_incompatible")
            return DownloadResult(task_id=request.task_id, status="failed", engine_used=self.engine_id,
                                  error_code=exc.code, error_message=exc.message, error_action=exc.action)

        # No truncation or replacement of the ledger until every prefix is verified.
        verify_counts = done_counts or [single_offset]
        if any(verify_counts):
            ctx.emit_progress(DownloadProgress(
                task_id=request.task_id, attempt=ctx.attempt, status="verifying",
                downloaded_bytes=single_offset + sum(done_counts), total_bytes=expected_total,
                speed_bps=0, connections=plan.connections, stage="verify",
            ))
        try:
            proofs = self._restore_proofs(request, ctx, part, saved, segments, verify_counts)
        except _StopTransfer as stop:
            if stop.kind == "cancelled":
                self._discard_stage(stage, token, folder)
            return DownloadResult(
                task_id=request.task_id, status=stop.kind, engine_used=self.engine_id,
                size=single_offset + sum(done_counts), error_code=stop.kind,
                error_message="已取消，未生成成品。" if stop.kind == "cancelled" else "已暂停，断点已保留。",
            )
        except (DownloadError, OSError) as error:
            exc = error if isinstance(error, DownloadError) else DownloadError("connect_failed", retryable=True)
            return DownloadResult(task_id=request.task_id, status="failed", engine_used=self.engine_id,
                                  error_code=exc.code, error_message=exc.message, error_action=exc.action)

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
                "version": CHECKPOINT_VERSION, "sourceId": identity, "size": size_ref[0], "etag": etag,
                "strategy": strategy,
                "segments": [{"start": s[0], "end": s[1], "done": d, "sha256": proof.hexdigest()}
                             for s, d, proof in zip(segments, done_counts, proofs, strict=True)]
                if strategy == "segmented" else [],
                "offset": offset_ref[0] if strategy != "segmented" else 0,
                **({"sha256": proofs[0].hexdigest()} if strategy == "single" else {}),
            }

        last_save = [0.0]

        def save_meta(force: bool = False) -> None:
            now = time.monotonic()
            if not force and now - last_save[0] < 1.5:
                return
            with meta_lock:
                last_save[0] = time.monotonic()
                snapshot = build_meta()
                # Never commit offsets ahead of their data, including parallel ranges.
                if snapshot["offset"] or any(s["done"] for s in snapshot["segments"]):
                    with part.open("r+b") as checkpoint:
                        os.fsync(checkpoint.fileno())
                atomic_write_json(meta_path, snapshot)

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
        # The initial zero-offset record must not suppress the first data checkpoint.
        last_save[0] = float("-inf")
        report(force=True)

        try:
            if strategy == "segmented":
                try:
                    self._run_segmented(request, ctx, op, part, segments, done_counts, save_meta,
                                        counter, report, size_ref, proofs, meta_lock)
                except DownloadError as seg_err:
                    if seg_err.code == "fallback_single":
                        if any(done_counts):
                            raise DownloadError("resume_incompatible") from seg_err
                        with part.open("wb"):
                            pass
                        counter.reset_to(0)
                        strategy = "single"
                        segments = []
                        proofs = [hashlib.sha256()]
                        save_meta(force=True)
                        offset_ref[0] = 0
                        self._run_single(request, ctx, op, part, offset_ref, size_ref, etag,
                                         lambda: save_meta(False), counter, report, proofs)
                        save_meta(force=True)
                    else:
                        save_meta(force=True)
                        raise
            else:
                if not single_offset or single_offset != expected_total:
                    self._run_single(request, ctx, op, part, offset_ref, size_ref, etag,
                                     lambda: save_meta(False), counter, report, proofs)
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

        try:
            with part.open("rb") as stream:
                identity_at_hash = file_identity(os.fstat(stream.fileno()))
                sha = _verified_digest(stream, ctx, segments, proofs)
        except DownloadError as exc:
            return DownloadResult(task_id=request.task_id, status="failed", engine_used=self.engine_id,
                                  size=actual_size, error_code=exc.code, error_message=exc.message,
                                  error_action=exc.action)
        except _StopTransfer as stop:
            if stop.kind == "cancelled":
                self._discard_stage(stage, token, folder)
            return DownloadResult(task_id=request.task_id, status=stop.kind, engine_used=self.engine_id,
                                  size=actual_size, error_code=stop.kind,
                                  error_message="校验阶段已取消。" if stop.kind == "cancelled"
                                  else "已暂停校验，临时文件已保留。")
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

        result = publish_download(request, self.engine_id, part, folder, identity_at_hash, sha)
        if result.status == "completed" or result.error_code == "checksum_mismatch":
            self._discard_stage(stage, token, folder)
        return result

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

        if resp.status not in (200, 206, 416):
            resp.close()
            from .errors import from_http
            raise from_http(resp.status, retry_after_seconds(h))
        if resp.status == 416:
            resp.close()
            raise DownloadError("range_untrusted", "服务器返回 416（范围不可满足）。")
        if not strong_tag(etag) or h.get("ETag") != etag:
            resp.close()
            raise DownloadError("resource_changed")
        if resp.status == 200:
            resp._luma_ignored_range = True  # type: ignore[attr-defined]
            return resp, True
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

    def _run_single(self, request, ctx, op, part: Path, offset_ref: list[int], size_ref: list, etag: str,
                    save_meta, counter, report, proofs):
        offset = offset_ref[0]
        expected_total = size_ref[0]
        max_attempts = max(1, int(ctx.auto_retries) + 1)
        attempt_idx = 0
        while True:
            try:
                _check_stop(ctx)
                if offset and (not strong_tag(etag) or expected_total is None):
                    raise DownloadError("resume_incompatible")
                resp, final_url, _ = open_url(
                    request.url, method="GET", headers=request.headers or {}, timeout=30.0,
                    resolver=self._resolver,
                    byte_range=f"bytes={offset}-" if offset > 0 else None,
                    if_range=etag if (offset > 0 and etag) else None)
                try:
                    h = resp.headers
                    first_chunk = None
                    if resp.status not in (200, 206, 416):
                        from .errors import from_http
                        raise from_http(resp.status, retry_after_seconds(h))
                    if etag and strong_tag(h.get("ETag")) != etag:
                        raise DownloadError("resource_changed")
                    if offset > 0:
                        if resp.status == 416:
                            raise DownloadError("resume_incompatible")
                        if (h.get("Content-Encoding") or "identity").lower() != "identity":
                            raise DownloadError("range_untrusted")
                        if resp.status == 200:
                            # Only replace a checkpoint after receiving a valid full response.
                            if (h.get("Content-Range") or h.get("Transfer-Encoding")
                                    or h.get("Content-Length") != str(expected_total)):
                                raise DownloadError("range_untrusted")
                            _check_stop(ctx)
                            first_chunk = resp.read(CHUNK)
                            if not first_chunk:
                                raise DownloadError("connect_failed", retryable=True)
                            if expected_total is not None and len(first_chunk) > expected_total:
                                raise DownloadError("range_untrusted")
                            offset = 0
                            counter.reset_to(0)
                            offset_ref[0] = 0
                            proofs[0] = hashlib.sha256()
                        elif (h.get("Content-Range") != f"bytes {offset}-{expected_total - 1}/{expected_total}"
                              or h.get("Content-Length") != str(expected_total - offset)
                              or h.get("Transfer-Encoding")):
                            raise DownloadError("range_untrusted")
                    else:
                        if resp.status == 206:
                            if (not expected_total or h.get("Content-Range") != f"bytes 0-{expected_total - 1}/{expected_total}"
                                    or h.get("Content-Length") != str(expected_total)):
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
                            chunk = first_chunk if first_chunk is not None else resp.read(CHUNK)
                            first_chunk = None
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
                            proofs[0].update(chunk)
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
                if not exc.retryable:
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

    def _run_segmented(self, request, ctx, op, part: Path, segments, done_counts, save_meta,
                       counter, report, size_ref, proofs, meta_lock):
        etag = request.etag or ""
        part.touch(exist_ok=True)
        fallback_flag = threading.Event()

        def commit(index, position, data):
            _write_at(part, position, bytes(data))
            # Snapshotting a new offset with the old digest would invalidate a
            # perfectly good checkpoint when another range finishes concurrently.
            with meta_lock:
                proofs[index].update(data)
                done_counts[index] = position + len(data) - segments[index][0]
            data.clear()

        def worker(seg_index: int, start: int, end: int) -> None:
            max_attempts = max(2, int(ctx.auto_retries) + 1)
            tries = 0
            while True:
                _check_stop(ctx)
                if fallback_flag.is_set():
                    raise DownloadError("fallback_single", "服务器忽略 Range，回退单连接顺序下载。")
                with meta_lock:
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
                                    commit(seg_index, batch_start, local_buf)
                                save_meta(force=True)
                                raise DownloadError("segment_eof", "分段响应提前中断。", retryable=True)
                            ctx.pacer.acquire(len(chunk), lambda: op.cancelled.is_set())
                            local_buf.extend(chunk)
                            pos += len(chunk)
                            counter.add(len(chunk))
                            if len(local_buf) >= 4 * 1024 * 1024 or pos > seg_end:
                                commit(seg_index, batch_start, local_buf)
                                batch_start = pos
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
                    if not exc.retryable or exc.code in ("range_untrusted", "resource_changed", "fallback_single"):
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
