"""Offline tests for the pan-only parity bridge (parity127 H1/H2/M2).

Covers the pure-Python module ``link_downloader.next_ui.pan_parity``:

* H1  guarded ``detect -> openShare`` flow: normal shares, MEGA keyless
  locator, pan123 canonical guard, PikPak locator, magnet/thunder/BTIH/local
  .torrent input, per-provider error wording, BT exposure confirmation,
  duplicate/stale reply protection.
* H2  engine scheduling settings: read-back on ready, nested
  ``{"settings": {...}}`` full-snapshot write, receipt verification, rollback
  on rejected / mismatched / unreadable write, coalescing and no-op.
* M2  separate pan/video persisted directories with legacy compatibility and
  storage-failure rollback.

Every engine is a scripted in-process stub; no network, no real engine, no
user data.  Run:

    QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m unittest tests.test_parity127_pan_bridge
"""
from __future__ import annotations

import copy
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from link_downloader import link_input, torrent_input  # noqa: E402
from link_downloader.next_ui import pan_parity  # noqa: E402
from link_downloader.next_ui.pan_parity import (  # noqa: E402
    PanDirectoryRouter,
    PanOpenFlow,
    PanSettingsBridge,
    match_share,
    normalize_changes,
    pan_download_dir,
    pan_error_text,
    params_from_settings,
    prepare_open,
    video_download_dir,
)

MAGNET = "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567"
BTIH = "0123456789abcdef0123456789abcdef01234567"
MEGA_KEY = __import__("base64").urlsafe_b64encode(bytes(range(32))).decode().rstrip("=")
# synthetic canonical base64url key, 43 chars, no padding (same shape as a real MEGA file key)
assert len(MEGA_KEY) == 43 and "=" not in MEGA_KEY
BAIDU = "https://pan.baidu.com/s/1abcDEF"
QUARK = "https://pan.quark.cn/s/abcdef123456"
PAN123 = "https://www.123pan.com/s/K2-def"


class StubEngine:
    """Scripted engine: handler(method, params, cb, rid) -> True if it will call back later."""

    def __init__(self, handler=None):
        self.online = True
        self.closing = False
        self.calls: list[tuple[str, dict]] = []
        self.cancelled: list[int] = []
        self.next_id = 0
        self.handler = handler

    def request(self, method, params=None, callback=None):
        self.next_id += 1
        rid = self.next_id
        p = copy.deepcopy(params or {})
        self.calls.append((method, p))
        if self.handler is None:
            if callback is not None:
                callback({}, "")
            return rid
        later = self.handler(method, p, callback, rid)
        return rid if later is not False else 0

    def cancel(self, request_id):
        self.cancelled.append(request_id)

    def methods(self):
        return [m for m, _ in self.calls]


def share_for(provider: str, url: str, **extra):
    base = {"provider": provider, "providerName": provider, "url": url, "id": "id1", "pwd": ""}
    base.update(extra)
    return base


class PrepareAndMatchTests(unittest.TestCase):
    def test_prepare_normal_shares(self):
        p, problem = prepare_open("baidu", BAIDU, " ab12 ")
        self.assertEqual(problem, "")
        self.assertEqual((p.provider, p.url, p.password), ("baidu", BAIDU, "ab12"))
        p, problem = prepare_open("quark", QUARK)
        self.assertEqual((p.provider, p.url, p.password), ("quark", QUARK, ""))
        # password boundary mirrors the controller's final boundary
        self.assertIn("32", prepare_open("baidu", BAIDU, "a" * 33)[1])
        self.assertIn("控制字符", prepare_open("quark", QUARK, "ab\x01cd")[1])

    def test_prepare_pan123_inline_code_and_canonical(self):
        p, problem = prepare_open("pan123", PAN123 + " 提取码: xy9z")
        self.assertEqual(problem, "")
        self.assertEqual(p.url, PAN123)
        self.assertEqual(p.password, "xy9z")
        # hand-typed code overrides the inline code
        p, _ = prepare_open("pan123", PAN123 + " 提取码: xy9z", "hand")
        self.assertEqual(p.password, "hand")
        # unsupported path shape fails closed
        _, problem = prepare_open("pan123", "https://www.123pan.com/s/K2-def/extra")
        self.assertIn("123", problem)

    def test_prepare_mega_keyless_locator_and_key_separation(self):
        p, problem = prepare_open("mega", "https://mega.nz/file/abcdefgh#" + MEGA_KEY)
        self.assertEqual(problem, "")
        # detect only gets the canonical keyless locator; the key travels as pwd
        self.assertEqual(p.url, "https://mega.nz/file/abcdefgh")
        self.assertEqual(p.password, MEGA_KEY)
        # a typed key overrides; a "#"-prefixed key is normalized
        p, _ = prepare_open("mega", "https://mega.nz/file/abcdefgh", " #" + MEGA_KEY)
        self.assertEqual(p.password, MEGA_KEY)
        # keyless share waits for a key
        p, problem = prepare_open("mega", "https://mega.nz/folder/abcdefgh")
        self.assertEqual((problem, p.url, p.password), ("", "https://mega.nz/folder/abcdefgh", ""))
        # invalid key shape is rejected without echoing it
        _, problem = prepare_open("mega", "https://mega.nz/file/abcdefgh", "bad key!")
        self.assertIn("Mega 密钥格式无效", problem)
        self.assertNotIn("bad key!", problem)

    def test_prepare_pikpak_and_torrent_inputs(self):
        p, problem = prepare_open("pikpak", "https://mypikpak.com/s/abc123")
        self.assertEqual((problem, p.url), ("", "https://mypikpak.com/s/abc123"))
        self.assertIn("PikPak", prepare_open("pikpak", "https://mypikpak.com/s/abc123?pwd=1")[1])
        # magnet, 40-char BTIH and thunder:// normalize to a magnet
        for text in (MAGNET, BTIH):
            p, problem = prepare_open("torrent", text)
            self.assertEqual(problem, "")
            self.assertEqual(p.url, MAGNET)
            self.assertEqual(p.candidate[0], "magnet")
        thunder = "thunder://" + __import__("base64").b64encode(("AA" + MAGNET + "ZZ").encode()).decode()
        p, problem = prepare_open("torrent", thunder)
        self.assertEqual((problem, p.url), ("", MAGNET))
        # pure v2 / private / garbage are refused with fixed wording
        v2 = "magnet:?xt=urn:btmh:1220" + "00" * 32
        self.assertEqual(prepare_open("torrent", v2)[1], torrent_input.V2)
        self.assertEqual(prepare_open("torrent", "magnet:?xt=bad")[1], torrent_input.BAD_MAGNET)
        self.assertEqual(prepare_open("torrent", "not a torrent")[1],
                         "请粘贴磁力链接、40 位 BTIH 或选择本地 .torrent 文件。")
        # local v1 torrent file passes its identity through
        data = b"x" * 400
        import hashlib

        def enc(v):
            if isinstance(v, int):
                return b"i%de" % v
            if isinstance(v, bytes):
                return b"%d:%s" % (len(v), v)
            return b"d" + b"".join(enc(k) + enc(v[k]) for k in sorted(v)) + b"e"

        info = {b"name": b"a.bin", b"piece length": 16384,
                b"pieces": hashlib.sha1(data).digest(), b"length": len(data)}
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "t.torrent"
            path.write_bytes(enc({b"info": info}))
            p, problem = prepare_open("torrent", str(path))
            self.assertEqual((problem, p.url, p.candidate[0]), ("", str(path), "file"))
            self.assertEqual(p.candidate[2], hashlib.sha256(path.read_bytes()).digest())

    def test_match_share_guards(self):
        # torrent: share must be the exact echo of the candidate
        _, problem = prepare_open("torrent", MAGNET)
        prepared, _ = prepare_open("torrent", MAGNET)
        good = {"shares": [share_for("torrent", MAGNET, id=BTIH, extra={"kind": "magnet"})]}
        link, problem = match_share("torrent", prepared.url, good, prepared.candidate)
        self.assertEqual(problem, "")
        self.assertEqual(link["provider"], "torrent")
        # wrong provider echo
        bad = {"shares": [share_for("baidu", MAGNET, extra={"kind": "magnet"})]}
        self.assertIn("种子识别失败", match_share("torrent", prepared.url, bad, prepared.candidate)[1])
        # two shares (never filters down to one)
        two = {"shares": good["shares"] + [share_for("baidu", BAIDU)]}
        self.assertIn("种子识别失败", match_share("torrent", prepared.url, two, prepared.candidate)[1])

        # MEGA: only the exact keyless echo of the locator is accepted
        p, _ = prepare_open("mega", "https://mega.nz/file/abcdefgh#" + MEGA_KEY)
        echo = {"shares": [{"provider": "mega", "url": p.url, "id": "abcdefgh", "pwd": "",
                            "extra": {"kind": "file", "sub": "", "key": ""}}]}
        link, problem = match_share("mega", p.url, echo, p.candidate)
        self.assertEqual((problem, link["url"]), ("", p.url))
        with_key = {"shares": [dict(echo["shares"][0], extra={"kind": "file", "sub": "", "key": MEGA_KEY})]}
        self.assertIn("不一致", match_share("mega", p.url, with_key, p.candidate)[1])
        self.assertIn("不一致", match_share("mega", p.url, {"shares": []}, p.candidate)[1])
        self.assertIn("不一致", match_share("mega", p.url, {"shares": echo["shares"] * 2}, p.candidate)[1])

        # pan123: detected id must equal the canonical validated id
        p, _ = prepare_open("pan123", PAN123)
        ok = {"shares": [share_for("pan123", PAN123, id="K2-def")]}
        self.assertEqual(match_share("pan123", p.url, ok, p.candidate)[1], "")
        wrong = {"shares": [share_for("pan123", "https://www.123pan.com/s/K2-def", id="other")]}
        self.assertIn("123", match_share("pan123", p.url, wrong, p.candidate)[1])

        # normal shares: exactly one, right provider, no unexpected pwd
        ok = {"shares": [share_for("baidu", BAIDU)]}
        link, problem = match_share("baidu", BAIDU, ok)
        self.assertEqual((problem, link["url"]), ("", BAIDU))
        self.assertIn("一次请粘贴一条", match_share("baidu", BAIDU, {"shares": ok["shares"] * 2})[1])
        self.assertIn("没有找到", match_share("baidu", BAIDU, {"shares": []})[1])
        self.assertIn("不一致", match_share("baidu", BAIDU, {"shares": [share_for("quark", BAIDU)]})[1])
        self.assertIn("不一致", match_share("baidu", BAIDU, {"shares": [share_for("baidu", BAIDU, pwd="x")]})[1])

    def test_error_text_torrent_branch_and_pan_delegation(self):
        # H1: a raw magnet rejection is no longer the generic fallback
        raw = "不认识的种子链接：magnet:?xt=urn:btih:0123"
        text = pan_error_text(raw, "打开分享失败。", provider="torrent")
        self.assertIn("种子链接未被引擎识别", text)
        self.assertNotIn("magnet:?", text)
        self.assertIn("缺少种子特征码", pan_error_text("磁力链接里没有种子的特征码（xt=urn:btih:…）", "打开分享失败。", provider="torrent"))
        self.assertIn("已取消", pan_error_text("已取消", "", provider="torrent"))
        # pan wording unchanged (delegated to pan_engine.error_text)
        from link_downloader import pan_engine
        self.assertEqual(pan_error_text("提取码错误", "打开分享失败。", provider="baidu"),
                         pan_engine.error_text("提取码错误", "打开分享失败。", provider="baidu"))
        self.assertEqual(pan_error_text("分享不存在", "", provider="quark"), "分享已取消或过期，请换一条链接。")


class PanOpenFlowTests(unittest.TestCase):
    def test_normal_share_runs_detect_then_openShare_with_detected_object(self):
        def handler(method, params, cb, rid):
            if method == "detect":
                cb({"shares": [share_for("baidu", BAIDU, id="1abcDEF")]}, "")
            elif method == "openShare":
                cb({"sessionId": "S1", "title": "资料", "entries": [{"id": "f1", "name": "a.bin", "isDir": False}]}, "")
            return False

        eng = StubEngine(handler)
        flow = PanOpenFlow(eng)
        out = []
        result = flow.open("baidu", BAIDU, "ab12", callback=lambda r, e, i: out.append((r, e, i)))
        self.assertEqual(result.status, "opening")
        self.assertEqual(eng.methods(), ["detect", "openShare"])
        self.assertEqual(eng.calls[0][1], {"text": BAIDU})
        link = eng.calls[1][1]["link"]
        self.assertEqual(link["provider"], "baidu")
        self.assertEqual(link["id"], "1abcDEF")
        self.assertEqual(eng.calls[1][1]["pwd"], "ab12")
        self.assertEqual(len(out), 1)
        r, e, info = out[0]
        self.assertEqual((e, r["sessionId"], info["stage"], info["canonical_url"]), ("", "S1", "openShare", BAIDU))
        self.assertTrue(info["mapped"])
        self.assertFalse(flow.opening)

    def test_mega_detect_gets_locator_only_and_open_receives_key_as_pwd(self):
        locator = "https://mega.nz/file/abcdefgh"
        seen = {}

        def handler(method, params, cb, rid):
            seen[method] = copy.deepcopy(params)
            if method == "detect":
                cb({"shares": [{"provider": "mega", "providerName": "Mega", "url": locator, "id": "abcdefgh",
                                "pwd": "", "extra": {"kind": "file", "sub": "", "key": ""}}]}, "")
            else:
                cb({"sessionId": "M1", "title": "mega", "entries": []}, "")
            return False

        eng = StubEngine(handler)
        flow = PanOpenFlow(eng)
        out = []
        flow.open("mega", "https://mega.nz/file/abcdefgh#" + MEGA_KEY, callback=lambda r, e, i: out.append((r, e, i)))
        self.assertEqual(seen["detect"], {"text": locator})
        self.assertNotIn(MEGA_KEY, str(seen["detect"]))
        self.assertEqual(seen["openShare"]["pwd"], MEGA_KEY)
        self.assertEqual(seen["openShare"]["link"]["url"], locator)
        # empty entries with a session is a valid success
        self.assertEqual(out[0][0]["sessionId"], "M1")
        self.assertEqual(out[0][1], "")

    def test_need_password_wording_for_mega_and_pan(self):
        def handler(method, params, cb, rid):
            if method == "detect":
                cb({"shares": [{"provider": "mega", "url": "https://mega.nz/file/abcdefgh", "id": "abcdefgh",
                                "pwd": "", "extra": {"kind": "file", "sub": "", "key": ""}}]}, "")
            else:
                cb({"sessionId": "", "entries": [], "needPassword": True,
                    "passwordLabel": "解密密钥", "wrongPassword": False}, "")
            return False

        flow = PanOpenFlow(StubEngine(handler))
        out = []
        flow.open("mega", "https://mega.nz/file/abcdefgh", from_history=True,
                  callback=lambda r, e, i: out.append((r, e, i)))
        self.assertEqual(out[0][0], None)
        self.assertIn("该记录不含解密密钥", out[0][1])

        def baidu_need(method, params, cb, rid):
            if method == "detect":
                cb({"shares": [share_for("baidu", BAIDU, id="1abcDEF")]}, "")
            else:
                cb({"sessionId": "", "entries": [], "needPassword": True, "wrongPassword": True}, "")
            return False

        flow = PanOpenFlow(StubEngine(baidu_need))
        out2 = []
        flow.open("baidu", BAIDU, "x", callback=lambda r, e, i: out2.append((r, e, i)))
        self.assertIn("提取码不正确", out2[0][1])

    def test_detect_error_becomes_fixed_wording(self):
        def handler(method, params, cb, rid):
            if method == "detect":
                cb(None, "不认识的种子链接：magnet:?xt=bad")
            return False

        # bypass prepare's candidate guard by feeding a magnet-looking share of another provider
        def handler2(method, params, cb, rid):
            cb(None, "不认识的种子链接：magnet:?xt=bad")
            return False

        flow = PanOpenFlow(StubEngine(handler2))
        out = []
        flow.open("baidu", BAIDU, callback=lambda r, e, i: out.append((r, e, i)))
        self.assertIn("种子链接未被引擎识别", out[0][1])
        self.assertEqual([m for m, _ in flow.engine.calls], ["detect"])

    def test_torrent_requires_confirmation_and_duplicate_requests_reuse_it(self):
        def handler(method, params, cb, rid):
            if method == "detect":
                cb({"shares": [share_for("torrent", MAGNET, id=BTIH, extra={"kind": "magnet"})]}, "")
            elif method == "openShare":
                cb({"sessionId": "T1", "title": "t", "entries": [{"id": "f:0", "name": "a.bin", "isDir": False}]}, "")
            return False

        eng = StubEngine(handler)
        flow = PanOpenFlow(eng)
        out1, out2 = [], []
        first = flow.open("torrent", MAGNET, callback=lambda r, e, i: out1.append((r, e, i)))
        self.assertEqual(first.status, "confirm_required")
        self.assertEqual(eng.calls, [])            # nothing sent before consent
        self.assertTrue(flow.awaiting_confirmation)
        self.assertEqual(flow.confirmation["label"], "BT 磁力链接")
        self.assertIn("暴露网络地址", flow.confirmation["text"])
        self.assertNotIn(BTIH, repr(flow.confirmation))
        # repeating the same magnet while confirmation is pending: no new attempt, no engine call
        again = flow.open("torrent", MAGNET, callback=lambda r, e, i: out2.append((r, e, i)))
        self.assertEqual((again.status, again.token), ("already_opening", first.token))
        self.assertEqual(eng.calls, [])
        self.assertTrue(flow.confirm(first.token))
        self.assertEqual(eng.methods(), ["detect", "openShare"])
        self.assertEqual(eng.calls[1][1]["link"]["extra"], {"kind": "magnet"})
        self.assertEqual(eng.calls[1][1]["pwd"], "")
        self.assertEqual([x[0]["sessionId"] for x in out1], ["T1"])
        self.assertEqual([x[0]["sessionId"] for x in out2], ["T1"])
        # confirming the same token twice is a no-op (no second open)
        self.assertFalse(flow.confirm(first.token))
        self.assertEqual(len(eng.calls), 2)

    def test_torrent_duplicate_while_opening_and_different_share_supersedes(self):
        pending = {}

        def handler(method, params, cb, rid):
            pending[method] = (cb, params)
            return True   # replies later

        eng = StubEngine(handler)
        flow = PanOpenFlow(eng)
        out_a, out_b = [], []
        a = flow.open("torrent", MAGNET, confirmed=True, callback=lambda r, e, i: out_a.append((r, e, i)))
        self.assertEqual(a.status, "opening")
        self.assertEqual(eng.methods(), ["detect"])
        self.assertTrue(flow.opening)
        # duplicate of the same in-flight request: no second detect
        dup = flow.open("torrent", MAGNET, confirmed=True, callback=lambda r, e, i: out_b.append((r, e, i)))
        self.assertEqual(dup.status, "already_opening")
        self.assertEqual(eng.methods(), ["detect"])
        det_cb, _ = pending["detect"]
        det_cb({"shares": [share_for("torrent", MAGNET, id=BTIH, extra={"kind": "magnet"})]}, "")
        self.assertEqual(eng.methods(), ["detect", "openShare"])
        open_rid = eng.next_id
        # a different share supersedes: the in-flight openShare is cancelled at the engine
        b = flow.open("baidu", BAIDU)
        self.assertEqual((b.status, b.token > a.token), ("opening", True))
        self.assertIn(open_rid, eng.cancelled)
        self.assertEqual(eng.methods(), ["detect", "openShare", "detect"])
        # late reply of the superseded torrent open is ignored
        open_cb, _ = pending["openShare"]
        open_cb({"sessionId": "OLD", "title": "old", "entries": []}, "")
        self.assertTrue(all(x[0] is None for x in out_a + out_b))
        self.assertEqual(out_a + out_b, [])

    def test_stale_detect_reply_of_superseded_share_is_ignored(self):
        pending = []

        def handler(method, params, cb, rid):
            pending.append((method, params, cb))
            return True

        eng = StubEngine(handler)
        flow = PanOpenFlow(eng)
        out_a, out_b = [], []
        flow.open("baidu", BAIDU, callback=lambda r, e, i: out_a.append((r, e, i)))
        flow.open("quark", QUARK, callback=lambda r, e, i: out_b.append((r, e, i)))
        self.assertEqual([p["text"] for m, p, _ in pending if m == "detect"], [BAIDU, QUARK])
        # reply order reversed: quark first, then the stale baidu detect reply
        quark_cb = pending[1][2]
        quark_cb({"shares": [share_for("quark", QUARK)]}, "")
        baidu_cb = pending[0][2]
        baidu_cb({"shares": [share_for("baidu", BAIDU)]}, "")
        opens = [p for m, p in eng.calls if m == "openShare"]
        self.assertEqual(len(opens), 1)
        self.assertEqual(opens[0]["link"]["provider"], "quark")
        self.assertEqual(len(out_b), 0)
        self.assertEqual(out_a, [])

    def test_synchronous_engine_callback_end_to_end_and_unavailable(self):
        class SyncEngine:
            def __init__(self, online=True):
                self.online = online
                self.closing = False
                self.calls = []

            def request(self, method, params=None, callback=None):
                self.calls.append((method, params))
                if method == "detect":
                    callback({"shares": [share_for("baidu", BAIDU)]}, "")
                else:
                    callback({"sessionId": "SYNC", "title": "s", "entries": []}, "")
                return 1

        eng = SyncEngine()
        flow = PanOpenFlow(eng)
        out = []
        res = flow.open("baidu", BAIDU, callback=lambda r, e, i: out.append((r, e, i)))
        self.assertEqual(res.status, "opening")
        self.assertFalse(flow.opening)
        self.assertEqual([m for m, _ in eng.calls], ["detect", "openShare"])
        self.assertEqual(out[0][0]["sessionId"], "SYNC")

        off = SyncEngine(online=False)
        flow2 = PanOpenFlow(off)
        out2 = []
        res2 = flow2.open("baidu", BAIDU, callback=lambda r, e, i: out2.append((r, e, i)))
        self.assertEqual(res2.status, "error")
        self.assertIn("尚未就绪", res2.message)
        self.assertEqual(off.calls, [])
        self.assertEqual(len(out2), 1)

    def test_prepare_error_calls_back_once_and_sends_nothing(self):
        eng = StubEngine(None)
        flow = PanOpenFlow(eng)
        out = []
        res = flow.open("mega", "https://mega.nz/file/abcdefgh", "bad key!", callback=lambda r, e, i: out.append((r, e, i)))
        self.assertEqual(res.status, "error")
        self.assertEqual(eng.calls, [])
        self.assertEqual(len(out), 1)
        self.assertIn("Mega 密钥格式无效", out[0][1])
        self.assertEqual(out[0][2]["stage"], "prepare")

    def test_dismiss_confirmation_sends_nothing(self):
        eng = StubEngine(None)
        flow = PanOpenFlow(eng)
        res = flow.open("torrent", MAGNET)
        self.assertEqual(res.status, "confirm_required")
        self.assertTrue(flow.dismiss_confirmation(res.token))
        self.assertFalse(flow.confirmation)
        self.assertFalse(flow.confirm(res.token))
        self.assertEqual(eng.calls, [])

    def test_cancel_supersedes_confirm_and_inflight(self):
        eng = StubEngine(lambda m, p, cb, r: True)
        flow = PanOpenFlow(eng)
        flow.open("torrent", MAGNET)
        self.assertTrue(flow.cancel())
        self.assertFalse(flow.confirmation)
        self.assertFalse(flow.cancel())
        flow.open("torrent", MAGNET, confirmed=True)
        self.assertEqual(eng.methods(), ["detect"])
        self.assertTrue(flow.cancel())
        self.assertFalse(flow.opening)

    def test_late_reply_after_cancel_is_ignored(self):
        pending = []

        def handler(method, params, cb, rid):
            pending.append((method, params, cb))
            return True

        eng = StubEngine(handler)
        flow = PanOpenFlow(eng)
        out = []
        flow.open("baidu", BAIDU, callback=lambda r, e, i: out.append((r, e, i)))
        self.assertEqual(eng.methods(), ["detect"])
        pending[0][2]({"shares": [share_for("baidu", BAIDU)]}, "")
        self.assertEqual(eng.methods(), ["detect", "openShare"])
        open_rid = eng.next_id
        self.assertTrue(flow.cancel())
        self.assertIn(open_rid, eng.cancelled)
        # the cancelled open answers late: nothing may reach the caller
        pending[1][2]({"sessionId": "LATE", "title": "late", "entries": []}, "")
        self.assertEqual(out, [])
        self.assertFalse(flow.opening)
        self.assertFalse(flow.confirmation)

    def test_detect_result_missing_fields_is_rejected_before_openShare(self):
        def handler(method, params, cb, rid):
            if method == "detect":
                if params["text"] == BAIDU:
                    cb({"shares": [{"provider": "baidu"}]}, "")
                else:
                    cb({}, "")
            return False

        flow = PanOpenFlow(StubEngine(handler))
        out = []
        res = flow.open("baidu", BAIDU, callback=lambda r, e, i: out.append((r, e, i)))
        self.assertEqual(res.status, "opening")
        self.assertEqual([m for m, _ in flow.engine.calls], ["detect"])
        self.assertEqual(out[0][0], None)
        self.assertTrue(out[0][1])
        self.assertEqual(out[0][2]["stage"], "detect")

        flow2 = PanOpenFlow(StubEngine(handler))
        out2 = []
        flow2.open("quark", QUARK, callback=lambda r, e, i: out2.append((r, e, i)))
        self.assertEqual([m for m, _ in flow2.engine.calls], ["detect"])
        self.assertIn("没有找到可用的网盘分享", out2[0][1])

    def test_password_in_title_flag_never_carries_the_secret(self):
        secret = "z9x8"

        def handler(method, params, cb, rid):
            if method == "detect":
                cb({"shares": [share_for("baidu", BAIDU)]}, "")
            else:
                cb({"sessionId": "S1", "title": "资料 " + secret, "entries": []}, "")
            return False

        flow = PanOpenFlow(StubEngine(handler))
        out = []
        flow.open("baidu", BAIDU, secret, callback=lambda r, e, i: out.append((r, e, i)))
        info = out[0][2]
        self.assertTrue(info["password_in_title"])
        self.assertNotIn(secret, repr(info))

        def plain(method, params, cb, rid):
            if method == "detect":
                cb({"shares": [share_for("baidu", BAIDU)]}, "")
            else:
                cb({"sessionId": "S2", "title": "资料", "entries": []}, "")
            return False

        flow2 = PanOpenFlow(StubEngine(plain))
        out2 = []
        flow2.open("baidu", BAIDU, secret, callback=lambda r, e, i: out2.append((r, e, i)))
        self.assertFalse(out2[0][2]["password_in_title"])


BASE_SETTINGS = {
    "downloadDir": "D:/downloads",
    "maxConcurrent": 3,
    "connsPerTask": 8,
    "speedLimitKB": 0,
    "maxAutoRetries": 3,
    "proxy": "",
    "clipboardWatch": True,
    "closeAction": "",
    "theme": "",
}


class FakeSettingsEngine:
    """Simulated pan-engine settings state; mirrors the pinned engine's decode behaviour."""

    def __init__(self, initial=None):
        self.settings = copy.deepcopy(initial or BASE_SETTINGS)
        self.calls: list[tuple[str, dict]] = []
        self.online = True
        self.closing = False
        self.fail_save: str = ""
        self.fail_get: str = ""
        self.corrupt_readback: dict | None = None
        self.reject_envelope = True
        self.drop_save_reply = False

    def request(self, method, params=None, callback=None):
        params = copy.deepcopy(params or {})
        self.calls.append((method, params))
        if method == "getSettings":
            if callback:
                if self.fail_get:
                    callback(None, self.fail_get)
                elif self.corrupt_readback is not None:
                    callback(copy.deepcopy(self.corrupt_readback), "")
                else:
                    callback(copy.deepcopy(self.settings), "")
        elif method == "saveSettings":
            if self.reject_envelope and not isinstance(params.get("settings"), dict):
                if callback:
                    callback(None, "缺少设置")
            elif self.fail_save:
                if callback:
                    callback(None, self.fail_save)
            else:
                # decode inner object over zero values, exactly like the engine
                fresh = {"downloadDir": self.settings.get("downloadDir", ""), "maxConcurrent": 0,
                         "connsPerTask": 0, "speedLimitKB": 0, "maxAutoRetries": 0, "proxy": "",
                         "clipboardWatch": False, "closeAction": "", "theme": ""}
                fresh.update(params["settings"])
                self.settings = fresh
                if callback and not self.drop_save_reply:
                    callback(copy.deepcopy(fresh), "")
        return len(self.calls)


def run_sync(bridge: PanSettingsBridge, action):
    """Drive one bridge operation that resolves synchronously; return its callback args."""
    out = []
    action(lambda *a: out.append(a))
    return out


class PanSettingsBridgeTests(unittest.TestCase):
    def test_refresh_reads_engine_values(self):
        eng = FakeSettingsEngine()
        bridge = PanSettingsBridge(eng)
        out = run_sync(bridge, lambda cb: bridge.refresh(cb))
        self.assertEqual(out[0][1], "")
        self.assertEqual(out[0][0]["maxConcurrent"], 3)
        self.assertTrue(valid(bridge.settings))
        self.assertEqual(eng.calls[0][0], "getSettings")
        self.assertEqual(params_from_settings(out[0][0]),
                         {"engineMaxConcurrent": 3, "engineSpeedLimitKB": 0, "engineMaxAutoRetries": 3})

    def test_nested_write_keeps_unrelated_fields_and_reads_back(self):
        eng = FakeSettingsEngine()
        bridge = PanSettingsBridge(eng)
        bridge.refresh()
        out = run_sync(bridge, lambda cb: bridge.apply({"engineMaxConcurrent": 7, "engineSpeedLimitKB": 512}, cb))
        self.assertEqual(out[0][1], "")
        saved = out[0][0]
        self.assertEqual((saved["maxConcurrent"], saved["speedLimitKB"], saved["maxAutoRetries"]), (7, 512, 3))
        # unrelated engine fields survive because the whole snapshot was sent
        self.assertEqual(saved["connsPerTask"], 8)
        self.assertTrue(saved["clipboardWatch"])
        self.assertEqual(saved["downloadDir"], "D:/downloads")
        save_call = next(p for m, p in eng.calls if m == "saveSettings")
        self.assertEqual(set(save_call), {"settings"})
        self.assertEqual(bridge.last_receipt["before"]["maxConcurrent"], 3)
        self.assertEqual(bridge.last_receipt["after"]["maxConcurrent"], 7)
        self.assertTrue(bridge.last_receipt["verified"])
        self.assertFalse(bridge.last_receipt["rolled_back"])
        self.assertEqual([m for m, _ in eng.calls], ["getSettings", "getSettings", "saveSettings", "getSettings"])

    def test_rejected_write_reports_failure_and_keeps_confirmed_state(self):
        eng = FakeSettingsEngine()
        eng.fail_save = "磁盘只读"
        bridge = PanSettingsBridge(eng)
        bridge.refresh()
        out = run_sync(bridge, lambda cb: bridge.apply({"engineMaxConcurrent": 9}, cb))
        self.assertIsNone(out[0][0])
        self.assertIn("失败", out[0][1])
        self.assertEqual(eng.settings["maxConcurrent"], 3)
        self.assertEqual(bridge.settings["maxConcurrent"], 3)
        self.assertEqual(bridge.status, "error")
        self.assertFalse(bridge.last_receipt["verified"])
        self.assertFalse(bridge.last_receipt["rolled_back"])

    def test_readback_mismatch_rolls_back_to_original_snapshot(self):
        eng = FakeSettingsEngine()
        # engine accepts save but drops our change on the read-back
        orig_request = eng.request

        def lying_request(method, params=None, callback=None):
            if method == "saveSettings":
                eng.calls.append((method, copy.deepcopy(params)))
                if callback:
                    callback(copy.deepcopy(BASE_SETTINGS), "")
                return len(eng.calls)
            return orig_request(method, params, callback)

        eng.request = lying_request
        bridge = PanSettingsBridge(eng)
        bridge.refresh()
        out = run_sync(bridge, lambda cb: bridge.apply({"engineMaxConcurrent": 9}, cb))
        self.assertIsNone(out[0][0])
        self.assertIn("读回与请求不一致", out[0][1])
        self.assertIn("已恢复原设置", out[0][1])
        saves = [p["settings"] for m, p in eng.calls if m == "saveSettings"]
        self.assertEqual(len(saves), 2)                    # write + rollback write
        self.assertEqual(saves[0]["maxConcurrent"], 9)     # requested
        self.assertEqual(saves[1]["maxConcurrent"], 3)     # original restored
        self.assertEqual(saves[1]["connsPerTask"], 8)      # full snapshot restored
        self.assertTrue(bridge.last_receipt["rolled_back"])
        self.assertFalse(bridge.last_receipt["verified"])
        self.assertEqual(bridge.settings["maxConcurrent"], 3)

    def test_readback_error_after_save_triggers_rollback(self):
        eng = FakeSettingsEngine()
        reads = {"n": 0}
        orig_request = eng.request

        def request(method, params=None, callback=None):
            if method == "getSettings":
                reads["n"] += 1
                if reads["n"] == 3:          # the verify read after save fails
                    eng.calls.append((method, copy.deepcopy(params or {})))
                    if callback:
                        callback(None, "timeout")
                    return len(eng.calls)
            return orig_request(method, params, callback)

        eng.request = request
        bridge = PanSettingsBridge(eng)
        bridge.refresh()                      # read 1
        out = run_sync(bridge, lambda cb: bridge.apply({"engineMaxAutoRetries": 1}, cb))
        self.assertIsNone(out[0][0])
        self.assertIn("无法读回", out[0][1])
        self.assertIn("已恢复原设置", out[0][1])
        self.assertEqual(eng.settings["maxAutoRetries"], 3)
        self.assertTrue(bridge.last_receipt["rolled_back"])

    def test_rollback_failure_is_reported_explicitly(self):
        eng = FakeSettingsEngine()
        state = {"saves": 0}
        orig_request = eng.request

        def request(method, params=None, callback=None):
            if method == "saveSettings":
                state["saves"] += 1
                if state["saves"] == 2:      # rollback save fails
                    eng.calls.append((method, copy.deepcopy(params or {})))
                    if callback:
                        callback(None, "引擎错误")
                    return len(eng.calls)
            return orig_request(method, params, callback)

        eng.request = request
        eng.corrupt_readback = dict(BASE_SETTINGS, maxConcurrent=9)   # mismatch -> rollback
        bridge = PanSettingsBridge(eng)
        bridge.settings = copy.deepcopy(BASE_SETTINGS)
        bridge.status = "ready"
        out = run_sync(bridge, lambda cb: bridge.apply({"engineMaxConcurrent": 8}, cb))
        self.assertIsNone(out[0][0])
        self.assertIn("恢复原设置失败", out[0][1])
        self.assertIsNone(bridge.settings)
        self.assertFalse(bridge.last_receipt["rolled_back"])

    def test_invalid_values_rejected_before_any_engine_call(self):
        eng = FakeSettingsEngine()
        bridge = PanSettingsBridge(eng)
        for bad in ({"engineMaxConcurrent": 0}, {"engineMaxConcurrent": 21}, {"engineSpeedLimitKB": -1},
                    {"engineMaxAutoRetries": 21}, {"engineMaxConcurrent": "7"}, {"engineMaxConcurrent": True},
                    {"unknownKey": 1}, {"engineMaxConcurrent": 4, "maxConcurrent": 5}):
            out = run_sync(bridge, lambda cb, b=bad: bridge.apply(b, cb))
            self.assertIsNone(out[0][0], bad)
            self.assertTrue(out[0][1], bad)
        self.assertEqual(eng.calls, [])
        self.assertEqual(normalize_changes({"engineMaxConcurrent": 3}), ({"maxConcurrent": 3}, "", ""))
        self.assertEqual(normalize_changes({})[0], {})

    def test_noop_apply_when_already_at_requested_value(self):
        eng = FakeSettingsEngine()
        bridge = PanSettingsBridge(eng)
        bridge.refresh()
        eng.calls.clear()
        out = run_sync(bridge, lambda cb: bridge.apply({"engineMaxConcurrent": 3}, cb))
        self.assertEqual(out[0][1], "")
        self.assertEqual(eng.calls, [])
        self.assertTrue(bridge.last_receipt["unchanged"])

    def test_identical_concurrent_writes_coalesce_and_conflicting_rejected(self):
        pending = []

        def handler(method, params, cb, rid):
            pending.append((method, params, cb))
            return True

        eng = StubEngine(handler)
        bridge = PanSettingsBridge(eng)
        bridge.settings = None
        first, second, third = [], [], []
        self.assertTrue(bridge.apply({"engineMaxConcurrent": 7}, lambda *a: first.append(a)))
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0][0], "getSettings")
        # identical write while in flight joins it: no second engine call
        self.assertTrue(bridge.apply({"maxConcurrent": 7}, lambda *a: second.append(a)))
        self.assertEqual(len(pending), 1)
        # conflicting write while in flight is rejected with a readable message
        self.assertFalse(bridge.apply({"engineMaxConcurrent": 8}, lambda *a: third.append(a)))
        self.assertIn("正在保存", third[0][1])
        # drive the phases
        pending[0][2](copy.deepcopy(BASE_SETTINGS), "")             # snapshot
        self.assertEqual(pending[1][0], "saveSettings")
        self.assertEqual(pending[1][1], {"settings": dict(BASE_SETTINGS, maxConcurrent=7)})
        pending[1][2](dict(BASE_SETTINGS, maxConcurrent=7), "")     # saved
        self.assertEqual(pending[2][0], "getSettings")
        pending[2][2](dict(BASE_SETTINGS, maxConcurrent=7), "")     # verified
        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)
        self.assertEqual(first[0][0]["maxConcurrent"], 7)
        self.assertEqual(second[0][0]["maxConcurrent"], 7)
        self.assertEqual(third[0][0], None)
        self.assertFalse(bridge._busy)

    def test_invalidate_fails_pending_and_ignores_late_reply(self):
        pending = []

        def handler(method, params, cb, rid):
            pending.append(cb)
            return True

        eng = StubEngine(handler)
        bridge = PanSettingsBridge(eng)
        out = []
        bridge.refresh(lambda *a: out.append(a))
        bridge.invalidate()
        self.assertEqual(len(out), 1)
        self.assertIsNone(out[0][0])
        self.assertIn("已断开", out[0][1])
        pending[0](copy.deepcopy(BASE_SETTINGS), "")            # late reply ignored
        self.assertIsNone(bridge.settings)
        self.assertEqual(bridge.status, "unknown")

    def test_refresh_rejects_bad_shape_and_unavailable(self):
        eng = FakeSettingsEngine()
        eng.corrupt_readback = {"maxConcurrent": 3}      # missing keys
        bridge = PanSettingsBridge(eng)
        out = run_sync(bridge, lambda cb: bridge.refresh(cb))
        self.assertIsNone(out[0][0])
        self.assertIn("不可用", out[0][1])
        eng2 = FakeSettingsEngine()
        eng2.online = False
        bridge2 = PanSettingsBridge(eng2)
        out2 = run_sync(bridge2, lambda cb: bridge2.refresh(cb))
        self.assertIsNone(out2[0][0])
        self.assertEqual(eng2.calls, [])

    def test_out_of_range_or_mistyped_engine_values_are_rejected(self):
        for bad in ({"maxConcurrent": 21}, {"maxConcurrent": 0}, {"speedLimitKB": -1},
                    {"maxAutoRetries": 21}, {"maxConcurrent": "7"}, {"maxConcurrent": True},
                    {"maxConcurrent": 3.0}):
            eng = FakeSettingsEngine()
            eng.corrupt_readback = dict(BASE_SETTINGS, **bad)
            bridge = PanSettingsBridge(eng)
            out = run_sync(bridge, lambda cb: bridge.refresh(cb))
            self.assertIsNone(out[0][0], bad)
            self.assertTrue(out[0][1], bad)
            self.assertEqual(bridge.status, "error")
            # applying on top of a bad snapshot must not write either
            eng.calls.clear()
            out2 = run_sync(bridge, lambda cb: bridge.apply({"engineMaxConcurrent": 5}, cb))
            self.assertIsNone(out2[0][0], bad)
            self.assertEqual([m for m, _ in eng.calls if m == "saveSettings"], [])
            self.assertEqual(eng.settings["maxConcurrent"], 3)

    def test_refresh_during_write_is_rejected(self):
        pending = []

        def handler(method, params, cb, rid):
            pending.append((method, params, cb))
            return True

        eng = StubEngine(handler)
        bridge = PanSettingsBridge(eng)
        first = []
        self.assertTrue(bridge.apply({"engineMaxConcurrent": 7}, lambda *a: first.append(a)))
        self.assertEqual([m for m, _ in eng.calls], ["getSettings"])
        out = []
        self.assertFalse(bridge.refresh(lambda *a: out.append(a)))
        self.assertIn("正在", out[0][1])
        self.assertEqual(len(pending), 1)          # no second request left the bridge


def valid(settings):
    return pan_parity.valid_engine_settings(settings)


class MemoryStore:
    """Minimal SettingsStore stand-in with optional save failure."""

    def __init__(self, initial=None):
        self.values = dict(initial or {})
        self.error = ""
        self.fail = False

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value, *, save=True):
        if self.fail:
            self.error = "无法保存设置：磁盘只读"
            return False
        self.error = ""
        self.values[key] = value
        return True


class PanDirectoryRouterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pan = self.root / "pan_out"
        self.video = self.root / "video_out"
        self.legacy = self.root / "legacy_out"
        self.fallback = self.root / "downloads"
        for p in (self.pan, self.video, self.legacy, self.fallback):
            p.mkdir()

    def test_two_lanes_persist_across_restart(self):
        store = MemoryStore({"default_download_dir": str(self.legacy)})
        router = PanDirectoryRouter(store, str(self.fallback))
        # fresh legacy file: both lanes start at the classic global default
        self.assertEqual((router.pan_dir, router.video_dir), (str(self.legacy), str(self.legacy)))
        self.assertEqual(router.source_for("pan"), "default_download_dir")
        ok, problem = router.choose("pan", str(self.pan))
        self.assertEqual((ok, problem), (True, ""))
        ok, _ = router.choose("video", str(self.video))
        self.assertTrue(ok)
        self.assertEqual(store.get("pan_download_dir"), str(self.pan))
        self.assertEqual(store.get("video_download_dir"), str(self.video))
        # classic global key is neither overwritten nor cleared
        self.assertEqual(store.get("default_download_dir"), str(self.legacy))

    def test_video_override_never_leaks_into_pan_lane(self):
        store = MemoryStore({"default_download_dir": str(self.legacy)})
        router = PanDirectoryRouter(store, str(self.fallback))
        router.choose("video", str(self.video))
        # only the video directory is set: pan still follows the legacy global key
        self.assertEqual(router.pan_dir, str(self.legacy))
        self.assertEqual(router.video_dir, str(self.video))
        self.assertEqual(pan_download_dir(store, str(self.fallback)), str(self.legacy))
        self.assertEqual(video_download_dir(store, str(self.fallback)), str(self.video))

    def test_legacy_and_missing_dirs_fall_back(self):
        # classic file with only the global key
        store = MemoryStore({"default_download_dir": str(self.legacy)})
        self.assertEqual(pan_download_dir(store, str(self.fallback)), str(self.legacy))
        # deleted configured directory falls through to the next valid source
        store = MemoryStore({"pan_download_dir": str(self.root / "gone"), "default_download_dir": str(self.legacy)})
        self.assertEqual(pan_download_dir(store, str(self.fallback)), str(self.legacy))
        store = MemoryStore({"pan_download_dir": str(self.root / "gone")})
        self.assertEqual(pan_download_dir(store, str(self.fallback)), str(self.fallback))
        # invalid values (relative, empty, non-string) are ignored
        store = MemoryStore({"pan_download_dir": "relative/dir", "video_download_dir": 5,
                             "default_download_dir": str(self.legacy)})
        self.assertEqual(pan_download_dir(store, str(self.fallback)), str(self.legacy))
        self.assertEqual(video_download_dir(store, str(self.fallback)), str(self.legacy))

    def test_choose_rejects_missing_or_relative_folder(self):
        store = MemoryStore({})
        router = PanDirectoryRouter(store, str(self.fallback))
        self.assertFalse(router.choose("pan", str(self.root / "nope"))[0])
        self.assertFalse(router.choose("pan", "relative")[0])
        self.assertFalse(router.choose("video", "")[0])
        self.assertEqual(store.values, {})

    def test_storage_failure_rolls_back_and_reports(self):
        store = MemoryStore({"pan_download_dir": str(self.legacy)})
        router = PanDirectoryRouter(store, str(self.fallback))
        store.fail = True
        ok, problem = router.choose("pan", str(self.pan))
        self.assertFalse(ok)
        self.assertIn("失败", problem)
        # the in-memory value the UI reads still equals the persisted original
        self.assertEqual(store.get("pan_download_dir"), str(self.legacy))
        self.assertEqual(router.pan_dir, str(self.legacy))
        store.fail = False
        ok, _ = router.choose("pan", str(self.pan))
        self.assertTrue(ok)
        self.assertEqual(router.pan_dir, str(self.pan))

    def test_reset_returns_lane_to_legacy_default(self):
        store = MemoryStore({"default_download_dir": str(self.legacy)})
        router = PanDirectoryRouter(store, str(self.fallback))
        router.choose("pan", str(self.pan))
        ok, _ = router.reset("pan")
        self.assertTrue(ok)
        self.assertEqual(store.get("pan_download_dir"), "")
        self.assertEqual(router.pan_dir, str(self.legacy))
        self.assertEqual(router.source_for("pan"), "default_download_dir")

    def test_real_settings_store_restart_with_both_dirs(self):
        from link_downloader.settings import SettingsStore

        path = self.root / "settings.json"
        store = SettingsStore(path)
        store.set("default_download_dir", str(self.legacy))
        router = PanDirectoryRouter(store, str(self.fallback))
        self.assertEqual(router.pan_dir, str(self.legacy))
        ok, _ = router.choose("pan", str(self.pan))
        self.assertTrue(ok)
        ok, _ = router.choose("video", str(self.video))
        self.assertTrue(ok)
        # simulate a restart: a fresh store on the same file, unknown keys kept
        store2 = SettingsStore(path)
        router2 = PanDirectoryRouter(store2, str(self.fallback))
        self.assertEqual(router2.pan_dir, str(self.pan))
        self.assertEqual(router2.video_dir, str(self.video))
        self.assertEqual(store2.get("default_download_dir"), str(self.legacy))
        # a legacy file written by the classic app (only default key) still works
        legacy_path = self.root / "legacy-settings.json"
        legacy_path.write_text('{"default_download_dir": "%s"}' % str(self.legacy).replace("\\", "\\\\"),
                               encoding="utf-8")
        store3 = SettingsStore(legacy_path)
        router3 = PanDirectoryRouter(store3, str(self.fallback))
        self.assertEqual((router3.pan_dir, router3.video_dir), (str(self.legacy), str(self.legacy)))


if __name__ == "__main__":
    unittest.main()
