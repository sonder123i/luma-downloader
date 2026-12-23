"""Resume static native DASH and simple HLS VOD with an identical manifest."""
import hashlib
import json
import os
import re
from pathlib import Path


def _paths(folder, task_id, lane, *, prefix=".link-dash"):
    if not isinstance(task_id, str) or not re.fullmatch("[a-f0-9]{32}", task_id):
        raise ValueError("invalid download id")
    base = Path(folder) / f"{prefix}-{task_id}-{lane}"
    return tuple(base.with_suffix(ext) for ext in (".part", ".json", ".tmp"))


def clear(folder, task_id):
    from .media_resume import unlink_checkpoints
    unlink_checkpoints(path for lane in ("audio", "video")
                       for path in _paths(folder, task_id, lane))


def available(folder, task_id):
    try:
        return any(_paths(folder, task_id, lane)[1].is_file() for lane in ("audio", "video"))
    except (ValueError, OSError):
        return False


def hls_candidate(info):
    return (info.get("protocol") == "m3u8_native" and info.get("id") and info.get("format_id")
            and not any(info.get(k) for k in ("is_live", "is_from_start", "has_drm",
                                              "requested_formats", "hls_aes"))
            and info.get("format_index") is None and info.get("ext") != "vtt")


def hls_count(info):
    """Only playlists where one URI maps to exactly one yt-dlp fragment."""
    data = info.get("hls_media_playlist_data")
    if not hls_candidate(info) or not isinstance(data, str):
        return 0
    lines = [s.strip() for s in data.splitlines() if s.strip()]
    if not lines or lines[0] != "#EXTM3U" or lines[-1] != "#EXT-X-ENDLIST":
        return 0
    count = 0
    waiting = False
    for line in lines[1:-1]:
        if line.startswith("#EXTINF:"):
            if waiting:
                return 0
            waiting = True
        elif line.startswith("#"):
            if not (line.startswith(("#EXT-X-VERSION:", "#EXT-X-TARGETDURATION:",
                                     "#EXT-X-MEDIA-SEQUENCE:", "#EXT-X-PROGRAM-DATE-TIME:"))
                    or line in ("#EXT-X-PLAYLIST-TYPE:VOD", "#EXT-X-INDEPENDENT-SEGMENTS")):
                return 0
        elif waiting:
            count += 1
            waiting = False
        else:
            return 0
    return count if not waiting and count >= 2 else 0


def manifest(info):
    if hls_count(info):
        keys = ("protocol", "id", "format_id", "extractor_key", "url", "hls_media_playlist_data",
                "extra_param_to_segment_url", "ext", "acodec", "vcodec")
        data = json.dumps([info.get(k) for k in keys], ensure_ascii=True)
        return hashlib.sha256(data.encode()).hexdigest()
    fragments = info.get("fragments")
    if (info.get("protocol") != "http_dash_segments" or info.get("is_live")
            or info.get("is_from_start") or info.get("has_drm") or info.get("requested_formats")
            or not info.get("id") or not info.get("format_id")
            or not isinstance(fragments, list) or len(fragments) < 2):
        return None
    keys = ("id", "format_id", "extractor_key", "url", "fragment_base_url", "fragments",
            "extra_param_to_segment_url", "ext", "acodec", "vcodec", "duration")
    try:
        data = json.dumps([info.get(k) for k in keys], sort_keys=True, allow_nan=False)
    except (TypeError, ValueError):
        return None
    return hashlib.sha256(data.encode()).hexdigest()


class DashState:
    """Keep an NTFS link to the native .part, with a verified committed prefix."""
    def __init__(self, task_id, name, info, signature):
        lane = "audio" if info.get("vcodec") == "none" else "video"
        self.name = str(name)
        self.part = Path(self.name + ".part")
        self.index = Path(self.name + ".ytdl")
        self.cache, self.meta, self.temp = _paths(self.part.parent.parent, task_id, lane)
        self.signature = signature
        self.count = hls_count(info) or len(info["fragments"])
        self.digest = hashlib.sha256()
        self.size = self.done = 0
        self.disabled = False
        self.seen = -1

    def restore(self):
        if self.part.exists() or self.index.exists():
            self.disabled = True
            return
        try:
            if (self.meta.is_symlink() or self.cache.is_symlink()
                    or self.meta.stat().st_size > 1024 or self.cache.stat().st_nlink != 1):
                return
            record = json.loads(self.meta.read_bytes())
            n, size = record["index"], record["size"]
            if (record["signature"] != self.signature or type(n) is not int
                    or type(size) is not int or not 0 < n < self.count
                    or not 0 < size <= self.cache.stat().st_size):
                return
            digest = hashlib.sha256()
            with self.cache.open("rb") as f:
                remaining = size
                while remaining:
                    chunk = f.read(min(1024 * 1024, remaining))
                    if not chunk:
                        return
                    digest.update(chunk)
                    remaining -= len(chunk)
            if digest.hexdigest() != record["sha256"]:
                return
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            return
        # Recreate only yt-dlp's fragment counter. Never reuse a partial fragment.
        with self.cache.open("r+b") as f:
            f.truncate(size)
        os.link(self.cache, self.part)
        self.index.write_text(json.dumps({"downloader": {"current_fragment": {"index": n}}}),
                              encoding="utf-8")
        self.digest, self.size, self.done = digest, size, n

    def observe(self, event):
        # A progress event may precede the actual append. Trust only the index
        # yt-dlp has already committed to disk, never the progress percentage.
        i = event.get("fragment_index")
        if (self.disabled or event.get("status") != "downloading" or i == self.seen
                or event.get("filename") != self.name or not i):
            return
        self.seen = i
        try:
            n = json.loads(self.index.read_bytes())["downloader"]["current_fragment"]["index"]
            if type(n) is not int or not self.done < n < self.count:
                return
            if not self.done:
                self.meta.unlink(missing_ok=True)
                self.cache.unlink(missing_ok=True)
                os.link(self.part, self.cache)
            with self.part.open("rb") as f:
                f.seek(self.size)
                for block in iter(lambda: f.read(1024 * 1024), b""):
                    self.digest.update(block)
                size = f.tell()
            if size <= self.size:
                self.disabled = True
                return
            record = dict(index=n, size=size, signature=self.signature, sha256=self.digest.hexdigest())
            self.temp.unlink(missing_ok=True)
            with self.temp.open("x", encoding="utf-8") as f:
                json.dump(record, f)
            self.temp.replace(self.meta)
            self.size, self.done = size, n
        except (OSError, ValueError, KeyError, TypeError):
            # Unsupported hard links or native state formats must not break a download.
            self.disabled = True
