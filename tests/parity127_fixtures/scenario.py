"""Scenario helpers built on the real QML workbench + real controller/queue/worker.

Every scenario runs inside the isolated process environment (see envsetup) and
its own run directory below .tmp/parity127/独立成品验收套件/work/.  Setup is done
through the real UI where possible (QTest clicks on objectNames) so the tests
are black-box: they observe the model, the queue tasks and the files that land
in the isolated output directory.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from . import fixture_data as D
from . import support as fs

URL_A = f"https://www.bilibili.com/video/{D.BV_A}/?p=1"
URL_B = f"https://www.bilibili.com/video/{D.BV_B}/?p=1"
URL_S = f"https://www.bilibili.com/video/{D.BV_S}/?p=1"
URL_H = f"https://www.bilibili.com/video/{D.BV_H}/?p=1"

TERMINAL = {"completed", "failed", "skipped", "cancelled"}


def _season_rows() -> list[dict]:
    return [
        {"bvid": D.BV_A, "title": D.TITLE_A,
         "page": {"page": 1, "duration": D.DURATION_A_MS // 1000},
         "arc": {"duration": D.DURATION_A_MS // 1000}},
        {"bvid": D.BV_B, "title": D.TITLE_B,
         "page": {"page": 1, "duration": D.DURATION_B_MS // 1000},
         "arc": {"duration": D.DURATION_B_MS // 1000}},
    ]


def new_workbench(run_dir: Path, *, season: bool = True, app=None, fixtures: dict | None = None):
    """Create a Workbench (imports Qt lazily, after envsetup ran)."""
    from .harness import Workbench

    return Workbench(Path(run_dir), season=season, app=app, fixtures=fixtures)


def setup_season(wb, *, timeout: float = 40.0) -> dict:
    """Submit the A/B season link and wait for list + current metadata + cover."""
    wb.cfg_path = wb.cfg
    wb.ctrl.updateParams({"saveDirectory": str(wb.out)})
    wb.submit(URL_A)
    ok = wb.wait_entry(
        lambda r: r.get("mode") == "collection" and len(r.get("subItems") or []) == 2
        and r.get("status") == "ready" and r.get("coverState") == "ready",
        timeout,
    )
    if not ok:
        raise AssertionError(f"season did not become ready: {json.dumps(_row_brief(wb.row()), ensure_ascii=False)} tasks={wb.tasks()}")
    return wb.row()


def _row_brief(row: dict) -> dict:
    return {k: row.get(k) for k in ("entryKey", "title", "durationMs", "mode", "status",
                                    "coverState", "canEnqueue", "selectedCount")} | {
        "subItems": [(s.get("itemKey"), s.get("title"), s.get("checked"), s.get("durationMs"),
                      s.get("qualityState")) for s in (row.get("subItems") or [])]}


def click_select_only_b(wb, *, timeout: float = 15.0) -> dict:
    """Real QML clicks: check B's episode tile, then uncheck the current A tile."""
    row = wb.row()
    subs = {s["itemKey"]: s for s in row.get("subItems") or []}
    if not subs.get("season:2", {}).get("checked"):
        info = wb.click("episode-season:2")
        assert info["clicked"], f"episode-season:2 not clickable: {info}"
    if subs.get("season:1", {}).get("checked"):
        info = wb.click("episode-season:1")
        assert info["clicked"], f"episode-season:1 not clickable: {info}"
    ok = wb.wait_entry(lambda r: [s["itemKey"] for s in r.get("subItems") or [] if s.get("checked")] == ["season:2"], timeout)
    assert ok, f"could not select only B via QML clicks: {_row_brief(wb.row())}"
    return wb.row()


def click_preflight(wb, *, timeout: float = 25.0) -> dict:
    """Click the real '读取所选画质' button and wait for the checked episode checks."""
    ok_vis = wb.wait(lambda: wb.visible("preflightSelected"), 5.0)
    if ok_vis:
        info = wb.click("preflightSelected")
        assert info["clicked"], f"preflight not clickable: {info}"
    ok = wb.wait_entry(
        lambda r: all(s.get("qualityState") == "ready" for s in r.get("subItems") or [] if s.get("checked")),
        timeout,
    )
    assert ok, f"preflight did not finish: {_row_brief(wb.row())} toasts={wb.toasts}"
    return wb.row()


def close_inspector(wb) -> None:
    """Close the slide-out inspector via its own '完成配置' button if open."""
    if not wb.ctrl.inspectorOpen:
        return
    if wb.visible("outputDone"):
        wb.click("outputDone")
    if wb.ctrl.inspectorOpen:
        wb.ctrl.setInspectorOpen(False)
    wb.wait(lambda: not wb.ctrl.inspectorOpen, 3.0)
    wb.pump(0.2)


def enqueue_click(wb) -> bool:
    # The inspector overlay covers the stage: close it first like a user would.
    close_inspector(wb)
    ok = wb.wait(lambda: wb.visible("enqueueEntry"), 3.0)
    if not ok:
        return False
    info = wb.click("enqueueEntry")
    return bool(info["clicked"])


def terminal_tasks(wb) -> list[dict]:
    return [t for t in wb.tasks() if t.get("status") in TERMINAL]


def wait_all_done(wb, *, timeout: float = 45.0) -> list[dict]:
    def done():
        tasks = wb.tasks()
        return bool(tasks) and all(t.get("status") in TERMINAL for t in tasks)

    ok = wb.wait(done, timeout)
    assert ok, f"tasks did not finish in {timeout}s: {[(t.get('name'), t.get('status'), t.get('error')) for t in wb.tasks()]}"
    wb.pump(0.1)
    return wb.tasks()


def task_brief(tasks: list[dict]) -> list[dict]:
    keys = ("name", "url", "operation", "height", "audio_format_id", "area", "subtitle_track",
            "output_stem", "status", "error", "parent_id", "embed")
    return [{k: t.get(k) for k in keys if t.get(k) is not None} for t in tasks]


def outputs_by_name(wb) -> dict[str, dict]:
    out = {}
    for path in wb.output_files():
        out[path.name] = fs.describe_output_file(path)
    return out


def waiting_writer_count(wb) -> int:
    """Number of live runner threads in the fixture worker queue (diagnostics)."""
    return len(wb.queue.active)


def label_main_duration(wb) -> bool:
    """True when the main card shows the given duration text (e.g. '07:47')."""
    return wb.has_visible_text(lambda text, row: text.strip() == D.DURATION_A_MS // 1000 and False)


def qml_meta_duration_text(ms: int) -> str:
    s = int(ms) // 1000
    return f"{s // 60:02d}:{s % 60:02d}"
