"""Compare decoded media, including late B-frames, using the desktop FFmpeg."""
import argparse
import json
from pathlib import Path
import subprocess

parser = argparse.ArgumentParser()
parser.add_argument("video", type=Path)
parser.add_argument("audio", type=Path)
parser.add_argument("joined", type=Path)
parser.add_argument("--ffmpeg", default="ffmpeg")
args = parser.parse_args()


def streams(path, selection):
    command = [args.ffmpeg, "-v", "error", "-xerror", "-i", str(path), "-map", selection]
    if selection != "0:a":
        command.extend(["-fps_mode", "passthrough"])
    command.extend(["-f", "streamhash", "-hash", "sha256", "-"])
    output = subprocess.check_output(command, text=True)
    return [line.split(",", 1)[-1].strip() for line in output.splitlines() if line and not line.startswith("#")]


expected = streams(args.video, "0:v") + streams(args.audio, "0:a")
result = streams(args.joined, "0")
if len(expected) != 2 or expected != result:
    raise SystemExit(f"Track mismatch: expected {expected}, got {result}")
print(json.dumps({"video": result[0], "audio": result[1]}))
