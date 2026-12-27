"""Public video formats or bounded public playlist metadata. Never download media."""
import re
from itertools import islice
import json
import sys
from urllib.parse import urlsplit

def select(info):
    if not isinstance(info, dict) or info.get("_type", "video") != "video" or info.get("is_live") or info.get("has_drm"):
        return []
    if info.get("extractor_key") not in {"Youtube", "Vimeo", "Dailymotion"}:
        return []
    results = {}
    audio = None
    videos = []
    for f in reversed(info.get("formats") or []):
        if f.get("has_drm") or f.get("ext") not in ("mp4","m4a") or f.get("fragments"):
            continue
        url = f.get("url") or ""
        if len(url)>8192 or not url.startswith("https://") or f.get("protocol") != "https":
            continue
        u = urlsplit(url)
        if not u.hostname or u.username is not None or u.fragment or u.port not in (None,443):
            continue
        # yt-dlp orders worst to best. Mirror Windows bv*+ba/bv* within JoinTracks capabilities.
        vc, ac = f.get("vcodec") or "", f.get("acodec") or ""
        if vc == "none" and ac.startswith(("mp4a.40.","aac")) and not f.get("audio_description"):
            if audio is None:
                audio = url
        elif vc and vc != "none" and f.get("ext") == "mp4" and ac:
            videos.append((int(f.get("height") or 0),url,vc,ac))
    for height,url,vc,ac in videos:
        row = {"url":url,"height":height}
        if ac == "none":
            if not audio or audio == url or not vc.startswith(("avc1","h264","hvc1","hev1","hevc")):
                continue
            row["audio"] = audio
        results.setdefault(height,row)
        if len(results)>=8:
            break
    return list(results.values())

def playlist_rows(info):
    if not isinstance(info, dict) or info.get("_type") != "playlist":
        return []
    rows = {}
    for row in islice(info.get("entries") or (), 20):
        if not isinstance(row, dict) or row.get("ie_key") != "Youtube":
            continue
        key = row.get("id")
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", key):
            continue
        if row.get("availability") not in (None, "public", "unlisted") or row.get("live_status") in ("is_live", "is_upcoming"):
            continue
        title = " ".join(str(row.get("title") or key).split())[:120]
        rows.setdefault(key, {"id": key, "title": title})
    return list(rows.values())


def main():
    import yt_dlp
    url = sys.stdin.readline(8193).strip()
    if re.fullmatch(r"https://www\.youtube\.com/playlist\?list=PL[A-Za-z0-9_-]{10,62}", url):
        opts = dict(quiet=True, no_warnings=True, cachedir=False, skip_download=True,
                    socket_timeout=10, retries=1, extractor_retries=1, extract_flat=True,
                    playlistend=20, allowed_extractors=["^youtube:tab$"], remote_components=set())
        with yt_dlp.YoutubeDL(opts) as engine:
            info = engine.extract_info(url, download=False)
            print(json.dumps(playlist_rows(info), separators=(",", ":")))
        return
    # Mirror link_downloader/worker.py metadata mode without desktop credentials or FFmpeg.
    opts = dict(quiet=True, no_warnings=True, noprogress=True, cachedir=False, noplaylist=True,
                socket_timeout=12, retries=1, extractor_retries=1, skip_download=True,
                ignore_no_formats_error=True, format="bv*[ext=mp4][protocol=https]+ba[ext=m4a][protocol=https]/bv*[ext=mp4][protocol=https]",
                js_runtimes={"quickjs":{"path":sys.argv[1]}}, remote_components=set(),
                allowed_extractors=["^youtube$","^vimeo$","^dailymotion$"])
    with yt_dlp.YoutubeDL(opts) as engine:
        info = engine.extract_info(url, download=False)
        print(json.dumps(select(info),separators=(",",":")))

if __name__=="__main__":
    main()
