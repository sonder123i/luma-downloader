"""Stable baseline acceptance cases (already PASS on the frozen baseline).

Each ``case_<name>`` runs in its own isolated interpreter started by
``isolated_runner.py`` (environment redirected below the group temp dir
before PySide6 is imported).  They must keep passing after every parity fix.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import cases_common as C
from . import fixture_data as D
from . import scenario as S
from . import support as fs


def _session(season: bool = False):
    return C.Session(Path(fs.os.environ["PARITY127_CASE_RUN_DIR"]), season=season)


# ---------------------------------------------------------------------------
# S1  Single selection of B: queued work id and landed file
# ---------------------------------------------------------------------------
def case_select_b_enqueue_produces_b_file() -> dict:
    with _session(season=True) as s:
        wb = s.setup_season()
        S.click_select_only_b(wb)
        S.click_preflight(wb)
        row = wb.row()
        b = next(x for x in row["subItems"] if x["itemKey"] == "season:2")
        C.expect(b.get("qualityState") == "ready", f"B not ready: {b.get('qualityState')}")
        C.expect(480 in [q["value"] for q in b.get("qualities") or []], "480 tier missing for B")
        C.expect(S.enqueue_click(wb), "enqueue button not clickable")
        tasks = S.wait_all_done(wb)
        C.expect(len(tasks) == 1, f"expected exactly one task: {S.task_brief(tasks)}")
        task = tasks[0]
        C.expect(task["status"] == "completed", f"task failed: {task.get('error')}")
        C.expect(D.BV_B in task["url"] and D.BV_A not in task["url"], f"task must target B: {task['url']}")
        files = S.outputs_by_name(wb)
        expected = f"{D.TITLE_B} [{D.BV_B}].mp4"
        C.expect(list(files) == [expected], f"landed files: {list(files)}")
        info = files[expected]
        C.expect((info["video"]["width"], info["video"]["height"]) == (854, 480), f"resolution: {info['video']}")
        C.expect(abs(info["duration"] - 2.2) <= 0.15, f"duration: {info['duration']}")
        C.expect(info["frame_rgb"][2] > 200 and info["frame_rgb"][0] < 40, f"expected blue frame (B): {info['frame_rgb']}")
        C.expect(abs(info["audio_crossing_hz"] - 880) <= 40, f"expected 880 Hz (B): {info['audio_crossing_hz']}")
        C.expect([t["name"] for t in tasks] == [f"{D.SECTION_A} · {D.TITLE_B}"], f"task name: {tasks[0]['name']}")
        extracts = [e["bv"] for e in wb.worker_log() if e.get("kind") == "extract" and e.get("download")]
        C.expect(extracts == [D.BV_B], f"download extractor must read B only: {extracts}")
        C.expect(wb.ctrl._params["saveDirectory"] == str(wb.out), "saveDirectory moved")
        return C.info(file=expected, rgb=info["frame_rgb"], hz=info["audio_crossing_hz"])


def case_select_b_tier_of_a_rejected() -> dict:
    with _session(season=True) as s:
        wb = s.setup_season()
        S.click_select_only_b(wb)
        S.click_preflight(wb)
        wb.ctrl.updateParams({"qualityHeight": 720})
        enqueued = wb.ctrl.enqueueEntry(wb.ctrl.selectedEntryKey)
        wb.pump(0.3)
        detail = {"enqueued": bool(enqueued), "toasts": list(wb.toasts)}
        if enqueued:
            tasks = S.wait_all_done(wb)
            C.expect(all(D.BV_B in t["url"] for t in tasks), f"task must never fall back to A: {S.task_brief(tasks)}")
            C.expect(wb.toasts or any(t.get("status") == "failed" for t in tasks),
                     "silently downgraded/changed tier without explanation")
        else:
            C.expect(any(t["text"] for t in wb.toasts), "refusal must be explained to the user")
        C.expect([p.name for p in wb.output_files() if D.BV_A in p.name] == [],
                 "no A file may be produced while only B is selected")
        return C.info(**detail)


# ---------------------------------------------------------------------------
# S5  Standalone outputs for the current single video
# ---------------------------------------------------------------------------
def case_standalone_subtitle_mode() -> dict:
    with _session() as s:
        wb = s.open_single(S.URL_A)
        wb.ctrl.setInspectorOpen(True)
        wb.pump(0.25)
        info = wb.click("outputMode_subtitle")
        C.expect(info["clicked"], f"subtitle output mode not clickable: {info}")
        C.expect(wb.ctrl.params["outputMode"] == "subtitle", wb.ctrl.params["outputMode"])
        wb.pump(0.2)
        C.expect(wb.visible("track_manual:zh"), "subtitle track choice not visible in subtitle mode")
        C.expect(wb.click("track_manual:zh")["clicked"], "track click failed")
        C.expect(S.enqueue_click(wb), f"enqueue not clickable: {wb.toasts}")
        tasks = S.wait_all_done(wb)
        C.expect(tasks[0]["status"] == "completed", f"task failed: {tasks[0].get('error')}")
        C.expect(tasks[0].get("operation") == "download_subtitle", tasks[0].get("operation"))
        files = S.outputs_by_name(wb)
        expected = f"{D.TITLE_A} · zh（人工）.srt"
        C.expect(list(files) == [expected], f"files: {list(files)}")
        C.expect("A字幕内容" in files[expected]["text"], files[expected]["text"])
        return C.info(file=expected)


def case_standalone_cover_mode() -> dict:
    with _session() as s:
        wb = s.open_single(S.URL_B)
        wb.ctrl.setInspectorOpen(True)
        wb.pump(0.25)
        C.expect(wb.click("outputMode_cover")["clicked"], "cover mode not clickable")
        C.expect(wb.ctrl.params["outputMode"] == "cover", wb.ctrl.params["outputMode"])
        C.expect(S.enqueue_click(wb), f"enqueue not clickable: {wb.toasts}")
        tasks = S.wait_all_done(wb)
        C.expect(tasks[0].get("operation") == "download_cover", tasks[0].get("operation"))
        files = S.outputs_by_name(wb)
        pngs = {n: f for n, f in files.items() if n.lower().endswith(".png")}
        C.expect(len(pngs) == 1, f"files: {list(files)}")
        name, info = next(iter(pngs.items()))
        C.expect(info.get("same_as_sample") == ["B_cover.png"], f"cover mismatch: {name} -> {info.get('same_as_sample')}")
        return C.info(file=name)


def case_standalone_audio_mp3() -> dict:
    with _session() as s:
        wb = s.open_single(S.URL_B)
        C.expect(wb.click("audio-mp3")["clicked"], "mp3 pill not clickable")
        C.expect(wb.ctrl.params["outputMode"] == "audio", wb.ctrl.params["outputMode"])
        C.expect(S.enqueue_click(wb), f"enqueue not clickable: {wb.toasts}")
        tasks = S.wait_all_done(wb)
        C.expect(tasks[0]["status"] == "completed", f"task failed: {tasks[0].get('error')}")
        C.expect(tasks[0].get("operation") == "download_audio", tasks[0].get("operation"))
        files = S.outputs_by_name(wb)
        mp3 = {n: f for n, f in files.items() if n.lower().endswith(".mp3")}
        expected = f"{D.TITLE_B} [{D.BV_B}].mp3"
        C.expect(list(mp3) == [expected], f"files: {list(files)}")
        info = mp3[expected]
        C.expect(info["video"] is None, "mp3 must have no video stream")
        C.expect(abs(info["audio_crossing_hz"] - 880) <= 40, f"expected 880 Hz: {info['audio_crossing_hz']}")
        C.expect(abs(info["duration"] - 2.2) <= 0.2, f"duration: {info['duration']}")
        return C.info(file=expected, hz=info["audio_crossing_hz"])


# ---------------------------------------------------------------------------
# S6  Naming template on the selected B episode
# ---------------------------------------------------------------------------
def case_naming_template_selected_b() -> dict:
    with _session(season=True) as s:
        wb = s.setup_season()
        S.click_select_only_b(wb)
        S.click_preflight(wb)
        ok = wb.ctrl.updateParams({"outputMode": "video", "namingTemplate": "{collection} - {index} - {title}"})
        C.expect(ok, f"template rejected: {wb.rejects}")
        C.expect(S.enqueue_click(wb), f"enqueue not clickable: {wb.toasts}")
        tasks = S.wait_all_done(wb)
        C.expect(tasks[0]["status"] == "completed", f"task failed: {tasks[0].get('error')}")
        files = S.outputs_by_name(wb)
        expected = f"{D.SEASON_TITLE} - 2 - {D.TITLE_B}.mp4"
        C.expect(list(files) == [expected], f"template file name wrong: {list(files)}")
        info = files[expected]
        C.expect(abs(info["duration"] - 2.2) <= 0.15, f"duration: {info['duration']}")
        C.expect(info["frame_rgb"][2] > 200, f"template output must still be B (blue): {info['frame_rgb']}")
        return C.info(file=expected)


# ---------------------------------------------------------------------------
# S7  Restart in the same data directory (tasks, files, history)
# ---------------------------------------------------------------------------
def case_restart_survives() -> dict:
    with _session(season=True) as s:
        wb = s.setup_season()
        S.click_select_only_b(wb)
        S.click_preflight(wb)
        C.expect(S.enqueue_click(wb), f"enqueue not clickable: {wb.toasts}")
        S.wait_all_done(wb)
        files_before = S.outputs_by_name(wb)
        tasks_before = S.task_brief(wb.tasks())
        wb2 = s.reopen()
        tasks_after = wb2.tasks()
        C.expect(len(tasks_after) == len(tasks_before), "tasks must survive a restart")
        completed = [t for t in tasks_after if t.get("status") == "completed"]
        C.expect(bool(completed), f"completed task not restored: {S.task_brief(tasks_after)}")
        expected = str(wb2.out / f"{D.TITLE_B} [{D.BV_B}].mp4")
        C.expect(completed[0].get("filePath") == expected, f"filePath: {completed[0].get('filePath')}")
        C.expect(Path(completed[0]["filePath"]).is_file(), "restored file missing")
        C.expect(S.outputs_by_name(wb2) == files_before, "files changed across restart")
        wb2.ctrl.navigate("history")
        wb2.pump(0.4)
        model = wb2.ctrl.historyArchiveModel
        roles = model.roleNames()
        title_role = next((r for r, name in roles.items() if name == b"title"), None)
        C.expect(title_role is not None, f"history model roles missing title: {roles}")
        titles = [str(model.data(model.index(i, 0), title_role) or "") for i in range(model.rowCount())]
        C.expect(bool(titles), "history archive empty after restart")
        C.expect(any(D.TITLE_B in t or D.TITLE_A in t or "BV1Parity" in t for t in titles),
                 f"history rows do not mention the downloaded work: {titles}")
        return C.info(tasks=len(tasks_after), titles=titles)


CASES = {
    "case_select_b_enqueue_produces_b_file": case_select_b_enqueue_produces_b_file,
    "case_select_b_tier_of_a_rejected": case_select_b_tier_of_a_rejected,
    "case_standalone_subtitle_mode": case_standalone_subtitle_mode,
    "case_standalone_cover_mode": case_standalone_cover_mode,
    "case_standalone_audio_mp3": case_standalone_audio_mp3,
    "case_naming_template_selected_b": case_naming_template_selected_b,
    "case_restart_survives": case_restart_survives,
}
