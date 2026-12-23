"""Offline worker shim for the parity127 acceptance suite.

Runs the REAL ``link_downloader.worker`` code (frame protocol, stage files,
ffmpeg/ffprobe checks, subtitle/danmaku/cover/native-audio modules) and
replaces only the network/extractor seam:
  - ``SingleVideoDL.extract_info`` returns/copies a local sample per BV
  - ``web_media.resolve_public_host`` points fixture hosts at 127.0.0.1
  - the Bilibili view API is the loopback server from PARITY127_FIXTURE_CFG
No product file is modified and no external network or user data is used.

Started by DownloadJob subclasses with ``-B fixture_worker.py``; the JSON
request arrives on stdin exactly like the real worker.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

_DEFAULT_ROOT = Path(__file__).resolve().parents[2]
ROOT = os.environ.get("PARITY127_PRODUCT_ROOT", str(_DEFAULT_ROOT))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

CFG = json.loads(Path(os.environ["PARITY127_FIXTURE_CFG"]).read_text(encoding="utf-8"))
LOG = Path(CFG["log_file"])
SAMPLES = Path(CFG["samples_dir"])
BV_RE = re.compile(r"BV[0-9A-Za-z]+")

os.environ["LINK_DOWNLOADER_BILIBILI_API"] = CFG["view_endpoint"]
os.environ["SSL_CERT_FILE"] = CFG["cert_file"]

from link_downloader import web_media, worker  # noqa: E402

# A frozen product snapshot has no bundled tools; the ffmpeg/ffprobe/deno
# binaries always come from the real workspace .tools/bin.
_REAL_BIN = _DEFAULT_ROOT / ".tools" / "bin"
if not (Path(ROOT) / ".tools" / "bin" / "ffmpeg.exe").is_file() and (_REAL_BIN / "ffmpeg.exe").is_file():
    worker.ENGINE_DIR = _REAL_BIN

_ORIGINAL_RESOLVE = web_media.resolve_public_host


def _sha256_file(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _record_once(kind: str, **fields) -> None:
    """Append a provenance line to the per-case worker log if not already there."""
    try:
        if LOG.is_file() and any(f'"{kind}"' in line for line in LOG.read_text(encoding="utf-8").splitlines()):
            return
    except OSError:
        pass
    _record(kind, **fields)


def _provenance_record() -> None:
    worker_file = Path(worker.__file__).resolve()
    _record_once(
        "worker_import",
        product_root_env=os.environ.get("PARITY127_PRODUCT_ROOT"),
        worker_file=str(worker_file),
        worker_sha256=_sha256_file(worker_file),
        fixture_worker_file=str(Path(__file__).resolve()),
        cwd=os.getcwd(),
        sys_path_head=sys.path[:3],
    )


_HOST_PORTS = {str(k).lower(): int(v) for k, v in (CFG.get("host_ports") or {}).items()}


def _resolve(host, port):
    key = str(host).lower()
    if key in _HOST_PORTS:
        return [(socket.AF_INET, ("127.0.0.1", _HOST_PORTS[key]))]
    return _ORIGINAL_RESOLVE(host, port)


web_media.resolve_public_host = _resolve


def _record(kind, **fields):
    with LOG.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"kind": kind, **fields}, ensure_ascii=False) + "\n")


_provenance_record()


def _episode_for(url):
    match = BV_RE.search(str(url))
    bv = match.group(0) if match else ""
    page = (parse_qs(urlsplit(str(url)).query).get("p") or [""])[0]
    key = f"{bv}#p{page}" if page else bv
    episodes = CFG["episodes"]
    if key in episodes:
        return bv, episodes[key]
    if bv in episodes:
        return bv, episodes[bv]
    raise RuntimeError(f"no local fixture for {url}")


def _describe(value):
    if callable(value):
        return f"<callable:{getattr(value, '__name__', type(value).__name__)}>"
    return str(value)


TIER_NAMES = {1080: "1080P 高清", 720: "720P 准高清", 480: "480P 标清", 360: "360P 流畅"}


def _video_formats(ep):
    # H.264 video tier(s) plus the stand-alone audio stream.  The site tier
    # name is published through yt-dlp's ``format`` field so the real
    # quality_details.build() can whitelist it.  ``heights`` lists extra tiers
    # for inspect-only samples (no media is ever downloaded for them).
    heights = ep.get("heights") or [ep["video_height"]]
    rows = []
    for i, h in enumerate(heights):
        first = h == ep["video_height"]
        rows.append({
            "format_id": ep["video_format_id"] if first else str(30000 + h),
            "height": h,
            "width": round(h * 16 / 9),
            "fps": 25, "vcodec": "avc1.640028",
            "acodec": "none", "ext": "mp4", "protocol": "https",
            "format": TIER_NAMES.get(h, ep["tier"]),
            "format_note": TIER_NAMES.get(h, ep["tier"]),
            "filesize": ep["video_size"], "tbr": 300,
        })
    rows.append({
        "format_id": ep["audio_id"], "vcodec": "none", "acodec": "mp4a.40.2",
        "ext": "m4a", "protocol": "https", "abr": ep["audio_kbps"],
        "filesize": ep["audio_size"],
    })
    return rows


class FixtureEngine:
    """yt-dlp-like context manager returning distinguishable local samples."""

    def __init__(self, params=None, *args, **kwargs):
        self.params = dict(params or {})
        self.cookiejar = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download=True, **kwargs):
        bv, ep = _episode_for(url)
        fmt = self.params.get("format")
        fmt_text = _describe(fmt)
        posts = self.params.get("postprocessors") or []
        post_names = [str(p.get("key") if isinstance(p, dict) else p) for p in posts]
        _record("extract", url=str(url), bv=bv, download=bool(download),
                format=fmt_text, postprocessors=post_names,
                outtmpl=str(self.params.get("outtmpl") or ""))
        h = int(ep["video_height"])
        w = int(ep["video_width"])
        if not download:
            subtitles = {}
            for row in ep.get("subtitle_tracks") or []:
                subtitles.setdefault(row["language"], []).append(
                    {"ext": "srt", "data": row["text"]})
            return {
                "id": bv, "title": ep["title"], "duration": float(ep["inspect_duration"]),
                "height": h, "width": w, "vcodec": "h264", "acodec": "aac",
                "thumbnail": f"https://i0.hdslb.com/bfs/archive/{ep['cover']}",
                "subtitles": subtitles,
                "formats": _video_formats(ep),
            }
        stage = Path(self.params["paths"]["home"])
        hooks = self.params.get("post_hooks") or []
        if "FFmpegExtractAudio" in post_names:
            source = SAMPLES / ep["audio_mp3"]
            target = stage / f"{ep['title']} [{bv}].mp3"
            _record("sample", bv=bv, operation="mp3", sample=source.name)
            meta = {"id": bv, "title": ep["title"], "duration": float(ep["file_duration"]),
                    "vcodec": "none", "acodec": "mp3"}
        elif "ba[format_id=" in fmt_text or fmt_text == "bestaudio/best":
            source = SAMPLES / ep["audio_m4a"]
            target = stage / f"{ep['title']} [{bv}].m4a"
            _record("sample", bv=bv, operation="original_audio", sample=source.name,
                    selector=fmt_text)
            meta = {"id": bv, "title": ep["title"], "duration": float(ep["file_duration"]),
                    "vcodec": "none", "acodec": "aac"}
        else:
            source = SAMPLES / ep["video_sample"]
            target = stage / f"{ep['title']} [{bv}].mp4"
            _record("sample", bv=bv, operation="video", sample=source.name,
                    selector=fmt_text, video_height=h, width=w)
            meta = {"id": bv, "title": ep["title"], "duration": float(ep["file_duration"]),
                    "height": h, "width": w, "vcodec": "h264", "acodec": "aac"}
        shutil.copyfile(source, target)
        for hook in hooks:
            hook(str(target))
        return meta


worker.SingleVideoDL = FixtureEngine

if __name__ == "__main__":
    worker.main()
