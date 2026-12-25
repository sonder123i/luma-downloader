"""Resumable local comic export runner (CBZ / EPUB / images).

Ownership model:
- Only staged files inside an owned task folder (token-verified) are written.
- Each unit publishes via no-replace rename from its staging dir to target dir
  (same volume required for the final move; we stage inside a hidden owned
  subdirectory of ``output_dir`` to guarantee same-volume atomic rename).
- Durable per-unit ledger records published filenames + sha256 so reopen after
  cancel/crash never produces duplicate visible products or overwrites user files.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from .cbz import verify_cbz, write_cbz
from .epub import verify_epub, write_epub
from .errors import ComicError
from .model import ComicBook
from .naming import clean_stem
from .plan import BookUnit, ComicOutputPlan

STAGE_PREFIX = ".luma-comic-stage-"


class ExportLedger:
    def __init__(self, state_dir: Path) -> None:
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.state_dir / "ledger.json"
        self._lock = threading.Lock()
        self._state = self._load()

    def _load(self) -> dict:
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if (isinstance(data, dict) and data.get("version") == 1
                        and isinstance(data.get("units"), dict)
                        and isinstance(data.get("token"), str)
                        and re.fullmatch(r"[0-9a-f]{32}", data["token"])):
                    return data
            except (OSError, ValueError):
                pass
        return {"version": 1, "token": uuid.uuid4().hex, "units": {}}

    def save(self) -> None:
        with self._lock:
            tmp = self.state_dir / f"ledger.{os.getpid()}.tmp"
            tmp.write_text(json.dumps(self._state, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)

    def completed(self, unit_id: str) -> dict | None:
        return self._state["units"].get(unit_id)

    @staticmethod
    def verify_completed(info: dict, out_dir: Path) -> Path | None:
        """Return the verified product path for a ledger entry, or None to rebuild."""
        if not isinstance(info, dict):
            return None
        try:
            p = Path(str(info.get("path") or ""))
            if not p.is_file() or p.resolve().parent != Path(out_dir).resolve():
                return None
            if isinstance(info.get("size"), int) and p.stat().st_size != info["size"]:
                return None
            want = str(info.get("sha256") or "").lower()
            if want:
                h = hashlib.sha256()
                with p.open("rb") as f:
                    for block in iter(lambda: f.read(1024 * 1024), b""):
                        h.update(block)
                if h.hexdigest() != want:
                    return None
            return p
        except OSError:
            return None

    def record_done(self, unit_id: str, info: dict) -> None:
        self._state["units"][unit_id] = info
        self.save()

    @property
    def token(self) -> str:
        return self._state["token"]


class ExportRunner:
    """Execute a frozen ComicOutputPlan with progress, cancel and resume."""

    def __init__(self, book: ComicBook, plan: ComicOutputPlan, *, state_dir: str | Path) -> None:
        self.book = book
        self.plan = plan
        self.ledger = ExportLedger(Path(state_dir))
        self._cancel = threading.Event()
        self._pause = threading.Event()
        self._pause.set()
        self._lock = threading.Lock()
        self.status = "queued"   # queued/downloading/packaging/verifying/paused/completed/partial_failed/cancelled/failed
        self.progress = {
            "unitIndex": 0,
            "unitCount": len(plan.units),
            "currentChapter": "",
            "currentPage": 0,
            "totalPagesInUnit": 0,
            "completedPages": 0,
            "totalKnownPages": sum(u.total_pages for u in plan.units),
            "failedPages": 0,
            "phase": "等待",
            "completedProducts": [],
            "failedProducts": [],
            "skippedProducts": [],
        }

    def cancel(self) -> None:
        self._cancel.set()
        self._pause.set()

    def pause(self) -> None:
        self._pause.clear()

    def resume(self) -> None:
        self._pause.set()

    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def _cancel_or_pause(self) -> bool:
        # Block inside writer while paused; never publish a half-written unit while paused.
        while not self._cancel.is_set():
            if self._pause.is_set():
                return False
            self.status = "paused"
            self.progress["phase"] = "暂停"
            time.sleep(0.05)
        return True

    def _stage_dir(self) -> Path:
        # Hidden staging folder under target dir for atomic same-volume publish.
        return Path(self.plan.output_dir) / f"{STAGE_PREFIX}{self.ledger.token}"

    def run(self) -> dict:
        out_dir = Path(self.plan.output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        self.status = "packaging"
        with self._lock:
            for index, unit in enumerate(self.plan.units):
                if self.cancelled():
                    self.status = "cancelled"
                    self.progress["phase"] = "已取消"
                    return self._result()
                self._pause.wait()

                done = self.ledger.completed(unit.unit_id)
                if done and self.ledger.verify_completed(done, out_dir) is not None:
                    # Already published in a previous run; reconcile, never republish.
                    self.progress["completedProducts"].append(done)
                    continue

                stage_dir = self._stage_dir()
                stage_dir.mkdir(parents=True, exist_ok=True)
                self.progress.update({
                    "unitIndex": index + 1,
                    "currentChapter": unit.chapters[0].title if len(unit.chapters) == 1 else f"{len(unit.chapters)} 话合卷",
                    "completedPages": 0,
                    "totalPagesInUnit": unit.total_pages,
                    "phase": "成书中",
                })
                self._pause.wait()
                if self.cancelled():
                    self.status = "cancelled"
                    self.progress["phase"] = "已取消"
                    return self._result()
                self.status = "packaging"
                stage_file = stage_dir / f"{index:04d}{unit.ext}"

                def page_progress(done_pages: int, total_pages: int, _bytes: int) -> None:
                    self.progress["currentPage"] = done_pages
                    self.progress["completedPages"] = done_pages

                try:
                    if not unit.ready or any(not c.complete for c in unit.chapters):
                        raise ComicError("missing_pages", "所选章节存在缺页、空章或损坏图片，已跳过以保留正确成品。")
                    if not unit.chapters or unit.total_pages == 0:
                        raise ComicError("empty_pages", "没有可写入的图片。")
                    if self.plan.format == "cbz":
                        write_cbz(unit.chapters[0] if len(unit.chapters) == 1 else _CompositeChapter(unit), stage_file,
                                  cancel_check=self._cancel_or_pause, progress=page_progress)
                    elif self.plan.format == "epub":
                        title = self.book.title if len(unit.chapters) == 1 else unit.stem
                        write_epub(unit.chapters, stage_file, title=title, language=self.plan.language,
                                   direction=self.plan.direction, author=self.book.author,
                                   cancel_check=self._cancel_or_pause, progress=page_progress)
                    else:
                        raise ComicError("invalid_format", "当前运行器支持 CBZ 与 EPUB 输出；原始图片请直接复制章节。")

                    self.status = "verifying"
                    self.progress["phase"] = "校验中"
                    if self.plan.format == "cbz":
                        verify_cbz(stage_file)
                    else:
                        verify_epub(stage_file, expected_chapters=unit.chapters, direction=self.plan.direction)

                    if self.cancelled():
                        raise ComicError("cancelled", "导出已取消。")

                    # Publish atomically with no-overwrite reservation.
                    final_path = self._publish_exclusive(stage_file, out_dir, unit)
                    _h = hashlib.sha256()
                    with final_path.open("rb") as _f:
                        for _block in iter(lambda: _f.read(1024 * 1024), b""):
                            _h.update(_block)
                    info = {
                        "unitId": unit.unit_id,
                        "name": final_path.name,
                        "path": str(final_path),
                        "size": final_path.stat().st_size,
                        "sha256": _h.hexdigest(),
                    }
                    self.ledger.record_done(unit.unit_id, info)
                    self.progress["completedProducts"].append(info)
                except ComicError as exc:
                    if exc.code == "cancelled":
                        self.status = "cancelled"
                        self.progress["phase"] = "已取消"
                        self._cleanup_stage_file(stage_file)
                        return self._result()
                    self.progress["failedProducts"].append({
                        "unitId": unit.unit_id,
                        "chapters": [c.title for c in unit.chapters],
                        "reason": exc.message,
                        "code": exc.code,
                    })
                except OSError as exc:
                    self.progress["failedProducts"].append({
                        "unitId": unit.unit_id,
                        "chapters": [c.title for c in unit.chapters],
                        "reason": f"写入失败：{exc.strerror or str(exc)}",
                        "code": "io_error",
                    })
                finally:
                    self._cleanup_stage_file(stage_file)
                    # Clean up stage dir only if it belongs to our token and is empty.
                    try:
                        if stage_dir.name == f"{STAGE_PREFIX}{self.ledger.token}":
                            stage_dir.rmdir()
                    except OSError:
                        pass

        failed = len(self.progress["failedProducts"])
        done = len(self.progress["completedProducts"])
        if failed and done:
            self.status = "partial_failed"
        elif failed:
            self.status = "failed"
        else:
            self.status = "completed"
        self.progress["phase"] = {"completed": "已完成", "partial_failed": "部分失败", "failed": "失败"}[self.status]
        return self._result()

    def _publish_exclusive(self, stage_file: Path, out_dir: Path, unit: BookUnit) -> Path:
        """Atomically claim a non-existing target path via os.rename (Windows exclusive)."""
        from .naming import fit_stem_for_dir
        ext = unit.ext
        stem = fit_stem_for_dir(unit.stem, out_dir)
        for n in range(10000):
            candidate = f"{stem}{f' ({n})' if n else ''}{ext}"
            target = out_dir / candidate
            try:
                # On Windows, os.rename fails if destination exists (no replacement).
                if os.name != "nt":
                    os.link(stage_file, target)  # POSIX exclusive hard link
                    stage_file.unlink()
                else:
                    os.rename(stage_file, target)
                return target
            except FileExistsError:
                if self.plan.conflict == "skip":
                    raise ComicError("output_conflict", f"目标文件已存在，按设置跳过：{candidate}")
                continue
            except OSError as exc:
                if getattr(exc, "winerror", None) in (183, 80):  # ERROR_ALREADY_EXISTS / ERROR_FILE_EXISTS
                    if self.plan.conflict == "skip":
                        raise ComicError("output_conflict", f"目标文件已存在，按设置跳过：{candidate}")
                    continue
                raise
        raise ComicError("output_conflict", "同名文件过多，无法避让。")

    @staticmethod
    def _cleanup_stage_file(stage_file: Path) -> None:
        try:
            stage_file.unlink(missing_ok=True)
        except OSError:
            pass

    def _result(self) -> dict:
        return {"status": self.status, "progress": dict(self.progress)}


class _CompositeChapter:
    """Adapter exposing combined pages in chapter-then-ordinal order."""

    def __init__(self, unit: BookUnit) -> None:
        self.title = unit.stem
        self.pages = [p for ch in unit.chapters for p in sorted(ch.pages, key=lambda p: p.ordinal)]
