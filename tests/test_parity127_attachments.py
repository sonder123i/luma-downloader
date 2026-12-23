"""Isolated tests for workbench attachment planning, QML control and real chain.

Only new files are added by this group: ``link_downloader/next_ui/attachment_parity.py``,
``link_downloader/next_ui/qml/AttachmentOptions.qml`` and this test module.
Every case runs in its own interpreter whose profile/AppData/TEMP/Downloads/
Qt cache environment is redirected below
``.tmp/parity127/attachments/work/`` *before* Python starts, and the
real ``Downloads`` / ``LinkDownloadDesktop`` directories are snapshotted
read-only before and after to prove they were untouched.

Run:

    .venv/Scripts/python.exe -B -m unittest tests.test_parity127_attachments -v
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
GROUP = ROOT / ".tmp" / "parity127" / "attachments"
WORK = GROUP / "work"
REAL_DOWNLOADS = Path.home() / "Downloads"
REAL_APPDATA = (
    Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    / "LinkDownloadDesktop"
)

SUBDIRS = ("profile", "home", "appdata", "localappdata", "temp", "xdg-config",
           "xdg-cache", "xdg-data", "qt-config", "qt-cache", "Downloads")

CASES = (
    "pure_planning",
    "qml_component",
    "real_bundle_b",
    "real_area_50_vs_100",
    "real_standalone",
    "real_ab_episodes",
    "real_partial_retry",
    "real_missing_resource",
    "real_conflict",
    "real_privacy",
)


# ---------------------------------------------------------------------------
# Parent-side isolation and runner (no Qt/product imports in this process)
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
    mapping = {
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
    return mapping


def _run_case(case: str, base: Path | None = None) -> dict:
    base = Path(base or (WORK / "cases" / case))
    if not str(base.resolve()).lower().startswith(str(WORK.resolve()).lower()):
        raise SystemExit(f"refusing base outside group work dir: {base}")
    shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.update(_isolated_env(base))
    env["PYTHONPATH"] = f"{TESTS}{os.pathsep}{ROOT}"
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
# Child-side helpers (imported lazily after envsetup.prepare)
# ---------------------------------------------------------------------------
def _expect(condition, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _child_prepare(base: Path) -> dict:
    for entry in (str(ROOT), str(TESTS)):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    from parity127_fixtures import envsetup

    envsetup.prepare(base)
    envsetup.prefer_product_root()
    return {
        "base": str(base),
        "USERPROFILE": os.environ.get("USERPROFILE"),
        "HOME": os.environ.get("HOME"),
        "APPDATA": os.environ.get("APPDATA"),
        "LOCALAPPDATA": os.environ.get("LOCALAPPDATA"),
        "TEMP": os.environ.get("TEMP"),
        "TMP": os.environ.get("TMP"),
    }


def _assert_env_isolated(base: Path) -> dict:
    base_text = str(Path(base).resolve()).replace("\\", "/").lower()
    for key in ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP"):
        value = str(os.environ.get(key, "")).replace("\\", "/").lower()
        _expect(value.startswith(base_text), f"{key} is not isolated: {os.environ.get(key)}")
        _expect("c:/users/" not in value, f"{key} points at a real user directory: {os.environ.get(key)}")
    return {key: os.environ.get(key) for key in
            ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP")}


def _assert_qt_paths_isolated(base: Path) -> dict:
    from PySide6.QtCore import QStandardPaths

    locs = {
        "AppLocalDataLocation": QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation),
        "AppDataLocation": QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppDataLocation),
        "DownloadLocation": QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DownloadLocation),
        "TempLocation": QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.TempLocation),
        "CacheLocation": QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.CacheLocation),
        "ConfigLocation": QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.ConfigLocation),
        "Home": str(Path.home()),
    }
    prefix = str(Path(base).resolve()).replace("\\", "/").lower()
    for key, value in locs.items():
        norm = str(value).replace("\\", "/").lower()
        _expect(norm.startswith(prefix), f"{key} is outside isolated directory: {value}")
        _expect("c:/users/" not in norm, f"{key} points at real user dir: {value}")
    return locs


def _core_app():
    from PySide6.QtCore import QCoreApplication, QStandardPaths

    app = QCoreApplication.instance()
    if app is None:
        app = QCoreApplication([])
    QStandardPaths.setTestModeEnabled(True)
    return app


def _gui_app():
    from PySide6.QtCore import QStandardPaths
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    QStandardPaths.setTestModeEnabled(True)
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


def _wait_queue(app, queue, timeout: float = 90.0) -> list[dict]:
    deadline = time.time() + timeout
    terminal = {"completed", "failed", "skipped", "cancelled"}
    while time.time() < deadline:
        app.processEvents()
        tasks = list(queue.tasks.values())
        if tasks and all(task.get("status") in terminal for task in tasks):
            _pump(app, 0.12)
            return [dict(task) for task in queue.tasks.values()]
        time.sleep(0.01)
    app.processEvents()
    raise AssertionError(
        "tasks did not finish: "
        + json.dumps([{k: t.get(k) for k in ("name", "operation", "status", "error")}
                      for t in queue.tasks.values()], ensure_ascii=False)
    )


def _task_brief(tasks) -> list[dict]:
    keys = ("id", "name", "url", "operation", "status", "error", "parent_id",
            "embed", "area", "subtitle_track", "filePath")
    return [{k: task.get(k) for k in keys if task.get(k) not in (None, "")} for task in tasks]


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


def _files(out: Path) -> list[Path]:
    return sorted(p for p in out.rglob("*") if p.is_file())


def _image_rgb(path: Path) -> list[int]:
    from parity127_fixtures import support as fs

    raw = subprocess.run(
        [str(fs.FFMPEG), "-nostdin", "-v", "error", "-i", str(path),
         "-frames:v", "1", "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        check=True, capture_output=True, timeout=30,
    ).stdout
    _expect(len(raw) >= 3, f"could not decode image: {path}")
    return [raw[0], raw[1], raw[2]]


def _mkv_subtitle_text(path: Path) -> str:
    from parity127_fixtures import support as fs

    raw = subprocess.run(
        [str(fs.FFMPEG), "-nostdin", "-v", "error", "-i", str(path),
         "-map", "0:s:0", "-f", "srt", "-"],
        check=True, capture_output=True, timeout=30,
    ).stdout
    return raw.decode("utf-8-sig", errors="replace")


def _entry_b(*, cid=0, url_extra: str = "") -> tuple[dict, str]:
    from parity127_fixtures import fixture_data as D

    url = f"https://www.bilibili.com/video/{D.BV_B}/?p=1{url_extra}"
    entry = {
        "entryKey": "e-b", "title": D.TITLE_B, "mode": "single", "status": "ready",
        "canEnqueue": True, "workId": D.BV_B, "canonicalId": D.BV_B, "part": 1,
        "cid": cid, "coverState": "ready",
        "availableTracks": {"manual:en": {"language": "en", "kind": "manual"}},
    }
    return entry, url


def _entry_s() -> tuple[dict, str]:
    from parity127_fixtures import fixture_data as D

    url = f"https://www.bilibili.com/video/{D.BV_S}/?p=1"
    entry = {
        "entryKey": "e-s", "title": D.TITLE_S, "mode": "single", "status": "ready",
        "canEnqueue": True, "workId": D.BV_S, "canonicalId": D.BV_S, "part": 1,
        "cid": D.CID_S, "coverState": "ready", "availableTracks": {},
    }
    return entry, url


def _entry_ab() -> tuple[dict, dict[str, str]]:
    from parity127_fixtures import fixture_data as D

    urls = {
        "season:1": f"https://www.bilibili.com/video/{D.BV_A}/?p=1",
        "season:2": f"https://www.bilibili.com/video/{D.BV_B}/?p=1",
    }
    entry = {
        "entryKey": "e-ab", "title": D.SEASON_TITLE, "mode": "collection", "status": "ready",
        "canEnqueue": True, "workId": D.BV_A, "canonicalId": D.BV_A, "part": 1,
        "cid": D.CID_A, "coverState": "ready",
        "availableTracks": {"manual:zh": {"language": "zh", "kind": "manual"}},
        "episodeGroups": [D.SECTION_A],
        "subItems": [
            {"itemKey": "season:1", "number": 1, "group": D.SECTION_A, "title": D.TITLE_A,
             "durationMs": D.DURATION_A_MS, "current": True, "checked": True,
             "selectable": True, "state": "idle", "qualityState": "ready",
             "workId": D.BV_A, "part": 1, "cid": D.CID_A, "coverState": "ready",
             "availableTracks": {"manual:zh": {"language": "zh", "kind": "manual"}}},
            {"itemKey": "season:2", "number": 2, "group": D.SECTION_A, "title": D.TITLE_B,
             "durationMs": D.DURATION_B_MS, "current": False, "checked": True,
             "selectable": True, "state": "idle", "qualityState": "ready",
             "workId": D.BV_B, "part": 1, "cid": D.CID_B, "coverState": "ready",
             "availableTracks": {"manual:en": {"language": "en", "kind": "manual"}}},
        ],
    }
    return entry, urls


# ---------------------------------------------------------------------------
# Cases
# ---------------------------------------------------------------------------
def case_pure_planning(base: Path) -> dict:
    from parity127_fixtures import fixture_data as D
    from link_downloader.next_ui import attachment_parity as A

    env = _assert_env_isolated(base)
    # B-only selected inside a collection whose primary card is A.
    entry_ab, urls = _entry_ab()
    entry_ab["subItems"][0]["checked"] = False
    entry_ab["subItems"][1]["checked"] = True
    params = {"outputMode": "video", "withCover": True, "withSubtitle": True,
              "withDanmaku": True, "embedSubtitle": True, "danmakuArea": 50,
              "subtitleTrack": "manual:zh"}
    plan = A.plan_attachments(entry_ab, params, sub_urls=urls)
    _expect(plan["ok"], f"B plan blocked: {plan['issues']}")
    _expect(plan["mode"] == "bundled", plan["mode"])
    _expect(plan["episode"]["workId"] == D.BV_B and plan["episode"]["part"] == 1,
            f"wrong episode identity: {plan['episode']}")
    _expect(plan["episode"]["cid"] != D.CID_A, "primary A CID leaked onto B")
    _expect(plan["attachments"] == {
        "download_cover": True,
        "download_subtitle": {"language": "en", "kind": "manual"},
        "download_danmaku": True,
    }, f"attachments: {plan['attachments']}")
    _expect(plan["embed"] is True and plan["area"] == 50, (plan["embed"], plan["area"]))
    _expect(plan["enqueue"].get("attachments") == plan["attachments"], plan["enqueue"])

    # Explicit CID belongs to the selected episode only.
    entry_ab["subItems"][1]["cid"] = D.CID_B
    plan_cid = A.plan_attachments(entry_ab, params, sub_urls=urls)
    _expect(plan_cid["episode"]["cid"] == D.CID_B
            and plan_cid["episode"]["cidSource"] == "episode", plan_cid["episode"])

    # Identity / part mismatches are refused instead of downloading A.
    bad_work = dict(entry_ab)
    bad_work["subItems"] = [dict(entry_ab["subItems"][1], workId=D.BV_A)]
    mismatch = A.plan_attachments(bad_work, params, sub_urls=urls)
    _expect(not mismatch["ok"] and any(i["key"] == "workId" for i in mismatch["issues"]),
            f"work mismatch not blocked: {mismatch['issues']}")
    bad_part = dict(entry_ab)
    bad_part["subItems"] = [dict(entry_ab["subItems"][1], part=2)]
    part_mismatch = A.plan_attachments(bad_part, params, sub_urls=urls)
    _expect(not part_mismatch["ok"] and any(i["key"] == "part" for i in part_mismatch["issues"]),
            f"part mismatch not blocked: {part_mismatch['issues']}")

    # Missing resources: explicit issue, no silent video-only success.
    entry_s, url_s = _entry_s()
    miss_params = {"outputMode": "video", "withSubtitle": True, "embedSubtitle": True}
    miss = A.plan_attachments(entry_s, miss_params, url=url_s)
    _expect(not miss["ok"] and miss["issues"] and miss["issues"][0]["key"] == "subtitle",
            f"missing subtitle not blocked: {miss}")
    _expect(miss["attachments"] == {} and miss["enqueue"] == {}, "partial kwargs leaked")
    opts_s = A.attachment_options(entry_s, {"outputMode": "video"}, url=url_s)
    _expect(opts_s["subtitle"]["enabled"] is False and "字幕" in opts_s["subtitle"]["reason"],
            opts_s["subtitle"])
    embed_only = A.plan_attachments(entry_ab, {"outputMode": "video", "embedSubtitle": True},
                                    sub_urls=urls)
    _expect(not embed_only["ok"]
            and any(i["key"] == "embedSubtitle" for i in embed_only["issues"]),
            embed_only["issues"])

    # Standalone saves are distinct from bundled attachments.
    cover_plan = A.plan_attachments(entry_ab, {"outputMode": "cover"}, sub_urls=urls)
    _expect(cover_plan["ok"] and cover_plan["mode"] == "standalone"
            and cover_plan["attachments"] == {} and cover_plan["enqueue"]["operation"] == "download_cover",
            cover_plan["enqueue"])
    sub_plan = A.plan_attachments(entry_ab, {"outputMode": "subtitle", "subtitleTrack": ""},
                                  sub_urls=urls)
    _expect(sub_plan["ok"] and sub_plan["mode"] == "standalone"
            and sub_plan["enqueue"]["operation"] == "download_subtitle"
            and sub_plan["enqueue"]["subtitle_track"] == {"language": "en", "kind": "manual"},
            sub_plan["enqueue"])
    dan_plan = A.plan_attachments(entry_ab, {"outputMode": "danmaku", "danmakuArea": 50},
                                  sub_urls=urls)
    _expect(dan_plan["ok"] and dan_plan["mode"] == "standalone"
            and dan_plan["enqueue"]["operation"] == "download_danmaku"
            and dan_plan["enqueue"]["area"] == 50, dan_plan["enqueue"])
    _expect(A.normalize_area(0) == 100 and A.normalize_area(None) == 100, "area default")
    _expect(A.normalize_area(50.0) == 50 and type(A.normalize_area(50.0)) is int,
            "QML integral float area must normalise to int")
    for bad_value in (True, 33, 50.5, "50"):
        try:
            A.normalize_area(bad_value)
        except A.AttachmentPlanError:
            pass
        else:
            raise AssertionError(f"invalid area accepted: {bad_value!r}")
    bad_area = A.plan_attachments(entry_ab, {"outputMode": "danmaku", "danmakuArea": 33},
                                  sub_urls=urls)
    _expect(not bad_area["ok"] and any(i["key"] == "danmakuArea" for i in bad_area["issues"]),
            bad_area["issues"])
    try:
        A.normalize_area(33)
    except A.AttachmentPlanError:
        pass
    else:
        raise AssertionError("invalid area accepted")

    # Per-episode planning for A+B uses each episode's own track/CID.
    entry_both, urls = _entry_ab()
    both = A.plan_entry_episodes(entry_both, params, sub_urls=urls)
    _expect(both["ok"] and len(both["plans"]) == 2, both["errors"])
    by_work = {p["episode"]["workId"]: p for p in both["plans"]}
    _expect(by_work[D.BV_A]["episode"]["cid"] == D.CID_A
            and by_work[D.BV_A]["attachments"]["download_subtitle"]["language"] == "zh",
            by_work[D.BV_A]["attachments"])
    _expect(by_work[D.BV_B]["episode"]["cid"] == D.CID_B
            and by_work[D.BV_B]["attachments"]["download_subtitle"]["language"] == "en",
            by_work[D.BV_B]["attachments"])

    # Privacy: private query tokens never enter plans/options/errors.
    secret = "TOKEN_LEAK_CHECK_123"
    entry_b, url_b = _entry_b(cid=D.CID_B, url_extra=f"&token={secret}&signature=SECRETSIG")
    priv_plan = A.plan_attachments(entry_b, params, url=url_b)
    priv_opts = A.attachment_options(entry_b, params, url=url_b)
    dump = json.dumps({"plan": priv_plan, "options": priv_opts}, ensure_ascii=False)
    _expect(secret not in dump and "SECRETSIG" not in dump and "token=" not in dump,
            "private query leaked into public plan/options")
    _expect(priv_plan["episode"]["canonicalUrl"] == url_b.split("?")[0] + "?p=1",
            priv_plan["episode"]["canonicalUrl"])
    _expect(A.validate_execution_url(priv_plan, url_b) == url_b, "execution url changed")
    mismatch_priv = A.plan_attachments(entry_b, params, url=url_b.replace(D.BV_B, D.BV_A))
    _expect(not mismatch_priv["ok"] and secret not in json.dumps(mismatch_priv, ensure_ascii=False),
            "private token leaked in error plan")

    # Filename conflict preview matches publish_video's " (2)" rename.
    conflict_dir = base / "run" / "conflict_preview"
    conflict_dir.mkdir(parents=True, exist_ok=True)
    (conflict_dir / f"{D.TITLE_B}.png").write_bytes(b"existing-cover")
    (conflict_dir / f"{D.TITLE_B} · en（人工）.srt").write_text("existing-subtitle", encoding="utf-8")
    plan_names = A.plan_attachments(entry_b, params, url=url_b, directory=str(conflict_dir))
    names = plan_names["previewNames"]
    _expect(names["cover"]["name"] == f"{D.TITLE_B} (2).png", names)
    _expect(names["subtitle"]["name"] == f"{D.TITLE_B} · en（人工） (2).srt", names)
    _expect(names["subtitle"].get("embedName") == f"{D.TITLE_B} [{D.BV_B}]（内嵌字幕）.mkv", names)
    _expect((conflict_dir / f"{D.TITLE_B}.png").read_bytes() == b"existing-cover",
            "preview modified existing file")

    # Bundle summary: completed video + failed/missing attachment is never success.
    parent = {"id": "p", "operation": "download", "status": "completed", "verified": True,
              "filePath": "x"}
    cover = {"id": "c", "parent_id": "p", "operation": "download_cover", "status": "completed"}
    subtitle_bad = {"id": "s", "parent_id": "p", "operation": "download_subtitle",
                    "status": "failed", "error": "subtitle failed", "embed": True}
    partial = A.summarize_bundle({"p": parent, "c": cover, "s": subtitle_bad}, "p",
                                 plan=plan_cid)
    _expect(partial["state"] == "partial" and partial["videoCompleted"] is True
            and partial["allSuccess"] is False and partial["attachmentsOk"] is False,
            partial)
    subtitle_ok = dict(subtitle_bad, status="completed", error="", filePath="y")
    danmaku_ok = {"id": "d", "parent_id": "p", "operation": "download_danmaku",
                  "status": "completed", "area": 50}
    complete = A.summarize_bundle({"p": parent, "c": cover, "s": subtitle_ok, "d": danmaku_ok},
                                  "p", plan=plan_cid)
    _expect(complete["state"] == "complete" and complete["allSuccess"] is True
            and complete["attachmentsOk"] is True, complete)
    missing = A.summarize_bundle({"p": parent}, "p", plan=miss)
    _expect(missing["state"] == "partial" and missing["allSuccess"] is False
            and missing["videoCompleted"] is True and missing["missing"], missing)
    failed_parent = A.summarize_bundle(
        {"p": dict(parent, status="failed", error="video failed")}, "p", plan=plan_cid)
    _expect(failed_parent["state"] == "failed" and failed_parent["allSuccess"] is False,
            failed_parent)
    running = A.summarize_bundle(
        {"p": parent, "c": cover, "s": dict(subtitle_bad, status="running"),
         "d": danmaku_ok}, "p", plan=plan_cid)
    _expect(running["state"] == "running" and running["allSuccess"] is False, running)

    # Options table shape for QML.
    opts = A.attachment_options(entry_ab, params, sub_urls=urls)
    for key in ("cover", "subtitle", "danmaku", "embed", "area"):
        _expect(key in opts, f"missing option key {key}")
    _expect(opts["cover"]["enabled"] and opts["subtitle"]["enabled"]
            and opts["danmaku"]["enabled"] and opts["embed"]["enabled"]
            and opts["area"]["enabled"], opts)
    _expect([c["value"] for c in opts["area"]["choices"]] == list(A.DANMAKU_AREAS),
            opts["area"]["choices"])
    _expect(opts["identity"]["workId"] == D.BV_B and opts["identity"]["part"] == 1,
            f"options must describe the selected episode B: {opts['identity']}")
    # Primary URL passed alongside sub_urls must not override an episode's own URL.
    mixed = A.plan_attachments(entry_ab, params, url=urls["season:1"], sub_urls=urls)
    _expect(mixed["ok"] and mixed["episode"]["workId"] == D.BV_B,
            f"primary URL overrode episode B: {mixed['episode']} {mixed['issues']}")

    # Classic single-episode boundary: checking A+B disables every attachment
    # switch with the same reason the enqueue boundary would use and refuses
    # an entry-level (no explicit episode) plan.
    both_checked, _ = _entry_ab()
    multi_opts = A.attachment_options(both_checked, params, sub_urls=urls)
    _expect(multi_opts["single"] is False and multi_opts["checkedCount"] == 2,
            f"multi scope not reported: {multi_opts['single']} {multi_opts['checkedCount']}")
    for kind, label in (("cover", "附封面"), ("subtitle", "附字幕"), ("danmaku", "附弹幕"),
                        ("embed", "内嵌字幕"), ("area", "设置弹幕区域")):
        _expect(multi_opts[kind]["enabled"] is False
                and "只勾选一集" in multi_opts[kind]["reason"]
                and label in multi_opts[kind]["reason"],
                f"{kind} not disabled for multi-selection: {multi_opts[kind]}")
    multi_plan = A.plan_attachments(both_checked, params, sub_urls=urls)
    _expect(not multi_plan["ok"]
            and any(i["key"] == "episode" and "只勾选一集" in i["reason"]
                    for i in multi_plan["issues"]),
            f"multi-selection entry plan not refused: {multi_plan['issues']}")

    # Plain single entry: switches enabled by resource availability, and
    # a missing/unready cover disables only the cover switch with a reason.
    entry_b, url_b = _entry_b(cid=D.CID_B)
    single_doc = A.attachment_options(entry_b, params, url=url_b)
    _expect(single_doc["single"] is True and single_doc["visible"] is True
            and single_doc["cover"]["enabled"] and single_doc["subtitle"]["enabled"]
            and single_doc["danmaku"]["enabled"] and single_doc["embed"]["enabled"]
            and single_doc["area"]["enabled"], single_doc)
    unready = dict(entry_b, coverState="loading")
    unready_doc = A.attachment_options(unready, params, url=url_b)
    _expect(unready_doc["cover"]["enabled"] is False and unready_doc["cover"]["reason"]
            and unready_doc["subtitle"]["enabled"], unready_doc["cover"])
    return {"env": env, "plan_issues": miss["issues"], "partial_state": partial["state"],
            "complete_state": complete["state"], "area_choices": opts["area"]["choices"],
            "multi_reason": multi_opts["scopeReason"]}


def case_qml_component(base: Path) -> dict:
    from PySide6.QtCore import QObject, Property, QPointF, QUrl, Qt, Signal, Slot
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuick import QQuickItem, QQuickWindow
    from PySide6.QtTest import QTest

    from parity127_fixtures import fixture_data as D
    from link_downloader.next_ui import attachment_parity as A

    app = _gui_app()
    locs = _assert_qt_paths_isolated(base)
    env = _assert_env_isolated(base)

    class FakeStage(QObject):
        paramsChanged = Signal()
        paramOptionsChanged = Signal()

        def __init__(self, params, options):
            super().__init__()
            self._params = dict(params)
            self._options = {"attachments": options}
            self.updates = []

        @Property("QVariantMap", notify=paramsChanged)
        def params(self):
            return dict(self._params)

        @Property("QVariantMap", notify=paramOptionsChanged)
        def paramOptions(self):
            return dict(self._options)

        @Slot("QVariantMap", result=bool)
        def updateParams(self, patch):
            self.updates.append(dict(patch))
            self._params.update(dict(patch))
            self.paramsChanged.emit()
            return True

    def walk(item):
        yield item
        try:
            children = item.childItems()
        except Exception:
            children = []
        for child in children:
            yield from walk(child)

    def load_window(tag: str, params: dict, options: dict):
        stage = FakeStage(params, options)
        wrapper = base / "run" / f"wrapper_{tag}.qml"
        wrapper.parent.mkdir(parents=True, exist_ok=True)
        qml_url = (ROOT / "link_downloader" / "next_ui" / "qml").as_uri()
        wrapper.write_text(
            "import QtQuick\nimport QtQuick.Window\n"
            f"import \"{qml_url}\" as LumaQml\n"
            "Window {\n"
            "  id: win\n"
            "  width: 440; height: 680; visible: true; color: \"#000000\"\n"
            "  property var t: ({\n"
            "    \"stageBg0\": \"#000000\", \"stageBg1\": \"#141414\", \"stageBg2\": \"#202020\",\n"
            "    \"textPrimary\": \"#FAFAFA\", \"textSecondary\": \"#D4D4D4\", \"textMuted\": \"#A5A5A5\",\n"
            "    \"borderHairline\": \"#333333\", \"focusRing\": \"#FAFAFA\", \"actionText\": \"#000000\",\n"
            "    \"fontFamily\": \"Microsoft YaHei UI\", \"typeMeta\": 12, \"typeMicro\": 11\n"
            "  })\n"
            "  LumaQml.AttachmentOptions {\n"
            "    anchors.left: parent.left; anchors.top: parent.top; width: 400\n"
            "    tokens: win.t; stage: fakeStage\n"
            "  }\n"
            "}\n",
            encoding="utf-8",
        )
        engine = QQmlApplicationEngine()
        warnings = []
        engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
        engine.rootContext().setContextProperty("fakeStage", stage)
        engine.load(QUrl.fromLocalFile(str(wrapper)))
        _expect(bool(engine.rootObjects()), f"QML load failed: {warnings}")
        win = engine.rootObjects()[0]
        win.resize(440, 680)
        _pump(app, 0.2)
        items = list(walk(win.contentItem()))
        return engine, win, stage, warnings, items

    def by_name(items, name):
        return [i for i in items if i.objectName() == name]

    def visible(items, name):
        return [i for i in by_name(items, name) if i.isVisible()]

    def click(win, item):
        w, h = float(item.width()), float(item.height())
        pt = item.mapToScene(QPointF(w / 2, h / 2))
        QTest.mouseClick(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         pt.toPoint())
        _pump(app, 0.15)

    entry_ab, urls = _entry_ab()
    entry_ab["subItems"][0]["checked"] = False
    entry_ab["subItems"][1]["checked"] = True
    params = {"outputMode": "video", "withCover": False, "withSubtitle": False,
              "withDanmaku": False, "embedSubtitle": False, "danmakuArea": 0,
              "subtitleTrack": ""}
    options = A.attachment_options(entry_ab, params, sub_urls=urls)
    engine, win, stage, warnings, items = load_window("video", params, options)
    try:
        _expect(not warnings, f"QML warnings: {warnings}")
        for name in ("attach_cover", "attach_subtitle", "attach_danmaku", "attach_embed",
                     "danmakuArea_10", "danmakuArea_25", "danmakuArea_50",
                     "danmakuArea_75", "danmakuArea_100"):
            _expect(bool(visible(items, name)), f"{name} not visible")
        _expect(by_name(items, "attach_subtitle")[0].isEnabled(), "subtitle should be enabled")
        click(win, visible(items, "attach_cover")[0])
        click(win, visible(items, "attach_subtitle")[0])
        click(win, visible(items, "attach_danmaku")[0])
        click(win, visible(items, "danmakuArea_50")[0])
        click(win, visible(items, "attach_embed")[0])
        _expect(stage._params["withCover"] is True, stage._params)
        _expect(stage._params["withSubtitle"] is True
                and stage._params["subtitleTrack"] == "manual:en", stage._params)
        _expect(stage._params["withDanmaku"] is True, stage._params)
        _expect(stage._params["danmakuArea"] == 50, stage._params)
        _expect(stage._params["embedSubtitle"] is True, stage._params)
        updates = list(stage.updates)
    finally:
        engine.deleteLater()
        win.close()
        _pump(app, 0.1)

    # Missing subtitle: control exists, visible, disabled with reason.
    entry_s, url_s = _entry_s()
    params_s = {"outputMode": "video", "withCover": False, "withSubtitle": False,
                "withDanmaku": False, "embedSubtitle": False, "danmakuArea": 0,
                "subtitleTrack": ""}
    options_s = A.attachment_options(entry_s, params_s, url=url_s)
    engine2, win2, stage2, warnings2, items2 = load_window("missing", params_s, options_s)
    try:
        _expect(not warnings2, f"QML warnings: {warnings2}")
        sub = by_name(items2, "attach_subtitle")
        _expect(bool(sub) and bool(visible(items2, "attach_subtitle")), "subtitle control missing")
        _expect(not sub[0].isEnabled(), "subtitle control must be disabled without tracks")
        _expect(by_name(items2, "attach_cover")[0].isEnabled(), "cover should be enabled")
        disabled_state = {"subtitleEnabled": bool(sub[0].isEnabled()),
                          "coverEnabled": bool(by_name(items2, "attach_cover")[0].isEnabled())}
    finally:
        engine2.deleteLater()
        win2.close()
        _pump(app, 0.1)

    # Standalone danmaku: area choices are visible and write danmakuArea.
    entry_b, url_b = _entry_b(cid=D.CID_B)
    params_d = {"outputMode": "danmaku", "withCover": False, "withSubtitle": False,
                "withDanmaku": False, "embedSubtitle": False, "danmakuArea": 0,
                "subtitleTrack": ""}
    options_d = A.attachment_options(entry_b, params_d, url=url_b)
    engine3, win3, stage3, warnings3, items3 = load_window("danmaku", params_d, options_d)
    try:
        _expect(not warnings3, f"QML warnings: {warnings3}")
        _expect(bool(visible(items3, "danmakuArea_50")), "area 50 not visible in standalone mode")
        _expect(not bool(visible(items3, "attach_cover")), "cover toggle must hide for standalone")
        click(win3, visible(items3, "danmakuArea_50")[0])
        _expect(stage3._params["danmakuArea"] == 50, stage3._params)
        standalone = {"area": stage3._params["danmakuArea"],
                      "coverVisible": bool(visible(items3, "attach_cover"))}
    finally:
        engine3.deleteLater()
        win3.close()
        _pump(app, 0.1)

    return {"env": env, "qt_paths": locs, "updates": updates,
            "disabled": disabled_state, "standalone": standalone}


def _b_params(**overrides) -> dict:
    params = {"outputMode": "video", "withCover": True, "withSubtitle": True,
              "withDanmaku": True, "embedSubtitle": True, "danmakuArea": 50,
              "subtitleTrack": ""}
    params.update(overrides)
    return params


def case_real_bundle_b(base: Path) -> dict:
    from parity127_fixtures import fixture_data as D
    from parity127_fixtures import support as fs
    from link_downloader.next_ui import attachment_parity as A

    app = _core_app()
    env = _assert_env_isolated(base)
    fixtures, queue, run, out, log = _start_queue(base, "bundle_b")
    try:
        locs = _assert_qt_paths_isolated(base)
        entry, url = _entry_b(cid=D.CID_B)
        result = A.enqueue_episode(queue, entry, _b_params(), url=url, directory=out)
        _expect(result["ok"], f"enqueue failed: {result.get('error')} {result.get('plan')}")
        tasks = _wait_queue(app, queue)
        _expect(len(tasks) == 4, f"expected parent + 3 children: {_task_brief(tasks)}")
        parent = next(t for t in tasks if (t.get("operation") or "download") == "download")
        children = [t for t in tasks if t.get("parent_id") == parent["id"]]
        _expect(len(children) == 3, _task_brief(tasks))
        _expect(sorted(t["operation"] for t in children) ==
                ["download_cover", "download_danmaku", "download_subtitle"], _task_brief(tasks))
        _expect(all(t["status"] == "completed" for t in tasks),
                f"task failure: {_task_brief(tasks)}")
        _expect(D.BV_B in parent["url"] and D.BV_A not in parent["url"], parent["url"])
        summary = A.summarize_bundle(tasks, parent["id"], plan=result["plan"])
        _expect(summary["state"] == "complete" and summary["allSuccess"] is True
                and summary["attachmentsOk"] is True, summary)

        files = {p.name: p for p in _files(out)}
        mp4_name = f"{D.TITLE_B} [{D.BV_B}].mp4"
        png_name = f"{D.TITLE_B}.png"
        ass_name = f"{D.TITLE_B} · P1（弹幕）.ass"
        mkv_name = f"{D.TITLE_B} [{D.BV_B}]（内嵌字幕）.mkv"
        for name in (mp4_name, png_name, ass_name, mkv_name):
            _expect(name in files, f"missing file {name}; have {sorted(files)}")
        video = fs.analyze_media(files[mp4_name])
        _expect((video["video"]["width"], video["video"]["height"]) == (854, 480), video)
        _expect(abs(video["duration"] - 2.2) <= 0.15, video["duration"])
        _expect(video["frame_rgb"][2] > 200 and video["frame_rgb"][0] < 40, video["frame_rgb"])
        _expect(abs(video["audio_crossing_hz"] - 880) <= 40, video["audio_crossing_hz"])

        cover_bytes = files[png_name].read_bytes()
        _expect(cover_bytes == (fs.SAMPLES / "B_cover.png").read_bytes(),
                "cover bytes are not B_cover.png")
        _expect(cover_bytes != (fs.SAMPLES / "A_cover.png").read_bytes(), "cover is A")
        cover_rgb = _image_rgb(files[png_name])
        b_rgb = _image_rgb(fs.SAMPLES / "B_cover.png")
        a_rgb = _image_rgb(fs.SAMPLES / "A_cover.png")
        _expect(cover_rgb == b_rgb and cover_rgb != a_rgb,
                f"cover pixels {cover_rgb} vs B {b_rgb} / A {a_rgb}")

        srt_text = _mkv_subtitle_text(files[mkv_name])
        _expect("B字幕内容" in srt_text and "A字幕内容" not in srt_text, srt_text)
        _expect(not any(name.endswith(".srt") for name in files),
                "embedded subtitle should publish only the MKV, not a loose SRT")
        ass_text = files[ass_name].read_text("utf-8-sig")
        _expect("B集弹幕内容" in ass_text and "A集弹幕内容" not in ass_text, ass_text)
        max_y = fs.ass_max_y(ass_text)
        _expect(max_y == 490, f"area 50 expected max y 490, got {max_y}")
        tls_paths = [r["path"] for r in fixtures["tls"].requests]
        _expect(f"/{D.CID_B}.xml" in tls_paths, tls_paths)
        _expect(f"/{D.CID_A}.xml" not in tls_paths, tls_paths)

        embed = fs.analyze_media(files[mkv_name])
        _expect((embed["video"]["width"], embed["video"]["height"]) == (854, 480), embed)
        _expect(embed["video"]["codec"] == "h264" and embed["audio"]["codec"] == "aac", embed)
        _expect(embed["subtitles"] == [{"codec": "subrip", "language": "en"}], embed["subtitles"])
        _expect(abs(embed["duration"] - 2.2) <= 0.2, embed["duration"])
        _expect(files[mp4_name].is_file(), "parent mp4 was not retained next to embed mkv")
        return {"env": env, "qt_paths": locs, "files": sorted(files), "max_y": max_y,
                "cover_rgb": cover_rgb, "video": video, "embed": embed,
                "summary": {k: summary[k] for k in ("state", "allSuccess", "videoCompleted",
                                                     "attachmentsOk")},
                "tls_paths": tls_paths, "tasks": _task_brief(tasks)}
    finally:
        _stop_queue(queue, fixtures)


def case_real_area_50_vs_100(base: Path) -> dict:
    from parity127_fixtures import fixture_data as D
    from parity127_fixtures import support as fs
    from link_downloader.next_ui import attachment_parity as A

    app = _core_app()
    env = _assert_env_isolated(base)
    fixtures, queue, run, out50, log = _start_queue(base, "area")
    out100 = run / "out100"
    out100.mkdir(parents=True, exist_ok=True)
    try:
        locs = _assert_qt_paths_isolated(base)
        entry, url = _entry_b(cid=D.CID_B)
        params50 = {"outputMode": "video", "withDanmaku": True, "danmakuArea": 50,
                    "withCover": False, "withSubtitle": False, "embedSubtitle": False,
                    "subtitleTrack": ""}
        params100 = dict(params50, danmakuArea=100)
        r50 = A.enqueue_episode(queue, entry, params50, url=url, directory=out50)
        r100 = A.enqueue_episode(queue, entry, params100, url=url, directory=out100)
        _expect(r50["ok"] and r100["ok"], (r50.get("error"), r100.get("error")))
        tasks = _wait_queue(app, queue)
        _expect(len(tasks) == 4, _task_brief(tasks))
        _expect(all(t["status"] == "completed" for t in tasks), _task_brief(tasks))
        danmaku = sorted([t for t in tasks if t.get("operation") == "download_danmaku"],
                         key=lambda t: int(t.get("area") or 0))
        _expect([t["area"] for t in danmaku] == [50, 100], _task_brief(tasks))
        names50 = {p.name: p for p in _files(out50)}
        names100 = {p.name: p for p in _files(out100)}
        ass_name = f"{D.TITLE_B} · P1（弹幕）.ass"
        _expect(ass_name in names50 and ass_name in names100, (sorted(names50), sorted(names100)))
        text50 = names50[ass_name].read_text("utf-8-sig")
        text100 = names100[ass_name].read_text("utf-8-sig")
        max50 = fs.ass_max_y(text50)
        max100 = fs.ass_max_y(text100)
        _expect(max50 == 490 and max100 == 922 and max100 > max50,
                f"area difference wrong: 50->{max50}, 100->{max100}")
        _expect("B集弹幕内容" in text50 and "B集弹幕内容" in text100, "danmaku identity")
        cid_paths = [r["path"] for r in fixtures["tls"].requests
                     if r["host"] == "comment.bilibili.com"]
        _expect(cid_paths.count(f"/{D.CID_B}.xml") >= 2, cid_paths)
        _expect(f"/{D.CID_A}.xml" not in cid_paths, cid_paths)
        task50 = next(t for t in danmaku if t["area"] == 50)
        task100 = next(t for t in danmaku if t["area"] == 100)
        return {"env": env, "qt_paths": locs, "max_y_50": max50, "max_y_100": max100,
                "task_names": [task50.get("name"), task100.get("name")],
                "cid_paths": cid_paths, "summary50": A.summarize_bundle(
                    tasks, task50["parent_id"], plan=r50["plan"])["state"],
                "summary100": A.summarize_bundle(
                    tasks, task100["parent_id"], plan=r100["plan"])["state"]}
    finally:
        _stop_queue(queue, fixtures)


def case_real_standalone(base: Path) -> dict:
    from parity127_fixtures import fixture_data as D
    from parity127_fixtures import support as fs
    from link_downloader.next_ui import attachment_parity as A

    app = _core_app()
    env = _assert_env_isolated(base)
    fixtures, queue, run, out_root, log = _start_queue(base, "standalone")
    try:
        locs = _assert_qt_paths_isolated(base)
        entry, url = _entry_b(cid=D.CID_B)
        outs = {}
        results = {}
        for mode, extra in (("cover", {}), ("subtitle", {"subtitleTrack": ""}),
                            ("danmaku", {"danmakuArea": 50})):
            out = out_root / mode
            out.mkdir(parents=True, exist_ok=True)
            outs[mode] = out
            params = {"outputMode": mode, "withCover": False, "withSubtitle": False,
                      "withDanmaku": False, "embedSubtitle": False, "danmakuArea": 0,
                      "subtitleTrack": ""}
            params.update(extra)
            results[mode] = A.enqueue_episode(queue, entry, params, url=url, directory=out)
            _expect(results[mode]["ok"], f"{mode} failed: {results[mode].get('error')}")
        tasks = _wait_queue(app, queue)
        _expect(len(tasks) == 3, _task_brief(tasks))
        _expect(all(t["status"] == "completed" for t in tasks), _task_brief(tasks))
        _expect(all(not t.get("parent_id") for t in tasks), "standalone created parent links")
        _expect(all("attachments" not in t for t in tasks), "standalone has attachments")
        by_op = {t.get("operation"): t for t in tasks}
        _expect(set(by_op) == {"download_cover", "download_subtitle", "download_danmaku"},
                sorted(by_op))
        _expect(by_op["download_danmaku"]["area"] == 50, by_op["download_danmaku"])
        cover_files = {p.name: p for p in _files(outs["cover"])}
        _expect(cover_files[f"{D.TITLE_B}.png"].read_bytes()
                == (fs.SAMPLES / "B_cover.png").read_bytes(), "standalone cover not B")
        sub_files = {p.name: p for p in _files(outs["subtitle"])}
        _expect("B字幕内容" in sub_files[f"{D.TITLE_B} · en（人工）.srt"].read_text("utf-8-sig"),
                "standalone subtitle not B")
        dan_files = {p.name: p for p in _files(outs["danmaku"])}
        ass_text = dan_files[f"{D.TITLE_B} · P1（弹幕）.ass"].read_text("utf-8-sig")
        _expect("B集弹幕内容" in ass_text and fs.ass_max_y(ass_text) == 490,
                "standalone danmaku text/area wrong")
        _expect(not any(p.suffix in {".mp4", ".mkv"} for out in outs.values() for p in _files(out)),
                "standalone produced video file")
        return {"env": env, "qt_paths": locs, "ops": sorted(by_op),
                "files": {mode: sorted(p.name for p in _files(out))
                          for mode, out in outs.items()},
                "task_brief": _task_brief(tasks)}
    finally:
        _stop_queue(queue, fixtures)


def case_real_ab_episodes(base: Path) -> dict:
    from parity127_fixtures import fixture_data as D
    from parity127_fixtures import support as fs
    from link_downloader.next_ui import attachment_parity as A

    app = _core_app()
    env = _assert_env_isolated(base)
    fixtures, queue, run, out, log = _start_queue(base, "ab")
    try:
        locs = _assert_qt_paths_isolated(base)
        entry, urls = _entry_ab()
        params = _b_params(subtitleTrack="manual:zh")
        result = A.enqueue_selected(queue, entry, params, sub_urls=urls, directory=out)
        _expect(result["ok"], f"A+B enqueue failed: {result['errors']}")
        tasks = _wait_queue(app, queue)
        _expect(len(tasks) == 8, f"expected 2 parents + 6 children: {_task_brief(tasks)}")
        _expect(all(t["status"] == "completed" for t in tasks), _task_brief(tasks))
        parents = [t for t in tasks if (t.get("operation") or "download") == "download"]
        _expect(len(parents) == 2, _task_brief(tasks))
        by_parent = {}
        for parent in parents:
            kids = [t for t in tasks if t.get("parent_id") == parent["id"]]
            _expect(len(kids) == 3, _task_brief(tasks))
            summary = A.summarize_bundle(tasks, parent["id"], plan=result["results"][0 if D.BV_A in parent["url"] else 1]["plan"])
            _expect(summary["state"] == "complete" and summary["allSuccess"] is True, summary)
            if D.BV_A in parent["url"]:
                by_parent["A"] = (parent, kids)
            elif D.BV_B in parent["url"]:
                by_parent["B"] = (parent, kids)
        _expect(set(by_parent) == {"A", "B"}, f"parents wrong: {[p.get('url') for p in parents]}")
        files = {p.name: p for p in _files(out)}
        a_mp4 = files[f"{D.TITLE_A} [{D.BV_A}].mp4"]
        b_mp4 = files[f"{D.TITLE_B} [{D.BV_B}].mp4"]
        a_info = fs.analyze_media(a_mp4)
        b_info = fs.analyze_media(b_mp4)
        _expect((a_info["video"]["width"], a_info["video"]["height"]) == (1280, 720)
                and a_info["frame_rgb"][0] > 200 and a_info["frame_rgb"][2] < 40
                and abs(a_info["duration"] - 1.2) <= 0.15
                and abs(a_info["audio_crossing_hz"] - 440) <= 40, a_info)
        _expect((b_info["video"]["width"], b_info["video"]["height"]) == (854, 480)
                and b_info["frame_rgb"][2] > 200 and b_info["frame_rgb"][0] < 40
                and abs(b_info["duration"] - 2.2) <= 0.15
                and abs(b_info["audio_crossing_hz"] - 880) <= 40, b_info)
        _expect(files[f"{D.TITLE_A}.png"].read_bytes()
                == (fs.SAMPLES / "A_cover.png").read_bytes(), "A cover wrong")
        _expect(files[f"{D.TITLE_B}.png"].read_bytes()
                == (fs.SAMPLES / "B_cover.png").read_bytes(), "B cover wrong")
        a_embed = fs.analyze_media(files[f"{D.TITLE_A} [{D.BV_A}]（内嵌字幕）.mkv"])
        b_embed = fs.analyze_media(files[f"{D.TITLE_B} [{D.BV_B}]（内嵌字幕）.mkv"])
        _expect(a_embed["subtitles"] == [{"codec": "subrip", "language": "zh"}], a_embed)
        _expect(b_embed["subtitles"] == [{"codec": "subrip", "language": "en"}], b_embed)
        _expect("A字幕内容" in _mkv_subtitle_text(files[f"{D.TITLE_A} [{D.BV_A}]（内嵌字幕）.mkv"]),
                "A subtitle wrong")
        _expect("B字幕内容" in _mkv_subtitle_text(files[f"{D.TITLE_B} [{D.BV_B}]（内嵌字幕）.mkv"]),
                "B subtitle wrong")
        _expect(not any(name.endswith(".srt") for name in files),
                "embedded subtitles should not publish loose SRT files")
        a_ass = files[f"{D.TITLE_A} · P1（弹幕）.ass"].read_text("utf-8-sig")
        b_ass = files[f"{D.TITLE_B} · P1（弹幕）.ass"].read_text("utf-8-sig")
        _expect("A集弹幕内容" in a_ass and "A集弹幕内容" not in b_ass, "A/B danmaku crossed")
        _expect("B集弹幕内容" in b_ass and fs.ass_max_y(b_ass) == 490, "B danmaku/area wrong")
        cid_paths = [r["path"] for r in fixtures["tls"].requests
                     if r["host"] == "comment.bilibili.com"]
        _expect(f"/{D.CID_A}.xml" in cid_paths and f"/{D.CID_B}.xml" in cid_paths, cid_paths)
        return {"env": env, "qt_paths": locs, "files": sorted(files),
                "a_video": a_info, "b_video": b_info,
                "a_embed_subs": a_embed["subtitles"], "b_embed_subs": b_embed["subtitles"],
                "cid_paths": cid_paths}
    finally:
        _stop_queue(queue, fixtures)


def case_real_partial_retry(base: Path) -> dict:
    from parity127_fixtures import fixture_data as D
    from parity127_fixtures import support as fs
    from link_downloader.next_ui import attachment_parity as A

    app = _core_app()
    env = _assert_env_isolated(base)
    fixtures, queue, run, out, log = _start_queue(base, "partial_retry")
    try:
        locs = _assert_qt_paths_isolated(base)
        route = fixtures["tls"].routes.pop(f"/{D.CID_B}.xml")
        entry, url = _entry_b(cid=D.CID_B)
        result = A.enqueue_episode(queue, entry, _b_params(), url=url, directory=out)
        _expect(result["ok"], result.get("error"))
        tasks = _wait_queue(app, queue)
        parent = next(t for t in tasks if (t.get("operation") or "download") == "download")
        children = [t for t in tasks if t.get("parent_id") == parent["id"]]
        _expect(len(tasks) == 4 and len(children) == 3, _task_brief(tasks))
        _expect(parent["status"] == "completed" and parent.get("verified") is True,
                f"parent should complete: {parent}")
        dan = next(t for t in children if t["operation"] == "download_danmaku")
        _expect(dan["status"] == "failed", f"danmaku should fail without route: {dan}")
        _expect(all(t["status"] == "completed" for t in children
                    if t["operation"] != "download_danmaku"), _task_brief(tasks))
        partial = A.summarize_bundle(tasks, parent["id"], plan=result["plan"])
        _expect(partial["state"] == "partial" and partial["videoCompleted"] is True
                and partial["allSuccess"] is False and partial["attachmentsOk"] is False,
                partial)
        files_before = sorted(p.name for p in _files(out))
        _expect(f"{D.TITLE_B} [{D.BV_B}].mp4" in files_before
                and f"{D.TITLE_B}.png" in files_before
                and f"{D.TITLE_B} [{D.BV_B}]（内嵌字幕）.mkv" in files_before
                and not any(name.endswith(".ass") for name in files_before), files_before)

        fixtures["tls"].routes[f"/{D.CID_B}.xml"] = route
        first_retry = A.retry_failed_attachments(queue, parent["id"], plan=result["plan"])
        _expect(first_retry["ok"] and len(first_retry["retried"]) == 1,
                f"first retry: {first_retry}")
        _expect(first_retry["retriedOps"][0]["operation"] == "download_danmaku",
                first_retry["retriedOps"])
        second_retry = A.retry_failed_attachments(queue, parent["id"], plan=result["plan"])
        _expect(second_retry["ok"] and second_retry["retried"] == [],
                f"retry duplicated an active task: {second_retry}")
        _expect(any(item["id"] == dan["id"] for item in second_retry["skipped"]),
                second_retry["skipped"])
        tasks_after = _wait_queue(app, queue)
        _expect(len(tasks_after) == 4, f"retry created duplicate tasks: {_task_brief(tasks_after)}")
        parent_after = next(t for t in tasks_after if t["id"] == parent["id"])
        complete = A.summarize_bundle(tasks_after, parent_after["id"], plan=result["plan"])
        _expect(complete["state"] == "complete" and complete["allSuccess"] is True,
                f"retry did not recover: {complete}")
        files_after = sorted(p.name for p in _files(out))
        ass_name = f"{D.TITLE_B} · P1（弹幕）.ass"
        _expect(ass_name in files_after and len(files_after) == len(files_before) + 1,
                (files_before, files_after))
        ass_text = (out / ass_name).read_text("utf-8-sig")
        _expect("B集弹幕内容" in ass_text and fs.ass_max_y(ass_text) == 490, "retry content wrong")
        third_retry = A.retry_failed_attachments(queue, parent_after["id"], plan=result["plan"])
        _expect(third_retry["ok"] and third_retry["retried"] == [],
                f"completed task retried: {third_retry}")
        _expect(len(queue.tasks) == 4 and sorted(p.name for p in _files(out)) == files_after,
                "retry after completion changed tasks/files")
        return {"env": env, "qt_paths": locs, "partial_state": partial["state"],
                "partial_error": partial["error"], "first_retry": first_retry["retriedOps"],
                "second_retry_skipped": second_retry["skipped"],
                "final_state": complete["state"], "files": files_after,
                "task_count": len(queue.tasks), "ass_max_y": fs.ass_max_y(ass_text)}
    finally:
        _stop_queue(queue, fixtures)


def case_real_missing_resource(base: Path) -> dict:
    from parity127_fixtures import fixture_data as D
    from link_downloader.next_ui import attachment_parity as A

    app = _core_app()
    env = _assert_env_isolated(base)
    fixtures, queue, run, out, log = _start_queue(base, "missing")
    try:
        locs = _assert_qt_paths_isolated(base)
        entry, url = _entry_s()
        blocked = A.enqueue_episode(queue, entry, _b_params(), url=url, directory=out)
        _expect(not blocked["ok"] and "字幕" in blocked["error"], blocked)
        _expect(not queue.tasks, f"blocked request enqueued tasks: {_task_brief(queue.tasks.values())}")
        _expect(not _files(out), "blocked request wrote files")
        # A plain video task may complete, but the blocked plan summary must not
        # call the bundle all-success while the requested subtitle is missing.
        params_video = {"outputMode": "video", "withCover": False, "withSubtitle": False,
                        "withDanmaku": False, "embedSubtitle": False, "danmakuArea": 0,
                        "subtitleTrack": ""}
        ok = A.enqueue_episode(queue, entry, params_video, url=url, directory=out)
        _expect(ok["ok"], ok.get("error"))
        tasks = _wait_queue(app, queue)
        _expect(len(tasks) == 1 and tasks[0]["status"] == "completed", _task_brief(tasks))
        want_plan = A.plan_attachments(entry, _b_params(), url=url)
        summary = A.summarize_bundle(tasks, tasks[0]["id"], plan=want_plan)
        _expect(summary["state"] == "partial" and summary["videoCompleted"] is True
                and summary["allSuccess"] is False and summary["missing"],
                f"missing attachment reported success: {summary}")
        _expect(_files(out) and _files(out)[0].name == f"{D.TITLE_S} [{D.BV_S}].mp4",
                [p.name for p in _files(out)])
        return {"env": env, "qt_paths": locs, "blocked_error": blocked["error"],
                "summary": {k: summary[k] for k in ("state", "allSuccess", "videoCompleted",
                                                     "attachmentsOk", "error")},
                "missing": summary["missing"], "files": [p.name for p in _files(out)]}
    finally:
        _stop_queue(queue, fixtures)


def case_real_conflict(base: Path) -> dict:
    from parity127_fixtures import fixture_data as D
    from parity127_fixtures import support as fs
    from link_downloader.next_ui import attachment_parity as A

    app = _core_app()
    env = _assert_env_isolated(base)
    fixtures, queue, run, out, log = _start_queue(base, "conflict")
    try:
        locs = _assert_qt_paths_isolated(base)
        cover_sentinel = out / f"{D.TITLE_B}.png"
        sub_sentinel = out / f"{D.TITLE_B} · en（人工）.srt"
        cover_sentinel.write_bytes(b"pre-existing-cover")
        sub_sentinel.write_text("pre-existing-subtitle", encoding="utf-8")
        entry, url = _entry_b(cid=D.CID_B)
        params = _b_params(withDanmaku=False, embedSubtitle=False)
        plan = A.plan_attachments(entry, params, url=url, directory=str(out))
        _expect(plan["ok"], plan["issues"])
        preview = plan["previewNames"]
        _expect(preview["cover"]["conflict"] and preview["subtitle"]["conflict"], preview)
        result = A.enqueue_episode(queue, entry, params, url=url, directory=out)
        _expect(result["ok"], result.get("error"))
        tasks = _wait_queue(app, queue)
        _expect(len(tasks) == 3 and all(t["status"] == "completed" for t in tasks),
                _task_brief(tasks))
        _expect(cover_sentinel.read_bytes() == b"pre-existing-cover", "existing cover overwritten")
        _expect(sub_sentinel.read_text("utf-8") == "pre-existing-subtitle",
                "existing subtitle overwritten")
        new_cover = out / preview["cover"]["name"]
        new_sub = out / preview["subtitle"]["name"]
        _expect(new_cover.is_file() and new_sub.is_file(),
                f"renamed outputs missing: {sorted(p.name for p in _files(out))}")
        _expect(new_cover.read_bytes() == (fs.SAMPLES / "B_cover.png").read_bytes(),
                "renamed cover is not B")
        _expect("B字幕内容" in new_sub.read_text("utf-8-sig"), "renamed subtitle wrong")
        summary = A.summarize_bundle(tasks, result["task"]["id"], plan=result["plan"])
        _expect(summary["state"] == "complete" and summary["allSuccess"] is True, summary)
        return {"env": env, "qt_paths": locs, "preview": preview,
                "files": sorted(p.name for p in _files(out)),
                "sentinels_unchanged": True}
    finally:
        _stop_queue(queue, fixtures)


def case_real_privacy(base: Path) -> dict:
    from parity127_fixtures import fixture_data as D
    from link_downloader.next_ui import attachment_parity as A

    app = _core_app()
    env = _assert_env_isolated(base)
    fixtures, queue, run, out, log = _start_queue(base, "privacy")
    try:
        locs = _assert_qt_paths_isolated(base)
        secret = "TOKEN_LEAK_CHECK_123"
        sig = "SIGNATURESECRET"
        entry, raw_url = _entry_b(cid=D.CID_B, url_extra=f"&token={secret}&signature={sig}")
        params = _b_params(withSubtitle=False, embedSubtitle=False, withDanmaku=False)
        plan = A.plan_attachments(entry, params, url=raw_url, directory=str(out))
        _expect(plan["ok"], plan["issues"])
        _expect(secret not in json.dumps(plan, ensure_ascii=False)
                and sig not in json.dumps(plan, ensure_ascii=False), "plan leaked secret")
        result = A.enqueue_episode(queue, entry, params, url=raw_url, directory=out)
        _expect(result["ok"], result.get("error"))
        tasks = _wait_queue(app, queue)
        _expect(len(tasks) == 2 and all(t["status"] == "completed" for t in tasks),
                _task_brief(tasks))
        persisted = (run / "data" / "video-tasks.json").read_text(encoding="utf-8")
        combined = json.dumps({"tasks": tasks, "result": {k: v for k, v in result.items()
                                                           if k not in {"task", "parent", "children", "plan"}}},
                              ensure_ascii=False) + persisted
        _expect(secret not in combined and sig not in combined, "secret leaked into tasks/result")
        parent = next(t for t in tasks if (t.get("operation") or "download") == "download")
        _expect(parent["url"] == f"https://www.bilibili.com/video/{D.BV_B}/?p=1",
                f"stored url not canonical: {parent['url']}")
        child = next(t for t in tasks if t.get("parent_id") == parent["id"])
        _expect(child["url"] == parent["url"], "child url leaked raw address")
        _expect(len(_files(out)) == 2, [p.name for p in _files(out)])
        return {"env": env, "qt_paths": locs, "stored_url": parent["url"],
                "files": [p.name for p in _files(out)],
                "secret_in_artifacts": False}
    finally:
        _stop_queue(queue, fixtures)


CASE_FUNCS = {
    "pure_planning": case_pure_planning,
    "qml_component": case_qml_component,
    "real_bundle_b": case_real_bundle_b,
    "real_area_50_vs_100": case_real_area_50_vs_100,
    "real_standalone": case_real_standalone,
    "real_ab_episodes": case_real_ab_episodes,
    "real_partial_retry": case_real_partial_retry,
    "real_missing_resource": case_real_missing_resource,
    "real_conflict": case_real_conflict,
    "real_privacy": case_real_privacy,
}


# ---------------------------------------------------------------------------
# Unittest wrapper (parent process never imports Qt or the product)
# ---------------------------------------------------------------------------
class _AttachmentCase(unittest.TestCase):
    case = ""

    def test_case(self) -> None:
        result = _run_case(self.case)
        if not result.get("ok"):
            self.fail(f"{self.case} failed: {result.get('error')}\n{result.get('traceback', '')}")
        if not result.get("real_dirs_unchanged"):
            self.fail(f"{self.case} changed real user dirs: "
                      f"{result.get('real_dirs_before')} -> {result.get('real_dirs_after')}")


def _make(case: str):
    name = "Test_" + case
    cls = type(name, (_AttachmentCase,), {"case": case})
    cls.__doc__ = f"isolated attachment case {case}"
    return cls


for _case in CASES:
    globals()["Test_" + _case] = _make(_case)
del _case
del _AttachmentCase


if __name__ == "__main__":
    if "--run-case" in sys.argv:
        idx = sys.argv.index("--run-case")
        case = sys.argv[idx + 1]
        base_idx = sys.argv.index("--base")
        base_dir = Path(sys.argv[base_idx + 1])
        _child_prepare(base_dir)
        before = _real_dirs_snapshot()
        fn = CASE_FUNCS[case]
        try:
            info = fn(base_dir) or {}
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
