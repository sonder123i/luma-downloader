"""Explicit local media selections. No queue, downloader, or history writes."""
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

from . import clip_download, library, native_audio, output_plan, product_check, subtitle_download
from .product_check import OutputError
from .web_media import WebMediaError

ENGINE = Path(__file__).resolve().parents[1] / ".tools" / "bin"
DEMUX = {".mp4": "mov", ".mov": "mov", ".m4a": "mov", ".mkv": "matroska",
         ".webm": "matroska", ".mka": "matroska", ".mp3": "mp3", ".flac": "flac"}
SUBS = {".srt": "srt", ".vtt": "webvtt"}
MODES = {"clip": "裁剪", "audio": "音轨", "remux": "换封装", "subtitle": "软字幕"}


class Cancelled(OutputError):
    pass


@dataclass(frozen=True)
class Selection:
    path: Path
    stamp: tuple

    @classmethod
    def select(cls, path, expected=None):
        if not isinstance(path, (str, Path)):
            raise OutputError("请选择本地文件。")
        path = Path(path)
        if (not path.is_absolute() or str(path).startswith(("\\\\", "//"))
                or ":" in str(path)[len(path.drive):] or ".." in path.parts):
            raise OutputError("请选择本地文件的绝对路径。")
        if os.name == "nt":
            from ctypes import windll
            if windll.kernel32.GetDriveTypeW(path.anchor) == 4:
                raise OutputError("不支持网络驱动器，请选择本地文件。")
            if any(p.is_junction() or p.is_symlink() for p in reversed(path.parents)):
                raise OutputError("请从实际目录选择本地文件。")
        stamp = library.local_info(path)[1]
        if (not stamp or not stamp[0] or not stamp[2] or path.resolve(strict=True) != path
                or expected is not None and stamp != expected):
            raise OutputError("文件为空、不可用或已被替换，请重新选择本地成品。")
        return cls(path, stamp)

    def check(self):
        self.select(self.path, self.stamp)


def _language(track):
    return track.get("tags", {}).get("language") or "und"


def _signature(track):
    fields = ("codec_type", "codec_name", "width", "height", "sample_rate", "channels",
              "color_range", "color_space", "color_transfer", "color_primaries", "pix_fmt")
    side = track.get("side_data_list", [])
    display = [d for d in side if d.get("side_data_type") in (
        "Display Matrix", "Mastering display metadata", "Content light level metadata", "DOVI configuration record")]
    return tuple(track.get(k) for k in fields), _language(track), display


def _subtitle_inputs(subtitles, tracks, inputs, options):
    if not isinstance(subtitles, (list, tuple)) or not 1 <= len(subtitles) <= 2:
        raise OutputError("请选择一至两条中英文字幕。")
    extras = []
    count = sum(t["codec_type"] == "subtitle" for t in tracks)
    for index, item in enumerate(subtitles):
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise OutputError("请指定字幕语言和文件。")
        language, file = item
        file = file if isinstance(file, Selection) else Selection.select(file)
        file.check()
        fmt = SUBS.get(file.path.suffix.lower())
        if language not in ("zho", "eng") or not fmt or file.stamp[0] > subtitle_download.SUBTITLE_LIMIT:
            raise OutputError("请使用 4 MiB 内的中英文 SRT 或 VTT 字幕。")
        try:
            text = subtitle_download._decode(file.path.read_bytes())
            subtitle_download._valid_structure(text, file.path.suffix.lower()[1:])
        except WebMediaError:
            raise OutputError("请检查字幕是否为有效的 UTF-8 SRT 或 VTT。") from None
        extras.append((language, file))
        inputs += ["-protocol_whitelist", "file", "-f", fmt, "-i", str(file.path)]
        options += ["-map", f"{index+1}:s:0", f"-c:s:{count+index}", "srt",
                    f"-metadata:s:s:{count+index}", "language=" + language]
    return extras


class Job:
    """Single use. Cancellation remains possible until exclusive publication."""

    def __init__(self, folder=ENGINE, progress=lambda percent, message: None):
        self.folder = Path(folder)
        self.progress = progress
        self._stop = threading.Event()
        self._commit = threading.Lock()

    def cancel(self):
        with self._commit:
            self._stop.set()

    def _check(self):
        if self._stop.is_set():
            raise Cancelled("已取消")

    def _digest(self, file):
        file.check()
        digest = hashlib.sha256()
        with file.path.open("rb") as stream:
            while block := stream.read(1024 * 1024):
                self._check()
                digest.update(block)
        file.check()
        return digest.digest()

    def _run(self, tool, args, timeout):
        self._check()
        binary = self.folder / (tool + (".exe" if os.name == "nt" else ""))
        try:
            process = subprocess.Popen([str(binary), "-v", "error", *args], stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError:
            raise OutputError(f"找不到或无法启动 {tool}，请检查本地工具。") from None
        deadline = time.monotonic() + timeout
        with process:
            try:
                while True:
                    self._check()
                    if time.monotonic() >= deadline:
                        raise OutputError("媒体处理超时，请缩短片段或检查磁盘。")
                    try:
                        data, _ = process.communicate(timeout=.15)
                        break
                    except subprocess.TimeoutExpired:
                        continue
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
        self._check()
        if process.returncode:
            if tool == "ffprobe":
                raise OutputError("无法读取媒体轨道，请检查文件格式或完整性。")
            raise OutputError("封装失败，请检查磁盘空间、字幕格式与目标容器的编码兼容性。")
        return data

    def _probe(self, path, demux, *, final=False):
        raw = self._run("ffprobe", ["-protocol_whitelist", "file", "-f", demux,
            *(["-count_packets"] if final else []), "-show_streams", "-show_format", "-of", "json", str(path)], 600)
        try:
            data = json.loads(raw)
            seconds = float(data["format"]["duration"])
            tracks = data["streams"]
            if not math.isfinite(seconds) or seconds <= 0 or not tracks:
                raise ValueError
            if final and any(int(t.get("nb_read_packets", 0)) <= 0 for t in tracks
                             if t["codec_type"] in ("audio", "video", "subtitle")):
                raise OutputError("输出含空轨道，请检查所选区间和字幕。")
        except (ValueError, TypeError, KeyError):
            raise OutputError("无法确认文件时长或轨道。") from None
        return raw, tracks, seconds

    def process(self, source, mode, *, start="", end="", track=1, container="mkv", subtitles=()):
        try:
            return self._process(source, mode, start, end, track, container, subtitles)
        except clip_download.ClipError as error:
            raise OutputError(str(error)) from None
        except OSError as error:
            if error.errno == 28 or "空间不足" in str(error):
                raise OutputError("可用磁盘空间不足。") from None
            raise OutputError("无法读取文件或写入同目录，请检查文件、权限与可用空间。") from None
        except ValueError:
            raise OutputError("参数无效或保存路径过长。") from None

    def _process(self, source, mode, start, end, track, container, subtitles):
        self._check()
        if not isinstance(mode, str) or mode not in MODES or container not in ("mp4", "mkv"):
            raise OutputError("请选择有效操作与目标容器。")
        if not isinstance(source, Selection):
            source = Selection.select(source)
        source.check()
        path = source.path
        demux = DEMUX.get(path.suffix.lower())
        if not demux:
            raise OutputError("不支持此媒体格式。")
        self.progress(5, "读取轨道")
        raw, tracks, duration = self._probe(path, demux)
        audio = [t for t in tracks if t["codec_type"] == "audio"]
        expected = tracks
        ext = container
        inputs = ["-protocol_whitelist", "file", "-f", demux, "-i", str(path)]
        options = ["-map", "0", "-c", "copy"]
        extras = []
        if mode == "audio":
            if not audio:
                raise OutputError("此文件没有音轨。")
            if type(track) is not int or not 1 <= track <= len(audio):
                raise OutputError(f"请输入 1 至 {len(audio)} 的音轨编号。")
            expected = [audio[track - 1]]
            duration = float(expected[0].get("duration") or duration)
            ext = "m4a" if expected[0]["codec_name"] in ("aac", "alac") else "mka"
            options = ["-map", f"0:a:{track-1}", "-c", "copy", "-map_chapters", "-1"]
        else:
            product_check.inspect_probe(raw)
            if mode == "clip":
                span = clip_download.parse_range(start, end, round(duration * 1000))
                duration = (span["end_ms"] - span["start_ms"]) / 1000
                inputs[:0] = ["-ss", str(span["start_ms"] / 1000)]
                options += ["-t", str(duration)]
            if mode == "subtitle":
                ext = "mkv"
                extras = _subtitle_inputs(subtitles, tracks, inputs, options)
            for t in tracks:
                if ext == "mp4" and t.get("codec_name") in ("subrip", "ass", "webvtt", "vp8"):
                    raise OutputError(f"MP4 不支持直接复制 {t['codec_name']} 轨道，请选择 MKV。")
                if ext == "mkv" and t.get("codec_name") == "mov_text":
                    raise OutputError("MKV 不支持直接复制原有 mov_text 字幕轨。")

        name = output_plan.stem(path.stem + "（" + MODES[mode] + "）", directory=path.parent)
        required = source.stamp[0] + sum(f.stamp[0] for _, f in extras) + 1024 * 1024
        dest = output_plan.plan_path(path.parent, name, "." + ext, conflict="skip", required_bytes=required)
        if dest is None:
            raise OutputError("同名文件已存在，请先改名或移走已有成品。")
        self.progress(15, "核对源文件 SHA-256")
        before = self._digest(source)
        for _, file in extras:
            file.check()
        mux = {"mkv": "matroska", "mka": "matroska", "mp4": "mp4", "m4a": "ipod"}[ext]
        with tempfile.TemporaryDirectory(dir=path.parent, prefix=".luma-") as tmp:
            part = Path(tmp) / "out.part"
            self.progress(30, "无损复制音视频轨道")
            self._run("ffmpeg", ["-nostdin", "-n", "-xerror", *inputs, *options, "-f", mux, str(part)], 7200)
            self.progress(75, "校验轨道与时长")
            result, actual, seconds = self._probe(part, DEMUX["." + ext], final=True)
            if mode == "audio":
                native_audio.check_probe(result, only=True)
            else:
                product_check.inspect_probe(result)
            if abs(seconds - duration) > clip_download.FRAME_TOLERANCE_S:
                raise OutputError("输出时长不符，请检查字幕范围或将裁剪起点移到关键帧。")
            if (len(actual) != len(expected) + len(extras)
                    or any(_signature(a) != _signature(b) for a, b in zip(expected, actual))):
                raise OutputError("目标容器未保留轨道、语言、分辨率、旋转或色彩信息，已停止保存。")
            for (lang, file), sub in zip(extras, actual[len(expected):]):
                file.check()
                if sub["codec_type"] != "subtitle" or _language(sub) != lang:
                    raise OutputError("字幕轨道或语言校验失败。")
            self.progress(90, "复核源文件 SHA-256")
            if self._digest(source) != before:
                raise OutputError("源文件摘要变化，已停止保存。")
            with self._commit:
                self._check()
                try:
                    if os.name == "nt":
                        part.rename(dest)
                    else:
                        os.link(part, dest)
                except FileExistsError:
                    raise OutputError("同名文件已存在，已停止保存。") from None
        return dest
