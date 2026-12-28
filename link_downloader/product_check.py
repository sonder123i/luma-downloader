"""Local-only media checks and non-destructive soft subtitle muxing."""
import json
import math
import os
import re
from pathlib import Path
import subprocess
from fractions import Fraction
from .output_plan import stem
from .output_verify import check_duration
from .source_choice import dynamic


class OutputError(Exception):
    pass


def run(folder, tool, args, timeout):
    binary = Path(folder) / (tool + (".exe" if os.name == "nt" else ""))
    try:
        return subprocess.run([str(binary), "-v", "error", *args], check=True, timeout=timeout,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).stdout
    except (OSError,subprocess.SubprocessError):
        raise OutputError("媒体校验或封装失败，请检查源文件、磁盘空间和 FFmpeg。") from None


def inspect(path, folder, request=None, *, audio=False, expected_duration=None):
    raw = run(folder,"ffprobe",["-protocol_whitelist","file","-show_entries",
        "format=duration,format_name:stream=codec_type,codec_name,width,height,avg_frame_rate,color_transfer,duration:stream_side_data=side_data_type:"
        "stream_tags=language:stream_disposition=attached_pic","-of","json",str(path)],60)
    return inspect_probe(raw, request, audio=audio, expected_duration=expected_duration)


def inspect_probe(raw, request=None, *, audio=False, expected_duration=None):
    """Validate probe JSON, including probes run by cancellable local jobs."""
    try:
        data=json.loads(raw)
        streams=data["streams"]
        v=next(s for s in streams if s["codec_type"]=="video" and not s.get("disposition",{}).get("attached_pic"))
        width,height=int(v["width"]),int(v["height"])
        duration=float(data["format"]["duration"])
        fps=float(Fraction(v["avg_frame_rate"]))
        if min(width,height)<=0 or not math.isfinite(duration) or duration<=0 or not 0<fps<10000:
            raise ValueError
        codec=v["codec_name"]
        tracks=[s for s in streams if s["codec_type"]=="audio"]
        try:
            check_duration(expected_duration, duration, [v, *tracks])
        except ValueError:
            raise OutputError("成品或音视频轨时长与源视频不符，请重新解析。") from None
        if audio and not tracks:
            raise OutputError("成品缺少预期音轨。")
        for s in [v,*tracks]:
            if s.get("duration") not in (None,"N/A"):
                seconds=float(s["duration"])
                if not math.isfinite(seconds) or seconds<=0 or abs(duration-seconds)>max(3,duration*.02):
                    raise OutputError("成品音视频时长不一致。")
        request=request or {}
        if (request.get("height") and height!=request["height"]) or (
                request.get("height_limit") and height>request["height_limit"]):
            raise OutputError("成品分辨率与所选画质不符。")
        if request.get("video_codec") and codec!=request["video_codec"]:
            raise OutputError("成品编码与所选编码不符。")
        return dict(width=width,height=height,codec=codec,dynamic=dynamic(v),fps=round(fps,3),duration=duration,
                    container=data["format"]["format_name"],audio=[a["codec_name"] for a in tracks],
                    subtitles=[s.get("tags",{}).get("language","und") for s in streams if s["codec_type"]=="subtitle"])
    except (ValueError,TypeError,KeyError,StopIteration,ZeroDivisionError,OverflowError,AttributeError):
        raise OutputError("成品无法读取或缺少有效视频信息。") from None


def mux(stage, filename, subtitle, language, folder):
    stage=Path(stage).resolve()
    source=stage.parent / filename
    if (not filename or Path(filename).name != filename or source.is_symlink() or
            not source.is_file() or source.resolve().parent != stage.parent):
        raise OutputError("找不到原视频，请检查保存目录。")
    original=inspect(source,folder)
    name=stem(source.stem,directory=stage) + "（内嵌字幕）.mkv"
    target=stage/name
    run(folder,"ffmpeg",["-nostdin","-n","-protocol_whitelist","file","-i",str(source),
        "-protocol_whitelist","file","-i",str(stage/subtitle),"-map","0:v:0","-map","0:a?",
        "-map","1:s:0","-c","copy","-c:s","srt","-metadata:s:s:0",f"language={language}",
        "-disposition:s:0","default",str(target)],3600)
    final=inspect(target,folder)
    if (any(original[k]!=final[k] for k in ("codec","height","width","audio"))
            or abs(original["duration"]-final["duration"])>2 or final["subtitles"]!=[language]):
        raise OutputError("字幕轨或音视频校验失败，原视频已保留。")
    packet = run(folder,"ffprobe",["-protocol_whitelist","file","-select_streams","s:0",
        "-read_intervals","%+#1","-show_entries","packet=size","-of","csv=p=0",str(target)],120)
    if not packet.strip().isdigit() or not int(packet.strip()):
        raise OutputError("未检测到有效字幕内容，原视频已保留。")
    return name,final


def fingerprint(path):
    try:
        path=Path(path)
        if not path.is_symlink() and path.is_file():
            stat=path.stat()
            if stat.st_size:
                return [stat.st_size,stat.st_mtime_ns]
    except (OSError,ValueError,TypeError):
        pass
    return None


def previous(task, records, *, single_source=False):
    if task.get("operation", "download") != "download" or task.get("parent_id"):
        return None
    # Automatic/bounded requests have no final target until formats are resolved.
    fixed = single_source and task.get("height") is None and not task.get("height_limit")
    if not fixed and (type(task.get("height")) is not int or task["height"] <= 0):
        return None
    fields=("url","saveDir","height","height_limit","video_codec","policy","output_stem",
            "output","clip_range","site_video","expected_size","subtitle_track","embed","attachments")
    for old in records:
        if (old.get("status")!="completed" or not old.get("verified") or not old.get("fileStamp")
                or old.get("skipped") or old.get("parent_id")
                or old.get("operation","download")!="download"
                or any(old.get(k)!=task.get(k) for k in fields)):
            continue
        media = old.get("media")
        if fixed and (not isinstance(media, dict) or type(media.get("height")) is not int or media["height"] <= 0):
            continue
        if media is not None and (not isinstance(media, dict) or not fixed and media.get("height") != task["height"]
                                  or task.get("video_codec") and media.get("codec") != task["video_codec"]):
            continue
        if task.get("video_codec") and not media:
            continue
        path=old.get("filePath")
        if fingerprint(path) != old["fileStamp"] or Path(path).parent != Path(task["saveDir"]):
            continue
        # Numbered siblings are valid only with the exact original task and stamp.
        name = task.get("output_stem")
        if not name or re.fullmatch(re.escape(name) + r"(?: \((?:[2-9]|[1-9][0-9]+)\))?", Path(path).stem):
            return old
