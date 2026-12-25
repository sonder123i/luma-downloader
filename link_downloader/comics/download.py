"""Comic download task engine (M06/M07): chapters, pages, cache, pause/cancel, resume.

Reliability invariants:
- Page identity is source + workId + groupId + chapterId; never falls back to
  chapter 1 and never switches to another source automatically.
- Cached pages are reused across runs ONLY when the page manifest signature
  (sourceId, sourceVersion, workId, groupId, chapterId, ordered pageIds/URLs
  fingerprint) is identical; otherwise old cache is discarded and refetched.
- Each run has an `attempt` counter; stale callbacks from earlier attempts are
  ignored. Cancellation stops dispatch before touching task ledger state.
- Verified chapters publish one CBZ each (or a single combined EPUB once all
  selected chapters are complete). Failed chapters never become success.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path

from .cbz import verify_cbz, write_cbz
from .epub import verify_epub, write_epub
from .errors import ComicError
from .image_check import ImageInvalid, inspect_image_file
from .model import ComicBook, ComicChapter, ComicPage
from .naming import clean_stem
from .plan import build_output_plan
from .sources.base import CancelToken, ComicSource

STATUS_LABELS = {
    "resolving": "解析中",
    "queued": "等待",
    "downloading": "下载中",
    "paused": "暂停",
    "waiting_network": "等待网络",
    "packaging": "成书中",
    "verifying": "校验中",
    "completed": "已完成",
    "partial_failed": "部分失败",
    "failed": "失败",
    "cancelled": "已取消",
}


class DownloadHistory:
    """Append/update durable comic task history (private app state only)."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def _read(self) -> dict:
        if self.path.is_file():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("version") == 1 and isinstance(data.get("records"), dict):
                    return data
            except (OSError, ValueError):
                pass
        return {"version": 1, "records": {}}

    def put(self, record: dict) -> None:
        # Never persist page URLs, headers or tokens.
        safe_keys = {
            "taskId", "sourceId", "sourceVersion", "workId", "title", "author", "chapterKey",
            "groupId", "chapterId", "chapterTitle", "format", "unitMode", "direction",
            "status", "statusText", "completedPages", "totalPages", "failedPages",
            "products", "failures", "createdAt", "updatedAt", "receiptToken", "cacheFingerprint",
        }
        clean = {k: record.get(k) for k in safe_keys if k in record}
        with self._lock:
            data = self._read()
            data["records"][clean["taskId"]] = clean
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)

    def list_records(self) -> list[dict]:
        return sorted(self._read()["records"].values(), key=lambda r: r.get("updatedAt", 0), reverse=True)

    def downloaded_chapter_keys(self, source_id: str, work_id: str) -> set[str]:
        """Verified completion receipts for '已下载识别' (never filename-based)."""
        keys = set()
        for r in self.list_records():
            if (r.get("sourceId") == source_id and r.get("workId") == work_id
                    and r.get("status") == "completed" and r.get("receiptToken")):
                for p in r.get("products") or []:
                    fp = p.get("path")
                    if fp and Path(fp).is_file():
                        keys.add(r["chapterKey"])
        return keys


class ComicDownloadTask:
    def __init__(self, source: ComicSource, book: ComicBook,
                 selected: list[tuple[str, str]], *, output_format: str = "cbz",
                 unit_mode: str = "chapter", volume_groups: list[list[tuple[str, str]]] | None = None,
                 direction: str = "ltr", output_dir: str | Path, cache_dir: str | Path,
                 state_dir: str | Path, max_retries: int = 3, conflict: str = "rename",
                 shared_history: DownloadHistory | None = None,
                 output_plan: object | None = None) -> None:
        self.source = source
        self.book = book
        self.selected = selected
        self.output_plan = output_plan
        self.output_format = output_format
        self.unit_mode = unit_mode
        self.volume_groups = volume_groups
        self.direction = direction
        self.output_dir = Path(output_dir)
        self.cache_dir = Path(cache_dir)
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.max_retries = max(0, min(5, int(max_retries)))
        self.conflict = conflict
        self.task_id = "ct-" + uuid.uuid4().hex[:16]
        self.history = shared_history or DownloadHistory(self.state_dir / "history.json")
        self._worker_thread: threading.Thread | None = None

        self._cancel = CancelToken()
        self._pause = threading.Event()
        self._pause.set()
        self._lock = threading.RLock()
        self.attempt = 1
        self.status = "queued"
        self.completed_pages = 0
        self.total_pages = 0
        self.failed_pages = 0
        self.current_chapter = ""
        self.unit_done = 0
        self.unit_total = 1
        self.byte_rate = 0.0
        self.products: list[dict] = []
        self.failures: list[dict] = []
        self.chapter_page_counts: dict[str, int] = {}

    # ---- public controls -------------------------------------------------
    def pause(self) -> None:
        self._pause.clear()
        with self._lock:
            if self.status == "downloading":
                self.status = "paused"
        self._record_summary("paused")

    def resume(self) -> None:
        self._pause.set()
        with self._lock:
            if self.status == "paused":
                self.status = "downloading"
        self._record_summary("downloading")

    def cancel(self) -> None:
        self._cancel.cancel()
        self._pause.set()

    def retry_failed(self, only_chapter_keys: list[str] | None = None) -> dict:
        """Retry failed chapters with a fresh attempt; old events are ignored."""
        with self._lock:
            old_thread = self._worker_thread
            if old_thread is not None and old_thread.is_alive() and old_thread is not threading.current_thread():
                # Signal cancellation and refuse concurrent execution on the same instance.
                self.cancel()
                raise ComicError("task_busy", "该任务仍在运行或正在停止，请稍候或使用新任务重试。")
            if only_chapter_keys is not None:
                self.selected = [(g, c) for (g, c) in self.selected if f"{g}/{c}" in set(only_chapter_keys)]
            if not self.selected:
                return {"status": self.status, "products": self.products}
            self.attempt += 1
            self._cancel = CancelToken()
            self.failures = []
            self.status = "downloading"
        return self.run()

    def start_async(self) -> threading.Thread:
        t = threading.Thread(target=self._run_async_wrapper, daemon=True, name=f"comic-job-{self.task_id}")
        self._worker_thread = t
        t.start()
        return t

    def _run_async_wrapper(self) -> None:
        try:
            self.run()
        except ComicError:
            pass

    # ---- internals -------------------------------------------------------
    def _manifest_fingerprint(self, chapter_id: str, group_id: str, descriptors: list[dict]) -> str:
        ids = [f"{d['ordinal']}:{d.get('pageId', '')}:{hashlib.sha256(d['url'].split('?')[0].encode()).hexdigest()[:16]}" for d in descriptors]
        raw = f"{self.source.source_id}|{self.source.version}|{self.book.work_id}|{group_id}|{chapter_id}|" + "|".join(ids)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    def _chapter_cache_dir(self, group_id: str, chapter_id: str, fingerprint: str) -> Path:
        import re as _re
        safe = hashlib.sha256(f"{group_id}/{chapter_id}".encode()).hexdigest()[:16]
        src_safe = hashlib.sha256(str(self.source.source_id).encode("utf-8")).hexdigest()[:16]
        work_safe = hashlib.sha256(str(self.book.work_id).encode("utf-8")).hexdigest()[:24]
        fp_safe = fingerprint if _re.fullmatch(r"[0-9a-fA-F]{8,64}", str(fingerprint)) else hashlib.sha256(str(fingerprint).encode()).hexdigest()[:24]
        return self.cache_dir / src_safe / work_safe / safe / fp_safe

    def _download_chapter_pages(self, gid: str, cid: str, my_attempt: int) -> tuple[ComicChapter, str]:
        # 1) Fetch page list and verify identity before requesting any image
        descriptors = self.source.get_pages(self.book.work_id, gid, cid, cancel=self._cancel)
        if not descriptors:
            raise ComicError("empty_pages", "该章节返回了 0 页，禁止成书。")
        # Manifest identity checks: every descriptor must belong to requested chapter/source
        for idx, d in enumerate(descriptors, start=1):
            if (d.get("sourceId") != self.source.source_id
                    or d.get("workId") != self.book.work_id
                    or d.get("groupId") != gid or d.get("chapterId") != cid
                    or d.get("ordinal") != idx or not d.get("url")):
                raise ComicError("chapter_identity_mismatch", f"第 {idx} 页清单归属与所选章节不一致，已拒绝取图。")

        declared = descriptors[0].get("totalDeclared")
        manifest_count = descriptors[0].get("manifestCount") or len(descriptors)
        completeness = "manifest_only"
        if declared is not None:
            if int(declared) != len(descriptors):
                raise ComicError("missing_pages", f"来源声明 {declared} 页，实际返回 {len(descriptors)} 页，禁止直接成书。")
            completeness = "complete"
        elif int(manifest_count) != len(descriptors):
            raise ComicError("missing_pages", "页清单数量不一致，禁止成书。")

        fingerprint = self._manifest_fingerprint(cid, gid, descriptors)
        cache_dir = self._chapter_cache_dir(gid, cid, fingerprint)
        cache_dir.mkdir(parents=True, exist_ok=True)
        # Only reuse pages listed in this fingerprint's own cache directory.
        chapter_title = next((c.title for c in self.book.chapters if c.group_id == gid and c.chapter_id == cid), f"{gid}/{cid}")
        pages: list[ComicPage] = []

        for idx, desc in enumerate(descriptors, start=1):
            if my_attempt != self.attempt:
                raise ComicError("stale_ignored", "旧任务代次回调已忽略。")
            self._pause.wait()
            self._cancel.check()
            with self._lock:
                if self.status == "downloading":
                    pass
            ext_hint = Path(desc["url"].split("?")[0]).suffix.lower()
            ext_hint = ext_hint if ext_hint in (".jpg", ".jpeg", ".png", ".webp") else ".jpg"
            cached = next(iter(cache_dir.glob(f"{idx:04d}.*")), None)
            if cached is not None:
                try:
                    meta = inspect_image_file(cached, decode_check=True)
                    pages.append(ComicPage(
                        page_id=desc["pageId"], ordinal=idx, file_path=str(cached), ext=meta.ext,
                        width=meta.width, height=meta.height, size=meta.size, sha256=meta.sha256,
                    ))
                    with self._lock:
                        self.completed_pages += 1
                    continue
                except (ImageInvalid, OSError):
                    cached.unlink(missing_ok=True)

            last_err: ComicError | None = None
            for retry in range(self.max_retries + 1):
                self._cancel.check()
                self._pause.wait()
                t0 = time.monotonic()
                try:
                    data, ext = self.source.fetch_page(desc, cancel=self._cancel)
                    if my_attempt != self.attempt:
                        raise ComicError("stale_ignored", "旧代次下载结果已丢弃。")
                    if not data:
                        raise ComicError("empty", "图片字节为空。", retryable=True)
                    final_path = cache_dir / f"{idx:04d}{ext}"
                    tmp_path = cache_dir / f"{idx:04d}.{uuid.uuid4().hex[:6]}.part"
                    try:
                        with tmp_path.open("xb") as f:
                            f.write(data)
                            f.flush()
                            os.fsync(f.fileno())
                        meta = inspect_image_file(tmp_path, decode_check=True)
                        if final_path.exists():
                            final_path.unlink()
                        os.rename(tmp_path, final_path)
                    finally:
                        if tmp_path.exists():
                            tmp_path.unlink(missing_ok=True)
                    # write directly to final via exclusive open if not exists
                    pages.append(ComicPage(
                        page_id=desc["pageId"], ordinal=idx, file_path=str(final_path), ext=meta.ext,
                        width=meta.width, height=meta.height, size=meta.size, sha256=meta.sha256,
                    ))
                    with self._lock:
                        self.completed_pages += 1
                        dt = max(1e-3, time.monotonic() - t0)
                        self.byte_rate = 0.8 * self.byte_rate + 0.2 * (meta.size / dt)
                    break
                except ComicError as exc:
                    if exc.code in ("cancelled", "stale_ignored", "download_forbidden", "http_403", "login_required"):
                        raise
                    last_err = exc
                    self._pause.wait()
                    if not exc.retryable and exc.code not in ("page_stale", "page_invalid"):
                        break
                    time.sleep(min(2 ** retry * 0.5, 8.0))
                except (ImageInvalid, OSError) as exc:
                    last_err = ComicError("page_invalid", "图片解码或落盘校验失败，可重试该页。", retryable=True)
                    time.sleep(min(2 ** retry * 0.5, 8.0))
            else:
                pass
            if len(pages) < idx:
                self.failed_pages += 1
                raise ComicError("page_invalid", f"{chapter_title} 第 {idx} 页多次重试仍失败：{last_err.message if last_err else '未知原因'}", retryable=True)

        ordered = sorted(pages, key=lambda p: p.ordinal)
        # Ensure page_ids unique within chapter
        if len({p.page_id for p in ordered}) != len(ordered):
            raise ComicError("page_order_conflict", "章节内出现重复页面 ID，拒绝成书。")
        ch = ComicChapter(
            chapter_id=cid, group_id=gid, title=chapter_title, order=1,
            pages=ordered, declared_total=int(declared) if declared is not None else None,
        )
        return ch, fingerprint

    def run(self) -> dict:
        my_attempt = self.attempt
        self.status = "resolving"
        self._record_summary(self.status)
        out_plan = self.output_plan or build_output_plan(
            self.book, selected=self.selected or None, output_format=self.output_format,
            unit_mode=self.unit_mode, volume_groups=self.volume_groups,
            direction=self.direction, output_dir=self.output_dir, conflict=self.conflict,
        )
        self.total_pages = sum(u.total_pages for u in out_plan.units)
        self.unit_total = len(out_plan.units)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(self.output_dir).free
        est_total = sum(u.estimated_bytes for u in out_plan.units)
        if est_total and free < est_total * 2 + 64 * 1024 * 1024:
            self.status = "failed"
            self._record_summary(self.status)
            return {"status": self.status, "error": "可用磁盘空间不足。", "products": self.products}

        # Build map of chapters in user plan units
        ch_map = {(c.group_id, c.chapter_id): c for c in self.book.chapters}
        self.status = "downloading"
        self._record_summary(self.status)

        completed_groups: dict[int, list[ComicChapter]] = {}
        for u_idx, unit in enumerate(out_plan.units, start=1):
            if self._cancel.cancelled:
                self.status = "cancelled"
                self._record_summary(self.status)
                return {"status": self.status, "products": self.products, "failures": self.failures}
            self._pause.wait()
            try:
                # Gather verified chapters for this unit
                unit_chapters: list[ComicChapter] = []
                for ch in unit.chapters:
                    key = (ch.group_id, ch.chapter_id)
                    # Check catalog identity is still present and unambiguous
                    found = self.book.find_chapter(ch.group_id, ch.chapter_id)
                    if found is None:
                        raise ComicError("chapter_missing", f"章节 {ch.title} 不在当前目录中，请刷新目录后重试。")
                    self.current_chapter = ch.title
                    verified_ch, fp = self._download_chapter_pages(ch.group_id, ch.chapter_id, my_attempt)
                    unit_chapters.append(verified_ch)
                    if my_attempt != self.attempt:
                        raise ComicError("stale_ignored", "任务代次已变化，丢弃本次结果。")
                completed_groups[u_idx] = unit_chapters
                self.unit_done = u_idx - 1
            except ComicError as exc:
                if exc.code == "stale_ignored" or my_attempt != self.attempt:
                    return {"status": "stale_ignored", "products": self.products, "failures": self.failures}
                if exc.code == "cancelled":
                    self.status = "cancelled"
                    self._record_summary(self.status)
                    return {"status": self.status, "products": self.products, "failures": self.failures}
                self.failures.append({
                    "chapters": [c.title for c in unit.chapters],
                    "code": exc.code,
                    "reason": exc.message,
                })
                self._record_summary("downloading")

        if self.status == "cancelled":
            self._record_summary(self.status)
            return {"status": self.status, "products": self.products, "failures": self.failures}

        # Package units whose chapters are ALL verified
        for u_idx, unit in enumerate(out_plan.units, start=1):
            if u_idx not in completed_groups:
                continue
            if my_attempt != self.attempt:
                return {"status": "stale_ignored", "products": self.products, "failures": self.failures}
            self._pause.wait()
            if self._cancel.cancelled or my_attempt != self.attempt:
                self.status = "cancelled"
                self._record_summary(self.status)
                return {"status": self.status, "products": self.products, "failures": self.failures}
            chs = completed_groups[u_idx]
            self.status = "packaging"
            self.current_chapter = unit.stem
            self._record_summary(self.status)
            stage = self.state_dir / f".stage-{self.task_id}-{u_idx}{unit.ext}"
            try:
                if self.output_format == "cbz":
                    combined = _CombinedChapter(unit.stem, chs)
                    write_cbz(combined, stage, cancel_check=lambda: (self._pause.wait(), self._cancel.cancelled)[1])
                    self.status = "verifying"
                    verify_cbz(stage)
                else:
                    write_epub(chs, stage, title=unit.stem, language=self.book.language,
                               direction=self.direction, author=self.book.author, cancel_check=lambda: (self._pause.wait(), self._cancel.cancelled)[1])
                    self.status = "verifying"
                    verify_epub(stage, expected_chapters=chs, direction=self.direction)
                # Publish exclusively, no overwrite
                from .runner import ExportRunner
                pub_name = self._publish(stage, out_plan.conflict, unit.stem, unit.ext)
                self.products.append({
                    "name": pub_name.name,
                    "path": str(pub_name),
                    "chapters": [c.title for c in chs],
                    "chapterKeys": [c.key() for c in chs],
                    "bytes": pub_name.stat().st_size,
                })
                self.unit_done = u_idx
            except ComicError as exc:
                if exc.code == "stale_ignored" or my_attempt != self.attempt:
                    return {"status": "stale_ignored", "products": self.products, "failures": self.failures}
                if exc.code == "cancelled":
                    stage.unlink(missing_ok=True)
                    self.status = "cancelled"
                    self._record_summary(self.status)
                    return {"status": self.status, "products": self.products, "failures": self.failures}
                self.failures.append({"chapters": [c.title for c in chs], "code": exc.code, "reason": exc.message})
            finally:
                stage.unlink(missing_ok=True)

        # Update status summary; attach receipts to published unit's chapters
        if self.failures and self.products:
            self.status = "partial_failed"
        elif self.failures:
            self.status = "failed"
        else:
            self.status = "completed"
        self._record_summary(self.status)
        return {"status": self.status, "products": self.products, "failures": self.failures}

    def _publish(self, stage: Path, conflict: str, stem: str, ext: str) -> Path:
        from .naming import fit_stem_for_dir
        s = fit_stem_for_dir(stem, self.output_dir)
        for n in range(10000):
            name = f"{s}{f' ({n})' if n else ''}{ext}"
            target = self.output_dir / name
            try:
                if os.name == "nt":
                    os.rename(stage, target)
                else:
                    os.link(stage, target)
                    stage.unlink()
                return target
            except FileExistsError:
                if conflict == "skip":
                    raise ComicError("output_conflict", f"文件已存在，已按设置跳过：{name}")
                continue
            except OSError as exc:
                if getattr(exc, "winerror", None) in (183, 80):
                    if conflict == "skip":
                        raise ComicError("output_conflict", f"文件已存在，已按设置跳过：{name}")
                    continue
                raise
        raise ComicError("output_conflict", "同名文件过多，无法保存。")

    def _record_summary(self, status: str) -> None:
        self.status = status
        labels = dict(STATUS_LABELS)
        idx_map = {(c.group_id, c.chapter_id): c for c in self.book.chapters}
        all_keys = [f"{gid}/{cid}" for (gid, cid) in self.selected]
        # Write per-chapter receipt rows so downloaded_chapter_keys() matches every completed chapter,
        # including merged (selection) books where many chapterKeys point to one published file.
        for key in all_keys:
            key_products = [p for p in self.products if key in p.get("chapterKeys", []) and Path(p.get("path", "")).is_file()]
            eff_status = "completed" if key_products else (status if not self.failures else ("failed" if status in ("failed", "partial_failed") else status))
            rec_id = f"{self.task_id}-{hashlib.sha256(key.encode('utf-8')).hexdigest()[:12]}"
            ch_title = idx_map[key].title if key in idx_map else key
            rec = {
                "taskId": rec_id,
                "sourceId": self.source.source_id,
                "sourceVersion": self.source.version,
                "workId": self.book.work_id,
                "title": self.book.title,
                "author": self.book.author,
                "chapterKey": key,
                "groupId": key.split("/", 1)[0],
                "chapterId": key.split("/", 1)[1],
                "chapterTitle": ch_title,
                "format": self.output_format,
                "unitMode": self.unit_mode,
                "direction": self.direction,
                "status": eff_status,
                "statusText": labels.get(eff_status, eff_status),
                "completedPages": self.completed_pages,
                "totalPages": self.total_pages,
                "failedPages": self.failed_pages,
                "products": key_products,
                "failures": [f for f in self.failures if key in f.get("chapters", []) or f.get("chapters") is None] if not key_products else [],
                "createdAt": time.time(),
                "updatedAt": time.time(),
                "receiptToken": uuid.uuid5(uuid.NAMESPACE_OID, f"{key_products[0]['path']}:{key}:{self.output_format}").hex if key_products else "",
            }
            self.history.put(rec)


def unit_mode_not_group(mode: str) -> bool:
    return mode != "chapter"


class _CombinedChapter:
    def __init__(self, title: str, chapters: list[ComicChapter]) -> None:
        self.title = title
        self.pages = []
        for ch in chapters:
            self.pages.extend(sorted(ch.pages, key=lambda p: p.ordinal))
