"""Shared constants for the parity127 end-to-end fixtures.

Samples are deliberately distinguishable by colour (frame RGB mean), audio
frequency (zero-crossing rate) and resolution/duration:
  A: red 1280x720 1.2 s, 440 Hz, audio id 30280 (176 kbps), zh manual subtitle
  B: blue 854x480 2.2 s, 880 Hz, audio id 30232 (93 kbps), en manual subtitle
  S: single-link target used for "new link" switches (inspect only, 720p)
Covers are green (A) and yellow (B) PNGs.
"""
from __future__ import annotations

BV_A = "BV1ParityA01"
BV_B = "BV1ParityB02"
BV_S = "BV1ParityS03"
BV_H = "BV1ParityH04"  # inspect-only target declaring four tiers (hint test)

TITLE_A = "我举办了一场串子大赛！"
TITLE_B = "上班打游戏被老板抓了！"
TITLE_S = "新链接单视频"
TITLE_H = "四档提示样本"

SECTION_A = "第 1 组"
SEASON_TITLE = "串子大赛合集"

CID_A = 1110001
CID_B = 2220002
CID_S = 3330003
CID_H = 4440004

DURATION_A_MS = 620000  # 10:20
DURATION_B_MS = 467000  # 07:47
DURATION_S_MS = 90000   # 01:30

FILE_DURATION_A = 1.2
FILE_DURATION_B = 2.2

SRT_A = "1\n00:00:00,100 --> 00:00:01,000\nA字幕内容\n"
SRT_B = "1\n00:00:00,100 --> 00:00:01,000\nB字幕内容\n"


def _xml(cid: int, rows: list[str]) -> bytes:
    body = "".join(
        f'<d p="1.500,1,25,16777215,1700000000,0,abcdef,0">{text}</d>'
        for text in rows
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<i><chatid>{cid}</chatid>{body}</i>"
    ).encode("utf-8")


# A: a single danmaku carrying A's text.
XML_A = _xml(CID_A, ["A集弹幕内容"])

# B: eighteen simultaneous danmaku.  ASS lanes = 1080*area//100//54, so the
# highest y (row*54+4, row index 0-based) differs for every area:
#   area=25 -> 5 lanes  -> max y 220
#   area=50 -> 10 lanes -> max y 490
#   area=75 -> 15 lanes -> max y 760
#   area=100 -> 20 lanes -> max y 922
# The y coordinate in the produced ASS therefore reveals the effective area.
XML_B = _xml(CID_B, [f"B集弹幕内容 {i}" for i in range(1, 19)])
XML_S = _xml(CID_S, ["S集弹幕内容"])

# Episode configuration consumed by fixture_worker.py.
EPISODES = {
    BV_A: {
        "title": TITLE_A,
        "inspect_duration": 620.0,
        "file_duration": FILE_DURATION_A,
        "video_height": 720,
        "video_width": 1280,
        "video_format_id": "30080",
        "video_size": 24998,
        "tier": "720P 准高清",
        "audio_id": "30280",
        "audio_kbps": 176,
        "audio_size": 20268,
        "video_sample": "A_red_720.mp4",
        "audio_m4a": "A_audio.m4a",
        "audio_mp3": "A_audio.mp3",
        "cover": "A_cover.png",
        "subtitle_tracks": [{"language": "zh", "kind": "manual", "text": SRT_A}],
    },
    BV_B: {
        "title": TITLE_B,
        "inspect_duration": 467.0,
        "file_duration": FILE_DURATION_B,
        "video_height": 480,
        "video_width": 854,
        "video_format_id": "30032",
        "video_size": 31303,
        "tier": "480P 标清",
        "audio_id": "30232",
        "audio_kbps": 93,
        "audio_size": 35957,
        "video_sample": "B_blue_480.mp4",
        "audio_m4a": "B_audio.m4a",
        "audio_mp3": "B_audio.mp3",
        "cover": "B_cover.png",
        "subtitle_tracks": [{"language": "en", "kind": "manual", "text": SRT_B}],
    },
    BV_H: {
        "title": TITLE_H,
        "inspect_duration": 180.0,
        "file_duration": FILE_DURATION_A,
        "video_height": 1080,
        "video_width": 1920,
        "heights": [1080, 720, 480, 360],
        "video_format_id": "30080",
        "video_size": 24998,
        "tier": "1080P 高清",
        "audio_id": "30280",
        "audio_kbps": 176,
        "audio_size": 20268,
        "video_sample": "A_red_720.mp4",
        "audio_m4a": "A_audio.m4a",
        "audio_mp3": "A_audio.mp3",
        "cover": "A_cover.png",
        "subtitle_tracks": [],
    },
    BV_S: {
        "title": TITLE_S,
        "inspect_duration": 90.0,
        "file_duration": FILE_DURATION_A,
        "video_height": 720,
        "video_width": 1280,
        "video_format_id": "30080",
        "video_size": 24998,
        "tier": "720P 准高清",
        "audio_id": "30280",
        "audio_kbps": 176,
        "audio_size": 20268,
        "video_sample": "A_red_720.mp4",
        "audio_m4a": "A_audio.m4a",
        "audio_mp3": "A_audio.mp3",
        "cover": "A_cover.png",
        "subtitle_tracks": [],
    },
}


# Tier labels for the four-height inspect-only sample (whitelisted B站 names).
HEIGHT_TIERS = {1080: "1080P 高清", 720: "720P 准高清", 480: "480P 标清", 360: "360P 流畅"}
