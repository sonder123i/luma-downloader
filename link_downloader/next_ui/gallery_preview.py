"""Off-GUI-thread gallery thumbnail and large-image preview bridge for next_ui.

Reuses ``link_downloader.gallery_worker`` (stdio JSON, decoded pixels only,
no raw URLs or share tokens cross back into Python/QML).  Images are pushed
into ``StageImageProvider`` under keys scoped to ``(entryKey, itemKey, rev)``
so switching posts or stopping the session drops every late response cleanly.
"""

from __future__ import annotations

import json
import sys
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, QProcess, QTimer, Signal
from PySide6.QtGui import QImage

from ..preview_service import decode_pixels
from ..windows_job import attach_process, close_job

_MAX_BUFFER = 6_000_000
_MAX_THUMBS_PER_REQUEST = 48
_SITE_MAP = {
    "douyin": "gallery",
    "gallery": "gallery",
    "kuaishou": "kuaishou",
    "instagram": "instagram",
    "x": "x",
    "xiaohongshu": "xiaohongshu",
    "bilibili": "bilibili",
}


def gallery_image_key(entry_key: str, item_key: str, revision: int, *, large: bool = False) -> str:
    tag = "large" if large else "thumb"
    return f"gal_{tag}_{revision}_{entry_key}_{item_key}"


class GalleryPreviewBridge(QObject):
    """Bounded, cancellation-safe gallery image session for the workbench."""

    thumbUpdated = Signal(str, str, str, str)  # entryKey, itemKey, state, imageUrl
    coverUpdated = Signal(str, str, str, str)  # entryKey, itemKey, state, imageUrl
    previewUpdated = Signal(dict)  # sanitized lightbox payload

    def __init__(
        self,
        image_provider: Any,
        parent: QObject | None = None,
        *,
        process_factory: Callable[[QObject], Any] | None = None,
        thumb_timeout_ms: int = 20_000,
        start_timeout_ms: int = 12_000,
        max_cache: int = 96,
    ) -> None:
        super().__init__(parent)
        self._provider = image_provider
        self._process_factory = process_factory
        self._thumb_timeout_ms = thumb_timeout_ms
        self._start_timeout_ms = start_timeout_ms
        self._max_cache = max(8, int(max_cache))

        self._revision = 0
        self._entry_key = ""
        self._site = ""
        self._request: dict[str, Any] | None = None
        self._tokens: dict[str, str] = {}
        self._titles: dict[str, str] = {}
        self._kinds: dict[str, str] = {}
        self._queue: OrderedDict[tuple[str, bool], None] = OrderedDict()
        self._states: dict[str, str] = {}
        self._cached_keys: OrderedDict[str, str] = OrderedDict()
        self._large_keys: dict[str, str] = {}
        self._cover_item: str = ""
        self._current: tuple[str, bool, int] | None = None
        self._process: Any = None
        self._handle: Any = None
        self._buffer = bytearray()
        self._preview: dict[str, Any] = {
            "open": False, "entryKey": "", "itemKey": "", "title": "",
            "state": "idle", "imageUrl": "", "error": "",
        }
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._on_timeout)

    @property
    def revision(self) -> int:
        return self._revision

    @property
    def preview_state(self) -> dict[str, Any]:
        return dict(self._preview)

    def thumb_map(self, entry_key: str) -> dict[str, dict[str, str]]:
        if entry_key != self._entry_key:
            return {}
        out: dict[str, dict[str, str]] = {}
        for ik, st in self._states.items():
            ck = self._cached_keys.get(ik, "")
            out[ik] = {
                "state": st,
                "imageUrl": f"image://stage/gallery/{ck}" if (st == "ready" and ck) else "",
            }
        return out

    def bind_post(
        self,
        entry_key: str,
        site: str,
        canonical_url: str,
        items: list[dict[str, Any]],
        *,
        context_url: str = "",
    ) -> bool:
        """Start/reuse a session for one gallery post. Switching cancels the old one."""
        norm_site = _SITE_MAP.get(str(site or "").lower(), "")
        if not norm_site or not canonical_url:
            return False
        if entry_key == self._entry_key and self._request is not None:
            return True
        self.stop(close_preview=True)
        self._revision += 1
        self._entry_key = str(entry_key)
        self._site = norm_site
        req: dict[str, Any] = {"site": norm_site, "url": str(canonical_url)}
        if norm_site == "xiaohongshu" and context_url:
            req["context_url"] = str(context_url)
        self._request = req
        for row in items or []:
            if not isinstance(row, dict):
                continue
            ik = str(row.get("itemKey") or "")
            token = str(row.get("selection") or "")
            if ik and token:
                self._tokens[ik] = token
                self._titles[ik] = str(row.get("title") or "")
                self._kinds[ik] = str(row.get("mediaKind") or "image")
        return True

    def request_thumbs(self, entry_key: str, item_keys: list[str]) -> int:
        """Queue visible thumbnail keys only (deduped, skips audio and cached)."""
        if entry_key != self._entry_key or not self._request:
            return 0
        queued = 0
        for raw_key in (item_keys or [])[:_MAX_THUMBS_PER_REQUEST]:
            ik = str(raw_key or "")
            if not ik or ik not in self._tokens:
                continue
            if self._kinds.get(ik) == "audio":
                continue
            if self._states.get(ik) in {"ready", "failed"}:
                continue
            if (self._current and self._current[0] == ik and not self._current[1]):
                continue
            if (ik, False) not in self._queue:
                self._queue[(ik, False)] = None
                self._states[ik] = "loading"
                self.thumbUpdated.emit(entry_key, ik, "loading", "")
                queued += 1
        self._pump()
        return queued

    def retry_thumb(self, entry_key: str, item_key: str) -> bool:
        if entry_key != self._entry_key or item_key not in self._tokens:
            return False
        if self._kinds.get(item_key) == "audio":
            return False
        self._states.pop(item_key, None)
        old_key = self._cached_keys.pop(item_key, None)
        if old_key:
            self._provider.put_image(old_key, None)
        return self.request_thumbs(entry_key, [item_key]) > 0

    def request_cover(self, entry_key: str, item_key: str) -> bool:
        """Fetch a crisp 1024px hero cover without opening the lightbox."""
        if entry_key != self._entry_key or item_key not in self._tokens:
            return False
        if self._kinds.get(item_key) == "audio":
            return False
        self._cover_item = str(item_key)
        cached_large = self._large_keys.get(item_key)
        if cached_large:
            self.coverUpdated.emit(entry_key, item_key, "ready", f"image://stage/gallery/{cached_large}")
            return True
        job = (item_key, True)
        if self._current and self._current[0] == item_key and self._current[1]:
            return True
        if job not in self._queue:
            self._queue[job] = None
            self._queue.move_to_end(job, last=False)
        self._pump()
        return True

    def request_preview(self, entry_key: str, item_key: str) -> bool:
        """Open lightbox and prioritize large preview without changing selection."""
        if entry_key != self._entry_key or item_key not in self._tokens:
            return False
        if self._kinds.get(item_key) == "audio":
            self._set_preview(open_=True, entry_key=entry_key, item_key=item_key,
                              title=self._titles.get(item_key, ""), state="failed",
                              image_url="", error="音频项目没有可预览的图片。")
            return False
        cached_large = self._large_keys.get(item_key)
        if cached_large:
            self._set_preview(open_=True, entry_key=entry_key, item_key=item_key,
                              title=self._titles.get(item_key, ""), state="ready",
                              image_url=f"image://stage/gallery/{cached_large}", error="")
            return True
        self._set_preview(open_=True, entry_key=entry_key, item_key=item_key,
                          title=self._titles.get(item_key, ""), state="loading",
                          image_url="", error="")
        job = (item_key, True)
        self._queue[job] = None
        self._queue.move_to_end(job, last=False)
        self._pump()
        return True

    def close_preview(self) -> None:
        if self._preview.get("open"):
            self._set_preview(open_=False, entry_key="", item_key="", title="",
                              state="idle", image_url="", error="")

    def _set_preview(self, *, open_: bool, entry_key: str, item_key: str, title: str,
                     state: str, image_url: str, error: str) -> None:
        self._preview = {
            "open": bool(open_), "entryKey": entry_key, "itemKey": item_key,
            "title": title, "state": state, "imageUrl": image_url, "error": error,
        }
        self.previewUpdated.emit(dict(self._preview))

    def _spawn(self) -> bool:
        if self._process is not None:
            return True
        rev = self._revision
        if self._process_factory is not None:
            proc = self._process_factory(self)
        else:
            proc = QProcess(self)
            proc.setProgram(str(Path(sys.executable).with_name("python.exe")))
            proc.setArguments(["-m", "link_downloader.gallery_worker"])
            proc.setWorkingDirectory(str(Path(__file__).resolve().parents[2]))
        proc.readyReadStandardOutput.connect(lambda r=rev: self._on_stdout(r))
        proc.finished.connect(lambda *_, r=rev: self._on_worker_error(r))
        proc.errorOccurred.connect(lambda *_, r=rev: self._on_worker_error(r))
        if hasattr(proc, "readyReadStandardError"):
            proc.readyReadStandardError.connect(lambda p=proc: p.readAllStandardError())
        self._process = proc
        self._buffer = bytearray()
        self._handle = None
        self._timer.start(self._start_timeout_ms)
        proc.start()
        return True

    def _pump(self) -> None:
        if not self._request or self._current is not None or not self._queue:
            return
        if self._process is None:
            self._spawn()
            return
        if self._handle is None and self._process_factory is None:
            return
        (ik, large), _ = self._queue.popitem(last=False)
        token = self._tokens.get(ik)
        if not token:
            self._pump()
            return
        self._current = (ik, large, self._revision)
        payload = json.dumps({"selection": token, "large": bool(large)}).encode("utf-8") + b"\n"
        self._process.write(payload)
        self._timer.start(self._thumb_timeout_ms)

    def _on_stdout(self, rev: int) -> None:
        if rev != self._revision or self._process is None:
            return
        data = self._process.readAllStandardOutput()
        raw = bytes(data.data()) if hasattr(data, "data") else bytes(data)
        self._buffer.extend(raw)
        if len(self._buffer) > _MAX_BUFFER:
            self._on_worker_error(rev)
            return
        while rev == self._revision and b"\n" in self._buffer:
            line, _, self._buffer = self._buffer.partition(b"\n")
            try:
                frame = json.loads(line)
            except (ValueError, TypeError):
                self._on_worker_error(rev)
                return
            kind = frame.get("kind") if isinstance(frame, dict) else None
            if kind == "ready" and self._handle is None:
                if self._process_factory is None:
                    try:
                        self._handle = attach_process(frame["pid"])
                    except (OSError, KeyError, TypeError):
                        self._on_worker_error(rev)
                        return
                else:
                    self._handle = True
                if self._request is not None:
                    self._process.write(json.dumps(self._request).encode("utf-8") + b"\n")
                self._timer.stop()
                self._pump()
            elif kind == "pixels" and self._current is not None:
                ik, large, req_rev = self._current
                self._current = None
                self._timer.stop()
                if req_rev != self._revision:
                    continue
                self._apply_pixels(ik, large, frame)
                self._pump()
            else:
                self._on_worker_error(rev)
                return

    def _apply_pixels(self, item_key: str, large: bool, frame: dict[str, Any]) -> None:
        try:
            image = decode_pixels(frame, edge=1024 if large else 256)
        except Exception:
            image = QImage()
        if image.isNull():
            if large:
                if self._preview.get("open") and self._preview.get("itemKey") == item_key:
                    self._set_preview(open_=True, entry_key=self._entry_key, item_key=item_key,
                                      title=self._titles.get(item_key, ""), state="failed",
                                      image_url="", error="图片预览暂不可用或已损坏，可重试或直接勾选下载。")
                if self._cover_item == item_key:
                    self.coverUpdated.emit(self._entry_key, item_key, "failed", "")
            else:
                self._states[item_key] = "failed"
                self.thumbUpdated.emit(self._entry_key, item_key, "failed", "")
            return
        cache_key = gallery_image_key(self._entry_key, item_key, self._revision, large=large)
        self._provider.put_image(cache_key, image)
        url = f"image://stage/gallery/{cache_key}"
        if large:
            old = self._large_keys.get(item_key)
            if old and old != cache_key:
                self._provider.put_image(old, None)
            self._large_keys[item_key] = cache_key
            if self._cover_item == item_key:
                self.coverUpdated.emit(self._entry_key, item_key, "ready", url)
            if self._preview.get("open") and self._preview.get("itemKey") == item_key:
                self._set_preview(open_=True, entry_key=self._entry_key, item_key=item_key,
                                  title=self._titles.get(item_key, ""), state="ready",
                                  image_url=url, error="")
        else:
            self._cached_keys[item_key] = cache_key
            self._cached_keys.move_to_end(item_key)
            while len(self._cached_keys) > self._max_cache:
                _, evicted = self._cached_keys.popitem(last=False)
                self._provider.put_image(evicted, None)
            self._states[item_key] = "ready"
            self.thumbUpdated.emit(self._entry_key, item_key, "ready", url)

    def _on_timeout(self) -> None:
        self._on_worker_error(self._revision)

    def _on_worker_error(self, rev: int) -> None:
        if rev != self._revision:
            return
        pending = list(self._queue)
        if self._current is not None and self._current[2] == rev:
            pending.append((self._current[0], self._current[1]))
        self._kill_process()
        self._current = None
        self._queue.clear()
        for ik, large in pending:
            if large:
                if self._preview.get("open") and self._preview.get("itemKey") == ik:
                    self._set_preview(open_=True, entry_key=self._entry_key, item_key=ik,
                                      title=self._titles.get(ik, ""), state="failed",
                                      image_url="", error="图片读取超时或失败，可重试或直接勾选下载。")
                if self._cover_item == ik:
                    self.coverUpdated.emit(self._entry_key, ik, "failed", "")
            else:
                self._states[ik] = "failed"
                self.thumbUpdated.emit(self._entry_key, ik, "failed", "")

    def _kill_process(self) -> None:
        self._timer.stop()
        proc = self._process
        self._process = None
        self._buffer = bytearray()
        if self._handle is not None and self._handle is not True:
            try:
                close_job(self._handle)
            except Exception:
                pass
        self._handle = None
        if proc is not None:
            try:
                proc.closeWriteChannel()
            except Exception:
                pass
            try:
                if hasattr(proc, "state") and proc.state() != QProcess.ProcessState.NotRunning:
                    proc.kill()
                    proc.waitForFinished(300)
            except Exception:
                pass

    def stop(self, *, close_preview: bool = False) -> None:
        """Cancel active worker, evict session images and invalidate late frames."""
        self._revision += 1
        self._kill_process()
        self._current = None
        self._queue.clear()
        for ck in self._cached_keys.values():
            self._provider.put_image(ck, None)
        for ck in self._large_keys.values():
            self._provider.put_image(ck, None)
        self._cached_keys.clear()
        self._large_keys.clear()
        self._cover_item = ""
        self._states.clear()
        self._tokens.clear()
        self._titles.clear()
        self._kinds.clear()
        self._request = None
        self._entry_key = ""
        self._site = ""
        if close_preview:
            self.close_preview()
