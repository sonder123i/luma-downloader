"""Async video metadata, multi-part/collection, and RGBA cover bridge for QML next_ui."""

from __future__ import annotations

from collections import OrderedDict
import hashlib
import re
from typing import Any, Callable

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImage

from .. import (
    bilibili,
    bilibili_collection,
    bilibili_favorites,
    bilibili_opus,
    bilibili_space,
    domestic_share,
    domestic_short_links,
    douyin_gallery,
    douyin_series,
    instagram_gallery,
    kuaishou_gallery,
    quality_details,
    site_media,
    source_choice,
    video_output,
    web_media,
    x_gallery,
    xiaohongshu_gallery,
    youtube_playlist,
)
from ..download_job import DownloadJob
from ..history import SIGNATURE_PARAMS
from ..preview_service import decode_pixels
from urllib.parse import unquote, urlsplit

def _private_url(url: str) -> bool:
    """Temporary authorization in a preview URL must not reach the shared cache."""
    try:
        parts = urlsplit(str(url or "").strip())
    except ValueError:
        return True
    if parts.username is not None or parts.password is not None or parts.fragment:
        return True
    keys = {
        unquote(segment.partition("=")[0]).lower()
        for segment in parts.query.split("&") if segment
    }
    return bool(keys & SIGNATURE_PARAMS)


_GALLERY_INSPECT_OPS = {
    "inspect_bilibili_opus": "bilibili",
    "inspect_douyin_gallery": "douyin",
    "inspect_kuaishou_gallery": "kuaishou",
    "inspect_instagram_gallery": "instagram",
    "inspect_x_gallery": "x",
    "inspect_xiaohongshu_gallery": "xiaohongshu",
}


def pick_inspect_operation(url: str) -> str:
    """Choose the cheapest real worker inspect operation for a video/gallery/list URL."""
    if web_media.channels_page(url):
        return "inspect_web_media"
    if domestic_share.platform(url) == "B站":
        return "expand_share"
    if douyin_series.reference(url):
        return "inspect_douyin_series"
    short = domestic_short_links.short_ref(url)
    if short is not None:
        return f"inspect_{short.platform}_gallery"
    if douyin_gallery.gallery_ref(url) is not None:
        return "inspect_douyin_gallery"
    if kuaishou_gallery.gallery_ref(url) is not None:
        return "inspect_kuaishou_gallery"
    if instagram_gallery.gallery_ref(url) is not None:
        return "inspect_instagram_gallery"
    if x_gallery.gallery_ref(url) is not None or x_gallery.indexed_ref(url) is not None:
        return "inspect_x_gallery"
    if xiaohongshu_gallery.gallery_ref(url) is not None:
        return "inspect_xiaohongshu_gallery"
    if youtube_playlist.playlist_ref(url) is not None:
        return "inspect_youtube_playlist"
    if bilibili_space.space_ref(url) is not None:
        return "inspect_space"
    if bilibili_favorites.favorites_ref(url) is not None:
        return "inspect_favorites"
    if bilibili_opus.opus_ref(url) is not None:
        return "inspect_bilibili_opus"
    if bilibili_collection.collection_ref(url) is not None:
        return "inspect_collection"
    if bilibili.video_ref(url) is not None:
        return "inspect_parts"
    return "inspect"


def _qualities_from_frame(frame: dict[str, Any]) -> list[dict[str, Any]]:
    heights = frame.get("heights") or []
    sizes = frame.get("sizes") if isinstance(frame.get("sizes"), dict) else {}
    q_details = quality_details.sanitize(frame.get("quality_details"))
    choices = frame.get("source_choices")
    codes = frame.get("video_codecs")
    items: list[dict[str, Any]] = []
    seen: set[int] = set()
    for raw_h in [None, *(heights if isinstance(heights, (list, tuple)) else ())]:
        try:
            h = -1 if raw_h is None else int(raw_h)
        except (TypeError, ValueError, OverflowError):
            continue
        if (raw_h is not None and not 0 < h <= 16384) or h in seen:
            continue
        seen.add(h)
        key = "auto" if h == -1 else str(h)
        detail = q_details.get(key, {})
        sz = sizes.get(key)
        if sz is None:
            sz = sizes.get(h)
        est = detail.get("size_kind") != quality_details.SIZE_EXACT
        sz_bytes = -1
        if isinstance(sz, dict):
            if type(sz.get("bytes")) in (int, float) and 0 < sz["bytes"] < 2**60:
                sz_bytes = int(sz["bytes"])
            est = bool(sz.get("estimated", False))
        elif type(sz) in (int, float) and 0 < sz < 2**60:
            sz_bytes = int(sz)
        bits = []
        tier = detail.get("tier") if isinstance(detail.get("tier"), str) else ""
        if tier:
            bits.append(tier)
        if detail.get("height"):
            bits.append(f"{detail['width']} × {detail['height']}" if detail.get("width") else f"{detail['height']}p")
        if detail.get("fps"):
            bits.append(f"{detail['fps']:g} fps")
        if detail.get("range"):
            bits.append(detail["range"])
        if detail.get("vcodec"):
            bits.append(detail["vcodec"])
        if detail.get("kbps"):
            bits.append(f"{detail['kbps']} kb/s")
        if detail.get("silent"):
            bits.append("无声")
        elif detail.get("acodec"):
            bits.append(detail["acodec"])
            if detail["acodec"] in ("AC-3", "E-AC-3"):
                bits.insert(0, "部分播放器可能无声")
        if sz_bytes > 0:
            bits.append(("约 " if est else "") + quality_details.size_text(sz_bytes))
        policies = choices.get(key) if isinstance(choices, dict) else None
        options = codes.get(key) if isinstance(codes, dict) else None
        # The site's own tier name ("1080P 高清") is the primary label for a
        # specific height; the plain height is only the fallback.  A vertical
        # 480x640 clip is therefore "480P 标清", never "640p".  The "auto"
        # entry keeps its own label so it never duplicates the top tier chip.
        label = "自动最佳" if h == -1 else (tier or f"{h}p")
        items.append({"value": h, "label": label,
                      "sizeBytes": sz_bytes, "estimated": est and sz_bytes > 0,
                      "description": " · ".join(bits),
                      "codecs": [k for k in video_output.CODECS if isinstance(options, list) and k in options],
                      "policies": _policy_labels(policies)})
    return items


def _audio_streams_from_frame(frame: dict[str, Any]) -> list[dict[str, Any]]:
    """Whitelisted standalone audio rows plus the fixed MP3 conversion row."""
    if frame.get("audio_available") is False:
        return []
    rows = quality_details.sanitize_audio(frame.get("audio_streams"))
    for row in rows:
        row["mode"] = "original_audio"
    rows.append(dict(quality_details.mp3_stream(), mode="audio"))
    return rows


def _locked_qualities_from_frame(frame: dict[str, Any]) -> list[dict[str, Any]]:
    return quality_details.sanitize_locked(frame.get("locked_qualities"))


def _policy_labels(choices):
    """Accept only the fixed source_choice preview vocabulary at the UI boundary."""
    if not isinstance(choices, dict):
        return {}
    valid = {}
    for policy in source_choice.POLICIES:
        for codec in ("", *video_output.CODECS):
            key = policy + ("-" + codec if codec else "")
            label = choices.get(key)
            if isinstance(label, str) and len(label) < 120 and re.fullmatch(
                r"(?:[0-9]{1,5}p|分辨率未知) · (?:H\.26[45]|VP9|AV1|编码未知) · "
                r"(?:SDR|HDR(?:10\+?|12| \(PQ\))?|HLG|杜比视界|动态范围未知)"
                r"(?: · [0-9]{1,8} kb/s)?(?: · (?:AAC|OPUS|VORBIS|MP3|AC3|EAC3|FLAC|ALAC))?", label):
                valid[key] = label
    return valid


class PreviewBridge(QObject):
    """Runs bounded, cancellable DownloadJob inspections without blocking Qt Quick."""

    metadataReady = Signal(str, dict)
    canonicalVideoReady = Signal(str, str)
    noteVideoReady = Signal(str, str, dict)
    listReady = Signal(str, str, dict)  # entry_key, mode ("parts"|"collection"), frame
    coverReady = Signal(str, str, object)  # entry_key, cover_key, QImage
    coverFailed = Signal(str, str)  # entry_key, cover_key
    inspectFailed = Signal(str, str, str)  # entry_key, message, diagnostic
    busyChanged = Signal(bool)

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        job_factory: Callable[[QObject], Any] | None = None,
        max_covers: int = 32,
        max_pending_covers: int = 2,
    ) -> None:
        super().__init__(parent)
        self._job_factory = job_factory if job_factory is not None else DownloadJob
        self._max_covers = max_covers
        self._max_pending_covers = max(1, max_pending_covers)
        self._generation = 0
        self._requests = {}
        self._waiting = OrderedDict()
        self._running = set()
        self._metadata = {}
        self._cache = OrderedDict()
        self.accept_target = None
        self._token_seq = 0
        self._active_jobs: dict[str, Any] = {}
        self._job_tokens: dict[str, int] = {}
        # Multiple parts of a post often share the same cover URL.
        self._pending_covers: OrderedDict[str, dict[int, tuple[str, Any]]] = OrderedDict()
        self._images: OrderedDict[str, QImage] = OrderedDict()

    @property
    def is_busy(self) -> bool:
        return bool(self._active_jobs)

    def get_image(self, cover_key: str) -> QImage | None:
        return self._images.get(cover_key)

    def _pump(self):
        while self._waiting and len(self._running) < 4:
            job, (op, url, options) = self._waiting.popitem(last=False)
            self._running.add(job)
            job.start(op, url, preview=True, **options)

    def _retire(self, job):
        self._running.discard(job)
        self._metadata.pop(job, None)
        for key, current in list(self._requests.items()):
            if current is job:
                del self._requests[key]
        if self._waiting.pop(job, None) is not None:
            job.deleteLater()
        else:
            job.cancel()

    def start_inspect(self, entry_key: str, url: str, *, force_single: bool = False,
                      force_web: bool = False, channel_source=None) -> str:
        self.cancel_entry(entry_key)
        try:
            op = "inspect" if force_single else pick_inspect_operation(url)
            info = domestic_share.identity(url)
        except ValueError:
            self.inspectFailed.emit(entry_key, domestic_share.ERROR, "invalid_part")
            return ""
        if info.get("mediaType") == "invalid":
            self.inspectFailed.emit(entry_key, domestic_share.ERROR, "invalid_part")
            return ""
        if force_web:
            op = "inspect_web_media"
        self._token_seq += 1
        token = self._token_seq
        # Scoped sources never join another request or enter the public cache.
        # Private URLs use a digest instead of the raw address, and never share
        # one cached result between different authorizations.
        canonical = info.get("canonicalUrl")
        scoped = bool(channel_source or xiaohongshu_gallery.share_context(url))
        private = _private_url(url)
        locator = hashlib.sha256(url.encode("utf-8")).hexdigest() if private else (canonical or url)
        key = (self._generation, op, locator, token if scoped else None)
        cacheable = bool(canonical and op == "inspect" and not scoped and not private)
        if cacheable and key in self._cache:
            self.metadataReady.emit(entry_key, self._cache[key])
            return op
        job = self._requests.get(key)
        if job is not None:
            self._active_jobs[entry_key] = job
            self._job_tokens[entry_key] = token
            if job in self._metadata:
                self._handle_metadata(entry_key, token, job, self._metadata[job])
            return op
        job = self._job_factory(self)
        self._requests[key] = self._active_jobs[entry_key] = job
        self._job_tokens[entry_key] = token

        def listeners():
            return [(k, self._job_tokens[k]) for k, j in self._active_jobs.items() if j is job]

        def _on_meta(frame):
            if self._requests.get(key) is not job:
                return
            self._metadata[job] = frame
            for ek, current in listeners():
                if self._job_tokens.get(ek) == current:
                    self._handle_metadata(ek, current, job, frame)

        def _on_done(frame):
            if self._requests.get(key) is not job:
                job.deleteLater()
                return
            del self._requests[key]
            self._running.discard(job)
            meta = self._metadata.pop(job, None)
            if cacheable and frame.get("kind") == "result" and key[0] == self._generation:
                data = meta or frame
                if data.get("heights") and not data.get("is_live"):
                    safe = {k: data[k] for k in ("title", "author", "published", "duration_ms",
                            "platform", "subtitle_tracks", "collection_title", "output_index",
                            "bili_public", "bili_session_expired", "douyin_share", "permission",
                            "audio_available") if k in data}
                    self._cache[key] = dict(
                        safe,
                        qualities=_qualities_from_frame(data),
                        audio_streams=_audio_streams_from_frame(data),
                        locked_qualities=_locked_qualities_from_frame(data),
                    )
                    if len(self._cache) > 128:
                        self._cache.popitem(last=False)
            for ek, current in listeners():
                self._finish_job(ek, current, job, op, url, frame, scoped=bool(channel_source))
            self._pump()

        if hasattr(job, "metadata_ready"):
            job.metadata_ready.connect(_on_meta)
        job.completed.connect(_on_done)
        self._waiting[job] = (op, url, {"channel_source": channel_source} if channel_source else {})
        self.busyChanged.emit(True)
        self._pump()
        return op

    def _canonical(self, entry, url):
        if self.accept_target and not self.accept_target(entry, url):
            return False
        self.canonicalVideoReady.emit(entry, url)
        return True

    def _expire_cover(self, cover_key: str, job: Any) -> None:
        for entry, waiting in self._pending_covers.get(cover_key, {}).values():
            if waiting is job and self._active_jobs.get(entry) is job:
                self.cancel_entry(entry)
                return

    def _handle_metadata(self, entry_key: str, token: int, job: Any, frame: dict[str, Any]) -> None:
        if not isinstance(frame, dict):
            return
        cover_key = "" if entry_key.startswith("check:") else str(frame.get("cover_key") or "")
        if cover_key and cover_key in self._images:
            self._images.move_to_end(cover_key)
            self.coverReady.emit(entry_key, cover_key, self._images[cover_key])
        elif cover_key:
            if cover_key not in self._pending_covers and len(self._pending_covers) >= self._max_pending_covers:
                oldest = next(iter(self._pending_covers.values()))
                for old_entry, _ in list(oldest.values()):
                    self.cancel_entry(old_entry)
            self._pending_covers.setdefault(cover_key, {})[token] = (entry_key, job)
            timer = QTimer(job)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda ck=cover_key, j=job: self._expire_cover(ck, j))
            timer.start(8000)

        payload = dict(frame)
        payload["qualities"] = _qualities_from_frame(frame)
        payload["audio_streams"] = _audio_streams_from_frame(frame)
        payload["locked_qualities"] = _locked_qualities_from_frame(frame)
        self.metadataReady.emit(entry_key, payload)

    def _finish_job(self, entry_key: str, token: int, job: Any, op: str, url: str, frame: dict[str, Any],
                    *, scoped: bool = False) -> None:
        if self._active_jobs.get(entry_key) is not job or self._job_tokens.get(entry_key) != token:
            # A cancelled or superseded job finished late: drop it without
            # emitting any signal so it cannot overwrite the newer result.
            if hasattr(job, "deleteLater"):
                job.deleteLater()
            return
        del self._active_jobs[entry_key]
        self._job_tokens.pop(entry_key, None)
        self.busyChanged.emit(bool(self._active_jobs))

        # Check if this job was awaiting RGBA cover pixels
        cover_key = next((k for k, v in self._pending_covers.items() if token in v), None)
        if cover_key is not None:
            group = self._pending_covers[cover_key]
            ek, _ = group.pop(token)
            if not group:
                del self._pending_covers[cover_key]
            img = decode_pixels(frame) if isinstance(frame, dict) else QImage()
            if not img.isNull():
                self._images[cover_key] = img
                while len(self._images) > self._max_covers:
                    self._images.popitem(last=False)
                self.coverReady.emit(ek, cover_key, img)
                for other_token, (other, _) in list(group.items()):
                    if self._job_tokens.get(other) == other_token:
                        self.coverReady.emit(other, cover_key, img)
                        self.cancel_entry(other, cover_ready=True)
            else:
                self.coverFailed.emit(ek, cover_key)
                if isinstance(frame, dict) and frame.get("kind") == "error":
                    self.inspectFailed.emit(
                        ek, str(frame.get("text") or "解析失败，请稍后重试。"), frame.get("diagnostic", "unknown")
                    )
            if hasattr(job, "deleteLater"):
                job.deleteLater()
            return

        if hasattr(job, "deleteLater"):
            job.deleteLater()

        if not isinstance(frame, dict):
            return

        kind = frame.get("kind")
        if kind == "error":
            if op == "inspect" and not scoped and web_media.social_site(url) and not web_media.channels_page(url):
                self.start_inspect(entry_key, url, force_web=True)
                return
            if op == "inspect_parts" and frame.get("try_single"):
                self.start_inspect(entry_key, url, force_single=True)
                return
            self.inspectFailed.emit(entry_key, str(frame.get("text") or "解析失败，请稍后重试。"),
                                    frame.get("diagnostic", "redirect" if op == "expand_share" else "unknown"))
            return
        if kind == "cancelled":
            return

        if op == "expand_share":
            expanded = frame.get("expanded_url")
            if expanded == "" and not domestic_share.identity(url).get("part"):
                self.start_inspect(entry_key, url, force_single=True)
                return
            canonical = domestic_share.checked_bili_target(url, expanded)
            if not canonical or domestic_share.platform(canonical):
                self.inspectFailed.emit(entry_key, domestic_share.ERROR, "redirect")
                return
            if not self._canonical(entry_key, canonical):
                return
            self.start_inspect(entry_key, canonical)
            return

        if op == "inspect_douyin_series":
            entries = douyin_series.clean_rows(frame.get("entries"))
            if not entries:
                self.inspectFailed.emit(entry_key, "抖音没有返回可用的公开分集，请粘贴单集链接。", "empty")
                return
            self.listReady.emit(entry_key, "collection", {"entries": entries, "title": frame.get("title") or "抖音合集"})
            return

        if op == "inspect_web_media":
            self.listReady.emit(entry_key, "web", frame)
            return

        if op in _GALLERY_INSPECT_OPS:
            if op == "inspect_douyin_gallery" and frame.get("media_type") == "series":
                series = douyin_series.reference(frame.get("inspect_url"))
                if not series:
                    self.inspectFailed.emit(entry_key, domestic_short_links.RESOLVE_FAILED, "redirect")
                    return
                if not self._canonical(entry_key, series[2]):
                    return
                self.start_inspect(entry_key, series[2])
                return
            if frame.get("media_type") == "video":
                target = url
                short = domestic_short_links.short_ref(url)
                if short:
                    try:
                        resolved = domestic_short_links.resolve_url(
                            short.platform, frame.get("inspect_url") or ""
                        )
                        if resolved.media_type == "series":
                            raise web_media.WebMediaError(domestic_short_links.RESOLVE_FAILED)
                        target = resolved.canonical_url
                    except web_media.WebMediaError:
                        self.inspectFailed.emit(entry_key, domestic_short_links.RESOLVE_FAILED, "redirect")
                        return
                if op == "inspect_xiaohongshu_gallery":
                    ref = xiaohongshu_gallery.gallery_ref(target)
                    if not ref:
                        self.inspectFailed.emit(entry_key, domestic_short_links.RESOLVE_FAILED, "redirect")
                        return
                    target = ref.canonical_url
                    source = site_media.clean(target, frame.get("site_source"))
                    if source:
                        if not self._canonical(entry_key, target):
                            return
                        self.noteVideoReady.emit(entry_key, target, source)
                        return
                if short or target != url:
                    if not self._canonical(entry_key, target):
                        return
                self.start_inspect(entry_key, target, force_single=True)
                return
            if isinstance(frame.get("entries"), list):
                payload = dict(frame)
                payload["gallery_site"] = _GALLERY_INSPECT_OPS[op]
                short = domestic_short_links.short_ref(url)
                if short:
                    try:
                        target = domestic_short_links.resolve_url(short.platform, frame.get("canonical_url") or "")
                    except web_media.WebMediaError:
                        self.inspectFailed.emit(entry_key, domestic_short_links.RESOLVE_FAILED, "redirect")
                        return
                    if target.media_type != "gallery":
                        self.inspectFailed.emit(entry_key, domestic_short_links.RESOLVE_FAILED, "redirect")
                        return
                    if not self._canonical(entry_key, target.canonical_url):
                        return
                    payload["canonical_url"] = target.canonical_url
                payload["source_url"] = url
                self.listReady.emit(entry_key, "gallery", payload)
                return

        if op == "inspect_parts" and isinstance(frame.get("parts"), list):
            parts = frame["parts"]
            ref = bilibili.video_ref(url)
            if ref and ref.page and not any(isinstance(p, dict) and p.get("page") == ref.page for p in parts):
                self.inspectFailed.emit(entry_key, "找不到指定的分 P，请核对链接。", "invalid_part")
                return
            # A single BV can be one episode of a much larger UGC season.
            # The list job has no cover or formats. Refresh the current BV separately.
            if len(parts) > 1 or frame.get("season"):
                self.listReady.emit(entry_key, "parts", frame)
            self.start_inspect(entry_key, url, force_single=True)
            return

        if op in {"inspect_collection", "inspect_space", "inspect_favorites", "inspect_youtube_playlist"} and isinstance(frame.get("entries"), list):
            self.listReady.emit(entry_key, "collection", frame)
            return

        if kind == "result" and frame.get("title"):
            payload = dict(frame)
            payload["qualities"] = _qualities_from_frame(frame)
            payload["audio_streams"] = _audio_streams_from_frame(frame)
            payload["locked_qualities"] = _locked_qualities_from_frame(frame)
            self.metadataReady.emit(entry_key, payload)

    def cancel_entry(self, entry_key: str, *, cover_ready=False) -> None:
        job = self._active_jobs.pop(entry_key, None)
        token = self._job_tokens.pop(entry_key, None)
        if job is not None:
            for ck, group in list(self._pending_covers.items()):
                if group.pop(token, None) is not None:
                    if not group:
                        del self._pending_covers[ck]
                    if not cover_ready:
                        self.coverFailed.emit(entry_key, ck)
            if job not in self._active_jobs.values():
                self._retire(job)
                self._pump()
            self.busyChanged.emit(bool(self._active_jobs))

    def cancel_all(self) -> None:
        self.invalidate()
        jobs = set(self._active_jobs.values())
        self._active_jobs.clear()
        self._job_tokens.clear()
        pending = list(self._pending_covers.items())
        self._pending_covers.clear()
        for key, group in pending:
            for ek, _ in group.values():
                self.coverFailed.emit(ek, key)
        for job in jobs:
            self._retire(job)
        self.busyChanged.emit(False)

    def invalidate(self):
        self._generation += 1
        self._cache.clear()

    def clear_cache(self) -> None:
        self.cancel_all()
        self._images.clear()
