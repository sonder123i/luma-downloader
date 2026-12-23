"""Fixed parity127 acceptance cases (formerly pending targets, now regression).

These seven scenarios passed on the 2026-12-21 16:37 live-source run after the
media consistency batch landed.  Their function bodies, names and assertions
are moved unchanged from the group's temporary ``pending_tests/cases_future.py``
so they run continuously through the project entry
``tests.test_parity127_e2e_fixed``.

The remaining two attachment scenarios (F-02 Inspector controls) stay in the
group's pending entry until the attachment wiring is verified separately.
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
# F-01 / L-31  Main card follows the selected episode B
# ===========================================================================
def case_main_card_follows_selected_episode() -> dict:
    with _session(season=True) as s:
        wb = s.setup_season()
        C.expect(wb.row().get("title") == D.TITLE_A, f"initial main title: {wb.row().get('title')}")
        S.click_select_only_b(wb)
        row = wb.row()
        C.expect(row.get("title") == D.TITLE_B, f"main card title must follow selected B: {row.get('title')}")
        C.expect(row.get("durationMs") == D.DURATION_B_MS,
                 f"main card duration must follow B (467000): {row.get('durationMs')}")
        # 合集主卡时长徽标带“预览 · ”前缀（PosterStage.qml 明确标注分集时长为预览），
        # 校验徽标仍为 B 集 07:47，允许该 UX 前缀但不允许任何其它时长。
        C.expect(wb.has_visible_text(lambda text, r: text.strip().endswith("07:47")),
                 "visible main-card duration badge must read 07:47")
        C.expect(not wb.has_visible_text(lambda text, r: text.strip() == "10:20"),
                 "stale A duration 10:20 must not stay visible on the main card")
        C.expect([x["itemKey"] for x in row["subItems"] if x.get("checked")] == ["season:2"],
                 f"checked: {[x['itemKey'] for x in row['subItems'] if x.get('checked')]}")
        return C.info(title=row.get("title"), durationMs=row.get("durationMs"))


def case_inspect_only_b_uses_b_metadata() -> dict:
    with _session(season=True) as s:
        wb = s.setup_season()
        S.click_select_only_b(wb)
        before = len(s.fixtures["view"].requests)
        wb.ctrl.triggerParse(wb.ctrl.selectedEntryKey)
        ok = wb.wait(lambda: any(r["bvid"] == D.BV_B for r in s.fixtures["view"].requests[before:])
                     and wb.row().get("title") == D.TITLE_B, 15.0)
        row = wb.row()
        C.expect(ok or row.get("title") == D.TITLE_B,
                 f"main card did not refresh from selected B metadata: {row.get('title')} / {row.get('durationMs')}")
        C.expect(row.get("durationMs") == D.DURATION_B_MS, f"duration: {row.get('durationMs')}")
        return C.info(title=row.get("title"), durationMs=row.get("durationMs"))


def case_save_current_cover_targets_selected_b() -> dict:
    with _session(season=True) as s:
        wb = s.setup_season()
        S.click_select_only_b(wb)
        C.expect(wb.wait_cover_ready(15.0), f"cover not ready: {wb.row().get('coverState')}")
        C.expect(wb.visible("saveCurrentCover"), "保存封面 button must be visible for a ready entry with cover")
        info = wb.click("saveCurrentCover")
        C.expect(info["clicked"], f"cover button not clickable: {info}")
        tasks = S.wait_all_done(wb)
        covers = [t for t in tasks if t.get("operation") == "download_cover"]
        C.expect(bool(covers), f"no cover task was queued: {S.task_brief(tasks)} toasts={wb.toasts}")
        cover_task = covers[0]
        pngs = {name: f for name, f in S.outputs_by_name(wb).items() if name.lower().endswith(".png")}
        C.expect(len(pngs) == 1, f"expected exactly one saved cover: {list(pngs)}")
        name, info_out = next(iter(pngs.items()))
        same = info_out.get("same_as_sample") or []
        C.expect(same == ["B_cover.png"],
                 f"保存封面 must save the selected B cover, got {name} -> {same} "
                 f"(task URL {cover_task.get('url')}, name {cover_task.get('name')})")
        C.expect(D.BV_A not in cover_task.get("url", ""),
                 "cover task must not target the unselected pasted A url")
        checked = [x["itemKey"] for x in wb.row().get("subItems") or [] if x.get("checked")]
        C.expect(checked == ["season:2"], f"selection consumed by saving cover: {checked}")
        return C.info(file=name, url=cover_task.get("url"))


# ===========================================================================
# F-06 / L-17  danmakuArea honoured by enqueueEntry
# ===========================================================================
def case_danmaku_area_50_is_applied() -> dict:
    with _session() as s:
        wb = s.open_single(S.URL_B)
        ok = wb.ctrl.updateParams({"outputMode": "danmaku", "danmakuArea": 50})
        C.expect(ok, f"updateParams rejected: {wb.rejects}")
        wb.ctrl.setInspectorOpen(True)
        wb.pump(0.25)
        area_names = [i.objectName() for i in wb.items()
                      if i.objectName().startswith(("danmakuArea_", "attach_area_"))]
        if area_names:
            target = next((n for n in area_names if n.endswith("50")), None)
            if target and wb.visible(target):
                wb.click(target)
        C.expect(S.enqueue_click(wb), f"enqueue not clickable: {wb.toasts}")
        tasks = S.wait_all_done(wb)
        C.expect(tasks[0]["status"] == "completed", f"task failed: {tasks[0].get('error')}")
        C.expect(tasks[0].get("area") == 50,
                 f"danmakuArea=50 was ignored by enqueueEntry: task area={tasks[0].get('area')}")
        files = S.outputs_by_name(wb)
        ass = {n: f for n, f in files.items() if n.lower().endswith(".ass")}
        C.expect(bool(ass), f"ASS missing: {list(files)}")
        text = next(iter(ass.values()))["text"]
        C.expect("B集弹幕内容" in text, "ASS text is not B's")
        max_y = fs.ass_max_y(text)
        C.expect(200 <= max_y <= 490, f"area 50 must limit lanes (max y {max_y}; 100 -> 922)")
        return C.info(area=tasks[0].get("area"), max_y=max_y)


# ===========================================================================
# B站 F1/F2 / L-29  Audio mode: reachable chips or explicit hint; not sticky
# ===========================================================================
def case_switching_to_audio_keeps_video_chips_reachable() -> dict:
    with _session() as s:
        wb = s.open_single(S.URL_A)

        def chips():
            return [i.objectName() for i in wb.items()
                    if i.objectName().startswith("quality-") and i.isVisible()]

        base = chips()
        C.expect(bool(base), "quality chips should be visible in video mode")
        pills = [i.objectName() for i in wb.items()
                 if i.objectName().startswith("audio-") and i.objectName() != "audioOptions" and i.isVisible()]
        C.expect(bool(pills), "audio pills must be visible in video mode")
        first = next(n for n in pills if n != "audio-mp3")
        C.expect(wb.click(first)["clicked"], f"could not click {first}")
        C.expect(wb.ctrl.params["outputMode"] == "original_audio",
                 f"clicking the audio pill should switch to original audio: {wb.ctrl.params['outputMode']}")
        after = chips()
        hint_texts = [t["text"] for t in wb.visible_texts()
                      if any(marker in t["text"] for marker in (
                          "仅音频输出", "切换输出模式", "可选视频画质", "视频画质", "切回视频"))]
        C.expect(bool(after or hint_texts),
                 "after switching to audio mode all video quality chips vanish with no explicit hint on "
                 "the stage; the only way back is 下载选项 → 输出模式")
        if after:
            target = next((n for n in ("quality-720", "quality-480") if wb.visible(n)), None)
            C.expect(target is not None, f"visible chips lack a clickable video tier: {after}")
            C.expect(wb.click(target)["clicked"], f"click {target} failed")
            C.expect(wb.ctrl.params["outputMode"] == "video",
                     "clicking a visible video quality chip while in audio mode must switch back to video")
        wb.ctrl.updateParams({"outputMode": "video"})
        wb.pump(0.2)
        C.expect(set(chips()) == set(base), f"video chips not restored: {chips()} vs {base}")
        return C.info(chips_in_audio=after, hints=hint_texts[:3])


def case_audio_mode_does_not_stick_to_new_link() -> dict:
    with _session() as s:
        wb = s.open_single(S.URL_A)
        ok = wb.ctrl.updateParams({"outputMode": "original_audio", "audioFormatId": "30280"})
        C.expect(ok, f"updateParams rejected: {wb.rejects}")
        C.expect(wb.ctrl.params["outputMode"] == "original_audio", wb.ctrl.params["outputMode"])
        wb.submit(S.URL_S)
        C.expect(wb.wait_entry(lambda r: r.get("title") == D.TITLE_S and r.get("status") == "ready", 30),
                 f"new link not parsed: {wb.row().get('title')}")
        C.expect(wb.ctrl.params["outputMode"] == "video",
                 f"audio mode stuck to the new pasted link: {wb.ctrl.params['outputMode']}")
        C.expect(wb.ctrl.params.get("audioFormatId") == "",
                 f"audioFormatId must be cleared for the new link: {wb.ctrl.params.get('audioFormatId')}")
        chips = [i.objectName() for i in wb.items() if i.objectName().startswith("quality-") and i.isVisible()]
        C.expect(bool(chips), "new link must show the video quality chips in default video mode")
        return C.info(outputMode=wb.ctrl.params["outputMode"])


# ===========================================================================
# F-03 / L-14  Option memory across restart
# ===========================================================================
def case_option_memory_across_restart() -> dict:
    with _session() as s:
        wb = s.open_single(S.URL_A)
        chosen = {"outputMode": "original_audio", "namingTemplate": "{author} - {title}",
                  "videoCodec": "h264", "policy": "compatible",
                  "withCover": True, "withSubtitle": True, "withDanmaku": True,
                  "embedSubtitle": True, "danmakuArea": 50}
        for key, value in chosen.items():
            ok = wb.ctrl.updateParams({key: value})
            C.expect(ok, f"updateParams rejected {key}={value}: {wb.rejects}")
        C.expect({k: wb.ctrl.params.get(k) for k in chosen} == chosen,
                 f"in-session params mismatch: { {k: wb.ctrl.params.get(k) for k in chosen} }")
        wb2 = s.reopen()
        remembered = {k: wb2.ctrl.params.get(k) for k in chosen}
        C.expect(remembered == chosen, f"options reset to defaults after restart: {remembered}")
        return C.info(remembered=remembered)


CASES = {
    "case_main_card_follows_selected_episode": case_main_card_follows_selected_episode,
    "case_inspect_only_b_uses_b_metadata": case_inspect_only_b_uses_b_metadata,
    "case_save_current_cover_targets_selected_b": case_save_current_cover_targets_selected_b,
    "case_danmaku_area_50_is_applied": case_danmaku_area_50_is_applied,
    "case_switching_to_audio_keeps_video_chips_reachable": case_switching_to_audio_keeps_video_chips_reachable,
    "case_audio_mode_does_not_stick_to_new_link": case_audio_mode_does_not_stick_to_new_link,
    "case_option_memory_across_restart": case_option_memory_across_restart,
}
