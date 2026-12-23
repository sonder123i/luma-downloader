"""Copy the best source audio stream without re-encoding."""
import json
import math
from pathlib import Path
from .product_check import run, OutputError
from .output_plan import stem


def probe(path,folder,*,only=False):
    raw=run(folder,"ffprobe",["-protocol_whitelist","file","-show_entries",
        "stream=codec_type,codec_name,channels,sample_rate,duration:format=duration","-of","json",str(path)],60)
    return check_probe(raw, only=only)


def check_probe(raw, *, only=False):
    try:
        data=json.loads(raw)
        streams=data["streams"]
        track=next(s for s in streams if s["codec_type"]=="audio")
        seconds=float(track.get("duration") or data["format"]["duration"])
        rate=int(track["sample_rate"])
        channels=int(track["channels"])
        if (only and len(streams)!=1) or not math.isfinite(seconds) or min(seconds,rate,channels)<=0:
            raise ValueError
        return track["codec_name"],rate,channels,seconds
    except (TypeError,ValueError,KeyError,StopIteration,AttributeError):
        raise OutputError("缺少可用的原音轨或音频信息不完整。") from None


def extract(path,folder):
    src=Path(path)
    before=probe(src,folder)
    ext={"aac":"m4a","alac":"m4a","opus":"opus","mp3":"mp3","flac":"flac","vorbis":"ogg"}.get(before[0],"mka")
    dest=src.with_name(stem(src.stem,directory=src.parent)+"（原音轨）."+ext)
    run(folder,"ffmpeg",["-nostdin","-n","-protocol_whitelist","file","-i",str(src),
        "-map","0:a:0","-map_metadata","-1","-vn","-c:a","copy",str(dest)],1800)
    after=probe(dest,folder,only=True)
    if before[:3]!=after[:3] or abs(before[3]-after[3])>max(.25,before[3]*.001):
        raise OutputError("原音轨编码、采样率、声道或时长校验失败。")
    return dest.name,dict(codec=after[0],rate=after[1],channels=after[2],duration=after[3])
