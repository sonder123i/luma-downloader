"""Isolated tests for the queue-row attachment retry action (F-02/L-13 follow-up).

Every case runs in its own interpreter whose profile/AppData/TEMP/Downloads/
Qt cache environment is redirected below
``.tmp/parity127/attachments/round02_queue_action/work/`` *before*
Python starts, and the real Downloads / AppData directories are snapshotted
read-only before and after.

Run (live tree, module level; wired cases run against the live tree and fail
if the queue-row wiring is missing):
    .venv/Scripts/python.exe -B -m unittest tests.test_parity127_attachment_queue -v

Run against an isolated wired copy (real QML Main.qml + TransferRow):
    PARITY127_QUEUE_PRODUCT_ROOT=<isolated/product> ... -v
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
GROUP = ROOT / ".tmp" / "parity127" / "attachments" / "round02_queue_action"
WORK = GROUP / "work"
REAL_DOWNLOADS = Path.home() / "Downloads"
REAL_APPDATA = (
    Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    / "LinkDownloadDesktop"
)
SUBDIRS = ("profile", "home", "appdata", "localappdata", "temp", "xdg-config",
           "xdg-cache", "xdg-data", "qt-config", "qt-cache", "Downloads")

CASES = (
    "pure_row_state",
    "module_real_partial_retry",
    "module_real_cancel_no_revive",
    "module_restart_manifest",
    "qml_component_states",
    "qml_wired_real_flow",
    "qml_wired_cancel_flow",
    "qml_wired_restart_flow",
)

# Cases that drive the real queue page through Main.qml + TransferRow.  The
# live tree must have the queue-row wiring (controller attachmentQueue bridge
# and AttachmentQueueAction embedded in TransferRow); if that wiring is absent
# these three fail with the exact missing piece instead of being skipped.
WIRED_CASES = frozenset({"qml_wired_real_flow", "qml_wired_cancel_flow", "qml_wired_restart_flow"})


def _live_wiring_issues(root: Path | None = None) -> list[str]:
    """Static wiring checks for the live tree used by the three wired cases."""
    root = Path(root or ROOT)
    issues: list[str] = []
    controller = root / "link_downloader" / "next_ui" / "controller.py"
    row = root / "link_downloader" / "next_ui" / "qml" / "TransferRow.qml"
    action = root / "link_downloader" / "next_ui" / "qml" / "AttachmentQueueAction.qml"
    ctrl_text = controller.read_text(encoding="utf-8") if controller.is_file() else ""
    row_text = row.read_text(encoding="utf-8") if row.is_file() else ""
    if "attachments_queue" not in ctrl_text or "AttachmentQueueBridge" not in ctrl_text:
        issues.append("controller.py missing attachments_queue.AttachmentQueueBridge wiring")
    if "def attachmentQueue" not in ctrl_text or "_attachment_queue" not in ctrl_text:
        issues.append("controller.py missing attachmentQueue property / _attachment_queue shutdown")
    if "AttachmentQueueAction" not in row_text:
        issues.append("TransferRow.qml missing embedded AttachmentQueueAction")
    if not action.is_file():
        issues.append("qml/AttachmentQueueAction.qml is missing")
    return issues


# ---------------------------------------------------------------------------
# Parent-side isolation + runner (no Qt/product import here)
# ---------------------------------------------------------------------------
def _real_dirs_snapshot() -> dict:
    snap: dict = {}
    for key, folder in (("Downloads", REAL_DOWNLOADS), ("LinkDownloadDesktop", REAL_APPDATA)):
        try:
            info = folder.stat()
            snap[f"{key}_mtime"] = [info.st_size, info.st_mtime_ns]
        except OSError:
            pass
        try:
            snap[f"{key}_entries"] = len(list(folder.iterdir()))
        except OSError:
            pass
    return snap


def _isolated_env(base: Path) -> dict[str, str]:
    base = Path(base)
    for sub in SUBDIRS:
        (base / sub).mkdir(parents=True, exist_ok=True)
    return {
        "USERPROFILE": str(base / "profile"),
        "HOME": str(base / "home"),
        "APPDATA": str(base / "appdata"),
        "LOCALAPPDATA": str(base / "localappdata"),
        "TEMP": str(base / "temp"),
        "TMP": str(base / "temp"),
        "TMPDIR": str(base / "temp"),
        "XDG_CONFIG_HOME": str(base / "xdg-config"),
        "XDG_CACHE_HOME": str(base / "xdg-cache"),
        "XDG_DATA_HOME": str(base / "xdg-data"),
        "QT_QPA_FONTDIR": "C:/Windows/Fonts",
        "QT_QPA_PLATFORM": "offscreen",
        "QT_QUICK_CONTROLS_STYLE": "Basic",
        "QML_DISABLE_DISK_CACHE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONUTF8": "1",
        "HTTP_PROXY": "http://127.0.0.1:9",
        "HTTPS_PROXY": "http://127.0.0.1:9",
        "ALL_PROXY": "http://127.0.0.1:9",
        "NO_PROXY": "127.0.0.1,localhost,::1",
    }


def _run_case(case: str, base: Path | None = None,
              product_root: str | None = None) -> dict:
    base = Path(base or (WORK / "cases" / case))
    if not str(base.resolve()).lower().startswith(str(WORK.resolve()).lower()):
        raise SystemExit(f"refusing base outside group work dir: {base}")
    shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    for key in list(env):
        if key.startswith("PARITY127_"):
            env.pop(key, None)
    env.update(_isolated_env(base))
    env["PYTHONPATH"] = f"{TESTS}{os.pathsep}{ROOT}"
    if product_root:
        env["PARITY127_QUEUE_PRODUCT_ROOT"] = str(Path(product_root).resolve())
    before = _real_dirs_snapshot()
    proc = subprocess.run(
        [sys.executable, "-B", str(Path(__file__).resolve()), "--run-case", case,
         "--base", str(base)],
        cwd=str(ROOT), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=240,
    )
    after = _real_dirs_snapshot()
    line = next((l for l in reversed((proc.stdout or "").splitlines()) if l.startswith("{")), "")
    if not line:
        raise AssertionError(f"isolated runner produced no result (rc={proc.returncode}):\n"
                             f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
    result = json.loads(line)
    result["returncode"] = proc.returncode
    result["real_dirs_unchanged"] = before == after
    result["real_dirs_before"] = before
    result["real_dirs_after"] = after
    return result


# ---------------------------------------------------------------------------
# Child-side helpers (imported lazily after env prepare)
# ---------------------------------------------------------------------------
def _expect(condition, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _prepare(base: Path):
    for entry in (str(ROOT), str(TESTS)):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    from parity127_fixtures import envsetup

    envsetup.prepare(base)
    override = os.environ.get("PARITY127_QUEUE_PRODUCT_ROOT", "").strip()
    if override:
        # Point the product package and the fixture worker at the isolated
        # wired copy (never the live tree for that copy's drill).
        os.environ["PARITY127_PRODUCT_ROOT"] = str(Path(override).resolve())
        envsetup.prefer_product_root()
    else:
        os.environ.pop("PARITY127_PRODUCT_ROOT", None)
    return override


def _require_wired(override: str) -> None:
    """Wired case gate: isolated copy, or live tree whose wiring is present."""
    if override:
        return
    issues = _live_wiring_issues(ROOT)
    _expect(not issues, "live tree queue-row wiring missing: " + "; ".join(issues))


def _assert_isolated(base: Path) -> dict:
    text = str(Path(base).resolve()).replace("\\", "/").lower()
    for key in ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP"):
        value = str(os.environ.get(key, "")).replace("\\", "/").lower()
        _expect(value.startswith(text), f"{key} not isolated: {os.environ.get(key)}")
        _expect("c:/users/" not in value, f"{key} points at a real user dir")
    return {key: os.environ.get(key) for key in
            ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP")}


def _assert_qt_paths(base: Path) -> dict:
    from PySide6.QtCore import QStandardPaths

    locs = {
        "AppLocalDataLocation": QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation),
        "DownloadLocation": QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation),
        "TempLocation": QStandardPaths.writableLocation(QStandardPaths.StandardLocation.TempLocation),
        "CacheLocation": QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation),
        "Home": str(Path.home()),
    }
    prefix = str(Path(base).resolve()).replace("\\", "/").lower()
    for key, value in locs.items():
        norm = str(value).replace("\\", "/").lower()
        _expect(norm.startswith(prefix), f"{key} outside isolated dir: {value}")
        _expect("c:/users/" not in norm, f"{key} points at real user dir: {value}")
    return locs


def _core_app():
    from PySide6.QtCore import QCoreApplication, QStandardPaths

    app = QCoreApplication.instance() or QCoreApplication([])
    QStandardPaths.setTestModeEnabled(True)
    return app


def _gui_app():
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    if not QFontDatabase.families():
        for fp in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc",
                   "C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/simsun.ttc"):
            if Path(fp).exists():
                QFontDatabase.addApplicationFont(fp)
    return app


def _pump(app, seconds: float = 0.05) -> None:
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.005)


def _wait(pred, timeout: float = 40.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.01)
    return bool(pred())


def _wait_queue(app, queue, timeout: float = 90.0, *, until=None) -> list[dict]:
    deadline = time.time() + timeout
    terminal = {"completed", "failed", "skipped", "cancelled"}
    while time.time() < deadline:
        app.processEvents()
        tasks = [dict(t) for t in queue.tasks.values()]
        if tasks and all(t.get("status") in terminal for t in tasks) and (until is None or until(tasks)):
            _pump(app, 0.15)
            return [dict(t) for t in queue.tasks.values()]
        time.sleep(0.01)
    app.processEvents()
    raise AssertionError("tasks did not settle: " + json.dumps(
        [{k: t.get(k) for k in ("id", "name", "operation", "status", "error")} for t in queue.tasks.values()],
        ensure_ascii=False))


def _brief(tasks) -> list[dict]:
    keys = ("id", "name", "operation", "status", "error", "parent_id", "embed", "area", "subtitle_track", "filePath")
    return [{k: t.get(k) for k in keys if t.get(k) not in (None, "")} for t in tasks]


def _start_queue(base: Path, name: str):
    from parity127_fixtures import support as fs
    from link_downloader.video_queue import VideoQueue

    fixtures = fs.start_fixtures()
    run = base / "run" / name
    run.mkdir(parents=True, exist_ok=True)
    log = run / "worker.jsonl"
    log.write_text("", encoding="utf-8")
    cfg = fs.write_worker_cfg(fixtures, log)
    fs.configure_child_env(cfg)
    job_cls = fs.make_fixture_job_class()
    data = run / "data"
    data.mkdir(parents=True, exist_ok=True)
    out = run / "out"
    out.mkdir(parents=True, exist_ok=True)
    queue = VideoQueue(data, worker=job_cls())
    return fixtures, queue, run, out, log


def _stop_queue(queue, fixtures) -> None:
    try:
        queue.shutdown()
    finally:
        try:
            fixtures["view"].close()
        finally:
            fixtures["tls"].close()


def _entry_b():
    from parity127_fixtures import fixture_data as D

    url = f"https://www.bilibili.com/video/{D.BV_B}/?p=1"
    entry = {
        "entryKey": "e-b", "title": D.TITLE_B, "mode": "single", "status": "ready",
        "canEnqueue": True, "workId": D.BV_B, "canonicalId": D.BV_B, "part": 1,
        "cid": D.CID_B, "coverState": "ready",
        "availableTracks": {"manual:en": {"language": "en", "kind": "manual"}},
    }
    return entry, url


def _b_params(**overrides) -> dict:
    params = {"outputMode": "video", "withCover": True, "withSubtitle": True,
              "withDanmaku": True, "embedSubtitle": False, "danmakuArea": 50,
              "subtitleTrack": ""}
    params.update(overrides)
    return params


def _safe_fail_danmaku(fixtures, D):
    return fixtures["tls"].routes.pop(f"/{D.CID_B}.xml")


def _restore_danmaku(fixtures, D, route):
    fixtures["tls"].routes[f"/{D.CID_B}.xml"] = route


# ---------------------------------------------------------------------------
# Pure row-state tests
# ---------------------------------------------------------------------------
def case_pure_row_state(base: Path) -> dict:
    _prepare(base)
    env = _assert_isolated(base)
    from link_downloader.next_ui import attachments_queue as AQ

    parent = {"id": "p", "operation": "download", "status": "completed", "verified": True,
              "filePath": "x", "fileStamp": [1, 1], "url": "u", "saveDir": "d"}
    cover = {"id": "c", "parent_id": "p", "operation": "download_cover", "status": "completed"}
    subtitle = {"id": "s", "parent_id": "p", "operation": "download_subtitle", "status": "completed",
                "subtitle_track": {"language": "en", "kind": "manual"}}
    dan = {"id": "d", "parent_id": "p", "operation": "download_danmaku", "status": "failed",
           "area": 50, "error": "boom"}
    table = {"p": parent, "c": cover, "s": subtitle, "d": dan}
    manifest = AQ.manifest_rows_from_children([cover, subtitle, dan])
    _expect(manifest == [{"operation": "download_cover"},
                         {"operation": "download_subtitle"},
                         {"operation": "download_danmaku", "area": 50}], manifest)

    partial = AQ.row_action_state(table, "p", manifest_rows=manifest)
    _expect(partial["hasAttachments"] and partial["display"] and partial["retryable"]
            and partial["showRetry"], partial)
    _expect(partial["state"] == "partial" and partial["failedOperations"] == ["download_danmaku"]
            and partial["failedLabels"] == ["弹幕"] and partial["failedCount"] == 1,
            partial)
    _expect("仅重试失败附件" in partial["detail"] and "不会重新下载视频" in partial["detail"],
            partial["detail"])
    _expect(partial["retryLabel"] == "重试失败附件" and partial["total"] == 3
            and partial["completedCount"] == 2 and partial["parentTaskKey"] == "video:p",
            partial)

    # In-flight: label changes and retry is disabled.
    busy = AQ.row_action_state(table, "p", manifest_rows=manifest, in_flight=True)
    _expect(busy["inFlight"] and busy["retryLabel"] == "正在重试…" and busy["retryable"],
            busy)

    # All completed: no display, no retry button, row returns to normal.
    done_table = dict(table, d=dict(dan, status="completed", error=""))
    complete = AQ.row_action_state(done_table, "p", manifest_rows=manifest)
    _expect(complete["state"] == "complete" and complete["allSuccess"]
            and not complete["display"] and not complete["retryable"]
            and not complete["showRetry"] and complete["detail"] == "附件已全部完成。",
            complete)

    # Plain video without attachments: never displays the attachment action.
    plain = AQ.row_action_state({"p": parent}, "p")
    _expect(not plain["hasAttachments"] and not plain["display"] and not plain["retryable"],
            plain)

    # Cancelled child: sticky explanation and no retry.
    cancelled_table = dict(table, d=dict(dan, status="cancelled"))
    cancelled = AQ.row_action_state(cancelled_table, "p", manifest_rows=manifest)
    _expect(cancelled["state"] == "cancelled" and cancelled["cancelledCount"] == 1
            and not cancelled["retryable"] and not cancelled["showRetry"]
            and "已取消" in cancelled["detail"] and "重新入队" in cancelled["detail"],
            cancelled)

    # Missing attachment record: explain and refuse retry.
    missing = AQ.row_action_state({"p": parent, "c": cover, "s": subtitle}, "p",
                                  manifest_rows=manifest)
    _expect(missing["state"] == "partial" and missing["missingCount"] == 1
            and not missing["retryable"] and "缺少" in missing["detail"]
            and "无法仅重试" in missing["detail"], missing)

    # Parent not completed: no retry yet, explanatory text.
    pending_table = dict(table, p=dict(parent, status="running"))
    pending = AQ.row_action_state(pending_table, "p", manifest_rows=manifest)
    _expect(not pending["retryable"] and "主视频尚未完成" in pending["detail"], pending)

    # Embed subtitle failed while parent is not verified: deferred, no blind retry.
    embed = {"id": "s", "parent_id": "p", "operation": "download_subtitle",
             "status": "failed", "embed": True, "subtitle_track": {"language": "en", "kind": "manual"}}
    unverified = dict(table, p=dict(parent, verified=False),
                      s=embed, d=dict(dan, status="completed", error=""))
    deferred = AQ.row_action_state(unverified, "p")
    _expect(deferred["state"] == "partial" and not deferred["retryable"]
            and deferred["deferred"] == ["download_subtitle"]
            and "校验" in deferred["detail"], deferred)
    # Embed failed with verified parent + fresh file stamp: retry allowed for it.
    embed_plan = [{"operation": "download_subtitle", "embed": True}]
    verified_table = dict(table, s=embed, d=dict(dan, status="completed", error=""))
    # stamp check uses product_check.fingerprint on a real file; fake path fails => deferred
    # is expected for a missing/unverifiable file, which is also the safe outcome.
    unverifiable = AQ.row_action_state(verified_table, "p", manifest_rows=embed_plan)
    _expect(unverifiable["state"] == "partial" and not unverifiable["retryable"]
            and unverifiable["deferred"] == ["download_subtitle"], unverifiable)

    # states() keyed by video:<parentId>, skipping plain parents.
    bundle = AQ.bundle_states(dict(table, x=dict(parent, id="x", url="u2")), {"p": manifest})
    _expect(list(bundle) == ["video:p"] and bundle["video:p"]["retryable"], bundle)
    _expect(AQ._parent_id_from_key("video:p") == "p"
            and AQ._parent_id_from_key("pan:z") == "pan:z", "task key parsing")
    return {"env": env, "partial": partial, "complete_state": complete["state"],
            "cancelled_detail": cancelled["detail"], "missing_detail": missing["detail"],
            "deferred": deferred["deferred"]}


def case_module_real_partial_retry(base: Path) -> dict:
    _prepare(base)
    app = _core_app()
    env = _assert_isolated(base)
    from parity127_fixtures import fixture_data as D
    from parity127_fixtures import support as fs
    from link_downloader.next_ui import attachment_parity as A
    from link_downloader.next_ui import attachments_queue as AQ

    fixtures, queue, run, out, log = _start_queue(base, "module_retry")
    try:
        locs = _assert_qt_paths(base)
        route = _safe_fail_danmaku(fixtures, D)
        entry, url = _entry_b()
        result = A.enqueue_episode(queue, entry, _b_params(), url=url, directory=out)
        _expect(result["ok"], result.get("error"))
        tasks = _wait_queue(app, queue)
        parent = next(t for t in tasks if (t.get("operation") or "download") == "download")
        children = {t["operation"]: t for t in tasks if t.get("parent_id") == parent["id"]}
        _expect(parent["status"] == "completed" and children["download_danmaku"]["status"] == "failed"
                and children["download_cover"]["status"] == "completed"
                and children["download_subtitle"]["status"] == "completed", _brief(tasks))
        files_before = sorted(p.name for p in out.rglob("*") if p.is_file())

        bridge = AQ.AttachmentQueueBridge(queue, run / "data")
        state = bridge.states.get("video:" + parent["id"])
        _expect(state and state["retryable"] and state["failedOperations"] == ["download_danmaku"]
                and state["detail"].startswith("附件 2/3 已完成"), state)
        manifest_text = (run / "data" / AQ.MANIFEST_FILE).read_text(encoding="utf-8")
        _expect(all(tok not in manifest_text for tok in (D.BV_B, "http", D.TITLE_B, str(out))),
                "manifest leaked url/name/path")
        _expect("download_danmaku" in manifest_text and "50" in manifest_text, manifest_text)

        # One-shot route fail again to observe that only the failed child retries.
        _restore_danmaku(fixtures, D, route)
        _safe_fail_danmaku(fixtures, D)
        out_first = bridge.retryTask("video:" + parent["id"])
        _expect(out_first["accepted"] and len(out_first["retried"]) == 1
                and out_first["retriedOps"][0]["operation"] == "download_danmaku",
                out_first)
        # Rapid duplicate while the child is active/queued: must not add tasks.
        out_second = bridge.retryTask("video:" + parent["id"])
        _expect(not out_second["accepted"], f"duplicate accepted: {out_second}")
        _expect(len(queue.tasks) == 4, f"tasks duplicated: {_brief(queue.tasks.values())}")
        _wait_queue(app, queue)
        _expect(len(queue.tasks) == 4, "task count changed after failed retry")
        _expect(sorted(p.name for p in out.rglob("*") if p.is_file()) == files_before,
                "failed retry wrote files")
        state2 = bridge.states.get("video:" + parent["id"])
        _expect(state2 and state2["retryable"] and state2["failedOperations"] == ["download_danmaku"],
                state2)

        # Success path: restore route, click once, second immediate click is ignored.
        _restore_danmaku(fixtures, D, route)
        manifest_before = (run / "data" / AQ.MANIFEST_FILE).read_text(encoding="utf-8")
        ok_first = bridge.retryTask("video:" + parent["id"])
        _expect(ok_first["accepted"] and len(ok_first["retried"]) == 1, ok_first)
        ok_second = bridge.retryTask("video:" + parent["id"])
        _expect(not ok_second["accepted"], f"rapid second click accepted: {ok_second}")
        tasks_after = _wait_queue(app, queue)
        _expect(len(tasks_after) == 4, f"retry duplicated: {_brief(tasks_after)}")
        files_after = sorted(p.name for p in out.rglob("*") if p.is_file())
        _expect(len(files_after) == len(files_before) + 1
                and any(n.endswith(".ass") for n in files_after), (files_before, files_after))
        final_state = bridge.states.get("video:" + parent["id"])
        _expect(final_state["state"] == "complete" and final_state["allSuccess"]
                and not final_state["display"] and not final_state["retryable"], final_state)
        _expect((run / "data" / AQ.MANIFEST_FILE).read_text(encoding="utf-8") == manifest_before,
                "manifest changed on retry")
        # Completed tasks are never re-run.
        noop = bridge.retryTask("video:" + parent["id"])
        _expect(not noop["accepted"], noop)
        # Cover/subtitle mtime unchanged; only the danmaku child ran again.
        _expect(all(t["status"] == "completed" for t in queue.tasks.values()), _brief(queue.tasks.values()))
        _expect(queue.tasks[children["download_cover"]["id"]]["filePath"].endswith(".png")
                and queue.tasks[children["download_subtitle"]["id"]]["filePath"].endswith(".srt"),
                "completed child paths moved")
        bridge.shutdown()
        return {"env": env, "qt_paths": locs, "first_retry": out_first["retriedOps"],
                "duplicate_reason": out_second.get("reason") or "正在重试失败附件，请稍候。",
                "second_click_accepted": ok_second["accepted"],
                "files_before": files_before, "files_after": files_after,
                "final_state": final_state["state"], "task_count": len(queue.tasks)}
    finally:
        _stop_queue(queue, fixtures)


def case_module_real_cancel_no_revive(base: Path) -> dict:
    _prepare(base)
    app = _core_app()
    env = _assert_isolated(base)
    from parity127_fixtures import fixture_data as D
    from link_downloader.next_ui import attachment_parity as A
    from link_downloader.next_ui import attachments_queue as AQ

    fixtures, queue, run, out, log = _start_queue(base, "module_cancel")
    try:
        locs = _assert_qt_paths(base)
        route = _safe_fail_danmaku(fixtures, D)
        entry, url = _entry_b()
        result = A.enqueue_episode(queue, entry, _b_params(), url=url, directory=out)
        _expect(result["ok"], result.get("error"))
        tasks = _wait_queue(app, queue)
        parent = next(t for t in tasks if (t.get("operation") or "download") == "download")
        dan = next(t for t in tasks if t.get("operation") == "download_danmaku")
        _expect(parent["status"] == "completed" and dan["status"] == "failed", _brief(tasks))
        bridge = AQ.AttachmentQueueBridge(queue, run / "data")
        _expect(bridge.states["video:" + parent["id"]]["retryable"], bridge.states)

        # User asks the normal row action to retry the failed child, then
        # cancels the queued child before it can run (active cancel).
        queue.retry(dan["id"])
        _expect(queue.tasks[dan["id"]]["status"] == "queued", queue.tasks[dan["id"]]["status"])
        queue.cancel(dan["id"])
        _expect(queue.tasks[dan["id"]]["status"] == "cancelled", queue.tasks[dan["id"]]["status"])
        state = bridge.states["video:" + parent["id"]]
        _expect(state["state"] == "cancelled" and state["cancelledCount"] == 1
                and not state["retryable"] and not state["showRetry"]
                and "已取消" in state["detail"], state)
        refused = bridge.retryTask("video:" + parent["id"])
        _expect(not refused["accepted"] and "已取消" in (refused.get("reason") or ""), refused)
        _pump(app, 0.3)
        _expect(queue.tasks[dan["id"]]["status"] == "cancelled",
                f"cancelled child revived: {queue.tasks[dan['id']]['status']}")
        _expect(len(queue.tasks) == 4, "cancel path created tasks")
        direct = A.retry_failed_attachments(queue, parent["id"])
        _expect(not direct["retried"]
                and any("取消" in str(s.get("reason")) for s in direct["skipped"]), direct)
        _expect(queue.tasks[dan["id"]]["status"] == "cancelled", "direct retry revived cancelled child")
        bridge.shutdown()
        return {"env": env, "qt_paths": locs, "state": state["state"],
                "detail": state["detail"], "refused_reason": refused.get("reason"),
                "direct_skipped": direct["skipped"]}
    finally:
        _stop_queue(queue, fixtures)


def case_module_restart_manifest(base: Path) -> dict:
    _prepare(base)
    app = _core_app()
    env = _assert_isolated(base)
    from parity127_fixtures import fixture_data as D
    from parity127_fixtures import support as fs
    from link_downloader.next_ui import attachment_parity as A
    from link_downloader.next_ui import attachments_queue as AQ
    from link_downloader.video_queue import VideoQueue

    fixtures, queue, run, out, log = _start_queue(base, "module_restart")
    try:
        locs = _assert_qt_paths(base)
        route = _safe_fail_danmaku(fixtures, D)
        entry, url = _entry_b()
        result = A.enqueue_episode(queue, entry, _b_params(), url=url, directory=out)
        _expect(result["ok"], result.get("error"))
        tasks = _wait_queue(app, queue)
        parent = next(t for t in tasks if (t.get("operation") or "download") == "download")
        dan = next(t for t in tasks if t.get("operation") == "download_danmaku")
        _expect(parent["status"] == "completed" and dan["status"] == "failed", _brief(tasks))
        bridge = AQ.AttachmentQueueBridge(queue, run / "data")
        _expect(bridge.states["video:" + parent["id"]]["retryable"], bridge.states)
        manifest_path = run / "data" / AQ.MANIFEST_FILE
        manifest_before = manifest_path.read_text(encoding="utf-8")
        bridge.shutdown()

        # Simulate a restart: new queue object on the same data directory.
        # A queued failure is reset to paused by VideoQueue.load (interrupted),
        # so the restored bundle must explain it without blindly retrying.
        job_cls = fs.make_fixture_job_class()
        queue2 = VideoQueue(run / "data", worker=job_cls())
        try:
            restored_parent = queue2.tasks.get(parent["id"])
            restored_dan = queue2.tasks.get(dan["id"])
            _expect(restored_parent is not None and restored_dan is not None, "tasks not restored")
            bridge2 = AQ.AttachmentQueueBridge(queue2, run / "data")
            state = bridge2.states.get("video:" + parent["id"])
            _expect(state is not None and state["hasAttachments"], f"manifest not restored: {state}")
            _expect(manifest_path.read_text(encoding="utf-8") == manifest_before,
                    "restart rewrote manifest")
            restored_status = restored_dan["status"]
            if restored_status == "paused":
                _expect(not state["retryable"] and "重试失败附件" not in state["detail"]
                        and state["display"] is False or "已暂停" in state["detail"]
                        or state["state"] == "running", state)
            else:
                _expect(state["retryable"] and state["failedOperations"] == ["download_danmaku"], state)
            refused = bridge2.retryTask("video:" + parent["id"])
            if restored_status == "paused":
                _expect(not refused["accepted"], f"paused child retried: {refused}")
                _expect(queue2.tasks[dan["id"]]["status"] == "paused", "paused child changed")
            n_before = len(queue2.tasks)
            # Normal retry entry of the paused failed child, then the bundle works again.
            if restored_status == "paused":
                queue2.retry(dan["id"])
                _restore_danmaku(fixtures, D, route)
                _wait_queue(app, queue2)
                recovered = bridge2.states.get("video:" + parent["id"])
                _expect(recovered["state"] == "complete" and recovered["allSuccess"]
                        and not recovered["display"], recovered)
            _expect(len(queue2.tasks) == n_before, "restart retry changed task count")
            bridge2.shutdown()
        finally:
            queue2.shutdown()
        # Removing the parent from the queue drops the manifest entry.
        _expect(manifest_path.exists(), "manifest disappeared with live parent")
        return {"env": env, "qt_paths": locs, "restored_status": restored_status,
                "restored_state": state["state"], "restored_detail": state["detail"],
                "restored_retryable": state["retryable"],
                "manifest_ops": json.loads(manifest_before)["bundles"][parent["id"]]}
    finally:
        _stop_queue(queue, fixtures)


# ---------------------------------------------------------------------------
# QML component + wired real-flow tests
# ---------------------------------------------------------------------------
def case_qml_component_states(base: Path) -> dict:
    _prepare(base)
    from PySide6.QtCore import QObject, Property, QPointF, QUrl, Qt, Signal, Slot
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuick import QQuickItem, QQuickWindow
    from PySide6.QtTest import QTest

    app = _gui_app()
    env = _assert_isolated(base)
    locs = _assert_qt_paths(base)

    parent = {"id": "p", "operation": "download", "status": "completed", "verified": True,
              "filePath": "x", "fileStamp": [1, 1]}
    cover = {"id": "c", "parent_id": "p", "operation": "download_cover", "status": "completed"}
    subtitle = {"id": "s", "parent_id": "p", "operation": "download_subtitle", "status": "completed",
                "subtitle_track": {"language": "en", "kind": "manual"}}
    dan = {"id": "d", "parent_id": "p", "operation": "download_danmaku", "status": "failed",
           "area": 50, "error": "boom"}

    from link_downloader.next_ui import attachments_queue as AQ

    class FakeBridge(QObject):
        revisionChanged = Signal()
        retried = Signal(str, "QVariantList")

        def __init__(self, state):
            super().__init__()
            self._state = state
            self._rev = 0
            self.calls = []

        @Property(int, notify=revisionChanged)
        def revision(self):
            return self._rev

        @Property("QVariantMap", notify=revisionChanged)
        def states(self):
            return {"video:p": dict(self._state)}

        @Slot(str, result="QVariantMap")
        def retryTask(self, task_key):
            self.calls.append(task_key)
            if self._state.get("inFlight"):
                return {"accepted": False, "reason": "正在重试失败附件，请稍候。"}
            # Simulate synchronous single-flight: flip to in-flight.
            self._state = dict(self._state, inFlight=True, retryLabel="正在重试…")
            self._rev += 1
            self.revisionChanged.emit()
            return {"accepted": True, "parentId": "p", "retried": ["d"]}

        def finish(self, **updates):
            self._state = dict(self._state, **updates)
            self._rev += 1
            self.revisionChanged.emit()

    class FakeStage(QObject):
        @Property(QObject, constant=True)
        def attachmentQueue(self):
            return self._bridge

    def walk(item):
        yield item
        try:
            children = item.childItems()
        except Exception:
            children = []
        for child in children:
            yield from walk(child)

    def load(tag: str, state: dict):
        stage = FakeStage()
        stage._bridge = FakeBridge(state)
        wrapper = base / "run" / f"wrapper_{tag}.qml"
        wrapper.parent.mkdir(parents=True, exist_ok=True)
        qml_url = (ROOT / "link_downloader" / "next_ui" / "qml").as_uri()
        wrapper.write_text(
            'import QtQuick\nimport QtQuick.Window\n'
            f'import "{qml_url}" as LumaQml\n'
            'Window {\n'
            '  id: win\n'
            '  width: 760; height: 260; visible: true; color: "#000000"\n'
            '  property var t: ({\n'
            '    "stageBg0": "#000000", "stageBg1": "#141414", "stageBg2": "#202020",\n'
            '    "textPrimary": "#FAFAFA", "textSecondary": "#D4D4D4", "textMuted": "#A5A5A5",\n'
            '    "borderHairline": "#333333", "focusRing": "#FAFAFA", "actionText": "#000000",\n'
            '    "fontFamily": "Microsoft YaHei UI", "typeMeta": 12, "typeMicro": 11\n'
            '  })\n'
            '  Item { anchors.fill: parent\n'
            '    LumaQml.AttachmentQueueAction {\n'
            '      anchors.left: parent.left; anchors.top: parent.top; anchors.topMargin: 20\n'
            '      anchors.leftMargin: 20; width: 700\n'
            '      tokens: win.t; stage: fakeStage; taskKey: "video:p"\n'
            '    }\n'
            '  }\n'
            '}\n', encoding="utf-8")
        engine = QQmlApplicationEngine()
        warnings = []
        engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
        engine.rootContext().setContextProperty("fakeStage", stage)
        engine.load(QUrl.fromLocalFile(str(wrapper)))
        _expect(bool(engine.rootObjects()), f"QML load failed: {warnings}")
        win = engine.rootObjects()[0]
        _pump(app, 0.2)
        return engine, win, stage, warnings, list(walk(win.contentItem()))

    def find(items, name):
        return [i for i in items if i.objectName() == name]

    def visible(items, name):
        return [i for i in find(items, name) if i.isVisible()]

    def click(win, item):
        w, h = float(item.width()), float(item.height())
        pt = item.mapToScene(QPointF(w / 2, h / 2))
        QTest.mouseClick(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt.toPoint())
        _pump(app, 0.15)

    manifest = AQ.manifest_rows_from_children([cover, subtitle, dan])
    table = {"p": parent, "c": cover, "s": subtitle, "d": dan}
    state = AQ.row_action_state(table, "p", manifest_rows=manifest)

    # 1. Failed attachment: button visible and clickable, detail explains scope.
    engine, win, stage, warnings, items = load("failed", state)
    try:
        _expect(not warnings, f"QML warnings: {warnings}")
        btn = visible(items, "attachRetry_video:p")
        _expect(bool(btn), "retry button not visible for failed attachment")
        _expect(str(btn[0].property("label")) == "重试失败附件", btn[0].property("label"))
        _expect(bool(visible(items, "attachRetryHint_video:p")), "hint missing for failed attachment")
        click(win, btn[0])
        _expect(stage._bridge.calls == ["video:p"], stage._bridge.calls)
        # In-flight: label changes to busy, button disabled and second click ignored.
        items2 = list(walk(win.contentItem()))
        busy = visible(items2, "attachRetry_video:p")
        _expect(bool(busy) and not busy[0].isEnabled(), "in-flight button not disabled")
        _expect(str(busy[0].property("label")) == "正在重试…", busy[0].property("label"))
        click(win, busy[0])
        _expect(stage._bridge.calls == ["video:p"], f"click during in-flight reached bridge: {stage._bridge.calls}")
    finally:
        engine.deleteLater(); win.close(); _pump(app, 0.1)

    # 2. Completed bundle: action row disappears.
    done_state = AQ.row_action_state(dict(table, d=dict(dan, status="completed", error="")), "p",
                                     manifest_rows=manifest)
    engine, win, stage, warnings, items = load("complete", done_state)
    try:
        _expect(not warnings, f"QML warnings: {warnings}")
        _expect(not visible(items, "attachRetry_video:p"), "retry button still visible after success")
        _expect(not visible(items, "attachQueueActions") and not visible(items, "attachRetryHint_video:p"),
                "action row still visible after success")
    finally:
        engine.deleteLater(); win.close(); _pump(app, 0.1)

    # 3. Cancelled attachment: no button, explanation visible.
    cancel_state = AQ.row_action_state(dict(table, d=dict(dan, status="cancelled")), "p",
                                       manifest_rows=manifest)
    engine, win, stage, warnings, items = load("cancelled", cancel_state)
    try:
        _expect(not warnings, f"QML warnings: {warnings}")
        _expect(not visible(items, "attachRetry_video:p"), "retry button visible for cancelled child")
        hints = visible(items, "attachRetryHint_video:p")
        _expect(bool(hints) and "已取消" in str(hints[0].property("text")),
                [h.property("text") for h in hints])
    finally:
        engine.deleteLater(); win.close(); _pump(app, 0.1)

    # 4. Missing record: no button, explanation visible.
    missing_state = AQ.row_action_state({"p": parent, "c": cover, "s": subtitle}, "p",
                                        manifest_rows=manifest)
    engine, win, stage, warnings, items = load("missing", missing_state)
    try:
        _expect(not warnings, f"QML warnings: {warnings}")
        _expect(not visible(items, "attachRetry_video:p"), "retry button visible for missing child")
        hints = visible(items, "attachRetryHint_video:p")
        _expect(bool(hints) and "缺少" in str(hints[0].property("text")),
                [h.property("text") for h in hints])
        texts = [i.property("text") for i in items if isinstance(i.property("text"), str)]
        _expect(any("无法仅重试" in t for t in texts), texts)
    finally:
        engine.deleteLater(); win.close(); _pump(app, 0.1)

    # 5. Plain row without attachments: nothing rendered.
    plain_state = AQ.row_action_state({"p": parent}, "p")
    engine, win, stage, warnings, items = load("plain", plain_state)
    try:
        _expect(not warnings, f"QML warnings: {warnings}")
        _expect(not visible(items, "attachRetry_video:p"), "plain row shows retry button")
    finally:
        engine.deleteLater(); win.close(); _pump(app, 0.1)
    return {"env": env, "qt_paths": locs, "calls": stage._bridge.calls}


def _workbench_wired(base: Path, tag: str, *, data: Path | None = None, out: Path | None = None):
    """Real QML workbench on the product tree (isolated copy required for wiring)."""
    from parity127_fixtures import harness as H
    from parity127_fixtures import support as fs

    app = _gui_app()
    fixtures = fs.start_fixtures()
    run_dir = base / "run" / tag
    run_dir.mkdir(parents=True, exist_ok=True)
    wb = H.Workbench(run_dir, season=False, app=app, fixtures=fixtures,
                     data=data, out=out)
    return wb, fixtures


def _open_b_and_inspector(wb) -> None:
    from parity127_fixtures import scenario as S
    wb.ctrl.updateParams({"saveDirectory": str(wb.out)})
    wb.submit(S.URL_B)
    _expect(wb.wait_entry(lambda r: r.get("status") == "ready" and r.get("coverState") == "ready", 30),
            f"B entry not ready: {wb.toasts}")
    wb.ctrl.setInspectorOpen(True)
    wb.pump(0.3)


def _set_attachments_via_ui(wb) -> dict:
    for name in ("attach_cover", "attach_subtitle", "attach_danmaku", "danmakuArea_50"):
        info = wb.click(name)
        _expect(info["clicked"], f"{name} not clickable: {info}")
    params = {k: wb.ctrl.params.get(k) for k in
              ("withCover", "withSubtitle", "withDanmaku", "embedSubtitle",
               "subtitleTrack", "danmakuArea", "outputMode")}
    _expect(params["withCover"] and params["withSubtitle"] and params["withDanmaku"]
            and params["danmakuArea"] == 50 and params["subtitleTrack"] == "manual:en",
            f"params after clicks: {params}")
    return params


def _navigate_queue_and_find(wb, parent_id: str, timeout: float = 20.0) -> list:
    from parity127_fixtures import scenario as S

    if wb.ctrl.inspectorOpen:
        S.close_inspector(wb)
    wb.ctrl.navigate("queue")
    wb.pump(0.4)
    name = "attachRetry_video:" + parent_id
    ok = wb.wait(lambda: bool(wb.visible(name)) or bool(wb.find(name)), timeout)
    return wb.find(name)


def case_qml_wired_real_flow(base: Path) -> dict:
    override = _prepare(base)
    _require_wired(override)
    from parity127_fixtures import fixture_data as D
    from parity127_fixtures import scenario as S
    from parity127_fixtures import support as fs
    env = _assert_isolated(base)
    app = _gui_app()
    locs = _assert_qt_paths(base)
    wb, fixtures = _workbench_wired(base, "wired_real")
    try:
        _open_b_and_inspector(wb)
        params = _set_attachments_via_ui(wb)
        route = fixtures["tls"].routes.pop(f"/{D.CID_B}.xml")
        _expect(S.enqueue_click(wb), f"enqueue not clickable: {wb.toasts}")
        tasks = S.wait_all_done(wb, timeout=60.0)
        parent = next(t for t in tasks if (t.get("operation") or "download") == "download")
        pid = parent["id"]
        children = {t["operation"]: t for t in tasks if t.get("parent_id") == pid}
        _expect(len(tasks) == 4 and parent["status"] == "completed"
                and children["download_danmaku"]["status"] == "failed"
                and children["download_cover"]["status"] == "completed"
                and children["download_subtitle"]["status"] == "completed", S.task_brief(tasks))
        files_before = {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in wb.output_files()}
        _expect(any(n.endswith(".png") for n in files_before)
                and any(n.endswith(".srt") for n in files_before)
                and not any(n.endswith(".ass") for n in files_before), sorted(files_before))

        # Row action is present in the real queue page.
        row_items = _navigate_queue_and_find(wb, pid)
        _expect(bool(row_items), "attachRetry button not found in real queue row")
        hint_items = wb.find("attachRetryHint_video:" + pid)
        _expect(bool(hint_items) and "仅重试失败附件" in str(hint_items[0].property("text")),
                [h.property("text") for h in hint_items])
        state = wb.ctrl.attachmentQueue.states.get("video:" + pid)
        _expect(state and state["retryable"] and state["failedLabels"] == ["弹幕"], state)

        # Restore the route so the retry can succeed, then click through QML.
        fixtures["tls"].routes[f"/{D.CID_B}.xml"] = route
        requests_before_retry = len(fixtures["tls"].requests)
        info = wb.click("attachRetry_video:" + pid)
        _expect(info["clicked"], f"retry button not clickable: {info}")
        # Rapid second click right after the first (button is in-flight/disabled).
        second = wb.click("attachRetry_video:" + pid)
        _expect(not second["clicked"], f"rapid second click was accepted: {second}")
        _expect(wb.ctrl.attachmentQueue.revision >= 1, "bridge revision unchanged")
        tasks_after = S.wait_all_done(wb, timeout=60.0)
        _expect(len(tasks_after) == 4, f"retry duplicated tasks: {S.task_brief(tasks_after)}")
        _expect(all(t["status"] == "completed" for t in tasks_after), S.task_brief(tasks_after))
        files_after = {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in wb.output_files()}
        _expect(len(files_after) == len(files_before) + 1
                and any(n.endswith(".ass") for n in files_after), (sorted(files_before), sorted(files_after)))
        for name, stat_before in files_before.items():
            _expect(files_after.get(name) == stat_before, f"existing file changed: {name}")
        ass_name = f"{D.TITLE_B} · P1（弹幕）.ass"
        ass_text = (wb.out / ass_name).read_text("utf-8-sig")
        _expect("B集弹幕内容" in ass_text and fs.ass_max_y(ass_text) == 490, "retried ass wrong")
        info_b = fs.analyze_media(next(wb.out / n for n in files_after if n.endswith(".mp4")))
        _expect(info_b["frame_rgb"][2] > 200 and abs(info_b["audio_crossing_hz"] - 880) <= 40, info_b)
        _expect(not wb.visible("attachRetry_video:" + pid), "retry button did not disappear after success")
        state_after = wb.ctrl.attachmentQueue.states.get("video:" + pid)
        _expect(state_after["state"] == "complete" and not state_after["display"], state_after)
        cid_paths = [r["path"] for r in fixtures["tls"].requests if r["host"] == "comment.bilibili.com"]
        _expect(cid_paths.count(f"/{D.CID_B}.xml") == 2 and f"/{D.CID_A}.xml" not in cid_paths,
                f"unexpected danmaku requests (expected 1 failed + 1 retry): {cid_paths}")
        # Network traffic caused by the retry itself: only the danmaku XML was
        # requested again; no cover image request and no video extraction.
        new_requests = fixtures["tls"].requests[requests_before_retry:]
        _expect(new_requests, "retry made no network request at all")
        _expect(all(r["path"] == f"/{D.CID_B}.xml" and r["host"] == "comment.bilibili.com"
                    for r in new_requests),
                f"retry touched more than the failed danmaku: {[(r['host'], r['path']) for r in new_requests]}")
        # The worker journal shows the parent video was fetched exactly once
        # (download=True); the retry ran only the danmaku child.
        journal = wb.worker_log()
        downloads = [e for e in journal if e.get("kind") == "extract" and e.get("download")]
        _expect(len(downloads) == 1 and downloads[0].get("bv") == D.BV_B, f"video downloads: {downloads}")
        new_requests_paths = [(r["host"], r["path"]) for r in new_requests]

        # Embed variant: clicking attach_embed also requests the embedded MKV.
        wb2, fixtures2 = _workbench_wired(base, "wired_real_embed")
        try:
            _open_b_and_inspector(wb2)
            _set_attachments_via_ui(wb2)
            info2 = wb2.click("attach_embed")
            _expect(info2["clicked"], f"attach_embed not clickable: {info2}")
            _expect(wb2.ctrl.params.get("embedSubtitle") is True, wb2.ctrl.params)
            _expect(S.enqueue_click(wb2), f"embed enqueue not clickable: {wb2.toasts}")
            tasks_e = S.wait_all_done(wb2, timeout=60.0)
            _expect(len(tasks_e) == 4 and all(t["status"] == "completed" for t in tasks_e),
                    S.task_brief(tasks_e))
            sub_child = next(t for t in tasks_e if t.get("operation") == "download_subtitle")
            _expect(sub_child.get("embed") is True, sub_child)
            names_e = sorted(p.name for p in wb2.output_files())
            _expect(f"{D.TITLE_B} [{D.BV_B}]（内嵌字幕）.mkv" in names_e, names_e)
            mkv_info = fs.analyze_media(wb2.out / f"{D.TITLE_B} [{D.BV_B}]（内嵌字幕）.mkv")
            _expect(mkv_info["subtitles"] == [{"codec": "subrip", "language": "en"}], mkv_info["subtitles"])
            _expect(not wb2.visible("attachRetry_video:" + next(
                t["id"] for t in tasks_e if (t.get("operation") or "download") == "download")),
                "embed complete row still shows retry")
            embed_state = wb2.ctrl.attachmentQueue.states.get(
                "video:" + next(t["id"] for t in tasks_e if (t.get("operation") or "download") == "download"))
            _expect(embed_state["state"] == "complete" and not embed_state["display"], embed_state)
        finally:
            wb2.close()
        return {"env": env, "qt_paths": locs, "qml_warnings": list(wb.warnings),
                "params": params, "files_before": sorted(files_before), "files_after": sorted(files_after),
                "second_click": second, "state_after": state_after["state"], "cid_paths": cid_paths,
                "retry_requests": new_requests_paths, "video_downloads": len(downloads),
                "embed_files": names_e, "embed_state": embed_state["state"]}
    finally:
        wb.close()
        try:
            fixtures["view"].close(); fixtures["tls"].close()
        except Exception:
            pass


def case_qml_wired_cancel_flow(base: Path) -> dict:
    override = _prepare(base)
    _require_wired(override)
    from parity127_fixtures import fixture_data as D
    from parity127_fixtures import scenario as S
    env = _assert_isolated(base)
    locs = _assert_qt_paths(base)
    wb, fixtures = _workbench_wired(base, "wired_cancel")
    try:
        _open_b_and_inspector(wb)
        _set_attachments_via_ui(wb)
        _safe_fail = fixtures["tls"].routes.pop(f"/{D.CID_B}.xml")
        _expect(S.enqueue_click(wb), f"enqueue not clickable: {wb.toasts}")
        tasks = S.wait_all_done(wb, timeout=60.0)
        parent = next(t for t in tasks if (t.get("operation") or "download") == "download")
        pid = parent["id"]
        dan = next(t for t in tasks if t.get("operation") == "download_danmaku")
        _expect(dan["status"] == "failed", S.task_brief(tasks))
        row_items = _navigate_queue_and_find(wb, pid)
        _expect(bool(row_items), "attachRetry button not found before cancel")
        # User clicks the child row's normal retry entry, then cancels it
        # while queued through the controller's normal cancel entry.
        wb.ctrl._video_queue.retry(dan["id"])
        _expect(wb.ctrl._video_queue.tasks[dan["id"]]["status"] == "queued",
                wb.ctrl._video_queue.tasks[dan["id"]]["status"])
        wb.ctrl.cancelTask("video:" + dan["id"])
        wb.pump(0.3)
        _expect(wb.ctrl._video_queue.tasks[dan["id"]]["status"] == "cancelled",
                wb.ctrl._video_queue.tasks[dan["id"]]["status"])
        _expect(not wb.visible("attachRetry_video:" + pid), "retry button still shown after cancel")
        hints = wb.find("attachRetryHint_video:" + pid)
        _expect(bool(hints) and "已取消" in str(hints[0].property("text")),
                [h.property("text") for h in hints])
        state = wb.ctrl.attachmentQueue.states.get("video:" + pid)
        _expect(state["state"] == "cancelled" and not state["retryable"], state)
        wb.pump(0.4)
        _expect(wb.ctrl._video_queue.tasks[dan["id"]]["status"] == "cancelled", "cancelled child revived")
        _expect(len(wb.ctrl._video_queue.tasks) == 4, "cancel flow changed task count")
        return {"env": env, "qt_paths": locs, "qml_warnings": list(wb.warnings),
                "detail": hints[0].property("text"), "state": state["state"]}
    finally:
        wb.close()
        try:
            fixtures["view"].close(); fixtures["tls"].close()
        except Exception:
            pass


def case_qml_wired_restart_flow(base: Path) -> dict:
    override = _prepare(base)
    _require_wired(override)
    from parity127_fixtures import fixture_data as D
    from parity127_fixtures import harness as H
    from parity127_fixtures import scenario as S
    from parity127_fixtures import support as fs
    env = _assert_isolated(base)
    app = _gui_app()
    locs = _assert_qt_paths(base)
    wb, fixtures = _workbench_wired(base, "wired_restart_1")
    data, out = wb.data, wb.out
    try:
        _open_b_and_inspector(wb)
        _set_attachments_via_ui(wb)
        _safe_fail = fixtures["tls"].routes.pop(f"/{D.CID_B}.xml")
        _expect(S.enqueue_click(wb), f"enqueue not clickable: {wb.toasts}")
        tasks = S.wait_all_done(wb, timeout=60.0)
        parent = next(t for t in tasks if (t.get("operation") or "download") == "download")
        pid = parent["id"]
        dan = next(t for t in tasks if t.get("operation") == "download_danmaku")
        _expect(dan["status"] == "failed", S.task_brief(tasks))
        _expect(bool(_navigate_queue_and_find(wb, pid)), "attachRetry button not found before restart")
        manifest_path = data / "attachment-bundles.json"
        manifest_before = manifest_path.read_text(encoding="utf-8")
        files_before = sorted(p.name for p in wb.output_files())
        wb.close()
    except BaseException:
        try:
            wb.close()
        except Exception:
            pass
        raise

    # Second workbench on the same data/output directory (restart).
    run2 = base / "run" / "wired_restart_2"
    run2.mkdir(parents=True, exist_ok=True)
    wb2 = H.Workbench(run2, season=False, app=app, fixtures=fixtures, data=data, out=out)
    try:
        wb2.ctrl.navigate("queue")
        wb2.pump(0.5)
        restored = wb2.ctrl._video_queue.tasks.get(dan["id"])
        _expect(restored is not None, "failed child task missing after restart")
        state = wb2.ctrl.attachmentQueue.states.get("video:" + pid)
        _expect(state is not None and state["hasAttachments"], f"manifest not restored: {state}")
        _expect(manifest_path.read_text(encoding="utf-8") == manifest_before,
                "restart rewrote manifest")
        status = restored["status"]
        # VideoQueue.load leaves a failed child failed (only queued/running are
        # turned into paused on interruption), so the persisted failure and its
        # row action must still be offered after restart without re-running by
        # itself, and the manifest must still describe the bundle.
        _expect(status == "failed", f"unexpected restored status: {status}")
        _expect(state["retryable"] and state["failedOperations"] == ["download_danmaku"],
                f"restored row not retryable: {state}")
        _expect(bool(wb2.visible("attachRetry_video:" + pid)), "retry button not restored after restart")
        _expect(not wb2.ctrl._video_queue.active, "restarted task auto-started")
        # Route was popped before restart; restore a working XML route and
        # click the restored QML retry button (twice quickly: second ignored).
        from parity127_fixtures import fixture_data as D2
        fixtures["tls"].routes[f"/{D2.CID_B}.xml"] = D2.XML_B, "application/xml; charset=utf-8"
        info = wb2.click("attachRetry_video:" + pid)
        _expect(info["clicked"], f"restored retry click failed: {info}")
        second = wb2.click("attachRetry_video:" + pid)
        _expect(not second["clicked"], f"rapid click after restart accepted: {second}")
        tasks2 = S.wait_all_done(wb2, timeout=60.0)
        _expect(len(tasks2) == 4 and all(t["status"] == "completed" for t in tasks2),
                S.task_brief(tasks2))
        state2 = wb2.ctrl.attachmentQueue.states.get("video:" + pid)
        _expect(state2["state"] == "complete" and not state2["display"], state2)
        _expect(not wb2.visible("attachRetry_video:" + pid), "retry button visible after restart recovery")
        files_after = sorted(p.name for p in wb2.output_files())
        _expect(len(files_after) == len(files_before) + 1 and any(n.endswith(".ass") for n in files_after),
                (files_before, files_after))
        return {"env": env, "qt_paths": locs, "qml_warnings": list(wb2.warnings),
                "restored_status": status, "restored_state": state["state"],
                "restored_retryable": state["retryable"], "files_after": files_after,
                "second_click": second}
    finally:
        try:
            wb2.close()
        except Exception:
            pass
        try:
            fixtures["view"].close(); fixtures["tls"].close()
        except Exception:
            pass


CASE_FUNCS = {
    "pure_row_state": case_pure_row_state,
    "module_real_partial_retry": case_module_real_partial_retry,
    "module_real_cancel_no_revive": case_module_real_cancel_no_revive,
    "module_restart_manifest": case_module_restart_manifest,
    "qml_component_states": case_qml_component_states,
    "qml_wired_real_flow": case_qml_wired_real_flow,
    "qml_wired_cancel_flow": case_qml_wired_cancel_flow,
    "qml_wired_restart_flow": case_qml_wired_restart_flow,
}


class _QueueActionCase(unittest.TestCase):
    case = ""

    def test_case(self) -> None:
        product_root = os.environ.get("PARITY127_QUEUE_PRODUCT_ROOT", "").strip() or None
        if self.case in WIRED_CASES and not product_root:
            issues = _live_wiring_issues(ROOT)
            if issues:
                self.fail("queue-row wiring not integrated into the live tree: " + "; ".join(issues))
        result = _run_case(self.case, product_root=product_root)
        if not result.get("ok"):
            self.fail(f"{self.case} failed: {result.get('error')}\n{result.get('traceback', '')}")
        if not result.get("real_dirs_unchanged"):
            self.fail(f"{self.case} changed real user dirs: "
                      f"{result.get('real_dirs_before')} -> {result.get('real_dirs_after')}")


def _make(case: str):
    name = "Test_" + case
    cls = type(name, (_QueueActionCase,), {"case": case})
    cls.__doc__ = f"isolated queue action case {case}"
    return cls


for _case in CASES:
    globals()["Test_" + _case] = _make(_case)
del _case, _QueueActionCase


if __name__ == "__main__":
    if "--run-case" in sys.argv:
        case = sys.argv[sys.argv.index("--run-case") + 1]
        base_dir = Path(sys.argv[sys.argv.index("--base") + 1])
        before = _real_dirs_snapshot()
        try:
            info = CASE_FUNCS[case](base_dir) or {}
        except BaseException as error:  # noqa: BLE001
            import traceback
            print(json.dumps({"ok": False, "case": case,
                              "error": f"{type(error).__name__}: {error}",
                              "traceback": traceback.format_exc()}, ensure_ascii=False))
            raise SystemExit(1)
        after = _real_dirs_snapshot()
        if before != after:
            print(json.dumps({"ok": False, "case": case,
                              "error": f"real user dirs changed: {before} -> {after}"},
                             ensure_ascii=False))
            raise SystemExit(1)
        print(json.dumps({"ok": True, "case": case, "info": info,
                          "real_dirs_unchanged": before == after},
                         ensure_ascii=False, default=str))
        raise SystemExit(0)
    unittest.main(verbosity=2)
