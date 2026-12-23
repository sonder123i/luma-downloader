"""Convert one staged X animated MP4, never a URL, to a verified looping GIF."""
import os
from pathlib import Path
import subprocess
import tempfile

BIN = Path(__file__).resolve().parents[1] / ".tools" / "bin"
LIMIT = 1_000_000


class ConversionError(Exception):
    pass


def _run(tool, args, timeout):
    exe = BIN / (tool + (".exe" if os.name == "nt" else ""))
    return subprocess.run([str(exe), "-v", "error", *args], stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout,
                          check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def convert(source, progress=None):
    source = Path(source).resolve()
    destination = source.with_suffix(".gif")
    if destination.exists():
        raise ConversionError("GIF 文件名已存在。")
    try:
        with tempfile.TemporaryDirectory(dir=source.parent) as work:
            trial = Path(work) / "animation.gif"
            for width, fps, colors in ((512, 15, 128), (360, 12, 96), (240, 10, 64),
                                       (160, 8, 48), (112, 6, 32)):
                if progress:
                    progress(f"正在生成 GIF（{width}px · {fps} 帧/秒）…", None)
                graph = (f"fps={fps},scale=min(iw\\,{width}):-1:flags=lanczos,split[a][b];"
                         f"[a]palettegen=max_colors={colors}:reserve_transparent=0[p];"
                         "[b][p]paletteuse=dither=bayer")
                _run("ffmpeg", ["-nostdin", "-y", "-protocol_whitelist", "file", "-f", "mov",
                                "-i", str(source), "-an", "-filter_complex_threads", "1",
                                "-filter_complex", graph, "-loop", "0", "-fs", str(2 * LIMIT),
                                str(trial)], 45)
                if trial.stat().st_size > LIMIT:
                    continue
                with trial.open("rb") as f:
                    if f.read(6) != b"GIF89a":
                        continue
                    f.seek(-1, 2)
                    if f.read() != b";":
                        continue
                frames = _run("ffprobe", ["-select_streams", "v:0", "-count_frames",
                                          "-show_entries", "stream=nb_read_frames",
                                          "-of", "csv=p=0", str(trial)], 15).stdout.strip()
                if frames.isdigit() and int(frames) > 1:
                    trial.replace(destination)
                    return destination.name
    except (OSError, subprocess.SubprocessError) as exc:
        raise ConversionError("动图转换失败，请检查 FFmpeg 或改选 MP4。") from exc
    raise ConversionError("无法生成 1 MB 以内的多帧 GIF，请改选 MP4。")
