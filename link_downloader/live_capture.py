"""Finite recordings of public, muxed HTTPS live streams. Signed URLs stay out of tasks."""
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
from urllib.parse import urlsplit

from .web_media import safe_stem

SITES = {"live.bilibili.com": ("bilivideo.com","bilivideo.cn","biliapi.net"),
         "youtube.com": ("googlevideo.com","youtube.com"),
         "youtu.be": ("googlevideo.com","youtube.com"),
         "twitch.tv": ("ttvnw.net","twitchcdn.net","twitch.tv")}


class LiveError(Exception):
    pass


def host(url):
    if not isinstance(url, str) or any(c.isspace() or ord(c) < 32 for c in url):
        return ""
    try:
        p=urlsplit(url)
        if p.scheme=="https" and p.port in (None,443) and p.username is None and not p.netloc.endswith(":"):
            return p.hostname or ""
    except ValueError:
        pass
    return ""


def site(url):
    name = host(url)
    return next((s for s in SITES if name in (s, "www."+s, "m."+s)), None)


def valid(seconds):
    return type(seconds) is int and 60 <= seconds <= 6*3600 and seconds % 60 == 0


def choices(url, info):
    domains = SITES.get(site(url), ())
    if not domains or info.get("is_live") is not True:
        return []
    rows = []
    for fmt in info.get("formats") or [info]:
        if not isinstance(fmt, dict) or fmt.get("has_drm") or fmt.get("fragments"):
            continue
        if fmt.get("vcodec") == "none" or fmt.get("acodec") == "none":
            continue
        name = host(fmt.get("url"))
        if not any(name == d or name.endswith("."+d) for d in domains):
            continue
        height = fmt.get("height")
        if type(height) is not int or not 0 < height <= 16384:
            continue
        rows.append((height, fmt["url"]))
    return sorted(rows, key=lambda pair:pair[0], reverse=True)


def _tool(folder, name):
    return str(Path(folder) / (name + (".exe" if os.name == "nt" else "")))


def _run(command, timeout):
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, check=True, timeout=timeout,
                              creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).stdout
    except (OSError, subprocess.SubprocessError):
        raise LiveError("直播录制或校验失败，请检查直播状态、空间及 FFmpeg。") from None


def validate(path, seconds, folder):
    probe = _run([_tool(folder,"ffprobe"),"-v","error","-show_entries",
                  "stream=codec_type,duration:format=duration","-of","json",str(path)], 45)
    try:
        data=json.loads(probe)
        times={s["codec_type"]:float(s.get("duration",0)) for s in data["streams"]
               if s.get("codec_type") in ("video","audio")}
        if set(times) != {"video","audio"}:
            raise LiveError("录制文件缺少画面或声音，未发布。")
        for duration in (*times.values(),float(data["format"]["duration"])):
            if not math.isfinite(duration) or duration<=0 or abs(duration-seconds)>min(4,seconds*.08):
                raise LiveError("直播提前结束或音视频时长异常，未发布。")
    except (TypeError,ValueError,KeyError,AttributeError):
        raise LiveError("无法验证录制文件。") from None


class Partial(LiveError):
    """A playable but incomplete recording was saved in the staging directory."""


def _recover(source, stage, name, seconds, folder):
    # Rebuild a normal MP4 from the complete fragments that survived the failure.
    recovered = source.with_name("repaired.mp4")
    _run([_tool(folder,"ffmpeg"), "-nostdin", "-v", "error", "-i", str(source),
          "-map", "0:v:0", "-map", "0:a:0", "-c", "copy", "-movflags", "+faststart",
          str(recovered)], 120)
    raw = _run([_tool(folder,"ffprobe"), "-v", "error", "-show_entries", "format=duration",
                "-of", "json", str(recovered)], 45)
    try:
        duration = float(json.loads(raw)["format"]["duration"])
    except (KeyError, ValueError, TypeError):
        return
    if not 2 <= duration <= seconds + 4:
        return
    validate(recovered, duration, folder)
    partial = f"未完整 {int(duration)}秒 {name}"
    target = Path(stage) / partial
    if not target.exists():
        recovered.replace(target)
        raise Partial(partial)


def _capture(inputs, stage, name, seconds, folder, *, recover=False):
    with tempfile.TemporaryDirectory(dir=stage) as temp:
        out=Path(temp)/"recording.mp4"
        flags = "+frag_keyframe+empty_moov+default_base_moof" if recover else "+faststart"
        try:
            _run([_tool(folder,"ffmpeg"),"-nostdin","-v","error",*inputs,
                  "-t",str(seconds),"-map","0:v:0","-map","0:a:0","-c:v","copy",
                  "-c:a","aac","-movflags",flags,str(out)],seconds+120)
            validate(out,seconds,folder)
        except LiveError:
            if recover and out.is_file() and out.stat().st_size:
                try:
                    _recover(out,stage,name,seconds,folder)
                except Partial:
                    raise
                except (LiveError, OSError):
                    pass
            raise
        target=Path(stage)/name
        if target.exists():
            raise LiveError("录制文件名冲突。")
        out.replace(target)
    return name


RECONNECT = ["-reconnect", "1", "-reconnect_streamed", "1",
             "-reconnect_on_network_error", "1", "-reconnect_on_http_error", "5xx",
             "-reconnect_delay_max", "4"]


def record(request, info, folder):
    seconds = request.get("live_seconds")
    if not valid(seconds):
        raise LiveError("录制时长须为 1 至 360 分钟。")
    height=request.get("height")
    streams=choices(request["url"],info)
    stream=next((u for h,u in streams if height is None or h==height),None)
    if not stream:
        raise LiveError("直播已结束或该清晰度不再可用，请重新解析。")
    title=safe_stem(info.get("title") or "直播","直播")[:90].rstrip(" .")
    return _capture(["-protocol_whitelist","https,tls,tcp,crypto","-rw_timeout","20000000",
                     *RECONNECT, "-i",stream],request["stage"],f"{title} 直播 {seconds//60}分钟.mp4",seconds,folder,recover=True)
