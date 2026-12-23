"""Offline tests for Batch F upstream-parity modules and helpers."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from link_downloader import (
    bilibili_tv_login,
    clip_download,
    core_update,
    fastdl_rank,
    fragfix,
    login_check,
    preview_worker,
    subtitle_helpers,
)


class _FakeProtector:
    def protect(self, data: bytes) -> bytes:
        return b"ENC:" + data[::-1]

    def unprotect(self, blob: bytes) -> bytes:
        if not blob.startswith(b"ENC:"):
            raise ValueError("corrupt")
        return blob[4:][::-1]


def _make_wheel(entries: dict[str, bytes], *, symlink: str | None = None) -> tuple[bytes, str]:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.create_system = 3
            info.external_attr = 0o120777 << 16
            zf.writestr(info, "target")
    blob = buf.getvalue()
    return blob, hashlib.sha256(blob).hexdigest()


class LoginCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        login_check.clear_cache()

    def test_key_of_and_aliases(self) -> None:
        self.assertEqual(login_check.key_of("https://xhslink.com/o/abc"), "xiaohongshu.com")
        self.assertEqual(login_check.key_of("https://b23.tv/xyz"), "bilibili.com")
        self.assertEqual(login_check.key_of("https://twitter.com/user/status/1"), "x.com")
        self.assertEqual(login_check.key_of("https://weixin.qq.com/sph/abc"), "tencent.com")
        self.assertEqual(login_check.main_domain("sub.example.co.uk"), "example.co.uk")

    def test_missing_or_expired_cookies(self) -> None:
        now = 1_700_000_000.0
        self.assertEqual(login_check.check("bilibili.com", [], now=lambda: now).state, login_check.NONE)
        self.assertEqual(
            login_check.check("bilibili.com", [], saved=True, now=lambda: now).state,
            login_check.BAD,
        )
        expired = [{"name": "SESSDATA", "value": "old", "domain": ".bilibili.com", "expires": now - 10}]
        self.assertEqual(login_check.check("bilibili.com", expired, now=lambda: now).state, login_check.NONE)
        self.assertEqual(
            login_check.check("bilibili.com", expired, saved=True, now=lambda: now).state,
            login_check.BAD,
        )

    def test_cache_and_redaction(self) -> None:
        calls = []
        now = [1000.0]
        cookies = [{"name": "SESSDATA", "value": "secret-val", "domain": ".bilibili.com", "expires": 999999.0}]

        def fetcher(url, _headers, _data):
            calls.append(url)
            return 200, json.dumps({"data": {"isLogin": True, "uname": "Alice", "vipStatus": 1}}), url

        logs = []
        first = login_check.check(
            "bilibili.com",
            cookies,
            fetcher=fetcher,
            log=lambda lvl, msg: logs.append((lvl, msg)),
            now=lambda: now[0],
            monotonic=lambda: now[0],
        )
        self.assertEqual(first.state, login_check.OK)
        self.assertIn("Alice", first.text)
        self.assertNotIn("Alice", first.safe_text())
        self.assertNotIn("secret-val", repr(first))
        self.assertNotIn("Alice", repr(first))
        self.assertTrue(all("Alice" not in msg and "secret-val" not in msg for _lvl, msg in logs))

        # Cached within TTL
        now[0] += 30
        second = login_check.check(
            "bilibili.com", cookies, fetcher=fetcher, now=lambda: now[0], monotonic=lambda: now[0]
        )
        self.assertEqual(second.state, login_check.OK)
        self.assertEqual(len(calls), 1)

        # Force bypasses cache
        login_check.check(
            "bilibili.com", cookies, force=True, fetcher=fetcher, now=lambda: now[0], monotonic=lambda: now[0]
        )
        self.assertEqual(len(calls), 2)

        # Changing cookie invalidates cache
        changed = [{"name": "SESSDATA", "value": "secret-val-2", "domain": ".bilibili.com", "expires": 999999.0}]
        login_check.check(
            "bilibili.com", changed, fetcher=fetcher, now=lambda: now[0], monotonic=lambda: now[0]
        )
        self.assertEqual(len(calls), 3)

    def test_x_unconfirmed_not_cached(self) -> None:
        cookies = [
            {"name": "auth_token", "value": "tok", "domain": ".x.com"},
            {"name": "ct0", "value": "csrf", "domain": ".x.com"},
        ]
        res = login_check.check(
            "x.com",
            cookies,
            fetcher=lambda u, _h, _d: (429, "{}", u),
            options={"x_bearer": "dummy-bearer"},
        )
        self.assertEqual(res.state, login_check.SAVED)
        self.assertFalse(res.offline)


class BilibiliTvLoginTests(unittest.TestCase):
    def test_credentials_validation_and_redaction(self) -> None:
        with self.assertRaises(bilibili_tv_login.TvLoginError):
            bilibili_tv_login.TvCredentials("", "sec")
        creds = bilibili_tv_login.TvCredentials("key-abc", "sec-xyz")
        self.assertNotIn("key-abc", repr(creds))
        self.assertNotIn("sec-xyz", repr(creds))

    def test_sign_params_deterministic(self) -> None:
        creds = bilibili_tv_login.TvCredentials("app1", "sec1")
        signed = bilibili_tv_login.sign_params({"auth_code": "code1"}, creds, ts=1700000000)
        expected = hashlib.md5(
            b"appkey=app1&auth_code=code1&local_id=0&ts=1700000000sec1"
        ).hexdigest()
        self.assertEqual(signed["sign"], expected)

    def test_full_qr_lifecycle_and_refresh_helpers(self) -> None:
        responses = [
            {"code": 0, "data": {"url": "https://passport.bilibili.com/h5-app/passport/login/scan?auth_code=secret123", "auth_code": "secret123"}},
            {"code": 86039, "message": "waiting"},
            {"code": 86090, "message": "scanned"},
            {
                "code": 0,
                "data": {
                    "refresh_token": "rt-999",
                    "expires_in": 180 * 86400,
                    "cookie_info": {
                        "cookies": [
                            {"name": "SESSDATA", "value": "sess-1", "expires": 2_000_000_000},
                            {"name": "bili_jct", "value": "jct-1", "expires": 2_000_000_000},
                            {"name": "evil", "value": "drop", "domain": "evil.example.com"},
                        ]
                    },
                },
            },
        ]

        class FakeTransport:
            def post_form(self, _url, _data, *, timeout=12.0):
                return responses.pop(0)

        with tempfile.TemporaryDirectory() as tmp:
            now = 1_800_000_000.0
            client = bilibili_tv_login.TvQrLoginClient(
                bilibili_tv_login.TvCredentials("k", "s"),
                transport=FakeTransport(),
                protector=_FakeProtector(),
                store_dir=tmp,
                clock=lambda: now,
            )
            qr = client.generate()
            self.assertNotIn("secret123", repr(qr))
            self.assertEqual(client.poll().state, bilibili_tv_login.WAITING)
            self.assertEqual(client.poll().state, bilibili_tv_login.SCANNED)
            self.assertEqual(client.poll().state, bilibili_tv_login.SUCCESS)

            loaded = bilibili_tv_login.load_session(tmp, protector=_FakeProtector())
            self.assertIsNotNone(loaded)
            self.assertEqual({c.name for c in loaded.cookies}, {"SESSDATA", "bili_jct"})
            self.assertNotIn("rt-999", repr(loaded))
            self.assertFalse(bilibili_tv_login.needs_refresh(loaded, now=now + 86400))
            self.assertTrue(bilibili_tv_login.needs_refresh(loaded, now=now + 175 * 86400))
            self.assertTrue(bilibili_tv_login.is_expired(loaded, now=now + 181 * 86400))

            # Tampered header returns None
            bin_path = Path(tmp) / bilibili_tv_login.SESSION_FILE
            bin_path.write_bytes(b"BAD!" + bin_path.read_bytes()[4:])
            self.assertIsNone(bilibili_tv_login.load_session(tmp, protector=_FakeProtector()))


class CoreUpdateTests(unittest.TestCase):
    def test_version_compare(self) -> None:
        self.assertGreater(
            core_update.parse_version_key("2026.12.19"),
            core_update.parse_version_key("2026.12.19.dev0"),
        )
        self.assertGreater(
            core_update.parse_version_key("2026.12.20"),
            core_update.parse_version_key("2026.12.19"),
        )

    def test_stage_promote_tamper_rollback_and_reset(self) -> None:
        v1_blob, v1_sha = _make_wheel({
            "yt_dlp/__init__.py": b"",
            "yt_dlp/version.py": b"__version__ = '2026.12.19'\n",
            "yt_dlp_ejs/__init__.py": b"",
        })
        v2_blob, v2_sha = _make_wheel({
            "yt_dlp/__init__.py": b"",
            "yt_dlp/version.py": b"__version__ = '2026.12.25'\n",
            "yt_dlp_ejs/__init__.py": b"",
        })
        with tempfile.TemporaryDirectory() as tmp:
            try:
                core_update.stage_from_wheels(tmp, [("v1.whl", v1_blob, v1_sha)])
                self.assertTrue(
                    core_update.install_override(tmp, bundled_version="2026.12.01", register_finder=False)
                )
                self.assertEqual(core_update.dir_version(Path(tmp) / "core_update"), "2026.12.19")

                core_update.stage_from_wheels(tmp, [("v2.whl", v2_blob, v2_sha)])
                self.assertTrue(
                    core_update.install_override(tmp, bundled_version="2026.12.01", register_finder=False)
                )
                self.assertEqual(core_update.dir_version(Path(tmp) / "core_update"), "2026.12.25")
                self.assertTrue((Path(tmp) / "core_update.prev").is_dir())

                # Tamper active override -> auto rollback to v1
                (Path(tmp) / "core_update" / "yt_dlp" / "version.py").write_text(
                    "__version__ = '9999.01.01'\n", encoding="utf-8"
                )
                self.assertTrue(
                    core_update.install_override(tmp, bundled_version="2026.12.01", register_finder=False)
                )
                self.assertEqual(core_update.dir_version(Path(tmp) / "core_update"), "2026.12.19")

                # Reset clears active override
                core_update.request_reset(tmp)
                self.assertFalse(
                    core_update.install_override(tmp, bundled_version="2026.12.01", register_finder=False)
                )
                self.assertFalse((Path(tmp) / "core_update").exists())

                # Override older than bundled is retired
                core_update.stage_from_wheels(tmp, [("v1.whl", v1_blob, v1_sha)])
                self.assertFalse(
                    core_update.install_override(tmp, bundled_version="2026.12.30", register_finder=False)
                )
            finally:
                core_update.remove_finder()

    def test_rejects_bad_sha_zip_slip_symlink_and_exe(self) -> None:
        good_blob, good_sha = _make_wheel({"yt_dlp/__init__.py": b"", "yt_dlp/version.py": b"__version__ = '2026.12.20'\n"})
        slip_blob, slip_sha = _make_wheel({"../evil.py": b"x"})
        exe_blob, exe_sha = _make_wheel({"yt_dlp/bad.exe": b"MZ"})
        auth_blob, auth_sha = _make_wheel({"other_pkg/__init__.py": b""})
        link_blob, link_sha = _make_wheel({"yt_dlp/__init__.py": b""}, symlink="yt_dlp/link.py")

        with tempfile.TemporaryDirectory() as tmp:
            for blob, sha in (
                (good_blob, "0" * 64),
                (good_blob, "bad-sha"),
                (slip_blob, slip_sha),
                (exe_blob, exe_sha),
                (auth_blob, auth_sha),
                (link_blob, link_sha),
            ):
                with self.assertRaises(core_update.UpdateError):
                    core_update.stage_from_wheels(tmp, [("bad.whl", blob, sha)])
            self.assertFalse((Path(tmp) / "core_update.next").exists())


class FragfixTests(unittest.TestCase):
    def test_state_skip_offline_and_limits(self) -> None:
        state = fragfix.FragState()
        state.seen("video", 100)
        state.done(("video", 2), url="https://example.com/2")

        # First failure records dead, retry round marks known
        for _ in range(fragfix.GONE_TRIES):
            action = state.refused(("video", 5), 404, retries=5)
        self.assertEqual(action, "stop")
        self.assertTrue(state.can_skip())

        state.next_round()
        self.assertEqual(state.failed(("video", 5), "ok", why="gone"), "skip")
        saved = state.dump()
        self.assertIsNotNone(saved)

        restored = fragfix.FragState()
        restored.load(saved)
        self.assertIn("1 小段", restored.note(duration=100))

        # Never skip first or last fragment
        state.next_round()
        state.dead[("video", 1)] = "gone"
        state.next_round()
        self.assertEqual(state.failed(("video", 1), "ok", why="gone"), "stop")

        # Down probe sets offline and stops skipping
        self.assertEqual(state.failed(("video", 10), "down", why="bad"), "stop")
        self.assertTrue(state.offline)

    def test_strip_id3_preserves_audio_and_ignores_clean_files(self) -> None:
        def id3_tag(payload: bytes) -> bytes:
            size = len(payload)
            enc = bytes([(size >> 21) & 0x7F, (size >> 14) & 0x7F, (size >> 7) & 0x7F, size & 0x7F])
            return b"ID3\x04\x00\x00" + enc + payload

        adts = b"\xff\xf1\x50\x80\x00\x1f\xfc" + b"audio-bytes"
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "packed.aac"
            p.write_bytes(id3_tag(b"meta1") + adts + id3_tag(b"meta2") + adts)
            removed = fragfix.strip_id3(p)
            self.assertEqual(removed, 2)
            self.assertEqual(p.read_bytes(), adts + adts)

            clean = Path(tmp) / "clean.aac"
            clean.write_bytes(adts)
            self.assertEqual(fragfix.strip_id3(clean), 0)
            self.assertEqual(clean.read_bytes(), adts)


class FastdlRankTests(unittest.TestCase):
    def test_ranks_fastest_and_uses_cache(self) -> None:
        import time

        urls = ["https://slow.example/a", "https://fast.example/a", "https://bad.example/a"]
        calls = []

        def opener(url, _headers):
            calls.append(url)
            if "bad" in url:
                raise OSError("boom")

            class Resp:
                def __init__(self, delay: float):
                    self.delay = delay
                    self.done = False

                def read(self, _n):
                    if self.done:
                        return b""
                    time.sleep(self.delay)
                    self.done = True
                    return b"x" * 65536

                def close(self):
                    pass

            return Resp(0.06 if "slow" in url else 0.002)

        known: dict[str, float] = {}
        ranked = fastdl_rank.rank_urls(urls, opener=opener, probe_bytes=65536, timeout=1.0, known=known)
        self.assertEqual(ranked[0], "https://fast.example/a")
        self.assertEqual(ranked[-1], "https://bad.example/a")

        # Cached hosts skip probing
        calls.clear()
        known["bad.example"] = 1.0
        cached = fastdl_rank.rank_urls(urls, opener=opener, known=known)
        self.assertEqual(calls, [])
        self.assertEqual(cached[0], "https://fast.example/a")


class SubtitleHelpersTests(unittest.TestCase):
    def test_zh_priority_and_orig_lang_fallback(self) -> None:
        self.assertEqual(subtitle_helpers.best_zh_sub(["zh-Hant", "ai-zh", "zh-CN"]), "zh-CN")
        self.assertEqual(subtitle_helpers.best_zh_sub(["zh-HK", "ai-zh"]), "ai-zh")
        info = {
            "subtitles": {"zh-Hant": [{}], "en": [{}], "ja": [{}]},
            "formats": [{"language": "en-US", "language_preference": 10}, {"language": "ja", "language_preference": 1}],
        }
        self.assertEqual(subtitle_helpers.orig_lang(info), "en")
        human, auto = subtitle_helpers.pick_subtitles(info, mode="zh_orig")
        self.assertEqual(human, ["zh-Hant", "en"])
        self.assertEqual(auto, [])

    def test_hls_discontinuity_vtt_alignment(self) -> None:
        playlist = (
            "#EXTM3U\n"
            "#EXTINF:10.0,\n"
            "intro.vtt\n"
            "#EXT-X-DISCONTINUITY\n"
            "#EXTINF:10.0,\n"
            "main.vtt\n"
        )
        segs = {
            "intro.vtt": "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nIntro line\n",
            "main.vtt": "WEBVTT\n\n00:00:02.000 --> 00:00:04.000\nMain line\n",
        }
        srt = subtitle_helpers.parse_hls_discontinuity_vtt(playlist, lambda u: segs[u], offset=True)
        self.assertIsNotNone(srt)
        self.assertIn("00:00:01,000 --> 00:00:03,000\nIntro line", srt)
        self.assertIn("00:00:12,000 --> 00:00:14,000\nMain line", srt)

        # Bails out on encrypted or X-TIMESTAMP-MAP
        enc = playlist.replace("#EXTM3U\n", "#EXTM3U\n#EXT-X-KEY:METHOD=AES-128\n")
        self.assertIsNone(subtitle_helpers.parse_hls_discontinuity_vtt(enc, lambda u: segs[u]))
        self.assertIsNone(
            subtitle_helpers.parse_hls_discontinuity_vtt(
                playlist, lambda u: "X-TIMESTAMP-MAP=LOCAL:00:00:00.000\n" + segs[u]
            )
        )


class ClipAndQualityHelpersTests(unittest.TestCase):
    def test_clip_precise_marker(self) -> None:
        r = {"start_ms": 1000, "end_ms": 5000}
        self.assertEqual(clip_download.file_label(r), "clip-00001000-00005000")
        self.assertEqual(clip_download.file_label(r, precise=True), "clip-00001000-00005000-precise")
        self.assertFalse(clip_download.name_label(r).endswith("精确"))
        self.assertTrue(clip_download.name_label(r, precise=True).endswith(" 精确"))

    def test_hls_audio_128k_estimate(self) -> None:
        info = {
            "duration": 100,
            "formats": [
                {"vcodec": "avc1", "acodec": "none", "height": 720, "filesize": 1_000_000},
                {"vcodec": "none", "acodec": "mp4a.40.2", "protocol": "m3u8_native"},
            ],
        }
        sizes = preview_worker.size_estimates(info)
        self.assertEqual(sizes["720"], 1_000_000 + 1_600_000)

        non_hls = {
            "duration": 100,
            "formats": [
                {"vcodec": "avc1", "acodec": "none", "height": 720, "filesize": 1_000_000},
                {"vcodec": "none", "acodec": "mp4a.40.2", "protocol": "https"},
            ],
        }
        self.assertNotIn("720", preview_worker.size_estimates(non_hls))


if __name__ == "__main__":
    unittest.main()
