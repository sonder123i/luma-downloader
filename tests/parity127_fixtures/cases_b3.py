"""B3 queue/retry acceptance cases (2026-12-21 round_b3_1812).

Four scenarios verified through the real QML controls and the real
controller/VideoQueue/worker chain, now part of the continuous project
regression (``tests.test_parity127_e2e_b3``).  They are a separate suite so
the original 16 scenario identities stay untouched.

  * B3-embed    : A collection -> select B -> click 内嵌字幕 MKV -> enqueue ->
                  a real MKV with an English subtitle track whose extracted
                  text is B's, plus B's blue frame / 880 Hz audio.
  * B3-disabled : S03 has no subtitle tracks -> subtitle/embed controls are
                  visible, disabled and explain why.
  * B3-retry    : controlled danmaku failure (route removed) -> restart in a
                  new process on the same data/output dirs -> click the visible
                  queue-row retry button twice quickly -> only the failed
                  danmaku child re-runs; video/cover/subtitle files keep their
                  mtime and bytes; the retry entry disappears on success.
  * B3-cancel   : explicit cancel of a retried danmaku child -> cancelled,
                  "不会自动重试" hint, no retry entry, not revived later.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from . import cases_common as C
from . import fixture_data as D
from . import scenario as S
from . import support as fs

# The second-phase (post-restart) probe is a small standalone script run in a
# brand-new interpreter on the same isolated profile/data/out dirs.
_RESTART_SCRIPT = r'''
from __future__ import annotations
import json, os, sys
from pathlib import Path

ROOT = Path(os.environ["B3_TEST_ROOT"]); TESTS = ROOT / "tests"
for e in (str(ROOT), str(TESTS)):
    if e not in sys.path:
        sys.path.insert(0, e)
from parity127_fixtures import envsetup
envsetup.prepare(os.environ["B3_BASE"])
envsetup.prefer_product_root()

from parity127_fixtures import cases_common as C, scenario as S, support as fs

state = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
out_path = Path(sys.argv[2])

app, Workbench = C.boot()
from link_downloader.next_ui import controller
from parity127_fixtures.harness import MAIN_QML
product = Path(os.environ.get("PARITY127_PRODUCT_ROOT") or ROOT).resolve() / "link_downloader"
assert Path(controller.__file__).resolve() == product / "next_ui/controller.py"
assert Path(MAIN_QML).resolve() == product / "next_ui/qml/Main.qml"
locs = C.assert_isolated(Path(os.environ["B3_BASE"]))
fixtures = fs.start_fixtures()
run_dir = Path(os.environ["B3_BASE"]) / "run" / "b3_restart"
run_dir.mkdir(parents=True, exist_ok=True)
out = {"phase": 2, "isolated": locs, "pid": state["pid"]}
wb = Workbench(run_dir, season=False, app=app, fixtures=fixtures,
               data=Path(state["data"]), out=Path(state["out"]))
try:
    wb.click("route-queue")
    wb.pump(0.5)
    out["queue_route"] = wb.ctrl.activeRoute
    name = "attachRetry_video:" + state["pid"]
    out["retry_visible_after_restart"] = wb.wait(lambda: bool(wb.visible(name)), 15)
    hints = [i.property("text") for i in wb.find("attachRetryHint_video:" + state["pid"])]
    out["hint_texts"] = hints
    st = wb.ctrl.attachmentQueue.states.get("video:" + state["pid"])
    out["state_restored"] = {k: st.get(k) for k in ("state", "display", "retryable", "failedOperations", "failedLabels", "detail", "retryLabel")} if st else None
    out["tasks_after_load"] = S.task_brief(wb.tasks())
    # make the danmaku route available again, then click the visible row retry twice quickly
    fixtures["tls"].routes["/" + str(state["cid"]) + ".xml"] = (bytes.fromhex(state["xml_hex"]), "application/xml; charset=utf-8")
    before_click = {p.name: [p.stat().st_size, p.stat().st_mtime_ns, fs.sha256_file(p)] for p in wb.output_files()}
    out["files_before"] = before_click
    out["click_retry"] = wb.click(name)
    out["click_retry_again"] = wb.click(name)
    out["retry_btn_visible_mid"] = (len(wb.visible(name)) > 0)
    tasks = S.wait_all_done(wb, timeout=90)
    out["tasks_after"] = S.task_brief(tasks)
    after = {p.name: [p.stat().st_size, p.stat().st_mtime_ns, fs.sha256_file(p)] for p in wb.output_files()}
    out["files_after"] = after
    out["new_files"] = sorted(set(after) - set(before_click))
    out["unchanged_files"] = sorted(k for k in before_click if after.get(k) == before_click[k])
    out["changed_files"] = sorted(k for k in before_click if after.get(k) != before_click.get(k))
    st2 = wb.ctrl.attachmentQueue.states.get("video:" + state["pid"])
    out["state_after"] = {k: st2.get(k) for k in ("state", "display", "retryable", "failedOperations", "detail", "retryLabel")} if st2 else None
    out["retry_btn_visible_end"] = (len(wb.visible(name)) > 0)
    out["row_actions_visible_end"] = {n: (len(wb.visible(n)) > 0) for n in wb.qml_object_summary(("queueAttachmentActions-",)).keys()}
    out["tls_requests"] = [(r["host"], r["path"]) for r in fixtures["tls"].requests]
    out["worker_log"] = wb.worker_log()
    out["warnings"] = wb.warnings
    out["ok"] = True
except BaseException as exc:
    import traceback
    out["ok"] = False
    out["error"] = f"{type(exc).__name__}: {exc}"
    out["traceback"] = traceback.format_exc()
finally:
    try:
        wb.close()
    finally:
        try:
            fixtures["view"].close(); fixtures["tls"].close()
        except Exception:
            pass
out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
'''


def _session(season: bool = False):
    return C.Session(Path(fs.os.environ["PARITY127_CASE_RUN_DIR"]), season=season)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def click_text(wb, text: str) -> dict:
    """Real mouse click on the visible QML item whose text equals ``text``."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    for item in wb.items():
        try:
            if not item.isVisible():
                continue
        except Exception:
            continue
        value = item.property("text")
        if not isinstance(value, str) or value != text:
            continue
        w, h = float(item.width()), float(item.height())
        if w <= 0 or h <= 0:
            continue
        pt = item.mapToScene(QPointF(w / 2, h / 2))
        if not (0 <= pt.x() <= wb.width and 0 <= pt.y() <= wb.height):
            continue
        QTest.mouseClick(wb.win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt.toPoint())
        wb.pump(0.2)
        return {"clicked": True, "text": value, "x": round(pt.x(), 1), "y": round(pt.y(), 1)}
    return {"clicked": False, "text": text}


def _type_link(wb, url: str) -> None:
    """Type the URL into the visible link editor with real key events."""
    from PySide6.QtTest import QTest

    editor = wb.find("linkEditor")[0]
    editor.forceActiveFocus()
    wb.pump(0.1)
    for ch in url:
        QTest.keyClick(wb.win, ch)
    wb.pump(0.2)


def _embedded_mkv_probe(path: Path) -> dict:
    """Independent ffprobe/ffmpeg check of the embedded MKV and its subtitle."""
    raw = subprocess.run(
        [str(fs.FFPROBE), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        check=True, capture_output=True, text=True, timeout=30).stdout
    info = json.loads(raw)
    streams = info["streams"]
    subs = [s for s in streams if s.get("codec_type") == "subtitle"]
    sub = subs[0] if subs else {}
    extracted = ""
    if sub:
        r = subprocess.run(
            [str(fs.FFMPEG), "-nostdin", "-v", "error", "-i", str(path), "-map", f"0:{sub['index']}",
             "-f", "srt", "-"], check=True, capture_output=True, timeout=30)
        extracted = r.stdout.decode("utf-8-sig", errors="replace")
    base = fs.analyze_media(path)
    return {
        "format_name": info["format"].get("format_name", ""),
        "video": base["video"], "audio": base["audio"],
        "frame_rgb": base["frame_rgb"], "audio_crossing_hz": base["audio_crossing_hz"],
        "duration": base["duration"],
        "subtitle_streams": len(subs),
        "subtitle_codec": sub.get("codec_name"),
        "subtitle_language": (sub.get("tags") or {}).get("language", ""),
        "subtitle_text": extracted.strip(),
    }


# ===========================================================================
# B3-embed: A collection -> B -> embedded subtitle MKV down to a real container
# ===========================================================================
def case_b3_embedded_subtitle_mkv_for_selected_b() -> dict:
    with _session(season=True) as s:
        wb = s.wb
        wb.ctrl.updateParams({"saveDirectory": str(wb.out)})
        _type_link(wb, S.URL_A)
        C.expect(wb.click("parseLink")["clicked"], "parseLink not clickable")
        C.expect(wb.wait_entry(lambda r: r.get("mode") == "collection" and len(r.get("subItems") or []) == 2
                               and r.get("status") == "ready" and r.get("coverState") == "ready", 40),
                 f"season not ready: {wb.row().get('status')} {wb.toasts}")
        S.click_select_only_b(wb)
        C.expect([x["itemKey"] for x in wb.row().get("subItems") or [] if x.get("checked")] == ["season:2"],
                 "selected episode is not only B")
        S.click_preflight(wb)
        opts = click_text(wb, "下载选项")
        C.expect(opts["clicked"] and wb.ctrl.inspectorOpen, f"inspector did not open by clicking 下载选项: {opts}")
        for name in ("attach_embed", "attach_subtitle"):
            C.expect(bool(wb.visible(name)), f"{name} not visible for B")
        info = wb.click("attach_embed")
        C.expect(info["clicked"], f"attach_embed not clickable: {info}")
        p = wb.ctrl.params
        C.expect(p.get("embedSubtitle") and p.get("withSubtitle"), f"embed click did not set embed+subtitle: {p}")
        C.expect(p.get("outputMode") == "video", f"outputMode: {p.get('outputMode')}")
        C.expect(S.enqueue_click(wb), f"enqueue not clickable: {wb.toasts}")
        tasks = S.wait_all_done(wb, timeout=90)
        brief = S.task_brief(tasks)
        parent = next(t for t in tasks if (t.get("operation") or "download") == "download")
        C.expect(parent["status"] == "completed", f"parent failed: {parent.get('error')}")
        children = [t for t in tasks if t.get("parent_id") == parent["id"]]
        sub_children = [t for t in children if t.get("operation") == "download_subtitle"]
        C.expect(len(sub_children) == 1, f"expected one subtitle child: {brief}")
        C.expect(len(children) == 1, f"only the embedded subtitle attachment was requested: {brief}")
        sub_task = sub_children[0]
        C.expect(sub_task.get("embed") is True, f"subtitle child is not embed: {brief}")
        C.expect(sub_task["status"] == "completed", f"embed child failed: {sub_task.get('error')}")
        tr = sub_task.get("subtitle_track") or {}
        C.expect(tr.get("language") == "en", f"embedded track is not B's en track: {tr}")
        C.expect("A集弹幕内容" not in " ".join(str(t.get("url")) for t in tasks), "queue leaked A urls")
        C.expect(all(D.BV_B in str(t.get("url")) for t in tasks), f"tasks must all target B: {brief}")

        files = S.outputs_by_name(wb)
        names = list(files)
        mkv_name = next((n for n in names if n.lower().endswith(".mkv")), None)
        C.expect(mkv_name is not None, f"embedded MKV missing: {names}")
        mkv_path = wb.out / mkv_name
        probe = _embedded_mkv_probe(mkv_path)
        C.expect("matroska" in probe["format_name"] or mkv_name.lower().endswith(".mkv"),
                 f"not a real Matroska container: {probe['format_name']}")
        C.expect(probe["subtitle_streams"] == 1, f"expected one subtitle stream: {probe}")
        C.expect((probe["subtitle_codec"] or "") in {"subrip", "subtitle"}, f"subtitle codec: {probe}")
        C.expect(probe["subtitle_language"] == "en", f"track language is not en: {probe}")
        C.expect("B字幕内容" in probe["subtitle_text"] and "A字幕内容" not in probe["subtitle_text"],
                 f"embedded subtitle text is not B's: {probe['subtitle_text']!r}")
        C.expect(probe["video"] and (probe["video"]["width"], probe["video"]["height"]) == (854, 480),
                 f"embedded video stream is not B's 854x480: {probe['video']}")
        C.expect(probe["video"]["codec"] == "h264" and probe["audio"] and probe["audio"]["codec"] == "aac",
                 f"unexpected codecs: {probe['video']} {probe['audio']}")
        C.expect(abs(probe["duration"] - 2.2) <= 0.15, f"duration: {probe['duration']}")
        C.expect(probe["frame_rgb"][2] > 200 and probe["frame_rgb"][0] < 40,
                 f"embedded frame is not B (blue): {probe['frame_rgb']}")
        C.expect(abs(probe["audio_crossing_hz"] - 880) <= 40,
                 f"embedded audio is not B's 880 Hz: {probe['audio_crossing_hz']}")
        mp4_name = f"{D.TITLE_B} [{D.BV_B}].mp4"
        C.expect(mp4_name in names, f"parent video missing: {names}")
        C.expect(files[mp4_name]["frame_rgb"][2] > 200, f"parent video is not B: {files[mp4_name]['frame_rgb']}")
        C.expect(sorted(names) == sorted([mp4_name, mkv_name]), f"unexpected extra outputs: {names}")
        return C.info(mkv=mkv_name, subtitle=probe["subtitle_text"], language=probe["subtitle_language"],
                      streams={"video": probe["video"], "audio": probe["audio"]},
                      rgb=probe["frame_rgb"], hz=probe["audio_crossing_hz"],
                      tasks=[(t.get("operation") or "download", t.get("status"), bool(t.get("embed")))
                             for t in tasks])


# ===========================================================================
# B3-disabled: no subtitle capability -> explicit disabled state + reason
# ===========================================================================
def case_b3_embed_disabled_without_subtitle_capability() -> dict:
    with _session() as s:
        wb = s.wb
        wb.ctrl.updateParams({"saveDirectory": str(wb.out)})
        wb.submit(S.URL_S)
        C.expect(wb.wait_entry(lambda r: r.get("status") == "ready" and r.get("coverState") == "ready", 30),
                 f"entry not ready: {wb.row().get('status')} {wb.toasts}")
        opts = click_text(wb, "下载选项")
        C.expect(opts["clicked"] and wb.ctrl.inspectorOpen, f"inspector did not open: {opts}")
        visible = {n: bool(wb.visible(n)) for n in ("attach_subtitle", "attach_embed", "attach_cover", "attach_danmaku")}
        C.expect(visible["attach_subtitle"] and visible["attach_embed"],
                 f"subtitle/embed controls should stay visible but disabled: {visible}")
        enabled = {}
        for n in ("attach_subtitle", "attach_embed"):
            items = wb.visible(n)
            enabled[n] = bool(items[0].isEnabled()) if items else None
        C.expect(enabled == {"attach_subtitle": False, "attach_embed": False},
                 f"subtitle/embed must be disabled without subtitle tracks: {enabled}")
        att = wb.ctrl.paramOptions.get("attachments") or {}
        for key in ("subtitle", "embed"):
            spec = att.get(key) or {}
            C.expect(spec.get("visible") is True and spec.get("enabled") is False,
                     f"attachment option {key} not explicitly disabled: {spec}")
            C.expect(bool(spec.get("reason")), f"attachment option {key} lacks a reason: {spec}")
        reasons = {"subtitle": (att.get("subtitle") or {}).get("reason"),
                   "embed": (att.get("embed") or {}).get("reason")}
        texts = [t["text"] for t in wb.visible_texts()]
        C.expect(any("没有可用字幕" in t for t in texts), f"no explicit visible reason text: {texts[-12:]}")
        C.expect(wb.ctrl.params.get("embedSubtitle") is False and wb.ctrl.params.get("withSubtitle") is False,
                 "disabled controls must not be checked")
        # forcing embed without subtitle must be rejected with a reason, not silently accepted
        ok = wb.ctrl.updateParams({"embedSubtitle": True})
        C.expect(not ok, "embedSubtitle without withSubtitle should be rejected")
        C.expect(any(r.get("key") == "embedSubtitle" and r.get("reason") for r in wb.rejects),
                 f"rejection reason missing: {wb.rejects}")
        return C.info(visible=visible, enabled=enabled, reasons=reasons)


# ===========================================================================
# B3-retry: controlled danmaku failure -> restart new process -> row retry
# ===========================================================================
def case_b3_restart_retry_only_failed_attachment() -> dict:
    with _session(season=True) as s:
        wb = s.wb
        fixtures = s.fixtures
        base = Path(fs.os.environ["PARITY127_CASE_RUN_DIR"]).parent
        wb.ctrl.updateParams({"saveDirectory": str(wb.out)})
        _type_link(wb, S.URL_A)
        C.expect(wb.click("parseLink")["clicked"], "parseLink not clickable")
        C.expect(wb.wait_entry(lambda r: r.get("mode") == "collection" and len(r.get("subItems") or []) == 2
                               and r.get("status") == "ready" and r.get("coverState") == "ready", 40),
                 f"season not ready: {wb.row().get('status')} {wb.toasts}")
        S.click_select_only_b(wb)
        S.click_preflight(wb)
        opts = click_text(wb, "下载选项")
        C.expect(opts["clicked"] and wb.ctrl.inspectorOpen, f"inspector did not open: {opts}")
        for name in ("attach_cover", "attach_subtitle", "attach_danmaku", "danmakuArea_50"):
            info = wb.click(name)
            C.expect(info["clicked"], f"{name} not clickable: {info}")
        p = wb.ctrl.params
        C.expect(p.get("withCover") and p.get("withSubtitle") and p.get("withDanmaku") and p.get("danmakuArea") == 50,
                 f"attachment params not set: { {k: p.get(k) for k in ('withCover', 'withSubtitle', 'withDanmaku', 'danmakuArea')} }")
        # Controlled failure: only the danmaku XML route is missing (404).
        removed = fixtures["tls"].routes.pop(f"/{D.CID_B}.xml")
        C.expect(S.enqueue_click(wb), f"enqueue not clickable: {wb.toasts}")
        tasks = S.wait_all_done(wb, timeout=90)
        brief = S.task_brief(tasks)
        parent = next(t for t in tasks if (t.get("operation") or "download") == "download")
        pid = parent["id"]
        children = [t for t in tasks if t.get("parent_id") == pid]
        C.expect(len(children) == 3, f"expected 3 children: {brief}")
        by_op = {t.get("operation"): t for t in children}
        dan = by_op.get("download_danmaku")
        C.expect(dan is not None, f"danmaku child missing: {brief}")
        C.expect(dan["status"] == "failed", f"danmaku child should fail when the route is missing: {brief}")
        C.expect(parent["status"] == "completed" and by_op["download_cover"]["status"] == "completed"
                 and by_op["download_subtitle"]["status"] == "completed",
                 f"only danmaku should fail: {brief}")
        C.expect(len([t for t in tasks if t["status"] == "failed"]) == 1,
                 f"exactly one failed task expected: {brief}")
        files_before = {f.name: [f.stat().st_size, f.stat().st_mtime_ns, sha256_file(f)] for f in wb.output_files()}
        C.expect(any(n.lower().endswith(".ass") for n in files_before) is False, "ASS must not exist before retry")
        C.expect(len([n for n in files_before if n.lower().endswith(".srt")]) == 1, f"files: {list(files_before)}")
        wb.click("route-queue")
        wb.pump(0.5)
        C.expect(wb.ctrl.activeRoute == "queue", f"queue route not active: {wb.ctrl.activeRoute}")
        name = "attachRetry_video:" + pid
        C.expect(wb.wait(lambda: bool(wb.visible(name)), 10),
                 f"retry entry not visible for the partially failed bundle: {list(wb.qml_object_summary(('attachRetry_',)).keys())}")
        hints = [i.property("text") for i in wb.find("attachRetryHint_video:" + pid)]
        C.expect(any("1 项失败" in str(t) and "弹幕" in str(t) for t in hints),
                 f"partial failure is not explained: {hints}")
        st = wb.ctrl.attachmentQueue.states.get("video:" + pid)
        C.expect(st and st.get("state") == "partial" and st.get("retryable") and st.get("failedOperations") == ["download_danmaku"],
                 f"bundle state not partial/retryable: {st}")
        manifest_path = wb.data / "attachment-bundles.json"
        manifest_before = manifest_path.read_text(encoding="utf-8")
        state = {
            "pid": pid, "data": str(wb.data), "out": str(wb.out), "cid": D.CID_B,
            "xml_hex": D.XML_B.hex(), "files_before": files_before,
            "children": [{"id": c["id"], "operation": c.get("operation"), "status": c["status"]} for c in children],
            "tasks_before": brief,
        }
        state_path = base / "b3_restart_state.json"
        script_path = base / "b3_restart_phase.py"
        out_path = base / "b3_restart_phase2.json"
        state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        script_path.write_text(_RESTART_SCRIPT, encoding="utf-8")
        # Close this process's workbench BEFORE starting the new process (restart on the same dirs).
        s.close()
        env = dict(os.environ)
        env["B3_BASE"] = str(base)
        env["B3_TEST_ROOT"] = str(fs.ROOT)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONUTF8"] = "1"
        proc = subprocess.run([sys.executable, "-B", str(script_path), str(state_path), str(out_path)],
                              cwd=str(fs.ROOT), env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=180)
        if not out_path.is_file():
            raise AssertionError(f"restart phase produced no result (rc={proc.returncode}):\n{proc.stdout}\n{proc.stderr}")
        p2 = json.loads(out_path.read_text(encoding="utf-8"))
        C.expect(p2.get("ok"), f"restart phase failed: {p2.get('error')}\n{p2.get('traceback')}")
        C.expect(p2.get("retry_visible_after_restart") is True, "retry entry not restored after restart")
        st_restored = p2.get("state_restored") or {}
        C.expect(st_restored.get("state") == "partial" and st_restored.get("retryable") is True,
                 f"restored bundle not retryable: {st_restored}")
        C.expect(st_restored.get("failedOperations") == ["download_danmaku"], st_restored)
        restored = {t.get("operation") or "download": t.get("status") for t in p2.get("tasks_after_load") or []}
        C.expect(restored.get("download_danmaku") == "failed" and restored.get("download") == "completed",
                 f"restored task statuses wrong: {restored}")
        C.expect(p2["click_retry"]["clicked"] is True, f"retry click failed: {p2['click_retry']}")
        C.expect(p2["click_retry_again"]["clicked"] is False,
                 f"rapid second click was accepted (should be single-flight/hidden): {p2['click_retry_again']}")
        C.expect(p2["retry_btn_visible_mid"] is False, "retry entry stayed visible while retrying")
        after = {t.get("operation") or "download": t for t in p2["tasks_after"]}
        C.expect(after["download"].get("status") == "completed", f"parent changed: {after['download']}")
        C.expect(after.get("download_danmaku", {}).get("status") == "completed",
                 f"danmaku child not recovered: {after.get('download_danmaku')}")
        C.expect(len(p2["tasks_after"]) == 4, f"retry duplicated tasks: {[t.get('name') for t in p2['tasks_after']]}")
        C.expect(p2.get("unchanged_files") == sorted(files_before),
                 f"retry rewrote files that must not change: changed={p2.get('changed_files')} new={p2.get('new_files')}")
        C.expect(len(p2.get("new_files") or []) == 1 and str(p2["new_files"][0]).lower().endswith(".ass"),
                 f"retry must add only the ASS file: {p2.get('new_files')}")
        ass_name = p2["new_files"][0]
        ass_text = (Path(state["out"]) / ass_name).read_text(encoding="utf-8-sig")
        C.expect("B集弹幕内容" in ass_text and "A集弹幕内容" not in ass_text, "retried ASS text is not B's")
        max_y = fs.ass_max_y(ass_text)
        C.expect(200 <= max_y <= 490, f"retried ASS lost danmaku area 50: max y {max_y}")
        C.expect(p2.get("retry_btn_visible_end") is False, "retry entry still visible after success")
        C.expect(p2.get("row_actions_visible_end") == {} or not any(p2["row_actions_visible_end"].values()),
                 f"attachment action row still visible after success: {p2.get('row_actions_visible_end')}")
        st2 = p2.get("state_after") or {}
        C.expect(st2.get("state") == "complete" and st2.get("display") is False, f"state after retry: {st2}")
        tls = p2.get("tls_requests") or []
        C.expect(tls == [["comment.bilibili.com", f"/{D.CID_B}.xml"]],
                 f"retry must hit only B's danmaku XML once: {tls}")
        wlog = p2.get("worker_log") or []
        samples = [(r.get("bv"), r.get("operation")) for r in wlog if r.get("kind") == "sample"]
        C.expect(samples == [], f"retry must not re-download video/audio samples: {samples}")
        C.expect(manifest_path.read_text(encoding="utf-8") == manifest_before,
                 "restart/retry rewrote the attachment manifest")
        C.expect(not p2.get("warnings"), f"QML warnings: {p2.get('warnings')}")
        return C.info(pid=pid, state_restored=st_restored, retry_click=p2["click_retry"],
                      second_click=p2["click_retry_again"], unchanged_files=sorted(files_before),
                      new_files=p2["new_files"], ass_max_y=max_y, tls_requests=tls,
                      worker_samples=samples, tasks_after=[(t.get("operation") or "download", t.get("status"))
                                                         for t in p2["tasks_after"]])


# ===========================================================================
# B3-cancel: explicit cancellation of the retried danmaku child is not revived
# ===========================================================================
def case_b3_cancelled_attachment_not_revived() -> dict:
    with _session(season=True) as s:
        wb = s.wb
        fixtures = s.fixtures
        wb.ctrl.updateParams({"saveDirectory": str(wb.out)})
        wb.submit(S.URL_A)
        C.expect(wb.wait_entry(lambda r: r.get("mode") == "collection" and len(r.get("subItems") or []) == 2
                               and r.get("status") == "ready" and r.get("coverState") == "ready", 40),
                 f"season not ready: {wb.row().get('status')} {wb.toasts}")
        S.click_select_only_b(wb)
        S.click_preflight(wb)
        opts = click_text(wb, "下载选项")
        C.expect(opts["clicked"] and wb.ctrl.inspectorOpen, f"inspector did not open: {opts}")
        for name in ("attach_cover", "attach_subtitle", "attach_danmaku", "danmakuArea_50"):
            info = wb.click(name)
            C.expect(info["clicked"], f"{name} not clickable: {info}")
        removed = fixtures["tls"].routes.pop(f"/{D.CID_B}.xml")
        C.expect(S.enqueue_click(wb), f"enqueue not clickable: {wb.toasts}")
        tasks = S.wait_all_done(wb, timeout=90)
        parent = next(t for t in tasks if (t.get("operation") or "download") == "download")
        dan = next(t for t in tasks if t.get("operation") == "download_danmaku")
        pid = parent["id"]
        C.expect(dan["status"] == "failed", f"danmaku should fail first: {S.task_brief(tasks)}")
        wb.click("route-queue")
        wb.pump(0.5)
        C.expect(wb.ctrl.activeRoute == "queue", f"queue route: {wb.ctrl.activeRoute}")
        # Like a user: expand the failed child's own row (queueMore) so its
        # actions are shown, click the row's normal "重试", then click "取消任务".
        more = wb.click("queueMore-video:" + dan["id"])
        C.expect(more["clicked"], f"queueMore of the failed danmaku row not clickable: {more}")
        wb.pump(0.3)
        primary = wb.click("queuePrimary-video:" + dan["id"])
        C.expect(primary["clicked"] and primary.get("text") == "重试", f"row retry not clickable: {primary}")
        wb.pump(0.25)
        row_task = wb.ctrl._video_queue.tasks.get(dan["id"]) or {}
        C.expect(row_task.get("status") == "running", f"row retry did not start the danmaku child: {row_task.get('status')}")
        cancel_texts = [t for t in wb.visible_texts() if t["text"] == "取消任务"]
        C.expect(bool(cancel_texts), "取消任务 action is not visible in the expanded running row")
        cancel = click_text(wb, "取消任务")
        C.expect(cancel["clicked"], f"取消任务 not clickable: {cancel} ({cancel_texts[:2]})")
        ok = wb.wait(lambda: (wb.ctrl._video_queue.tasks.get(dan["id"]) or {}).get("status") == "cancelled", 15)
        cancelled = wb.ctrl._video_queue.tasks.get(dan["id"]) or {}
        C.expect(ok and cancelled.get("status") == "cancelled", f"cancel did not take effect: {cancelled.get('status')}")
        st = wb.ctrl.attachmentQueue.states.get("video:" + pid) or {}
        C.expect(st.get("state") == "cancelled" and st.get("retryable") is False,
                 f"cancelled bundle must not be retryable: {st}")
        C.expect(bool(st.get("detail")) and "已取消" in st["detail"] and "不会自动重试" in st["detail"],
                 f"cancel reason missing: {st.get('detail')}")
        C.expect(not wb.visible("attachRetry_video:" + pid), "retry entry visible for a cancelled child")
        hints = [i.property("text") for i in wb.find("attachRetryHint_video:" + pid)]
        C.expect(any("已取消" in str(t) for t in hints), f"cancel hint not shown: {hints}")
        # Restore the route and wait: the cancelled child must stay cancelled and no ASS appears.
        fixtures["tls"].routes[f"/{D.CID_B}.xml"] = removed
        wb.pump(1.5)
        later = wb.ctrl._video_queue.tasks.get(dan["id"]) or {}
        C.expect(later.get("status") == "cancelled", f"cancelled child revived: {later.get('status')}")
        C.expect(len(wb.ctrl._video_queue.tasks) == 4, f"cancel changed the task count: {len(wb.ctrl._video_queue.tasks)}")
        names = [p.name for p in wb.output_files()]
        C.expect(not any(n.lower().endswith(".ass") for n in names), f"cancelled danmaku produced a file: {names}")
        C.expect(not wb.visible("attachRetry_video:" + pid), "retry entry appeared again after cancel")
        return C.info(pid=pid, cancel_click=cancel, cancel_texts=[t["text"] for t in wb.visible_texts() if "取消" in t["text"]],
                      state=st, cancelled_status=later.get("status"), files=names)


CASES = {
    "case_b3_embedded_subtitle_mkv_for_selected_b": case_b3_embedded_subtitle_mkv_for_selected_b,
    "case_b3_embed_disabled_without_subtitle_capability": case_b3_embed_disabled_without_subtitle_capability,
    "case_b3_restart_retry_only_failed_attachment": case_b3_restart_retry_only_failed_attachment,
    "case_b3_cancelled_attachment_not_revived": case_b3_cancelled_attachment_not_revived,
}
