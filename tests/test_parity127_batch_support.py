"""B4 batch/episode helpers (owned by tests/test_parity127_batch.py).

Pure range/filter/batch/gallery/details helpers, real QML picker interaction
helpers and the isolated-copy feature drills for the B4 regressions.
"""
from __future__ import annotations

import json
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
for _p in (str(ROOT), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from PySide6.QtCore import QPointF  # noqa: E402
from parity127_fixtures import support as fs  # noqa: E402


def workbench(run_dir: Path, *, app=None):
    from parity127_fixtures.harness import Workbench

    return Workbench(Path(run_dir), season=False, app=app, extra_season=None)

def rows(n=60):
    rows = []
    for i in range(1, n + 1):
        if i == 1:
            bv, title, dur, cid = "BV1ParityA01", TITLE_A, 620000, 1110001
        elif i == 2:
            bv, title, dur, cid = "BV1ParityB02", TITLE_B, 467000, 2220002
        elif i == 3:
            bv, title, dur, cid = "BV1ParityS03", "新链接单视频", 90000, 3330003
        elif i == 8:
            bv, title, dur, cid = "BV1Ep000008", "特别篇 · 老板不在", 300008, 4000008
        elif i == 20:
            bv, title, dur, cid = "BV1Ep000020", "第 20 期 下班打游戏", 300020, 4000020
        elif i == 21:
            bv, title, dur, cid = "BV1Ep000021", "第 21 期 老板来了", 300021, 4000021
        else:
            bv, title, dur, cid = f"BV1Ep{i:06d}", f"第 {i} 期", 300000 + i, 4000000 + i
        group = "第 2 组" if i > 30 else "第 1 组"
        rows.append({"url": f"https://www.bilibili.com/video/{bv}/?p={1 if i < 4 else 1}", "title": title,
                     "section": group, "seasonTitle": "串子大赛合集", "duration_ms": dur, "cid": cid})
    return rows


def reveal(wb, name):
    """Scroll any enclosing Flickable so the item can actually be clicked."""
    from parity127_fixtures.harness import walk

    item = next((i for i in walk(wb.win.contentItem())
                 if i.objectName() == name and i.isVisible()), None)
    if item is None:
        return None
    parent = item.parentItem()
    while parent is not None:
        try:
            if parent.property("contentY") is not None and parent.property("contentHeight") is not None:
                content = parent.property("contentItem") or parent
                y = float(item.mapToItem(content, QPointF(0, 0)).y())
                height = float(parent.property("height"))
                viewport = float(parent.property("contentHeight"))
                target = max(0.0, min(y - height / 2 + float(item.height()) / 2,
                                      max(0.0, viewport - height)))
                parent.setProperty("contentY", target)
                wb.pump(0.1)
                break
        except Exception:
            pass
        parent = parent.parentItem()
    return item


def click(wb, name, pump=0.12):
    reveal(wb, name)
    info = wb.click(name)
    wb.pump(pump)
    return info


def type_text(wb, object_name, text):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from parity127_fixtures.harness import walk

    field = next(i for i in walk(wb.win.contentItem())
                 if i.objectName() == object_name and i.isVisible())
    inp = next(i for i in walk(field) if i.metaObject().className().startswith("QQuickTextInput"))
    inp.forceActiveFocus()
    wb.pump(0.05)
    QTest.keyClick(wb.win, Qt.Key_A, Qt.ControlModifier)
    QTest.keyClick(wb.win, Qt.Key_Backspace)
    # QTest.keyClick only accepts ASCII/Qt.Key keys; CJK text is entered the
    # same way an IME commit reaches a TextInput (text property update).
    current = ""
    for ch in text:
        if ord(ch) < 128:
            QTest.keyClick(wb.win, ch)
            current += ch
        else:
            current += ch
            inp.setProperty("text", current)
    wb.pump(0.12)
    return inp


def checked(wb):
    return [s["itemKey"] for s in wb.row().get("subItems") or [] if s.get("checked")]


def ui_names(wb):
    return {i.objectName() for i in wb.items() if i.objectName()}


def text(wb, name):
    item = next((i for i in wb.items() if i.objectName() == name), None)
    return str(item.property("text") or "") if item is not None else ""


def pure_logic(base: Path) -> dict:
    from link_downloader.next_ui import batch_parity as B
    from link_downloader import product_check

    out = {}
    assert B.parse_number_ranges("1-3,5,8", 60) == (1, 2, 3, 5, 8)
    assert B.parse_number_ranges(" 2 – 4 ，6 ", 10) == (2, 3, 4, 6)
    for bad in ("", "0", "5-2", "1-", "-2", "a", "1,,2", "1-3,61"):
        try:
            B.parse_number_ranges(bad, 60)
        except ValueError:
            pass
        else:
            raise AssertionError(f"range accepted: {bad!r}")
    out["range"] = "ok"
    items = [{"itemKey": f"s{i}", "number": i, "title": ("老板" if i in (2, 8) else f"第{i}集"),
              "checked": i in (1, 8), "selectable": i != 3} for i in range(1, 11)]
    shown = B.filter_episodes(items, "老板")
    assert [s["number"] for s in shown] == [2, 8]
    st = B.stats(items, shown)
    assert st == {"total": 10, "selectable": 9, "selected": 2, "filtered": 2, "hiddenSelected": 1}, st
    shown2 = B.filter_episodes(items, "", hide_selected=True)
    assert 1 not in [s["number"] for s in shown2] and 8 not in [s["number"] for s in shown2]
    assert B.selection_numbers(items) == "1,8"
    out["filter_stats"] = st
    reasons = {
        "pan": B.batch_skip_reason({"source": "quark", "mode": "share", "status": "ready"}),
        "coll": B.batch_skip_reason({"source": "video", "mode": "collection", "status": "ready"}),
        "parts": B.batch_skip_reason({"source": "video", "mode": "parts", "status": "ready", "subItems": [{}, {}]}),
        "live": B.batch_skip_reason({"source": "video", "mode": "single", "status": "ready", "isLive": True}),
        "not_ready": B.batch_skip_reason({"source": "video", "mode": "single", "status": "parsing"}),
        "no_tier": B.batch_skip_reason({"source": "video", "mode": "single", "status": "ready"}, [1080, 720], 480),
        "ok": B.batch_skip_reason({"source": "video", "mode": "single", "status": "ready"}, [1080, 720], 720),
        "best": B.batch_skip_reason({"source": "video", "mode": "single", "status": "ready"}, [1080], 0),
        "gallery": B.batch_skip_reason({"source": "video", "mode": "gallery", "status": "ready"}),
    }
    assert reasons == {"pan": "网盘分享", "coll": "合集类", "parts": "多 P 视频",
                       "live": "直播须单独选择时长", "not_ready": "未解析成功",
                       "no_tier": "无 480p 以内画质", "ok": "", "best": "", "gallery": ""}, reasons
    out["skip_reasons"] = reasons
    plan = B.batch_plan([
        {"entryKey": "a", "source": "video", "mode": "single", "status": "ready", "qualities": [{"value": 480}]},
        {"entryKey": "b", "source": "video", "mode": "single", "status": "ready", "qualities": [{"value": 720}]},
        {"entryKey": "c", "source": "quark", "mode": "share", "status": "ready"},
    ], {"a": [480], "b": [720]}, 480)
    assert plan["eligible"] == ["a"] and plan["skipped"] == {"无 480p 以内画质": ["b"], "网盘分享": ["c"]}, plan
    assert B.height_value(720.0) == 720 and B.height_value(True) == 0 and B.height_value(33) == 0
    summary = B.format_batch_summary(1, plan["skipped"])
    assert "已加入 1 条" in summary and "未处理：无 480p 以内画质、网盘分享" in summary, summary
    assert "没有可批量加入的条目：网盘分享" in B.format_batch_summary(0, {"网盘分享": ["c"]})
    preview = B.naming_preview("{collection} - {index} - {title}", "标题", "作者", "合集", 2, str(base / "out"))
    assert preview == "合集 - 2 - 标题", preview
    assert B.naming_preview("{author} - {title}", "标题", "", "合集", 2, str(base / "out")) == "标题"
    assert B.naming_preview("{collection} - {index} - {title}", "标题", "作者", "", 2, str(base / "out")) == "标题"
    out["naming"] = preview
    names = B.batch_preview_names([
        {"title": "甲", "author": "作者"}, {"title": "乙", "author": "作者"}, {"title": "丙"},
        {"title": "丁"},
    ], "{author} - {title}", str(base / "out"))
    assert names["count"] == 4 and len(names["names"]) == 3 and names["names"][0] == "作者 - 甲", names
    out["preview_names"] = names
    dt = B.details_text({"title": "标题 <b>x</b>", "author": "作者",
                         "description": "看 https://bad.example/a?token=1 和 cookie: abc", "view_count": 0})
    assert "标题" in dt and "作者" in dt and "0 次播放" in dt and "bad.example" not in dt and "cookie" not in dt, dt
    assert B.details_text({"title": "仅有标题"}) == "标题　仅有标题"
    assert B.details_text({"description": ""}) == ""
    live = B.details_text({"title": "直播", "view_count": 12345, "live": "live",
                           "episode_number": 2, "episode_count": 10})
    assert "12,345 次播放" in live and "直播中" in live and "第 2 集 / 共 10 集" in live, live
    out["details"] = dt
    assert B.live_preset_allowed(21600) and B.live_preset_allowed(900) and not B.live_preset_allowed(10)
    out_dir = base / "out"
    out_dir.mkdir(exist_ok=True)
    op = B.output_preview(str(out_dir), "样例 - 标题", "download", "rename", 1000)
    assert op["name"] == "样例 - 标题.mp4" and op["required"] == 1000 and not op["short"], op
    # gallery plan: saved/active/duplicate/invalid/missing and content change
    gout = base / "gout"
    gout.mkdir(exist_ok=True)
    saved = gout / "saved.png"
    saved.write_bytes(b"png-bytes")
    stamp = product_check.fingerprint(saved)
    urls = {"gallery:douyin:1": "https://www.douyin.com/note/1#media=image.1.aa",
            "gallery:douyin:2": "https://www.douyin.com/note/1#media=image.2.bb",
            "gallery:douyin:3": "https://www.douyin.com/note/1#media=live.3.cc",
            "gallery:douyin:4": "https://www.douyin.com/note/1#media=audio.4.dd"}
    subs = [{"itemKey": "gallery:douyin:1", "number": 1, "title": "已保存", "mediaKind": "image"},
            {"itemKey": "gallery:douyin:2", "number": 2, "title": "队列中", "mediaKind": "image"},
            {"itemKey": "gallery:douyin:3", "number": 3, "title": "实况", "mediaKind": "live"},
            {"itemKey": "gallery:douyin:4", "number": 4, "title": "音频", "mediaKind": "audio"},
            {"itemKey": "gallery:douyin:5", "number": 5, "title": "失效", "mediaKind": "image",
             "selectable": False}]
    entry = {"entryKey": "e-g", "mode": "gallery", "title": "图集", "subs": subs, "urls": urls}
    tasks = [
        {"url": urls["gallery:douyin:1"], "operation": "download_douyin_media", "saveDir": str(gout),
         "status": "completed", "filePath": str(saved), "fileStamp": stamp},
        {"url": urls["gallery:douyin:2"], "operation": "download_douyin_media", "saveDir": str(gout),
         "status": "queued"},
    ]
    gp = B.gallery_plan([entry, entry], tasks, str(gout), "all")
    assert gp["counts"] == {"missing": 2, "saved": 1, "active": 1, "duplicate": 4, "invalid": 2}, gp
    assert gp["remaining"] == 0 and len(gp["items"]) == 2
    gp_checked = B.gallery_plan(
        [{**entry, "subs": [dict(s, checked=s["itemKey"] == "gallery:douyin:2") for s in subs]}],
        tasks, str(gout), "checked")
    assert gp_checked["counts"]["active"] == 1 and gp_checked["items"] == [], gp_checked
    gp_live = B.gallery_plan([entry], tasks, str(gout), "live")
    assert len(gp_live["items"]) == 1 and gp_live["items"][0]["kind"] == "live", gp_live
    saved.write_bytes(b"changed")
    gp_changed = B.gallery_plan([entry], tasks, str(gout), "all")
    assert gp_changed["counts"]["saved"] == 0 and gp_changed["counts"]["missing"] == 3, gp_changed["counts"]
    out["gallery_counts"] = gp["counts"]
    # confirmation plan
    cdir = base / "cout"
    cdir.mkdir(exist_ok=True)
    (cdir / "合集 - 2 - 标题.mp4").write_bytes(b"x")
    entry2 = {"title": "标题", "author": "作者", "episodeTitle": "合集", "outputIndex": 2,
              "availableTracks": {"manual:zh": {"language": "zh", "kind": "manual"}},
              "executionUrl": "https://www.bilibili.com/video/BV1ParityA01/?p=1"}
    params = {"outputMode": "video", "withCover": True, "namingTemplate": "{author} - {title}",
              "conflict": "rename"}
    cp = B.output_confirmation_plan(entry2, params, str(cdir), 720)
    assert cp["count"] == 2 and cp["entries"] == ["video", "cover"] and len(cp["names"]) == 2, cp
    assert cp["names"][0] == "作者 - 标题.mp4" and cp["names"][1] == "作者 - 标题.jpg", cp["names"]
    assert cp["total"] is None and cp["unknown"] and cp["free"] > 0, cp
    try:
        B.output_confirmation_plan(entry2, {"outputMode": "audio", "withCover": True}, str(cdir))
    except ValueError as error:
        assert "随片附件" in str(error)
    else:
        raise AssertionError("attachments with audio should be rejected")
    cp2 = B.output_confirmation_plan(
        {"title": "标题", "selectedSizeBytes": 999, "availableTracks": {},
         "executionUrl": "https://www.bilibili.com/video/BV1ParityA01/?p=1"},
        {"outputMode": "cover", "namingTemplate": "{title}", "conflict": "rename"}, str(cdir))
    assert cp2["entries"] == ["cover"] and cp2["names"] == ["标题.jpg"], cp2
    out["confirmation"] = {"count": cp["count"], "names": cp["names"]}
    return out


def _load_season(wb, n=60):
    from parity127_fixtures import scenario as S

    ctrl = wb.ctrl
    ctrl.updateParams({"saveDirectory": str(wb.out)})
    ctrl.submitMixedText(S.URL_A)
    ek = ctrl.selectedEntryKey
    ctrl._on_preview_list(ek, "parts", {
        "title": "串子大赛合集",
        "parts": [{"page": 1, "title": U.TITLE_A, "url": S.URL_A}],
        "season": U.rows(n),
    })
    wb.pump(0.35)
    return ek


def _visible_episode_keys(wb):
    skip = {"episodeSelectGroup", "episodeSelectGroupAll", "episodeInvert", "episodeClear",
            "episodeClearFilters", "episodeHideSelected", "episodeApplyRange", "episodeGrid",
            "episodePicker", "episodeSearch", "episodeRange", "episodeStats", "episodeRangeMessage",
            "episodeEmpty", "episodeFilterNote", "episodeSelectionPreview", "episodeEmptyText"}
    return [i.objectName().removeprefix("episode-") for i in wb.items()
            if i.objectName().startswith("episode-") and i.objectName() not in skip and i.isVisible()]


def picker_qml_60(base: Path) -> dict:
    from parity127_fixtures.harness import ensure_app
    from parity127_fixtures import scenario as S

    app = ensure_app()
    wb = workbench(base / "wb", app=app)
    out = {}
    try:
        _load_season(wb, 60)
        out["warnings_initial"] = list(wb.warnings[:3])
        original = U.checked(wb)
        assert U.click(wb, "previewEpisode-season:1")["clicked"]
        assert "预览 · " in U.text(wb, "episodeSelectionPreview")
        assert U.checked(wb) == original
        assert wb.row().get("mode") == "collection" and wb.row().get("selectedCount") == 1
        assert U.click(wb, "episodeClear")["clicked"]
        assert wb.row().get("selectedCount") == 0
        U.type_text(wb, "episodeRange", "1-3,5,8")
        assert U.click(wb, "episodeApplyRange")["clicked"]
        got = U.checked(wb)
        assert got == ["season:1", "season:2", "season:3", "season:5", "season:8"], got
        out["range_checked"] = got
        assert "已选 5 / 共 60 项" in U.text(wb, "episodeStats"), U.text(wb, "episodeStats")
        assert "1-3,5,8" in U.text(wb, "episodeSelectionPreview")
        for bad, marker in (("5-2", "倒序"), ("1-3,61", "超出范围"), ("1,,2", "空项"),
                            ("0", "从 1 开始"), ("x", "无法识别")):
            U.type_text(wb, "episodeRange", bad)
            U.click(wb, "episodeApplyRange")
            assert U.checked(wb) == got, (bad, U.checked(wb))
            msg = U.text(wb, "episodeRangeMessage")
            assert marker in msg, (bad, msg)
        out["bad_range_msg"] = U.text(wb, "episodeRangeMessage")
        U.type_text(wb, "episodeSearch", "老板")
        wb.pump(0.1)
        visible = _visible_episode_keys(wb)
        assert set(visible) == {"season:2", "season:8", "season:21"}, visible
        out["search_visible"] = sorted(visible)
        stats = U.text(wb, "episodeStats")
        assert "筛选结果 3 / 60 项" in stats and "隐藏已选 3 项" in stats, stats
        out["search_stats"] = stats
        assert U.click(wb, "episodeShowHiddenSelected")["clicked"]
        assert wb.ctrl.episodeListModel.reviewing
        assert wb.ctrl.episodeListModel.visibleKeys() == got
        assert U.checked(wb) == got
        assert U.click(wb, "episodeShowHiddenSelected")["clicked"]
        assert not wb.ctrl.episodeListModel.reviewing
        assert set(_visible_episode_keys(wb)) == set(visible)
        assert U.text(wb, "episodeStats") == stats
        assert U.checked(wb) == got
        U.click(wb, "episodeClear")
        U.type_text(wb, "episodeRange", "1-3,5,8")
        U.click(wb, "episodeApplyRange")
        assert U.checked(wb) == ["season:2", "season:8"], U.checked(wb)
        out["range_filter_checked"] = U.checked(wb)
        assert U.click(wb, "episodeSelectGroup")["clicked"]
        assert U.checked(wb) == ["season:2", "season:8", "season:21"], U.checked(wb)
        out["select_all_filtered"] = U.checked(wb)
        assert U.click(wb, "episodeInvert")["clicked"]
        assert U.checked(wb) == [], U.checked(wb)
        U.click(wb, "episodeClearFilters")
        U.type_text(wb, "episodeSearch", "串子")
        assert U.click(wb, "episode-season:1")["clicked"]
        U.type_text(wb, "episodeSearch", "老板")
        assert U.checked(wb) == ["season:1"]
        assert "隐藏已选 1 项" in U.text(wb, "episodeStats"), U.text(wb, "episodeStats")
        assert U.click(wb, "episodeInvert")["clicked"]
        assert U.checked(wb) == ["season:1", "season:2", "season:8", "season:21"], U.checked(wb)
        out["invert_with_hidden"] = U.checked(wb)
        assert U.click(wb, "episodeHideSelected")["clicked"]
        wb.pump(0.1)
        assert _visible_episode_keys(wb) == [], _visible_episode_keys(wb)
        assert any(i.objectName() == "episodeEmpty" and i.isVisible() for i in wb.items())
        assert "隐藏已选 4 项" in U.text(wb, "episodeStats")
        out["empty_text"] = U.text(wb, "episodeEmpty")
        assert U.checked(wb) == ["season:1", "season:2", "season:8", "season:21"]
        U.type_text(wb, "episodeSearch", "不存在的标题")
        assert any(i.objectName() == "episodeEmpty" and i.isVisible() for i in wb.items())
        assert "不存在的标题" in U.text(wb, "episodeEmpty")
        out["search_empty_text"] = U.text(wb, "episodeEmpty")
        U.click(wb, "episodeClearFilters")
        wb.pump(0.15)
        assert wb.row().get("selectedCount") == 4 and len(wb.row().get("subItems")) == 60
        out["restored_visible"] = len(_visible_episode_keys(wb))
        U.type_text(wb, "episodeSearch", "串子")
        assert U.click(wb, "episode-season:1")["clicked"]
        assert U.checked(wb) == ["season:2", "season:8", "season:21"], U.checked(wb)
        assert "2,8,21" in U.text(wb, "episodeSelectionPreview"), U.text(wb, "episodeSelectionPreview")
        out["preview_after_uncheck"] = U.text(wb, "episodeSelectionPreview")
        assert S.enqueue_click(wb), wb.toasts
        wb.pump(0.2)
        wb.wait(lambda: wb.tasks() and all(t.get("status") in {"completed", "failed"} for t in wb.tasks()), 45)
        tasks = wb.tasks()
        out["task_urls"] = sorted(t["url"] for t in tasks)
        out["task_names"] = [t["name"] for t in tasks]
        out["task_statuses"] = [(t["name"], t["status"]) for t in tasks]
        assert len(tasks) == 3, out["task_names"]
        urls_joined = "".join(out["task_urls"])
        assert "BV1ParityB02" in urls_joined and "BV1Ep000008" in urls_joined and "BV1Ep000021" in urls_joined
        # B is a real fixture sample and must complete; the synthetic BVs have no fixture
        # media and fail cleanly without substituting another episode.
        b_task = next(t for t in tasks if "BV1ParityB02" in t["url"])
        assert b_task["status"] == "completed", b_task
        out["warnings"] = list(wb.warnings[:5])
        assert not wb.warnings, wb.warnings
        return out
    finally:
        wb.close()


def picker_mixed_and_empty(base: Path) -> dict:
    from parity127_fixtures.harness import ensure_app

    app = ensure_app()
    wb = workbench(base / "wb", app=app)
    out = {}
    try:
        ek = _load_season(wb, 10)
        ctrl = wb.ctrl
        row = ctrl.parsedEntriesModel.get_entry(ek)
        subs = row["subItems"]
        subs[0].update(state="done", checked=False, selectable=False, reason="已入队")
        subs[3].update(state="failed", reason="该分集不可用", selectable=False, checked=False)
        subs[4]["qualityState"] = "loading"
        subs[5]["qualityState"] = "failed"
        subs[5]["reason"] = "读取失败"
        ctrl._parsed_model.update_entry(ek, {"subItems": subs}, ["subItems", "selectedCount", "selectionSummary"])
        wb.pump(0.25)
        U.click(wb, "episodeClear")
        assert U.click(wb, "episodeSelectGroup")["clicked"]
        got = U.checked(wb)
        assert "season:1" not in got and "season:4" not in got and len(got) == 8, got
        out["select_all_skipped_disabled"] = got
        U.click(wb, "episode-season:4")
        assert "season:4" not in U.checked(wb), U.checked(wb)
        out["disabled_click_ignored"] = True
        U.click(wb, "episodeClear")
        U.type_text(wb, "episodeRange", "1-10")
        U.click(wb, "episodeApplyRange")
        got = U.checked(wb)
        assert "season:1" not in got and "season:4" not in got and len(got) == 8, got
        out["range_skips_disabled"] = len(got)
        U.type_text(wb, "episodeSearch", "彻底没有")
        U.click(wb, "episodeSelectGroup")
        U.click(wb, "episodeInvert")
        assert "彻底没有" in U.text(wb, "episodeEmpty"), U.text(wb, "episodeEmpty")
        assert len(U.checked(wb)) == 8, U.checked(wb)
        out["empty_keeps_selection"] = True
        U.click(wb, "episodeClearFilters")
        U.click(wb, "episodeClear")
        assert U.click(wb, "episode-season:2")["clicked"]
        assert U.checked(wb) == ["season:2"]
        out["focus_title"] = wb.row().get("title")
        names = ["episodeSearch", "episodeRange", "episodeApplyRange", "episodeInvert",
                 "episodeHideSelected", "episodeStats", "episodeSelectionPreview", "episodeEmpty",
                 "episodeGrid"]
        present = U.ui_names(wb)
        assert all(n in present for n in names), [n for n in names if n not in present]
        out["controls"] = names
        out["warnings"] = list(wb.warnings[:5])
        assert not wb.warnings, wb.warnings
        return out
    finally:
        wb.close()


def batch_entries():
    """Mixed entries: 2 Bilibili single samples, a 720p sample, a multi-P, a collection and pan."""
    from parity127_fixtures import fixture_data as D

    base = {"source": "video", "sourceLabel": "视频", "displayHost": "bilibili.com",
            "subtitle": "", "status": "ready", "statusText": "", "statusLevel": "success",
            "issueCode": "", "cardKind": "poster", "coverState": "empty", "coverKey": "",
            "accentRole": "src-bilibili", "durationMs": 90000, "isLive": False,
            "platform": "哔哩哔哩", "published": "", "lockedQualities": [],
            "partCount": 0, "collectionCount": 0, "selectedCount": 0, "selectionSummary": "",
            "subItems": [], "passwordState": "none", "passwordLabel": "",
            "canEnqueue": True, "canReopen": False, "historyId": "", "updatedAtMs": 0,
            "active": False, "site": "bilibili", "audioAvailable": True}
    entries = [
        {**base, "entryKey": "kA", "line": 1, "title": "红色 720P 单视频", "mode": "single",
         "qualities": [{"value": -1, "label": "自动最佳"}, {"value": 720, "label": "720P 准高清"}],
         "author": "UP甲", "selectedSizeBytes": 24998},
        {**base, "entryKey": "kB", "line": 2, "title": "蓝色 480P 单视频", "mode": "single",
         "qualities": [{"value": -1, "label": "自动最佳"}, {"value": 480, "label": "480P 标清"}],
         "author": "UP乙"},
        {**base, "entryKey": "kS", "line": 3, "title": "无字幕 720P 单视频", "mode": "single",
         "qualities": [{"value": -1, "label": "自动最佳"}, {"value": 720, "label": "720P 准高清"}],
         "author": "UP丙", "availableTracks": {}},
        {**base, "entryKey": "kParts", "line": 4, "title": "多 P 视频", "mode": "parts",
         "partCount": 2, "cardKind": "parts", "episodeTitle": "视频分 P",
         "subItems": [
             {"itemKey": "parts:1", "number": 1, "group": "本视频分 P", "title": "P1", "current": True,
              "checked": True, "selectable": True, "durationMs": 1000, "sizeBytes": 100,
              "mediaKind": "video", "state": "idle"},
             {"itemKey": "parts:2", "number": 2, "group": "本视频分 P", "title": "P2", "current": False,
              "checked": True, "selectable": True, "durationMs": 1000, "sizeBytes": 100,
              "mediaKind": "video", "state": "idle"},
         ]},
        {**base, "entryKey": "kColl", "line": 5, "title": "合集视频", "mode": "collection",
         "collectionCount": 2, "cardKind": "collection", "episodeGroups": ["第 1 组"],
         "episodeGroup": "第 1 组", "episodeTitle": "测试合集", "qualities": [],
         "subItems": [
             {"itemKey": "season:1", "number": 1, "group": "第 1 组", "title": U.TITLE_A, "current": True,
              "checked": True, "selectable": True, "durationMs": 620000, "sizeBytes": 100,
              "mediaKind": "video", "state": "idle"},
             {"itemKey": "season:2", "number": 2, "group": "第 1 组", "title": U.TITLE_B, "current": False,
              "checked": True, "selectable": True, "durationMs": 467000, "sizeBytes": 100,
              "mediaKind": "video", "state": "idle"},
         ]},
        {"entryKey": "kPan", "line": 6, "source": "quark", "sourceLabel": "夸克网盘",
         "displayHost": "pan.quark.cn", "title": "网盘分享", "subtitle": "",
         "status": "ready", "statusText": "", "statusLevel": "success", "issueCode": "",
         "mode": "share", "cardKind": "panShare", "coverState": "empty", "coverKey": "",
         "accentRole": "src-quark", "durationMs": -1, "isLive": False, "platform": "",
         "author": "", "published": "", "qualities": [], "subItems": [],
         "passwordState": "none", "passwordLabel": "", "canEnqueue": True,
         "canReopen": True, "historyId": "", "updatedAtMs": 0, "active": False,
         "partCount": 0, "collectionCount": 0, "selectedCount": 0,
         "selectionSummary": "", "audioStreams": [], "audioAvailable": True, "lockedQualities": []},
    ]
    urls = {"kA": f"https://www.bilibili.com/video/{D.BV_A}/?p=1",
            "kB": f"https://www.bilibili.com/video/{D.BV_B}/?p=1",
            "kS": f"https://www.bilibili.com/video/{D.BV_S}/?p=1",
            "kParts": f"https://www.bilibili.com/video/{D.BV_H}/?p=1",
            "kColl": f"https://www.bilibili.com/video/{D.BV_A}/?p=1"}
    return entries, urls



def perf(base: Path, *, grouped: bool) -> dict:
    """Same-conditions 1000-row timing probe (mirrors AGY-B7 round2 method).

    Works on the main tree (existing per-item slots, no shared controller
    edits) and on the isolated B4 copy (adds setSubItemsBatch) so the two
    measurements can be compared without changing selection semantics.
    """
    from parity127_fixtures.harness import ensure_app

    app = ensure_app()
    wb = workbench(base / "wb", app=app)
    out = {}
    try:
        ctrl = wb.ctrl
        ctrl.updateParams({"saveDirectory": str(wb.out)})
        entries, urls = batch_entries()
        for key, url in urls.items():
            ctrl._private_urls[key] = url
        n = 1000
        if grouped:
            ctrl._parsed_model.load_entries(entries, selected_key="kColl")
            ctrl.activateEntry("kColl")
            wb.pump(0.25)
            groups = [f"合集 {(i // 50) + 1}" for i in range(n)]
            sub_items = [{"itemKey": f"s{i+1}", "number": i + 1, "title": f"P{i+1:04d} 千集分集",
                          "durationMs": 120000 + i * 1000, "group": groups[i],
                          "checked": i == 0, "selectable": True, "state": "idle",
                          "qualityState": "unknown"} for i in range(n)]
            ek = "kColl"
        else:
            ctrl._parsed_model.load_entries(entries, selected_key="kColl")
            ctrl.activateEntry("kColl")
            wb.pump(0.25)
            # Single group -> flat 1000-row list (ONE group like AGY flat_1).
            sub_items = [{"itemKey": f"s{i+1}", "number": i + 1, "title": f"P{i+1:04d} 千集分集",
                          "durationMs": 120000 + i * 1000, "group": "第 1 组",
                          "checked": i == 0, "selectable": True, "state": "idle",
                          "qualityState": "unknown"} for i in range(n)]
            ek = "kColl"
            ctrl._parsed_model.update_entry(ek, {"episodeGroups": ["第 1 组"], "episodeGroup": "第 1 组"},
                                            ["episodeGroups", "episodeGroup"])
            # Flat probe must not hide behind an active filter or hidden-selected toggle.
            U.type_text(wb, "episodeSearch", "")
            U.click(wb, "episodeClearFilters")
            wb.pump(0.1)
        ctrl._parsed_model.update_entry(ek, {"subItems": sub_items}, ["subItems", "selectedCount", "selectionSummary"])
        wb.pump(0.5)
        for _ in range(5):
            app.processEvents()
        wb.win.grabWindow()

        batch_slot = getattr(ctrl, "setSubItemsBatch", None)
        has_batch = callable(batch_slot)
        second = "p2" if not grouped else "s2"
        first = "p1" if not grouped else "s1"

        def reset():
            if has_batch:
                batch_slot(ek, [first], [])
            else:
                ctrl.setAllSubItemsChecked(ek, False)
                ctrl.setSubItemChecked(ek, first, True)
            app.processEvents()
            wb.pump(0.05)

        def measure(fn):
            t0 = time.perf_counter()
            fn()
            app.processEvents()
            wb.win.grabWindow()
            return round((time.perf_counter() - t0) * 1000, 2)

        reset()
        wb.pump(0.1)
        single = []
        for _ in range(5):
            reset()
            single.append(measure(lambda: batch_slot(ek, [second], []) if has_batch
                                  else ctrl.setSubItemChecked(ek, second, True)))
        alls = []
        for _ in range(5):
            reset()
            alls.append(measure(lambda: ctrl.setAllSubItemsChecked(ek, True)))
        reset()
        wb.pump(0.1)
        t0 = time.perf_counter()
        U.type_text(wb, "episodeSearch", "P0999")
        search_ms = round((time.perf_counter() - t0) * 1000, 2)
        search_visible = len(_visible_episode_keys(wb))
        U.click(wb, "episodeClearFilters")
        U.type_text(wb, "episodeRange", "1-3,5,8")
        t0 = time.perf_counter()
        U.click(wb, "episodeApplyRange")
        range_ms = round((time.perf_counter() - t0) * 1000, 2)
        checked_after_range = U.checked(wb)
        if has_batch:
            t0 = time.perf_counter()
            U.click(wb, "episodeInvert")
            invert_ms = round((time.perf_counter() - t0) * 1000, 2)
            selected_after_invert = len(U.checked(wb))
        else:
            # Main tree has no bulk slot: QML falls back to per-item calls, so
            # measure invert only inside a 1-row filter and record the limitation.
            U.type_text(wb, "episodeSearch", "P0001")
            wb.pump(0.1)
            t0 = time.perf_counter()
            U.click(wb, "episodeInvert")
            invert_ms = round((time.perf_counter() - t0) * 1000, 2)
            selected_after_invert = len(U.checked(wb))
            out["invert_scope"] = "filtered to 1 row (full invert needs the batch slot)"
            U.click(wb, "episodeClearFilters")
        select_all_button_ms = None
        # Grouped view has tabs: "全选筛选结果" works on the active group (50 rows)
        # so this is bounded; flat view all-select is covered by select_all_ms.
        if has_batch and grouped:
            t0 = time.perf_counter()
            U.click(wb, "episodeSelectGroup")
            select_all_button_ms = round((time.perf_counter() - t0) * 1000, 2)
        # Real QML click toggle (item 3) measured separately from controller call.
        target3 = "s3"
        qml_toggle = []
        for _ in range(3):
            reset()
            item = next((i for i in wb.items() if i.objectName() == "episode-" + target3), None)
            if item is None:
                break
            qml_toggle.append(measure(lambda: U.click(wb, "episode-" + target3, 0.02)))
        out.update({
            "qml_click_toggle_ms": qml_toggle,
            "qml_click_toggle_median_ms": round(statistics.median(qml_toggle), 2) if qml_toggle else None,
            "grouped": grouped, "n": n, "qml_warnings": len(wb.warnings),
            "controller": "isolated B4 patch (setSubItemsBatch)" if has_batch else "main tree (per-item slots)",
            "single_toggle_ms": single, "single_median_ms": round(statistics.median(single), 2),
            "select_all_ms": alls, "select_all_median_ms": round(statistics.median(alls), 2),
            "search_ms": search_ms, "search_visible": search_visible,
            "range_ms": range_ms, "range_checked_count": len(checked_after_range),
            "range_checked_first": checked_after_range[:8],
            "invert_ms": invert_ms, "selected_after_invert": selected_after_invert,
            "select_all_button_ms": select_all_button_ms,
            "scope_boundary": "no shared controller change on the main tree; measurements separate the QML filter work from controller selection cost",
        })
        return out
    finally:
        wb.close()




def batch_flow_wired(base: Path) -> dict:
    """Verify the production batch controls and queue."""
    from parity127_fixtures.harness import ensure_app

    app = ensure_app()
    wb = workbench(base / "wb", app=app)
    out = {}
    try:
        ctrl = wb.ctrl
        ctrl.updateParams({"saveDirectory": str(wb.out)})
        entries, urls = batch_entries()
        for key, url in urls.items():
            ctrl._private_urls[key] = url
        ctrl._parsed_model.load_entries(entries, selected_key="kA")
        ctrl.activateEntry("kA")
        ctrl._sync_param_options_for_entry("kA")
        wb.pump(0.3)
        assert wb.visible("batchBar"), "batchBar not mounted in workbench"
        names = U.ui_names(wb)
        for required in ("batchHeight_720", "batchEnqueue", "batchClearLimit", "batchPreview",
                         "batchPlanNote", "batchTemplate_3", "batchConflict_skip",
                         "batchTab_bili", "batchTab_gallery", "livePreset_900"):
            assert required in names, f"missing {required}"
        out["controls"] = "ok"
        plan_note = U.text(wb, "batchPlanNote")
        assert "可批量入队" in plan_note and "多 P 视频" in plan_note and "合集类" in plan_note \
            and "网盘分享" in plan_note, plan_note
        out["plan_note_before"] = plan_note
        assert U.click(wb, "batchHeight_720")["clicked"]
        assert ctrl.params["heightLimit"] == 720
        out["limit_selected"] = ctrl.params["heightLimit"]
        assert U.click(wb, "batchHeight_480")["clicked"]
        assert ctrl.params["heightLimit"] == 480
        plan_480 = U.text(wb, "batchPlanNote")
        assert "无 480p 以内画质" in plan_480, plan_480
        out["plan_note_480"] = plan_480
        assert U.click(wb, "batchHeight_720")["clicked"]
        assert ctrl.params["heightLimit"] == 720
        assert U.click(wb, "batchTemplate_3")["clicked"]
        assert ctrl.params["namingTemplate"] == "{author} - {title}"
        preview = U.text(wb, "batchPreview")
        assert "UP甲 - 红色 720P 单视频" in preview, preview
        out["preview"] = preview
        assert U.click(wb, "batchEnqueue")["clicked"]
        wb.pump(0.4)
        result = U.text(wb, "batchResult")
        out["result"] = result
        assert "已加入" in result and "未处理" in result and "多 P 视频" in result and "网盘分享" in result, result
        tasks = list(wb.queue.tasks.values())
        out["tasks"] = [{"url": t["url"], "name": t["name"], "height_limit": t.get("height_limit"),
                         "output_stem": t.get("output_stem"),
                         "operation": t.get("operation", "download")} for t in tasks]
        assert len(tasks) == 3, out["tasks"]
        assert all(t.get("height_limit") == 720 for t in tasks), out["tasks"]
        assert all(t.get("operation", "download") == "download" for t in tasks), out["tasks"]
        ka = next(t for t in tasks if "BV1ParityA01" in t["url"])
        assert ka["output_stem"].startswith("UP甲 - 红色 720P 单视频"), ka
        wb.wait(lambda: all(t.get("status") in {"completed", "failed", "skipped", "cancelled"}
                            for t in wb.queue.tasks.values()), 60)
        out["statuses"] = [(t["name"], t["status"]) for t in wb.queue.tasks.values()]
        before = len(wb.queue.tasks)
        assert U.click(wb, "batchEnqueue")["clicked"]
        wb.pump(0.3)
        assert len(wb.queue.tasks) == before, "second batch click created duplicates"
        out["no_duplicate"] = True
        # single add must not inherit the batch height limit: enqueue B directly with limit still 720
        wb.wait(lambda: all(t.get("status") in {"completed", "failed", "skipped", "cancelled"}
                            for t in wb.queue.tasks.values()), 45)
        from parity127_fixtures import fixture_data as D
        single = {"entryKey": "kSingle", "line": 9, "source": "video", "sourceLabel": "视频",
                  "displayHost": "bilibili.com", "title": D.TITLE_H, "subtitle": "",
                  "status": "ready", "statusText": "就绪", "statusLevel": "success", "issueCode": "",
                  "mode": "single", "cardKind": "poster", "coverState": "empty", "coverKey": "",
                  "accentRole": "src-bilibili", "durationMs": 180000, "isLive": False,
                  "platform": "哔哩哔哩", "author": "UP丁", "published": "",
                  "qualities": [{"value": -1, "label": "自动最佳"}, {"value": 1080, "label": "1080P 高清"}],
                  "audioStreams": [], "audioAvailable": True, "lockedQualities": [],
                  "partCount": 0, "collectionCount": 0, "selectedCount": 0, "selectionSummary": "",
                  "subItems": [], "passwordState": "none", "passwordLabel": "", "canEnqueue": True,
                  "canReopen": False, "historyId": "", "updatedAtMs": 0, "active": False, "site": "bilibili"}
        ctrl._private_urls["kSingle"] = f"https://www.bilibili.com/video/{D.BV_H}/?p=1"
        ctrl._parsed_model.append_entries([single])
        ctrl.activateEntry("kSingle")
        ctrl._sync_param_options_for_entry("kSingle")
        wb.pump(0.15)
        assert ctrl.params["heightLimit"] == 720
        assert ctrl.enqueueEntry("kSingle"), "single enqueue failed"
        wb.pump(0.2)
        single_task = next(t for t in wb.queue.tasks.values() if D.BV_H in t["url"])
        assert not single_task.get("height_limit"), single_task
        assert single_task.get("operation", "download") == "download", single_task
        out["single_limit_ignored"] = single_task.get("height_limit")
        assert U.click(wb, "batchClearLimit")["clicked"]
        assert ctrl.params["heightLimit"] == 0
        out["real_files"] = sorted(p.name for p in wb.output_files())
        # Bilibili batch settings: enable codec=h264, lang=en, danmaku=50, cover, embed, audio, skip
        assert U.click(wb, "batchTab_bili")["clicked"]
        for obj in ("biliBatch_codec_h264", "biliBatch_lang_en", "biliBatch_danmaku_50",
                    "biliBatch_toggle_cover", "biliBatch_toggle_valid" if False else "biliBatch_toggle_audio",
                    "biliBatch_toggle_skip"):
            assert U.click(wb, obj)["clicked"], obj
        bili = dict(ctrl.biliBatch)
        out["bili_batch"] = bili
        assert bili.get("codec") == "h264" and bili.get("language") == "en" \
            and bili.get("danmaku") == 50 and bili.get("cover") is True \
            and bili.get("audio") is True and bili.get("skip") is True, bili
        out["warnings"] = list(wb.warnings[:5])
        assert not wb.warnings, wb.warnings
        return out
    finally:
        wb.close()


def batch_features(base: Path) -> dict:
    """Workbench features: Bilibili batch settings, details, gallery backfill."""
    from parity127_fixtures.harness import ensure_app

    app = ensure_app()
    wb = workbench(base / "wb", app=app)
    out = {}
    try:
        ctrl = wb.ctrl
        ctrl.updateParams({"saveDirectory": str(wb.out)})
        entries, urls = batch_entries()
        for k, u in urls.items():
            ctrl._private_urls[k] = u
        ctrl._parsed_model.load_entries(entries, selected_key="kA")
        ctrl.activateEntry("kA")
        ctrl._sync_param_options_for_entry("kA")
        wb.pump(0.25)
        # --- Bilibili batch settings through real QML clicks
        assert U.click(wb, "batchTab_bili")["clicked"]
        for obj in ("biliBatch_codec_h264", "biliBatch_lang_zh", "biliBatch_danmaku_50",
                    "biliBatch_toggle_cover", "biliBatch_toggle_audio", "biliBatch_toggle_embed",
                    "biliBatch_toggle_skip"):
            assert U.click(wb, obj)["clicked"], obj
        bili = dict(ctrl.biliBatch)
        out["bili_batch"] = bili
        assert bili.get("codec") == "h264" and bili.get("language") == "zh" \
            and bili.get("danmaku") == 50 and bili.get("cover") is True and bili.get("audio") is True \
            and bili.get("embed") is True and bili.get("skip") is True, bili
        # enqueue single Bilibili entry via controller (uses attachment plan + bili options)
        assert ctrl.enqueueEntry("kA"), "enqueue kA failed"
        wb.pump(0.2)
        parent = next(t for t in wb.queue.tasks.values()
                      if "BV1ParityA01" in t["url"] and not t.get("parent_id"))
        children = [t for t in wb.queue.tasks.values() if t.get("parent_id") == parent["id"]]
        out["bili_parent"] = {k: parent.get(k) for k in ("video_codec", "skip_existing", "name")}
        out["bili_children"] = sorted((t.get("operation"), t.get("area"), t.get("embed"),
                                       tuple(sorted((t.get("subtitle_track") or {}).items())))
                                      for t in children)
        assert parent.get("video_codec") == "h264" and parent.get("skip_existing") is True, parent
        ops = {t.get("operation"): t for t in children}
        assert set(ops) == {"download_cover", "download_original_audio",
                            "download_subtitle", "download_danmaku"}, ops
        assert ops["download_danmaku"].get("area") == 50
        assert ops["download_subtitle"].get("embed") is True
        assert ops["download_subtitle"].get("subtitle_track") == {"bili_preference": "zh"}
        wb.wait(lambda: all(t.get("status") in {"completed", "failed", "skipped", "cancelled"}
                            for t in wb.queue.tasks.values()), 60)
        out["bili_statuses"] = sorted((t.get("operation", "download"), t.get("status"))
                                      for t in wb.queue.tasks.values())
        out["bili_files"] = sorted(p.name for p in wb.output_files())
        assert any(name.endswith(".mkv") for name in out["bili_files"]), out["bili_files"]
        assert any("弹幕" in name and name.endswith(".ass") for name in out["bili_files"]), out["bili_files"]
        # non-Bilibili single entry is unaffected by Bili batch settings
        non = {"entryKey": "kOther", "line": 20, "source": "video", "sourceLabel": "视频",
               "displayHost": "example.org", "title": "其他站点样片", "subtitle": "",
               "status": "ready", "statusText": "就绪", "statusLevel": "success", "issueCode": "",
               "mode": "single", "cardKind": "poster", "coverState": "empty", "coverKey": "",
               "accentRole": "src-video", "durationMs": 30000, "isLive": False, "platform": "",
               "author": "其他", "published": "", "qualities": [{"value": -1, "label": "自动最佳"}],
               "audioStreams": [], "audioAvailable": True, "lockedQualities": [], "partCount": 0,
               "collectionCount": 0, "selectedCount": 0, "selectionSummary": "", "subItems": [],
               "passwordState": "none", "passwordLabel": "", "canEnqueue": True, "canReopen": False,
               "historyId": "", "updatedAtMs": 0, "active": False, "site": "example"}
        ctrl._private_urls["kOther"] = "https://example.org/watch?v=other1"
        ctrl._parsed_model.append_entries([non])
        ctrl.activateEntry("kOther")
        ctrl._sync_param_options_for_entry("kOther")
        wb.pump(0.15)
        assert ctrl.enqueueEntry("kOther"), "enqueue other failed"
        wb.pump(0.15)
        other_task = next(t for t in wb.queue.tasks.values() if "example.org" in t["url"])
        assert not other_task.get("video_codec") and not other_task.get("skip_existing"), other_task
        out["other_unaffected"] = True
        # --- media details + copy + save preview PNG
        ctrl._media_details["kA"] = {"description": "示例简介 https://bad.example/x?token=1",
                                     "view_count": 12345, "live": "replay"}
        details = ctrl.mediaDetails("kA")
        out["details"] = {k: details.get(k) for k in ("title", "author", "viewCount", "text", "hasImage")}
        assert "12,345 次播放" in details["text"] and "bad.example" not in details["text"], details
        assert ctrl.copyMediaDetails(0) is True
        from PySide6.QtWidgets import QApplication
        assert "12,345" in QApplication.clipboard().text()
        png = base / "saved_preview.png"
        from PySide6.QtGui import QImage, QColor
        img = QImage(8, 8, QImage.Format.Format_RGBA8888)
        img.fill(QColor(10, 120, 200, 255))
        ctrl._preview_bridge._images["covA"] = img
        ctrl._parsed_model.update_entry("kA", {"coverKey": "covA", "coverState": "ready"},
                                        ["coverKey", "coverState"])
        details = ctrl.mediaDetails("kA")
        assert details["hasImage"] is True
        assert ctrl.copyMediaPreview() is True
        assert not QApplication.clipboard().image().isNull()
        assert ctrl.saveMediaPreview(str(png)) is True and png.is_file() and png.stat().st_size > 0
        out["details_copy_save"] = "3/3"
        # --- gallery backfill plan/submit through controller
        gal = {"entryKey": "kG", "line": 21, "source": "video", "sourceLabel": "视频",
               "displayHost": "douyin.com", "title": "图集样本", "subtitle": "", "status": "ready",
               "statusText": "", "statusLevel": "success", "issueCode": "", "mode": "gallery",
               "cardKind": "gallery", "coverState": "empty", "coverKey": "", "accentRole": "src-video",
               "durationMs": -1, "isLive": False, "platform": "抖音", "author": "", "published": "",
               "qualities": [], "audioStreams": [], "audioAvailable": True, "lockedQualities": [],
               "partCount": 0, "collectionCount": 4, "selectedCount": 4, "selectionSummary": "",
               "passwordState": "none", "passwordLabel": "", "canEnqueue": True, "canReopen": False,
               "historyId": "", "updatedAtMs": 0, "active": False, "site": "douyin",
               "subItems": [
                   {"itemKey": "gallery:douyin:1", "number": 1, "title": "图1", "mediaKind": "image",
                    "checked": True, "selectable": True, "state": "idle"},
                   {"itemKey": "gallery:douyin:2", "number": 2, "title": "图2", "mediaKind": "image",
                    "checked": True, "selectable": True, "state": "idle"},
                   {"itemKey": "gallery:douyin:3", "number": 3, "title": "实况3", "mediaKind": "live",
                    "checked": True, "selectable": True, "state": "idle"},
                   {"itemKey": "gallery:douyin:4", "number": 4, "title": "音频4", "mediaKind": "audio",
                    "checked": True, "selectable": True, "state": "idle"},
               ]}
        ctrl._private_urls["kG"] = "https://www.douyin.com/note/1234567890"
        ctrl._private_sub_urls["kG"] = {
            f"gallery:douyin:{i}": f"https://www.douyin.com/note/1234567890#media=image.{i}.{i:02d}"
            for i in range(1, 5)}
        ctrl._parsed_model.append_entries([gal])
        ctrl.activateEntry("kG")
        ctrl._sync_param_options_for_entry("kG")
        wb.pump(0.2)
        gp = ctrl.galleryPlan("all")
        out["gallery_plan"] = gp
        assert gp["counts"]["missing"] == 4 and gp["itemsCount"] == 4, gp
        assert wb.visible("galleryParity"), "gallery panel not visible"
        assert U.click(wb, "batchTab_gallery")["clicked"], "batchTab_gallery not clickable"
        info = U.click(wb, "galleryBatchSubmit")
        out["gallery_click"] = info
        assert info["clicked"], (info, U.text(wb, "batchBar"))
        wb.pump(0.25)
        gal_tasks = [t for t in wb.queue.tasks.values() if t.get("operation") == "download_douyin_media"]
        out["gallery_tasks"] = [(t.get("url"), t.get("operation")) for t in gal_tasks]
        assert len(gal_tasks) == 4, out["gallery_tasks"]
        gp2 = ctrl.galleryPlan("all")
        out["gallery_plan_after"] = gp2
        assert gp2["counts"]["active"] >= 1 and gp2["itemsCount"] == 4 - gp2["counts"]["active"], gp2
        out["gallery_after"] = gp2["counts"]
        out["warnings"] = list(wb.warnings[:5])
        assert not wb.warnings, wb.warnings
        return out
    finally:
        wb.close()


def expand_confirm(base: Path) -> dict:
    """Expand nested parts + expected_size + output confirmation on the workbench."""
    from PySide6.QtCore import QObject, Signal

    from link_downloader.history_bridge import HistoryBridge
    from link_downloader.next_ui.controller import RealStageController
    from link_downloader.settings import SettingsStore
    from link_downloader.video_queue import VideoQueue

    class Job(QObject):
        metadata_ready = Signal(dict)
        completed = Signal(dict)

        def __init__(self, parent=None):
            super().__init__(parent)
            self.request = {}
            self.cancelled = False

        def start(self, op, url, **kw):
            self.request = {"operation": op, "url": url, **kw}

        def cancel(self):
            self.cancelled = True

        def deleteLater(self):
            pass

    class Worker(QObject):
        progress = Signal(dict)
        completed = Signal(dict)

        def start(self, *a, **k):
            pass

        def cancel(self):
            pass

    data = base / "data"
    out_dir = base / "out"
    data.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    store = SettingsStore(data / "settings.json")
    store.set("default_download_dir", str(out_dir))
    store.set("video_download_dir", str(out_dir))
    q = VideoQueue(data, worker=Worker(), web_worker=Worker())
    hb = HistoryBridge(data / "history.sqlite3")
    jobs = []

    def factory(parent):
        job = Job(parent)
        jobs.append(job)
        return job

    ctrl = RealStageController(data_dir=data, settings_store=store, video_queue=q,
                               history_bridge=hb, job_factory=factory,
                               enable_preview_jobs=True, start_engine=False)
    out = {}
    try:
        ctrl.updateParams({"saveDirectory": str(out_dir)})
        entries, urls = batch_entries()
        for k, u in urls.items():
            ctrl._private_urls[k] = u
        coll = dict(entries[4])
        coll.update(mode="collection", episodeGroups=["第 1 组"], episodeGroup="第 1 组",
                    episodeTitle="测试合集", subItems=[
                        {"itemKey": "season:1", "number": 1, "group": "第 1 组", "title": "单P投稿",
                         "current": False, "checked": True, "selectable": True, "durationMs": 1000,
                         "sizeBytes": -1, "mediaKind": "video", "state": "idle", "qualityState": "unknown"},
                        {"itemKey": "season:2", "number": 2, "group": "第 1 组", "title": "多P投稿",
                         "current": True, "checked": True, "selectable": True, "durationMs": 1000,
                         "sizeBytes": -1, "mediaKind": "video", "state": "idle", "qualityState": "unknown"},
                        {"itemKey": "season:3", "number": 3, "group": "第 1 组", "title": "另一单P",
                         "current": False, "checked": False, "selectable": True, "durationMs": 1000,
                         "sizeBytes": -1, "mediaKind": "video", "state": "idle", "qualityState": "unknown"},
                    ])
        ctrl._private_urls["kColl"] = "https://www.bilibili.com/video/BV1ParityA01/?p=1"
        ctrl._private_sub_urls["kColl"] = {
            "season:1": "https://www.bilibili.com/video/BV1ParityA01/?p=1",
            "season:2": "https://www.bilibili.com/video/BV1ParityB02/?p=1",
            "season:3": "https://www.bilibili.com/video/BV1ParityS03/?p=1",
        }
        ctrl._parsed_model.load_entries([coll], selected_key="kColl")
        ctrl.activateEntry("kColl")
        ctrl._set_selection("kColl", ctrl.parsedEntriesModel.get_entry("kColl"), coll["subItems"])
        ctrl._sync_param_options_for_entry("kColl")
        assert ctrl.parsedEntriesModel.get_entry("kColl")["focusItemKey"] == "season:2"
        before = len(jobs)
        assert ctrl.expandSelectedParts("kColl") is True
        expand_job = jobs[before]
        out["expand_job"] = expand_job.request
        assert expand_job.request["operation"] == "inspect_parts"
        assert "BV1ParityB02" in expand_job.request["url"]
        frame = {"kind": "result", "title": "多P投稿", "parts": [
            {"page": 1, "title": "上集", "url": "https://www.bilibili.com/video/BV1ParityB02/?p=1",
             "duration_ms": 1000},
            {"page": 2, "title": "下集", "url": "https://www.bilibili.com/video/BV1ParityB02/?p=2",
             "duration_ms": 2000},
        ]}
        expand_job.completed.emit(frame)
        row = ctrl.parsedEntriesModel.get_entry("kColl")
        keys = [s["itemKey"] for s in row["subItems"]]
        out["rows_after_expand"] = keys
        assert keys == ["season:1", "season:2", "expanded:season:2:1",
                        "expanded:season:2:2", "season:3"], keys
        by_key = {s["itemKey"]: s for s in row["subItems"]}
        assert by_key["season:2"].get("expanded") is True and by_key["season:2"]["checked"] is False
        assert by_key["expanded:season:2:1"]["checked"] is False
        assert by_key["expanded:season:2:2"]["checked"] is False
        assert by_key["season:1"]["checked"] is True
        assert ctrl._private_sub_urls["kColl"]["expanded:season:2:2"] == \
            "https://www.bilibili.com/video/BV1ParityB02/?p=2"
        assert ctrl.expandSelectedParts("kColl") is True  # already expanded -> hint, no change
        ctrl.updateParams({"namingTemplate": "{collection} - {index} - {title}"})
        assert ctrl.enqueueEntry("kColl") is True
        task = next(iter(q.tasks.values()))
        out["expand_enqueue"] = {"url": task["url"], "name": task["name"],
                                 "output_stem": task.get("output_stem")}
        assert task["url"] == "https://www.bilibili.com/video/BV1ParityA01/?p=1"
        # expected_size: chosen tier size on an un-tuned single video; omitted with codec
        single = {"entryKey": "kSized", "line": 30, "source": "video", "sourceLabel": "视频",
                  "displayHost": "bilibili.com", "title": "体积样本", "subtitle": "", "status": "ready",
                  "statusText": "就绪", "statusLevel": "success", "issueCode": "", "mode": "single",
                  "cardKind": "poster", "coverState": "empty", "coverKey": "", "accentRole": "src-bilibili",
                  "durationMs": 60000, "isLive": False, "platform": "哔哩哔哩", "author": "UP",
                  "published": "", "qualities": [{"value": -1, "label": "自动最佳", "sizeBytes": -1},
                                                 {"value": 720, "label": "720P 准高清", "sizeBytes": 4242}],
                  "audioStreams": [], "audioAvailable": True, "lockedQualities": [], "partCount": 0,
                  "collectionCount": 0, "selectedCount": 0, "selectionSummary": "", "subItems": [],
                  "passwordState": "none", "passwordLabel": "", "canEnqueue": True, "canReopen": False,
                  "historyId": "", "updatedAtMs": 0, "active": False, "site": "bilibili"}
        ctrl._private_urls["kSized"] = "https://www.bilibili.com/video/BV1ParityH04/?p=1"
        ctrl._parsed_model.append_entries([single])
        ctrl.activateEntry("kSized")
        ctrl.updateParams({"qualityHeight": 720, "namingTemplate": ""})
        ctrl._sync_param_options_for_entry("kSized")
        assert ctrl.enqueueEntry("kSized") is True
        t1 = next(t for t in q.tasks.values() if "BV1ParityH04" in t["url"])
        out["expected_size"] = t1.get("expected_size")
        assert t1.get("expected_size") == 4242, t1
        ctrl._parsed_model.append_entries([dict(single, entryKey="kSized2", title="体积样本2")])
        ctrl._private_urls["kSized2"] = "https://www.bilibili.com/video/BV1ParityH04/?p=1&x=2"
        ctrl.activateEntry("kSized2")
        ctrl.updateParams({"qualityHeight": 720, "videoCodec": "h264"})
        ctrl._sync_param_options_for_entry("kSized2")
        assert ctrl.enqueueEntry("kSized2") is True
        out["kSized2_urls"] = [x["url"] for x in q.tasks.values()]
        t2 = next(t for t in q.tasks.values() if "BV1ParityH04" in t["url"] and t is not t1)
        assert "expected_size" not in t2, t2
        out["expected_size_with_codec"] = "absent"
        from link_downloader.next_ui import batch_parity as B
        cp = B.output_confirmation_plan(
            {"title": "体积样本", "author": "UP", "episodeTitle": "", "outputIndex": None,
             "availableTracks": {}, "selectedSizeBytes": 4242,
             "executionUrl": "https://www.bilibili.com/video/BV1ParityH04/?p=1"},
            {"outputMode": "video", "withCover": True, "namingTemplate": "{author} - {title}",
             "conflict": "rename"}, str(out_dir), 720)
        out["confirmation"] = {"names": cp["names"], "count": cp["count"], "total": cp["total"]}
        assert cp["names"] == ["UP - 体积样本.mp4", "UP - 体积样本.jpg"] and cp["total"] == 4242, cp
        return out
    finally:
        ctrl.shutdown()



CASES = {
    "batch_flow_wired": batch_flow_wired,
    "batch_features": batch_features,
    "expand_confirm": expand_confirm,
    "pure_logic": pure_logic,
    "picker_qml_60": picker_qml_60,
    "picker_mixed_and_empty": picker_mixed_and_empty,
    "perf_1000": lambda base: perf(base, grouped=False),
    "perf_grouped_1000": lambda base: perf(base, grouped=True),
}





# Case bodies refer to shared helpers through ``U``; alias this module.
TITLE_A = "我举办了一场串子大赛！"
TITLE_B = "上班打游戏被老板抓了！"
U = sys.modules[__name__]
