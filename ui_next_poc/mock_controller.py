"""MockStageController strictly implementing AppStageController per bridge_contract Section 2."""

from __future__ import annotations

import copy
import hashlib
import re
import time
from typing import Any

from PySide6.QtCore import QObject, Property, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication

from .fixture_loader import list_builtin_fixtures, load_fixture_by_id
from .models import (
    DownloadQueueModel,
    HistoryArchiveModel,
    PanBrowserModel,
    ParsedEntriesModel,
    PostProcessStagesModel,
    format_size_bytes,
)
from .theme_tokens import enforce_ambient_palette

_VALID_ROUTES = {"entry", "pan", "queue", "history"}
_VALID_THEMES = {"night", "day", "contrast"}
_VALID_RENDER_TIERS = {"full", "balanced", "safe"}
_VALID_OUTPUT_MODES = {"video", "audio", "original_audio", "cover", "subtitle", "danmaku", "clip"}
_VALID_HEIGHT_LIMITS = {0, 2160, 1440, 1080, 720, 480, 360}
_VALID_CODECS = {"", "h264", "hevc", "av1", "vp9"}
_VALID_POLICIES = {"", "quality", "compact", "compatible"}
_VALID_TEMPLATES = {"", "{title}", "{author} - {title}", "{collection} - {index} - {title}"}
_VALID_CONFLICTS = {"rename", "skip"}

_ROUTE_SHORTCUTS = {
    "1": "entry",
    "2": "entry",  # Legacy video form folded cleanly into entry stage
    "3": "pan",
    "4": "queue",
    "5": "history",  # Compatibility alias recorded in DESIGN_SYSTEM Section 9
}

_PASS_LINE_RE = re.compile(r"(?:提取码|密码|code)\s*[:：]?\s*([A-Za-z0-9]{4,8})", re.IGNORECASE)


def _default_params() -> dict[str, Any]:
    return {
        "outputMode": "video",
        "qualityHeight": -1,
        "heightLimit": 0,
        "videoCodec": "",
        "policy": "",
        "skipExisting": False,
        "withCover": False,
        "withSubtitle": False,
        "withDanmaku": False,
        "subtitleTrack": "",
        "embedSubtitle": False,
        "danmakuArea": 0,
        "clipStart": "",
        "clipEnd": "",
        "namingTemplate": "",
        "conflict": "rename",
        "numberFiles": True,
        "saveDirectory": "C:/mock/Downloads",
        "localConcurrency": 2,
        "engineMaxConcurrent": 5,
        "engineSpeedLimitKB": 0,
        "engineMaxAutoRetries": 3,
        "webConnections": 4,
        "webSpeedLimitKiB": 0,
        "proxyMode": "system-readonly",
    }


def _default_param_options() -> dict[str, Any]:
    return {
        "outputModes": [
            {"key": "video", "label": "视频成品", "enabled": True, "reason": ""},
            {"key": "audio", "label": "仅音频", "enabled": True, "reason": ""},
            {"key": "original_audio", "label": "原音轨", "enabled": True, "reason": ""},
            {"key": "cover", "label": "封面图", "enabled": True, "reason": ""},
            {"key": "subtitle", "label": "字幕轨", "enabled": True, "reason": ""},
            {"key": "danmaku", "label": "弹幕 ASS", "enabled": True, "reason": ""},
            {"key": "clip", "label": "时间片段", "enabled": True, "reason": ""},
        ],
        "qualities": [
            {"value": -1, "label": "自动最佳", "sizeBytes": -1, "estimated": False},
            {"value": 1080, "label": "1080p", "sizeBytes": 183500800, "estimated": True},
            {"value": 720, "label": "720p", "sizeBytes": 104857600, "estimated": True},
        ],
        "codecs": [
            {"value": "", "label": "默认兼容"},
            {"value": "h264", "label": "H.264"},
            {"value": "hevc", "label": "H.265"},
            {"value": "av1", "label": "AV1"},
            {"value": "vp9", "label": "VP9"},
        ],
        "policies": [
            {"value": "", "label": "默认策略"},
            {"value": "quality", "label": "画质优先"},
            {"value": "compact", "label": "体积优先"},
            {"value": "compatible", "label": "兼容优先"},
        ],
        "subtitleTracks": [
            {"value": "", "label": "默认字幕"},
            {"value": "zh-Hans", "label": "简体中文"},
            {"value": "en", "label": "English"},
        ],
        "clipUsable": True,
        "isLive": False,
        "engineSettingsEditable": True,
    }


class MockStageController(QObject):
    """Unified MockStageController obeying bridge_contract without touching link_downloader."""

    themeTierChanged = Signal()
    renderTierChanged = Signal()
    renderTierLockedChanged = Signal()
    graphicsApiNameChanged = Signal()
    ambientPaletteChanged = Signal()
    activeRouteChanged = Signal()
    settingsOpenChanged = Signal()
    inspectorOpenChanged = Signal()
    islandExpandedChanged = Signal()
    selectedEntryKeyChanged = Signal()
    selectedTaskKeyChanged = Signal()
    selectedHistoryIdChanged = Signal()
    selectedHistoryTaskIdChanged = Signal()
    totalSpeedBytesPerSecChanged = Signal()
    activeTaskCountChanged = Signal()
    queuedTaskCountChanged = Signal()
    failedTaskCountChanged = Signal()
    islandSummaryChanged = Signal()
    engineOnlineChanged = Signal()
    engineStateChanged = Signal()
    historyErrorChanged = Signal()
    busyOperationChanged = Signal()
    paramsChanged = Signal()
    paramOptionsChanged = Signal()
    paramsErrorChanged = Signal()
    focusRegionChanged = Signal()
    clipboardOfferVisibleChanged = Signal()
    clipboardOfferCountChanged = Signal()
    clipboardOfferPreviewChanged = Signal()
    canEnqueueSelectedChanged = Signal()
    activeFixtureIdChanged = Signal()
    availableFixturesChanged = Signal()
    commandDockExpandedChanged = Signal()
    panSearchActiveChanged = Signal()
    modalOpenChanged = Signal()

    # Contract 2.5 Signals
    toast = Signal(str, str)
    entryEnqueued = Signal(str, str)
    paramRejected = Signal(str, str)
    secretRejected = Signal(str, str)
    focusTaskRequested = Signal(str)

    def __init__(self, initial_fixture: str = "bili-parts", forced_render_tier: str = "", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._parsed_model = ParsedEntriesModel(self)
        self._pan_model = PanBrowserModel(self)
        self._queue_model = DownloadQueueModel(self)
        self._history_model = HistoryArchiveModel(self)
        self._stages_model = PostProcessStagesModel(self)

        self._theme_tier: str = "night"
        self._render_tier: str = forced_render_tier if forced_render_tier in _VALID_RENDER_TIERS else "full"
        self._render_tier_locked: bool = bool(forced_render_tier in _VALID_RENDER_TIERS)
        self._graphics_api_name: str = "Direct3D11"
        self._ambient_palette: dict[str, Any] = enforce_ambient_palette(None)
        self._active_route: str = "entry"
        self._settings_open: bool = False
        self._inspector_open: bool = False
        self._island_expanded: bool = False
        self._command_dock_expanded: bool = False
        self._modal_open: bool = False
        self._selected_entry_key: str = ""
        self._selected_task_key: str = ""
        self._selected_history_id: str = ""
        self._selected_history_task_id: str = ""
        self._engine_online: bool = True
        self._engine_state: str = "online"
        self._history_error: str = ""
        self._busy_operation: str = ""
        self._params: dict[str, Any] = _default_params()
        self._param_options: dict[str, Any] = _default_param_options()
        self._params_error: str = ""
        self._focus_region: str = "dock"
        self._clipboard_offer_visible: bool = False
        self._clipboard_offer_count: int = 0
        self._clipboard_offer_preview: str = ""
        self._clipboard_mock_payload: str = ""
        self._last_copied_text: str = ""
        self._active_fixture_id: str = ""
        self._available_fixtures: list[dict[str, str]] = list_builtin_fixtures()
        self._seq_counter: int = 1
        self._timeline_timers: list[QTimer] = []
        self._secret_entry_targets: dict[str, str] = {}

        # Keep summary/stages synced whenever queue model updates
        self._queue_model.totalCountChanged.connect(self._sync_queue_derived)
        self._queue_model.activeCountChanged.connect(self._sync_queue_derived)
        self._queue_model.queuedCountChanged.connect(self._sync_queue_derived)
        self._queue_model.failedCountChanged.connect(self._sync_queue_derived)
        self._queue_model.totalSpeedBytesPerSecChanged.connect(self._sync_queue_derived)
        self._queue_model.dataChanged.connect(lambda *_: self._sync_queue_derived())

        if initial_fixture:
            self.loadFixture(initial_fixture)

    # ---- Models (CONSTANT) ----
    @Property(QObject, constant=True)
    def parsedEntriesModel(self) -> ParsedEntriesModel:
        return self._parsed_model

    @Property(QObject, constant=True)
    def panBrowserModel(self) -> PanBrowserModel:
        return self._pan_model

    @Property(QObject, constant=True)
    def downloadQueueModel(self) -> DownloadQueueModel:
        return self._queue_model

    @Property(QObject, constant=True)
    def historyArchiveModel(self) -> HistoryArchiveModel:
        return self._history_model

    @Property(QObject, constant=True)
    def focusedTaskStagesModel(self) -> PostProcessStagesModel:
        return self._stages_model

    # ---- State Q_PROPERTYs ----
    @Property(str, notify=themeTierChanged)
    def themeTier(self) -> str:
        return self._theme_tier

    @themeTier.setter
    def themeTier(self, val: str) -> None:
        self.setThemeTier(val)

    @Property(str, notify=renderTierChanged)
    def renderTier(self) -> str:
        return self._render_tier

    @renderTier.setter
    def renderTier(self, val: str) -> None:
        self.setRenderTier(val)

    @Property(str, notify=graphicsApiNameChanged)
    def graphicsApiName(self) -> str:
        return self._graphics_api_name

    @Property("QVariantMap", notify=ambientPaletteChanged)
    def ambientPalette(self) -> dict[str, Any]:
        return copy.deepcopy(self._ambient_palette)

    @Property(str, notify=activeRouteChanged)
    def activeRoute(self) -> str:
        return self._active_route

    @activeRoute.setter
    def activeRoute(self, val: str) -> None:
        self.navigate(val)

    @Property(bool, notify=settingsOpenChanged)
    def settingsOpen(self) -> bool:
        return self._settings_open

    @settingsOpen.setter
    def settingsOpen(self, val: bool) -> None:
        b = bool(val)
        if self._settings_open != b:
            self._settings_open = b
            self.settingsOpenChanged.emit()

    @Property(bool, notify=inspectorOpenChanged)
    def inspectorOpen(self) -> bool:
        return self._inspector_open

    @inspectorOpen.setter
    def inspectorOpen(self, val: bool) -> None:
        self.setInspectorOpen(val)

    @Property(bool, notify=islandExpandedChanged)
    def islandExpanded(self) -> bool:
        return self._island_expanded

    @islandExpanded.setter
    def islandExpanded(self, val: bool) -> None:
        self.setIslandExpanded(val)

    @Property(bool, notify=commandDockExpandedChanged)
    def commandDockExpanded(self) -> bool:
        return self._command_dock_expanded

    @commandDockExpanded.setter
    def commandDockExpanded(self, val: bool) -> None:
        b = bool(val)
        if self._command_dock_expanded != b:
            self._command_dock_expanded = b
            self.commandDockExpandedChanged.emit()

    @Property(str, notify=selectedEntryKeyChanged)
    def selectedEntryKey(self) -> str:
        return self._selected_entry_key

    @selectedEntryKey.setter
    def selectedEntryKey(self, val: str) -> None:
        self.activateEntry(val)

    @Property(str, notify=selectedTaskKeyChanged)
    def selectedTaskKey(self) -> str:
        return self._selected_task_key

    @selectedTaskKey.setter
    def selectedTaskKey(self, val: str) -> None:
        self.setSelectedTask(val)

    @Property(str, notify=selectedHistoryIdChanged)
    def selectedHistoryId(self) -> str:
        return self._selected_history_id

    @selectedHistoryId.setter
    def selectedHistoryId(self, val: str) -> None:
        if self._selected_history_id != val:
            self._selected_history_id = val
            self._history_model.set_selected_id(val)
            self.selectedHistoryIdChanged.emit()

    @Property(str, notify=selectedHistoryTaskIdChanged)
    def selectedHistoryTaskId(self) -> str:
        return self._selected_history_task_id

    @selectedHistoryTaskId.setter
    def selectedHistoryTaskId(self, val: str) -> None:
        if self._selected_history_task_id != val:
            self._selected_history_task_id = val
            self.selectedHistoryTaskIdChanged.emit()

    @Property(float, notify=totalSpeedBytesPerSecChanged)
    def totalSpeedBytesPerSec(self) -> float:
        return self._queue_model.totalSpeedBytesPerSec

    @Property(int, notify=activeTaskCountChanged)
    def activeTaskCount(self) -> int:
        return self._queue_model.activeCount

    @Property(int, notify=queuedTaskCountChanged)
    def queuedTaskCount(self) -> int:
        return self._queue_model.queuedCount

    @Property(int, notify=failedTaskCountChanged)
    def failedTaskCount(self) -> int:
        return self._queue_model.failedCount

    @Property("QVariantMap", notify=islandSummaryChanged)
    def islandSummary(self) -> dict[str, Any]:
        task = self._get_focused_or_running_task()
        stage_key = ""
        stage_label = ""
        if task:
            for s in task.get("stages", []):
                if s.get("state") == "active":
                    stage_key = str(s.get("stageKey", ""))
                    stage_label = str(s.get("label", ""))
                    break
        return {
            "activeCount": self.activeTaskCount,
            "queuedCount": self.queuedTaskCount,
            "failedCount": self.failedTaskCount,
            "totalSpeed": self.totalSpeedBytesPerSec,
            "focusedTaskKey": str(task.get("taskKey", "")) if task else "",
            "focusedTitle": str(task.get("name", "")) if task else "",
            "focusedStageKey": stage_key,
            "focusedStageLabel": stage_label,
            "focusedProgress": float(task.get("progress", -1.0)) if task else -1.0,
            "focusedStatusText": str(task.get("statusText", "")) if task else "",
        }

    @Property(bool, notify=engineOnlineChanged)
    def engineOnline(self) -> bool:
        return self._engine_online

    @Property(str, notify=engineStateChanged)
    def engineState(self) -> str:
        return self._engine_state

    @Property(str, notify=historyErrorChanged)
    def historyError(self) -> str:
        return self._history_error

    @Property(str, notify=busyOperationChanged)
    def busyOperation(self) -> str:
        return self._busy_operation

    @Property("QVariantMap", notify=paramsChanged)
    def params(self) -> dict[str, Any]:
        return copy.deepcopy(self._params)

    @Property("QVariantMap", notify=paramOptionsChanged)
    def paramOptions(self) -> dict[str, Any]:
        return copy.deepcopy(self._param_options)

    @Property(str, notify=paramsErrorChanged)
    def paramsError(self) -> str:
        return self._params_error

    @Property(str, notify=focusRegionChanged)
    def focusRegion(self) -> str:
        return self._focus_region

    @focusRegion.setter
    def focusRegion(self, val: str) -> None:
        self.setFocusRegion(val)

    @Property(bool, notify=clipboardOfferVisibleChanged)
    def clipboardOfferVisible(self) -> bool:
        return self._clipboard_offer_visible

    @Property(int, notify=clipboardOfferCountChanged)
    def clipboardOfferCount(self) -> int:
        return self._clipboard_offer_count

    @Property(str, notify=clipboardOfferPreviewChanged)
    def clipboardOfferPreview(self) -> str:
        return self._clipboard_offer_preview

    @Property(bool, notify=canEnqueueSelectedChanged)
    def canEnqueueSelected(self) -> bool:
        entry = self._parsed_model.get_entry(self._selected_entry_key)
        if not entry or entry.get("status") != "ready" or not entry.get("canEnqueue", False):
            return False
        subs = entry.get("subItems") or []
        if subs:
            return any(s.get("checked") and s.get("selectable", True) for s in subs)
        return True

    @Property(str, notify=activeFixtureIdChanged)
    def activeFixtureId(self) -> str:
        return self._active_fixture_id

    @Property("QVariantList", notify=availableFixturesChanged)
    def availableFixtures(self) -> list[dict[str, str]]:
        return copy.deepcopy(self._available_fixtures)

    @Property(bool, notify=modalOpenChanged)
    def modalOpen(self) -> bool:
        return self._modal_open

    @modalOpen.setter
    def modalOpen(self, val: bool) -> None:
        b = bool(val)
        if self._modal_open != b:
            self._modal_open = b
            self.modalOpenChanged.emit()

    # ---- Helper methods for runtime backend alignment ----
    def notify_detected_graphics_api(self, api_name: str) -> None:
        self._graphics_api_name = api_name
        self.graphicsApiNameChanged.emit()
        if "software" in api_name.lower() and self._render_tier != "safe":
            self._render_tier = "safe"
            self.renderTierChanged.emit()

    def set_mock_clipboard_text(self, text: str, preview: str = "", count: int = 1) -> None:
        self._clipboard_mock_payload = text
        self._clipboard_offer_preview = preview or "1 条合成链接 · bilibili.com"
        self._clipboard_offer_count = max(1, count)
        self._clipboard_offer_visible = bool(text)
        self.clipboardOfferPreviewChanged.emit()
        self.clipboardOfferCountChanged.emit()
        self.clipboardOfferVisibleChanged.emit()

    def last_copied_text(self) -> str:
        return self._last_copied_text

    # ---- Fixture & Timeline ----
    @Slot(str, result=bool)
    def loadFixture(self, fixture_id: str) -> bool:
        for t in self._timeline_timers:
            t.stop()
            t.deleteLater()
        self._timeline_timers.clear()

        data = load_fixture_by_id(fixture_id)
        self._active_fixture_id = str(data["fixtureId"])
        self.activeFixtureIdChanged.emit()

        if not self._render_tier_locked:
            tier = str(data.get("renderTier", "full"))
            if "software" in self._graphics_api_name.lower():
                tier = "safe"
            self._render_tier = tier
            self.renderTierChanged.emit()

        self._theme_tier = str(data.get("themeTier", "night"))
        self.themeTierChanged.emit()

        self._ambient_palette = enforce_ambient_palette(data.get("ambientPalette"))
        self.ambientPaletteChanged.emit()

        entries = data.get("entries", [])
        self._parsed_model.load_entries(entries)
        self._selected_entry_key = self._parsed_model.get_entry(
            next((e["entryKey"] for e in entries if e.get("active")), entries[0]["entryKey"] if entries else "")
        )["entryKey"] if entries else ""
        self.selectedEntryKeyChanged.emit()
        self._update_param_options_for_entry(self._parsed_model.get_entry(self._selected_entry_key))

        self._pan_model.load_pan(data.get("pan"))

        tasks = data.get("tasks", [])
        self._queue_model.load_tasks(tasks)
        focused = next((t["taskKey"] for t in tasks if t.get("focused")), tasks[0]["taskKey"] if tasks else "")
        self._selected_task_key = focused
        self.selectedTaskKeyChanged.emit()

        history = data.get("history", [])
        self._history_model.load_history(history)
        self._selected_history_id = history[0]["historyId"] if history else ""
        self.selectedHistoryIdChanged.emit()

        # Route suggestion if fixture focuses a specific view cleanly without jarring user override
        self._sync_queue_derived()
        self.canEnqueueSelectedChanged.emit()

        # Optional deterministic timeline steps
        for step in data.get("timeline", []):
            at_ms = max(50, int(step.get("atMs", 800)))
            target = str(step.get("target", ""))
            patch = dict(step.get("patch", {}))
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda t=target, p=patch: self._apply_timeline_step(t, p))
            timer.start(at_ms)
            self._timeline_timers.append(timer)
        return True

    def _apply_timeline_step(self, target: str, patch: dict[str, Any]) -> None:
        if target.startswith("task:"):
            task_key = target[len("task:") :]
            self._queue_model.update_task(task_key, patch)
            self._sync_queue_derived()

    def _get_focused_or_running_task(self) -> dict[str, Any] | None:
        if self._selected_task_key:
            found = self._queue_model.get_task(self._selected_task_key)
            if found:
                return found
        for t in self._queue_model.all_tasks():
            if t.get("status") == "running":
                return t
        all_t = self._queue_model.all_tasks()
        return all_t[0] if all_t else None

    def _sync_queue_derived(self) -> None:
        self.totalSpeedBytesPerSecChanged.emit()
        self.activeTaskCountChanged.emit()
        self.queuedTaskCountChanged.emit()
        self.failedTaskCountChanged.emit()
        self.islandSummaryChanged.emit()
        self._stages_model.bind_task(self._get_focused_or_running_task())
        self.canEnqueueSelectedChanged.emit()

    def _update_param_options_for_entry(self, entry: dict[str, Any] | None) -> None:
        opts = _default_param_options()
        if entry:
            quals = entry.get("qualities") or []
            if quals:
                opts["qualities"] = copy.deepcopy(quals)
            is_live = bool(entry.get("isLive", False))
            opts["isLive"] = is_live
            opts["clipUsable"] = not is_live
            for mode in opts["outputModes"]:
                if is_live and mode["key"] in {"clip", "subtitle", "danmaku"}:
                    mode["enabled"] = False
                    mode["reason"] = "直播录制不支持该输出模式"
        opts["engineSettingsEditable"] = self._engine_online
        self._param_options = opts
        self.paramOptionsChanged.emit()

    def _update_ambient_for_entry(self, entry: dict[str, Any] | None) -> None:
        if not entry:
            self._ambient_palette = enforce_ambient_palette(None)
            self.ambientPaletteChanged.emit()
            return
        accent_role = str(entry.get("accentRole", "src-video"))
        preset = {
            "src-bilibili": {"dominant": "#3b2140", "secondary": "#161a2e", "accent": "#ff8fb3", "onAccent": "#1b0a12"},
            "src-youtube": {"dominant": "#3a1414", "secondary": "#17131c", "accent": "#ff6b6b", "onAccent": "#1c0606"},
            "src-quark": {"dominant": "#2b1d4a", "secondary": "#151326", "accent": "#b79cff", "onAccent": "#120a22"},
            "src-baidu": {"dominant": "#14284a", "secondary": "#121826", "accent": "#7fb2ff", "onAccent": "#04101f"},
            "src-pan123": {"dominant": "#12324a", "secondary": "#111a26", "accent": "#6fd0e8", "onAccent": "#04141c"},
            "src-mega": {"dominant": "#3d1a24", "secondary": "#17141c", "accent": "#ff8a8a", "onAccent": "#1d070a"},
            "src-torrent": {"dominant": "#33240d", "secondary": "#181512", "accent": "#f59e0b", "onAccent": "#1e1202"},
        }.get(accent_role, {"dominant": "#16293d", "secondary": "#10172a", "accent": "#38bdf8", "onAccent": "#04131d"})
        cover_state = entry.get("coverState", "empty")
        cover_key = str(entry.get("coverKey", "")) if cover_state == "ready" else ""
        preset["source"] = "cover" if cover_key else "source"
        preset["coverKey"] = cover_key
        preset["surfaceTint"] = "#161B2E"
        preset["scrim"] = "#070910"
        self._ambient_palette = enforce_ambient_palette(preset)
        self.ambientPaletteChanged.emit()

    # ---- A. Input, Parse & Enqueue ----
    def _parse_lines_synthetic(self, text: str, start_line: int = 1) -> list[dict[str, Any]]:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        out: list[dict[str, Any]] = []
        idx = start_line
        for ln in lines:
            low = ln.lower()
            self._seq_counter += 1
            ek = f"e:syn-{self._seq_counter:04d}"
            pw_match = _PASS_LINE_RE.search(ln)
            has_secret = bool(pw_match)
            # Never store pw_match.group(1) inside entry or logs! Keep only opaque hash marker in private map
            if has_secret:
                self._secret_entry_targets[ek] = hashlib.sha256(pw_match.group(1).encode("utf-8")).hexdigest()[:8]

            if "bili" in low or "bv" in low:
                out.append(
                    {
                        "entryKey": ek,
                        "line": idx,
                        "source": "video",
                        "displayHost": "bilibili.com",
                        "title": "【合成解析】多端光学工作台解析样例",
                        "subtitle": "合成频道 · 已自动识别口令胶囊" if has_secret else "合成频道 · 高清直链",
                        "status": "ready",
                        "statusText": "解析成功，可确认后加入队列。",
                        "statusLevel": "success",
                        "issueCode": "",
                        "mode": "parts",
                        "cardKind": "episodeList",
                        "coverState": "ready",
                        "coverKey": "cover:bili-parts",
                        "accentRole": "src-bilibili",
                        "durationMs": 185000,
                        "isLive": False,
                        "platform": "bilibili",
                        "author": "合成频道",
                        "published": "2026-12-19",
                        "qualities": _default_param_options()["qualities"],
                        "partCount": 2,
                        "collectionCount": 0,
                        "subItems": [
                            {"itemKey": f"{ek}:p1", "number": 1, "label": "P1", "title": "片段 01 · 核心视效", "durationMs": 92000, "sizeBytes": -1, "state": "todo", "checked": True, "selectable": True, "reason": "", "mediaKind": "video"},
                            {"itemKey": f"{ek}:p2", "number": 2, "label": "P2", "title": "片段 02 · 降级验证", "durationMs": 93000, "sizeBytes": -1, "state": "todo", "checked": False, "selectable": True, "reason": "", "mediaKind": "video"},
                        ],
                        "passwordState": "provided" if has_secret else "none",
                        "passwordLabel": "提取码" if has_secret else "",
                        "canEnqueue": True,
                        "canReopen": False,
                        "historyId": f"h:{ek}",
                        "updatedAtMs": int(time.time() * 1000),
                    }
                )
            elif "quark" in low or "夸克" in low:
                pw_state = "provided" if has_secret else "required"
                out.append(
                    {
                        "entryKey": ek,
                        "line": idx,
                        "source": "quark",
                        "displayHost": "pan.quark.cn",
                        "title": "【合成解析】夸克分享合集",
                        "subtitle": "夸克网盘 · 光学分栏浏览",
                        "status": "ready" if pw_state == "provided" else "waiting",
                        "statusText": "已自动剥离提取码并校验。" if pw_state == "provided" else "需填写提取码后展开网盘目录。",
                        "statusLevel": "success" if pw_state == "provided" else "warning",
                        "issueCode": "",
                        "mode": "share",
                        "cardKind": "panShare",
                        "coverState": "empty",
                        "coverKey": "",
                        "accentRole": "src-quark",
                        "durationMs": -1,
                        "isLive": False,
                        "platform": "quark",
                        "author": "",
                        "published": "",
                        "qualities": [],
                        "partCount": 0,
                        "collectionCount": 0,
                        "subItems": [],
                        "passwordState": pw_state,
                        "passwordLabel": "提取码",
                        "canEnqueue": False,
                        "canReopen": True,
                        "historyId": f"h:{ek}",
                        "updatedAtMs": int(time.time() * 1000),
                    }
                )
            elif "mega" in low:
                out.append(
                    {
                        "entryKey": ek,
                        "line": idx,
                        "source": "mega",
                        "displayHost": "mega.nz",
                        "title": "【合成解析】MEGA 免登录分享",
                        "subtitle": "Mega · 匿名可下",
                        "status": "ready",
                        "statusText": "解析成功，可在网盘页选择文件。",
                        "statusLevel": "success",
                        "issueCode": "",
                        "mode": "share",
                        "cardKind": "panShare",
                        "coverState": "empty",
                        "coverKey": "",
                        "accentRole": "src-mega",
                        "durationMs": -1,
                        "isLive": False,
                        "platform": "mega",
                        "author": "",
                        "published": "",
                        "qualities": [],
                        "partCount": 0,
                        "collectionCount": 0,
                        "subItems": [],
                        "passwordState": "none",
                        "passwordLabel": "解密密钥",
                        "canEnqueue": False,
                        "canReopen": True,
                        "historyId": f"h:{ek}",
                        "updatedAtMs": int(time.time() * 1000),
                    }
                )
            elif "youtube" in low or "playlist" in low:
                out.append(
                    {
                        "entryKey": ek,
                        "line": idx,
                        "source": "video",
                        "displayHost": "youtube.com",
                        "title": "【合成解析】YouTube 播放列表样片",
                        "subtitle": "Demo Channel · 2 个视频",
                        "status": "ready",
                        "statusText": "解析成功，共 2 条视频。",
                        "statusLevel": "success",
                        "issueCode": "",
                        "mode": "playlist",
                        "cardKind": "collectionList",
                        "coverState": "ready",
                        "coverKey": "cover:yt-playlist",
                        "accentRole": "src-youtube",
                        "durationMs": -1,
                        "isLive": False,
                        "platform": "youtube",
                        "author": "Demo Channel",
                        "published": "2026-12-19",
                        "qualities": _default_param_options()["qualities"],
                        "partCount": 0,
                        "collectionCount": 2,
                        "subItems": [
                            {"itemKey": f"{ek}:1", "number": 1, "label": "1", "title": "样片 1：氛围光场", "durationMs": 240000, "sizeBytes": 41943040, "state": "todo", "checked": True, "selectable": True, "reason": "", "mediaKind": "video"},
                            {"itemKey": f"{ek}:2", "number": 2, "label": "2", "title": "样片 2：队列岛飞行", "durationMs": 195000, "sizeBytes": 35651584, "state": "todo", "checked": False, "selectable": True, "reason": "", "mediaKind": "video"},
                        ],
                        "passwordState": "none",
                        "passwordLabel": "",
                        "canEnqueue": True,
                        "canReopen": False,
                        "historyId": f"h:{ek}",
                        "updatedAtMs": int(time.time() * 1000),
                    }
                )
            elif "magnet" in low or "torrent" in low or "bt" in low:
                out.append(
                    {
                        "entryKey": ek,
                        "line": idx,
                        "source": "torrent",
                        "displayHost": "BT 磁力链接（隐藏参数）",
                        "title": "【合成解析】BT 合成归档镜像",
                        "subtitle": "BT 种子 · 支持离线分块校验",
                        "status": "ready",
                        "statusText": "已识别磁力任务，未暴露原始磁力参数。",
                        "statusLevel": "success",
                        "issueCode": "",
                        "mode": "torrent",
                        "cardKind": "torrent",
                        "coverState": "empty",
                        "coverKey": "",
                        "accentRole": "src-torrent",
                        "durationMs": -1,
                        "isLive": False,
                        "platform": "torrent",
                        "author": "",
                        "published": "",
                        "qualities": [],
                        "partCount": 0,
                        "collectionCount": 0,
                        "subItems": [],
                        "passwordState": "none",
                        "passwordLabel": "",
                        "canEnqueue": True,
                        "canReopen": True,
                        "historyId": f"h:{ek}",
                        "updatedAtMs": int(time.time() * 1000),
                    }
                )
            else:
                out.append(
                    {
                        "entryKey": ek,
                        "line": idx,
                        "source": "invalid",
                        "displayHost": "未识别文本",
                        "title": "",
                        "subtitle": f"第 {idx} 行输入隔离",
                        "status": "issue",
                        "statusText": "未检测到有效下载链接或受支持协议，已隔离且不阻塞同批其余条目。",
                        "statusLevel": "error",
                        "issueCode": "no_url",
                        "mode": "issue",
                        "cardKind": "issue",
                        "coverState": "empty",
                        "coverKey": "",
                        "accentRole": "src-video",
                        "durationMs": -1,
                        "isLive": False,
                        "platform": "",
                        "author": "",
                        "published": "",
                        "qualities": [],
                        "partCount": 0,
                        "collectionCount": 0,
                        "subItems": [],
                        "passwordState": "none",
                        "passwordLabel": "",
                        "canEnqueue": False,
                        "canReopen": False,
                        "historyId": "",
                        "updatedAtMs": int(time.time() * 1000),
                    }
                )
            idx += 1
        return out

    @Slot(str)
    def submitMixedText(self, text: str) -> None:
        parsed = self._parse_lines_synthetic(text, start_line=1)
        if not parsed:
            self.toast.emit("请输入或粘贴至少一条链接/分享文案。", "warning")
            return
        first_valid = next((e["entryKey"] for e in parsed if e["status"] != "issue"), parsed[0]["entryKey"])
        self._parsed_model.load_entries(parsed, selected_key=first_valid)
        self.activateEntry(first_valid)
        self._command_dock_expanded = False
        self.commandDockExpandedChanged.emit()
        self.navigate("entry")
        ready_c = sum(1 for e in parsed if e["status"] == "ready")
        issue_c = sum(1 for e in parsed if e["status"] == "issue")
        self.toast.emit(f"已裂变为 {len(parsed)} 张条卡：就绪 {ready_c}，隔离异常 {issue_c}。", "success" if ready_c else "warning")

    @Slot(str)
    def appendMixedText(self, text: str) -> None:
        start = self._parsed_model.count + 1
        parsed = self._parse_lines_synthetic(text, start_line=start)
        if parsed:
            self._parsed_model.append_entries(parsed)
            first_valid = next((e["entryKey"] for e in parsed if e["status"] != "issue"), parsed[0]["entryKey"])
            self.activateEntry(first_valid)

    @Slot()
    def clearEntries(self) -> None:
        self._parsed_model.clear()
        self._selected_entry_key = ""
        self.selectedEntryKeyChanged.emit()
        self._update_ambient_for_entry(None)
        self.canEnqueueSelectedChanged.emit()

    @Slot()
    def triggerParseAll(self) -> None:
        for e in self._parsed_model.all_entries():
            if e.get("status") in {"pending", "failed", "cancelled"}:
                self.triggerParse(str(e["entryKey"]))
        self.canEnqueueSelectedChanged.emit()

    @Slot(str)
    def triggerParse(self, entryKey: str) -> None:
        e = self._parsed_model.get_entry(entryKey)
        if not e or e.get("status") == "issue":
            return
        self._parsed_model.update_entry(
            entryKey,
            {"status": "ready", "statusText": "解析就绪", "statusLevel": "success"},
            ["status", "statusText", "statusLevel"],
        )
        self.canEnqueueSelectedChanged.emit()

    @Slot(str)
    def retryEntry(self, entryKey: str) -> None:
        self.triggerParse(entryKey)

    @Slot()
    def cancelParsing(self) -> None:
        for e in self._parsed_model.all_entries():
            if e.get("status") in {"pending", "parsing", "waiting"}:
                self._parsed_model.update_entry(
                    str(e["entryKey"]),
                    {"status": "cancelled", "statusText": "已取消解析", "statusLevel": "warning"},
                    ["status", "statusText", "statusLevel"],
                )

    @Slot(str)
    def activateEntry(self, entryKey: str) -> None:
        e = self._parsed_model.get_entry(entryKey)
        self._selected_entry_key = entryKey if e else ""
        self._parsed_model.set_active_key(self._selected_entry_key)
        self.selectedEntryKeyChanged.emit()
        self._update_param_options_for_entry(e)
        self._update_ambient_for_entry(e)
        self.canEnqueueSelectedChanged.emit()

    @Slot(str, str, bool)
    def setSubItemChecked(self, entryKey: str, itemKey: str, checked: bool) -> None:
        e = self._parsed_model.get_entry(entryKey)
        if not e:
            return
        subs = e.get("subItems") or []
        changed = False
        for s in subs:
            if s.get("itemKey") == itemKey:
                if not s.get("selectable", True) or s.get("state") == "done":
                    return
                s["checked"] = bool(checked)
                changed = True
                break
        if changed:
            self._parsed_model.update_entry(entryKey, {"subItems": subs}, ["subItems", "selectedCount", "selectionSummary"])
            self.canEnqueueSelectedChanged.emit()

    @Slot(str, bool)
    def setAllSubItemsChecked(self, entryKey: str, checked: bool) -> None:
        e = self._parsed_model.get_entry(entryKey)
        if not e:
            return
        subs = e.get("subItems") or []
        for s in subs:
            if s.get("selectable", True) and s.get("state") != "done":
                s["checked"] = bool(checked)
        self._parsed_model.update_entry(entryKey, {"subItems": subs}, ["subItems", "selectedCount", "selectionSummary"])
        self.canEnqueueSelectedChanged.emit()

    @Slot(str, str)
    def provideSecret(self, entryKey: str, secret: str) -> None:
        e = self._parsed_model.get_entry(entryKey)
        if not e:
            return
        # Write-only validation: never log or echo secret!
        clean = secret.strip()
        if len(clean) < 4 or clean.lower() == "bad0":
            self._parsed_model.update_entry(
                entryKey,
                {"passwordState": "rejected", "status": "waiting", "statusText": "口令校验失败，请重新输入。", "statusLevel": "error"},
                ["passwordState", "status", "statusText", "statusLevel"],
            )
            self.secretRejected.emit(entryKey, "提取码或密钥不正确")
            return
        self._secret_entry_targets[entryKey] = hashlib.sha256(clean.encode("utf-8")).hexdigest()[:8]
        self._parsed_model.update_entry(
            entryKey,
            {
                "passwordState": "provided",
                "status": "ready",
                "statusText": "口令校验通过，已解锁目录或媒体详情。",
                "statusLevel": "success",
            },
            ["passwordState", "status", "statusText", "statusLevel"],
        )
        self.canEnqueueSelectedChanged.emit()

    def _build_queued_task(self, entry: dict[str, Any], sub: dict[str, Any] | None = None) -> dict[str, Any]:
        self._seq_counter += 1
        tid = f"t-poc-{self._seq_counter:04d}"
        src = str(entry.get("source", "video"))
        engine = "video" if src in {"video", "torrent"} else "pan"
        task_key = f"{engine}:{tid}"
        op = "download" if engine == "video" else "download"
        if self._params.get("outputMode") == "audio":
            op = "download_audio"
        elif self._params.get("outputMode") == "clip":
            op = "download_clip"
        title = str(sub.get("title") if sub else entry.get("title") or "未命名任务")
        if sub and sub.get("label"):
            title = f"{sub['label']} · {title}"
        qh = int(self._params.get("qualityHeight", -1))
        quality_label = f"{qh}p" if qh > 0 else "自动最佳"
        total_b = int(sub.get("sizeBytes", -1)) if sub else -1
        return {
            "taskKey": task_key,
            "taskId": tid,
            "engine": engine,
            "provider": src,
            "name": title,
            "status": "running",
            "phase": "正在下载视频…",
            "statusText": "正在下载视频…",
            "progress": 0.08,
            "progressText": "8%",
            "downloadedBytes": max(0, total_b // 12) if total_b > 0 else -1,
            "totalBytes": total_b,
            "totalEstimated": True if total_b > 0 else False,
            "speedBytesPerSec": 4194304.0,
            "etaSeconds": 18 if total_b > 0 else -1,
            "transferText": f"{format_size_bytes(max(1024, total_b // 12))} · 4.0 MiB/s",
            "quality": quality_label,
            "operation": op,
            "saveDir": str(self._params.get("saveDirectory", "C:/mock/Downloads")),
            "filePath": "",
            "resumable": True,
            "priority": 0,
            "verified": False,
            "skipped": False,
            "errorText": "",
            "errorCategory": "",
            "errorHint": "",
            "diagnosticText": "",
            "recoveryText": "",
            "retryAtMs": 0,
            "chunkMap": [],
            "waveform": [0.18, 0.34, 0.52, 0.48, 0.64, 0.59, 0.72, 0.68],
            "stages": [
                {"stageKey": "download", "label": "下载", "state": "active", "detail": ""},
                {"stageKey": "merge", "label": "合并音视频", "state": "pending", "detail": ""},
                {"stageKey": "extract", "label": "提取音频", "state": "skipped", "detail": ""},
                {"stageKey": "mux", "label": "封装字幕轨", "state": "skipped", "detail": ""},
                {"stageKey": "verify", "label": "校验成品", "state": "pending", "detail": ""},
                {"stageKey": "publish", "label": "落盘", "state": "pending", "detail": ""},
            ],
            "mediaHeight": -1,
            "mediaCodec": "",
            "mediaFps": -1,
            "dynamicRange": "",
            "canPause": True,
            "canResume": False,
            "canCancel": engine == "video",
            "canRetry": False,
            "canPrioritize": False,
            "canRemoveCompleted": False,
            "canRetryInDirectory": False,
            "canOpenLocation": True,
            "focused": True,
            "updatedAtMs": int(time.time() * 1000),
        }

    @Slot(str, result=bool)
    def enqueueEntry(self, entryKey: str) -> bool:
        entry = self._parsed_model.get_entry(entryKey)
        if not entry or entry.get("status") != "ready" or not entry.get("canEnqueue", False):
            return False
        subs = entry.get("subItems") or []
        last_task_key = ""
        if subs:
            to_add = [s for s in subs if s.get("checked") and s.get("selectable", True)]
            if not to_add:
                self.toast.emit("请先勾选至少一项可入队分集。", "warning")
                return False
            for s in to_add:
                task = self._build_queued_task(entry, s)
                self._queue_model.prepend_task(task)
                s["state"] = "done"
                s["checked"] = True
                s["selectable"] = False
                s["reason"] = "已加入队列"
                last_task_key = task["taskKey"]
                self.entryEnqueued.emit(entryKey, last_task_key)
            remaining = any(s.get("selectable", True) for s in subs)
            new_status = "ready" if remaining else "queued"
            self._parsed_model.update_entry(
                entryKey,
                {
                    "subItems": subs,
                    "status": new_status,
                    "statusText": f"已入队 {len(to_add)} 项；仍可选择其余条目。" if remaining else "全部所选分集已入队。",
                },
                ["subItems", "status", "statusText", "selectedCount", "selectionSummary"],
            )
        else:
            task = self._build_queued_task(entry, None)
            self._queue_model.prepend_task(task)
            last_task_key = task["taskKey"]
            self._parsed_model.update_entry(
                entryKey,
                {"status": "queued", "statusText": "已加入下载队列。", "canEnqueue": False},
                ["status", "statusText", "canEnqueue"],
            )
            self.entryEnqueued.emit(entryKey, last_task_key)
        if last_task_key:
            self.setSelectedTask(last_task_key)
        self._sync_queue_derived()
        return True

    @Slot(result=int)
    def enqueueSelected(self) -> int:
        if not self._selected_entry_key:
            return 0
        before = self._queue_model.totalCount
        ok = self.enqueueEntry(self._selected_entry_key)
        return max(1 if ok else 0, self._queue_model.totalCount - before)

    @Slot()
    def addAllReady(self) -> None:
        added = 0
        skipped_complex = 0
        for e in self._parsed_model.all_entries():
            if e.get("status") != "ready":
                continue
            if e.get("subItems") or e.get("isLive") or e.get("source") in {"baidu", "quark", "pan123", "mega", "pikpak"}:
                skipped_complex += 1
                continue
            if self.enqueueEntry(str(e["entryKey"])):
                added += 1
        self.toast.emit(f"批量加入 {added} 条单视频任务（跳过 {skipped_complex} 条多P/合集/网盘）。", "info")

    @Slot(str)
    def openInPan(self, entryKey: str) -> None:
        e = self._parsed_model.get_entry(entryKey)
        if not e:
            return
        src = str(e.get("source", ""))
        fixture_map = {"quark": "pan-quark", "baidu": "pan-baidu", "pan123": "pan-pan123", "mega": "mega"}
        target_fix = fixture_map.get(src)
        if target_fix:
            pan_data = load_fixture_by_id(target_fix).get("pan")
            if pan_data:
                self._pan_model.load_pan(pan_data)
                self.navigate("pan")
                return
        self.toast.emit(f"已切换到 {e.get('sourceLabel')} 上下文。", "info")

    @Slot(str)
    def openInDetail(self, entryKey: str) -> None:
        self.activateEntry(entryKey)
        self.navigate("entry")

    # ---- B. Inspector, Params, Directory, Theme/Render, Route ----
    @Slot(bool)
    def setInspectorOpen(self, open_: bool) -> None:
        b = bool(open_)
        if self._inspector_open == b:
            return
        self._inspector_open = b
        if b and self._island_expanded:
            self._island_expanded = False
            self.islandExpandedChanged.emit()
        self.inspectorOpenChanged.emit()

    @Slot()
    def toggleInspector(self) -> None:
        self.setInspectorOpen(not self._inspector_open)

    @Slot("QVariantMap", result=bool)
    def updateParams(self, patch: dict[str, Any]) -> bool:
        allowed_keys = set(_default_params().keys())
        for k in patch.keys():
            if k not in allowed_keys:
                msg = f"未知参数键：{k}"
                self._params_error = msg
                self.paramsErrorChanged.emit()
                self.paramRejected.emit(str(k), msg)
                return False

        cand = copy.deepcopy(self._params)
        cand.update(copy.deepcopy(patch))

        # Validate per Contract 2.2
        checks: list[tuple[str, bool, str]] = [
            ("outputMode", cand["outputMode"] in _VALID_OUTPUT_MODES, "不支持的输出模式"),
            ("heightLimit", isinstance(cand["heightLimit"], int) and not isinstance(cand["heightLimit"], bool) and cand["heightLimit"] in _VALID_HEIGHT_LIMITS, "画质上限超出枚举"),
            ("videoCodec", str(cand["videoCodec"]) in _VALID_CODECS, "不支持的视频编码"),
            ("policy", str(cand["policy"]) in _VALID_POLICIES, "不支持的源策略"),
            ("namingTemplate", str(cand["namingTemplate"]) in _VALID_TEMPLATES, "未知命名模板"),
            ("conflict", str(cand["conflict"]) in _VALID_CONFLICTS, "重名策略仅限 rename/skip"),
            ("localConcurrency", isinstance(cand["localConcurrency"], int) and not isinstance(cand["localConcurrency"], bool) and 1 <= cand["localConcurrency"] <= 2, "本地并发必须在 1..2"),
            ("engineMaxConcurrent", isinstance(cand["engineMaxConcurrent"], int) and not isinstance(cand["engineMaxConcurrent"], bool) and 1 <= cand["engineMaxConcurrent"] <= 20, "引擎并发必须在 1..20"),
            ("engineSpeedLimitKB", isinstance(cand["engineSpeedLimitKB"], int) and not isinstance(cand["engineSpeedLimitKB"], bool) and 0 <= cand["engineSpeedLimitKB"] <= 1048576, "引擎限速范围 0..1048576"),
            ("engineMaxAutoRetries", isinstance(cand["engineMaxAutoRetries"], int) and not isinstance(cand["engineMaxAutoRetries"], bool) and 0 <= cand["engineMaxAutoRetries"] <= 20, "自动重试次数必须在 0..20"),
            ("webConnections", isinstance(cand["webConnections"], int) and not isinstance(cand["webConnections"], bool) and 1 <= cand["webConnections"] <= 4, "直链连接数必须在 1..4"),
            ("webSpeedLimitKiB", isinstance(cand["webSpeedLimitKiB"], int) and not isinstance(cand["webSpeedLimitKiB"], bool) and 0 <= cand["webSpeedLimitKiB"] <= 1048576, "直链限速范围 0..1048576"),
            ("proxyMode", cand["proxyMode"] == "system-readonly", "代理配置当前为系统只读"),
        ]
        for key, ok, reason in checks:
            if not ok:
                self._params_error = reason
                self.paramsErrorChanged.emit()
                self.paramRejected.emit(key, reason)
                return False

        # Coupled rule: webSpeedLimitKiB > 0 forces webConnections == 1 (reject conflict per Contract 2.2 / S6)
        if int(cand["webSpeedLimitKiB"]) > 0 and int(cand["webConnections"]) != 1:
            if "webSpeedLimitKiB" in patch and "webConnections" not in patch:
                cand["webConnections"] = 1
            else:
                reason = "启用直链限速（>0 KiB/s）时连接数必须为 1"
                self._params_error = reason
                self.paramsErrorChanged.emit()
                self.paramRejected.emit("webConnections", reason)
                return False

        self._params = cand
        self._params_error = ""
        self.paramsChanged.emit()
        self.paramsErrorChanged.emit()
        return True

    @Slot()
    def resetParams(self) -> None:
        self._params = _default_params()
        self._params_error = ""
        self.paramsChanged.emit()
        self.paramsErrorChanged.emit()
        self.toast.emit("参数已恢复默认。", "info")

    @Slot(str)
    def chooseDirectory(self, target: str) -> None:
        folder = "D:/mock/MediaVault" if self._params["saveDirectory"] == "C:/mock/Downloads" else "C:/mock/Downloads"
        self._params["saveDirectory"] = folder
        self.paramsChanged.emit()
        self.toast.emit(f"保存目录已切换为 {folder}（合成预览）", "success")

    @Slot(str)
    def setThemeTier(self, tier: str) -> None:
        if tier in _VALID_THEMES and self._theme_tier != tier:
            self._theme_tier = tier
            self.themeTierChanged.emit()

    @Slot(str)
    def setRenderTier(self, tier: str) -> None:
        if tier not in _VALID_RENDER_TIERS:
            return
        if "software" in self._graphics_api_name.lower() and tier != "safe":
            tier = "safe"
        self._render_tier_locked = True
        if self._render_tier != tier:
            self._render_tier = tier
            self.renderTierChanged.emit()

    @Slot(str)
    def navigate(self, route: str) -> None:
        if route not in _VALID_ROUTES or self._active_route == route:
            return
        self._active_route = route
        self.activeRouteChanged.emit()
        if route == "entry":
            self.setFocusRegion("stage" if self._parsed_model.hasEntries else "dock")
        elif route == "pan":
            self.setFocusRegion("panFiles")
        elif route == "queue":
            self.setFocusRegion("queue")
        elif route == "history":
            self.setFocusRegion("history")

    @Slot()
    def openSettings(self) -> None:
        self.settingsOpen = True

    @Slot()
    def closeSettings(self) -> None:
        self.settingsOpen = False

    @Slot(str)
    def setFocusRegion(self, region: str) -> None:
        if self._focus_region != region:
            self._focus_region = region
            self.focusRegionChanged.emit()

    # ---- C. Queue & Floating Island ----
    @Slot(str)
    def setSelectedTask(self, taskKey: str) -> None:
        self._selected_task_key = taskKey
        self._queue_model.set_selected_key(taskKey)
        self.selectedTaskKeyChanged.emit()
        self._sync_queue_derived()

    @Slot(str)
    def pauseTask(self, taskKey: str) -> None:
        t = self._queue_model.get_task(taskKey)
        if not t or not t.get("canPause"):
            return
        self._queue_model.update_task(
            taskKey,
            {
                "status": "paused",
                "phase": "已暂停，继续时校验断点",
                "statusText": "已暂停，继续时校验断点",
                "speedBytesPerSec": 0.0,
                "waveform": [],
                "canPause": False,
                "canResume": True,
                "canPrioritize": t.get("engine") == "video",
            },
        )
        self._sync_queue_derived()

    @Slot(str)
    def resumeTask(self, taskKey: str) -> None:
        t = self._queue_model.get_task(taskKey)
        if not t or not t.get("canResume"):
            return
        self._queue_model.update_task(
            taskKey,
            {
                "status": "running",
                "phase": "正在下载视频…",
                "statusText": "正在下载视频…",
                "speedBytesPerSec": 3670016.0,
                "errorText": "",
                "waveform": [0.22, 0.41, 0.56, 0.61, 0.58, 0.69],
                "canPause": True,
                "canResume": False,
                "canPrioritize": False,
            },
        )
        self._sync_queue_derived()

    @Slot(str)
    def retryTask(self, taskKey: str) -> None:
        t = self._queue_model.get_task(taskKey)
        if not t or not t.get("canRetry"):
            return
        stages = copy.deepcopy(t.get("stages") or [])
        for s in stages:
            if s.get("state") == "failed":
                s["state"] = "pending"
        self._queue_model.update_task(
            taskKey,
            {
                "status": "queued",
                "phase": "等待重试…",
                "statusText": "等待重试…",
                "errorText": "",
                "errorCategory": "",
                "errorHint": "",
                "diagnosticText": "",
                "stages": stages,
                "canPause": t.get("engine") == "video",
                "canResume": False,
            },
        )
        self._sync_queue_derived()

    @Slot(str)
    def cancelTask(self, taskKey: str) -> None:
        t = self._queue_model.get_task(taskKey)
        if not t or not t.get("canCancel"):
            return
        self._queue_model.update_task(
            taskKey,
            {
                "status": "cancelled",
                "phase": "已取消",
                "statusText": "已取消",
                "speedBytesPerSec": 0.0,
                "waveform": [],
                "canPause": False,
                "canResume": False,
                "canCancel": False,
                "canRetry": True,
            },
        )
        self._sync_queue_derived()

    @Slot(str, int)
    def setTaskPriority(self, taskKey: str, level: int) -> None:
        t = self._queue_model.get_task(taskKey)
        if not t or not t.get("canPrioritize"):
            return
        lvl = 1 if level else 0
        self._queue_model.update_task(taskKey, {"priority": lvl})

    @Slot(str)
    def removeCompletedTask(self, taskKey: str) -> None:
        t = self._queue_model.get_task(taskKey)
        if t and t.get("canRemoveCompleted"):
            self._queue_model.remove_task(taskKey)
            if self._selected_task_key == taskKey:
                all_t = self._queue_model.all_tasks()
                self.setSelectedTask(all_t[0]["taskKey"] if all_t else "")
            self._sync_queue_derived()

    @Slot(str)
    def retryTaskInDirectory(self, taskKey: str) -> None:
        t = self._queue_model.get_task(taskKey)
        if not t or not t.get("canRetryInDirectory"):
            return
        self._queue_model.update_task(
            taskKey,
            {
                "saveDir": "D:/mock/AltDownloads",
                "status": "queued",
                "phase": "已更换目录并重新排队",
                "statusText": "已更换目录并重新排队",
                "errorText": "",
            },
        )
        self._sync_queue_derived()

    @Slot(str)
    def openSaveLocation(self, taskKey: str) -> None:
        t = self._queue_model.get_task(taskKey)
        if t:
            self.toast.emit(f"定位路径（合成预览）：{t.get('locationText')}", "info")

    @Slot(str)
    def relinkTask(self, taskKey: str) -> None:
        self.toast.emit("已请求重新解析并刷新直链地址（合成预览）。", "info")

    @Slot()
    def toggleBatch(self) -> None:
        tasks = self._queue_model.all_tasks()
        has_active = any(t.get("status") in {"running", "queued"} and t.get("canPause") for t in tasks)
        for t in tasks:
            if has_active and t.get("status") in {"running", "queued"} and t.get("canPause"):
                self.pauseTask(t["taskKey"])
            elif not has_active and t.get("status") == "paused" and t.get("canResume"):
                self.resumeTask(t["taskKey"])

    @Slot()
    def retryFailedTasks(self) -> None:
        count = 0
        for t in self._queue_model.visible_tasks():
            if t.get("status") == "failed":
                self.retryTask(t["taskKey"])
                count += 1
        self.toast.emit(f"已将 {count} 项失败任务重新加入队列。", "success" if count else "info")

    @Slot()
    def openPanRecovery(self) -> None:
        self.toast.emit("网盘恢复面板将在阶段二复用现有恢复窗口。", "info")

    @Slot()
    def openTelegram(self) -> None:
        self.toast.emit("Telegram 媒体会话入口将在阶段二对接独立对话通道。", "info")

    @Slot(str)
    def copyDiagnostic(self, taskKey: str) -> None:
        t = self._queue_model.get_task(taskKey)
        if not t or not t.get("diagnosticText"):
            return
        payload = f"{t['diagnosticText']} · {t.get('errorHint', '')}".strip()
        self._last_copied_text = payload
        cb = QGuiApplication.clipboard()
        if cb:
            cb.setText(payload)
        self.toast.emit("已复制脱敏诊断摘要（不含路径/链接/密钥）。", "success")

    @Slot(bool)
    def setIslandExpanded(self, expanded: bool) -> None:
        b = bool(expanded)
        if self._island_expanded == b:
            return
        self._island_expanded = b
        if b and self._inspector_open:
            self._inspector_open = False
            self.inspectorOpenChanged.emit()
        self.islandExpandedChanged.emit()

    @Slot()
    def toggleIsland(self) -> None:
        self.setIslandExpanded(not self._island_expanded)

    @Slot(str, str, result=bool)
    def handleKey(self, key: str, modifiers: str) -> bool:
        mods = {m for m in modifiers.split("+") if m}
        ctrl = "Ctrl" in mods
        alt = "Alt" in mods

        if key == "Escape":
            if self._modal_open:
                self.modalOpen = False
                return True
            if self._settings_open:
                self.closeSettings()
                return True
            if self._inspector_open:
                self.setInspectorOpen(False)
                return True
            if self._island_expanded:
                self.setIslandExpanded(False)
                return True
            if self._active_route == "pan" and self._pan_model.searchQuery:
                self.panCloseSearch()
                return True
            if self._active_route == "history" and self._history_model.query:
                self._history_model.query = ""
                return True
            if self._active_route == "queue" and self._queue_model.query:
                self._queue_model.query = ""
                return True
            if self._command_dock_expanded:
                self.commandDockExpanded = False
                return True
            self.setFocusRegion("stage")
            return True

        if ctrl and key in _ROUTE_SHORTCUTS:
            self.navigate(_ROUTE_SHORTCUTS[key])
            return True
        if ctrl and key in {",", "Comma"}:
            self.settingsOpen = not self._settings_open
            return True
        if ctrl and key in {"L", "l"}:
            self.navigate("entry")
            self.commandDockExpanded = True
            self.setFocusRegion("dock")
            return True
        if ctrl and key in {"F", "f"}:
            if self._active_route == "pan":
                self.setFocusRegion("panSearch")
            elif self._active_route == "history":
                self.setFocusRegion("historySearch")
            elif self._active_route == "queue":
                self.setFocusRegion("queueSearch")
            else:
                self.commandDockExpanded = True
                self.setFocusRegion("dock")
            return True
        if ctrl and key in {"I", "i"}:
            self.toast.emit("已触发文件/.torrent/二维码导入提示（合成预览）。", "info")
            return True
        if ctrl and key in {"V", "v"} and self._active_route == "entry" and self._focus_region != "dock":
            self.commandDockExpanded = True
            self.setFocusRegion("dock")
            return True
        if alt and key == "Left" and self._active_route == "pan":
            self.panGoBack()
            return True

        # Navigation & Contextual Space/Return
        if key in {"Up", "Down"}:
            step = -1 if key == "Up" else 1
            if self._focus_region in {"results", "stage"} or (self._active_route == "entry" and self._focus_region == "stage"):
                entries = self._parsed_model.all_entries()
                if entries:
                    cur = max(0, next((i for i, e in enumerate(entries) if e["entryKey"] == self._selected_entry_key), 0))
                    nxt = max(0, min(len(entries) - 1, cur + step))
                    self.activateEntry(entries[nxt]["entryKey"])
                    return True
            elif self._active_route == "queue" or self._focus_region in {"queue", "island"}:
                tasks = self._queue_model.visible_tasks()
                if tasks:
                    cur = max(0, next((i for i, t in enumerate(tasks) if t["taskKey"] == self._selected_task_key), 0))
                    nxt = max(0, min(len(tasks) - 1, cur + step))
                    self.setSelectedTask(tasks[nxt]["taskKey"])
                    return True
            elif self._active_route == "history" or self._focus_region == "history":
                vis = [self._history_model.data(self._history_model.index(i, 0), self._history_model._key_to_role["historyId"]) for i in range(self._history_model.rowCount())]
                if vis:
                    cur = max(0, next((i for i, h in enumerate(vis) if h == self._selected_history_id), 0))
                    nxt = max(0, min(len(vis) - 1, cur + step))
                    self.selectedHistoryId = str(vis[nxt])
                    return True

        if key == "Space":
            if self._focus_region == "island" and not self._island_expanded:
                self.setIslandExpanded(True)
                return True
            if self._active_route == "entry" and self._selected_entry_key:
                entry = self._parsed_model.get_entry(self._selected_entry_key)
                if entry and entry.get("subItems"):
                    first_sel = next((s for s in entry["subItems"] if s.get("selectable", True)), None)
                    if first_sel:
                        self.setSubItemChecked(self._selected_entry_key, first_sel["itemKey"], not bool(first_sel.get("checked")))
                        return True
            if self._active_route == "pan":
                role_key = self._pan_model._key_to_role["rowKey"]
                role_chk = self._pan_model._key_to_role["checked"]
                role_sel = self._pan_model._key_to_role["selectable"]
                for i in range(self._pan_model.rowCount()):
                    idx = self._pan_model.index(i, 0)
                    if self._pan_model.data(idx, role_sel):
                        rk = str(self._pan_model.data(idx, role_key))
                        cur_c = bool(self._pan_model.data(idx, role_chk))
                        self.panSetChecked(rk, not cur_c)
                        return True
            if self._active_route == "queue" and self._selected_task_key:
                t = self._queue_model.get_task(self._selected_task_key)
                if t:
                    if t.get("canPause"):
                        self.pauseTask(self._selected_task_key)
                        return True
                    if t.get("canResume"):
                        self.resumeTask(self._selected_task_key)
                        return True

        if key in {"Return", "Enter"}:
            if ctrl or self._focus_region == "dock":
                self.triggerParseAll()
                return True
            if self._focus_region in {"results", "stage"} and self._selected_entry_key:
                self.enqueueEntry(self._selected_entry_key)
                return True
            if self._focus_region == "island" and not self._island_expanded:
                self.setIslandExpanded(True)
                return True
            if self._active_route == "history" and self._selected_history_id:
                self.historyReopen(self._selected_history_id)
                return True
        return False

    # ---- D. Pan ----
    @Slot(str, str, str, bool, result=bool)
    def panLoadShare(self, provider: str, url: str, password: str = "", fromHistory: bool = False) -> bool:
        target = "mega" if provider == "mega" else f"pan-{provider}" if provider in {"quark", "baidu", "pan123"} else "pan-quark"
        pan_data = load_fixture_by_id(target).get("pan")
        if not pan_data:
            return False
        self._pan_model.load_pan(pan_data)
        self.navigate("pan")
        return True

    @Slot(str)
    def panActivateRow(self, rowKey: str) -> None:
        self._pan_model.activate_row(rowKey)

    @Slot()
    def panGoBack(self) -> None:
        self._pan_model.go_back()

    @Slot(int)
    def panJumpBreadcrumb(self, index: int) -> None:
        self._pan_model.jump_breadcrumb(index)

    @Slot(str, bool)
    def panSetChecked(self, rowKey: str, checked: bool) -> None:
        self._pan_model.set_row_checked(rowKey, checked)

    @Slot(bool)
    def panSelectAllVisible(self, checked: bool) -> None:
        self._pan_model.select_all_visible(checked)

    @Slot()
    def panClearChecked(self) -> None:
        self._pan_model.select_all_visible(False)

    @Slot(bool)
    def panSetKeepAcrossFilters(self, keep: bool) -> None:
        self._pan_model.keepAcrossFilters = keep

    @Slot(str)
    def panSearch(self, query: str) -> None:
        self._pan_model.searchQuery = query

    @Slot()
    def panStopSearch(self) -> None:
        self._pan_model._scan_state = "stopped"
        self._pan_model.scanStateChanged.emit()

    @Slot()
    def panContinueSearch(self) -> None:
        self._pan_model._scan_state = "done"
        self._pan_model.scanStateChanged.emit()

    @Slot()
    def panRetryUnreadDirs(self) -> None:
        self.toast.emit("已重试未读目录扫描。", "info")

    @Slot()
    def panCloseSearch(self) -> None:
        self._pan_model.searchQuery = ""

    @Slot()
    def panChooseDestination(self) -> None:
        self.chooseDirectory("pan")

    @Slot()
    def panDownloadSelected(self) -> None:
        if not self._pan_model.canAdd:
            self.toast.emit("当前未满足下载条件（请先登录或勾选文件）。", "warning")
            return
        rows = self._pan_model.submit_selected_rows()
        prov = self._pan_model.provider
        for r in rows:
            self._seq_counter += 1
            tid = f"pan-poc-{self._seq_counter:04d}"
            self._queue_model.prepend_task(
                {
                    "taskKey": f"pan:{tid}",
                    "taskId": tid,
                    "engine": "pan",
                    "provider": prov,
                    "name": r["name"],
                    "status": "running",
                    "phase": "正在下载网盘文件…",
                    "statusText": "正在下载网盘文件…",
                    "progress": 0.12,
                    "progressText": "12%",
                    "downloadedBytes": max(0, int(r["sizeBytes"]) // 8) if int(r["sizeBytes"]) > 0 else -1,
                    "totalBytes": int(r["sizeBytes"]),
                    "totalEstimated": False,
                    "speedBytesPerSec": 2621440.0,
                    "etaSeconds": 24,
                    "transferText": f"{format_size_bytes(max(1024, int(r['sizeBytes']) // 8))} · 2.5 MiB/s",
                    "quality": "",
                    "operation": "download",
                    "saveDir": str(self._params["saveDirectory"]),
                    "filePath": "",
                    "resumable": True,
                    "priority": 0,
                    "verified": False,
                    "skipped": False,
                    "errorText": "",
                    "errorCategory": "",
                    "errorHint": "",
                    "diagnosticText": "",
                    "recoveryText": "",
                    "retryAtMs": 0,
                    "chunkMap": [],
                    "waveform": [0.18, 0.29, 0.44, 0.51, 0.47, 0.55],
                    "stages": [
                        {"stageKey": "download", "label": "下载", "state": "active", "detail": ""},
                        {"stageKey": "merge", "label": "合并音视频", "state": "skipped", "detail": ""},
                        {"stageKey": "extract", "label": "提取音频", "state": "skipped", "detail": ""},
                        {"stageKey": "mux", "label": "封装字幕轨", "state": "skipped", "detail": ""},
                        {"stageKey": "verify", "label": "校验成品", "state": "pending", "detail": ""},
                        {"stageKey": "publish", "label": "落盘", "state": "pending", "detail": ""},
                    ],
                    "mediaHeight": -1,
                    "mediaCodec": "",
                    "mediaFps": -1,
                    "dynamicRange": "",
                    "canPause": True,
                    "canResume": False,
                    "canCancel": False,
                    "canRetry": False,
                    "canPrioritize": False,
                    "canRemoveCompleted": False,
                    "canRetryInDirectory": False,
                    "canOpenLocation": True,
                    "focused": False,
                    "updatedAtMs": int(time.time() * 1000),
                }
            )
        self._sync_queue_derived()
        self.toast.emit(f"已提交 {len(rows)} 项网盘任务到队列（选中行已锁定为已提交）。", "success")

    @Slot()
    def panStopSubmitting(self) -> None:
        self._pan_model._add_stopped = True
        self._pan_model.addStoppedChanged.emit()

    @Slot()
    def panRefreshAccounts(self) -> None:
        self.toast.emit("账号状态已是最新（合成预览）。", "info")

    @Slot(str)
    def panLogin(self, provider: str) -> None:
        self._pan_model.set_account_logged_in()
        self.toast.emit(f"{provider} 扫码授权已完成（合成预览）。", "success")

    @Slot()
    def panReconnect(self) -> None:
        self._engine_online = True
        self._engine_state = "online"
        self.engineOnlineChanged.emit()
        self.engineStateChanged.emit()

    @Slot(str, str)
    def panSubmitCaptcha(self, challengeId: str, code: str) -> None:
        self.toast.emit("验证码已提交（合成预览）。", "info")

    @Slot(str)
    def panCancelCaptcha(self, challengeId: str) -> None:
        self.toast.emit("已取消验证码请求。", "info")

    @Slot()
    def panChooseTorrentFile(self) -> None:
        self.toast.emit("已模拟导入 .torrent 种子文件，可执行离线校验。", "info")

    @Slot()
    def panStartOfflineVerify(self) -> None:
        self._pan_model._verify_active = False
        self._pan_model._verify_percent = 100
        self._pan_model._verify_state = "passed"
        self._pan_model._verify_text = "离线校验通过 · 64 个分块一致。"
        self._pan_model.verifyActiveChanged.emit()
        self._pan_model.verifyPercentChanged.emit()
        self._pan_model.verifyStateChanged.emit()
        self._pan_model.verifyTextChanged.emit()
        self.toast.emit("离线校验通过 · 64 个分块一致。", "success")

    @Slot()
    def panCancelOfflineVerify(self) -> None:
        self._pan_model._verify_active = False
        self._pan_model._verify_state = "none"
        self._pan_model.verifyActiveChanged.emit()
        self._pan_model.verifyStateChanged.emit()

    @Slot()
    def panCloseShare(self) -> None:
        self._pan_model.load_pan(None)

    # ---- E. History ----
    @Slot(str)
    def historyReopen(self, historyId: str) -> None:
        entry = self._history_model.get_entry(historyId)
        if not entry or not entry.get("canReopen"):
            return
        src = str(entry.get("source", "video"))
        if src == "video":
            self.loadFixture("bili-parts")
            self.navigate("entry")
        else:
            fix = "mega" if src == "mega" else f"pan-{src}"
            self.loadFixture(fix)
            self.navigate("pan")
        self.toast.emit(f"已从历史重开：{entry.get('displayTitle')}", "info")

    @Slot(str, str)
    def historyOpenFile(self, historyId: str, fileTaskId: str) -> None:
        entry = self._history_model.get_entry(historyId)
        if not entry:
            return
        f = next((x for x in entry.get("files", []) if x.get("taskId") == fileTaskId), None)
        if not f or not f.get("canOpen"):
            self.toast.emit("文件不存在，无法打开；请先重新定位。", "warning")
            return
        self.toast.emit(f"打开文件（合成预览）：{f['name']}", "info")

    @Slot(str, str)
    def historyOpenFolder(self, historyId: str, fileTaskId: str) -> None:
        entry = self._history_model.get_entry(historyId)
        if not entry:
            return
        f = next((x for x in entry.get("files", []) if x.get("taskId") == fileTaskId), None)
        if f:
            self.toast.emit(f"打开所在目录（合成预览）：{f['path']}", "info")

    @Slot(str, str)
    def historyCopyPath(self, historyId: str, fileTaskId: str) -> None:
        entry = self._history_model.get_entry(historyId)
        if not entry:
            return
        f = next((x for x in entry.get("files", []) if x.get("taskId") == fileTaskId), None)
        if not f or not f.get("canCopyPath"):
            self.toast.emit("缺失文件不可复制路径。", "warning")
            return
        path = str(f.get("path", ""))
        self._last_copied_text = path
        cb = QGuiApplication.clipboard()
        if cb:
            cb.setText(path)
        self.toast.emit("已复制路径（合成预览，不含链接或密钥）。", "success")

    @Slot(str, str)
    def historyRelocate(self, historyId: str, fileTaskId: str) -> None:
        if self._history_model.relocate_file(historyId, fileTaskId):
            self.toast.emit("已重新定位文件，状态更新为存在。", "success")
        else:
            self.toast.emit("仅缺失文件支持重新定位。", "warning")

    @Slot()
    def historyRefresh(self) -> None:
        if self._active_fixture_id:
            data = load_fixture_by_id(self._active_fixture_id)
            self._history_model.load_history(data.get("history", []))
            self.toast.emit("历史档案已刷新。", "info")

    @Slot()
    def clearCoverCache(self) -> None:
        self.toast.emit("封面缓存已清理。", "info")

    # ---- F. Clipboard ----
    @Slot()
    def acceptClipboardOffer(self) -> None:
        payload = self._clipboard_mock_payload or "bilibili synthetic BV0000000001 提取码 mock99"
        self.dismissClipboardOffer()
        self.submitMixedText(payload)

    @Slot()
    def dismissClipboardOffer(self) -> None:
        if self._clipboard_offer_visible:
            self._clipboard_offer_visible = False
            self._clipboard_offer_count = 0
            self._clipboard_offer_preview = ""
            self.clipboardOfferVisibleChanged.emit()
            self.clipboardOfferCountChanged.emit()
            self.clipboardOfferPreviewChanged.emit()
