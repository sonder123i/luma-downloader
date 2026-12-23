"""Attachment parity127 acceptance cases (F-02 / L-13), moved unchanged.

The function bodies, names and assertions are copied verbatim from the group's
temporary ``pending_tests/cases_future.py`` after the main-tree wiring
(controller f2470d9d, InspectorPod 4ff41581, attachment_parity 4321a9bd) passed
the independent rerun.  They run as project regression through
``tests.test_parity127_e2e_attachments``.
"""
from __future__ import annotations

from pathlib import Path

from . import cases_common as C
from . import fixture_data as D
from . import scenario as S
from . import support as fs


def _session(season: bool = False):
    return C.Session(Path(fs.os.environ["PARITY127_CASE_RUN_DIR"]), season=season)


# ===========================================================================
# F-02 / L-13  Attachment options with B selected
# ===========================================================================
def _attachment_controls(wb) -> dict:
    names = [i.objectName() for i in wb.items() if i.objectName()]

    def pick(*candidates):
        return next((n for n in candidates if n in names), None)

    return {
        "withCover": pick("attach_cover", "withCover", "attachCover", "attachmentCover"),
        "withSubtitle": pick("attach_subtitle", "withSubtitle", "attachSubtitle", "attachmentSubtitle"),
        "withDanmaku": pick("attach_danmaku", "withDanmaku", "attachDanmaku", "attachmentDanmaku"),
        "embedSubtitle": pick("attach_embed", "embedSubtitle", "attachEmbed", "attachmentEmbed"),
        "danmakuArea": [n for n in names if n.startswith(("danmakuArea_", "attach_area_", "danmakuArea-"))],
        "names": names,
    }


def case_attachment_controls_exist_and_enqueue_children_for_selected_b() -> dict:
    with _session(season=True) as s:
        wb = s.setup_season()
        S.click_select_only_b(wb)
        S.click_preflight(wb)
        wb.ctrl.setInspectorOpen(True)
        wb.pump(0.3)
        controls = _attachment_controls(wb)
        C.expect(bool(controls["withCover"]),
                 f"no attachment controls in Inspector: {[n for n in controls['names'] if 'attach' in n.lower()][:20]}")
        for key in ("withCover", "withSubtitle", "withDanmaku"):
            C.expect(bool(controls[key]), f"missing control {key}")
            C.expect(bool(wb.visible(controls[key])), f"{key} control not visible for single selected B")
        C.expect(wb.click(controls["withCover"])["clicked"], "cover switch not clickable")
        C.expect(wb.click(controls["withSubtitle"])["clicked"], "subtitle switch not clickable")
        C.expect(wb.click(controls["withDanmaku"])["clicked"], "danmaku switch not clickable")
        area50 = next((n for n in controls["danmakuArea"] if n.endswith("50")), None)
        if area50 and wb.visible(area50):
            C.expect(wb.click(area50)["clicked"], "area 50 not clickable")
        else:
            wb.ctrl.updateParams({"danmakuArea": 50})
        p = wb.ctrl.params
        C.expect(p.get("withCover") and p.get("withSubtitle") and p.get("withDanmaku"),
                 f"Inspector clicks did not reach params: "
                 f"{ {k: p.get(k) for k in ('withCover', 'withSubtitle', 'withDanmaku', 'danmakuArea')} }")
        C.expect(p.get("outputMode") == "video", f"outputMode: {p.get('outputMode')}")
        C.expect(S.enqueue_click(wb), f"enqueue not clickable: {wb.toasts}")
        tasks = S.wait_all_done(wb)
        ops = sorted(t.get("operation") or "download" for t in tasks)
        C.expect("download_cover" in ops, f"cover attachment not queued: {S.task_brief(tasks)}")
        C.expect("download_subtitle" in ops, f"subtitle attachment not queued: {S.task_brief(tasks)}")
        C.expect("download_danmaku" in ops, f"danmaku attachment not queued: {S.task_brief(tasks)}")
        parent = next(t for t in tasks if (t.get("operation") or "download") == "download")
        children = [t for t in tasks if t.get("parent_id") == parent["id"]]
        C.expect(len(children) == 3, f"expected 3 child tasks of the parent video: {S.task_brief(tasks)}")
        for child in children:
            C.expect(child["status"] == "completed", f"child failed: {child.get('error')}")
        files = S.outputs_by_name(wb)
        names = list(files)
        mp4 = f"{D.TITLE_B} [{D.BV_B}].mp4"
        C.expect(mp4 in names, f"parent video missing: {names}")
        C.expect(files[mp4]["frame_rgb"][2] > 200, f"parent video must be B (blue): {files[mp4]['frame_rgb']}")
        cover_pngs = {n: f for n, f in files.items() if n.lower().endswith(".png")}
        C.expect(bool(cover_pngs), f"cover attachment file missing: {names}")
        C.expect(next(iter(cover_pngs.values())).get("same_as_sample") == ["B_cover.png"], "cover attachment is not B")
        srt = {n: f for n, f in files.items() if n.lower().endswith((".srt", ".vtt"))}
        C.expect(bool(srt), f"subtitle attachment missing: {names}")
        C.expect("B字幕内容" in next(iter(srt.values()))["text"], "subtitle attachment is not B's text")
        ass = {n: f for n, f in files.items() if n.lower().endswith(".ass")}
        C.expect(bool(ass), f"danmaku attachment missing: {names}")
        ass_info = next(iter(ass.values()))
        C.expect("B集弹幕内容" in ass_info["text"] and "A集弹幕内容" not in ass_info["text"],
                 "danmaku attachment is not B")
        max_y = fs.ass_max_y(ass_info["text"])
        C.expect(200 <= max_y <= 490, f"danmaku area 50 not applied (max y {max_y}); area=100 gives 922")
        cid_paths = [r["path"] for r in s.fixtures["tls"].requests if r["host"] == "comment.bilibili.com"]
        C.expect(f"/{D.CID_B}.xml" in cid_paths, f"danmaku must use B's CID: {cid_paths}")
        C.expect(f"/{D.CID_A}.xml" not in cid_paths, f"danmaku must not use A's CID: {cid_paths}")
        return C.info(files=names)


def case_attachments_disabled_for_unavailable_resources() -> dict:
    with _session() as s:
        wb = s.base_wb()
        wb.ctrl.updateParams({"saveDirectory": str(wb.out)})
        wb.submit(S.URL_S)  # Bilibili single without subtitle tracks
        C.expect(wb.wait_entry(lambda r: r.get("status") == "ready" and r.get("coverState") == "ready", 30),
                 f"entry not ready: {wb.row().get('status')} {wb.toasts}")
        wb.ctrl.setInspectorOpen(True)
        wb.pump(0.3)
        controls = _attachment_controls(wb)
        if not controls["withCover"]:
            raise AssertionError("no attachment controls exposed in Inspector (F-02: attachments not wired)")
        subtitle = wb.find(controls["withSubtitle"])
        C.expect(bool(subtitle), "subtitle attachment control missing")
        C.expect(not bool(subtitle[0].isEnabled()),
                 "subtitle attachment must be disabled when the video has no subtitle tracks")
        return C.info(control=controls["withSubtitle"])


CASES = {
    "case_attachment_controls_exist_and_enqueue_children_for_selected_b": case_attachment_controls_exist_and_enqueue_children_for_selected_b,
    "case_attachments_disabled_for_unavailable_resources": case_attachments_disabled_for_unavailable_resources,
}
