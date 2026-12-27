"""Generate or verify the S04-3/S07-3 61-minute dual-track HLS/MP4 tail fixture.

The script only builds local synthetic media with FFmpeg (testsrc2 + sine) and
records a tail-frame hash in manifest.json. It never contacts a network host.

Usage:
  python -B android/tests/make_s04_long_fixture.py --seconds 20
  python -B android/tests/make_s04_long_fixture.py --seconds 3602 --negative-pts
  python -B android/tests/make_s04_long_fixture.py --verify-only
  python -B android/tests/make_s04_long_fixture.py --verify-only --verify-file joined_long.mp4
"""
from pathlib import Path
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / ".tmp/android-alignment/S04/long-fixture"
MAX_TOTAL_BYTES = 200 * 1024 * 1024
MIN_FREE_BYTES = 2 * 1024 * 1024 * 1024
GEN_TIMEOUT = 600
FRAME_TIMEOUT = 60
PROBE_TIMEOUT = 30
ENCODERS_TIMEOUT = 60
VIDEO_KBITRATE = 72
AUDIO_KBITRATE = 24
TAIL_OFFSET_SEC = 2.0
DURATION_TOLERANCE_SEC = 1.0


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Generate or verify the S04-3/S07-3 61-minute synthetic dual-track fixture."
    )
    parser.add_argument("--ffmpeg", default=None, help="Explicit ffmpeg executable path")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT,
                        help="Output directory (default: <repo>/.tmp/android-alignment/S04/long-fixture)")
    parser.add_argument("--seconds", type=int, default=3602,
                        help="Fixture duration in seconds (default 3602; use 20 for smoke)")
    parser.add_argument("--negative-pts", action="store_true",
                        help="Also generate long_av_61min_negpts.mp4 with -80ms audio offset")
    parser.add_argument("--verify-only", action="store_true",
                        help="Do not generate; verify an existing output MP4 against manifest.json")
    parser.add_argument("--verify-file", "--input", dest="verify_file", type=Path, default=None,
                        help="Output MP4 to verify with --verify-only (default: <out>/long_av_61min.mp4)")
    return parser.parse_args(argv)


def resolve_ffmpeg(explicit):
    if explicit:
        candidate = Path(explicit)
        if not candidate.is_file():
            raise RuntimeError("ffmpeg not found at --ffmpeg path: " + explicit)
        return candidate.resolve()
    env_value = os.environ.get("FFMPEG")
    if env_value:
        candidate = Path(env_value)
        if not candidate.is_file():
            raise RuntimeError("ffmpeg not found at FFMPEG environment path: " + env_value)
        return candidate.resolve()
    for base_name in (".tools", "build"):
        base = ROOT / base_name
        if not base.is_dir():
            continue
        found = []
        for pattern in ("**/ffmpeg.exe", "**/ffmpeg"):
            for candidate in base.glob(pattern):
                if not candidate.is_file():
                    continue
                text = str(candidate).lower()
                if "ffplay" in text or "ffplay" in candidate.name.lower():
                    continue
                found.append(candidate)
        if found:
            found.sort(key=lambda item: (len(item.parts), str(item).lower()))
            return found[0].resolve()
    which = shutil.which("ffmpeg")
    if which:
        return Path(which).resolve()
    raise RuntimeError(
        "ffmpeg not found. Pass --ffmpeg <path>, set FFMPEG, place it under "
        "<repo>/.tools or <repo>/build, or add it to PATH."
    )


def resolve_ffprobe(ffmpeg_path):
    suffix = ".exe" if ffmpeg_path.suffix.lower() == ".exe" else ""
    sibling = ffmpeg_path.with_name("ffprobe" + suffix)
    if sibling.is_file():
        return sibling.resolve()
    which = shutil.which("ffprobe")
    if which:
        return Path(which).resolve()
    raise RuntimeError("ffprobe not found next to ffmpeg: " + str(sibling))


def run_cmd(cmd, timeout, label, capture=False):
    try:
        completed = subprocess.run(
            cmd,
            shell=False,
            capture_output=capture,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("%s timed out after %ds" % (label, timeout))
    if completed.returncode != 0:
        detail = ""
        if capture:
            detail = ((completed.stderr or "") + "\n" + (completed.stdout or "")).strip()[-600:]
        if detail:
            raise RuntimeError("%s failed (rc=%d): %s" % (label, completed.returncode, detail))
        raise RuntimeError("%s failed (rc=%d)" % (label, completed.returncode))
    return completed


def detect_encoders(ffmpeg):
    completed = run_cmd(
        [str(ffmpeg), "-hide_banner", "-encoders"],
        ENCODERS_TIMEOUT,
        "ffmpeg -encoders",
        capture=True,
    )
    text = (completed.stdout or "") + "\n" + (completed.stderr or "")
    names = set()
    for line in text.splitlines():
        match = re.match(r"^\s*([VAS][A-Za-z.]{5})\s+(\S+)", line)
        if match:
            names.add(match.group(2))
    if "libx264" in names:
        video = "libx264"
    elif "mpeg4" in names:
        video = "mpeg4"
    else:
        raise RuntimeError("ffmpeg lacks both libx264 and mpeg4 encoders")
    if "aac" not in names:
        raise RuntimeError("ffmpeg lacks the aac encoder")
    return video, "aac"


def probe_media(ffprobe, path):
    completed = run_cmd(
        [
            str(ffprobe), "-v", "error", "-print_format", "json",
            "-show_format", "-show_streams", str(path),
        ],
        PROBE_TIMEOUT,
        "ffprobe " + path.name,
        capture=True,
    )
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError("ffprobe returned invalid JSON for %s: %s" % (path.name, error))


def parse_float(value):
    if value is None:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if parsed != parsed:  # NaN
        return None
    return parsed


def parse_hms_duration(value):
    if not value or not isinstance(value, str) or ":" not in value:
        return None
    parts = value.strip().split(":")
    if len(parts) != 3:
        return None
    try:
        return int(parts[0]) * 3600.0 + int(parts[1]) * 60.0 + float(parts[2])
    except ValueError:
        return None


def find_stream(probe_data, kind):
    for stream in probe_data.get("streams") or []:
        if stream.get("codec_type") == kind:
            return stream
    return None


def stream_duration_sec(stream, fallback=None):
    if stream is not None:
        value = parse_float(stream.get("duration"))
        if value is not None:
            return value
        tags = stream.get("tags") or {}
        value = parse_hms_duration(tags.get("DURATION") or tags.get("duration"))
        if value is not None:
            return value
    return fallback


def count_video_frames(ffprobe, path):
    completed = run_cmd(
        [
            str(ffprobe), "-v", "error", "-select_streams", "v:0",
            "-count_frames", "-show_entries",
            "stream=nb_read_frames,nb_frames,r_frame_rate,duration,start_time",
            "-print_format", "json", str(path),
        ],
        PROBE_TIMEOUT,
        "ffprobe count frames " + path.name,
        capture=True,
    )
    try:
        data = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError("ffprobe frame count JSON invalid for %s: %s" % (path.name, error))
    streams = data.get("streams") or []
    if not streams:
        raise RuntimeError("ffprobe returned no video stream for " + path.name)
    stream = streams[0]
    raw = stream.get("nb_read_frames") or stream.get("nb_frames")
    try:
        count = int(raw)
    except (TypeError, ValueError):
        raise RuntimeError("ffprobe could not count video frames for " + path.name)
    return count, stream


def parse_framemd5_hash(output):
    for line in (output or "").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        fields = [field.strip() for field in stripped.split(",")]
        if len(fields) >= 6 and fields[-1]:
            return fields[-1]
    return None


def extract_tail_hash(ffmpeg, media_path, seek_sec):
    completed = run_cmd(
        [
            str(ffmpeg), "-v", "error", "-nostdin", "-ss", "%.3f" % seek_sec,
            "-i", str(media_path), "-frames:v", "1", "-an", "-f", "framemd5", "-",
        ],
        FRAME_TIMEOUT,
        "extract tail frame " + media_path.name,
        capture=True,
    )
    value = parse_framemd5_hash(completed.stdout)
    if not value:
        raise RuntimeError("no tail video frame hash extracted from " + media_path.name)
    return value


def existing_ancestor(path):
    current = path.resolve()
    while not current.exists() and current != current.parent:
        current = current.parent
    return current


def ensure_free_space(out_dir):
    anchor = existing_ancestor(out_dir)
    free_bytes = shutil.disk_usage(str(anchor)).free
    if free_bytes <= MIN_FREE_BYTES:
        raise RuntimeError(
            "insufficient free disk space: %.2f GiB available, require > 2 GiB"
            % (free_bytes / (1024.0 ** 3))
        )
    print("free space ok: %.2f GiB at %s" % (free_bytes / (1024.0 ** 3), anchor))


def estimate_output_bytes(seconds, negative_pts):
    main_bytes = seconds * (VIDEO_KBITRATE + AUDIO_KBITRATE) * 1000.0 / 8.0
    copies_factor = 4 if negative_pts else 3
    return int(main_bytes * copies_factor)


def output_dir_usage(out_dir):
    rows = []
    total = 0
    for entry in sorted(out_dir.iterdir(), key=lambda p: p.name):
        if entry.is_file():
            size = os.stat(str(entry)).st_size
            rows.append((entry.name, size))
            total += size
    return rows, total


def print_usage(out_dir):
    rows, total = output_dir_usage(out_dir)
    for name, size in rows:
        print("output %s: %d bytes (%.2f MiB)" % (name, size, size / (1024.0 * 1024.0)))
    print("output dir total: %d bytes (%.2f MiB), limit %.0f MiB"
          % (total, total / (1024.0 * 1024.0), MAX_TOTAL_BYTES / (1024.0 * 1024.0)))
    return total


def generate_fixture(args, ffmpeg, ffprobe):
    seconds = args.seconds
    if seconds <= 4:
        raise RuntimeError("--seconds must be > 4 so the truncated counterexample stays positive")
    out_dir = args.out.resolve()
    estimated = estimate_output_bytes(seconds, args.negative_pts)
    print("planned duration: %ds; estimated output <= %.1f MiB"
          % (seconds, estimated / (1024.0 * 1024.0)))
    if estimated >= MAX_TOTAL_BYTES:
        raise RuntimeError(
            "estimated output %.1f MiB would exceed the 200 MiB fixture budget; reduce --seconds"
            % (estimated / (1024.0 * 1024.0))
        )
    ensure_free_space(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    video_encoder, audio_encoder = detect_encoders(ffmpeg)
    print("encoders: video=%s audio=%s" % (video_encoder, audio_encoder))

    if video_encoder == "libx264":
        video_opts = [
            "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
            "-g", "50", "-crf", "36", "-maxrate", "%dk" % VIDEO_KBITRATE,
            "-bufsize", "%dk" % (VIDEO_KBITRATE * 2), "-pix_fmt", "yuv420p",
        ]
    else:
        video_opts = [
            "-c:v", "mpeg4", "-b:v", "%dk" % VIDEO_KBITRATE,
            "-maxrate", "%dk" % VIDEO_KBITRATE,
            "-bufsize", "%dk" % (VIDEO_KBITRATE * 2),
            "-g", "50", "-pix_fmt", "yuv420p",
        ]
    audio_opts = [
        "-c:a", "aac", "-b:a", "%dk" % AUDIO_KBITRATE,
        "-ac", "1", "-ar", "44100",
    ]
    common_in = [
        "-hide_banner", "-loglevel", "error", "-nostats", "-nostdin", "-y",
    ]

    long_av = out_dir / "long_av_61min.mp4"
    ref_video = out_dir / "reference_video.mp4"
    ref_audio = out_dir / "reference_audio.m4a"
    trunc_video = out_dir / "truncated_video_short.mp4"
    trunc_audio = out_dir / "truncated_audio_short.mp4"
    neg_variant = out_dir / "long_av_61min_negpts.mp4"

    print("generating %s (%ds)..." % (long_av.name, seconds))
    main_cmd = [
        str(ffmpeg), *common_in,
        "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=10",
        "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=44100",
        "-t", str(seconds),
        "-map", "0:v:0", "-map", "1:a:0",
        *video_opts, *audio_opts,
        "-movflags", "+faststart",
        str(long_av),
    ]
    run_cmd(main_cmd, GEN_TIMEOUT, "generate long_av_61min.mp4", capture=True)

    print("extracting reference video/audio tracks...")
    run_cmd([
        str(ffmpeg), *common_in, "-i", str(long_av),
        "-map", "0:v:0", "-an", "-c", "copy", "-movflags", "+faststart",
        str(ref_video),
    ], GEN_TIMEOUT, "extract reference_video.mp4", capture=True)
    run_cmd([
        str(ffmpeg), *common_in, "-i", str(long_av),
        "-map", "0:a:0", "-vn", "-c", "copy", "-f", "ipod",
        str(ref_audio),
    ], GEN_TIMEOUT, "extract reference_audio.m4a", capture=True)

    short_seconds = seconds - 4
    print("generating truncated counterexamples (%ds)..." % short_seconds)
    run_cmd([
        str(ffmpeg), *common_in, "-i", str(long_av),
        "-map", "0:v:0", "-t", str(short_seconds), "-c", "copy", "-an",
        str(trunc_video),
    ], GEN_TIMEOUT, "generate truncated_video_short.mp4", capture=True)
    run_cmd([
        str(ffmpeg), *common_in, "-i", str(long_av),
        "-map", "0:a:0", "-t", str(short_seconds), "-c", "copy", "-vn", "-f", "mp4",
        str(trunc_audio),
    ], GEN_TIMEOUT, "generate truncated_audio_short.mp4", capture=True)

    negative_generated = False
    if args.negative_pts:
        print("generating negative-PTS variant %s..." % neg_variant.name)
        run_cmd([
            str(ffmpeg), *common_in,
            "-i", str(long_av),
            "-itsoffset", "-0.08", "-i", str(long_av),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c", "copy", "-copyts", "-avoid_negative_ts", "disabled",
            "-movflags", "+faststart",
            str(neg_variant),
        ], GEN_TIMEOUT, "generate long_av_61min_negpts.mp4", capture=True)
        negative_generated = True

    long_probe = probe_media(ffprobe, long_av)
    ref_video_probe = probe_media(ffprobe, ref_video)
    ref_audio_probe = probe_media(ffprobe, ref_audio)
    ref_video_stream = find_stream(ref_video_probe, "video")
    ref_audio_stream = find_stream(ref_audio_probe, "audio")
    if ref_video_stream is None:
        raise RuntimeError("reference_video.mp4 has no video stream")
    if ref_audio_stream is None:
        raise RuntimeError("reference_audio.m4a has no audio stream")
    ref_format_duration = parse_float((ref_video_probe.get("format") or {}).get("duration"))
    ref_video_duration = stream_duration_sec(ref_video_stream, ref_format_duration)
    ref_audio_fallback = parse_float((ref_audio_probe.get("format") or {}).get("duration"))
    ref_audio_duration = stream_duration_sec(ref_audio_stream, ref_audio_fallback)
    if ref_video_duration is None or ref_audio_duration is None:
        raise RuntimeError("could not determine reference stream durations")
    frame_count, frame_stream = count_video_frames(ffprobe, ref_video)
    tail_seek_sec = max(0.0, ref_video_duration - TAIL_OFFSET_SEC)
    tail_hash = extract_tail_hash(ffmpeg, ref_video, tail_seek_sec)

    manifest = {
        "schema": 1,
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "seconds": seconds,
        "video_encoder": video_encoder,
        "audio_encoder": audio_encoder,
        "files": {
            "long_av": long_av.name,
            "reference_video": ref_video.name,
            "reference_audio": ref_audio.name,
            "truncated_video_short": trunc_video.name,
            "truncated_audio_short": trunc_audio.name,
            "negative_pts_variant": neg_variant.name if negative_generated else None,
        },
        "reference": {
            "video_file": ref_video.name,
            "audio_file": ref_audio.name,
            "format_duration_sec": ref_format_duration,
            "video_stream_duration_sec": ref_video_duration,
            "audio_stream_duration_sec": ref_audio_duration,
            "long_av_format_duration_sec": parse_float((long_probe.get("format") or {}).get("duration")),
            "video_frame_count": frame_count,
            "video_r_frame_rate": frame_stream.get("r_frame_rate"),
            "video_start_time_sec": parse_float(ref_video_stream.get("start_time")),
            "audio_start_time_sec": parse_float(ref_audio_stream.get("start_time")),
            "tail_seek_sec": tail_seek_sec,
            "tail_frame_hash": tail_hash,
            "tail_frame_hash_algorithm": "framemd5",
        },
        "truncated": {
            "seconds": short_seconds,
            "video_short_file": trunc_video.name,
            "audio_short_file": trunc_audio.name,
        },
    }

    if negative_generated:
        neg_probe = probe_media(ffprobe, neg_variant)
        neg_video = find_stream(neg_probe, "video")
        neg_audio = find_stream(neg_probe, "audio")
        neg_format_duration = parse_float((neg_probe.get("format") or {}).get("duration"))
        manifest["negative_pts_variant"] = {
            "file": neg_variant.name,
            "video_duration_sec": stream_duration_sec(neg_video, neg_format_duration),
            "audio_duration_sec": stream_duration_sec(neg_audio, neg_format_duration),
            "video_start_time_sec": parse_float((neg_video or {}).get("start_time")),
            "audio_start_time_sec": parse_float((neg_audio or {}).get("start_time")),
            "audio_itsoffset_sec": -0.08,
        }

    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print("manifest written: %s" % manifest_path.name)
    print("reference video frames: %d; video %.3fs; audio %.3fs; tail seek %.3fs; tail hash %s"
          % (frame_count, ref_video_duration, ref_audio_duration, tail_seek_sec, tail_hash))

    total = print_usage(out_dir)
    if total >= MAX_TOTAL_BYTES:
        raise RuntimeError(
            "output directory usage %d bytes exceeds the 200 MiB fixture budget"
            % total
        )
    print("PASS fixture generated in %s" % out_dir)
    return 0


def verify_only(args, ffmpeg, ffprobe):
    out_dir = args.out.resolve()
    manifest_path = out_dir / "manifest.json"
    if args.verify_file is None:
        verify_path = out_dir / "long_av_61min.mp4"
    else:
        verify_path = args.verify_file
        if not verify_path.is_absolute() and not verify_path.exists():
            candidate = out_dir / verify_path
            if candidate.exists():
                verify_path = candidate
        verify_path = verify_path.resolve()
    if not manifest_path.is_file():
        raise RuntimeError("manifest.json not found in " + str(out_dir))
    if not verify_path.is_file():
        raise RuntimeError("verify file not found: " + str(verify_path))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    ref = manifest.get("reference") or {}
    ref_video_duration = parse_float(ref.get("video_stream_duration_sec"))
    ref_audio_duration = parse_float(ref.get("audio_stream_duration_sec"))
    ref_tail_hash = ref.get("tail_frame_hash")
    tail_seek_sec = parse_float(ref.get("tail_seek_sec"))
    errors = []
    if ref_video_duration is None or ref_audio_duration is None or not ref_tail_hash or tail_seek_sec is None:
        raise RuntimeError("manifest.json reference section is incomplete")

    result = {
        "ok": False,
        "file": verify_path.name,
        "checks": {},
        "errors": errors,
    }
    try:
        probe_data = probe_media(ffprobe, verify_path)
    except RuntimeError as error:
        errors.append(str(error))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1
    video_stream = find_stream(probe_data, "video")
    audio_stream = find_stream(probe_data, "audio")
    format_duration = parse_float((probe_data.get("format") or {}).get("duration"))
    video_duration = stream_duration_sec(video_stream, format_duration)
    audio_duration = stream_duration_sec(audio_stream, format_duration)
    video_delta = abs(video_duration - ref_video_duration) if video_duration is not None else None
    audio_delta = abs(audio_duration - ref_audio_duration) if audio_duration is not None else None
    video_within = video_delta is not None and video_delta <= DURATION_TOLERANCE_SEC + 1e-6
    audio_within = audio_delta is not None and audio_delta <= DURATION_TOLERANCE_SEC + 1e-6
    tail_hash = None
    if video_stream is None:
        errors.append("output has no video stream")
    else:
        try:
            tail_hash = extract_tail_hash(ffmpeg, verify_path, tail_seek_sec)
        except RuntimeError as error:
            errors.append(str(error))
    tail_match = tail_hash is not None and tail_hash == ref_tail_hash
    checks = {
        "has_video": video_stream is not None,
        "has_audio": audio_stream is not None,
        "format_duration_sec": format_duration,
        "video_duration_sec": video_duration,
        "reference_video_duration_sec": ref_video_duration,
        "video_delta_sec": video_delta,
        "video_within_1s": video_within,
        "audio_duration_sec": audio_duration,
        "reference_audio_duration_sec": ref_audio_duration,
        "audio_delta_sec": audio_delta,
        "audio_within_1s": audio_within,
        "tail_seek_sec": tail_seek_sec,
        "tail_frame_hash": tail_hash,
        "reference_tail_frame_hash": ref_tail_hash,
        "tail_hash_match": tail_match,
    }
    if not checks["has_video"]:
        errors.append("dual-track check failed: missing video stream")
    if not checks["has_audio"]:
        errors.append("dual-track check failed: missing audio stream")
    if not video_within:
        errors.append("video duration differs from reference by more than 1.0s")
    if not audio_within:
        errors.append("audio duration differs from reference by more than 1.0s")
    if not tail_match:
        errors.append("tail frame hash does not match reference manifest")
    ok = bool(
        checks["has_video"] and checks["has_audio"]
        and video_within and audio_within and tail_match
    )
    result["ok"] = ok
    result["checks"] = checks
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def main(argv=None):
    args = parse_args(argv)
    try:
        ffmpeg = resolve_ffmpeg(args.ffmpeg)
        ffprobe = resolve_ffprobe(ffmpeg)
        if args.verify_only:
            return verify_only(args, ffmpeg, ffprobe)
        return generate_fixture(args, ffmpeg, ffprobe)
    except (RuntimeError, OSError, json.JSONDecodeError) as error:
        print("ERROR: %s" % error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
