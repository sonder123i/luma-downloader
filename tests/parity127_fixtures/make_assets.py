"""Generate the parity127 fixture media samples and local TLS certificate.

Run once (assets are kept next to this file for repeatable offline tests):

    .venv/Scripts/python.exe -B tests/parity127_fixtures/make_assets.py

Only writes inside tests/parity127_fixtures/assets and certs.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BIN = ROOT / ".tools" / "bin"
SAMPLES = HERE / "assets"
CERTS = HERE / "certs"


def run(binary: str, *args: str) -> None:
    subprocess.run([str(BIN / f"{binary}.exe"), "-nostdin", "-y", "-loglevel", "error", *args],
                   check=True, timeout=90)


def make_media() -> None:
    SAMPLES.mkdir(exist_ok=True)
    # A: red 1280x720 1.2 s + 440 Hz; B: blue 854x480 2.2 s + 880 Hz.
    run("ffmpeg", "-f", "lavfi", "-i", "color=c=red:s=1280x720:d=1.2:r=25",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1.2",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-shortest", str(SAMPLES / "A_red_720.mp4"))
    run("ffmpeg", "-f", "lavfi", "-i", "color=c=blue:s=854x480:d=2.2:r=25",
        "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=48000:duration=2.2",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "96k", "-shortest", str(SAMPLES / "B_blue_480.mp4"))
    for name, freq, dur in (("A_audio.m4a", 440, "1.2"), ("B_audio.m4a", 880, "2.2")):
        run("ffmpeg", "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={dur}",
            "-c:a", "aac", "-b:a", "128k", str(SAMPLES / name))
    for name, src in (("A_audio.mp3", "A_audio.m4a"), ("B_audio.mp3", "B_audio.m4a")):
        run("ffmpeg", "-i", str(SAMPLES / src), "-c:a", "libmp3lame", "-b:a", "128k",
            str(SAMPLES / name))
    run("ffmpeg", "-f", "lavfi", "-i", "color=c=green:s=64x48:d=0.04", "-frames:v", "1",
        str(SAMPLES / "A_cover.png"))
    run("ffmpeg", "-f", "lavfi", "-i", "color=c=yellow:s=96x64:d=0.04", "-frames:v", "1",
        str(SAMPLES / "B_cover.png"))


def make_cert() -> None:
    CERTS.mkdir(exist_ok=True)
    cert, key = CERTS / "fixture-cert.pem", CERTS / "fixture-key.pem"
    if cert.is_file() and key.is_file():
        return
    cfg = CERTS / "openssl.cnf"
    cfg.write_text(
        "[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n"
        "[dn]\nCN=comment.bilibili.com\n"
        "[ext]\nbasicConstraints=critical,CA:TRUE\n"
        "keyUsage=critical,digitalSignature,keyCertSign\n"
        "subjectAltName=DNS:comment.bilibili.com,DNS:i0.hdslb.com\n",
        encoding="utf-8",
    )
    env = dict(os.environ, MSYS_NO_PATHCONV="1")
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
         "-keyout", str(key), "-out", str(cert), "-days", "3650", "-config", str(cfg)],
        check=True, capture_output=True, timeout=90, env=env,
    )


def main() -> None:
    make_media()
    make_cert()
    for path in sorted([*SAMPLES.glob("*"), *CERTS.glob("*")]):
        if path.is_file():
            print(f"{path.relative_to(HERE)}  {path.stat().st_size} bytes")


if __name__ == "__main__":
    main()
