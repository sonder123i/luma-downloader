"""Rank only eligible streams, with identical policy for preview and transfer."""
import math
import re
from .video_output import CODECS

POLICIES = {"quality": "画质优先", "compact": "体积优先", "compatible": "兼容优先"}


def number(value):
    return value if type(value) in (float,int) and 0 < value < 1e16 and math.isfinite(value) else 0


def codec(row):
    value = str(row.get("vcodec", ""))
    if value.lower().startswith(("dvhe", "dvh1")):
        return "hevc"
    return next((key for key, (_, pattern) in CODECS.items() if re.match(pattern, value, re.I)), "")


def dynamic(row):
    value = str(row.get("dynamic_range") or "").upper().replace(" ", "")
    note = str(row.get("format_note") or "").upper()
    side = row.get("side_data_list") or []
    if (value in ("DV","DOVI","DOLBYVISION") or "DOLBY VISION" in note
            or str(row.get("vcodec","")).lower().startswith(("dvhe","dvh1","dvav","dva1"))
            or any("DOVI" in str(s.get("side_data_type","")).upper() for s in side if isinstance(s,dict))):
        return "杜比视界"
    if value in ("HDR10+","HDR10","HLG","HDR","HDR12"):
        return value
    if row.get("color_transfer") == "smpte2084":
        return "HDR (PQ)"
    if row.get("color_transfer") == "arib-std-b67":
        return "HLG"
    if value == "SDR" or row.get("color_transfer") in ("bt709","smpte170m","iec61966-2-1"):
        return "SDR"
    return "动态范围未知"


def bitrate(row, duration):
    size = number(row.get("filesize")) or number(row.get("filesize_approx"))
    return size * 8 / duration / 1000 if size and duration else number(row.get("tbr")) or number(row.get("vbr"))


def ordered(formats, policy, height=None, limit=None, key=None, duration=None):
    if policy not in POLICIES:
        raise ValueError("输出策略无效")
    videos, sounds = [], []
    for f in formats:
        if f.get("has_drm"):
            continue
        if f.get("vcodec") == "none":
            if f.get("acodec") not in (None,"none"):
                sounds.append(f)
            continue
        h = number(f.get("height"))
        if (height and h != height) or (limit and not 0 < h <= limit) or (key and codec(f)!=key):
            continue
        if h or f.get("vcodec") or f.get("ext") in ("mp4","webm","mkv","mov","flv"):
            videos.append(f)
    duration = number(duration)
    if policy == "compatible":
        sounds.sort(key=lambda f: str(f.get("acodec")).startswith(("mp4a","aac")))
    # Avoid a silent selection when only progressive audio is available.
    if not sounds and any(f.get("acodec") not in (None,"none") for f in videos):
        videos = [f for f in videos if f.get("acodec") != "none"]
    def rank(f):
        h = number(f.get("height"))
        rate = bitrate(f,duration)
        fps = number(f.get("fps"))
        if policy == "compact":
            if f.get("acodec") == "none" and sounds and rate:
                rate += bitrate(sounds[-1],duration) or number(sounds[-1].get("abr"))
            return (h>=720, bool(rate), -rate, h if rate or h<720 else -h)
        if policy == "compatible":
            audio = f.get("acodec")
            if audio=="none" and sounds:
                audio=sounds[-1].get("acodec")
            return (codec(f)=="h264", str(audio).startswith(("mp4a","aac")),
                    dynamic(f) in ("SDR","动态范围未知"), f.get("ext")=="mp4", h, fps)
        return (h, fps, rate)
    return sorted(videos,key=rank),sounds


def make_selector(engine, request):
    choose = engine.build_format_selector("bv*+ba/bv*")
    def select(ctx):
        videos,sounds=ordered(ctx["formats"],request["policy"],request.get("height"),
                              request.get("height_limit"),request.get("video_codec"),getattr(engine,"source_seconds",None))
        if not videos:
            return
        yield from choose(dict(ctx,formats=videos+sounds))
    return select


def previews(formats,duration):
    heights = sorted({int(number(f.get("height"))) for f in formats if number(f.get("height"))},reverse=True)[:32]
    result={}
    # Only public display fields cross the worker boundary.
    for h in [None,*heights]:
        rows=[f for f in formats if h is None or f.get("height")==h or f.get("vcodec")=="none"]
        by_key={}
        for policy in POLICIES:
            videos,sounds=ordered(rows,policy,duration=duration)
            for f in videos:
                c=codec(f)
                audio=f.get("acodec")
                if audio=="none" and sounds:
                    audio=sounds[-1].get("acodec")
                a=str(audio or "").lower().split(".")[0]
                a="aac" if a=="mp4a" else a
                label=[f"{int(number(f.get('height')))}p" if f.get("height") else "分辨率未知",
                       CODECS.get(c,("编码未知",))[0],dynamic(f)]
                if rate:=bitrate(f,number(duration)):
                    label.append(f"{round(rate)} kb/s")
                if a in ("aac","opus","vorbis","mp3","ac3","eac3","flac","alac"):
                    label.append(a.upper())
                text=" · ".join(label)
                by_key[policy]=text
                if c:
                    by_key[policy+"-"+c]=text
        result[str(h or "auto")]=by_key
    return result
