"""Production RealStageController wiring Qt 6 QML Optical Media Workbench to real backend engines."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from PySide6.QtCore import QObject, QProcess, QStandardPaths, QTimer, QUrl, Property, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QFileDialog

from .. import (
    batch_quality,
    bilibili,
    bilibili_opus,
    channels,
    site_media,
    clip_download,
    comment_export,
    domestic_share,
    quality_details,
    douyin_gallery,
    download_queue,
    extension_bridge,
    failure_help,
    import_links,
    instagram_gallery,
    kuaishou_gallery,
    link_input,
    library,
    live_capture,
    output_plan,
    pan_engine,
    share_index,
    source_choice,
    subtitle_download,
    torrent_input,
    video_output,
    web_media,
    x_gallery,
    xiaohongshu_gallery,
)
from .. import video_details
from ..clipboard_watch import ClipboardWatcher
from ..history import SOURCES as HISTORY_SOURCES, SIGNATURE_PARAMS, HistoryStorageError
from ..history_bridge import HistoryBridge, reopen_url_for
from ..media_binding import progress_ratio, task_quality
from ..pan_dialogs import decode_image
from ..public_covers import PublicCovers
from ..settings import APP_FOLDER, SettingsStore, settings_path
from ..ui.theme import resolved_mode
from ..video_queue import VideoQueue
from ..subscriptions import Subscriptions
from .toolbox import Toolbox
from .updater_bridge import UpdaterBridge
from .models import (
    DownloadQueueModel,
    EpisodeListModel,
    HistoryArchiveModel,
    PanBrowserModel,
    ParsedEntriesModel,
    PostProcessStagesModel,
    format_size_bytes,
)
from .preview_bridge import PreviewBridge
from .gallery_preview import GalleryPreviewBridge
from .accounts import AccountCenter
from . import attachment_parity, attachments_queue, batch_parity, input_parity, media_parity, network_retry
from .receipt_ledger import RECEIPT_FILE_NAME, ReceiptLedger
from . import pan_parity
from .share_scanner import ShareScanner, directory_entries
from .pan_recovery_bridge import PanRecoveryBridge
from .tokens import SOURCE_LABELS, enforce_ambient_palette, extract_cover_palette

_VALID_ROUTES = {"entry", "pan", "queue", "history", "comic", "files", "library"}
_VALID_THEMES = {"night", "day", "contrast"}
_VALID_RENDER_TIERS = {"full", "balanced", "safe"}


def _bili_episodes(url: str, frame: dict[str, Any]):
    """Return display rows and private, canonical URLs for parts and UGC seasons."""
    ref = bilibili.video_ref(url)
    parts = frame.get("parts") or []
    if not ref or not parts:
        return None
    current = ref.canonical_url()
    season = frame.get("season") or []
    groups, rows, urls, seen = [], [], {}, set()

    def add(record, key, group, address, number, checked, work_id, part):
        if address in seen:
            return
        seen.add(address)
        if group not in groups:
            groups.append(group)
        duration = record.get("duration_ms")
        urls[key] = address
        rows.append({
            "itemKey": key, "number": number, "group": group,
            "title": str(record.get("title") or f"第 {number} 期"),
            "durationMs": duration if type(duration) is int else -1,
            "sizeBytes": -1, "mediaKind": "video", "current": address == current,
            "checked": checked, "selectable": True, "state": "idle",
            "workId": work_id, "part": part,
            "cid": media_parity.sanitize_cid(record.get("cid")),
        })

    if len(parts) > 1:
        for record in parts:
            number = record.get("page")
            if type(number) is int and number > 0:
                add(record, f"parts:{number}", "本视频分 P", ref.canonical_url(number), number,
                    number == ref.page if ref.page else (not season or number == 1), ref.vid, number)
    season_title = ""
    if isinstance(season, list) and 1 < len(season) <= 1000:
        positions = {}
        for index, record in enumerate(season, 1):
            if not isinstance(record, dict):
                continue
            try:
                target = bilibili.video_ref(record.get("url"))
            except bilibili.PartError:
                continue
            if not target or target.kind != "bv":
                continue
            group = str(record.get("section") or "全部剧集")
            positions[group] = positions.get(group, 0) + 1
            season_title = season_title or str(record.get("seasonTitle") or "")
            address = target.canonical_url()
            add(record, f"season:{index}", group, address, positions[group], address == current,
                target.vid, target.page or 1)
    if len(rows) < 2 or current not in seen:
        return None
    original = next(row for row in rows if row["current"])
    is_parts = len(parts) > 1
    return {
        "mode": "parts" if is_parts else "collection",
        "cardKind": "parts" if is_parts else "collection",
        "partCount": len(parts) if is_parts else 0, "collectionCount": len(season),
        "episodeGroups": groups, "episodeGroup": original["group"],
        "episodeTitle": season_title or ("视频分 P" if is_parts else "所属合集"),
        "subItems": rows,
    }, urls

_VALID_OUTPUT_MODES = {"video", "audio", "original_audio", "cover", "subtitle", "danmaku", "clip", "comments", "live"}
_VALID_HEIGHT_LIMITS = {0, 2160, 1440, 1080, 720, 480, 360}
_VALID_CODECS = {"", "h264", "hevc", "av1", "vp9"}
_VALID_POLICIES = {"", "quality", "compact", "compatible"}
_VALID_TEMPLATES = {"", "{title}", "{author} - {title}", "{collection} - {index} - {title}"}
_VALID_CONFLICTS = {"rename", "skip"}

# View fields that an episode focus/list selection is allowed to update on the
# entry row (status/statusText of the list itself are managed separately).
_EPISODE_VIEW_KEYS = (
    "title", "durationMs", "coverKey", "coverState", "qualities", "audioStreams",
    "audioAvailable", "availableTracks", "lockedQualities", "isLive", "videoAvailable",
    "audioOnly", "missingMedia", "workId", "canonicalId", "part", "cid",
    "permissionHint", "focusItemKey", "focusSummary", "focusSingle", "focusPending",
    "focusFailed", "focusHint", "platform", "author", "published", "publicDouyin", "biliPublic",
    "permission", "outputCollection", "outputIndex",
)

_ROUTE_SHORTCUTS = {
    "1": "entry",
    "2": "pan",
    "3": "queue",
    "4": "history",
}

_GALLERY_MODULES = {
    "douyin": douyin_gallery,
    "kuaishou": kuaishou_gallery,
    "instagram": instagram_gallery,
    "x": x_gallery,
    "xiaohongshu": xiaohongshu_gallery,
    "bilibili": bilibili_opus,
}


def _gallery_errors(module: Any) -> tuple[type[BaseException], ...]:
    errors = [
        cls
        for cls in (getattr(module, "GalleryError", None), getattr(module, "KuaishouError", None))
        if isinstance(cls, type) and issubclass(cls, BaseException)
    ]
    return tuple(errors) or (ValueError,)


def _validate_pan_secret(
    provider: str, secret: Any, *, allow_empty: bool = False
) -> tuple[str, str]:
    """Validate a share password/key at the final boundary without echoing it.

    MEGA uses the parser's existing key shape (one optional leading ``#`` plus
    22–43 URL-safe characters); other providers keep the 32-character and
    control-character guard. Returns ``(normalized_value, error_message)``.
    """
    raw = str(secret or "")
    if provider == "mega":
        key = link_input.mega_typed_key(raw)
        if not key:
            if not raw.strip():
                return ("", "") if allow_empty else ("", "口令不能为空")
            return "", "Mega 密钥格式无效，请核对后重试。"
        if link_input.MEGA_KEY.fullmatch(key) is None:
            return "", "Mega 密钥格式无效，请核对后重试。"
        return key, ""
    if not raw.strip():
        return ("", "") if allow_empty else ("", "口令不能为空")
    if len(raw) > 32:
        return "", "口令长度不能超过 32 个字符"
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        return "", "口令不能包含控制字符"
    return raw.strip(), ""


def default_data_dir() -> Path:
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
    if not base:
        return Path.home() / ".link-downloader"
    return Path(base).parent / APP_FOLDER


def default_download_dir(store: SettingsStore) -> str:
    for key in ("video_download_dir", "default_download_dir"):
        val = str(store.get(key) or "").strip()
        if val and Path(val).is_absolute() and Path(val).is_dir():
            return val
    dl = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
    if dl and Path(dl).is_dir():
        return dl
    return str(Path.home())


def _https_bilibili_page(url: str) -> str:
    """Normalise a plain-HTTP Bilibili video page to its canonical HTTPS address."""
    return bilibili.https_page(url)


def _private_url(url: str) -> bool:
    """True when a URL carries a temporary authorization that must stay private."""
    try:
        parts = urlsplit(str(url or "").strip())
    except ValueError:
        return True
    if parts.username is not None or parts.password is not None or parts.fragment:
        return True
    keys = {
        unquote(segment.partition("=")[0]).lower()
        for segment in parts.query.split("&") if segment
    }
    return bool(keys & SIGNATURE_PARAMS)


def _auth_fingerprint(url: str) -> str:
    """Non-reversible identity of a private URL, so different authorizations never mix."""
    return hashlib.sha256(str(url or "").encode("utf-8")).hexdigest() if _private_url(url) else ""


def sanitized_display_host(source: str, url: str) -> str:
    """Display host/protocol summary without query, fragment, credentials, or magnet hash."""
    if source == "torrent":
        return "BT 磁力链接（隐藏参数）"
    if source == "telegram":
        return "Telegram 频道/消息"
    if source == "mega":
        return "mega.nz"
    try:
        host = (urlsplit(url).hostname or "").strip().lower()
        return host or source
    except ValueError:
        return source


def derive_accent_role(source: str, url: str) -> str:
    if source == "video":
        try:
            host = (urlsplit(url).hostname or "").lower()
        except ValueError:
            host = ""
        if "bilibili" in host or "b23.tv" in host:
            return "src-bilibili"
        if "youtube" in host or "youtu.be" in host:
            return "src-youtube"
        return "src-video"
    return {
        "baidu": "src-baidu",
        "quark": "src-quark",
        "pan123": "src-pan123",
        "mega": "src-mega",
        "torrent": "src-torrent",
        "telegram": "src-telegram",
        "pikpak": "src-pikpak",
    }.get(source, "src-video")


def stages_from_task(task: dict[str, Any]) -> list[dict[str, str]]:
    """Build 6-stage LED array strictly from real worker.py phase strings & task status."""
    op = str(task.get("operation", "download"))
    status = str(task.get("status", "queued"))
    phase = str(task.get("phase", ""))

    # Applicability per operation (bridge_contract 3.3)
    merge_app = op == "download"
    extract_app = op in {"download_audio", "download_original_audio"}
    mux_app = op in {"download_subtitle"}

    order = (
        ("download", "下载", True),
        ("merge", "合并音视频", merge_app),
        ("extract", "提取音频", extract_app),
        ("mux", "封装字幕轨", mux_app),
        ("verify", "校验成品", True),
        ("publish", "落盘", True),
    )
    states = {k: ("pending" if app else "skipped") for k, _, app in order}

    if status == "completed":
        for k, _, app in order:
            states[k] = "done" if app else "skipped"
    elif status in {"running", "cancelling", "paused", "failed"}:
        if "正在合并音视频" in phase:
            states["download"] = "done"
            states["merge"] = "active"
        elif "正在提取音频" in phase:
            states["download"] = "done"
            states["extract"] = "active"
        elif "正在封装并校验字幕轨" in phase:
            states["download"] = "done"
            states["mux"] = "active"
        elif "正在校验成品" in phase or "正在核对成品画质与音轨" in phase:
            states["download"] = "done"
            if merge_app:
                states["merge"] = "done"
            if extract_app:
                states["extract"] = "done"
            if mux_app:
                states["mux"] = "done"
            states["verify"] = "active"
        elif "正在处理文件" in phase:
            states["download"] = "done"
        elif status == "running" or "正在下载" in phase or "断点" in phase:
            states["download"] = "active"

        if status == "failed":
            active_key = next((k for k, _, _ in order if states[k] == "active"), "download")
            states[active_key] = "failed"

    detail_verify = "校验通过" if (status == "completed" and task.get("verified")) else ""
    return [
        {
            "stageKey": k,
            "label": label,
            "state": states[k],
            "detail": detail_verify if k == "verify" else "",
        }
        for k, label, _ in order
    ]


def _default_param_options(engine_online: bool = False) -> dict[str, Any]:
    return {
        "outputModes": [
            {"key": "video", "label": "视频成品", "enabled": True, "reason": ""},
            {"key": "audio", "label": "仅音频", "enabled": True, "reason": ""},
            {"key": "original_audio", "label": "原音轨", "enabled": True, "reason": ""},
            {"key": "cover", "label": "封面图", "enabled": True, "reason": ""},
            {"key": "subtitle", "label": "字幕轨", "enabled": False, "reason": "待读取字幕"},
            {"key": "danmaku", "label": "弹幕 ASS", "enabled": False, "reason": "仅限 B 站视频"},
            {"key": "clip", "label": "时间片段", "enabled": False, "reason": "待读取时长"},
            {"key": "comments", "label": "公开评论", "enabled": False, "reason": "仅限 B 站或 YouTube 单视频"},
            {"key": "live", "label": "直播定时录", "enabled": False, "reason": "仅限公开直播链接"},
        ],
        "qualities": [{"value": -1, "label": "自动最佳", "sizeBytes": -1, "estimated": False}],
        "codecs": [{"value": "", "label": "默认兼容"}] + [{"value": k, "label": str(v[0])} for k, v in video_output.CODECS.items()],
        "policies": [{"value": "", "label": "默认策略"}] + [{"value": k, "label": v} for k, v in source_choice.POLICIES.items()],
        "subtitleTracks": [],
        "clipUsable": False,
        "isLive": False,
        "engineSettingsEditable": engine_online,
    }


_TRANSFER_BOUNDS = {
    "localConcurrency": (1, 4), "videoConnections": (1, 8), "webConnections": (1, 8),
    "localSpeedLimitKiB": (0, 1048576), "webSpeedLimitKiB": (0, 1048576),
}


def _default_params(save_dir: str) -> dict[str, Any]:
    return {
        "outputMode": "video",
        "qualityHeight": -1,
        "heightLimit": 0,
        "videoCodec": "",
        "policy": "",
        "audioFormatId": "",
        "skipExisting": False,
        "withCover": False,
        "withSubtitle": False,
        "withDanmaku": False,
        "subtitleTrack": "",
        "embedSubtitle": False,
        "danmakuArea": 0,
        "clipStart": "",
        "clipEnd": "",
        "liveSeconds": 300,
        "namingTemplate": "",
        "conflict": "rename",
        "numberFiles": True,
        "saveDirectory": save_dir,
        "localConcurrency": 2,
        "localSpeedLimitKiB": 0,
        "videoConnections": 4,
        "engineMaxConcurrent": 5,
        "engineSpeedLimitKB": 0,
        "engineMaxAutoRetries": 3,
        "webConnections": 4,
        "webSpeedLimitKiB": 0,
        "proxyMode": "system-readonly",
    }


class _PanFlowEngine:
    """Engine adapter used by PanOpenFlow.

    detect/openShare are routed through the controller's own literal engine
    requests so the request contract (method + parameter keys) stays visible to
    the AST parity check against pan_page.  online/closing mirror the
    controller state and cancel is forwarded to the real engine.
    """

    def __init__(self, controller: "RealStageController") -> None:
        self._controller = controller

    @property
    def online(self) -> bool:
        return bool(self._controller._engine_online)

    @property
    def closing(self) -> bool:
        return bool(getattr(self._controller._engine, "closing", False))

    def request(self, method: str, params: dict[str, Any] | None = None, callback=None):
        data = params or {}
        if method == "detect":
            return self._controller._pan_flow_detect(str(data.get("text") or ""), callback)
        if method == "openShare":
            return self._controller._pan_flow_open_share(
                data.get("link") or {}, str(data.get("pwd") or ""), callback)
        return self._controller._engine.request(method, data, callback)

    def cancel(self, request_id) -> None:
        self._controller._engine.cancel(request_id)


class RealStageController(QObject):
    """Production controller sharing exact QML contract (Z6) with MockStageController."""

    themeTierChanged = Signal()
    renderTierChanged = Signal()
    graphicsApiNameChanged = Signal()
    ambientPaletteChanged = Signal()
    activeRouteChanged = Signal()
    settingsOpenChanged = Signal()
    inspectorOpenChanged = Signal()
    outputConfirmChanged = Signal()
    episodeUndoChanged = Signal()
    galleryThumbsChanged = Signal()
    galleryPreviewChanged = Signal()
    backfillHintChanged = Signal()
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
    runtimeStatusChanged = Signal()
    historyErrorChanged = Signal()
    busyOperationChanged = Signal()
    paramsChanged = Signal()
    paramOptionsChanged = Signal()
    batchPanelChanged = Signal()
    paramsErrorChanged = Signal()
    pendingRelocateChanged = Signal()
    focusRegionChanged = Signal()
    episodeKeyboardKeyChanged = Signal()
    clipboardOfferVisibleChanged = Signal()
    clipboardOfferCountChanged = Signal()
    clipboardOfferPreviewChanged = Signal()
    extensionOfferChanged = Signal()
    canEnqueueSelectedChanged = Signal()
    commandDockExpandedChanged = Signal()
    modalOpenChanged = Signal()
    clipboardWatchChanged = Signal()
    galleryFormatChanged = Signal()
    dataDirTextChanged = Signal()
    panAuthChanged = Signal()
    panAccountsChanged = Signal()
    panReceiptWarningChanged = Signal()
    panConfirmChanged = Signal()
    coverUpdated = Signal(str)

    # Contract 2.5 Signals
    toast = Signal(str, str)
    entryEnqueued = Signal(str, str)
    paramRejected = Signal(str, str)
    secretRejected = Signal(str, str)
    focusTaskRequested = Signal(str)

    def __init__(
        self,
        *,
        data_dir: Path | None = None,
        settings_store: SettingsStore | None = None,
        video_queue: VideoQueue | None = None,
        pan_engine_obj: pan_engine.PanEngine | None = None,
        history_bridge: HistoryBridge | None = None,
        image_provider: Any = None,
        clipboard_watcher: ClipboardWatcher | None = None,
        job_factory: Any = None,
        enable_preview_jobs: bool = False,
        start_engine: bool = True,
        forced_render_tier: str = "",
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._data_dir = Path(data_dir) if data_dir is not None else default_data_dir()
        self._data_dir.mkdir(parents=True, exist_ok=True)
        self._extension = None

        self._settings = settings_store if settings_store is not None else SettingsStore(self._data_dir / "settings.json", self)
        self._video_queue = video_queue if video_queue is not None else VideoQueue(self._data_dir, self)
        self._history_bridge = history_bridge if history_bridge is not None else HistoryBridge(self._data_dir / "history.sqlite3", self)
        _dl = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        _fallback_dir = _dl if _dl and Path(_dl).is_dir() else str(Path.home())
        self._pan_dirs = pan_parity.PanDirectoryRouter(self._settings, _fallback_dir)
        dl_dir = self._pan_dirs.pan_dir
        if pan_engine_obj is not None:
            self._engine = pan_engine_obj
        else:
            self._engine = pan_engine.PanEngine(dl_dir, self)
            self._engine.data_dir = self._data_dir / "pan"

        self._parsed_model = ParsedEntriesModel(self)
        self._episode_model = EpisodeListModel(self)
        self._parsed_model.subItemsReplaced.connect(lambda ek: self._sync_episode_model(ek))
        self._episode_undo: dict[str, Any] = {}
        self._pan_model = PanBrowserModel(self)
        # Persistent ledger of unresolved pan receipts (unknown / in-flight).
        # Lives beside settings.json in the injected data directory, never in
        # the pan engine's own tasks.json.
        self._receipt_ledger = ReceiptLedger(self._data_dir / RECEIPT_FILE_NAME)
        self._receipt_warning_seen = ""
        # Attach before connecting so a warning found at startup is surfaced
        # once the user opens a share (and not silently toasted into the void).
        self._pan_model.attach_receipt_ledger(self._receipt_ledger)
        self._pan_model.receiptWarningChanged.connect(self._on_receipt_warning_changed)
        self._queue_model = DownloadQueueModel(self)
        self._history_model = HistoryArchiveModel(self)
        self._toolbox = Toolbox(self)
        self._stages_model = PostProcessStagesModel(self)

        # Private in-memory credential / raw URL stores (never exposed to QML!)
        self._private_urls: dict[str, str] = {}
        # Per-entry primary (pasted link) media evidence and episode focus state.
        # Only whitelisted, already-sanitised values are kept here; raw URLs stay
        # in _private_urls / _private_sub_urls.
        self._primary_media: dict[str, dict[str, Any]] = {}
        self._focus_preferred: dict[str, str] = {}
        self._focus_covers: dict[str, tuple[str, str]] = {}
        self._check_targets: dict[str, tuple[str, str]] = {}
        self._bili_batch: dict[str, Any] = {}
        self._batch_report: dict[str, Any] = {}
        self._batch_preview: dict[str, Any] = {}
        self._gallery_items: list[dict[str, Any]] = []
        self._gallery_sites: dict[str, str] = {}
        self._private_gallery_tokens: dict[str, dict[str, str]] = {}
        self._private_gallery_canon: dict[str, str] = {}
        self._gallery_thumb_map: dict[str, dict[str, str]] = {}
        self._gallery_preview_state: dict[str, Any] = {
            "open": False, "entryKey": "", "itemKey": "", "title": "",
            "state": "idle", "imageUrl": "", "error": "",
        }
        self._media_details: dict[str, dict[str, Any]] = {}
        self._expand_target: tuple[str, str, str] | None = None
        self._details_rev = 0
        self._channel_window = None
        self._private_sub_urls: dict[str, dict[str, str]] = {}
        self._private_sub_ops: dict[str, str] = {}
        self._private_context_urls: dict[str, str] = {}
        self._private_passwords: dict[str, str] = {}
        self._private_pan_session: str = ""
        self._private_pan_raw_rows: dict[str, dict[str, Any]] = {}
        self._private_pan_share_meta: dict[str, str] = {}
        # History id paired with the effective share/session. It is owned by
        # the open share, never inferred from the visible page at submit time.
        self._pan_history_id: str = ""
        self._pan_root_entries: list[dict[str, Any]] = []
        self._pan_crumb_entries: dict[str, list[dict[str, Any]]] = {}
        self._private_history_entries: dict[str, Any] = {}
        self._accounts_map: dict[str, dict[str, Any]] = {}
        self._accounts_epoch = 0
        self._pan_qr_epoch = 0
        self._accounts = AccountCenter(self)
        self._accounts.visibilityChanged.connect(self._sync_modal)
        def _active_update_tasks() -> int:
            try:
                return int(sum(1 for t in self._video_tasks_live.values() if t.get("status") in ("running", "queued", "merging"))
                           + sum(1 for t in self._pan_tasks_raw.values() if t.get("status") in ("running", "queued")))
            except Exception:
                return 0

        def _update_proxy() -> str | None:
            from .. import core_update
            return core_update.resolve_proxy_from_settings(getattr(self, "_settings", None))

        self._updater = UpdaterBridge(
            self,
            active_task_count=_active_update_tasks,
            proxy_getter=_update_proxy,
            skip_version_getter=lambda: str(self._settings.get("skip_app_version") or "") if getattr(self, "_settings", None) else "",
            skip_version_setter=lambda v: self._settings.set("skip_app_version", v) if getattr(self, "_settings", None) else None,
        )
        self._video_tasks_live: dict[str, dict[str, Any]] = {}
        self._pan_tasks_raw: dict[str, dict[str, Any]] = {}
        self._pan_recovery = PanRecoveryBridge(self)
        self._waveforms: dict[str, list[float]] = {}
        self._waveform_peaks: dict[str, float] = {}
        self._last_speed: dict[str, float] = {}
        self._queue_model.sampling.connect(self._expire_queue_rates)
        self._queue_deadline = QTimer(self)
        self._queue_deadline.setSingleShot(True)
        self._queue_deadline.timeout.connect(self._rebuild_queue_model)
        self._network_retries = network_retry.NetworkRetries(self, self._video_queue, self._rebuild_queue_model)
        self._attachment_queue = attachments_queue.AttachmentQueueBridge(
            self._video_queue, self._data_dir, self)
        self._batch_active = False
        self._seq = 0
        self._clipboard_raw_text = ""
        self._enable_preview_jobs = bool(enable_preview_jobs)
        self._image_provider = image_provider
        self._gallery_preview = GalleryPreviewBridge(image_provider, self)
        self._gallery_preview.thumbUpdated.connect(self._on_gallery_thumb_updated)
        self._gallery_preview.coverUpdated.connect(self._on_gallery_cover_updated)
        self._gallery_preview.previewUpdated.connect(self._on_gallery_preview_updated)

        # Slice 2 helpers: preview jobs, clipboard watcher, QR/captcha auth, share scanner, torrent verify
        self._preview_bridge = PreviewBridge(self, job_factory=job_factory)
        self._checks = {}
        self._preview_bridge.accept_target = self._accept_target
        self._preview_bridge.metadataReady.connect(self._on_preview_metadata)
        self._preview_bridge.canonicalVideoReady.connect(self._on_canonical_video)
        self._preview_bridge.noteVideoReady.connect(self._start_entry_inspect)
        self._preview_bridge.listReady.connect(self._on_preview_list)
        self._preview_bridge.coverReady.connect(self._on_preview_cover)
        self._preview_bridge.coverFailed.connect(self._on_preview_cover_failed)
        self._preview_bridge.inspectFailed.connect(self._on_preview_failed)

        self._clipboard_watcher = clipboard_watcher if clipboard_watcher is not None else ClipboardWatcher(self, links_only=True)
        self._clipboard_watcher.found.connect(self._on_clipboard_found)

        self._share_scanner = ShareScanner(self._engine, self)
        self._share_scanner.updated.connect(self._on_share_scan_updated)

        self._pan_auth_open = False
        self._pan_auth_mode = ""
        self._pan_auth_provider = ""
        self._pan_auth_title = ""
        self._pan_auth_instruction = ""
        self._pan_auth_status = ""
        self._pan_auth_image_key = ""
        self._pan_auth_error = ""
        self._pan_auth_qr_id = ""
        self._pan_auth_req_id = 0
        self._pan_auth_captcha_id = ""
        self._pending_captchas: list[dict[str, Any]] = []
        self._qr_poll_timer = QTimer(self)
        self._qr_poll_timer.setSingleShot(True)
        self._qr_poll_timer.timeout.connect(self._poll_pan_qr)

        self._pan_stop_add = False
        self._pan_submit_queue: list[list[dict[str, Any]]] = []
        self._pan_submit_done = 0
        self._pan_submit_total = 0
        self._pan_submit_seen: set[str] = set()
        # A submission is bound to one share generation and one batch run, so a
        # late reply can never touch a newer share or a newer batch.
        self._pan_share_generation = 0
        self._pan_pending_open: dict[str, Any] = {}
        self._pan_open_in_progress = False
        self._pan_nav_token: object | None = None
        self._pan_submit_generation = 0
        self._pan_submit_session = ""
        self._pan_submit_dir = ""
        self._pan_submit_batch = 0
        self._pan_submit_unknown: set[str] = set()
        self._pan_submit_inflight_entries: list[set[str]] = []
        self._pan_submit_share_key = ""

        self._torrent_verify_args: tuple[str, str, bytes] | None = None
        self._verify_proc = QProcess(self)
        self._verify_proc.readyReadStandardOutput.connect(self._on_verify_output)
        self._verify_proc.finished.connect(self._on_verify_finished)
        self._verify_proc.errorOccurred.connect(self._on_verify_error)
        self._verify_buf = b""
        self._verify_result: dict[str, Any] = {}
        self._verify_cancelled = False

        # Map initial settings theme -> themeTier
        mode = resolved_mode(str(self._settings.get("theme") or "system"))
        self._theme_tier: str = "day" if mode == "light" else "night"
        self._render_tier: str = forced_render_tier if forced_render_tier in _VALID_RENDER_TIERS else "full"
        self._graphics_api_name: str = "Direct3D11"
        self._ambient_palette: dict[str, Any] = enforce_ambient_palette(None)
        self._active_route: str = "entry"
        self._settings_open = False
        self._inspector_open = False
        self._output_confirm_open = False
        self._output_confirm: dict[str, Any] = {}
        self._output_confirm_token = ""
        self._output_confirm_snapshot = ""
        self._output_confirm_requests: list[dict[str, Any]] = []
        self._output_confirm_entry_key = ""
        self._output_confirm_item_key = ""
        self._output_confirm_history_id = ""
        self._output_confirm_submitting = False
        self._auth_generation = 0
        self._island_expanded = False
        self._command_dock_expanded = False
        self._modal_open = False
        self._selected_entry_key = ""
        self._selected_task_key = ""
        self._selected_history_id = ""
        self._selected_history_task_id = ""
        self._pending_relocate: dict[str, Any] = {}
        self._private_pending_relocate: dict[str, Any] = {}
        self._engine_online = bool(self._engine.online)
        self._engine_state = "online" if self._engine_online else ("connecting" if start_engine else "stopped")
        self._core_update_status = "当前使用内置解析内核"
        self._bili_tv_status = "未检查"
        self._login_health_status = "未检查"
        self._history_error = str(self._history_bridge.error or "")
        self._busy_operation = ""
        self._pan_open_flow = pan_parity.PanOpenFlow(_PanFlowEngine(self))
        self._pan_open_status = ""
        self._pan_settings = pan_parity.PanSettingsBridge(self._engine)
        self._params = _default_params(self._pan_dirs.video_dir)
        self._default_output_pref = media_parity.preference_mode(self._settings.get("video_default_output"))
        self._settings.changed.connect(self._on_settings_changed)
        saved = self._settings.get("local_transfer")
        if isinstance(saved, dict):
            for key, (low, high) in _TRANSFER_BOUNDS.items():
                value = saved.get(key)
                if type(value) is int and low <= value <= high:
                    self._params[key] = value
            if self._params["webSpeedLimitKiB"]:
                self._params["webConnections"] = 1
        saved_params = self._settings.get("workbench_params")
        if isinstance(saved_params, dict):
            for key, value in saved_params.items():
                if key in media_parity.CONFIG_PARAM_KEYS and self._valid_config_param(key, value):
                    self._params[key] = copy.deepcopy(value)
            if self._params["conflict"] == "skip":
                self._params["skipExisting"] = True
        if self._params["outputMode"] == "video":
            self._params["outputMode"] = self._default_output_pref
        self._apply_transfer_limits()
        self.paramsChanged.connect(self._refresh_pan_destination)
        self._param_options = _default_param_options(self._engine_online)
        self._params_error = ""
        self._focus_region = "dock"
        # B3 keyboard cursor inside the current results entry's sub-items
        # (episode / gallery / web / part lists).  It is a cursor only: it
        # never changes ``checked`` or the media focus until Space is pressed.
        self._episode_keyboard_key = ""
        self._clipboard_offer_visible = False
        self._clipboard_offer_count = 0
        self._clipboard_offer_preview = ""

        self._history_debounce = QTimer(self)
        self._history_debounce.setSingleShot(True)
        self._history_debounce.setInterval(120)
        self._history_debounce.timeout.connect(self._reload_history_now)
        self._history_model.pageRequested.connect(lambda: self._history_debounce.start())

        # Wire real backend signals
        self._video_queue.changed.connect(self._on_video_task_changed)
        self._video_queue.removed.connect(self._on_video_task_removed)
        self._video_queue.storage_error.connect(lambda msg: self.toast.emit(msg, "error") if msg else None)

        self._engine.ready.connect(self._on_engine_ready)
        self._engine.stopped.connect(self._on_engine_stopped)
        self._engine.engine_event.connect(self._on_engine_event)

        self._history_bridge.changed.connect(lambda: self._history_debounce.start())
        self._history_bridge.failed.connect(self._on_history_failed)

        # Initial load of persisted video tasks & history records
        self._rebuild_queue_model()
        self._reload_history_now()
        self._history_bridge.backfill(self._video_queue.tasks.values(), "video")
        self._subscriptions = Subscriptions(self._data_dir, self._video_queue, self._history_bridge,
                                            lambda: self._pan_dirs.video_dir, self)
        if bool(self._settings.get("clipboard_watch")):
            self._clipboard_watcher.set_enabled(True)

        if start_engine:
            self._engine.start()

    def enable_extension(self, extension_id: str) -> None:
        if self._extension:
            raise RuntimeError("Browser reception already enabled")
        try:
            self._extension = extension_bridge.Inbox(self, self._data_dir, extension_id)
        except (OSError, ValueError, sqlite3.Error):
            self.toast.emit("浏览器接收未启用，请检查扩展 ID 和数据目录。", "error")
            return
        self._extension.changed.connect(self.extensionOfferChanged)
        fb = getattr(self, "_files_bridge", None)
        if fb is not None:
            try:
                fb.attach_inbox(self._extension)
            except Exception:
                pass

    @Property("QVariantMap", notify=extensionOfferChanged)
    def extensionOffer(self):
        inbox = self._extension
        if not inbox or not inbox.key:
            return {}
        store = self._history_bridge.store
        if getattr(inbox, "kind", "pages") == "files":
            return {"key": inbox.key, "rows": list(inbox.file_urls), "kind": "files"}
        rows = []
        for page, work in inbox.pages.items():
            hint = ""
            try:
                if store is None:
                    hint = "资源库不可用"
                elif store.page(site=work["site"], canonical_id=work["canonicalId"],
                                part=work.get("part"), limit=1)[0]:
                    hint = "资源库有记录"
            except HistoryStorageError:
                hint = "资源库不可用"
            rows.append((hint + "  " if hint else "") + page)
        return {"key": inbox.key, "rows": rows}

    @Slot(str, bool)
    def resolveExtensionOffer(self, key, accept):
        if self._extension:
            inbox = self._extension
            fb = getattr(self, "_files_bridge", None)
            if accept and getattr(inbox, "kind", "pages") == "files" and fb is None:
                self.toast.emit("文件下载模块未就绪，未接收该投递。", "error")
                return
            try:
                pages = inbox.take(key, accept)
            except sqlite3.Error:
                self.toast.emit("无法保存浏览器投递决定，请检查磁盘后重试。", "error")
                return
            if isinstance(pages, dict) and "files" in pages:
                if fb is not None:
                    fb.parseBatchPreview("\n".join(pages["files"]))
                    self.navigate("files")
                    fb.batchPageRequested.emit()
                return
            if pages:
                self.appendMixedText("\n".join(pages))
                self.navigate("entry")

    # ---- Models (CONSTANT) ----
    @Property(QObject, constant=True)
    def subscriptions(self) -> Subscriptions:
        return self._subscriptions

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
    def attachmentQueue(self):
        return self._attachment_queue

    @Property(QObject, constant=True)
    def comicBridge(self):
        return getattr(self, "_comic_bridge", None)

    @Property(QObject, constant=True)
    def filesBridge(self):
        return getattr(self, "_files_bridge", None)

    @Property(QObject, constant=True)
    def smartBridge(self):
        sb = getattr(self, "_smart_bridge", None)
        if sb is None:
            from .smart_bridge import SmartBridge
            sb = SmartBridge(
                self._data_dir, settings=self._settings,
                video_queue=getattr(self, "_video_queue", None),
                history_bridge=getattr(self, "_history_bridge", None),
                files_manager=getattr(getattr(self, "_files_bridge", None), "_mgr", None),
                comic_bridge=getattr(self, "_comic_bridge", None),
                parent=self,
            )
            self._smart_bridge = sb
        return sb

    @Property(QObject, constant=True)
    def toolbox(self):
        return self._toolbox

    @Property(QObject, constant=True)
    def historyArchiveModel(self) -> HistoryArchiveModel:
        return self._history_model

    @Property(QObject, constant=True)
    def focusedTaskStagesModel(self) -> PostProcessStagesModel:
        return self._stages_model

    # ---- Core Contract Q_PROPERTYs ----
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

    @Property(QObject, constant=True)
    def accounts(self):
        return self._accounts

    @Property(QObject, constant=True)
    def updater(self):
        return self._updater

    def _sync_modal(self):
        self._modal_open = self._pan_auth_open or self._settings_open or self._accounts.visible
        self.modalOpenChanged.emit()

    @Property(bool, notify=settingsOpenChanged)
    def settingsOpen(self) -> bool:
        return self._settings_open

    @settingsOpen.setter
    def settingsOpen(self, val: bool) -> None:
        b = bool(val)
        if self._settings_open != b:
            self._settings_open = b
            self._sync_modal()
            self.settingsOpenChanged.emit()

    @Property(bool, notify=inspectorOpenChanged)
    def inspectorOpen(self) -> bool:
        return self._inspector_open

    @inspectorOpen.setter
    def inspectorOpen(self, val: bool) -> None:
        self.setInspectorOpen(val)

    @Property(bool, notify=outputConfirmChanged)
    def outputConfirmOpen(self) -> bool:
        return self._output_confirm_open

    @Property("QVariantMap", notify=outputConfirmChanged)
    def outputConfirm(self) -> dict[str, Any]:
        return dict(self._output_confirm)

    @Property(QObject, constant=True)
    def episodeListModel(self) -> QObject:
        return self._episode_model

    @Property(str, notify=episodeUndoChanged)
    def episodeUndoEntryKey(self) -> str:
        return str(self._episode_undo.get("entryKey") or "")

    @Property(str, notify=episodeUndoChanged)
    def episodeUndoText(self) -> str:
        return str(self._episode_undo.get("label") or "")

    def _clear_episode_undo(self) -> None:
        if self._episode_undo:
            self._episode_undo = {}
            self.episodeUndoChanged.emit()

    def _record_episode_undo(self, entry_key: str, previous: dict[str, bool], label: str) -> None:
        # Only undo the affected keys. Refreshes may insert unrelated episodes.
        self._episode_undo = {
            "entryKey": str(entry_key),
            "previous": previous,
            "label": str(label),
        }
        self.episodeUndoChanged.emit()

    def _sync_episode_model(self, entry_key: str, row: dict[str, Any] | None = None, *, reset: bool = False) -> None:
        if entry_key != self._selected_entry_key:
            return
        if row is None:
            row = self._parsed_model.raw_entry(entry_key)
        if not row or row.get("mode") not in {"collection", "parts"}:
            if self._episode_model.entryKey:
                self._episode_model.clear()
            return
        subs = row.get("subItems") or []
        groups = row.get("episodeGroups") or []
        default_group = str(row.get("episodeGroup") or "")
        if reset:
            self._episode_model.load_entry(entry_key, subs, groups, default_group)
        else:
            self._episode_model.sync_items(entry_key, subs, groups, default_group)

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

    @Property(str, notify=selectedTaskKeyChanged)
    def selectedTaskKey(self) -> str:
        return self._selected_task_key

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
        stage_key = stage_label = ""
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

    @Property(str, notify=runtimeStatusChanged)
    def coreUpdateStatusText(self) -> str:
        return self._core_update_status

    @Property(str, notify=runtimeStatusChanged)
    def biliTvStatusText(self) -> str:
        return self._bili_tv_status

    @Property(str, notify=runtimeStatusChanged)
    def loginHealthStatusText(self) -> str:
        return self._login_health_status

    @Slot()
    def refreshRuntimeDiagnostics(self) -> None:
        """Read-only local summary for SettingsOverlay (no network, no secrets)."""
        from .. import bilibili_login, bilibili_tv_login, core_update, youtube_login

        # 1. Core hot-update directory check
        active_core = Path(self._data_dir) / "core_update"
        if (active_core / "yt_dlp" / "__init__.py").is_file():
            ver = core_update.dir_version(active_core) or "未知版本"
            if core_update.verify_dir(active_core):
                self._core_update_status = f"热更新内核 {ver}（校验通过）"
            else:
                self._core_update_status = f"热更新内核 {ver}（校验异常，建议重置）"
        else:
            self._core_update_status = "当前使用内置解析内核"

        # 2. Bilibili TV long-term QR status (no secrets/tokens exposed)
        try:
            bilibili_tv_login.TvCredentials.from_env()
            tv_configured = True
        except bilibili_tv_login.TvLoginError:
            tv_configured = False
        tv_session = bilibili_tv_login.load_session(self._data_dir)
        if tv_session is not None:
            if bilibili_tv_login.is_expired(tv_session):
                self._bili_tv_status = "长效会话已过期，请重新扫码"
            elif bilibili_tv_login.needs_refresh(tv_session):
                self._bili_tv_status = "长效会话临近过期，建议续期"
            else:
                self._bili_tv_status = "已保存长效会话（未过期）"
        elif tv_configured:
            self._bili_tv_status = "已配置客户端参数，尚未扫码"
        else:
            self._bili_tv_status = "未配置长效扫码参数（沿用网页扫码）"

        # 3. Local saved login session presence summary (zero cookies read out)
        saved_sites = []
        try:
            if bilibili_login.session_status().get("logged_in"):
                saved_sites.append("B站")
        except Exception:  # noqa: BLE001 - UI summary must never raise
            pass
        try:
            if youtube_login.session_status().get("logged_in"):
                saved_sites.append("YouTube")
        except Exception:  # noqa: BLE001
            pass
        if saved_sites:
            self._login_health_status = f"本地已保存：{'、'.join(saved_sites)}（解析时按需校验）"
        else:
            self._login_health_status = "暂未检测到本地视频站点会话"
        self.runtimeStatusChanged.emit()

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

    @Property("QVariantMap", notify=paramsChanged)
    def panParams(self) -> dict[str, Any]:
        """Pan-shaped view of params: saveDirectory is the pan lane."""
        view = copy.deepcopy(self._params)
        view["saveDirectory"] = self._pan_dirs.pan_dir
        return view

    @Property("QVariantMap", notify=panConfirmChanged)
    def panConfirm(self) -> dict[str, Any]:
        return self._pan_open_flow.confirmation

    @Property("QVariantMap", notify=paramsChanged)
    def clipFeedback(self):
        if self._params["outputMode"] != "clip":
            return {}
        try:
            span = clip_download.parse_range(self._params["clipStart"], self._params["clipEnd"],
                                             self._param_options["durationMs"])
        except clip_download.ClipError as error:
            return {"valid": False, "message": str(error)}
        seconds = (span["end_ms"] - span["start_ms"]) / 1000
        return {"valid": True, "message": f"已选 {seconds:g} 秒"}

    @Property(str, notify=focusRegionChanged)
    def focusRegion(self) -> str:
        return self._focus_region

    @Property(str, notify=episodeKeyboardKeyChanged)
    def episodeKeyboardKey(self) -> str:
        """Keyboard cursor over the selected entry's sub-items (results area)."""
        return self._episode_keyboard_key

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
        entry = self._parsed_model.activeEntry
        if entry.get("entryKey") != self._selected_entry_key:
            entry = self._parsed_model.get_entry(self._selected_entry_key)
        if not entry or entry.get("status") != "ready" or not entry.get("canEnqueue", False):
            return False
        subs = entry.get("subItems") or []
        return any(s.get("checked") and s.get("selectable", True) for s in subs) if subs else True

    @Property(bool, notify=modalOpenChanged)
    def modalOpen(self) -> bool:
        return self._modal_open

    @Property(bool, notify=clipboardWatchChanged)
    def clipboardWatch(self) -> bool:
        return bool(self._settings.get("clipboard_watch"))

    @Property(str, notify=dataDirTextChanged)
    def dataDirText(self) -> str:
        return str(self._data_dir)

    @Property(bool, notify=panAuthChanged)
    def panAuthOpen(self) -> bool:
        return self._pan_auth_open

    @Property(str, notify=panAuthChanged)
    def panAuthMode(self) -> str:
        return self._pan_auth_mode

    @Property(str, notify=panAuthChanged)
    def panAuthTitle(self) -> str:
        return self._pan_auth_title

    @Property(str, notify=panAuthChanged)
    def panAuthInstruction(self) -> str:
        return self._pan_auth_instruction

    @Property(str, notify=panAuthChanged)
    def panAuthStatus(self) -> str:
        return self._pan_auth_status

    @Property(str, notify=panAuthChanged)
    def panAuthImageKey(self) -> str:
        return self._pan_auth_image_key

    @Property(str, notify=panAuthChanged)
    def panAuthError(self) -> str:
        return self._pan_auth_error

    @Property(str, notify=panReceiptWarningChanged)
    def panReceiptWarning(self) -> str:
        return str(self._receipt_ledger.warning if self._receipt_ledger is not None else "")

    def _on_receipt_warning_changed(self) -> None:
        warning = self.panReceiptWarning
        if warning == self._receipt_warning_seen:
            return
        self._receipt_warning_seen = warning
        self.panReceiptWarningChanged.emit()
        if warning:
            self.toast.emit(warning, "warning")

    def _surface_receipt_warning(self) -> None:
        """Tell the user about a degraded receipt ledger (corrupt/unwritable)."""
        warning = self.panReceiptWarning
        if warning and warning != self._receipt_warning_seen:
            self._receipt_warning_seen = warning
            self.panReceiptWarningChanged.emit()
            self.toast.emit(warning, "warning")

    def attach_image_provider(self, provider: Any) -> None:
        self._image_provider = provider

    # ---- Runtime hooks ----
    def notify_detected_graphics_api(self, api_name: str) -> None:
        self._graphics_api_name = api_name
        self.graphicsApiNameChanged.emit()
        if "software" in api_name.lower() and self._render_tier != "safe":
            self._render_tier = "safe"
            self.renderTierChanged.emit()

    def shutdown(self) -> None:
        fb = getattr(self, "_files_bridge", None)
        if fb is not None:
            try:
                fb.shutdown()
            except Exception:
                pass
        self._pan_recovery.close()
        if self._extension:
            self._extension.close()
            self._extension = None
        self._toolbox.shutdown()
        self._subscriptions.shutdown()
        self._queue_deadline.stop()
        self._network_retries.shutdown()
        self._accounts.shutdown()
        self._accounts_epoch += 1
        self._stop_qr_polling()
        self._close_channel_window()
        self._history_debounce.stop()
        self._clipboard_watcher.set_enabled(False)
        self._checks.clear()
        self._gallery_preview.stop(close_preview=True)
        self._preview_bridge.cancel_all()
        self._share_scanner.reset()
        self._pan_open_flow.cancel()
        self._pan_settings.invalidate()
        if self._verify_proc.state() != QProcess.ProcessState.NotRunning:
            self._verify_cancelled = True
            self._verify_proc.kill()
        self._attachment_queue.shutdown()
        self._video_queue.shutdown()
        self._engine.shutdown()
        sb = getattr(self, "_smart_bridge", None)
        if sb is not None:
            sb.close()
        self._history_bridge.close()

    # ---- Backend signal handlers ----
    def _on_engine_ready(self) -> None:
        self._pan_recovery.reset()
        self._engine_online = True
        self._engine_state = "online"
        self.engineOnlineChanged.emit()
        self.engineStateChanged.emit()
        self._param_options["engineSettingsEditable"] = True
        self.paramOptionsChanged.emit()
        self._refresh_engine_settings()
        self.panRefreshAccounts()
        self._engine.request("listTasks", {}, self._on_pan_list_tasks)
        self._engine.request("pendingCaptchas", {}, self._on_pending_captchas)

    def _on_engine_stopped(self, reason: str) -> None:
        self._pan_recovery.close()
        self._accounts_epoch += 1
        self._accounts_map.clear()
        self.panAccountsChanged.emit()
        self._engine_online = False
        self._pan_settings.invalidate()
        self._pan_open_flow.cancel()
        # The next start must launch with the current pan lane directory.
        self._pan_dirs.sync_engine(self._engine)
        self._pan_open_status = ""
        self._pan_open_in_progress = False
        self._pan_pending_open = {}
        if self._busy_operation == "opening":
            self._busy_operation = ""
            self.busyOperationChanged.emit()
        self.panConfirmChanged.emit()
        if self._pan_auth_open and self._pan_auth_mode == "qr":
            self._close_pan_auth_state()
        self._engine_state = "stopped"
        # Keep the last known byte count, but don't sample stale throughput as live traffic.
        disconnected = False
        for tid, task in self._pan_tasks_raw.items():
            if task.get("status") == "running":
                task.update(speed=0, phase="网盘引擎已断开，等待重新连接")
                self._waveforms.pop(f"pan:{tid}", None)
                self._waveform_peaks.pop(f"pan:{tid}", None)
                self._queue_model.invalidate_speed_sample(f"pan:{tid}")
                disconnected = True
        if disconnected:
            self._rebuild_queue_model()
        self.engineOnlineChanged.emit()
        self.engineStateChanged.emit()
        self._param_options["engineSettingsEditable"] = False
        self.paramOptionsChanged.emit()
        if reason:
            self.toast.emit(reason, "error")

    def _on_pan_list_tasks(self, result, error) -> None:
        tasks = result.get("tasks") if isinstance(result, dict) else result
        if error or not isinstance(tasks, list):
            return
        for task in tasks:
            if isinstance(task, dict) and task.get("id"):
                self._pan_tasks_raw[str(task["id"])] = dict(task)
                if task.get("status") == "running":
                    self._record_waveform("pan:" + str(task["id"]), float(task.get("speed") or 0))
        self._rebuild_queue_model()
        self._history_bridge.backfill(self._pan_tasks_raw.values())

    def _on_engine_event(self, event: str, data) -> None:
        if event == "storageError":
            # Engine storage detail may contain local paths; show the fixed message.
            from ..storage import PAN_STORAGE_ERROR
            self.toast.emit(PAN_STORAGE_ERROR, "error")
            return
        if event == "captcha" and isinstance(data, dict):
            self._enqueue_captcha(data)
            return
        if event == "tasks" and isinstance(data, dict):
            for t in data.get("updated", []):
                if isinstance(t, dict) and t.get("id"):
                    tid = str(t["id"])
                    self._pan_tasks_raw[tid] = dict(t)
                    self._pan_recovery.observe(tid, t)
                    if t.get("status") == "running":
                        self._record_waveform(f"pan:{tid}", float(t.get("speed") or 0.0))
                    elif t.get("status") in {"completed", "failed", "cancelled", "paused"}:
                        self._waveforms.pop(f"pan:{tid}", None)
                    self._history_bridge.observe(t)
            for rid in data.get("removed", []):
                rid_s = str(rid)
                self._pan_tasks_raw.pop(rid_s, None)
                self._pan_recovery.observe(rid_s, {})
                self._waveforms.pop(f"pan:{rid_s}", None)
            self._rebuild_queue_model()
            return
        if event == "progress" and isinstance(data, dict):
            changed = False
            for item in data.get("items", []):
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                tid = str(item["id"])
                cur = self._pan_tasks_raw.get(tid)
                if cur and cur.get("status") == "running":
                    cur.update(item)
                    self._record_waveform(f"pan:{tid}", float(cur.get("speed") or 0.0))
                    changed = True
            if changed:
                self._rebuild_queue_model()

    def _on_video_task_changed(self, task: dict) -> None:
        if isinstance(task, dict) and task.get("id"):
            tid = str(task["id"])
            self._network_retries.observe(task)
            previous = self._video_tasks_live.get(tid, {})
            if (task.get("status") == previous.get("status") == "running"
                    and task.get("limitKiB") != previous.get("limitKiB") and "transfer" not in task):
                task = dict(task, transfer=previous.get("transfer"), transport=previous.get("transport"))
            self._video_tasks_live[tid] = dict(task)
            transfer = task.get("transfer")
            speed = float(transfer.get("speed") or 0.0) if isinstance(transfer, dict) else 0.0
            if task.get("status") == "running":
                self._record_waveform(f"video:{tid}", speed)
            elif task.get("status") in {"completed", "failed", "cancelled", "paused"}:
                self._waveforms.pop(f"video:{tid}", None)
            if task.get("status") == "completed":
                self._history_bridge.observe(task, "video")
        if not self._batch_active:
            self._rebuild_queue_model()

    def _on_video_task_removed(self, task_id: str) -> None:
        tid = str(task_id)
        self._video_tasks_live.pop(tid, None)
        self._waveforms.pop(f"video:{tid}", None)
        if tid in self._network_retries.plans:
            self._network_retries.plans.pop(tid, None)
            self._network_retries._arm()
        if not self._batch_active:
            self._rebuild_queue_model()

    def _on_history_failed(self, msg: str) -> None:
        self._history_error = msg
        self.historyErrorChanged.emit()
        self.toast.emit(msg, "error")

    def _expire_queue_rates(self):
        # A silent engine must not keep contributing its last positive rate.
        now = time.monotonic()
        expired = False
        for key, stamp in list(self._last_speed.items()):
            if now - stamp < 6:
                continue
            self._last_speed.pop(key)
            engine, tid = key.split(":", 1)
            task = (self._video_tasks_live if engine == "video" else self._pan_tasks_raw).get(tid)
            if not task or task.get("status") != "running":
                continue
            if engine == "video":
                task["transfer"] = dict(task.get("transfer") or {}, speed=0)
                task["transfer"].pop("eta", None)
            else:
                task["speed"] = 0
            self._waveforms.pop(key, None)
            self._waveform_peaks.pop(key, None)
            self._queue_model.invalidate_speed_sample(key)
            expired = True
        if expired:
            self._rebuild_queue_model()

    def _record_waveform(self, task_key: str, speed_bps: float) -> None:
        if speed_bps > 0:
            self._last_speed[task_key] = time.monotonic()
        else:
            self._last_speed.pop(task_key, None)
        if speed_bps <= 0:
            return
        peak = max(self._waveform_peaks.get(task_key, 1024.0 * 512.0), speed_bps)
        self._waveform_peaks[task_key] = peak
        norm = max(0.0, min(1.0, speed_bps / peak))
        buf = self._waveforms.setdefault(task_key, [])
        buf.append(round(norm, 3))
        if len(buf) > 64:
            del buf[0 : len(buf) - 64]

    def _normalize_real_task(self, raw: dict[str, Any], engine_name: str) -> dict[str, Any]:
        tid = str(raw.get("id", ""))
        prov = str(raw.get("provider", "video" if engine_name == "video" else "baidu"))
        task_key = f"{engine_name}:{tid}"
        status = str(raw.get("status", "queued"))
        stage_hold = status == "paused" and raw.get("stageHold") is True
        ratio = progress_ratio(raw)
        progress = -1.0 if ratio is None else float(ratio)
        pt = download_queue.progress_text(raw)
        tt = download_queue.transfer_text(raw)
        rec = download_queue.recovery_text(raw) if engine_name == "video" else ""
        if stage_hold:
            # Display-only correction: a stage-hold item keeps its verified
            # staged product.  Never promise a fresh download here; recover_stage()
            # still owns the actual data-protection decision.
            rec = "暂存成品已保留，未重新下载；请核查现场后决定继续或换目录。"
        hint, diag = failure_help.failure_help(raw)
        raw_err = raw.get("error")
        err_msg = ""
        if isinstance(raw_err, dict):
            err_msg = str(raw_err.get("message") or "")
        elif isinstance(raw_err, str):
            err_msg = raw_err
        if status == "failed" and engine_name != "video":
            err_msg = pan_engine.error_text(err_msg, "网盘下载失败，请检查登录或链接状态。", provider=prov, retry_at=raw.get("retryAt", 0))
        elif status == "failed" and engine_name == "video":
            # Video worker errors are fixed text today, but route them through
            # the same redaction as preview errors so a private URL can never
            # reach the queue row, copy action or diagnostic text.
            err_msg = self._redact_private_text(err_msg, task_key)

        speed = 0.0
        dl_bytes = -1
        total_bytes = -1
        total_est = False
        eta_s = -1
        if engine_name == "video":
            tr = raw.get("transfer") if isinstance(raw.get("transfer"), dict) else {}
            if status == "running":
                speed = float(tr.get("speed") or 0.0)
            if isinstance(tr.get("downloaded_bytes"), (int, float)):
                dl_bytes = int(tr["downloaded_bytes"])
            if isinstance(tr.get("total_bytes"), (int, float)):
                total_bytes = int(tr["total_bytes"])
            elif isinstance(tr.get("total_bytes_estimate"), (int, float)):
                total_bytes = int(tr["total_bytes_estimate"])
                total_est = True
            if isinstance(tr.get("eta"), (int, float)):
                eta_s = int(tr["eta"])
        else:
            if status == "running":
                speed = float(raw.get("speed") or 0.0)
            if isinstance(raw.get("downloaded"), (int, float)) and raw["downloaded"] >= 0:
                dl_bytes = int(raw["downloaded"])
            if isinstance(raw.get("size"), (int, float)) and raw["size"] >= 0:
                total_bytes = int(raw["size"])

        resumable = bool(raw.get("operation") == "download_web_media" or raw.get("dashReady"))
        can_pause = (status == "queued") or (status == "running" and (engine_name == "pan" or resumable))
        can_resume = status in {"paused", "failed"}
        can_cancel = engine_name == "video" and (
            status in {"queued", "running"} or (resumable and status in {"paused", "failed"})
        )
        can_retry = status in {"failed", "cancelled", "paused", "completed"}
        can_prio = (engine_name == "video") and status in {"queued", "paused", "failed"}
        can_remove = (engine_name == "video") and status == "completed"
        can_retry_dir = (engine_name == "video") and status == "failed"
        media = raw.get("media") if isinstance(raw.get("media"), dict) else {}
        retry_at = raw.get("retryAt") or 0
        try:
            retry_ms = int(float(retry_at) * (1000 if 0 < float(retry_at) < 1e12 else 1))
        except (TypeError, ValueError):
            retry_ms = 0
        activity_ms = 0
        for time_key in ("completedAtMs", "updatedAtMs", "finishedAtMs", "queuedAtMs", "addedAtMs"):
            value = raw.get(time_key)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
                activity_ms = int(value if value >= 1e12 else value * 1000)
                break

        phase = str(raw.get("phase") or "")
        status_text = err_msg if (status == "failed" and err_msg) else (phase or download_queue.STATUSES.get(status, status))
        category, _ = failure_help.classify(raw)

        recovery = ""
        if status in {"failed", "paused", "cancelled"}:
            if engine_name == "video":
                code = channels.code(raw.get("url")) if raw.get("operation", "download") == "download" else None
                if ((raw.get("site_video") and (status == "failed" or tid not in self._video_queue.site_sources))
                        or (code and (status == "failed" or code not in self._video_queue.channel_sources))):
                    recovery = "authorize"
                    hint = ("请在元宝窗口核对当前分享，单独确认授权。" if code
                            else "请在网页辅助中核对作品，继续原任务。")
                    if status == "failed" and category == "未分类":
                        category = "视频号授权" if code else "网页辅助"
                elif network_retry.needs_repaste(self._video_queue, raw):
                    recovery = "repaste"
                    can_retry_dir = False
                    rec = hint = "临时链接未保留，请重新粘贴完整链接并确认下载。"
                    category, diag = "需要完整链接", ""
                elif status == "failed" and category in ("存储空间", "写入受限"):
                    recovery = "directory"
                elif (status == "failed" and category in {"画质不可用", "资源失效"}
                      and raw.get("url") and not raw.get("authRequired")
                      and raw.get("operation", "download") == "download"):
                    recovery = "reparse"
            if engine_name == "pan" and status == "failed" and retry_ms > time.time() * 1000:
                recovery = "scheduled"
                hint = "已安排自动重试"
            elif (status == "failed" and category in failure_help.ACCOUNT_ERRORS
                  and ((engine_name == "pan" and prov in {"baidu", "quark", "pan123", "telegram"})
                       or (engine_name == "video" and self._accounts.videoPlatform(raw.get("url")))) and not recovery):
                recovery = "account"
            if engine_name == "video" and not recovery and category in failure_help.MANUAL_ERRORS:
                recovery = "manual"
        attempt = 0
        if engine_name == "video" and tid in self._network_retries.plans:
            attempt, due = self._network_retries.plans[tid]
            if due is not None:
                recovery = "waiting"
                retry_ms = int((time.time() + max(0, due - time.monotonic())) * 1000)
        transport = ""
        if engine_name == "video" and status == "running":
            transport = str(raw.get("transport") or "")
            rate = self._video_queue.effective_rate(tid)
            if rate:
                label = f"{rate / 1048576:.2f} MiB/s" if rate >= 1048576 else f"{rate / 1024:g} KiB/s"
                transport = "  ·  ".join(filter(None, (transport, "当前分配上限 " + label)))
        return {
            "taskKey": task_key,
            "autoAttempt": attempt,
            "transportText": transport,
            "limitKiB": raw.get("limitKiB", 0) if engine_name == "video" else 0,
            "canLimit": (engine_name == "video" and status in {"queued", "running", "paused", "failed"}
                         and raw.get("operation", "download") in {"download", "download_web_media"}),
            "canAutoRetry": engine_name == "video" and self._network_retries.can_retry(raw),
            "recoveryAction": recovery,
            "taskId": tid,
            "engine": engine_name,
            "provider": prov,
            "name": str(raw.get("name") or tid),
            "status": status,
            "phase": phase,
            "statusText": status_text,
            "progress": progress,
            "progressText": pt,
            "downloadedBytes": dl_bytes,
            "totalBytes": total_bytes,
            "totalEstimated": total_est,
            "speedBytesPerSec": speed,
            "etaSeconds": eta_s,
            "transferText": tt,
            "quality": str(task_quality(raw) or ""),
            "operation": str(raw.get("operation", "download")),
            "saveDir": str(raw.get("saveDir", "")),
            "filePath": str(raw.get("filePath", "")),
            "resumable": resumable,
            "priority": int(raw.get("priority", 0) or 0),
            "verified": bool(raw.get("verified", False)),
            "skipped": bool(raw.get("skipped", False) or status == "skipped"),
            "errorText": err_msg if status == "failed" else "",
            "errorCategory": category if status == "failed" else "",
            "errorHint": hint if status == "failed" else ("暂存已保留，未重新下载" if stage_hold else ""),
            "diagnosticText": diag if status == "failed" else "",
            "recoveryText": rec,
            "stageHold": stage_hold,
            "activityAtMs": activity_ms,
            "retryAtMs": retry_ms,
            "chunkMap": [],  # Honest empty until per-chunk events wired (open point #5)
            "waveform": list(self._waveforms.get(task_key, [])) if status == "running" else [],
            "stages": stages_from_task(raw),
            "mediaHeight": int(media.get("height", -1)) if isinstance(media.get("height"), int) else -1,
            "mediaCodec": str(media.get("codec", "")),
            "mediaFps": int(media.get("fps", -1)) if isinstance(media.get("fps"), int) else -1,
            "dynamicRange": str(media.get("dynamic", "")),
            "canPause": can_pause,
            "canResume": can_resume,
            "canCancel": can_cancel,
            "canRetry": can_retry,
            "canPrioritize": can_prio,
            "canRemoveCompleted": can_remove,
            "canRetryInDirectory": can_retry_dir,
            "canOpenLocation": bool(raw.get("filePath") or raw.get("saveDir")),
            "focused": task_key == self._selected_task_key,
            "updatedAtMs": int(time.time() * 1000),
        }

    def _rebuild_queue_model(self) -> None:
        merged: list[dict[str, Any]] = []
        seen_video: set[str] = set()
        for tid, task in reversed(list(self._video_queue.tasks.items())):
            seen_video.add(tid)
            live = self._video_tasks_live.get(tid)
            merged.append(self._normalize_real_task(live if live is not None else task, "video"))
        for tid, task in reversed(list(self._video_tasks_live.items())):
            if tid not in seen_video:
                merged.append(self._normalize_real_task(task, "video"))
        for task in reversed(list(self._pan_tasks_raw.values())):
            merged.append(self._normalize_real_task(task, "pan"))
        live = {t["taskKey"] for t in merged if t["status"] == "running"}
        for mapping in (self._waveforms, self._waveform_peaks, self._last_speed):
            for key in mapping.keys() - live:
                del mapping[key]
        due = [t["retryAtMs"] for t in merged if t["recoveryAction"] == "scheduled"]
        if due:
            self._queue_deadline.start(max(100, min(3600000, min(due) - int(time.time() * 1000) + 50)))
        else:
            self._queue_deadline.stop()
        self._queue_model.load_tasks(merged, selected_key=self._selected_task_key)
        self._sync_queue_derived()

    def _reload_history_now(self) -> None:
        store = self._history_bridge.store
        if not store:
            return
        model = self._history_model
        options, date = model.filters()
        if date:
            today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
            start = today.replace(day=1) if date == "month" else today - timedelta(days=6 if date == "week" else 0)
            options.update(since=start.astimezone(), before=(today + timedelta(days=1)).astimezone())
        try:
            count, entries = store.page(**options)
            if not entries and count:
                options["offset"] = ((count - 1) // model.page_size) * model.page_size
                count, entries = store.page(**options)
            total = store.total()
            sites = store.sites()
            _, shares = store.page(shares=True, limit=30)
        except HistoryStorageError as error:
            self._on_history_failed(str(error))
            return
        self._private_history_entries = {e.history_id: e for e in (*shares, *entries)}
        selected = self._selected_history_id
        if not any(e.history_id == selected for e in entries):
            selected = entries[0].history_id if entries else ""
        directories = {}
        posters = {r.get("historyId"): "image://stage/poster/" + r["coverKey"]
                   for r in self._parsed_model.all_entries() if r.get("coverKey") and r.get("coverState") == "ready"}
        rows: list[dict[str, Any]] = []
        for e in entries:
            files_out: list[dict[str, Any]] = []
            latest_ms = int((e.activity or e.last_parsed_at).timestamp() * 1000)
            cover = posters.get(e.history_id, "")
            for f in e.files:
                st = f.state(directories)
                sz = f.stamp[0] if f.stamp and st == "present" else -1
                if st == "present" and f.path.suffix.lower() in library.PICTURES and (
                        not cover or f.spec.get("kind") == "cover"):
                    cover = QUrl.fromLocalFile(str(f.path)).toString()
                cms = int(f.completed_at.timestamp() * 1000) if f.completed_at else latest_ms
                latest_ms = max(latest_ms, cms)
                files_out.append(
                    {
                        "taskId": f.task_id,
                        "specText": library.caption(f.spec),
                        "name": f.path.name,
                        "path": str(f.path),
                        "sizeBytes": sz,
                        "completedAtMs": cms,
                        "status": st,
                    }
                )
            rows.append(
                {
                    "historyId": e.history_id,
                    "source": e.source,
                    "title": (e.title or e.canonical_id or (e.files[0].path.name if e.files else ""))
                             + (f" · P{e.part}" if e.part else ""),
                    "coverSource": cover,
                    "site": e.site,
                    "reopenDisplay": sanitized_display_host(e.source, e.reopen_url) if e.reopen_url
                                     else "临时授权已隐藏，请重新粘贴链接",
                    "canReopen": bool(e.reopen_url),
                    "lastParsedAtMs": int(e.last_parsed_at.timestamp() * 1000) if e.last_parsed_at else 0,
                    "activityAtMs": latest_ms,
                    "files": files_out,
                }
            )
        recent = [dict(historyId=e.history_id, source=e.source, title=e.title, canReopen=bool(e.reopen_url),
                       lastParsedAtMs=int(e.last_parsed_at.timestamp() * 1000)) for e in shares]
        model.load_page(rows, total, count, sites, recent, selected)
        self.selectedHistoryId = selected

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
        preset["source"] = "source"
        preset["coverKey"] = str(entry.get("coverKey", ""))
        self._ambient_palette = enforce_ambient_palette(preset)
        self.ambientPaletteChanged.emit()

    # ---- A. Real Mixed Parsing & Enqueue ----
    def _video_entry_keys(self):
        keys = {}
        for row in self._parsed_model.all_entries():
            if row["source"] == "video":
                url = self._private_urls.get(row["entryKey"], "")
                identity = domestic_share.identity(url).get("canonicalUrl") if row.get("canonicalId") else None
                keys[identity or url] = row["entryKey"]
        return keys

    def _parse_real_text(self, text: str, *, append=False, duplicate_lines=None) -> list[dict[str, Any]]:
        results = link_input.parse_with_bt(text, duplicate_lines=duplicate_lines)
        known = set(self._video_entry_keys()) if append else set()
        out: list[dict[str, Any]] = []
        for item in results:
            self._seq += 1
            if isinstance(item, link_input.InputIssue):
                out.append(
                    {
                        "entryKey": f"e:iss-{self._seq:04d}",
                        "line": item.line,
                        "source": "invalid",
                        "displayHost": "未识别文本",
                        "title": "",
                        "subtitle": f"第 {item.line} 行已隔离",
                        "status": "issue",
                        "statusText": item.message,
                        "statusLevel": "error",
                        "issueCode": item.code,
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
                continue

            ek = f"e:lnk-{self._seq:04d}"
            src = item.source
            try:
                info = domestic_share.identity(item.url) if src == "video" else {}
            except ValueError:
                info = {"mediaType": "invalid"}
            if src == "video" and info.get("canonicalUrl", item.url) in known:
                if duplicate_lines is not None:
                    duplicate_lines.append(item.line)
                continue
            unresolved = info.get("mediaType") in {"short", "invalid"}
            stored_url = bilibili.https_page(item.url) if src == "video" else item.url
            self._private_urls[ek] = stored_url
            if item.password:
                self._private_passwords[ek] = item.password
            host = sanitized_display_host(src, stored_url)
            accent = derive_accent_role(src, stored_url)
            is_pan = src in {"baidu", "quark", "pan123", "mega", "torrent", "telegram", "pikpak"}
            hid = ""
            if src in HISTORY_SOURCES and not unresolved:
                hid = self._history_bridge.record_parsed(src, info.get("canonicalUrl", item.url), host) or ""
            pw_label = "解密密钥" if src == "mega" else ("提取码" if src in {"baidu", "quark", "pan123"} else "")
            pw_state = "provided" if item.password else "none"
            out.append(
                {
                    "entryKey": ek,
                    "line": item.line,
                    "source": src,
                    "displayHost": host,
                    "title": "微信视频号" if web_media.channels_page(item.url) else f"{SOURCE_LABELS.get(src, src)} · {host}",
                    "subtitle": "已识别提取码/密钥（仅驻留内存，不回显）" if item.password else ("打开网盘并选择文件" if is_pan else "可下载或调整下载选项"),
                    "status": "ready",
                    "statusText": "已识别分享链接，请打开网盘选择文件。" if is_pan else "链接已识别，可直接下载。",
                    "statusLevel": "success",
                    "issueCode": "",
                    "mode": "share" if is_pan else "single",
                    "cardKind": "panShare" if is_pan else "poster",
                    "coverState": "empty",
                    "coverKey": "",
                    "accentRole": accent,
                    "durationMs": -1,
                    "isLive": False,
                    "platform": host,
                    "author": "",
                    "published": "",
                    "qualities": _default_param_options(self._engine_online)["qualities"],
                    "partCount": 0,
                    "collectionCount": 0,
                    "subItems": [],
                    "passwordState": pw_state,
                    "passwordLabel": pw_label,
                    "canEnqueue": not is_pan and not unresolved,
                    "site": info.get("site", host),
                    "canonicalId": info.get("canonicalId", ""),
                    "part": info.get("part"),
                    "mediaType": info.get("mediaType", ""),
                    "permission": "unknown", "diagnostic": "", "recovery": "",
                    "canReopen": is_pan,
                    "historyId": hid,
                    "updatedAtMs": int(time.time() * 1000),
                }
            )
        return out

    @Slot(str)
    def submitMixedText(self, text: str) -> None:
        self._submit_mixed_text(text, web=False)

    @Slot(result="QVariantMap")
    def clipboardImageDraft(self) -> dict:
        """Decode only on explicit paste. Text keeps the native editor semantics."""
        clipboard = QGuiApplication.clipboard()
        mime = clipboard.mimeData() if clipboard else None
        if not mime or mime.hasText() or not mime.hasImage():
            return {}
        try:
            text, error = import_links.read_qr_links(mime.imageData())
        except (ImportError, RuntimeError, ValueError, TypeError):
            text, error = "", "无法识别二维码，请改为粘贴链接。"
        if error:
            self.toast.emit(error, "warning")
        return {"handled": True, "text": text}

    @Slot(str, result=bool)
    def submitWebText(self, text: str) -> bool:
        if not text.strip():
            self.triggerParseWeb()
            return False
        return self._submit_mixed_text(text, web=True)

    def _submit_mixed_text(self, text: str, *, web: bool) -> bool:
        duplicates = []
        parsed = self._parse_real_text(text, duplicate_lines=duplicates)
        if not parsed:
            self.toast.emit("请输入至少一条有效链接或分享文案。", "warning")
            return False
        self._reset_episode_cursor(None)
        # A replacement paste retires every prior preview and its private context.
        self._accounts.sites.close(previews_only=True)
        self._accounts.sites.entries.clear()
        self._close_channel_window(previews_only=True)
        self._checks.clear()
        self._gallery_preview.stop(close_preview=True)
        self._preview_bridge.cancel_all()
        self._check_targets.clear()
        current_keys = {row["entryKey"] for row in parsed}
        for mapping in (self._private_urls, self._private_passwords, self._private_sub_urls,
                        self._private_sub_ops, self._private_context_urls):
            for key in mapping.keys() - current_keys:
                del mapping[key]
        for store in (self._primary_media, self._focus_preferred, self._focus_covers):
            for key in store.keys() - current_keys:
                del store[key]
        first_valid = next((e["entryKey"] for e in parsed if e["status"] != "issue"), parsed[0]["entryKey"])
        self._parsed_model.load_entries(parsed, selected_key=first_valid)
        self._parsed_model.set_duplicate_lines(duplicates)
        self.activateEntry(first_valid)
        self._command_dock_expanded = False
        self.commandDockExpandedChanged.emit()
        self.navigate("entry")
        # Keyboard focus moves from the dock to the results after a submit, so
        # Up/Down/Space/Return act on the result list without a mouse click.
        self.setFocusRegion("results")
        ready_c = sum(1 for e in parsed if e["status"] == "ready")
        issue_c = sum(1 for e in parsed if e["status"] == "issue")
        if duplicates:
            summary = f"已识别 {ready_c} 条，已合并 {len(duplicates)} 条重复链接"
            if issue_c:
                summary += f"，{issue_c} 条需检查"
            self.toast.emit(summary + "。", "warning" if issue_c else "info")
        elif issue_c:
            self.toast.emit(f"已识别 {ready_c} 条，{issue_c} 条需检查。", "warning")
        if web:
            self.triggerParseWeb()
        elif self._enable_preview_jobs:
            for e in parsed:
                if e["source"] == "video" and e["status"] == "ready" and e["entryKey"] in self._private_urls:
                    self._start_entry_inspect(e["entryKey"], self._private_urls[e["entryKey"]])
        return True

    @Slot(str)
    def appendMixedText(self, text: str) -> None:
        duplicates = []
        parsed = self._parse_real_text(text, append=True, duplicate_lines=duplicates)
        self._parsed_model.set_duplicate_lines(duplicates)
        if duplicates:
            self.toast.emit(f"本次追加已跳过 {len(duplicates)} 条重复链接。", "info")
        if parsed:
            self._parsed_model.append_entries(parsed)
            first_valid = next((e["entryKey"] for e in parsed if e["status"] != "issue"), parsed[0]["entryKey"])
            self.activateEntry(first_valid)
            if self._active_route == "entry":
                self.setFocusRegion("results")
            if self._enable_preview_jobs:
                for e in parsed:
                    if e["source"] == "video" and e["status"] == "ready" and e["entryKey"] in self._private_urls:
                        self._start_entry_inspect(e["entryKey"], self._private_urls[e["entryKey"]])

    @Slot()
    def clearEntries(self) -> None:
        self._accounts.sites.close(previews_only=True)
        self._accounts.sites.entries.clear()
        self._close_channel_window(previews_only=True)
        self._checks.clear()
        self._gallery_preview.stop(close_preview=True)
        self._preview_bridge.cancel_all()
        self._parsed_model.clear()
        self._private_urls.clear()
        self._private_sub_urls.clear()
        self._private_sub_ops.clear()
        self._private_context_urls.clear()
        self._private_passwords.clear()
        self._gallery_items = []
        self._gallery_sites.clear()
        self._private_gallery_tokens.clear()
        self._private_gallery_canon.clear()
        self._gallery_preview.stop(close_preview=True)
        self._gallery_thumb_map.clear()
        self.galleryThumbsChanged.emit()
        self._media_details.clear()
        self._expand_target = None
        self._primary_media.clear()
        self._focus_preferred.clear()
        self._focus_covers.clear()
        self._check_targets.clear()
        self._selected_entry_key = ""
        self._set_episode_keyboard_key("")
        self.selectedEntryKeyChanged.emit()
        self._sync_param_options_for_entry("")
        self._update_ambient_for_entry(None)
        self.canEnqueueSelectedChanged.emit()

    @Slot()
    def triggerParseAll(self) -> None:
        self._preview_bridge.invalidate()
        started = 0
        for e in self._parsed_model.all_entries():
            if e.get("source") == "video" and e.get("status") != "issue":
                ek = str(e["entryKey"])
                raw_url = self._private_urls.get(ek, "")
                if raw_url:
                    self._start_entry_inspect(ek, raw_url)
                    started += 1
        if started:
            self.toast.emit(f"正在抓取 {started} 条视频的真实元信息与封面…", "info")
        else:
            self.toast.emit("当前无可抓取元信息的视频条目；网盘分享请点击「打开光轴网盘浏览」。", "info")

    @Slot()
    def triggerParseWeb(self) -> None:
        """Explicitly scan ordinary public pages for declared media (classic L-12).

        Only this user action routes an ordinary URL to the web-media worker;
        the default inspect/parse flow keeps its own routing.  Net-disk shares,
        short share links and dedicated gallery/collection pages are reported
        with the classic reason and never taken over by the scan.
        """
        rows = self._parsed_model.all_entries()
        if not rows:
            self.toast.emit("请先粘贴或导入至少一条网页链接。", "warning")
            return
        self._preview_bridge.invalidate()
        started = 0
        skipped: list[str] = []
        for e in rows:
            source = str(e.get("source") or "")
            if e.get("status") == "issue" or source == "invalid":
                continue
            ek = str(e["entryKey"])
            raw_url = self._private_urls.get(ek, "")
            line = e.get("line", 0)
            if source != "video":
                label = SOURCE_LABELS.get(source, source)
                skipped.append(f"第 {line} 行是{label}链接，网页识别不支持，请用“识别并解析”。")
                continue
            if not raw_url:
                continue
            problem = input_parity.web_page_problem(raw_url)
            if problem:
                skipped.append(f"第 {line} 行{problem}，请用“识别并解析”。")
                continue
            self._cancel_checks(ek)
            self._parsed_model.update_entry(
                ek,
                {"status": "parsing", "statusText": "正在识别网页媒体…", "statusLevel": "info",
                 "canEnqueue": False, "diagnostic": "", "recovery": ""},
                ["status", "statusText", "statusLevel", "canEnqueue"],
            )
            self._preview_bridge.start_inspect(ek, raw_url, force_web=True)
            started += 1
        if started:
            self.toast.emit(f"正在识别 {started} 条链接的网页媒体…", "info")
        if skipped:
            self.toast.emit("；".join(skipped), "warning")
        if not started and not skipped:
            self.toast.emit("当前没有可识别网页媒体的普通视频链接。", "info")
        self.canEnqueueSelectedChanged.emit()

    @Slot(str)
    def saveCurrentCover(self, entryKey: str) -> None:
        """Download the current video's own cover without consuming its episode selection."""
        row = self._parsed_model.get_entry(entryKey) or {}
        url = self._private_urls.get(entryKey, "")
        if (not url or row.get("source") != "video" or row.get("channelVideo")
                or row.get("status") not in {"ready", "queued"} or row.get("coverState") != "ready"):
            return
        target_url = ""
        target_title = str(row.get("title") or "当前视频")
        if row.get("episodeGroups") or row.get("mode") in {"parts", "collection"}:
            _subs, _checked, focus, focus_key = self._focus_state(entryKey, row)
            sub_urls = self._private_sub_urls.get(entryKey) or {}
            if focus is not None and not focus.get("current") and focus_key in sub_urls:
                target_url = sub_urls[focus_key]
                target_title = str(focus.get("title") or target_title)
                if _private_url(target_url) and not reopen_url_for("video", target_url):
                    return
        if not target_url:
            target_url, authorized = self._execution_url(entryKey)
            if not authorized and not reopen_url_for("video", target_url):
                return
        task = self._video_queue.enqueue(
            url=target_url, operation="download_cover", height=None, reuse_pending=True,
            directory=str(self._params["saveDirectory"]), name=target_title + " · 封面")
        if not task:
            self.toast.emit(self._video_queue.error or "封面未能加入队列，请检查保存目录。", "error")
            return
        task_key = "video:" + task["id"]
        if not task.get("already_pending"):
            self.entryEnqueued.emit(entryKey, task_key)
        self.setSelectedTask(task_key)
        self._rebuild_queue_model()
        self.toast.emit("封面任务已在队列中。" if task.get("already_pending") else "当前视频的封面已加入队列。", "info")

    @Slot(str)
    def triggerParse(self, entryKey: str) -> None:
        self._preview_bridge.invalidate()
        self.activateEntry(entryKey)
        e = self._parsed_model.get_entry(entryKey)
        raw_url = self._private_urls.get(entryKey, "")
        if not (e and e.get("source") == "video" and raw_url and e.get("status") != "issue"):
            return
        sub_urls = self._private_sub_urls.get(entryKey) or {}
        if e.get("episodeGroups") or e.get("mode") in {"parts", "collection"}:
            _subs, _checked, focus, focus_key = self._focus_state(entryKey, e)
            if focus is not None and not focus.get("current") and focus_key in sub_urls:
                # Refresh the focused episode only; never replace the primary
                # resource with another episode's metadata.
                self._cancel_checks(entryKey)
                check = f"focus:{entryKey}:{focus_key}"
                self._checks[check] = (entryKey, focus_key)
                self._check_targets[check] = (entryKey, focus_key)
                row = self._parsed_model.get_entry(entryKey) or e
                for item in row.get("subItems", []):
                    if item.get("itemKey") == focus_key:
                        item.update(qualityState="loading", diagnostic="")
                self._set_selection(entryKey, row, row.get("subItems", []))
                self._sync_param_options_for_entry(entryKey)
                self._preview_bridge.start_inspect(check, sub_urls[focus_key])
                return
        self._start_entry_inspect(entryKey, raw_url)

    def _start_entry_inspect(self, entry_key: str, raw_url: str, channel_source=None) -> None:
        self._cancel_checks(entry_key)
        raw_url = _https_bilibili_page(raw_url)
        patch = {"status": "parsing", "statusText": "正在读取视频信息…", "statusLevel": "info",
                 "diagnostic": "", "recovery": ""}
        entries = self._accounts.sites.entries
        if entries.pop(entry_key, None) or self._accounts.webSite(entry_key):
            patch.update(channelVideo=False, canEnqueue=False)
        if channel_source and not channels.code(raw_url):
            entries[entry_key] = channel_source
            patch.update(canEnqueue=False, channelVideo=True, publicDouyin=False, qualities=[],
                         statusText="正在核对网页视频…", subItems=[], mode="single", cardKind="poster")
            self._private_sub_urls.pop(entry_key, None)
            self._private_sub_ops.pop(entry_key, None)
        if channels.code(raw_url):
            patch.update(canEnqueue=False, canAuthorize=False)
            if channel_source:
                patch.update(statusText="正在向微信核对视频文件…", subItems=[], mode="single", cardKind="poster")
                self._private_sub_urls.pop(entry_key, None)
                self._private_sub_ops.pop(entry_key, None)
        if (self._parsed_model.get_entry(entry_key) or {}).get("mode") in {"parts", "collection"}:
            self._private_sub_urls.pop(entry_key, None)
            self._focus_preferred.pop(entry_key, None)
            self._focus_covers.pop(entry_key, None)
            self._primary_media.pop(entry_key, None)
            patch.update(subItems=[], episodeGroups=None, episodeTitle="", episodeGroup="",
                         partCount=0, collectionCount=0, mode="single", cardKind="poster")
        self._parsed_model.update_entry(entry_key, patch)
        self.canEnqueueSelectedChanged.emit()
        if channel_source:
            self._preview_bridge.start_inspect(entry_key, raw_url, force_single=True, channel_source=channel_source)
        else:
            self._preview_bridge.start_inspect(entry_key, raw_url)

    def _accept_target(self, key, url):
        """Reuse an existing inspection and retain first appearance and user choices."""
        if key not in self._private_urls:
            return False
        page = domestic_share.identity(url).get("canonicalUrl")
        if not page:
            return True
        owner = next((row["entryKey"] for row in self._parsed_model.all_entries()
                      if row.get("canonicalId") and
                      domestic_share.identity(self._private_urls.get(row["entryKey"], "")).get("canonicalUrl") == page), "")
        if owner and _auth_fingerprint(self._private_urls.get(owner, "")) != _auth_fingerprint(self._private_urls.get(key, "")):
            # The same public work with a different temporary authorization is
            # a separate entry: never let one authorization replace another.
            return True
        rows = self._parsed_model.all_entries()
        for other in rows:
            owner = other["entryKey"]
            if owner == key or not other.get("canonicalId"):
                continue
            if domestic_share.identity(self._private_urls.get(owner)).get("canonicalUrl") != page:
                continue
            first = next(i for i, row in enumerate(rows) if row["entryKey"] in {key, owner})
            other["line"] = rows[first]["line"]
            rows = [row for row in rows if row["entryKey"] not in {key, owner}]
            rows.insert(first, other)
            selected = owner if key == self._selected_entry_key else self._selected_entry_key
            self._private_urls.pop(key, None)
            self._parsed_model.load_entries(rows, selected_key=selected)
            if selected != self._selected_entry_key:
                self.activateEntry(selected)
            return False
        return True

    def _on_canonical_video(self, entry_key: str, url: str) -> None:
        if entry_key in self._private_urls:
            # A canonical page is only public identity; keep the pasted address
            # with its temporary authorization for the first parse and enqueue.
            if not _private_url(self._private_urls[entry_key]):
                self._private_urls[entry_key] = url
            info = domestic_share.identity(url)
            page = info.pop("canonicalUrl", None)
            prior = self._parsed_model.get_entry(entry_key) or {}
            if page and not prior.get("historyId"):
                info["historyId"] = self._history_bridge.record_parsed("video", page, info["site"]) or ""
            self._parsed_model.update_entry(entry_key, {
                **info,
                "displayHost": sanitized_display_host("video", url),
                "accentRole": derive_accent_role("video", url),
            })

    def _base_from_row(self, row: dict[str, Any]) -> dict[str, Any]:
        """Fallback primary view when a list/selection arrives before metadata."""
        return {
            "title": str(row.get("title") or "未命名视频"),
            "platform": str(row.get("platform") or ""),
            "author": str(row.get("author") or ""),
            "published": str(row.get("published") or ""),
            "durationMs": int(row["durationMs"]) if isinstance(row.get("durationMs"), int) else -1,
            "isLive": bool(row.get("isLive", False)),
            "publicDouyin": bool(row.get("publicDouyin", False)),
            "biliPublic": bool(row.get("biliPublic", False)),
            "permission": str(row.get("permission") or "unknown"),
            "diagnostic": str(row.get("diagnostic") or ""),
            "recovery": str(row.get("recovery") or ""),
            "qualityReset": bool(row.get("qualityReset", False)),
            "availableTracks": copy.deepcopy(row.get("availableTracks") or {}),
            "outputCollection": str(row.get("outputCollection") or ""),
            "outputIndex": row.get("outputIndex"),
            "audioStreams": copy.deepcopy(row.get("audioStreams") or []),
            "audioAvailable": row.get("audioAvailable", True) is not False,
            "lockedQualities": copy.deepcopy(row.get("lockedQualities") or []),
            "qualities": copy.deepcopy(row.get("qualities") or []),
            "videoAvailable": row.get("videoAvailable", True) is not False,
            "audioOnly": bool(row.get("audioOnly", False)),
            "missingMedia": bool(row.get("missingMedia", False)),
            "workId": str(row.get("workId") or ""),
            "canonicalId": str(row.get("canonicalId") or ""),
            "part": row.get("part"),
            "cid": media_parity.sanitize_cid(row.get("cid")),
            "permissionHint": str(row.get("permissionHint") or ""),
            "coverKey": str(row.get("coverKey") or ""),
            "coverState": str(row.get("coverState") or "empty"),
        }

    def _focus_state(self, entry_key: str, row: dict[str, Any]):
        subs = row.get("subItems") or []
        current_key = next((str(s.get("itemKey") or "") for s in subs if s.get("current")), "")
        focus_key = media_parity.focus_item_key(subs, current_key, self._focus_preferred.get(entry_key, ""))
        focus = next((s for s in subs if str(s.get("itemKey") or "") == focus_key), None) if focus_key else None
        checked = [s for s in subs if s.get("checked") and s.get("selectable", True)]
        return subs, checked, focus, focus_key

    def _compose_entry_view(self, entry_key: str, e: dict[str, Any], base: dict[str, Any] | None = None) -> dict[str, Any]:
        """Project the focused episode (or primary resource) onto the entry view."""
        row = e if isinstance(e, dict) else {}
        primary = dict(base) if isinstance(base, dict) else dict(
            self._primary_media.get(entry_key) or self._base_from_row(row))
        mode = str(row.get("mode") or "single")
        subs = row.get("subItems") or []
        is_episodes = bool(row.get("episodeGroups")) or (mode in {"parts", "collection"} and bool(subs))
        raw_url = self._private_urls.get(entry_key, "")
        if not is_episodes:
            view = dict(primary)
            ident = str(primary.get("workId") or row.get("workId") or "")
            view.update(
                workId=ident,
                canonicalId=str(primary.get("canonicalId") or row.get("canonicalId") or ident),
                part=primary.get("part") if primary.get("part") is not None else row.get("part"),
                cid=media_parity.sanitize_cid(primary.get("cid")) or media_parity.sanitize_cid(row.get("cid")),
                permissionHint=str(primary.get("permissionHint") or row.get("permissionHint") or ""),
                focusItemKey="", focusSummary="", focusSingle=mode == "single",
                focusPending=False, focusFailed=False, focusHint="",
            )
            return view
        subs, checked, focus, focus_key = self._focus_state(entry_key, row)
        focus_noncurrent = bool(focus is not None and not focus.get("current"))
        view = dict(primary)
        primary_ident = {
            "workId": primary.get("workId") or row.get("workId"),
            "canonicalId": primary.get("canonicalId") or row.get("canonicalId"),
            "part": primary.get("part") if primary.get("part") is not None else row.get("part"),
            "cid": primary.get("cid") or row.get("cid"),
        }
        if focus is None or not focus_noncurrent:
            cur = focus if focus is not None else next((s for s in subs if s.get("current")), None)
            title = str(primary.get("title") or (cur or {}).get("title") or row.get("title") or "")
            dur = primary.get("durationMs")
            if not (isinstance(dur, int) and dur > 0):
                item_dur = (cur or {}).get("durationMs")
                dur = item_dur if isinstance(item_dur, int) and item_dur > 0 else (
                    row.get("durationMs") if isinstance(row.get("durationMs"), int) else -1)
            p_ck = str(primary.get("coverKey") or "")
            p_cs = str(primary.get("coverState") or "empty")
            if not p_ck and cur:
                p_ck = str(cur.get("coverKey") or "")
                p_cs = str(cur.get("coverState") or p_cs)
            view.update(
                title=title,
                durationMs=dur,
                coverKey=p_ck,
                coverState=p_cs,
                qualities=quality_details.common_choices(checked),
                audioStreams=primary.get("audioStreams") or [],
                audioAvailable=primary.get("audioAvailable", True) is not False,
                availableTracks=primary.get("availableTracks") or {},
                videoAvailable=primary.get("videoAvailable", True) is not False,
                audioOnly=bool(primary.get("audioOnly", False)),
                missingMedia=bool(primary.get("missingMedia", False)),
                lockedQualities=primary.get("lockedQualities") or [],
                isLive=bool(primary.get("isLive", False)),
            )
            ident = media_parity.focus_work_id(entry_key, raw_url, None, primary_ident)
            view.update(
                workId=ident["workId"] or str(row.get("workId") or ""),
                canonicalId=ident["canonicalId"] or str(row.get("canonicalId") or ident["workId"] or ""),
                part=ident["part"] if ident["part"] is not None else row.get("part"),
                cid=ident["cid"] or media_parity.sanitize_cid(row.get("cid")),
                focusHint="",
            )
        else:
            title = str(focus.get("title") or primary.get("title") or row.get("title") or "")
            dur = focus.get("durationMs")
            item_ck = str(focus.get("coverKey") or "")
            item_cs = str(focus.get("coverState") or "")
            if item_ck and item_cs == "ready":
                cover_key, cover_state = item_ck, "ready"
            elif primary.get("coverKey") and primary.get("coverState") == "ready":
                cover_key, cover_state = str(primary.get("coverKey")), "ready"
            else:
                cover_key, cover_state = (item_ck or str(primary.get("coverKey") or "")), (
                    item_cs or str(primary.get("coverState") or "empty"))
            audio = media_parity.single_audio(focus)
            q_state = str(focus.get("qualityState") or "unknown")
            if q_state == "failed":
                audio = {"available": False, "streams": [], "known": True}
            if q_state == "ready":
                heights = media_parity.positive_heights(focus.get("qualities") or [])
                video_ok = bool(heights)
                audio_only = bool(not video_ok and audio["available"])
                missing = bool(not video_ok and not audio["available"])
            elif q_state == "failed":
                video_ok, audio_only, missing = False, False, False
            else:
                video_ok, audio_only, missing = True, False, False
            view.update(
                title=title,
                durationMs=dur if isinstance(dur, int) and dur > 0 else -1,
                coverKey=cover_key,
                coverState=cover_state,
                qualities=quality_details.common_choices(checked),
                audioStreams=audio["streams"],
                audioAvailable=bool(audio["available"]),
                availableTracks=copy.deepcopy(focus.get("availableTracks") or {}),
                videoAvailable=video_ok,
                audioOnly=audio_only,
                missingMedia=missing,
                lockedQualities=copy.deepcopy(focus.get("lockedQualities") or []),
                isLive=False,
            )
            ident = media_parity.focus_work_id(entry_key, raw_url, focus, primary_ident)
            view.update(
                workId=ident["workId"],
                canonicalId=ident["canonicalId"] or ident["workId"],
                part=ident["part"],
                cid=ident["cid"],
            )
        focus_hint = str(primary.get("permissionHint") or row.get("permissionHint") or "")
        if focus_noncurrent and primary.get("biliPublic") and str(focus.get("qualityState") or "") == "ready":
            focus_hint = media_parity.bilibili_public_hint(
                media_parity.positive_heights(focus.get("qualities") or []))
        focus_pending = bool(focus_noncurrent and (
            str(focus.get("qualityState") or "unknown") in {"unknown", "loading"}
            or (str(focus.get("qualityState") or "") != "failed" and not focus.get("audioKnown"))))
        focus_failed = bool(focus_noncurrent and str(focus.get("qualityState") or "") == "failed")
        detail_hint = ""
        if focus_pending:
            detail_hint = media_parity.focus_pending_hint()
        elif focus_failed:
            detail_hint = media_parity.focus_failed_hint()
        elif focus_noncurrent and view.get("missingMedia"):
            detail_hint = media_parity.missing_media_hint()
        elif focus_noncurrent and view.get("audioOnly"):
            detail_hint = media_parity.pure_audio_hint()
        view.update(
            focusItemKey=focus_key,
            focusSummary=media_parity.focus_summary({**row, "mode": mode}, subs, focus, checked),
            focusSingle=bool(focus is not None and len(checked) == 1
                             and str(checked[0].get("itemKey") or "") == focus_key),
            focusPending=focus_pending,
            focusFailed=focus_failed,
            focusHint=detail_hint,
            permissionHint=focus_hint,
        )
        return view

    def _on_preview_metadata(self, entry_key: str, frame: dict[str, Any]) -> None:
        if entry_key in self._checks:
            self._finish_check(entry_key, frame)
            return
        e = self._parsed_model.get_entry(entry_key)
        if not e:
            return
        ck = str(frame.get("cover_key") or "")
        cached = self._preview_bridge.get_image(ck) if ck else None
        if cached is not None and self._image_provider is not None:
            self._image_provider.put_image(ck, cached)
        tracks = {}
        for raw in frame.get("subtitle_tracks") or []:
            if not isinstance(raw, dict) or not isinstance(raw.get("kind"), str):
                continue
            track = subtitle_download.normalize_track({"language": raw.get("language"), "kind": raw["kind"]})
            if track:
                tracks[f"{track['kind']}:{track['language']}"] = track
        audio_rows = [
            dict(row, mode="original_audio")
            for row in quality_details.sanitize_audio(frame.get("audio_streams"))
        ]
        audio_available = frame.get("audio_available") is not False
        if audio_available:
            audio_rows.append(dict(quality_details.mp3_stream(), mode="audio"))
        qualities_frame = frame.get("qualities") if isinstance(frame.get("qualities"), list) else None
        qualities = qualities_frame if qualities_frame is not None else list(e.get("qualities") or [])
        frame_heights = [h for h in (frame.get("heights") or [])
                         if type(h) is int and 0 < h <= 16384]
        heights = sorted(set(media_parity.positive_heights(qualities_frame or []) + frame_heights), reverse=True)
        is_live = bool(frame.get("is_live", False))
        # Real video formats, or an explicitly flagged live/audio-only resource.
        # A frame without any tier evidence (older/synthetic metadata) is treated
        # as an ordinary video; an explicit empty tier list is audio-only/missing.
        has_tier_evidence = ("heights" in frame or "video_available" in frame
                             or "video_unavailable" in frame)
        if heights or is_live or frame.get("video_available") is True:
            video_available = True
        elif has_tier_evidence or frame.get("video_unavailable") is True:
            video_available = False
        else:
            video_available = True
        ident = media_parity.work_identity(self._private_urls.get(entry_key, ""))
        cid = media_parity.sanitize_cid(frame.get("cid"))
        base: dict[str, Any] = {
            "title": str(frame.get("title") or e.get("title") or "未命名视频"),
            "platform": str(frame.get("platform") or e.get("platform") or ""),
            "author": str(frame.get("author") or ""),
            "published": str(frame.get("published") or ""),
            "durationMs": int(frame["duration_ms"]) if isinstance(frame.get("duration_ms"), int) else -1,
            "isLive": is_live,
            "publicDouyin": frame.get("douyin_share") is True,
            "biliPublic": frame.get("bili_public") is True,
            "permission": frame.get("permission", "public" if frame.get("bili_public") else "unknown"),
            "diagnostic": "", "recovery": "",
            "qualityReset": False,
            "availableTracks": tracks,
            "outputCollection": str(frame.get("collection_title") or ""),
            "outputIndex": frame.get("output_index"),
            "audioStreams": audio_rows,
            "audioAvailable": audio_available,
            "lockedQualities": quality_details.sanitize_locked(frame.get("locked_qualities")),
            "qualities": qualities,
            "videoAvailable": video_available,
            "audioOnly": bool(not video_available and audio_available),
            "workId": str(ident.get("workId") or e.get("canonicalId") or ""),
            "canonicalId": str(e.get("canonicalId") or ident.get("workId") or ""),
            "part": ident.get("part") if ident.get("part") is not None else e.get("part"),
            "cid": cid or media_parity.sanitize_cid(e.get("cid")),
            "missingMedia": False,
        }
        patch: dict[str, Any] = dict(base)
        if not video_available and not audio_available:
            base.update(status="failed", statusLevel="error", canEnqueue=False,
                        diagnostic="no_formats", recovery="retry",
                        statusText=media_parity.missing_media_hint(), missingMedia=True)
        elif not video_available:
            base.update(status="ready", statusLevel="info", canEnqueue=True,
                        statusText=media_parity.pure_audio_hint())
        else:
            base.update(status="ready", statusLevel="success",
                        statusText="视频信息已就绪，请选择画质。", canEnqueue=True)
        bili_hint = ""
        if frame.get("bili_public") is True:
            bili_hint = media_parity.bilibili_public_hint(heights)
        elif frame.get("bili_session_expired") is True:
            bili_hint = media_parity.bilibili_public_hint(heights, expired=True)
        if bili_hint and video_available:
            base["statusText"] = bili_hint
        if channels.code(self._private_urls.get(entry_key)):
            base.update(platform="微信视频号", channelVideo=True, canAuthorize=False,
                        statusText="微信网页播放版 · 临时地址仅用于本次下载")
        if entry_key in self._accounts.sites.entries:
            base.update(platform=site_media.NAMES[self._accounts.webSite(entry_key)],
                        statusText="网页播放版 · 临时地址仅用于当前作品")
        if frame.get("douyin_share") is True:
            base["platform"] = "抖音"
            # Keep the complete caption in the downloader, trim trailing hashtags on the card.
            title = re.sub(r"(?:\s*#[^\s#]+)+\s*$", "", base["title"]).strip()
            base["title"] = title or base["title"]
            base["statusText"] = "抖音公开分享版 · 带平台水印"
        base["permissionHint"] = bili_hint
        cover_state = ("ready" if cached is not None else "loading") if ck else (
            "empty" if e.get("coverState") == "loading" else e.get("coverState", "empty"))
        base["coverKey"] = ck or (e.get("coverKey", "") if not ck and e.get("coverState") == "ready" else "")
        base["coverState"] = cover_state
        # Remember the primary (pasted) resource evidence separately from a
        # focused episode so focus switches never corrupt what the primary is.
        self._primary_media[entry_key] = base
        if e.get("episodeGroups"):
            for item in e.get("subItems", []):
                if item.get("current"):
                    item.update(qualityState="ready" if qualities else ("failed" if not audio_available else "ready"),
                                qualities=qualities, permission=base["permission"],
                                audioStreams=[dict(r) for r in audio_rows if r.get("format_id")],
                                audioAvailable=audio_available, audioKnown=True,
                                availableTracks=tracks,
                                durationMs=(base["durationMs"] if base["durationMs"] > 0 else item.get("durationMs", -1)),
                                title=item.get("title") or base["title"],
                                coverKey=(ck or ""), coverState=cover_state, cid=cid or item.get("cid", ""))
        patch = self._compose_entry_view(entry_key, e, base)
        # Quality-height fallback must be explicit, never a silent downgrade.
        selected_choices = patch.get("qualities") or []
        if (entry_key == self._selected_entry_key
                and patch.get("qualities") is not None and self._params["qualityHeight"] > 0
                and self._params["qualityHeight"] not in {q.get("value") for q in selected_choices if isinstance(q, dict)}):
            self._params["qualityHeight"] = -1
            patch.update(qualityReset=True, diagnostic="quality_unavailable", recovery="auto",
                         statusText="原画质不可用，已切换为自动最佳 · " + str(patch.get("statusText") or ""),
                         statusLevel="info")
            self.paramsChanged.emit()
        if e.get("episodeGroups"):
            patch["subItems"] = e["subItems"]
            # A list can already be checked or queued when its artwork arrives.
            for field in ("status", "statusText", "statusLevel", "canEnqueue"):
                if field == "statusText" and e["status"] == "ready" and (
                        patch.get("biliPublic") or frame.get("bili_session_expired") is True or patch.get("qualityReset")
                        or patch.get("audioOnly")):
                    continue
                patch.pop(field)
        detail = dict(video_details.sanitize(frame.get("video_details")
                                            if isinstance(frame.get("video_details"), dict) else {}))
        desc = video_details.clean_description(frame.get("description"))
        if desc:
            detail["description"] = desc
        if isinstance(frame.get("view_count"), int) and 0 <= frame["view_count"] <= video_details.MAX_VIEW_COUNT:
            detail["view_count"] = frame["view_count"]
        if detail:
            self._media_details[entry_key] = detail
        self._parsed_model.update_entry(entry_key, patch, list(patch.keys()))
        if e.get("historyId") and base.get("title") and frame.get("title"):
            self._history_bridge.set_title(e["historyId"], base["title"])
        self._refresh_focus_cover(entry_key)
        if entry_key == self._selected_entry_key:
            focus_cover_key = self._focus_cover_key(entry_key)
            focus_image = self._preview_bridge.get_image(focus_cover_key) if focus_cover_key else None
            if focus_image is not None:
                self._ambient_palette = extract_cover_palette(focus_image, focus_cover_key)
                self.ambientPaletteChanged.emit()
            elif cached is not None and not focus_cover_key:
                self._ambient_palette = extract_cover_palette(cached, ck)
                self.ambientPaletteChanged.emit()
        self._sync_param_options_for_entry(entry_key)
        self.canEnqueueSelectedChanged.emit()

    def _focus_cover_key(self, entry_key: str) -> str:
        pair = self._focus_covers.get(entry_key)
        return pair[0] if pair else ""

    def _refresh_focus_cover(self, entry_key: str) -> None:
        """Point the main card cover at the focused episode when its artwork is known."""
        row = self._parsed_model.get_entry(entry_key) or {}
        subs = row.get("subItems") or []
        focus_key = str(row.get("focusItemKey") or "")
        item = next((s for s in subs if s.get("itemKey") == focus_key), None)
        primary = self._primary_media.get(entry_key, {})
        if not item or item.get("current"):
            self._focus_covers.pop(entry_key, None)
            return
        item_cover = str(item.get("coverKey") or "")
        if item_cover and item.get("coverState") == "ready" and self._preview_bridge.get_image(item_cover) is not None:
            self._focus_covers[entry_key] = (item_cover, "ready")
        else:
            previous = self._focus_covers.get(entry_key)
            if previous and previous[0] != str(primary.get("coverKey") or ""):
                self._focus_covers.pop(entry_key, None)

    def _on_preview_list(self, entry_key: str, mode: str, frame: dict[str, Any]) -> None:
        if str(entry_key).startswith("expand:") and mode == "parts":
            self._checks.pop(entry_key, None)
            self._check_targets.pop(entry_key, None)
            self._finish_expand(entry_key, frame)
            return
        e = self._parsed_model.get_entry(entry_key)
        if not e:
            return
        if mode == "gallery":
            site = str(frame.get("gallery_site") or "")
            site_mod = _GALLERY_MODULES.get(site)
            raw_items = frame.get("entries") or []
            canon = str(frame.get("canonical_url") or self._private_urls.get(entry_key, ""))
            src_url = str(frame.get("source_url") or self._private_urls.get(entry_key, ""))
            indexed = x_gallery.indexed_ref(src_url) if site == "x" else None
            if indexed:
                canon = indexed.post.canonical_url
                raw_items = [rec for rec in raw_items if isinstance(rec, dict)
                             and str(rec.get("selection", "")).startswith(f"{indexed.kind}.{indexed.position}.")]
                if len(raw_items) != 1:
                    self._on_preview_failed(entry_key, "指定媒体已变化，请核对分享链接后再试。")
                    return
            if site == "xiaohongshu":
                ctx = xiaohongshu_gallery.share_context(frame.get("context_url") or src_url)
                ref = xiaohongshu_gallery.gallery_ref(ctx)
                if ref and ref == xiaohongshu_gallery.gallery_ref(canon):
                    self._private_context_urls[entry_key] = ctx
            sub_urls: dict[str, str] = {}
            subs: list[dict[str, Any]] = []
            for idx, rec in enumerate(raw_items):
                if not isinstance(rec, dict):
                    continue
                num = int(rec.get("index") or (idx + 1))
                item_key = f"gallery:{site}:{num}"
                selection = rec.get("selection")
                item_url = ""
                if site_mod is not None and isinstance(selection, str) and selection:
                    try:
                        item_url = site_mod.selection_url(canon, selection)
                    except _gallery_errors(site_mod) + (KeyError, TypeError):
                        item_url = ""
                if item_url:
                    sub_urls[item_key] = item_url
                mk = str(rec.get("media_kind") or "image")
                if mk not in {"image", "live", "video", "audio"}:
                    mk = "image"
                subs.append(
                    {
                        "itemKey": item_key,
                        "number": num,
                        "title": str(rec.get("title") or f"第 {num} 项"),
                        "durationMs": -1,
                        "sizeBytes": -1,
                        "mediaKind": mk,
                        "animated": bool(site == "x" and mk == "video" and rec.get("animated") is True and item_url),
                        "checked": bool(item_url),
                        "selectable": bool(item_url),
                        "state": "idle" if item_url else "failed",
                        **({} if item_url else {"reason": "媒体选择无效，请重新识别作品"}),
                    }
                )
            self._private_sub_urls[entry_key] = sub_urls
            self._private_sub_ops[entry_key] = f"download_{site}_media" if site else "download"
            if site:
                self._gallery_sites[entry_key] = site
            self._private_gallery_canon[entry_key] = str(canon or "")
            self._private_gallery_tokens[entry_key] = {
                f"gallery:{site}:{int(rec.get('index') or (idx + 1))}": str(rec.get("selection") or "")
                for idx, rec in enumerate(raw_items)
                if isinstance(rec, dict) and isinstance(rec.get("selection"), str) and rec.get("selection")
            }
            invalid = sum(1 for item in subs if not item["selectable"])
            missing = frame.get("unavailable_count")
            missing = missing if type(missing) is int and 0 < missing <= 10000 else 0
            first_visual_ik = next(
                (item["itemKey"] for item in subs if item["selectable"] and item["mediaKind"] != "audio"),
                "",
            )
            gallery_platform = {
                "xiaohongshu": "小红书", "douyin": "抖音", "kuaishou": "快手",
                "instagram": "Instagram", "x": "X", "bilibili": "哔哩哔哩",
            }.get(site, "")
            patch = {
                "title": str(frame.get("title") or e.get("title") or "图文图集"),
                "mode": "gallery",
                "cardKind": "gallery",
                "platform": gallery_platform,
                "animationFormat": "gif" if any(s["animated"] for s in subs) else "",
                "partCount": 0,
                "collectionCount": len(subs),
                "subItems": subs,
                "status": "ready",
                "statusText": (
                    f"已加载图集 {len(subs)} 项，勾选后点击「下载」。"
                    if not invalid
                    else f"已加载图集 {len(subs)} 项，其中 {invalid} 项媒体选择无效，无法入队。"
                ),
                "statusLevel": "success" if not invalid and not missing else "warning",
                "canEnqueue": any(item["selectable"] for item in subs),
                "coverState": "loading" if (first_visual_ik and self._image_provider is not None) else "empty",
                "coverKey": "",
            }
            if indexed and not invalid:
                patch["statusText"] = f"仅选取分享链接指定的第 {indexed.position} 项媒体。"
            elif missing:
                patch["statusText"] = f"可下载 {len(subs)-invalid} 项，另有 {missing+invalid} 项不可用。"
            author = str(frame.get("author") or "")
            if author:
                patch["author"] = author
            self._parsed_model.update_entry(entry_key, patch, list(patch.keys()) + ["selectedCount", "selectionSummary"])
            self._sync_param_options_for_entry(entry_key)
            if (self._image_provider is not None and first_visual_ik
                    and (not self._selected_entry_key or self._selected_entry_key == entry_key)
                    and self._bind_gallery_preview(entry_key)):
                self._gallery_preview.request_cover(entry_key, first_visual_ik)
            self.canEnqueueSelectedChanged.emit()
            return

        self._private_sub_ops.pop(entry_key, None)
        if mode == "parts":
            episodes = _bili_episodes(self._private_urls.get(entry_key, ""), frame)
            if episodes:
                patch, self._private_sub_urls[entry_key] = episodes
                self._focus_preferred.pop(entry_key, None)
                self._focus_covers.pop(entry_key, None)
                self._primary_media.pop(entry_key, None)
                existing_note = str(e.get("statusText") or "")
                keep_note = (bool(e.get("biliPublic"))
                             or existing_note.startswith("未登录 B 站")
                             or existing_note.startswith("当前仅拿到公开画质"))
                list_title = str(frame.get("title") or e["title"])
                patch.update(title=list_title, status="ready",
                             statusText=(existing_note if keep_note else
                                         ("可在下方按分组选择其他期数。" if patch["collectionCount"]
                                          else "可在下方选择要下载的分 P。")),
                             statusLevel="success", canEnqueue=True, coverState="loading", coverKey="")
                self._parsed_model.update_entry(
                    entry_key, patch, list(patch) + ["selectedCount", "selectionSummary"])
                ep_patch = self._episode_patch(entry_key, patch["subItems"])
                self._parsed_model.update_entry(
                    entry_key, ep_patch, list(ep_patch) + ["selectedCount", "selectionSummary"])
                self._sync_param_options_for_entry(entry_key)
                self.canEnqueueSelectedChanged.emit()
                return
            if len(frame.get("parts") or []) < 2:
                return
        raw_items = frame.get("parts" if mode == "parts" else "entries") or []
        page = self._private_urls.get(entry_key, "")
        sub_urls: dict[str, str] = {}
        subs: list[dict[str, Any]] = []
        for idx, rec in enumerate(raw_items):
            if not isinstance(rec, dict):
                continue
            num = idx + 1 if mode == "web" else int(rec.get("page" if mode == "parts" else "index") or (idx + 1))
            item_key = f"{mode}:{num}"
            u = str(rec.get("url") or "")
            if mode == "web":
                u = web_media.normalize_media_url(u, rec.get("media_kind"), page)
                if not u or u in sub_urls.values():
                    continue
            elif mode in {"parts", "collection"}:
                try:
                    target = domestic_share.identity(u)
                except ValueError:
                    continue
                if target.get("site") != e.get("site") or target.get("mediaType") != "video":
                    continue
                u = target["canonicalUrl"]
                if u in sub_urls.values() or item_key in sub_urls:
                    continue
            if u:
                sub_urls[item_key] = u
            subs.append(
                {
                    "itemKey": item_key,
                    "number": num,
                    "title": str(rec.get("title") or f"第 {num} 项"),
                    "durationMs": int(rec["duration_ms"]) if isinstance(rec.get("duration_ms"), int) else -1,
                    "sizeBytes": int(rec["size_bytes"]) if isinstance(rec.get("size_bytes"), int) else -1,
                    "mediaKind": rec["media_kind"] if mode == "web" else "video",
                    "checked": True,
                    "selectable": bool(u),
                    "state": "idle",
                }
            )
        if mode in {"parts", "collection"} and not sub_urls:
            self._on_preview_failed(entry_key, "没有可下载的公开分集，请检查合集或粘贴单条视频链接。")
            return
        if mode == "web":
            if not subs:
                message = ("公开页没有视频地址。可在独立窗口登录元宝，确认后仅发送这条分享链接。"
                           if channels.code(page) else "公开分享页未提供视频地址，请在微信内查看。"
                           if web_media.channels_page(page) else "公开页面未提供可下载的音视频地址。")
                self._on_preview_failed(entry_key, message)
                return
            self._private_sub_ops[entry_key] = "download_web_media"
        self._private_sub_urls[entry_key] = sub_urls
        patch = {
            "title": str(frame.get("title") or e.get("title") or "多选列表"),
            **({"qualities": []} if mode == "web" else {}),
            "mode": mode,
            "cardKind": "parts" if mode == "parts" else "collection",
            "partCount": len(subs) if mode == "parts" else 0,
            "collectionCount": len(subs) if mode != "parts" else 0,
            "subItems": subs,
            "status": "ready",
            "statusText": f"已加载 {len(subs)} 项，勾选后点击「下载」。",
            "statusLevel": "success",
            "canEnqueue": bool(subs),
        }
        if mode in {"collection", "parts"}:
            self._focus_preferred.pop(entry_key, None)
            self._focus_covers.pop(entry_key, None)
            self._primary_media.pop(entry_key, None)
            self._parsed_model.update_entry(entry_key, patch, list(patch.keys()) + ["selectedCount", "selectionSummary"])
            ep_patch = self._episode_patch(entry_key, subs)
            self._parsed_model.update_entry(entry_key, ep_patch, list(ep_patch) + ["selectedCount", "selectionSummary"])
        else:
            self._parsed_model.update_entry(entry_key, patch, list(patch.keys()) + ["selectedCount", "selectionSummary"])
        self.canEnqueueSelectedChanged.emit()

    def _on_preview_cover(self, entry_key: str, cover_key: str, image: Any) -> None:
        if self._image_provider is not None and image is not None:
            self._image_provider.put_image(cover_key, image)
        if entry_key in self._check_targets:
            key, ik = self._check_targets.pop(entry_key)
            row = self._parsed_model.get_entry(key)
            if row:
                changed = False
                for item in row.get("subItems", []):
                    if item.get("itemKey") == ik:
                        item.update(coverKey=cover_key, coverState="ready")
                        changed = True
                        break
                if changed:
                    self._set_selection(key, row, row.get("subItems", []))
                    self._refresh_focus_cover(key)
                    self._sync_param_options_for_entry(key)
                    if key == self._selected_entry_key and image is not None:
                        focus_key = self._focus_cover_key(key) or cover_key
                        self._ambient_palette = extract_cover_palette(image, focus_key)
                        self.ambientPaletteChanged.emit()
                    self.coverUpdated.emit(cover_key)
                    self.canEnqueueSelectedChanged.emit()
            return
        self._parsed_model.update_entry(
            entry_key,
            {"coverKey": cover_key, "coverState": "ready"},
            ["coverKey", "coverState"],
        )
        primary = self._primary_media.get(entry_key)
        if isinstance(primary, dict):
            primary["coverKey"] = cover_key
            primary["coverState"] = "ready"
        self._sync_param_options_for_entry(entry_key)
        if entry_key == self._selected_entry_key and image is not None:
            self._ambient_palette = extract_cover_palette(image, cover_key)
            self.ambientPaletteChanged.emit()
        self.coverUpdated.emit(cover_key)

    def _on_preview_cover_failed(self, entry_key: str, cover_key: str) -> None:
        if entry_key in self._check_targets:
            key, ik = self._check_targets.pop(entry_key)
            row = self._parsed_model.get_entry(key)
            if row:
                changed = False
                for item in row.get("subItems", []):
                    if item.get("itemKey") == ik and item.get("coverState") == "loading" and (
                            not cover_key or str(item.get("coverKey") or "") == cover_key):
                        item.update(coverState="empty")
                        changed = True
                        break
                if changed:
                    self._set_selection(key, row, row.get("subItems", []))
                    self._refresh_focus_cover(key)
                    self._sync_param_options_for_entry(key)
                    self.canEnqueueSelectedChanged.emit()
            return
        e = self._parsed_model.get_entry(entry_key)
        if not e or e.get("coverState") != "loading":
            return
        if cover_key and str(e.get("coverKey") or "") != cover_key:
            return
        self._parsed_model.update_entry(entry_key, {"coverState": "empty"}, ["coverState"])
        primary = self._primary_media.get(entry_key)
        if isinstance(primary, dict) and primary.get("coverState") == "loading":
            primary["coverState"] = "empty"

    def _redact_private_text(self, text: str, entry_key: str = "") -> str:
        text = str(text or "")
        known = [self._private_urls.get(entry_key, ""), *self._private_context_urls.values()]
        for url in known:
            if url and url in text:
                text = text.replace(url, "链接已隐藏")
        def _replace(match):
            value = match.group(0)
            return "链接已隐藏" if _private_url(value) else value
        return re.sub(r"https?://[^\s<>\"']+", _replace, text)

    def _on_preview_failed(self, entry_key: str, message: str, code="unknown") -> None:
        message = self._redact_private_text(message, entry_key)
        if entry_key in self._checks or entry_key in self._check_targets:
            self._finish_check(entry_key, {}, code)
            return
        self._accounts.sites.entries.pop(entry_key, None)
        e = self._parsed_model.get_entry(entry_key)
        if not e:
            return
        if e.get("episodeGroups") and e["status"] in {"ready", "queued"}:
            self._on_preview_cover_failed(entry_key, "")
            return
        platform = self._accounts.entryPlatform(entry_key)
        if platform and code in {"login_required", "access_denied"}:
            message = ("该视频需要账号权限，请通过下方「B 站账号」扫码后重试。" if platform == "bilibili"
                       else "该视频需要账号权限，请通过下方「YouTube 会话」导入有效会话。")
        recovery = {
            "login_required": "account", "access_denied": "account", "session_expired": "account",
            "membership": "account", "redirect": "replace", "invalid_part": "replace",
            "verify": "verify", "rate_limit": "wait", "removed": "replace",
            "quality_unavailable": "auto", "no_formats": "refresh", "drm": "none",
        }.get(code, "retry")
        patch = {"status": "failed", "statusText": message, "statusLevel": "error", "canEnqueue": False,
                 "diagnostic": code, "recovery": recovery, "permission": code if recovery == "account" else "unknown"}
        if (str(e.get("title", "")).startswith("视频 · ")
                and bilibili_opus.opus_ref(self._private_urls.get(entry_key, "")) is not None):
            patch["title"] = "B 站图文"
        site = self._accounts.webSite(entry_key)
        if site and not e.get("subItems"):
            patch.update(channelVideo=False, platform=site_media.NAMES[site])
            if str(e.get("title", "")).startswith("视频 · "):
                patch["title"] = site_media.NAMES[site] + "作品"
            if code == "unknown" and not message:
                patch["statusText"] = "公开解析未成功。请核对分享链接，或用「网页辅助」打开作品。"
        if channels.code(self._private_urls.get(entry_key)):
            patch.update(canAuthorize=True, statusLevel="info")
        roles = list(patch)
        if e.get("coverState") != "ready" and (e.get("coverKey") or e.get("coverState") == "loading"):
            patch["coverState"] = "error"
            roles.append("coverState")
        self._parsed_model.update_entry(entry_key, patch, roles)
        self.canEnqueueSelectedChanged.emit()

    def _close_channel_window(self, previews_only=False):
        proc = self._channel_window
        if proc is None or (previews_only and proc.property("queueTask")):
            return
        self._channel_window = None
        proc.kill()
        proc.waitForFinished(1500)
        proc.deleteLater()

    @Slot(str)
    def authorizeChannels(self, entryKey: str) -> None:
        row = self._parsed_model.get_entry(entryKey)
        if row and row.get("canAuthorize") and row["status"] == "failed":
            self._open_channel_window(self._private_urls.get(entryKey), entryKey)

    def _open_channel_window(self, url, entry_key="", task_id=""):
        code = channels.code(url)
        if not code:
            return
        if self._channel_window is not None:
            self.toast.emit("请先完成已打开的视频号授权。", "warning")
            return
        if not channels.HELPER.is_file():
            self.toast.emit("此版本缺少视频号登录窗口，请使用含登录组件的 Windows 版。", "warning")
            return
        proc = QProcess(self)
        self._channel_window = proc
        proc.setProperty("queueTask", task_id)
        if entry_key:
            self._parsed_model.update_entry(entry_key, dict(status="parsing", canAuthorize=False,
                statusText="等待在元宝窗口中确认…", statusLevel="info", canEnqueue=False))

        def started():
            proc.write((code + "\n").encode("ascii"))
            proc.closeWriteChannel()

        def finished(exit_code, *args):
            if proc is not self._channel_window:
                return
            self._channel_window = None
            result = bytes(proc.readAllStandardOutput())
            proc.deleteLater()
            self._channel_result(code, entry_key, task_id, exit_code, result)

        proc.started.connect(started)
        proc.finished.connect(finished)
        proc.errorOccurred.connect(lambda err: finished(3) if err == QProcess.ProcessError.FailedToStart else None)
        proc.start(str(channels.HELPER), [])

    def _channel_result(self, code, entry_key, task_id, exit_code, result):
        url = channels.locator(code)
        if entry_key and code != channels.code(self._private_urls.get(entry_key)):
            return
        if task_id and code != channels.code(self._video_queue.tasks.get(task_id, {}).get("url")):
            return
        try:
            data = channels.clean(url, json.loads(result)) if exit_code == 0 and len(result) <= 131072 else None
        except (ValueError, RecursionError):
            data = None
        if not data:
            message = {1: "已取消元宝授权，可重新打开登录窗口。",
                       3: "登录窗口无法启动，请检查 Microsoft Edge WebView2 运行时。"}.get(exit_code, channels.UNAVAILABLE)
            if entry_key:
                self._on_preview_failed(entry_key, message)
            else:
                self.toast.emit(message, "warning")
            return
        self._video_queue.channel_sources[code] = data
        if task_id:
            self._video_queue.retry(task_id)
        else:
            self._private_urls[entry_key] = url
            self._start_entry_inspect(entry_key, url, channel_source=data)

    @Slot(str)
    def openChannelsShare(self, entryKey: str) -> None:
        url = self._private_urls.get(entryKey, "")
        if not web_media.channels_page(url):
            return
        share_id = web_media.channels_share_id(url)
        target = QUrl(f"https://weixin.qq.com/sph/{share_id}" if share_id else url)
        if target.host() not in {"weixin.qq.com", "channels.weixin.qq.com"} or not QDesktopServices.openUrl(target):
            self.toast.emit("无法打开分享页，请在微信中查看。", "warning")

    @Slot(str)
    def retryEntry(self, entryKey: str) -> None:
        self.triggerParse(entryKey)

    @Slot()
    def cancelParsing(self) -> None:
        self._accounts.sites.close(previews_only=True)
        self._close_channel_window(previews_only=True)
        self._checks.clear()
        self._gallery_preview.stop(close_preview=True)
        self._preview_bridge.cancel_all()
        self._check_targets.clear()
        for e in self._parsed_model.all_entries():
            if e.get("mode") in {"parts", "collection"}:
                self._set_selection(e["entryKey"], e, e["subItems"])
            if e.get("mediaType") == "short" and e["status"] == "parsing":
                self._on_preview_failed(e["entryKey"], "已取消展开，请重新解析。", "cancelled")
                continue
            if e.get("episodeGroups") and e.get("coverState") == "loading":
                self._on_preview_cover_failed(e["entryKey"], "")
            if e.get("status") == "parsing":
                if e["entryKey"] in self._accounts.sites.entries:
                    self._on_preview_failed(e["entryKey"], "已取消读取网页视频。")
                    continue
                if channels.code(self._private_urls.get(e["entryKey"])):
                    self._on_preview_failed(e["entryKey"], "已取消读取视频号分享。")
                    continue
                self._parsed_model.update_entry(
                    str(e["entryKey"]),
                    {"status": "ready", "statusText": "已取消读取，可直接下载。", "statusLevel": "info"},
                    ["status", "statusText", "statusLevel"],
                )
        self.canEnqueueSelectedChanged.emit()
        self.toast.emit("已取消读取。", "info")

    def _sync_param_options_for_entry(self, entry_key: str) -> None:
        if entry_key != self._selected_entry_key:
            return
        raw_url = self._private_urls.get(entry_key, "")
        entry = self._parsed_model.activeEntry
        if entry.get("entryKey") != entry_key:
            entry = self._parsed_model.get_entry(entry_key)
        current = entry or {}
        mode = str(current.get("mode") or "")
        selected = [s for s in current.get("subItems", []) if s.get("checked") and s.get("selectable", True)]
        single = mode == "single" or (mode in {"parts", "collection"} and len(selected) == 1)
        tracks = current.get("availableTracks") or {} if single else {}
        if not isinstance(tracks, dict):
            tracks = {}
        self._param_options["subtitleTracks"] = [
            {"value": key, "label": attachment_parity.format_track_label(t["language"], t["kind"])}
            for key, t in tracks.items()
        ]
        duration = current.get("durationMs", -1)
        duration = duration if isinstance(duration, int) else -1
        video_ok = current.get("videoAvailable", True) is not False and not bool(current.get("audioOnly"))
        video_reason = (
            "当前作品没有可用的视频档位" if current.get("missingMedia")
            else "当前作品仅提供音频，没有可用视频档位" if current.get("audioOnly")
            else "当前作品没有可用的视频档位"
        )
        clip_ok = bool(single and video_ok and duration > 0 and not current.get("isLive"))
        self._param_options.update(clipUsable=clip_ok, durationMs=duration)
        try:
            bili_video = bilibili.video_ref(raw_url) is not None
        except bilibili.PartError:
            bili_video = False
        audio_ok = bool(current.get("audioAvailable", True))
        checks = {
            "video": (video_ok, video_reason),
            "subtitle": (bool(single and video_ok and tracks),
                         video_reason if not video_ok else
                         ("当前视频没有可用字幕" if single else "请只勾选当前视频")),
            "clip": (clip_ok, video_reason if not video_ok else
                     ("需要已知时长的点播视频" if single else "请只勾选当前视频")),
            "danmaku": (bool(bili_video and single and video_ok),
                        video_reason if not video_ok else
                        ("仅限 B 站视频" if not bili_video else "请只勾选当前视频")),
            "audio": (audio_ok, "当前视频没有可用音轨"),
            "original_audio": (audio_ok, "当前视频没有可用音轨"),
        }
        is_single = bool(entry and entry.get("mode") not in {"parts", "collection", "gallery", "share", "web"})
        comments_ok = bool(raw_url and is_single and comment_export.supported(raw_url))
        # Timed live capture needs both a supported live URL and worker-confirmed
        # real live metadata (is_live=True is only emitted after stream choices
        # succeeded); a domain-like URL or an unsupported site must stay off.
        live_site_ok = bool(raw_url and live_capture.site(raw_url))
        live_ok = bool(live_site_ok and entry and entry.get("isLive") is True)
        live_reason = "" if live_ok else (
            "仅限 B 站/YouTube/Twitch 直播" if not live_site_ok else "等待真实直播元信息确认"
        )
        is_live = live_ok
        modes = []
        for m in _default_param_options()["outputModes"]:
            mk = m.get("key")
            if current.get("channelVideo") and mk != "video":
                modes.append(dict(m, enabled=False, reason="网页播放版仅支持视频成品"))
            elif mk in checks:
                ok, reason = checks[mk]
                modes.append(dict(m, enabled=ok, reason="" if ok else reason))
            elif mk == "comments":
                modes.append({"key": mk, "label": m["label"], "enabled": comments_ok,
                              "reason": "" if comments_ok else "仅限 B 站或 YouTube 单视频"})
            elif mk == "live":
                modes.append({"key": mk, "label": m["label"], "enabled": live_ok, "reason": live_reason})
            else:
                modes.append(dict(m))
        self._param_options["outputModes"] = modes
        self._param_options["isLive"] = is_live
        try:
            self._param_options["attachments"] = attachment_parity.attachment_options(
                current, self._params, url=raw_url,
                sub_urls=self._private_sub_urls.get(entry_key),
                directory=str(self._params.get("saveDirectory") or ""))
        except Exception:
            self._param_options["attachments"] = {}
        old = self._params.copy()
        if self._params["subtitleTrack"] not in tracks:
            self._params["subtitleTrack"] = next(iter(tracks), "")
        modes_by_key = {str(m["key"]): m for m in modes}
        active = modes_by_key.get(str(self._params["outputMode"]))
        if active is not None and not active.get("enabled"):
            enabled = {k: bool(m.get("enabled")) for k, m in modes_by_key.items()}
            new_mode = media_parity.fallback_mode(enabled, prefer=self._default_output_pref)
            old_mode = str(self._params["outputMode"])
            if new_mode != old_mode:
                self._params["outputMode"] = new_mode
                if old_mode not in {"", "video"} and enabled.get(new_mode):
                    label = str(modes_by_key.get(new_mode, {}).get("label") or new_mode)
                    reason = str(active.get("reason") or "已禁用")
                    self.toast.emit(f"当前输出模式不可用（{reason}），已切换为{label}。", "warning")
        # The selected audio stream belongs to the active entry: keep it only
        # while it is still an actual stream of that entry.
        if self._params["audioFormatId"]:
            available_ids = {
                str(r.get("format_id") or "")
                for r in (current.get("audioStreams") or [])
                if isinstance(r, dict) and str(r.get("format_id") or "")
            }
            if not audio_ok or ("audioStreams" in current and self._params["audioFormatId"] not in available_ids):
                self._params["audioFormatId"] = ""
        if old != self._params or self._params["outputMode"] == "clip":
            self.paramsChanged.emit()
        self.paramOptionsChanged.emit()
        self._refresh_batch_preview()

    @Slot(str)
    def activateEntry(self, entryKey: str) -> None:
        e = self._parsed_model.get_entry(entryKey)
        if entryKey != self._selected_entry_key:
            self._params.update(clipStart="", clipEnd="", subtitleTrack="", qualityHeight=-1,
                                audioFormatId="")
            # Explicit default preference wins; a temporary audio/clip mode
            # selected for the previous link must never leak to the next one.
            self._params["outputMode"] = self._default_output_pref
            self._param_options.pop("details", None)
            self.paramsChanged.emit()
        self._selected_entry_key = entryKey if e else ""
        self._parsed_model.set_active_key(self._selected_entry_key)
        self._reset_episode_cursor(e)
        self._sync_episode_model(self._selected_entry_key, self._parsed_model.raw_entry(self._selected_entry_key), reset=True)
        self.backfillHintChanged.emit()
        if self._episode_undo and self._episode_undo.get("entryKey") != self._selected_entry_key:
            self._clear_episode_undo()
        if self._output_confirm_open and entryKey != self._output_confirm_entry_key:
            self.closeOutputConfirmation()
        if entryKey != self._selected_entry_key:
            self._gallery_preview.stop(close_preview=True)
            self._gallery_thumb_map = {}
            self.galleryThumbsChanged.emit()
        self.selectedEntryKeyChanged.emit()
        self._update_ambient_for_entry(e)
        self._sync_param_options_for_entry(self._selected_entry_key)
        self.canEnqueueSelectedChanged.emit()

    def authorization_changed(self, platform):
        """Discard prior evidence even when replacing a valid session with another."""
        self._auth_generation += 1
        self._preview_bridge.invalidate()
        for row in self._parsed_model.all_entries():
            key = row["entryKey"]
            if (row.get("site") != platform and self._accounts.entryPlatform(key) != platform
                    and self._accounts.webSite(key) != platform):
                continue
            self._cancel_checks(key)
            self._preview_bridge.cancel_entry(key)
            patch = dict(qualities=[], availableTracks={}, permission="unknown", biliPublic=False,
                         diagnostic="auth_changed", recovery="refresh")
            if row.get("mode") in {"parts", "collection"}:
                for item in row["subItems"]:
                    item.update(qualityState="unknown", qualities=[], permission="unknown")
                patch.update(self._episode_patch(key, row["subItems"]))
            if row["status"] != "queued":
                patch.update(status="failed", statusLevel="info", canEnqueue=False,
                             statusText="账号状态已变化，请重新读取画质。")
            self._parsed_model.update_entry(key, patch)
            self._sync_param_options_for_entry(key)
        self.canEnqueueSelectedChanged.emit()
        if self._output_confirm_open:
            self.refreshOutputConfirmation("账号状态已变化，请重新核对预览。")

    def _cancel_checks(self, key, keep=()):
        for check, (owner, item) in list(self._checks.items()):
            if key == owner and item not in keep:
                del self._checks[check]
                self._check_targets.pop(check, None)
                self._preview_bridge.cancel_entry(check)
        for check, (owner, item) in list(self._check_targets.items()):
            if key == owner and item not in keep:
                self._check_targets.pop(check, None)
                if check not in self._checks:
                    self._preview_bridge.cancel_entry(check)

    def _episode_patch(self, key, subs, row=None):
        selected = [s for s in subs if s.get("checked") and s.get("selectable", True)]
        wanted = {s["itemKey"] for s in selected}
        self._cancel_checks(key, wanted)
        active = set(self._checks.values())
        for s in subs:
            s.setdefault("qualityState", "unknown")
            if s["qualityState"] == "loading" and (key, s["itemKey"]) not in active:
                s["qualityState"] = "unknown"
        if row is None:
            row = self._parsed_model.get_entry(key) or {}
        row_for_view = dict(row)
        row_for_view["subItems"] = subs
        view = self._compose_entry_view(key, row_for_view, self._primary_media.get(key))
        projection = {k: view[k] for k in _EPISODE_VIEW_KEYS if k in view}
        choices = projection.get("qualities")
        if not isinstance(choices, list):
            choices = quality_details.common_choices(selected)
        projection["qualities"] = choices
        patch = {"subItems": subs, **projection}
        if (selected and key == self._selected_entry_key and self._params["qualityHeight"] > 0
                and self._params["qualityHeight"] not in {
                q["value"] for q in choices if isinstance(q, dict)}):
            self._params["qualityHeight"] = -1
            patch.update(qualityReset=True, diagnostic="quality_unavailable", recovery="auto",
                         statusText="所选分集没有共同的原画质，已切换为逐集自动最佳。")
            self.paramsChanged.emit()
        return patch

    def _set_selection(self, key, row, subs, *, quiet: bool = False):
        prev_focus = (row.get("focusItemKey"), row.get("title"), row.get("durationMs"), row.get("coverKey"))
        patch = (self._episode_patch(key, subs, row) if row["mode"] in {"collection", "parts"}
                 else {"subItems": subs})
        roles = [*patch, "selectedCount", "selectionSummary"]
        new_focus = (
            patch.get("focusItemKey", row.get("focusItemKey")),
            patch.get("title", row.get("title")),
            patch.get("durationMs", row.get("durationMs")),
            patch.get("coverKey", row.get("coverKey")),
        )
        if quiet and not patch.get("qualityReset") and new_focus == prev_focus:
            self._parsed_model.update_entry_quiet(key, patch, roles)
        else:
            self._parsed_model.update_entry(key, patch, roles)
            self._sync_episode_model(key)

    @Slot(str)
    def preflightSelected(self, key):
        row = self._parsed_model.get_entry(key)
        if not row or row["mode"] not in {"collection", "parts"} or row["status"] != "ready":
            return
        pending = []
        for item in row["subItems"]:
            if (not item["checked"] or not item["selectable"]
                    or (item.get("qualityState") in {"ready", "loading"} and item.get("audioKnown"))):
                continue
            ik = item["itemKey"]
            url = self._private_sub_urls.get(key, {}).get(ik)
            if url:
                check = f"media:{key}:{ik}"
                self._checks[check] = (key, ik)
                self._check_targets[check] = (key, ik)
                item.update(qualityState="loading", diagnostic="")
                pending.append((check, url))
        self._set_selection(key, row, row["subItems"])
        if pending:
            # Fresh metadata is needed for real per-episode tracks/artwork.
            self._preview_bridge.invalidate()
        for check, url in pending:
            if check in self._checks:
                self._preview_bridge.start_inspect(check, url, force_single=True)

    def _finish_check(self, check, frame, error=""):
        owner = self._checks.pop(check, None)
        if str(check).startswith("expand:"):
            self._check_targets.pop(check, None)
            self._finish_expand(check, frame, error)
            return
        target = self._check_targets.get(check)
        if owner is None:
            owner = target
        if owner is None:
            return
        key, ik = owner
        if error:
            self._check_targets.pop(check, None)
        else:
            self._check_targets[check] = (key, ik)
        row = self._parsed_model.get_entry(key)
        if not row:
            self._check_targets.pop(check, None)
            return
        for item in row["subItems"]:
            if item["itemKey"] == ik and item["checked"] and item["selectable"]:
                if error:
                    item.update(qualityState="failed", diagnostic=str(error), qualities=[],
                                audioStreams=[], audioKnown=False, audioAvailable=None)
                else:
                    options = frame.get("qualities") if isinstance(frame.get("qualities"), list) else []
                    known = isinstance(frame, dict) and "audio_streams" in frame
                    audio_rows = quality_details.sanitize_audio(frame.get("audio_streams")) if known else []
                    audio_avail = (frame.get("audio_available") is not False) if known else None
                    tracks = {}
                    for raw in frame.get("subtitle_tracks") or []:
                        if not isinstance(raw, dict) or not isinstance(raw.get("kind"), str):
                            continue
                        track = subtitle_download.normalize_track(
                            {"language": raw.get("language"), "kind": raw["kind"]})
                        if track:
                            tracks[f"{track['kind']}:{track['language']}"] = track
                    cover_key = str(frame.get("cover_key") or "")
                    cached = self._preview_bridge.get_image(cover_key) if cover_key else None
                    if cached is not None and self._image_provider is not None:
                        self._image_provider.put_image(cover_key, cached)
                    same_ready = bool(item.get("coverKey") == cover_key and item.get("coverState") == "ready")
                    cover_state = ("ready" if (cached is not None or same_ready)
                                   else ("loading" if cover_key else str(item.get("coverState") or "empty")))
                    heights = media_parity.positive_heights(options)
                    if row.get("mode") == "parts":
                        title = str(item.get("title") or frame.get("title") or "")
                    else:
                        title = str(frame.get("title") or item.get("title") or "")
                    dur = frame.get("duration_ms")
                    dur = dur if isinstance(dur, int) else item.get("durationMs", -1)
                    q_state = "ready" if (options and (heights or audio_avail is not False)) else "failed"
                    if not options:
                        q_state = "ready" if audio_avail else "failed"
                    item.update(
                        qualityState=q_state, qualities=options,
                        permission=frame.get("permission", "unknown"), diagnostic="",
                        audioStreams=audio_rows, audioKnown=known, audioAvailable=audio_avail,
                        availableTracks=tracks, title=title or item.get("title", ""),
                        durationMs=dur, coverKey=cover_key, coverState=cover_state,
                        cid=media_parity.sanitize_cid(frame.get("cid")) or item.get("cid", ""),
                        videoAvailable=bool(heights) if options else False,
                        audioOnly=bool(options and not heights and audio_avail is not False),
                        lockedQualities=quality_details.sanitize_locked(frame.get("locked_qualities")),
                    )
                self._set_selection(key, row, row["subItems"])
                self._refresh_focus_cover(key)
                self._sync_param_options_for_entry(key)
                self.canEnqueueSelectedChanged.emit()
                return
        self._check_targets.pop(check, None)

    @Slot(str, "QVariantList", "QVariantList", result=int)
    def setSubItemsBatch(self, entryKey: str, checkKeys, uncheckKeys) -> int:
        """Apply a bulk check/uncheck in one model update (search/range/invert)."""
        e = self._parsed_model.raw_entry(entryKey)
        if not e:
            return 0
        subs = e.get("subItems") or []
        previous = {}
        want = {str(k) for k in (checkKeys or [])}
        drop = {str(k) for k in (uncheckKeys or [])}
        added = removed = 0
        for s in subs:
            key = str(s.get("itemKey") or "")
            if s.get("selectable", True) is False:
                continue
            if key in want and not s.get("checked"):
                previous[key] = False
                s["checked"] = True
                added += 1
            elif key in drop and s.get("checked"):
                previous[key] = True
                s["checked"] = False
                removed += 1
        changed = added + removed
        if not changed:
            return 0
        if added and not removed:
            label = f"已勾选 {added} 集"
        elif removed and not added:
            label = f"已取消 {removed} 集"
        else:
            label = f"已变更 {changed} 集"
        self._record_episode_undo(entryKey, previous, label)
        preferred = str(self._focus_preferred.get(entryKey) or "")
        if preferred and not any(s.get("itemKey") == preferred and s.get("checked") for s in subs):
            self._focus_preferred.pop(entryKey, None)
        is_ep_model = (entryKey == self._selected_entry_key and e.get("mode") in {"collection", "parts"})
        self._set_selection(entryKey, e, subs, quiet=is_ep_model)
        if is_ep_model:
            self._sync_episode_model(entryKey, e)
        self._sync_param_options_for_entry(entryKey)
        self.canEnqueueSelectedChanged.emit()
        if self._output_confirm_open and entryKey == self._output_confirm_entry_key:
            self.refreshOutputConfirmation("选集已变化，请重新核对预览。")
        return changed

    @Slot(str, result=int)
    def undoEpisodeSelection(self, entryKey: str = "") -> int:
        """Restore the previous local episode selection without touching queued tasks."""
        key = str(entryKey or self._selected_entry_key or "")
        undo = self._episode_undo
        if not undo or undo.get("entryKey") != key:
            return 0
        e = self._parsed_model.raw_entry(key)
        if not e:
            self._clear_episode_undo()
            return 0
        previous = undo["previous"]
        subs = e.get("subItems") or []
        restored = skipped = 0
        by_key = {str(s.get("itemKey") or ""): s for s in subs}
        for ik, want in previous.items():
            row = by_key.get(ik)
            if row is None or row.get("selectable", True) is False:
                skipped += 1
            elif bool(row.get("checked")) != want:
                row["checked"] = want
                restored += 1
        self._clear_episode_undo()
        is_ep_model = (key == self._selected_entry_key and e.get("mode") in {"collection", "parts"})
        self._set_selection(key, e, subs, quiet=is_ep_model)
        if is_ep_model:
            self._sync_episode_model(key, e)
        self._sync_param_options_for_entry(key)
        self.canEnqueueSelectedChanged.emit()
        if skipped:
            self.toast.emit(f"已恢复上次选择（{skipped} 集已失效或已入队未恢复）。", "info")
        if self._output_confirm_open and key == self._output_confirm_entry_key:
            self.refreshOutputConfirmation("选集已撤销恢复，请重新核对预览。")
        return restored

    @Property("QVariantMap", notify=paramsChanged)
    def biliBatch(self) -> dict[str, Any]:
        return copy.deepcopy(self._bili_batch)

    @Slot("QVariantMap", result=bool)
    def setBiliBatch(self, patch: dict[str, Any]) -> bool:
        """Store the classic Bilibili batch settings (applied when batch enqueueing)."""
        if not isinstance(patch, dict):
            return False
        cand = copy.deepcopy(self._bili_batch)
        if "toggle" in patch:
            key = str(patch.get("toggle") or "")
            if key not in {"embed", "cover", "audio", "skip"}:
                return False
            if patch.get("value"):
                cand[key] = True
            else:
                cand.pop(key, None)
        for key in ("codec", "language", "danmaku"):
            if key in patch:
                value = patch.get(key)
                if value in (None, "", False):
                    cand.pop(key, None)
                elif key == "codec" and value in {"h264", "hevc", "av1", "vp9"}:
                    cand[key] = value
                elif key == "language" and value in {"zh", "zh-Hant", "en", "ja", "any"}:
                    cand[key] = value
                elif key == "danmaku" and (value == "xml" or value in {10, 25, 50, 75, 100}):
                    cand[key] = value
                else:
                    return False
        self._bili_batch = cand
        self._refresh_batch_preview()
        self.paramsChanged.emit()
        return True

    def _explicit_batch_part(self, entry):
        """A resolved ?p=N is one requested video only while N is the sole selection."""
        if entry.get("mode") != "parts" or entry.get("selectedCount") != 1:
            return ""
        key = entry["entryKey"]
        try:
            ref = bilibili.video_ref(self._private_urls.get(key))
            if not ref or ref.page is None or ref.page != entry.get("part"):
                return ""
            item = f"parts:{ref.page}"
            if not any(s.get("itemKey") == item and s.get("checked") and s.get("selectable", True)
                       for s in entry.get("subItems") or []):
                return ""
            resolved = self._private_sub_urls.get(key, {}).get(item)
            return ref.canonical_url() if bilibili.video_ref(resolved) == ref else ""
        except bilibili.PartError:
            return ""

    def _batch_plan(self, rows) -> dict[str, Any]:
        for row in rows:
            if self._explicit_batch_part(row):
                row.update(mode="single", subItems=[], subItemCount=0)
        limit = int(self._params.get("heightLimit", 0) or 0)
        heights = {str(e.get("entryKey") or ""): batch_parity.primary_heights(e) for e in rows}
        plan = batch_parity.batch_plan(rows, heights, limit)
        grouped = [{"reason": reason, "count": len(keys), "entryKeys": list(keys)}
                   for reason, keys in plan["skipped"].items()]
        return {"eligible": list(plan["eligible"]), "eligibleCount": len(plan["eligible"]),
                "skipped": grouped, "limit": limit}

    def _refresh_batch_preview(self) -> None:
        rows = self._parsed_model.batch_headers()
        plan = self._batch_plan(rows)
        eligible_keys = set(plan["eligible"])
        eligible = [e for e in rows if str(e.get("entryKey")) in eligible_keys]
        template = str(self._params.get("namingTemplate") or "")
        names = batch_parity.batch_preview_names(
            eligible, template or "{title}", str(self._params.get("saveDirectory") or "."))
        self._batch_preview = {"plan": plan, "previewNames": names}
        self._emit_batch_panel()

    def _emit_batch_panel(self) -> None:
        self._param_options["batch"] = {
            "plan": self._batch_preview.get("plan") or {},
            "previewNames": self._batch_preview.get("previewNames") or {},
            "report": copy.deepcopy(self._batch_report),
            "bili": {
                "codec": self._bili_batch.get("codec", ""),
                "language": self._bili_batch.get("language", ""),
                "danmaku": self._bili_batch.get("danmaku", ""),
                "embed": bool(self._bili_batch.get("embed")),
                "cover": bool(self._bili_batch.get("cover")),
                "audio": bool(self._bili_batch.get("audio")),
                "skip": bool(self._bili_batch.get("skip")),
            },
        }
        self.batchPanelChanged.emit()

    @Property("QVariantMap", notify=batchPanelChanged)
    def batchPanel(self) -> dict[str, Any]:
        return copy.deepcopy(self._param_options.get("batch") or {})

    @Property("QVariantMap", notify=batchPanelChanged)
    def batchReport(self) -> dict[str, Any]:
        return copy.deepcopy(self._batch_report)

    def _bili_batch_for(self, url: str) -> dict[str, Any]:
        """Bilibili-only classic batch kwargs; non-Bilibili URLs are never affected."""
        if not self._bili_batch:
            return {}
        try:
            if bilibili.video_ref(url) is None:
                return {}
        except bilibili.PartError:
            return {}
        from .. import bili_batch
        return bili_batch.options(self._bili_batch, url)

    def _bulk_episode_extra(self, url: str, title: str, author: str, collection: str,
                            index: Any, is_item: bool) -> dict[str, Any]:
        extra: dict[str, Any] = {}
        limit = int(self._params.get("heightLimit", 0) or 0)
        if limit > 0:
            extra["height_limit"] = limit
        template = str(self._params.get("namingTemplate") or "")
        if template:
            try:
                stem = batch_parity.naming_preview(
                    template, title, author, collection if is_item else "", index,
                    str(self._params.get("saveDirectory") or "."))
                extra["output_stem"] = stem
            except ValueError as error:
                raise ValueError(str(error))
        extra.update(self._bili_batch_for(url))
        if self._params.get("conflict") == "skip":
            extra["skip_existing"] = True
        return extra

    @Slot()
    def addAllReadyBatch(self) -> None:
        self.addAllReady()

    def _first_visual_gallery_item(self, entry: dict[str, Any] | None) -> str:
        if not entry or entry.get("mode") != "gallery":
            return ""
        for item in entry.get("subItems") or []:
            if item.get("selectable") and item.get("mediaKind") != "audio" and item.get("itemKey"):
                return str(item["itemKey"])
        return ""

    def _on_gallery_cover_updated(self, entry_key: str, item_key: str, state: str, image_url: str) -> None:
        if entry_key != self._selected_entry_key:
            return
        entry = self._parsed_model.raw_entry(entry_key)
        if not entry or entry.get("mode") != "gallery":
            return
        if state == "ready" and image_url:
            cover_key = image_url.rsplit("/", 1)[-1]
            if cover_key and (entry.get("coverKey") != cover_key or entry.get("coverState") != "ready"):
                self._parsed_model.update_entry(
                    entry_key,
                    {"coverKey": cover_key, "coverState": "ready"},
                    ["coverKey", "coverState"],
                )
        elif (state == "failed" and entry.get("coverState") == "loading"
              and not entry.get("coverKey")
              and item_key == self._first_visual_gallery_item(entry)):
            self._parsed_model.update_entry(entry_key, {"coverState": "error"}, ["coverState"])

    def _on_gallery_thumb_updated(self, entry_key: str, item_key: str, state: str, image_url: str) -> None:
        if entry_key != self._selected_entry_key:
            return
        self._gallery_thumb_map[item_key] = {"state": state, "imageUrl": image_url}
        self.galleryThumbsChanged.emit()
        entry = self._parsed_model.raw_entry(entry_key)
        if not entry or entry.get("mode") != "gallery":
            return
        if state == "ready" and image_url and entry.get("coverState") != "ready":
            cover_key = image_url.rsplit("/", 1)[-1]
            if cover_key:
                self._parsed_model.update_entry(
                    entry_key,
                    {"coverKey": cover_key, "coverState": "ready"},
                    ["coverKey", "coverState"],
                )
        elif (state == "failed" and entry.get("coverState") == "loading"
              and not entry.get("coverKey")
              and item_key == self._first_visual_gallery_item(entry)):
            self._parsed_model.update_entry(entry_key, {"coverState": "error"}, ["coverState"])

    def _on_gallery_preview_updated(self, payload: dict[str, Any]) -> None:
        self._gallery_preview_state = dict(payload or {})
        self.galleryPreviewChanged.emit()
        if (self._gallery_preview_state.get("state") == "ready"
                and self._gallery_preview_state.get("imageUrl")):
            ek = str(self._gallery_preview_state.get("entryKey") or "")
            ik = str(self._gallery_preview_state.get("itemKey") or "")
            entry = self._parsed_model.raw_entry(ek)
            if ek and entry and ik == self._first_visual_gallery_item(entry):
                cover_key = str(self._gallery_preview_state["imageUrl"]).rsplit("/", 1)[-1]
                if cover_key and cover_key != entry.get("coverKey"):
                    self._parsed_model.update_entry(
                        ek,
                        {"coverKey": cover_key, "coverState": "ready"},
                        ["coverKey", "coverState"],
                    )

    def _bind_gallery_preview(self, entry_key: str) -> bool:
        entry = self._parsed_model.raw_entry(entry_key)
        if not entry or entry.get("mode") != "gallery":
            return False
        site = str(self._gallery_sites.get(entry_key) or "")
        canon = str(self._private_gallery_canon.get(entry_key) or self._private_urls.get(entry_key) or "")
        tokens = self._private_gallery_tokens.get(entry_key) or {}
        if not site or not canon or not tokens:
            return False
        rows = []
        for s in entry.get("subItems") or []:
            ik = str(s.get("itemKey") or "")
            tok = tokens.get(ik)
            if ik and tok:
                rows.append({"itemKey": ik, "selection": tok,
                             "title": str(s.get("title") or ""),
                             "mediaKind": str(s.get("mediaKind") or "image")})
        return self._gallery_preview.bind_post(
            entry_key, site, canon, rows,
            context_url=str(self._private_context_urls.get(entry_key) or ""),
        )

    @Property("QVariantMap", notify=galleryThumbsChanged)
    def galleryThumbs(self) -> dict[str, dict[str, str]]:
        return dict(self._gallery_thumb_map)

    @Property("QVariantMap", notify=galleryPreviewChanged)
    def galleryPreview(self) -> dict[str, Any]:
        return dict(self._gallery_preview_state)

    @Slot(str, "QVariantList", result=int)
    def requestGalleryThumbs(self, entryKey: str, itemKeys) -> int:
        if self._image_provider is None or not self._bind_gallery_preview(entryKey):
            return 0
        return self._gallery_preview.request_thumbs(entryKey, [str(k) for k in (itemKeys or [])])

    @Slot(str, str, result=bool)
    def requestGalleryPreview(self, entryKey: str, itemKey: str) -> bool:
        if self._image_provider is None or not self._bind_gallery_preview(entryKey):
            return False
        return self._gallery_preview.request_preview(entryKey, str(itemKey))

    @Slot(str, str, result=bool)
    def retryGalleryThumb(self, entryKey: str, itemKey: str) -> bool:
        if self._image_provider is None or not self._bind_gallery_preview(entryKey):
            return False
        return self._gallery_preview.retry_thumb(entryKey, str(itemKey))

    @Slot()
    def closeGalleryPreview(self) -> None:
        self._gallery_preview.close_preview()
        if self._gallery_preview_state.get("open"):
            self._gallery_preview_state = {
                "open": False, "entryKey": "", "itemKey": "", "title": "",
                "state": "idle", "imageUrl": "", "error": "",
            }
            self.galleryPreviewChanged.emit()

    @Slot(str, str, result=bool)
    def setAnimationFormat(self, entryKey: str, fmt: str) -> bool:
        entry = self._parsed_model.get_entry(entryKey) or {}
        if (fmt not in {"gif", "mp4"} or entry.get("mode") != "gallery"
                or self._gallery_sites.get(entryKey) != "x"
                or not any(s.get("animated") and s.get("selectable") for s in entry.get("subItems", []))):
            return False
        self._parsed_model.update_entry(entryKey, {"animationFormat": fmt})
        self.galleryFormatChanged.emit()
        return True

    def _gallery_urls(self, entry):
        key = entry["entryKey"]
        urls = dict(self._private_sub_urls.get(key) or {})
        if self._gallery_sites.get(key) == "x" and entry.get("animationFormat") == "gif":
            for item in entry.get("subItems", []):
                ik = item["itemKey"]
                if item.get("animated") and ik in urls:
                    urls[ik] += ".gif"
        return urls

    @Slot(str, result="QVariantMap")
    def galleryPlan(self, choice: str) -> dict[str, Any]:
        self._last_gallery_choice = choice or "all"
        rows = self._parsed_model.all_entries()
        directory = str(self._params.get("saveDirectory") or "")
        entries = []
        for e in rows:
            if e.get("mode") != "gallery":
                continue
            key = str(e.get("entryKey") or "")
            site = str(self._gallery_sites.get(key) or "")
            if not site:
                for s in e.get("subItems") or []:
                    parts = str(s.get("itemKey") or "").split(":")
                    if len(parts) >= 3 and parts[0] == "gallery":
                        site = parts[1]
                        break
            entries.append({"entryKey": key, "title": e.get("title") or "",
                            "historyId": str(e.get("historyId") or ""), "site": site,
                            "subs": e.get("subItems") or [],
                            "urls": self._gallery_urls(e)})
        tasks = []
        for task in self._video_queue.tasks.values():
            row = dict(task)
            raw = self._video_queue.private_urls.get(str(row.get("id") or ""))
            if raw:
                row["url"] = raw
            tasks.append(row)
        plan = batch_parity.gallery_plan(entries, tasks, directory, choice or "all")
        items = plan.pop("items", [])
        self._gallery_items = items
        public = {"counts": plan["counts"], "remaining": plan["remaining"],
                  "itemsCount": len(items),
                  "choices": [c["value"] for c in batch_parity.GALLERY_CHOICES]}
        self._param_options["gallery"] = public
        return public

    @Slot(str, result=int)
    def gallerySubmit(self, choice: str = "all") -> int:
        # Regenerate the plan against the latest destination and task states.
        if choice not in {c["value"] for c in batch_parity.GALLERY_CHOICES}:
            return 0
        self.galleryPlan(choice)
        items = list(self._gallery_items or [])
        if not items:
            return 0
        directory = str(self._params.get("saveDirectory") or "")
        added = 0
        touched = {}
        for item in items:
            entry = touched.get(item["entryKey"]) or self._parsed_model.get_entry(item["entryKey"])
            if not entry:
                continue
            if item["operation"] == "download_xiaohongshu_media":
                context = self._private_context_urls.get(item["entryKey"])
                if context:
                    self._video_queue.remember_context(item["url"], context)
            task = self._video_queue.enqueue(
                url=item["url"], operation=item["operation"], directory=directory, reuse_pending=True,
                name=str(item.get("title") or entry.get("title") or "图集媒体"), height=None)
            if not task or task.get("already_pending"):
                continue
            added += 1
            touched[item["entryKey"]] = entry
            tid = str(task.get("id") or "")
            hid = item.get("historyId") or str(entry.get("historyId") or "")
            if hid and tid:
                self._history_bridge.bind(hid, tid)
            for s in entry.get("subItems") or []:
                if s.get("itemKey") == item.get("itemKey"):
                    s["state"] = "done"
                    s["checked"] = False
                    s["selectable"] = False
                    s["reason"] = "已入队"
        for key, row in touched.items():
            if row:
                self._parsed_model.update_entry(key, {"subItems": row.get("subItems") or []},
                                                ["subItems", "selectedCount", "selectionSummary"])
        self._gallery_items = []
        plan = self.galleryPlan(choice)
        self._rebuild_queue_model()
        return added

    @Slot(str, result=bool)
    def expandSelectedParts(self, entryKey: str) -> bool:
        """Expand one multi-part submission of a Bilibili space/collection list."""
        row = self._parsed_model.get_entry(entryKey)
        if not row or row.get("mode") not in {"collection", "parts"}:
            return False
        focus_key = str(row.get("focusItemKey") or "")
        sub_urls = self._private_sub_urls.get(entryKey) or {}
        item = next((s for s in row.get("subItems") or [] if s.get("itemKey") == focus_key), None)
        if item is None or focus_key not in sub_urls:
            return False
        target_url = sub_urls[focus_key]
        try:
            ref = bilibili.video_ref(target_url)
        except bilibili.PartError:
            ref = None
        if ref is None:
            self.toast.emit("仅 B 站投稿支持展开分 P。", "warning")
            return False
        if item.get("expanded"):
            self.toast.emit("该投稿已展开。", "info")
            return True
        self._expand_target = (entryKey, focus_key, target_url)
        check = f"expand:{entryKey}:{focus_key}"
        self._checks[check] = (entryKey, focus_key)
        self._check_targets[check] = (entryKey, focus_key)
        self._preview_bridge.start_inspect(check, target_url)
        return True

    def _finish_expand(self, check: str, frame: dict[str, Any], error: str = "") -> None:
        target = self._expand_target
        self._expand_target = None
        if not target or error or not isinstance(frame, dict):
            self.toast.emit("展开分 P 失败，原列表与勾选已保留。", "warning")
            return
        entry_key, focus_key, target_url = target
        row = self._parsed_model.get_entry(entry_key)
        if not row:
            return
        parts = [p for p in (frame.get("parts") or []) if isinstance(p, dict)]
        subs = list(row.get("subItems") or [])
        index = next((i for i, s in enumerate(subs) if s.get("itemKey") == focus_key), -1)
        if index < 0 or len(parts) < 2:
            self.toast.emit("该投稿只有一个分 P，未展开。", "info")
            return
        try:
            ref = bilibili.video_ref(target_url)
            new_rows = []
            for part in parts:
                page = part.get("page")
                if type(page) is not int or page < 1:
                    continue
                title = str(part.get("title") or f"P{page}")
                new_rows.append({
                    "itemKey": f"expanded:{focus_key}:{page}", "number": page,
                    "title": f"P{page} · {title}", "group": str(row.get("episodeTitle") or ""),
                    "durationMs": part["duration_ms"] if type(part.get("duration_ms")) is int else -1,
                    "sizeBytes": -1, "mediaKind": "video", "current": False,
                    "checked": False, "selectable": True, "state": "idle",
                    "qualityState": "unknown", "expandedParent": focus_key,
                    "workId": ref.vid if ref else "", "part": page})
            if len(new_rows) < 2:
                self.toast.emit("该投稿只有一个分 P，未展开。", "info")
                return
            parent = dict(subs[index])
            parent.update(expanded=True, checked=False)
            merged = subs[:index] + [parent] + new_rows + subs[index + 1:]
            urls = dict(self._private_sub_urls.get(entry_key) or {})
            for nr in new_rows:
                urls[nr["itemKey"]] = ref.canonical_url(nr["part"]) if ref else target_url
            self._private_sub_urls[entry_key] = urls
            self._set_selection(entry_key, row, merged)
            self._sync_param_options_for_entry(entry_key)
            self.toast.emit(f"已展开 {len(new_rows)} 个分 P，新分 P 需单独勾选。", "info")
        except Exception as exc:  # noqa: BLE001 - never lose the list
            self.toast.emit("展开失败，原列表已保留。", "warning")

    @Slot(str, result="QVariantMap")
    def mediaDetails(self, entryKey: str) -> dict[str, Any]:
        key = entryKey or self._selected_entry_key
        row = self._parsed_model.get_entry(key) or {}
        detail = self._media_details.get(key) or {}
        fields: dict[str, Any] = {
            "title": row.get("title") or "",
            "author": row.get("author") or detail.get("author") or "",
            "published": row.get("published") or detail.get("published") or "",
            "description": detail.get("description") or row.get("description") or "",
            "view_count": detail.get("view_count"),
            "live": detail.get("live"),
            "episode_number": detail.get("episode_number"),
            "episode_count": detail.get("episode_count"),
        }
        text = batch_parity.details_text(fields)
        if not text:
            if key == self._selected_entry_key:
                self._param_options.pop("details", None)
            return {}
        cover_key = str(row.get("coverKey") or "")
        image = self._preview_bridge.get_image(cover_key) if cover_key else None
        public = {
            "title": row.get("title") or "", "author": fields.get("author") or "",
            "published": fields.get("published") or "",
            "description": video_details.clean_description(fields["description"]),
            "viewCount": fields["view_count"] if isinstance(fields["view_count"], int) else None,
            "live": fields.get("live") or "",
            "episodeNumber": fields.get("episode_number"),
            "episodeCount": fields.get("episode_count"),
            "text": text, "coverKey": cover_key, "hasImage": bool(image is not None),
            "entryKey": key,
            "fields": [line.split("　", 1)[0] for line in text.splitlines()],
        }
        self._param_options["details"] = public
        return public

    def _current_media_details(self) -> dict[str, Any]:
        cached = self._param_options.get("details")
        if isinstance(cached, dict) and cached.get("text"):
            return cached
        if not self._selected_entry_key:
            self._param_options.pop("details", None)
            return {}
        return self.mediaDetails(self._selected_entry_key)

    @Slot(int, result=bool)
    def copyMediaDetails(self, revision: int = 0) -> bool:
        text = str(self._current_media_details().get("text") or "")
        if not text:
            return False
        self._details_rev = int(getattr(self, "_details_rev", 0)) + 1
        QGuiApplication.clipboard().setText(text[:20000])
        return True

    @Slot(result=bool)
    def copyMediaPreview(self) -> bool:
        details = self._current_media_details()
        key = str(details.get("coverKey") or "")
        image = self._preview_bridge.get_image(key) if key else None
        if image is None:
            return False
        self._details_rev = int(getattr(self, "_details_rev", 0)) + 1
        QGuiApplication.clipboard().setImage(image)
        return True

    @Slot(str, result=bool)
    def saveMediaPreview(self, path: str) -> bool:
        from PySide6.QtCore import QIODevice, QSaveFile
        details = self._current_media_details()
        key = str(details.get("coverKey") or "")
        image = self._preview_bridge.get_image(key) if key else None
        if image is None:
            self.toast.emit("当前作品没有可用的封面预览。", "warning")
            return False
        if not path:
            path, _ = QFileDialog.getSaveFileName(None, "保存预览图", "封面.png", "PNG 图片 (*.png)")
            if not path:
                return False
        if not isinstance(path, str) or not path.lower().endswith(".png"):
            self.toast.emit("请选择以 .png 结尾的文件名。", "warning")
            return False
        out = Path(path)
        if not out.parent.is_dir() or not out.name or '/' in out.name or chr(92) in out.name:
            self.toast.emit("无法保存预览图，请检查目标目录与文件名。", "warning")
            return False
        stream = QSaveFile(str(out))
        if not stream.open(QIODevice.OpenModeFlag.WriteOnly):
            self.toast.emit("无法写入预览图，请检查目标目录权限。", "warning")
            return False
        if not image.save(stream, "PNG"):
            stream.cancelWriting()
            self.toast.emit("预览图写入失败，原文件未修改。", "warning")
            return False
        ok = stream.commit()
        if not ok:
            self.toast.emit("预览图保存失败，原文件未修改。", "warning")
        return ok

    @Slot(str, str, bool)
    def setSubItemChecked(self, entryKey: str, itemKey: str, checked: bool) -> None:
        raw = self._parsed_model.raw_entry(entryKey)
        if not raw:
            return
        subs = raw.get("subItems") or []
        is_ep_model = (entryKey == self._selected_entry_key and raw.get("mode") in {"collection", "parts"})
        for s in subs:
            if s.get("itemKey") == itemKey and s.get("selectable", True):
                undo = self._episode_undo
                if (bool(s.get("checked")) != bool(checked) and undo.get("entryKey") == entryKey
                        and itemKey in undo["previous"]):
                    del undo["previous"][itemKey]
                    if undo["previous"]:
                        undo["label"] = f"剩余 {len(undo['previous'])} 集"
                        self.episodeUndoChanged.emit()
                    else:
                        self._clear_episode_undo()
                s["checked"] = bool(checked)
                if checked:
                    self._focus_preferred[entryKey] = itemKey
                elif self._focus_preferred.get(entryKey) == itemKey:
                    self._focus_preferred.pop(entryKey, None)
                if is_ep_model:
                    self._episode_model.sync_checked(entryKey, itemKey, bool(checked))
                self._set_selection(entryKey, raw, subs, quiet=is_ep_model)
                self._sync_param_options_for_entry(entryKey)
                self.canEnqueueSelectedChanged.emit()
                if self._output_confirm_open and entryKey == self._output_confirm_entry_key:
                    self.refreshOutputConfirmation("选集已变化，请重新核对预览。")
                return

    @Slot(str, bool)
    def setAllSubItemsChecked(self, entryKey: str, checked: bool) -> None:
        self.setGroupChecked(entryKey, "", checked)

    @Slot(str, str, bool)
    def setGroupChecked(self, entryKey: str, group: str, checked: bool) -> None:
        e = self._parsed_model.raw_entry(entryKey)
        if not e:
            return
        subs = e.get("subItems") or []
        previous = {}
        changed = 0
        for s in subs:
            if s.get("selectable", True) and (not group or s.get("group") == group):
                if bool(s.get("checked")) != bool(checked):
                    previous[str(s["itemKey"])] = bool(s.get("checked"))
                    s["checked"] = bool(checked)
                    changed += 1
        if changed:
            verb = "已勾选" if checked else "已取消"
            self._record_episode_undo(entryKey, previous, f"{verb} {changed} 集")
        pref = self._focus_preferred.get(entryKey)
        if pref and not any(s.get("itemKey") == pref and s.get("checked") for s in subs):
            self._focus_preferred.pop(entryKey, None)
        is_ep_model = (entryKey == self._selected_entry_key and e.get("mode") in {"collection", "parts"})
        self._set_selection(entryKey, e, subs, quiet=is_ep_model)
        if is_ep_model:
            self._sync_episode_model(entryKey, e)
        self._sync_param_options_for_entry(entryKey)
        self.canEnqueueSelectedChanged.emit()
        if self._output_confirm_open and entryKey == self._output_confirm_entry_key:
            self.refreshOutputConfirmation("选集已变化，请重新核对预览。")

    @Slot(str, str)
    def provideSecret(self, entryKey: str, secret: str) -> None:
        if entryKey not in self._private_urls:
            return
        entry = self._parsed_model.get_entry(entryKey)
        provider = str(entry.get("source", "")) if entry else ""
        value, error = _validate_pan_secret(provider, secret)
        if error:
            self.secretRejected.emit(entryKey, error)
            return
        self._private_passwords[entryKey] = value
        self._parsed_model.update_entry(
            entryKey,
            {"passwordState": "provided", "status": "ready", "statusText": "口令已安全暂存，可在网盘光轴打开分享。"},
            ["passwordState", "status", "statusText"],
        )

    def _output_args(self, entry, operation, item=None):
        entry_key = str(entry.get("entryKey") or "")
        raw_url = self._private_urls.get(entry_key, "")
        focus_url = raw_url
        if item and item.get("itemKey") and not item.get("current"):
            sub_url = (self._private_sub_urls.get(entry_key) or {}).get(str(item["itemKey"]))
            if sub_url:
                focus_url = sub_url
        if operation == "download_danmaku":
            try:
                ref = bilibili.video_ref(focus_url)
            except bilibili.PartError:
                ref = None
            if ref is None:
                raise ValueError("弹幕 ASS 仅支持 B 站视频。")
            return {"area": media_parity.danmaku_area(self._params.get("danmakuArea"))}
        if operation in {"download_clip", "download_subtitle"}:
            item_key = str((item or {}).get("itemKey") or "")
            focus_key = str(entry.get("focusItemKey") or "")
            single_focus = (item is None or bool(item.get("current")) or (
                focus_key == item_key and entry.get("selectedCount") == 1
                and entry.get("mode") in {"parts", "collection"} and bool(item.get("checked"))))
            if entry_key != self._selected_entry_key or not single_focus:
                raise ValueError("片段和字幕需在对应视频中单独选择。")
            if operation == "download_clip":
                duration = entry.get("durationMs", -1)
                if entry.get("isLive") or not isinstance(duration, int) or duration <= 0:
                    raise ValueError("请先读取点播视频时长。")
                return {"clip_range": clip_download.parse_range(
                    self._params["clipStart"], self._params["clipEnd"], duration)}
            track = (entry.get("availableTracks") or {}).get(self._params["subtitleTrack"])
            if not track:
                raise ValueError("请先选择当前视频的可用字幕。")
            return {"subtitle_track": track}
        template = self._params["namingTemplate"]
        item = item or {}
        extra: dict[str, Any] = {}
        if operation == "download" and template:
            fields = {
                "title": item.get("title") or entry["title"],
                "author": entry.get("author") or None,
                "collection": entry.get("episodeTitle") or entry.get("outputCollection") or
                              (entry["title"] if item else None),
                "index": item.get("number") or entry.get("outputIndex"),
            }
            extra["output_stem"] = batch_parity.naming_preview(
                template, fields["title"] or "", fields["author"] or "",
                fields["collection"] or "", fields["index"],
                self._params["saveDirectory"])
        # L-27: expected disk space only for an un-tuned single video with a known size.
        if (operation == "download" and not item and not self._params.get("videoCodec")
                and not self._params.get("policy") and not template):
            qh = self._params.get("qualityHeight", -1)
            if isinstance(qh, int) and qh > 0:
                q = next((q for q in entry.get("qualities") or ()
                          if isinstance(q, dict) and q.get("value") == qh), {})
                if type(q.get("sizeBytes")) is int and q["sizeBytes"] > 0:
                    extra["expected_size"] = q["sizeBytes"]
        return extra

    def _execution_url(self, entryKey: str) -> tuple[str, bool]:
        """Return the enqueue URL and whether its private part is authorized.

        A signed URL is only trusted when the entry also carries a verifiable
        canonical page, work identity or account source from parsing.  A bare
        signed direct media URL has no such context and must not bypass the
        temporary-address guard.  The raw URL is kept so the guard checks the
        actual private parameters rather than a stripped placeholder.
        """
        raw = self._private_urls.get(entryKey, "")
        entry = self._parsed_model.get_entry(entryKey) or {}
        info = domestic_share.identity(raw) if isinstance(raw, str) and raw else {}
        canonical = info.get("canonicalUrl", "") if isinstance(info, dict) else ""
        trusted = bool(
            canonical or entry.get("canonicalId") or entry.get("channelVideo")
            or entry.get("source") in {
                "baidu", "quark", "pan123", "mega", "telegram", "pikpak", "torrent",
            }
        )
        if _private_url(raw):
            return raw, trusted
        return canonical or raw, False

    @staticmethod
    def _selected_download_items(subs, sub_urls):
        """Check the visible intent before narrowing to resolvable URLs."""
        checked = [s for s in subs if s.get("checked") and s.get("selectable", True)]
        counts = Counter(s.get("itemKey") for s in subs)
        mismatch = "分集信息与下载链接不一致，请重新解析后再试。"
        for item in checked:
            key = item.get("itemKey")
            if not isinstance(key, str) or not key or counts[key] != 1:
                return [], mismatch
            url = sub_urls.get(key)
            if not isinstance(url, str) or not url.strip():
                return [], "部分已选项目缺少下载链接，请重新解析或取消勾选后再试。"
            if key.startswith(("parts:", "season:", "expanded:")):
                try:
                    ref = bilibili.video_ref(url)
                except bilibili.PartError:
                    return [], mismatch
                part = item.get("part")
                if (not ref or ref.vid != item.get("workId") or (ref.page or 1) != part
                        or (key.startswith(("parts:", "expanded:")) and key.rsplit(":", 1)[1] != str(part))):
                    return [], mismatch
        return checked, ""

    @Slot(str, result=bool)
    def enqueueEntry(self, entryKey: str) -> bool:
        entry = self._parsed_model.get_entry(entryKey)
        if not entry or not self._private_urls.get(entryKey) or not entry.get("canEnqueue"):
            return False
        raw_url, authorized = self._execution_url(entryKey)
        if (not authorized and not reopen_url_for("video", raw_url)
                and (urlsplit(raw_url).query or urlsplit(raw_url).fragment)):
            self.toast.emit("请使用作品页链接，临时地址不能写入下载队列。", "warning")
            return False
        # Public comments can be requested by URL before video metadata arrives.
        if entry.get("status") != "ready" and not (
            entry.get("status") == "parsing" and self._params["outputMode"] == "comments"
            and comment_export.supported(raw_url)
        ):
            return False
        op_map = {
            "video": "download",
            "audio": "download_audio",
            "original_audio": "download_original_audio",
            "cover": "download_cover",
            "subtitle": "download_subtitle",
            "danmaku": "download_danmaku",
            "clip": "download_clip",
            "comments": "download_comments",
            "live": "record_live",
        }
        op = op_map.get(str(self._params.get("outputMode", "video")), "download")
        if entry.get("focusFailed"):
            self.toast.emit("当前焦点集的档位读取失败，请重新读取或取消勾选该集。", "warning")
            return False
        modes_by_key = {str(m.get("key")): m for m in (self._param_options.get("outputModes") or [])}
        active_mode = modes_by_key.get(str(self._params.get("outputMode", "video")))
        if active_mode is not None and not active_mode.get("enabled"):
            self.toast.emit(str(active_mode.get("reason") or "当前输出模式不可用。"), "warning")
            return False
        if entry.get("channelVideo") and op != "download":
            self.toast.emit("网页播放版仅支持视频成品。", "warning")
            return False
        live_sec = int(self._params.get("liveSeconds", 300)) if op == "record_live" else None
        qh = int(self._params.get("qualityHeight", -1))
        height = qh if qh > 0 else None
        # L-19: heightLimit is a batch-only ceiling; single add keeps its own tier.
        height_limit = None
        codec = str(self._params.get("videoCodec", "")) or None
        policy = str(self._params.get("policy", "")) or None
        if entry.get("channelVideo"):
            height = height_limit = codec = policy = None

        subs = entry.get("subItems") or []
        sub_urls = (self._gallery_urls(entry) if entry.get("mode") == "gallery"
                    else self._private_sub_urls.get(entryKey) or {})
        if op == "download" and not subs and height and entry.get("qualities") and not any(
                q.get("value") == height for q in entry["qualities"]):
            self.toast.emit("已读取的画质中没有该档位，请重新选择。", "warning")
            return False
        if (op == "download" and codec and not any(s.get("checked") and not s.get("current") for s in subs)):
            option = next((q for q in entry.get("qualities", []) if q.get("value") == qh), {})
            if option.get("codecs") and codec not in option["codecs"]:
                self.toast.emit("这档画质没有所选编码，请恢复默认编码或切换画质。", "warning")
                return False
        if subs and (sub_urls or entry.get("mode") in {"parts", "collection", "gallery"}):
            checked, link_error = self._selected_download_items(subs, sub_urls)
            if link_error:
                self.toast.emit(link_error, "warning")
                return False
            if not checked:
                self.toast.emit("请至少勾选一项后再加入队列。", "warning")
                return False
            sub_op = self._private_sub_ops.get(entryKey, op)
            if sub_op in {"download_clip", "download_subtitle"} and len(checked) != 1:
                self.toast.emit("片段和字幕需在对应视频中单独选择。", "warning")
                return False
            if sub_op == "download" and entry["mode"] in {"parts", "collection"}:
                if any(s.get("qualityState") in {"loading", "failed"} for s in checked):
                    self.toast.emit("请等待读取完成，失败的分集可重查或取消勾选。", "warning")
                    return False
                if height or codec:
                    if any(s.get("qualityState") != "ready" for s in checked):
                        self.toast.emit("请先读取所选分集的画质。", "warning")
                        return False
                    for item in checked:
                        options = [q for q in item["qualities"] if q["value"] == qh]
                        if not options or (codec and codec not in options[0]["codecs"]):
                            self.toast.emit("所选分集不全支持该画质或编码，请调整后重试。", "warning")
                            return False
            audio_id = str(self._params.get("audioFormatId") or "") or None
            if sub_op == "download_original_audio" and audio_id:
                # The chosen stream must exist on every selected episode: the
                # first episode's id is never blindly applied to the others.
                for item in checked:
                    if not item.get("audioKnown"):
                        self.toast.emit("请先读取所选分集的音轨，再指定音轨加入队列。", "warning")
                        return False
                unsupported = [
                    s for s in checked
                    if s.get("audioAvailable") is False
                    or audio_id not in {str(r.get("format_id") or "") for r in (s.get("audioStreams") or [])
                                        if isinstance(r, dict)}
                ]
                if unsupported:
                    self.toast.emit(
                        f"所选分集中有 {len(unsupported)} 项不支持该音轨，请调整音轨选择或取消勾选这些分集。",
                        "warning",
                    )
                    return False
            if sub_op in {"download_audio", "download_original_audio"}:
                no_audio = [s for s in checked
                            if s.get("audioKnown") and s.get("audioAvailable") is False]
                if no_audio:
                    self.toast.emit(
                        f"所选分集中有 {len(no_audio)} 项没有可用音轨，请取消勾选或切换输出模式。",
                        "warning",
                    )
                    return False
            option_error = ""
            sub_ctx = self._private_context_urls.get(entryKey, "")
            sub_live_sec = live_sec if sub_op == "record_live" else None
            last_task_key = ""
            enqueued = reused = 0
            hid = str(entry.get("historyId", ""))
            _att_scope = attachment_parity.scope_state(entry)
            for s in checked:
                try:
                    extra = self._output_args(entry, sub_op, s)
                except ValueError as error:
                    # A bad title must not prevent other episodes from being queued.
                    option_error = str(error)
                    continue
                ik = str(s["itemKey"])
                item_url = sub_urls[ik]
                if (sub_op in {"download", "download_cover", "download_subtitle", "download_danmaku"}
                        and _att_scope["single"]
                        and attachment_parity.has_attachment_request(self._params)):
                    plan = attachment_parity.plan_attachments(
                        entry, self._params, item=s, item_key=ik, url=item_url,
                        sub_urls=sub_urls,
                        directory=str(self._params["saveDirectory"]))
                    if not plan["ok"]:
                        option_error = plan["error"]
                        continue
                    extra.update(attachment_parity.enqueue_extra(plan))
                if sub_op == "download" and self._bili_batch:
                    bili_extra = self._bili_batch_for(item_url)
                    if bili_extra:
                        merged_att = dict(extra.get("attachments") or {})
                        merged_att.update(bili_extra.get("attachments") or {})
                        for key in ("embed", "area", "video_codec", "skip_existing", "policy"):
                            if key in bili_extra:
                                extra[key] = bili_extra[key]
                        if merged_att:
                            extra["attachments"] = merged_att
                if sub_op == "download_xiaohongshu_media" and sub_ctx:
                    self._video_queue.remember_context(item_url, sub_ctx)
                name = str(s.get("title") or entry.get("title") or "分集任务")
                if ik.startswith("season:"):
                    name = name if s.get("current") else f"{s['group']} · {name}"
                ep_codec = (extra.pop("video_codec", None) or codec) if sub_op == "download" else None
                ep_policy = (extra.pop("policy", None) or policy) if sub_op == "download" else None
                ep_skip = (bool(extra.pop("skip_existing", False))
                           or bool(self._params.get("skipExisting"))) if sub_op == "download" else False
                t = self._video_queue.enqueue(
                    url=item_url,
                    reuse_pending=True,
                    name=name,
                    directory=str(self._params["saveDirectory"]),
                    height=height if sub_op == "download" else None,
                    operation=sub_op,
                    **extra,
                    height_limit=height_limit if sub_op == "download" else None,
                    video_codec=ep_codec,
                    policy=ep_policy,
                    audio_format_id=audio_id if sub_op == "download_original_audio" else None,
                    live_seconds=sub_live_sec,
                    skip_existing=ep_skip,
                )
                if t:
                    existing = t.get("already_pending", False)
                    reused += int(existing)
                    enqueued += int(not existing)
                    tid = str(t["id"])
                    if hid and not existing:
                        self._history_bridge.bind(hid, tid)
                    last_task_key = f"video:{tid}"
                    s["checked"] = False
                    s["selectable"] = False
                    s["state"] = "done"
                    if not existing:
                        self.entryEnqueued.emit(entryKey, last_task_key)
            if not (enqueued or reused):
                self.toast.emit(option_error or self._video_queue.error or "入队失败。", "error")
                return False
            still_selectable = any(s.get("selectable", True) for s in subs)
            summary = f"已入队 {enqueued} 项。" if still_selectable else "全部选定项已加入下载队列。"
            if reused:
                summary = f"新增 {enqueued} 项，另有 {reused} 项已在队列中。" if enqueued else f"{reused} 项已在队列中。"
            if enqueued + reused < len(checked):
                summary = f"新增 {enqueued} 项，已有 {reused} 项，{len(checked)-enqueued-reused} 项未能加入。"
                self.toast.emit(summary + (option_error or self._video_queue.error or "请检查仍勾选的分集。"), "warning")
            self._parsed_model.update_entry(
                entryKey,
                {
                    **(self._episode_patch(entryKey, subs) if entry["mode"] in {"collection", "parts"}
                       else {"subItems": subs}),
                    "status": "ready" if still_selectable else "queued",
                    "statusText": summary,
                    "canEnqueue": still_selectable,
                },
                ["subItems", "selectedCount", "selectionSummary", "status", "statusText", "canEnqueue"],
            )
            self.setSelectedTask(last_task_key)
            self._rebuild_queue_model()
            return True

        audio_id = (str(self._params.get("audioFormatId") or "") or None) if op == "download_original_audio" else None
        if audio_id and isinstance(entry.get("audioStreams"), list):
            offered = {str(r.get("format_id") or "") for r in entry["audioStreams"] if isinstance(r, dict)}
            if audio_id not in offered:
                self.toast.emit("所选音轨不在当前视频的可用音轨中，请重新选择。", "warning")
                return False
        try:
            extra = self._output_args(entry, op)
            if entryKey in self._accounts.sites.entries:
                extra["site_source"] = self._accounts.sites.entries[entryKey]
        except ValueError as error:
            self.toast.emit(str(error), "warning")
            return False
        if (op in {"download", "download_cover", "download_subtitle", "download_danmaku"}
                and attachment_parity.scope_state(entry)["single"]
                and attachment_parity.has_attachment_request(self._params)):
            plan = attachment_parity.plan_attachments(
                entry, self._params, url=raw_url,
                sub_urls=self._private_sub_urls.get(entryKey),
                directory=str(self._params["saveDirectory"]))
            if not plan["ok"]:
                self.toast.emit(plan["error"] or "附件设置无效。", "warning")
                return False
            extra.update(attachment_parity.enqueue_extra(plan))
        if op == "download" and self._bili_batch:
            bili_extra = self._bili_batch_for(raw_url)
            if bili_extra:
                merged_att = dict(extra.get("attachments") or {})
                merged_att.update(bili_extra.get("attachments") or {})
                for key in ("embed", "area", "video_codec", "skip_existing", "policy"):
                    if key in bili_extra:
                        extra[key] = bili_extra[key]
                if merged_att:
                    extra["attachments"] = merged_att
        single_codec = (extra.pop("video_codec", None) or codec) if op == "download" else None
        single_policy = (extra.pop("policy", None) or policy) if op == "download" else None
        single_skip = (bool(extra.pop("skip_existing", False))
                       or bool(self._params.get("skipExisting"))) if op == "download" else False
        if op != "download_danmaku" and "download_danmaku" not in (extra.get("attachments") or {}):
            extra.pop("area", None)
        task = self._video_queue.enqueue(
            url=raw_url,
            reuse_pending=True,
            **extra,
            name=str(entry.get("title") or entry.get("displayHost") or "视频任务"),
            directory=str(self._params["saveDirectory"]),
            height=height,
            operation=op,
            height_limit=height_limit,
            video_codec=single_codec,
            policy=single_policy,
            audio_format_id=audio_id,
            live_seconds=live_sec,
            skip_existing=single_skip,
        )
        if not task:
            self.toast.emit(self._video_queue.error or "入队失败，请检查参数或保存目录。", "error")
            return False
        tid = str(task["id"])
        hid = str(entry.get("historyId", ""))
        self._accounts.sites.entries.pop(entryKey, None)
        existing = task.get("already_pending", False)
        if hid and not existing:
            self._history_bridge.bind(hid, tid)
        task_key = f"video:{tid}"
        summary = "已加入下载队列。"
        if existing:
            summary = "相同任务已暂停，可在队列中继续。" if task["status"] == "paused" else "相同任务已在队列中。"
        self._parsed_model.update_entry(
            entryKey,
            {"status": "queued", "statusText": summary, "canEnqueue": False},
            ["status", "statusText", "canEnqueue"],
        )
        if not existing:
            self.entryEnqueued.emit(entryKey, task_key)
        self.setSelectedTask(task_key)
        self._rebuild_queue_model()
        return True

    @Slot(result=int)
    def enqueueSelected(self) -> int:
        if not self._selected_entry_key:
            return 0
        return 1 if self.enqueueEntry(self._selected_entry_key) else 0

    @Slot()
    def addAllReady(self) -> None:
        """Queue every entry that is ready and can be bulk-enqueued.

        Complete single videos and ready web-media entries join the queue with
        ``operation="download"`` regardless of a single-video output preference
        (L-05/L-23).  Net-disk shares, collection/multi-part/gallery entries,
        issues and entries without a stable address are left untouched and
        summarised instead of being silently dropped or queued twice.
        """
        if self._params["outputMode"] in {"clip", "subtitle"}:
            self.toast.emit("片段和字幕需在对应视频中单独加入队列。", "warning")
            return
        rows = self._parsed_model.all_entries()
        if not rows:
            self.toast.emit("请先粘贴或导入链接，再批量加入队列。", "warning")
            return
        limit = self._params.get("heightLimit", 0)
        queued = 0
        skipped: dict[str, list[str]] = {}
        directory = str(self._params.get("saveDirectory") or "")

        def skip(reason: str, key: str) -> None:
            skipped.setdefault(reason, []).append(key)

        for e in rows:
            key = str(e.get("entryKey") or "")
            source = str(e.get("source") or "")
            mode = str(e.get("mode") or "single")
            if e.get("status") != "ready":
                skip("未解析成功", key)
                continue
            if source != "video" or mode == "share":
                skip("网盘分享", key)
                continue
            if e.get("channelVideo"):
                skip("需单独处理", key)
                continue
            part_url = self._explicit_batch_part(e)
            if part_url:
                e = dict(e, mode="single", subItems=[])
                mode = "single"
            subs = e.get("subItems") or []
            if mode in {"collection", "space", "favorites", "playlist", "douyin_series"}:
                skip("合集类", key)
                continue
            if mode == "parts" or len(subs) > 1:
                skip("多 P 视频", key)
                continue
            if e.get("isLive"):
                skip("直播须单独选择时长", key)
                continue
            if mode == "gallery":
                skip("需单独勾选的媒体", key)
                continue
            if mode not in {"single", "web"} or not e.get("canEnqueue", False):
                skip("未就绪或不可入队", key)
                continue
            if subs:
                # A web page lists its declared media as checked sub-items;
                # queue only those checked, selectable and downloadable items.
                sub_urls = self._private_sub_urls.get(key) or {}
                chosen = [s for s in subs if s.get("checked") and s.get("selectable", True)
                          and str(s.get("itemKey") or "") in sub_urls]
                if not chosen:
                    skip("需单独勾选的媒体", key)
                    continue
                hid = str(e.get("historyId") or "")
                added_here = failed_here = 0
                for s in chosen:
                    ik = str(s.get("itemKey") or "")
                    task = self._video_queue.enqueue(
                        url=sub_urls[ik], name=str(s.get("title") or e.get("title") or "网页媒体"),
                        directory=directory, height=None, operation="download_web_media",
                        reuse_pending=True)
                    if not task:
                        failed_here += 1
                        continue
                    if not task.get("already_pending"):
                        added_here += 1
                        if hid:
                            self._history_bridge.bind(hid, str(task["id"]))
                    s["checked"] = False
                    s["selectable"] = False
                    s["state"] = "done"
                if added_here or failed_here:
                    still = any(s.get("selectable", True) for s in subs)
                    queued += added_here
                    if failed_here:
                        skip(self._video_queue.error or "入队失败", key)
                    self._parsed_model.update_entry(
                        key,
                        {"subItems": subs,
                         "status": "ready" if still else "queued",
                         "statusText": f"已加入 {added_here} 个网页媒体。" if added_here else "没有新增媒体。",
                         "canEnqueue": still},
                        ["subItems", "selectedCount", "selectionSummary", "status", "statusText", "canEnqueue"])
                continue
            raw_url = self._private_urls.get(key, "")
            if not raw_url:
                skip("未就绪或不可入队", key)
                continue
            raw_url, authorized = self._execution_url(key)
            if part_url:
                raw_url = part_url
            if (not authorized and not reopen_url_for("video", raw_url)
                    and (urlsplit(raw_url).query or urlsplit(raw_url).fragment)):
                skip("临时地址不能写入下载队列", key)
                continue
            op = "download_web_media" if mode == "web" else "download"
            name = str(e.get("title") or e.get("displayHost") or "视频任务")
            hid = str(e.get("historyId") or "")
            reason = batch_parity.batch_skip_reason(e, batch_parity.primary_heights(e), limit)
            if reason:
                skip(reason, key)
                continue
            try:
                extra = (self._bulk_episode_extra(raw_url, name, str(e.get("author") or ""),
                                                  "", e.get("outputIndex"), False)
                         if op == "download" else {})
            except ValueError:
                skip("批量命名规则无效", key)
                continue
            # The classic bulk action never attaches single-video attachments
            # and never carries the clip/subtitle selection of one episode.
            task = self._video_queue.enqueue(
                url=raw_url, reuse_pending=True, name=name, directory=directory,
                height=None, operation=op, **extra)
            if not task:
                skip(self._video_queue.error or "入队失败", key)
                continue
            tid = str(task["id"])
            if not task.get("already_pending"):
                queued += 1
                if hid:
                    self._history_bridge.bind(hid, tid)
                self._parsed_model.update_entry(
                    key, {"status": "queued", "statusText": "已批量加入下载队列。", "canEnqueue": False},
                    ["status", "statusText", "canEnqueue"])
                self.entryEnqueued.emit(key, f"video:{tid}")
            else:
                skip("已在队列中", key)
        self._rebuild_queue_model()
        summary = batch_parity.format_batch_summary(queued, skipped)
        self._batch_report = {"summary": summary, "queued": queued, "skipped": skipped}
        self._refresh_batch_preview()
        self.toast.emit(summary, "info" if queued else "warning")

    @Slot(str)
    def openInPan(self, entryKey: str) -> None:
        entry = self._parsed_model.get_entry(entryKey)
        raw_url = self._private_urls.get(entryKey, "")
        if not entry or not raw_url:
            return
        if entry["source"] == "telegram":
            self._accounts._telegram(raw_url)
            return
        pwd = self._private_passwords.get(entryKey, "")
        self.panLoadShare(str(entry["source"]), raw_url, pwd, False)
        if self._pan_open_status == "confirm_required":
            self.toast.emit("解析磁力或种子会连接其他节点，请确认后继续。", "warning")

    @Slot(str)
    def openInDetail(self, entryKey: str) -> None:
        self.activateEntry(entryKey)
        self.navigate("entry")

    # ---- B. Inspector, Params, Theme/Render, Route ----
    @Slot(bool)
    def setInspectorOpen(self, open_: bool) -> None:
        b = bool(open_)
        if self._inspector_open != b:
            self._inspector_open = b
            if b and self._island_expanded:
                self._island_expanded = False
                self.islandExpandedChanged.emit()
            self.inspectorOpenChanged.emit()

    @Slot()
    def toggleInspector(self) -> None:
        self.setInspectorOpen(not self._inspector_open)

    def _output_confirm_size_label(self, plan: dict[str, Any]) -> str:
        items = plan.get("items") or []
        if items and all(item.get("skipped") for item in items):
            return "无需额外空间（将跳过）"
        known = int(plan.get("knownBytes") or 0)
        unknown_count = int(plan.get("unknownCount") or 0)
        if known <= 0:
            return "待定"
        if unknown_count > 0:
            return f"已知约 {format_size_bytes(known)}（另有 {unknown_count} 项待定）"
        if plan.get("unknown"):
            return f"约 {format_size_bytes(known)}（另有项待定）"
        return f"约 {format_size_bytes(known)}"

    def _directory_collision_signature(self, directory: str, stem: str) -> list[str]:
        if not directory or not stem:
            return []
        try:
            folder = Path(directory)
            if not folder.is_dir():
                return []
            prefix = stem.casefold()
            matched = []
            for child in folder.iterdir():
                if child.name.casefold().startswith(prefix):
                    matched.append(child.name)
                    if len(matched) >= 32:
                        break
            return sorted(matched)
        except OSError:
            return []

    def _build_output_confirmation(self, entry_key: str) -> tuple[dict[str, Any], list[dict[str, Any]], str, str, str]:
        """Build a sanitized preview dict and private enqueue requests from one plan."""
        import uuid

        key = str(entry_key or self._selected_entry_key or "")
        save_dir = str(self._params.get("saveDirectory") or "")
        conflict = str(self._params.get("conflict") or "rename")
        base_public: dict[str, Any] = {
            "open": True,
            "token": "",
            "entryKey": key,
            "itemKey": "",
            "title": "",
            "directory": save_dir,
            "names": [],
            "displayNames": [],
            "items": [],
            "count": 0,
            "total": None,
            "knownBytes": 0,
            "unknown": True,
            "unknownCount": 0,
            "sizeLabel": "待定",
            "free": 0,
            "freeLabel": format_size_bytes(0),
            "conflict": conflict,
            "conflictLabel": "跳过已有同名" if conflict == "skip" else "重名自动重命名",
            "warnings": [],
            "error": "",
            "canSubmit": False,
            "stale": False,
        }

        def fail(reason: str) -> tuple[dict[str, Any], list[dict[str, Any]], str, str, str]:
            base_public["error"] = reason
            base_public["canSubmit"] = False
            return base_public, [], "", "", ""

        entry = self._parsed_model.get_entry(key)
        if not entry:
            return fail("请先选择一个已解析的作品。")
        base_public["title"] = str(entry.get("title") or "")
        if entry.get("status") != "ready" or not entry.get("canEnqueue"):
            return fail("当前作品尚未就绪或不可加入队列。")
        if entry.get("focusFailed"):
            return fail("当前焦点集的档位读取失败，请重新读取或取消勾选该集。")
        output_mode = str(self._params.get("outputMode") or "video")
        if output_mode in {"comments", "live"}:
            return fail("当前模式暂不支持自定义输出预览，请直接点击「下载」。")
        modes_by_key = {str(m.get("key")): m for m in (self._param_options.get("outputModes") or [])}
        active_mode = modes_by_key.get(output_mode)
        if active_mode is not None and not active_mode.get("enabled"):
            return fail(str(active_mode.get("reason") or "当前输出模式不可用。"))
        if entry.get("channelVideo") and output_mode != "video":
            return fail("网页播放版仅支持视频成品。")

        subs = entry.get("subItems") or []
        target_item: dict[str, Any] | None = None
        item_key = ""
        sub_urls = (self._gallery_urls(entry) if entry.get("mode") == "gallery"
                    else self._private_sub_urls.get(key) or {})
        if subs:
            if entry.get("mode") == "gallery":
                return fail("图集请直接点击「下载」或使用图集选择面板。")
            checked, link_error = self._selected_download_items(subs, sub_urls)
            if link_error:
                return fail(link_error)
            if not checked:
                return fail("请先勾选 1 集后再自定义输出。")
            if len(checked) > 1:
                return fail("当前已勾选多集，请直接点击「下载」批量下载，或只勾选 1 集后自定义输出。")
            target_item = checked[0]
            item_key = str(target_item.get("itemKey") or "")
            raw_url = str(sub_urls.get(item_key) or "")
            if not raw_url:
                return fail("缺少所选分集的执行链接。")
            base_public["itemKey"] = item_key
            base_public["title"] = str(target_item.get("title") or base_public["title"])
            if output_mode == "video" and target_item.get("qualityState") in {"loading", "failed"}:
                return fail("请等待所选分集读取完成，或重新读取后重试。")
        else:
            if not self._private_urls.get(key):
                return fail("缺少作品执行链接，请重新解析。")
            raw_url, authorized = self._execution_url(key)
            if (not authorized and not reopen_url_for("video", raw_url)
                    and (urlsplit(raw_url).query or urlsplit(raw_url).fragment)):
                return fail("请使用作品页链接，临时地址不能写入下载队列。")

        qh = int(self._params.get("qualityHeight", -1))
        height = qh if qh > 0 else None
        codec = str(self._params.get("videoCodec", "")) or None
        policy = str(self._params.get("policy", "")) or None
        qualities = (target_item.get("qualities") if target_item else entry.get("qualities")) or []
        if output_mode == "video" and height and qualities and not any(
                isinstance(q, dict) and q.get("value") == height for q in qualities):
            return fail("已读取的画质中没有该档位，请重新选择。")
        if output_mode == "video" and codec and height:
            option = next((q for q in qualities if isinstance(q, dict) and q.get("value") == height), {})
            if option.get("codecs") and codec not in option["codecs"]:
                return fail("这档画质没有所选编码，请恢复默认编码或切换画质。")

        selected_size: int | None = None
        if output_mode == "video" and not codec and not policy and height:
            q_match = next((q for q in qualities if isinstance(q, dict) and q.get("value") == height), {})
            if type(q_match.get("sizeBytes")) is int and q_match["sizeBytes"] > 0:
                selected_size = q_match["sizeBytes"]

        is_bili = False
        try:
            is_bili = bilibili.video_ref(raw_url) is not None
        except bilibili.PartError:
            is_bili = False

        plan_entry: dict[str, Any] = {
            "title": str((target_item or entry).get("title") or entry.get("title") or ""),
            "author": str(entry.get("author") or ""),
            "episodeTitle": str(entry.get("episodeTitle") or entry.get("outputCollection") or (
                entry.get("title") if target_item else "")),
            "outputIndex": (target_item.get("number") if target_item else entry.get("outputIndex")),
            "availableTracks": dict((target_item or entry).get("availableTracks") or entry.get("availableTracks") or {}),
            "biliVideo": is_bili,
            "durationMs": int((target_item or entry).get("durationMs") or entry.get("durationMs") or -1),
            "audioAvailable": (target_item or entry).get("audioAvailable", True),
            "audioStreams": (target_item or entry).get("audioStreams"),
            "selectedSizeBytes": selected_size,
            "executionUrl": raw_url,
        }
        try:
            plan = batch_parity.output_confirmation_plan(plan_entry, self._params, save_dir, height)
        except (ValueError, OSError, clip_download.ClipError) as exc:
            message = "请检查保存目录与可用空间。" if isinstance(exc, OSError) else str(exc)
            return fail(message)

        stem = str((plan.get("preview") or {}).get("stem") or "")
        snapshot_payload = {
            "entryKey": key,
            "itemKey": item_key,
            "workId": str((target_item or entry).get("workId") or ""),
            "part": (target_item or entry).get("part"),
            "urlHash": hashlib.sha256(raw_url.encode("utf-8")).hexdigest(),
            "authGen": self._auth_generation,
            "outputMode": output_mode,
            "qualityHeight": height,
            "videoCodec": codec or "",
            "policy": policy or "",
            "audioFormatId": str(self._params.get("audioFormatId") or ""),
            "subtitleTrack": str(self._params.get("subtitleTrack") or ""),
            "clipStart": str(self._params.get("clipStart") or ""),
            "clipEnd": str(self._params.get("clipEnd") or ""),
            "danmakuArea": int(self._params.get("danmakuArea") or 0),
            "namingTemplate": str(self._params.get("namingTemplate") or ""),
            "conflict": conflict,
            "withCover": bool(self._params.get("withCover")),
            "withSubtitle": bool(self._params.get("withSubtitle")),
            "withDanmaku": bool(self._params.get("withDanmaku")),
            "saveDirectory": save_dir,
            "collisions": self._directory_collision_signature(save_dir, stem),
        }
        snapshot = hashlib.sha256(
            json.dumps(snapshot_payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        token = uuid.uuid4().hex if plan.get("canSubmit") else ""
        public = dict(base_public)
        public.update({
            "token": token,
            "names": list(plan.get("names") or []),
            "displayNames": list(plan.get("displayNames") or []),
            "items": [dict(item) for item in (plan.get("items") or [])],
            "count": int(plan.get("count") or 0),
            "total": plan.get("total"),
            "knownBytes": int(plan.get("knownBytes") or 0),
            "unknown": bool(plan.get("unknown")),
            "unknownCount": int(plan.get("unknownCount") or 0),
            "sizeLabel": self._output_confirm_size_label(plan),
            "free": int(plan.get("free") or 0),
            "freeLabel": format_size_bytes(int(plan.get("free") or 0)),
            "warnings": list(plan.get("warnings") or []),
            "error": str(plan.get("error") or ""),
            "canSubmit": bool(plan.get("canSubmit")),
        })
        return public, list(plan.get("requests") or []), snapshot, token, item_key

    @Slot(result=bool)
    @Slot(str, result=bool)
    def openOutputConfirmation(self, entryKey: str = "") -> bool:
        key = str(entryKey or self._selected_entry_key or "")
        entry = self._parsed_model.get_entry(key)
        public, requests, snapshot, token, item_key = self._build_output_confirmation(key)
        self._output_confirm_open = True
        self._output_confirm_entry_key = key
        self._output_confirm_item_key = item_key
        self._output_confirm_history_id = str((entry or {}).get("historyId") or "")
        self._output_confirm = public
        self._output_confirm_requests = requests
        self._output_confirm_snapshot = snapshot
        self._output_confirm_token = token
        self.outputConfirmChanged.emit()
        return bool(public.get("canSubmit"))

    @Slot(result=bool)
    def refreshOutputConfirmation(self, message: str = "") -> bool:
        if not self._output_confirm_open:
            return False
        key = self._output_confirm_entry_key or self._selected_entry_key
        entry = self._parsed_model.get_entry(key)
        public, requests, snapshot, token, item_key = self._build_output_confirmation(key)
        if message:
            warnings = list(public.get("warnings") or [])
            if message not in warnings:
                warnings.insert(0, message)
            public["warnings"] = warnings
            public["stale"] = True
        self._output_confirm_item_key = item_key
        self._output_confirm_history_id = str((entry or {}).get("historyId") or "")
        self._output_confirm = public
        self._output_confirm_requests = requests
        self._output_confirm_snapshot = snapshot
        self._output_confirm_token = token
        self.outputConfirmChanged.emit()
        return bool(public.get("canSubmit"))

    @Slot()
    def closeOutputConfirmation(self) -> None:
        was_open = self._output_confirm_open
        self._output_confirm_open = False
        self._output_confirm = {}
        self._output_confirm_token = ""
        self._output_confirm_snapshot = ""
        self._output_confirm_requests = []
        self._output_confirm_entry_key = ""
        self._output_confirm_item_key = ""
        self._output_confirm_history_id = ""
        if was_open:
            self.outputConfirmChanged.emit()

    @Slot(str, result=bool)
    def submitOutputConfirmation(self, token: str) -> bool:
        if not self._output_confirm_open or self._output_confirm_submitting:
            return False
        supplied = str(token or "")
        if not supplied or not self._output_confirm_token or supplied != self._output_confirm_token:
            self.refreshOutputConfirmation("确认已失效，请核对最新预览后再提交。")
            return False
        self._output_confirm_submitting = True
        old_snapshot = self._output_confirm_snapshot
        entry_key = self._output_confirm_entry_key
        history_id = self._output_confirm_history_id
        self._output_confirm_token = ""
        try:
            public, requests, snapshot, new_token, item_key = self._build_output_confirmation(entry_key)
            if not public.get("canSubmit") or not requests:
                self._output_confirm = public
                self._output_confirm_requests = requests
                self._output_confirm_snapshot = snapshot
                self._output_confirm_token = new_token
                self._output_confirm_item_key = item_key
                self.outputConfirmChanged.emit()
                return False
            if snapshot != old_snapshot:
                public["stale"] = True
                warnings = list(public.get("warnings") or [])
                note = "作品、选项或保存目录已变化，请核对最新预览后再确认。"
                if note not in warnings:
                    warnings.insert(0, note)
                public["warnings"] = warnings
                self._output_confirm = public
                self._output_confirm_requests = requests
                self._output_confirm_snapshot = snapshot
                self._output_confirm_token = new_token
                self._output_confirm_item_key = item_key
                self.outputConfirmChanged.emit()
                return False
            try:
                tasks = self._video_queue.enqueue_outputs(requests)
            except (OSError, ValueError) as exc:
                reason = str(exc) if isinstance(exc, ValueError) else "无法入队，请检查保存目录与可用空间。"
                public["error"] = reason
                public["canSubmit"] = False
                self._output_confirm = public
                self._output_confirm_requests = []
                self._output_confirm_token = ""
                self.outputConfirmChanged.emit()
                return False
            if not tasks:
                public["error"] = self._video_queue.error or "无法入队，请检查队列、目录与可用空间。"
                public["canSubmit"] = False
                self._output_confirm = public
                self._output_confirm_requests = []
                self._output_confirm_token = ""
                self.outputConfirmChanged.emit()
                return False
            for task in tasks:
                if history_id:
                    self._history_bridge.bind(history_id, str(task["id"]))
            last_task_key = f"video:{tasks[-1]['id']}"
            entry = self._parsed_model.get_entry(entry_key)
            summary = f"已加入 {len(tasks)} 个输出任务。"
            if entry:
                subs = entry.get("subItems") or []
                if subs and item_key:
                    for s in subs:
                        if str(s.get("itemKey") or "") == item_key:
                            s["checked"] = False
                            s["selectable"] = False
                            s["state"] = "done"
                    still_selectable = any(s.get("selectable", True) for s in subs)
                    self._parsed_model.update_entry(
                        entry_key,
                        {
                            **(self._episode_patch(entry_key, subs) if entry.get("mode") in {"collection", "parts"}
                               else {"subItems": subs}),
                            "status": "ready" if still_selectable else "queued",
                            "statusText": summary,
                            "canEnqueue": still_selectable,
                        },
                        ["subItems", "selectedCount", "selectionSummary", "status", "statusText", "canEnqueue"],
                    )
                else:
                    self._parsed_model.update_entry(
                        entry_key,
                        {"status": "queued", "statusText": summary, "canEnqueue": False},
                        ["status", "statusText", "canEnqueue"],
                    )
            self.entryEnqueued.emit(entry_key, last_task_key)
            self.closeOutputConfirmation()
            self.setInspectorOpen(False)
            self.setSelectedTask(last_task_key)
            self._rebuild_queue_model()
            # entryEnqueued already identifies the accepted output in the island.
            return True
        finally:
            self._output_confirm_submitting = False

    _DOWNLOAD_PRESETS: tuple[dict[str, Any], ...] = (
        {
            "key": "daily", "label": "日常观看",
            "params": {"outputMode": "video", "qualityHeight": 1080, "withCover": False, "withSubtitle": False, "numberFiles": False},
        },
        {
            "key": "commute", "label": "通勤 MP3",
            "params": {"outputMode": "audio", "withCover": False, "withSubtitle": False, "numberFiles": False},
        },
        {
            "key": "course", "label": "课程收藏",
            "params": {"outputMode": "video", "qualityHeight": 1080, "withCover": True, "withSubtitle": True, "numberFiles": True},
        },
        {
            "key": "archive", "label": "原画收藏",
            "params": {"outputMode": "video", "qualityHeight": -1, "withCover": True, "withSubtitle": False, "numberFiles": True},
        },
    )

    @Property("QVariantList", constant=True)
    def downloadPresets(self) -> list[dict[str, Any]]:
        return [{"key": p["key"], "label": p["label"]} for p in self._DOWNLOAD_PRESETS]

    @Property(str, notify=paramsChanged)
    def activeDownloadPreset(self) -> str:
        for p in self._DOWNLOAD_PRESETS:
            if all(self._params.get(k) == v for k, v in p["params"].items()):
                return str(p["key"])
        return ""

    @Slot(str, result=bool)
    def applyDownloadPreset(self, presetKey: str) -> bool:
        target = next((p for p in self._DOWNLOAD_PRESETS if p["key"] == str(presetKey or "")), None)
        if not target:
            return False
        ok = self.updateParams(dict(target["params"]))
        if ok:
            self.toast.emit(f"已切换方案：{target['label']}", "info")
        return ok

    @Property("QVariantMap", notify=backfillHintChanged)
    def activeBackfillHint(self) -> dict[str, Any]:
        empty = {"hasSaved": False, "count": 0, "kinds": [], "text": ""}
        ek = self._selected_entry_key
        if not ek:
            return empty
        store = getattr(self._history_bridge, "store", None)
        if store is None:
            return empty
        entry = self._parsed_model.raw_entry(ek)
        if not entry or entry.get("status") != "ready":
            return empty
        raw_url = str(self._private_gallery_canon.get(ek) or self._private_urls.get(ek) or "")
        cid = ""
        if raw_url:
            try:
                info = domestic_share.identity(raw_url)
                canon = str(info.get("canonicalUrl") or raw_url).split("?", 1)[0].rstrip("/")
                cid = canon.rsplit("/", 1)[-1]
            except Exception:
                cid = ""
        if len(cid) < 6:
            return empty
        try:
            _cnt, entries = store.page(query=cid, limit=10)
        except Exception:
            return empty
        directories: dict[str, Any] = {}
        present = 0
        kinds: list[str] = []
        seen_k: set[str] = set()
        for h in entries:
            for f in getattr(h, "files", ()):
                try:
                    if f.state(directories) == "present":
                        present += 1
                        k = str(getattr(f, "spec", {}).get("kind") or "")
                        label = library.LABELS.get(k, "")
                        if label and label not in seen_k:
                            seen_k.add(label)
                            kinds.append(label)
                except Exception:
                    continue
        if present <= 0:
            return empty
        summary = " / ".join(kinds[:3]) if kinds else "成品文件"
        return {
            "hasSaved": True,
            "count": present,
            "kinds": kinds,
            "text": f"本地已有 {present} 个已保存文件（{summary}），可仅补缺项避免重复下载。",
        }

    @Slot("QVariantMap", result=bool)
    def updateParams(self, patch: dict[str, Any]) -> bool:
        allowed_keys = set(_default_params("").keys())
        for k in patch.keys():
            if k not in allowed_keys:
                msg = f"未知参数键：{k}"
                self._params_error = msg
                self.paramsErrorChanged.emit()
                self.paramRejected.emit(str(k), msg)
                return False
        cand = copy.deepcopy(self._params)
        cand.update(copy.deepcopy(patch))
        for _num_key in ("heightLimit", "liveSeconds", "qualityHeight", "danmakuArea"):
            if (_num_key in patch and isinstance(cand.get(_num_key), float)
                    and cand[_num_key].is_integer()):
                cand[_num_key] = int(cand[_num_key])
        if "conflict" in patch:
            cand["skipExisting"] = cand["conflict"] == "skip"
        elif "skipExisting" in patch:
            cand["conflict"] = "skip" if cand["skipExisting"] else "rename"
        checks = [
            ("subtitleTrack", isinstance(cand["subtitleTrack"], str), "请选择字幕轨道"),
            ("clipStart", all(isinstance(cand[k], str) and len(cand[k]) <= 16 for k in ("clipStart", "clipEnd")), "请填写起止时间"),
            ("outputMode", cand["outputMode"] in _VALID_OUTPUT_MODES, "不支持的输出模式"),
            ("heightLimit", isinstance(cand["heightLimit"], int) and not isinstance(cand["heightLimit"], bool) and cand["heightLimit"] in _VALID_HEIGHT_LIMITS, "画质上限超出枚举"),
            ("videoCodec", str(cand["videoCodec"]) in _VALID_CODECS, "不支持的视频编码"),
            ("policy", str(cand["policy"]) in _VALID_POLICIES, "不支持的源策略"),
            ("audioFormatId", str(cand["audioFormatId"]) == "" or (
                isinstance(cand["audioFormatId"], str)
                and re.fullmatch(r"[0-9]{1,12}", str(cand["audioFormatId"]))
            ), "所选音轨无效"),
            ("namingTemplate", str(cand["namingTemplate"]) in _VALID_TEMPLATES, "未知命名模板"),
            ("conflict", str(cand["conflict"]) in _VALID_CONFLICTS, "重名策略仅限 rename/skip"),
            ("danmakuArea", media_parity.valid_area(cand["danmakuArea"]), "弹幕区域无效"),
            ("withCover", type(cand["withCover"]) is bool, "附带封面开关无效"),
            ("withSubtitle", type(cand["withSubtitle"]) is bool, "附带字幕开关无效"),
            ("withDanmaku", type(cand["withDanmaku"]) is bool, "附带弹幕开关无效"),
            ("embedSubtitle", type(cand["embedSubtitle"]) is bool, "内嵌字幕开关无效"),
            ("localConcurrency", type(cand["localConcurrency"]) is int and 1 <= cand["localConcurrency"] <= 4, "本地并发必须在 1..4"),
            ("videoConnections", type(cand["videoConnections"]) is int and 1 <= cand["videoConnections"] <= 8, "视频连接数必须在 1..8"),
            ("localSpeedLimitKiB", type(cand["localSpeedLimitKiB"]) is int and 0 <= cand["localSpeedLimitKiB"] <= 1048576, "本地限速范围 0..1048576"),
            ("engineMaxConcurrent", isinstance(cand["engineMaxConcurrent"], int) and not isinstance(cand["engineMaxConcurrent"], bool) and 1 <= cand["engineMaxConcurrent"] <= 20, "引擎并发必须在 1..20"),
            ("engineSpeedLimitKB", isinstance(cand["engineSpeedLimitKB"], int) and not isinstance(cand["engineSpeedLimitKB"], bool) and 0 <= cand["engineSpeedLimitKB"] <= 1048576, "引擎限速范围 0..1048576"),
            ("engineMaxAutoRetries", isinstance(cand["engineMaxAutoRetries"], int) and not isinstance(cand["engineMaxAutoRetries"], bool) and 0 <= cand["engineMaxAutoRetries"] <= 20, "自动重试必须在 0..20"),
            ("webConnections", isinstance(cand["webConnections"], int) and not isinstance(cand["webConnections"], bool) and 1 <= cand["webConnections"] <= 8, "直链连接数必须在 1..8"),
            ("webSpeedLimitKiB", isinstance(cand["webSpeedLimitKiB"], int) and not isinstance(cand["webSpeedLimitKiB"], bool) and 0 <= cand["webSpeedLimitKiB"] <= 1048576, "直链限速范围 0..1048576"),
            ("liveSeconds", live_capture.valid(cand["liveSeconds"]), "直播时长必须为 1–360 分钟的整分钟"),
            ("proxyMode", cand["proxyMode"] == "system-readonly", "代理配置当前为系统只读"),
        ]
        for key, ok, reason in checks:
            if not ok:
                self._params_error = reason
                self.paramsErrorChanged.emit()
                self.paramRejected.emit(key, reason)
                return False
        if str(cand["audioFormatId"] or ""):
            current = self._parsed_model.get_entry(self._selected_entry_key) or {}
            streams = current.get("audioStreams")
            if isinstance(streams, list):
                ids = {str(r.get("format_id") or "") for r in streams if isinstance(r, dict)}
                if str(cand["audioFormatId"]) not in ids:
                    reason = "所选音轨不在当前视频的可用音轨中"
                    self._params_error = reason
                    self.paramsErrorChanged.emit()
                    self.paramRejected.emit("audioFormatId", reason)
                    return False
        if "outputMode" in patch:
            current = self._parsed_model.get_entry(self._selected_entry_key) or {}
            if cand["outputMode"] in {"audio", "original_audio"} and current and current.get("audioAvailable") is False:
                reason = "当前视频没有可用音轨"
                self._params_error = reason
                self.paramsErrorChanged.emit()
                self.paramRejected.emit("outputMode", reason)
                return False
            modes = {str(m.get("key")): m for m in (self._param_options.get("outputModes") or [])}
            option = modes.get(str(cand["outputMode"]))
            if option is not None and not option.get("enabled"):
                reason = str(option.get("reason") or "当前作品不支持该输出模式")
                self._params_error = reason
                self.paramsErrorChanged.emit()
                self.paramRejected.emit("outputMode", reason)
                return False
        if cand["embedSubtitle"] and not cand["withSubtitle"]:
            reason = "内嵌字幕需要同时附带字幕"
            self._params_error = reason
            self.paramsErrorChanged.emit()
            self.paramRejected.emit("embedSubtitle", reason)
            return False
        if int(cand["webSpeedLimitKiB"]) > 0 and int(cand["webConnections"]) != 1:
            if "webSpeedLimitKiB" in patch and "webConnections" not in patch:
                cand["webConnections"] = 1
            else:
                reason = "启用直链限速（>0 KiB/s）时连接数必须为 1"
                self._params_error = reason
                self.paramsErrorChanged.emit()
                self.paramRejected.emit("webConnections", reason)
                return False

        _engine_before = {k: self._params[k] for k in pan_parity.PARAM_TO_ENGINE}
        if patch.keys() & pan_parity.PARAM_TO_ENGINE.keys():
            _schedule_reject = self._pan_settings.reject_reason(patch)
            if _schedule_reject:
                # The engine bridge refused the edit (busy with another save,
                # offline, or invalid): do not pretend it took effect.
                self._params_error = _schedule_reject
                self.paramsErrorChanged.emit()
                self.toast.emit(_schedule_reject, "warning")
                return False
        if not self._persist_param_changes(cand, set(patch)):
            return False
        self._params = cand
        self._apply_transfer_limits()
        if patch.keys() & _TRANSFER_BOUNDS.keys():
            self._rebuild_queue_model()
        if patch.keys() & {"heightLimit", "namingTemplate", "outputMode", "conflict", "saveDirectory"}:
            self._refresh_batch_preview()
        if "saveDirectory" in patch and any(e.get("mode") == "gallery" for e in self._parsed_model.all_entries()):
            self.galleryPlan(str(getattr(self, "_last_gallery_choice", "all") or "all"))
        if patch.keys() & pan_parity.PARAM_TO_ENGINE.keys():
            self._push_engine_settings(patch, _engine_before)
        self._params_error = ""
        self._sync_param_options_for_entry(self._selected_entry_key)
        self.paramOptionsChanged.emit()
        self.paramsChanged.emit()
        self.paramsErrorChanged.emit()
        if self._output_confirm_open:
            self.refreshOutputConfirmation()
        return True

    def _persist_param_changes(self, values, keys, *, reset=False) -> bool:
        """Commit both sections together before changing the active queue or UI."""
        changes = {}
        if keys & _TRANSFER_BOUNDS.keys() or reset:
            limits = self._settings.get("local_transfer")
            limits = dict(limits) if isinstance(limits, dict) else {}
            limits.update({key: values[key] for key in _TRANSFER_BOUNDS})
            changes["local_transfer"] = limits
        if "skipExisting" in keys:
            keys.add("conflict")
        # Persist only explicit edits. The current episode may have temporarily
        # selected a different mode or quality from the user's preferences.
        config = keys.intersection(media_parity.CONFIG_PARAM_KEYS)
        if config or reset:
            old = self._settings.get("workbench_params")
            saved = dict(old) if isinstance(old, dict) else {}
            if reset:
                for key in media_parity.CONFIG_PARAM_KEYS:
                    saved.pop(key, None)
            else:
                saved.update({key: values[key] for key in config})
            changes["workbench_params"] = saved
        if not changes or self._settings.update(changes):
            return True
        reason = self._settings.error or "无法保存设置，请检查数据目录写入权限。"
        self._params_error = reason
        self.paramsErrorChanged.emit()
        self.paramRejected.emit("settings", reason)
        self.toast.emit(reason, "error")
        return False

    @staticmethod
    def _valid_config_param(key: str, value: Any) -> bool:
        if key == "outputMode":
            return isinstance(value, str) and value in _VALID_OUTPUT_MODES
        if key == "qualityHeight":
            return type(value) is int and -1 <= value <= 16384
        if key == "heightLimit":
            return type(value) is int and value in _VALID_HEIGHT_LIMITS
        if key == "videoCodec":
            return isinstance(value, str) and value in _VALID_CODECS
        if key == "policy":
            return isinstance(value, str) and value in _VALID_POLICIES
        if key == "namingTemplate":
            return isinstance(value, str) and value in _VALID_TEMPLATES
        if key == "conflict":
            return isinstance(value, str) and value in _VALID_CONFLICTS
        if key in {"withCover", "withSubtitle", "withDanmaku", "embedSubtitle"}:
            return type(value) is bool
        if key == "danmakuArea":
            return media_parity.valid_area(value)
        return False

    @Slot(str)
    def _on_settings_changed(self, key: str) -> None:
        """Apply a changed explicit preference to the active workbench entry."""
        if key != "video_default_output":
            return
        pref = media_parity.preference_mode(self._settings.get(key))
        if pref == self._default_output_pref:
            return
        self._default_output_pref = pref
        if not self._selected_entry_key:
            self._params["outputMode"] = pref
            self.paramsChanged.emit()
            return
        modes = {str(m.get("key")): m for m in (self._param_options.get("outputModes") or [])}
        enabled = {k: bool(m.get("enabled")) for k, m in modes.items()}
        target = pref if enabled.get(pref) else media_parity.fallback_mode(enabled, prefer=pref)
        if not enabled.get(target):
            return
        if self._params.get("outputMode") != target:
            self._params["outputMode"] = target
            self._sync_param_options_for_entry(self._selected_entry_key)
            self.paramOptionsChanged.emit()
            self.paramsChanged.emit()

    def _apply_transfer_limits(self) -> None:
        worker = self._video_queue.web_worker
        worker.web_connections = self._params["webConnections"]
        worker.web_limit_kib = self._params["webSpeedLimitKiB"]
        self._video_queue.configure_transport(slots=self._params["localConcurrency"],
                                              connections=self._params["videoConnections"],
                                              limit_kib=self._params["localSpeedLimitKiB"])

    @Slot()
    def resetParams(self) -> None:
        defaults = _default_params(self._pan_dirs.video_dir)
        defaults["outputMode"] = self._default_output_pref
        if not self._persist_param_changes(defaults, set(), reset=True):
            return
        self._params = defaults
        self._apply_transfer_limits()
        self._rebuild_queue_model()
        self._sync_param_options_for_entry(self._selected_entry_key)
        self._params_error = ""
        self.paramsChanged.emit()
        self.paramsErrorChanged.emit()

    @Slot(str)
    def chooseDirectory(self, target: str) -> None:
        lane = "pan" if target == "pan" else "video"
        current = self._pan_dirs.for_target(lane) if lane == "pan" else str(self._params["saveDirectory"])
        folder = QFileDialog.getExistingDirectory(None, "选择保存目录", current)
        if not folder:
            return
        ok, problem = self._pan_dirs.choose(lane, folder)
        if not ok:
            self.toast.emit(problem, "error")
            return
        if lane == "video":
            self._params["saveDirectory"] = self._pan_dirs.video_dir
        else:
            # Idle engines take the new -download now; running ones keep their
            # active transfers and resync on the next start/reconnect.
            self._pan_dirs.sync_engine(self._engine)
        # paramsChanged refreshes the pan destination and panParams.
        self.paramsChanged.emit()
        self.toast.emit(f"已更新保存目录：{folder}", "success")

    @Slot(str)
    def setThemeTier(self, tier: str) -> None:
        if tier not in _VALID_THEMES:
            return
        if tier == "night":
            self._settings.set("theme", "dark")
        elif tier == "day":
            self._settings.set("theme", "light")
        # contrast stays session-only per DESIGN_SYSTEM Section 9
        if self._theme_tier != tier:
            self._theme_tier = tier
            self.themeTierChanged.emit()

    @Slot(str)
    def setRenderTier(self, tier: str) -> None:
        if tier not in _VALID_RENDER_TIERS:
            return
        if "software" in self._graphics_api_name.lower() and tier != "safe":
            tier = "safe"
        if self._render_tier != tier:
            self._render_tier = tier
            self.renderTierChanged.emit()

    @Slot(bool)
    def setClipboardWatch(self, enabled: bool) -> None:
        flag = bool(enabled)
        self._settings.set("clipboard_watch", flag)
        if not flag:
            self.dismissClipboardOffer()
        self._clipboard_watcher.set_enabled(flag)
        self.clipboardWatchChanged.emit()

    @Slot(str)
    def navigate(self, route: str) -> None:
        if route not in _VALID_ROUTES or self._active_route == route:
            return
        self._queue_model.picking = False
        if self._private_pending_relocate.get("queueKey"):
            self._clear_pending_relocate()
        self._active_route = route
        default_region = {"entry": "dock", "pan": "panFiles", "queue": "queue", "history": "history", "comic": "comic", "files": "files", "library": "library"}[route]
        if self._focus_region != default_region:
            self._focus_region = default_region
            self.focusRegionChanged.emit()
        self.activeRouteChanged.emit()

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

    def _set_episode_keyboard_key(self, item_key: str) -> None:
        """Update the keyboard cursor over the selected entry's sub-items."""
        key = str(item_key or "")
        if self._episode_keyboard_key != key:
            self._episode_keyboard_key = key
            self.episodeKeyboardKeyChanged.emit()

    def _reset_episode_cursor(self, entry: dict[str, Any] | None) -> None:
        """Re-anchor the cursor on the entry's focused/current sub-item.

        Called when the selected entry changes so the cursor never points at
        another entry's item.  It is a cursor only and never toggles checked.
        """
        subs = (entry or {}).get("subItems") or []
        if not subs:
            self._set_episode_keyboard_key("")
            return
        candidates = (str((entry or {}).get("focusItemKey") or ""),
                      next((str(s.get("itemKey") or "") for s in subs if s.get("current")), ""),
                      str(subs[0].get("itemKey") or ""))
        keys = {str(s.get("itemKey") or "") for s in subs if s.get("itemKey")}
        self._set_episode_keyboard_key(next((k for k in candidates if k and k in keys), ""))

    # ---- C. Queue & Floating Island ----
    @Slot(str)
    def setSelectedTask(self, taskKey: str) -> None:
        self._selected_task_key = taskKey
        self._queue_model.set_selected_key(taskKey)
        self.selectedTaskKeyChanged.emit()
        self._sync_queue_derived()

    @Slot(str)
    def pauseTask(self, taskKey: str) -> None:
        if ":" not in taskKey:
            return
        eng, tid = taskKey.split(":", 1)
        if eng == "video" and tid in self._video_queue.tasks:
            self._video_queue.pause(tid)
        elif eng == "pan":
            if self._engine_online:
                self._engine.request("pause", {"id": tid})
            else:
                self.toast.emit("网盘引擎未连接，无法暂停任务。", "warning")

    @Slot(str)
    def resumeTask(self, taskKey: str) -> None:
        if ":" not in taskKey:
            return
        eng, tid = taskKey.split(":", 1)
        if eng == "video" and tid in self._video_queue.tasks:
            task = self._video_queue.tasks[tid]
            share_id = channels.code(task.get("url"))
            if (task.get("site_video") and task.get("status") in {"paused", "failed", "cancelled"}
                    and (tid not in self._video_queue.site_sources or task["status"] == "failed")):
                self._accounts.sites.launch(site_media.identify(task["url"])[0], "pick", task=tid)
                return
            if (share_id and task.get("operation", "download") == "download"
                    and task.get("status") in {"paused", "failed", "cancelled"}
                    and (share_id not in self._video_queue.channel_sources or task.get("status") == "failed")):
                self._open_channel_window(task["url"], task_id=tid)
                return
            if (task.get("status") in {"paused", "failed", "cancelled"}
                    and network_retry.needs_repaste(self._video_queue, task)):
                self.navigate("entry")
                self.toast.emit("请重新粘贴完整链接并确认下载。原任务已保留。", "info")
                return
            self._video_queue.retry(tid)
        elif eng == "pan":
            if self._pan_recovery.submitted(tid):
                self.toast.emit("该任务已尝试恢复，请先核对队列。如状态未更新，请重新连接网盘。", "warning")
            elif self._engine_online:
                self._engine.request("resume", {"id": tid})
            else:
                self.toast.emit("网盘引擎未连接，无法继续任务。", "warning")

    @Slot(str)
    def retryTask(self, taskKey: str) -> None:
        self.resumeTask(taskKey)

    @Slot(str)
    def cancelTask(self, taskKey: str) -> None:
        if taskKey.startswith("video:"):
            tid = taskKey.split(":", 1)[1]
            if tid in self._video_queue.tasks:
                self._video_queue.cancel(tid)

    @Slot(str, int)
    def setTaskLimit(self, taskKey: str, kib: int) -> None:
        if taskKey.startswith("video:") and not self._video_queue.set_limit(taskKey.split(":", 1)[1], kib):
            self.toast.emit("未能调整任务限速，请检查任务状态。", "error")
        else:
            self._rebuild_queue_model()

    @Slot(str, int)
    def setTaskPriority(self, taskKey: str, level: int) -> None:
        if taskKey.startswith("video:"):
            tid = taskKey.split(":", 1)[1]
            self._video_queue.set_priority(tid, 1 if level else 0)

    _REMOVABLE_QUEUE_STATUSES = frozenset({"completed", "failed", "cancelled", "paused", "skipped"})

    @Slot(str)
    def removeCompletedTask(self, taskKey: str) -> None:
        if taskKey.startswith("video:"):
            tid = taskKey.split(":", 1)[1]
            self._video_queue.remove_completed(tid)

    def _remove_pan_records(self, ids, callback):
        # removeMany has a single deleteFile flag for the entire request.
        groups = {False: [], True: []}
        for tid in ids:
            raw = self._pan_tasks_raw.get(tid, {})
            status = raw.get("status")
            if status not in self._REMOVABLE_QUEUE_STATUSES:
                return False
            groups[status in {"paused", "failed", "cancelled"} and not raw.get("skipped")].append(tid)
        remaining = sum(bool(group) for group in groups.values())
        failures = []

        def finished(result, error):
            nonlocal remaining
            if error:
                failures.append(error)
            remaining -= 1
            if not remaining:
                callback(result, failures[0] if failures else None)

        for delete_partial, group in groups.items():
            if group:
                self._engine.request("removeMany", {"ids": group, "deleteFile": delete_partial}, finished)
        return True

    @Slot(str, result=bool)
    def removeTask(self, taskKey: str) -> bool:
        """Discard unfinished content and preserve completed files and history."""
        if not isinstance(taskKey, str) or ":" not in taskKey:
            return False
        eng, tid = taskKey.split(":", 1)
        row = self._queue_model.get_task(taskKey)
        status = str(row.get("status") or "") if row else ""
        if not status:
            if eng == "video":
                status = str(self._video_queue.tasks.get(tid, {}).get("status") or "")
            elif eng == "pan":
                status = str(self._pan_tasks_raw.get(tid, {}).get("status") or "")
        if status not in self._REMOVABLE_QUEUE_STATUSES:
            self.toast.emit("进行中或等待中的任务请先暂停或取消后再移出。", "warning")
            return False
        if eng == "video":
            ok = self._video_queue.remove_tasks([tid])
            if ok:
                self.toast.emit("已移出任务，成品和历史已保留。", "info")
            else:
                self.toast.emit("未能移出该任务记录，请检查队列状态。", "warning")
            return bool(ok)
        if eng == "pan":
            if not self._engine_online:
                self.toast.emit("网盘引擎未连接，暂无法移出网盘任务记录。", "warning")
                return False

            def _on_removed(_result: Any, error: Any) -> None:
                if error:
                    self.toast.emit("未能移出网盘任务记录，请稍后重试。", "warning")
                else:
                    self.toast.emit("已移出任务，成品和历史已保留。", "info")

            return self._remove_pan_records([tid], _on_removed)
        return False

    @Slot()
    def clearVisibleCompleted(self) -> None:
        self.clearCompletedTasks(set(self._queue_model.visible_completed_keys()))

    @Slot(result=int)
    def clearCompletedTasks(self, visible=None) -> int:
        """Persistently clear all completed queue records. Never deletes files or history."""
        video_ids = [
            tid for tid, task in self._video_queue.tasks.items()
            if task.get("provider") == "video"
            and task.get("status") == "completed"
            and (visible is None or f"video:{tid}" in visible)
            and tid not in self._video_queue.active
        ]
        pan_ids = [
            tid for tid, task in self._pan_tasks_raw.items()
            if task.get("status") == "completed"
            and (visible is None or f"pan:{tid}" in visible)
        ]
        if not video_ids and not pan_ids:
            return 0
        removed_count = 0
        video_failed = False
        if video_ids:
            self._batch_active = True
            try:
                if self._video_queue.remove_completed_many(video_ids):
                    removed_count += len(video_ids)
                else:
                    video_failed = True
            finally:
                self._batch_active = False
                self._rebuild_queue_model()
        if video_failed:
            self.toast.emit("未能清除已完成的本地记录，请检查队列状态。", "warning")
        elif removed_count:
            self.toast.emit(f"已清除 {removed_count} 项本地记录，硬盘文件和历史已保留。", "info")
        if pan_ids and not self._engine_online:
            self.toast.emit("网盘引擎未连接，暂无法清除已完成的网盘记录。", "warning")
        elif pan_ids:
            def _on_cleared(_result: Any, error: Any) -> None:
                if error:
                    self.toast.emit("未能清除已完成的网盘记录，请稍后重试。", "warning")
                else:
                    self.toast.emit("已清除已完成的网盘记录，硬盘文件和历史已保留。", "info")

            if visible is None:
                self._engine.request("clearCompleted", {}, _on_cleared)
            else:
                self._engine.request("removeMany", {"ids": pan_ids, "deleteFile": False}, _on_cleared)
            removed_count += len(pan_ids)
        return removed_count

    @Slot(result=str)
    def pickedRemovableSnapshot(self) -> str:
        snapshot = {}
        for key in self._queue_model.picked_removable_keys():
            engine, tid = key.split(":", 1)
            tasks = self._video_queue.tasks if engine == "video" else self._pan_tasks_raw
            raw = tasks.get(tid)
            if not raw or raw.get("status") != self._queue_model.get_task(key).get("status"):
                return ""
            snapshot[key] = (raw["status"], bool(raw.get("skipped")))
        return json.dumps(snapshot, sort_keys=True)

    @Slot(str, result=int)
    def removePickedTasks(self, expected: str) -> int:
        keys = self._queue_model.picked_removable_keys()
        if not keys or not expected or expected != self.pickedRemovableSnapshot():
            self.toast.emit("勾选的任务已变化，请重新确认。", "warning")
            return 0
        video_ids = [k.split(":", 1)[1] for k in keys if k.startswith("video:")]
        pan_ids = [k.split(":", 1)[1] for k in keys if k.startswith("pan:")]
        removed = 0
        if video_ids:
            self._batch_active = True
            try:
                if self._video_queue.remove_tasks(video_ids):
                    removed += len(video_ids)
                else:
                    self.toast.emit("未能移出所选本地任务，请检查队列状态。", "warning")
            finally:
                self._batch_active = False
                self._rebuild_queue_model()
        if removed:
            self.toast.emit(f"已移出 {removed} 项本地记录，成品和历史已保留。", "info")
        if pan_ids:
            if not self._engine_online:
                self.toast.emit("网盘引擎未连接，暂无法移出所选网盘记录。", "warning")
            else:
                def _on_pan_batch(_result: Any, error: Any) -> None:
                    if error:
                        self.toast.emit("未能移出所选网盘记录，请稍后重试。", "warning")
                    else:
                        self.toast.emit(f"已移出 {len(pan_ids)} 项网盘记录，成品和历史已保留。", "info")

                if self._remove_pan_records(pan_ids, _on_pan_batch):
                    removed += len(pan_ids)
                else:
                    self.toast.emit("网盘任务已变化，请重新核对。", "warning")
        return removed

    @Slot(str)
    def retryTaskInDirectory(self, taskKey: str) -> None:
        if not taskKey.startswith("video:"):
            return
        tid = taskKey.split(":", 1)[1]
        folder = QFileDialog.getExistingDirectory(None, "选择新保存目录重试", str(self._params["saveDirectory"]))
        task = self._video_queue.tasks.get(tid, {})
        if folder and task.get("site_video") and task.get("status") == "failed":
            self._accounts.sites.launch(site_media.identify(task["url"])[0], "pick", task=tid, folder=folder)
            return
        if folder and not self._video_queue.retry_in_directory(tid, folder):
            self.toast.emit("目录不可写或任务不处于失败状态。", "error")

    @Slot(str)
    def openSaveLocation(self, taskKey: str) -> None:
        t = self._queue_model.get_task(taskKey)
        if not t:
            return
        loc = t.get("saveDir") or (str(Path(t["filePath"]).parent) if t.get("filePath") else "")
        if t.get("status") == "completed":
            entry = self._queue_product(taskKey)
            if entry:
                loc = str(entry.files[0].path.parent)
        if not loc or not Path(loc).is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(loc)):
            self.toast.emit("无法打开保存目录，请检查文件位置。", "warning")

    def _queue_product(self, key):
        row = self._queue_model.get_task(key)
        store = self._history_bridge.store
        if not row or row.get("status") != "completed" or not store:
            return None
        source = "video" if row["engine"] == "video" else row["provider"]
        try:
            _, entries = store.page(product=(source, row["taskId"]), limit=1)
        except HistoryStorageError as error:
            self._on_history_failed(str(error))
            return None
        return entries[0] if entries and entries[0].files else None

    @Slot(str)
    def relinkTask(self, taskKey: str) -> None:
        entry = self._queue_product(taskKey)
        if not entry:
            self.toast.emit("没有可核对的成品记录，请打开保存目录检查。", "warning")
            return
        file = entry.files[0]
        state = file.state()
        if state == "present":
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(file.path))):
                self.toast.emit("系统无法打开文件，请检查默认应用。", "warning")
        elif state in {"missing", "moved", "replaced"}:
            self._pick_relocation(entry, file, taskKey)
        else:
            self.toast.emit("成品暂时不可用，请检查文件权限。", "warning")

    @Slot(str)
    def removePickedCompleted(self, expected: str) -> None:
        ids = self._queue_model.removable_ids()
        if not ids or expected != self.removalSnapshot():
            self.toast.emit("勾选的任务已变化，请重新确认。", "warning")
            return
        self._batch_active = True
        try:
            removed = self._video_queue.remove_completed_many(ids)
        finally:
            self._batch_active = False
            self._rebuild_queue_model()
        if removed:
            self.toast.emit(f"已从队列移出 {len(ids)} 项，文件和历史记录已保留。", "info")
        else:
            self.toast.emit("未能移出所选任务，请检查队列状态。", "warning")

    @Slot(result=str)
    def removalSnapshot(self):
        return json.dumps(self._queue_model.removable_ids())

    @Slot(str)
    def toggleNetworkRetry(self, taskKey: str) -> None:
        if taskKey.startswith("video:"):
            self._network_retries.toggle(taskKey.split(":", 1)[1])

    @Slot(str)
    def recoverTask(self, taskKey: str) -> None:
        row = self._queue_model.get_task(taskKey)
        if not row or row.get("status") not in ("paused", "failed", "cancelled"):
            return
        action = row.get("recoveryAction")
        if action == "waiting":
            self.toggleNetworkRetry(taskKey)
        elif action == "directory":
            self.retryTaskInDirectory(taskKey)
        elif action == "reparse":
            task = self._video_queue.tasks.get(row["taskId"], {})
            url = task.get("url")
            if not url or task.get("status") != "failed" or task.get("authRequired"):
                return
            url = bilibili.https_page(url)
            try:
                identity = domestic_share.identity(url).get("canonicalUrl") or url
            except ValueError:
                self.toast.emit("原链接不可用，请重新粘贴作品链接。", "warning")
                return
            key = self._video_entry_keys().get(identity)
            self.navigate("entry")
            if key:
                self.activateEntry(key)
                if self._parsed_model.get_entry(key).get("status") != "parsing":
                    self._start_entry_inspect(key, self._private_urls[key])
            else:
                self.appendMixedText(url)
            self.toast.emit("请核对分集和画质，只添加失败项。原任务仍保留。", "info")
        elif action == "account":
            task = self._video_queue.tasks.get(row["taskId"], {})
            platform = (row["provider"] if row["engine"] == "pan"
                        else self._accounts.videoPlatform(task.get("url")))
            self._accounts.open()
            if platform:
                self._accounts.choose(platform)
        elif action != "scheduled":
            self.resumeTask(taskKey)

    @Slot(str)
    def queueBatch(self, action: str) -> None:
        # Snapshot the filtered rows before the first command changes the model.
        rows = self._queue_model.batch_rows(action)
        if not rows:
            return
        videos = [t for t in rows if t["engine"] == "video" and t["taskId"] in self._video_queue.tasks]
        if videos:
            # The queue emits one change per task. Publish one model diff per batch.
            self._batch_active = True
            try:
                self._batch_video(action, videos)
            finally:
                self._batch_active = False
                self._rebuild_queue_model()
        pan_ids = [t["taskId"] for t in rows if t["engine"] == "pan"
                   and (action == "pause" or not self._pan_recovery.submitted(t["taskId"]))]
        if pan_ids:
            if self._engine_online:
                self._engine.request("pauseMany" if action == "pause" else "resumeMany", {"ids": pan_ids})
            else:
                self.toast.emit("网盘引擎未连接，网盘任务未变更。", "warning")

    def _batch_video(self, action, videos):
        ids = [t["taskId"] for t in videos if t["status"] != "running"]
        if ids:
            if action == "retry":
                self._video_queue.retry_failed(ids)
            else:
                self._video_queue.batch_waiting(ids, resume=action == "resume")
        if action == "pause":
            for t in videos:
                if t["status"] == "running" and t["taskId"] in self._video_queue.tasks:
                    self._video_queue.pause(t["taskId"])

    @Slot()
    def toggleBatch(self) -> None:
        self.queueBatch("pause" if self._queue_model.batchCounts["pause"] else "resume")

    @Slot()
    def retryFailedTasks(self) -> None:
        self.queueBatch("retry")

    @Property(QObject, constant=True)
    def panRecovery(self):
        return self._pan_recovery

    @Slot()
    def openPanRecovery(self) -> None:
        self._pan_recovery.open()

    @Slot()
    def openTelegram(self) -> None:
        self._accounts._telegram()

    @Slot(str)
    def copyDiagnostic(self, taskKey: str) -> None:
        t = self._queue_model.get_task(taskKey)
        if not t or not t.get("diagnosticText"):
            return
        payload = f"{t['diagnosticText']} · {t.get('errorHint', '')}".strip()
        cb = QGuiApplication.clipboard()
        if cb:
            cb.setText(payload)
        self.toast.emit("已复制脱敏诊断摘要。", "success")

    @Slot(bool)
    def setIslandExpanded(self, expanded: bool) -> None:
        b = bool(expanded)
        if self._island_expanded != b:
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
        """Region-aware keyboard actions (contract 2.4; kbd flow DESIGN 3.6).

        ``Escape`` walks the layer stack and never exits the application.
        Ctrl shortcuts work from anywhere outside the account hub; plain keys
        are routed by the current ``focusRegion`` and never touch text inputs
        (Main.qml only forwards them when no text editor has focus).
        """
        mods = {m for m in modifiers.split("+") if m}
        ctrl = "Ctrl" in mods
        if ctrl and key in _ROUTE_SHORTCUTS and not self._pan_auth_open and not self._settings_open:
            self.navigate(_ROUTE_SHORTCUTS[key])
            return True
        if key == "Escape":
            if self._pan_auth_open:
                self.panAuthClose()
                return True
            if self._accounts.visible:
                if self._accounts.page:
                    self._accounts.back()
                else:
                    self._accounts.close()
                return True
            if self._settings_open:
                self.closeSettings()
                return True
            if self._modal_open:
                self._modal_open = False
                self.modalOpenChanged.emit()
                return True
            if self.panConfirm.get("text"):
                self.panDismissConfirm()
                return True
            if self._gallery_preview_state.get("open"):
                self.closeGalleryPreview()
                return True
            if self._output_confirm_open:
                self.closeOutputConfirmation()
                return True
            if self._inspector_open:
                self.setInspectorOpen(False)
                return True
            if self._island_expanded:
                self.setIslandExpanded(False)
                return True
            if self._queue_model.picking:
                self._queue_model.picking = False
                return True
            if self._active_route == "pan" and self._pan_model.searchQuery:
                self.panSearch("")
                self._focus_region = "panFiles"
                self.focusRegionChanged.emit()
                return True
            if self._command_dock_expanded:
                self._command_dock_expanded = False
                self.commandDockExpandedChanged.emit()
                return True
            if self._focus_region != "dock" and self._active_route == "entry":
                self.setFocusRegion("dock")
            return True
        if self._accounts.visible:
            return True
        if ctrl and self._settings_open:
            return False
        if ctrl and key in {",", "Comma"}:
            self.settingsOpen = not self._settings_open
            return True
        if ctrl and key in {"L", "l"}:
            self.navigate("entry")
            self._command_dock_expanded = True
            self.commandDockExpandedChanged.emit()
            return True
        if ctrl and key in {"F", "f"}:
            self.setFocusRegion("panSearch" if self._active_route == "pan" else ("historySearch" if self._active_route == "history" else "queueSearch"))
            return True
        if ctrl and key in {"I", "i"}:
            self.importFromFile()
            return True
        if ctrl and key in {"Return", "Enter"}:
            # Ctrl+Return is the primary action of the current region; in the
            # dock editor it parses the pasted text (CommandDock handles it).
            key = "Return"
        if key == "F5":
            if self._active_route != "history" or self._settings_open or self._inspector_open:
                return False
            self.historyRefresh()
            return True
        if self._settings_open:
            return False
        return self._handle_region_key(key, mods)

    def _handle_region_key(self, key: str, mods: set[str]) -> bool:
        region = self._focus_region
        route = self._active_route
        if region in {"results", "stage"}:
            return self._results_key(key, region)
        if route == "queue" and region == "queue":
            return self._queue_key(key)
        if region == "island":
            return self._island_key(key)
        if route == "history" and region in {"history", "historySearch"}:
            return self._history_key(key)
        if route == "entry" and region == "dock":
            if key in {"Return", "Enter"}:
                self.triggerParseAll()
                return True
            return False
        if route == "pan" and region in {"panFiles", "panSearch"}:
            # Pan row navigation belongs to the pan-owned PanFileRow/光轴 page;
            # only the search-layer Escape and Ctrl shortcuts are handled here.
            return False
        return False

    def _results_sub_keys(self) -> tuple[list[str], str]:
        e = self._parsed_model.get_entry(self._selected_entry_key) or {}
        subs = e.get("subItems") or []
        keys = [str(s.get("itemKey") or "") for s in subs if s.get("itemKey")]
        return keys, str(self._episode_keyboard_key or "")

    def _move_episode_cursor(self, key: str) -> bool:
        keys, current = self._results_sub_keys()
        if not keys:
            return False
        if key == "Right":
            idx = keys.index(current) + 1 if current in keys else 0
        elif key == "Left":
            idx = keys.index(current) - 1 if current in keys else 0
        elif key == "Home":
            idx = 0
        elif key == "End":
            idx = len(keys) - 1
        elif key == "Down":
            idx = (keys.index(current) if current in keys else -1) + 4
        elif key == "Up":
            idx = (keys.index(current) if current in keys else len(keys)) - 4
        elif key == "PageDown":
            idx = (keys.index(current) if current in keys else -1) + 8
        elif key == "PageUp":
            idx = (keys.index(current) if current in keys else len(keys)) - 8
        else:
            return False
        idx = max(0, min(len(keys) - 1, idx))
        self._set_episode_keyboard_key(keys[idx])
        return True

    def _results_key(self, key: str, region: str) -> bool:
        has_cursor = bool(self._episode_keyboard_key)
        if key in {"Up", "Down"}:
            # Inside an entry with sub-items the cursor walks the grid rows
            # (4 per row, mirroring EpisodePicker's columns); at the top/bottom
            # boundary the same key moves to the neighbouring entry.
            keys, current = self._results_sub_keys()
            if has_cursor and keys and current in keys:
                idx = keys.index(current) + (4 if key == "Down" else -4)
                if 0 <= idx < len(keys):
                    self._set_episode_keyboard_key(keys[idx])
                    self.setFocusRegion("results")
                    return True
            rows = self._parsed_model.all_entries()
            entry_keys = [str(r.get("entryKey") or "") for r in rows if r.get("entryKey")]
            if not entry_keys:
                return True
            cur = self._selected_entry_key
            idx = entry_keys.index(cur) if cur in entry_keys else 0
            idx += 1 if key == "Down" else -1
            idx = max(0, min(len(entry_keys) - 1, idx))
            if entry_keys[idx] != cur:
                self.activateEntry(entry_keys[idx])
            self.setFocusRegion("results")
            return True
        if key in {"Left", "Right", "PageUp", "PageDown", "Home", "End"}:
            if not has_cursor:
                return False
            return self._move_episode_cursor(key)
        if key == "Space":
            e = self._parsed_model.get_entry(self._selected_entry_key) or {}
            subs = e.get("subItems") or []
            if not subs:
                # Single result card: nothing to toggle; never enqueue by Space.
                return True
            if not has_cursor:
                self._reset_episode_cursor(e)
                return True
            item = next((s for s in subs if str(s.get("itemKey") or "") == self._episode_keyboard_key), None)
            if item is None or not item.get("selectable", True) or item.get("state") == "done":
                return True
            self.setSubItemChecked(self._selected_entry_key, self._episode_keyboard_key,
                                   not bool(item.get("checked")))
            return True
        if key in {"Return", "Enter"}:
            if not self._selected_entry_key:
                return True
            self.enqueueEntry(self._selected_entry_key)
            return True
        if key in {"Tab", "Backtab"}:
            return False
        return False

    def _queue_key(self, key: str) -> bool:
        tasks = self._queue_model.visible_tasks()
        keys = [str(t.get("taskKey") or "") for t in tasks]
        if key in {"Up", "Down"}:
            if not keys:
                return True
            cur = self._selected_task_key if self._selected_task_key in keys else keys[0]
            idx = keys.index(cur) + (1 if key == "Down" else -1)
            self.setSelectedTask(keys[max(0, min(len(keys) - 1, idx))])
            self.setFocusRegion("queue")
            return True
        task = self._queue_model.get_task(self._selected_task_key) if self._selected_task_key else None
        if task is None and keys:
            task = self._queue_model.get_task(keys[0])
        if key == "Space":
            if not task:
                return True
            if task.get("status") == "running" or task.get("canPause") and task.get("status") == "queued":
                if task.get("canPause"):
                    self.pauseTask(task["taskKey"])
            elif task.get("canResume"):
                self.resumeTask(task["taskKey"])
            return True
        if key in {"Return", "Enter"}:
            if not task:
                return True
            if task.get("status") == "completed" and task.get("canOpenLocation"):
                self.openSaveLocation(task["taskKey"])
            elif task.get("canResume"):
                self.resumeTask(task["taskKey"])
            return True
        return False

    def _island_key(self, key: str) -> bool:
        if not self._island_expanded:
            if key in {"Space", "Return", "Enter"}:
                if self._queue_model.totalCount > 0 or key in {"Return", "Enter"}:
                    self.setIslandExpanded(True)
                    return True
                return True
            return False
        if key in {"Space", "Up", "Down", "Return", "Enter"}:
            return self._queue_key(key)
        return False

    def _history_key(self, key: str) -> bool:
        entries = list(getattr(self._history_model, "_visible_entries", []) or [])
        ids = [str(e.get("historyId") or "") for e in entries]
        if key in {"Up", "Down"}:
            if not ids:
                return True
            cur = self._selected_history_id if self._selected_history_id in ids else ids[0]
            idx = ids.index(cur) + (1 if key == "Down" else -1)
            self.selectedHistoryId = ids[max(0, min(len(ids) - 1, idx))]
            self.setFocusRegion("history")
            return True
        if key in {"Return", "Enter"}:
            hid = self._selected_history_id
            if not hid:
                return True
            current = next((e for e in entries if str(e.get("historyId") or "") == hid), None) or {}
            present = [f for f in (current.get("files") or []) if f.get("status") == "present" and f.get("canOpen")]
            if present:
                self.historyOpenFile(hid, str(present[0].get("taskId") or ""))
            elif current.get("canReopen"):
                self.historyReopen(hid)
            return True
        return False

    @Slot()
    def importFromFile(self) -> None:
        picked, _ = QFileDialog.getOpenFileNames(
            None,
            "导入链接清单 / 二维码图片 / BT 种子",
            "",
            "支持的文件 (*.txt *.text *.md *.list *.csv *.png *.jpg *.jpeg *.bmp *.webp *.torrent)",
        )
        if not picked:
            return
        self.importDropped(list(picked), "")

    @Slot("QVariantList", str)
    def importDropped(self, paths, text: str = "") -> None:
        """Import dropped/selected local files and plain text (classic L-11).

        Text files, QR images and plain text are merged into the workbench
        through ``appendMixedText`` (current draft and parsed entries stay);
        a validated local v1 ``.torrent`` opens the pan flow and waits for the
        existing BT exposure confirmation.  Only local absolute paths are read.
        """
        result = input_parity.handle_drop(list(paths or []), text or "")
        merged = str(result.get("text") or "")
        if merged.strip():
            self.appendMixedText(merged)
        torrents = list(result.get("torrents") or [])
        if torrents:
            self.panLoadShare("torrent", str(torrents[0]), "", False)
        message, toasts = input_parity.summarize_import(result)
        for item in toasts:
            self.toast.emit(str(item.get("text") or ""), str(item.get("level") or "info"))
        _ = message

    @Slot(str)
    def importClipboardText(self, fallback: str = "") -> bool:
        """Clipboard paste triggered outside a text editor (classic Ctrl+V).

        Returns True when the entry route accepted the text into the parsed
        results.  The clipboard is only read when the provider was injected by
        the caller (tests / Main.qml); real system clipboard access stays in
        the QML TextEdit paste path.
        """
        text = str(fallback or "")
        if not text.strip():
            return False
        self.submitMixedText(text)
        return True

    # ---- D. Real PanEngine Share Operations ----
    def _pan_share_key(self, provider: str, url: str) -> str:
        """Stable identity of a share: provider plus the share address.

        The key never depends on a row instance or on the order in which the
        shares were opened, so the unknown/confirmed state of one share can
        never be applied to another one.
        """
        return f"{provider}|{url}"

    @Slot(str, str, str, bool, result=bool)
    def panLoadShare(self, provider: str, url: str, password: str = "", fromHistory: bool = False) -> bool:
        """Open one share through detect -> guarded openShare.

        True when the engine was asked (``opening``/``already_opening``) or a
        BT/magnet share waits for :meth:`panConfirmOpen` (``confirm_required``);
        False for an error.  ``self._pan_open_status`` keeps that status.
        Final user wording comes from :mod:`pan_parity`; this method only
        applies the result when it still belongs to the current attempt.
        """
        self._pan_nav_token = None
        self._surface_receipt_warning()
        outcome = self._pan_open_flow.open(
            provider, url, password, from_history=bool(fromHistory),
            callback=lambda result, error, info: self._on_pan_opened(info, result, error),
            on_start=lambda token, prov, u: self._begin_pan_open(token, prov, u),
        )
        self._pan_open_status = outcome.status
        if outcome.status == "confirm_required":
            # The confirmation bar lives on the pan page; show it there.
            self.navigate("pan")
            self.panConfirmChanged.emit()
        return outcome.status != "error"

    def _begin_pan_open(self, token: int, provider: str, url: str) -> None:
        # Opening another share invalidates every in-flight callback that
        # belongs to the previous share generation.
        self._pan_share_generation += 1
        self._invalidate_pan_submit("已切换分享，未确认的提交批次已作废。")
        self._busy_operation = "opening"
        self.busyOperationChanged.emit()
        # The pending open is bound to this attempt, so a late reply of an
        # older open can never rebind the session of the current share.
        open_key = self._pan_share_key(provider, url)
        self._pan_pending_open = {"generation": self._pan_share_generation, "key": open_key,
                                  "token": token, "provider": provider, "url": url}
        self._pan_open_in_progress = True
        self.busyOperationChanged.emit()

    @Slot(int, result=bool)
    def panConfirmOpen(self, token: int) -> bool:
        """Confirm the pending BT/magnet open (single attempt per token)."""
        ok = self._pan_open_flow.confirm(
            int(token),
            callback=lambda result, error, info: self._on_pan_opened(info, result, error),
            on_start=lambda tok, prov, u: self._begin_pan_open(tok, prov, u),
        )
        self.panConfirmChanged.emit()
        return ok

    @Slot()
    def panDismissConfirm(self) -> None:
        if self._pan_open_flow.dismiss_confirmation():
            self.panConfirmChanged.emit()

    def _on_pan_opened(self, info: dict[str, Any], result: Any, error: str) -> None:
        stage = str(info.get("stage") or "")
        if stage in ("prepare", "unavailable"):
            if error:
                self.toast.emit(error, "error")
            return
        # A newer share (or a close) replaced this request: the stale reply
        # must not touch the session, the metadata or the rows.
        pending = self._pan_pending_open or {}
        if (info.get("share_key") != pending.get("key")
                or info.get("token") != pending.get("token")):
            return
        provider = str(pending.get("provider") or info.get("provider") or "")
        url = str(pending.get("url") or "")
        open_key = str(pending.get("key") or info.get("share_key") or "")
        self._pan_open_in_progress = False
        self._pan_pending_open = {}
        self._busy_operation = ""
        self.busyOperationChanged.emit()
        self.panConfirmChanged.emit()
        if error or not isinstance(result, dict):
            # A failed open leaves the previous share exactly as it was.
            self.toast.emit(error or "打开分享失败。", "error")
            return
        self._pan_nav_token = None
        self._private_pan_share_meta = {"provider": provider, "url": url}
        self._pan_model.set_state_share(open_key)
        self._private_pan_session = str(result.get("sessionId", ""))
        entries = result.get("entries") or []
        self._pan_root_entries = list(entries)
        self._pan_crumb_entries = {"": list(entries)}
        self._share_scanner.reset()
        # One display title for both the visible model and the history record:
        # an engine reply that echoed the typed code/key or a raw address must
        # never reach the UI title; the code stays in memory for openShare only.
        # (pan_parity has already sanitised result["title"]; this guard also
        # covers callers that hand an unsanitised result straight through.)
        reopen = str(info.get("canonical_url") or url)
        raw_title = str(result.get("title") or "")
        if not raw_title or "://" in raw_title or bool(info.get("password_in_title")):
            raw_title = sanitized_display_host(provider, reopen)
        display_title = raw_title or "分享目录"
        self._load_pan_entries(provider, display_title, [{"index": 0, "id": "", "name": "分享根"}], entries)
        if provider in HISTORY_SOURCES:
            self._pan_history_id = self._history_bridge.record_parsed(provider, reopen, raw_title) or ""
        else:
            self._pan_history_id = ""
        self._surface_receipt_warning()
        self.navigate("pan")
        if self._engine_online:
            self._engine.request("pendingCaptchas", {}, self._on_pending_captchas)

    def _load_pan_entries(self, provider: str, title: str, breadcrumbs: list[dict[str, Any]], entries: list[dict[str, Any]]) -> None:
        acc = self._accounts_map.get(provider) or {}
        if pan_engine.is_loginless(provider):
            acc_state, acc_label, needs_login = "loginless", "无需登录（匿名下载）", False
        elif acc.get("loggedIn"):
            acc_state, acc_label, needs_login = "logged_in", "已登录", True
        else:
            acc_state, acc_label, needs_login = "logged_out", "未登录", True

        self._private_pan_raw_rows.clear()
        rows: list[dict[str, Any]] = []
        for b in breadcrumbs:
            rows.append(
                {
                    "rowKey": f"crumb:{b['index']}",
                    "rowType": "breadcrumb",
                    "entryId": str(b["id"]),
                    "parentId": "",
                    "name": str(b["name"]),
                    "path": "",
                    "isDir": True,
                    "sizeBytes": -1,
                    "checked": False,
                    "selectable": False,
                    "locked": False,
                    "lockState": "none",
                    "statusText": "",
                    "depth": int(b["index"]),
                    "verifyState": "none",
                    "verifyText": "",
                    "transferState": "none",
                    "transferText": "",
                }
            )
        parent_id = str(breadcrumbs[-1]["id"]) if breadcrumbs else ""
        for e in entries:
            eid = str(e.get("id", ""))
            is_dir = bool(e.get("isDir", False))
            sb = share_index.size_of(e)
            rk = f"entry:{eid}"
            self._private_pan_raw_rows[rk] = dict(e)
            rows.append(
                {
                    "rowKey": rk,
                    "rowType": "folder" if is_dir else "file",
                    "entryId": eid,
                    "parentId": parent_id,
                    "name": str(e.get("name", eid)),
                    "path": str(e.get("name", eid)),
                    "isDir": is_dir,
                    "sizeBytes": int(sb) if sb is not None else -1,
                    "checked": False,
                    "selectable": not is_dir,
                    "locked": False,
                    "lockState": "none",
                    "statusText": "",
                    "depth": -1,
                    "verifyState": "none",
                    "verifyText": "",
                    "transferState": "none",
                    "transferText": "",
                }
            )
        pan_save_dir = self._pan_dirs.pan_dir
        fb = share_index.free_bytes(pan_save_dir)
        guide = {
            "quark": "选择文件或文件夹后下载。夸克下载会临时转存到你的网盘。",
            "pan123": "123 云盘下载前需要扫码登录；分享者流量不足时会临时转存并自动清理。",
            "mega": "Mega 分享无需登录，可直接开始下载。",
        }.get(provider, "选择文件后点击提交下载。")
        self._pan_model.load_pan(
            {
                "provider": provider,
                "accountState": acc_state,
                "accountLabel": acc_label,
                "needsLogin": needs_login,
                "guideText": guide,
                "shareTitle": title,
                "breadcrumbs": breadcrumbs,
                "rows": rows,
                "search": {"query": "", "scanState": "idle", "scannedDirs": 0, "unreadDirs": 0, "scanText": ""},
                "destination": pan_save_dir,
                "freeBytes": int(fb) if fb is not None else -1,
                "verify": {"active": False, "percent": -1, "state": "none", "text": ""},
            }
        )

    @Slot(str)
    def panActivateRow(self, rowKey: str) -> None:
        raw = self._private_pan_raw_rows.get(rowKey)
        if raw and raw.get("isDir") and self._private_pan_session and self._engine_online:
            if self._pan_open_in_progress:
                return
            dir_id = str(raw.get("id", ""))
            dir_name = str(raw.get("name", dir_id))
            crumbs = list(self._pan_model.breadcrumbs)
            crumbs.append({"index": len(crumbs), "id": dir_id, "name": dir_name})

            token = object()
            self._pan_nav_token = token
            session_id = self._private_pan_session
            generation = self._pan_share_generation

            def _listed(res, err):
                if (token is not self._pan_nav_token
                        or generation != self._pan_share_generation
                        or session_id != self._private_pan_session
                        or self._pan_open_in_progress):
                    # Stale navigation reply: never touch busy or any state.
                    return
                self._pan_nav_token = None
                if err:
                    self.toast.emit(
                        pan_engine.error_text(str(err), "无法读取此文件夹，请重试。"),
                        "error",
                    )
                    return
                entries = directory_entries(res)
                if entries is None:
                    self.toast.emit("文件夹返回异常，已保留原目录。", "error")
                    return
                self._pan_crumb_entries[dir_id] = entries
                self._load_pan_entries(self._pan_model.provider, self._pan_model.shareTitle, crumbs, entries)

            self._engine.request("listDir", {"sessionId": session_id, "dirId": dir_id}, _listed)
            return
        self._pan_model.activate_row(rowKey)

    @Slot()
    def panGoBack(self) -> None:
        crumbs = list(self._pan_model.breadcrumbs)
        if len(crumbs) <= 1:
            return
        self.panJumpBreadcrumb(len(crumbs) - 2)

    @Slot(int)
    def panJumpBreadcrumb(self, index: int) -> None:
        if self._pan_open_in_progress:
            return
        crumbs = list(self._pan_model.breadcrumbs)
        if index < 0 or index >= len(crumbs):
            return
        target_crumbs = crumbs[: index + 1]
        dir_id = str(target_crumbs[-1]["id"])
        token = object()
        self._pan_nav_token = token
        cached = self._pan_crumb_entries.get(dir_id)
        if cached is not None:
            self._load_pan_entries(self._pan_model.provider, self._pan_model.shareTitle, target_crumbs, cached)
            return
        if self._private_pan_session and self._engine_online:
            session_id = self._private_pan_session
            generation = self._pan_share_generation

            def _listed(res, err):
                if (token is not self._pan_nav_token
                        or generation != self._pan_share_generation
                        or session_id != self._private_pan_session
                        or self._pan_open_in_progress):
                    # Stale breadcrumb read: never touch busy or any state.
                    return
                self._pan_nav_token = None
                if err:
                    self.toast.emit(
                        pan_engine.error_text(str(err), "无法读取此文件夹，请重试。"),
                        "error",
                    )
                    return
                entries = directory_entries(res)
                if entries is None:
                    self.toast.emit("文件夹返回异常，已保留原目录。", "error")
                    return
                self._pan_crumb_entries[dir_id] = entries
                self._load_pan_entries(self._pan_model.provider, self._pan_model.shareTitle, target_crumbs, entries)

            self._engine.request(
                "listDir",
                {"sessionId": session_id, "dirId": dir_id},
                _listed,
            )
        else:
            self._pan_model.jump_breadcrumb(index)

    @Slot(str, bool)
    def panSetChecked(self, rowKey: str, checked: bool) -> None:
        self._pan_model.set_row_checked(rowKey, checked)

    @Slot()
    def panAcknowledgeUnknown(self) -> None:
        """Let the user re-select entries whose submission result was unknown.

        The entries are released only after the user checked the download
        queue, so a retry is always deliberate and never a blind duplicate.
        The set comes from the share/entry scoped model state, so it also
        covers unknown entries of an earlier run of the same share.
        """
        unknown = self._pan_model.unknown_entries()
        if not unknown:
            self._pan_submit_unknown.clear()
            return
        released = self._pan_model.acknowledge_unknown_rows(unknown)
        self._pan_submit_unknown.clear()
        if released:
            self.toast.emit(
                f"已解除 {released} 项「结果未知」标记，核对队列后可重新勾选提交。",
                "info",
            )

    @Slot(bool)
    def panSelectAllVisible(self, checked: bool) -> None:
        self._pan_model.select_all_visible(checked)

    @Slot()
    def panClearChecked(self) -> None:
        self._pan_model.select_all_visible(False)

    @Slot(bool)
    def panSetKeepAcrossFilters(self, keep: bool) -> None:
        self._pan_model.keepAcrossFilters = keep

    @Slot()
    def panStartScan(self) -> None:
        if not self._private_pan_session:
            return
        if not self._engine_online:
            self.toast.emit("网盘引擎未连接，无法跨目录扫描。", "warning")
            return
        self._share_scanner.start(self._private_pan_session, self._pan_root_entries)

    @Slot(str)
    def panSearch(self, query: str) -> None:
        self._pan_model.searchQuery = query
        if self._share_scanner.active:
            self._apply_scanned_rows(query)

    @Slot()
    def panStopSearch(self) -> None:
        self._share_scanner.stop()

    @Slot()
    def panContinueSearch(self) -> None:
        self._share_scanner.resume()

    @Slot()
    def panRetryUnreadDirs(self) -> None:
        self._share_scanner.retry_unread()

    @Slot()
    def panCloseSearch(self) -> None:
        self._share_scanner.reset()
        crumbs = list(self._pan_model.breadcrumbs)
        cur_id = str(crumbs[-1]["id"]) if crumbs else ""
        entries = self._pan_crumb_entries.get(cur_id, self._pan_root_entries)
        self._load_pan_entries(self._pan_model.provider, self._pan_model.shareTitle, crumbs or [{"index": 0, "id": "", "name": "分享根"}], entries)

    def _on_share_scan_updated(self) -> None:
        if not self._share_scanner.active:
            self._pan_model.set_scan_state(scan_state="idle", scanned_dirs=0, unread_dirs=0, scan_text="")
            return
        self._apply_scanned_rows(self._pan_model.searchQuery)

    def _apply_scanned_rows(self, query: str) -> None:
        matches = self._share_scanner.matching_entries(query)
        rows: list[dict[str, Any]] = []
        for b in self._pan_model.breadcrumbs:
            rows.append(
                {
                    "rowKey": f"crumb:{b['index']}",
                    "rowType": "breadcrumb",
                    "entryId": str(b["id"]),
                    "parentId": "",
                    "name": str(b["name"]),
                    "path": "",
                    "isDir": True,
                    "sizeBytes": -1,
                    "checked": False,
                    "selectable": False,
                    "locked": False,
                    "lockState": "none",
                    "statusText": "",
                    "depth": int(b["index"]),
                    "verifyState": "none",
                    "verifyText": "",
                    "transferState": "none",
                    "transferText": "",
                }
            )
        for e in matches:
            eid = str(e.get("id", ""))
            sb = share_index.size_of(e)
            rk = f"scan:{eid}"
            self._private_pan_raw_rows[rk] = dict(e)
            rows.append(
                {
                    "rowKey": rk,
                    "rowType": "file",
                    "entryId": eid,
                    "parentId": "",
                    "name": str(e.get("name", eid)),
                    "path": str(e.get("path", e.get("name", eid))),
                    "isDir": False,
                    "sizeBytes": int(sb) if sb is not None else -1,
                    "checked": False,
                    "selectable": True,
                    "locked": False,
                    "lockState": "none",
                    "statusText": "",
                    "depth": -1,
                    "verifyState": "none",
                    "verifyText": "",
                    "transferState": "none",
                    "transferText": "",
                }
            )
        self._pan_model.set_scan_state(
            scan_state=self._share_scanner.scan_state,
            scanned_dirs=self._share_scanner.scanned_dirs,
            unread_dirs=self._share_scanner.unread_dirs,
            scan_text=self._share_scanner.scan_text(match_count=len(matches)),
            rows=rows,
        )

    def _refresh_pan_destination(self) -> None:
        model = self._pan_model
        target = self._pan_dirs.pan_dir
        if model.sessionActive and model.destination != target:
            free = share_index.free_bytes(target)
            model.set_destination(target, free if free is not None else -1)

    @Slot()
    def panChooseDestination(self) -> None:
        self.chooseDirectory("pan")

    def _pan_engine_available(self) -> bool:
        """True only while the engine is online and not shutting down."""
        return bool(
            self._engine_online
            and getattr(self._engine, "online", True)
            and not getattr(self._engine, "closing", False)
        )

    @Slot()
    def panDownloadSelected(self) -> None:
        if self._pan_open_in_progress:
            # A share open is pending: the previous share must not be
            # submitted under its old session while the identity changes.
            self.toast.emit("正在打开分享，请稍候再提交。", "warning")
            return
        if not self._pan_engine_available():
            # Nothing was sent: keep the selection retryable and never write
            # an unknown-receipt record for an offline engine.
            self.toast.emit("网盘引擎未连接，请重新连接后再提交。", "warning")
            return
        if not self._pan_model.canAdd or not self._private_pan_session:
            return
        rows = self._pan_model.selected_submit_rows()
        # Final boundary: an entry whose result is unknown must never be sent
        # again, even if a row rebuild slipped it into the selection.
        unknown = self._pan_model.unknown_entries()
        if unknown:
            rows = [r for r in rows if str(r.get("entryId", "")) not in unknown]
        entries: list[dict[str, Any]] = []
        for row in rows:
            raw = self._private_pan_raw_rows.get(str(row.get("rowKey", "")))
            if raw is not None:
                entries.append(dict(raw))
            else:
                entries.append(
                    {
                        "id": str(row.get("entryId", "")),
                        "name": str(row.get("name", "")),
                        "isDir": bool(row.get("isDir", False)),
                        "size": int(row.get("sizeBytes", -1)),
                    }
                )
        entries = [entry for entry in entries if str(entry.get("id", ""))]
        if not entries:
            return
        # Validate the complete selection before recording receipts or sending
        # a first chunk. A collision may straddle two different chunks.
        if any(str(r.get("rowKey", "")).startswith("scan:") for r in rows):
            if share_index.conflict(entries):
                self.toast.emit("已选文件的保存路径冲突，请分开选择并使用不同目录。", "warning")
                return
        destination = self._pan_dirs.pan_dir
        free = share_index.free_bytes(destination)
        self._pan_model.set_destination(destination, free if free is not None else -1)
        required, _ = share_index.estimate(entries)
        if free is not None and required > free:
            self.toast.emit(
                f"保存空间不足，已知文件至少需要 {required:,} 字节，当前可用 {free:,} 字节。请更换目录或减少选择。",
                "warning",
            )
            return
        self._pan_submit_dir = destination
        chunk_size = 50
        self._pan_submit_queue = [entries[i : i + chunk_size] for i in range(0, len(entries), chunk_size)]
        self._pan_submit_done = 0
        self._pan_submit_total = len(entries)
        self._pan_submit_seen = set()
        # The unknown entries of the current share are kept in the model, so a
        # new run does not drop the older unresolved ones (V5-03).
        self._pan_submit_unknown = set(self._pan_model.unknown_entries())
        self._pan_stop_add = False
        # Freeze the share session and a fresh batch identity for this run.
        self._pan_submit_session = self._private_pan_session
        # The ledger of this run belongs to the share that was open when the
        # run started, not to the session id.
        self._pan_submit_share_key = self._pan_model._state_share
        self._pan_submit_history_id = self._pan_history_id
        self._pan_submit_provider = str(self._pan_model.provider or "")
        self._pan_submit_generation = self._pan_share_generation
        self._pan_submit_batch += 1
        self._pan_model.set_submit_progress(operation="add", done=0, total=len(entries), stopped=False)
        self._submit_next_pan_chunk()

    def _finish_pan_submit(self, stopped: bool, message: str, level: str) -> None:
        self._pan_submit_queue.clear()
        self._pan_model.set_submit_progress(
            operation="idle", done=self._pan_submit_done, total=self._pan_submit_total, stopped=stopped
        )
        self.toast.emit(message, level)

    def _pan_submit_inflight(self) -> set[str]:
        """Entries of the requests that were sent but never answered."""
        lost: set[str] = set()
        for entries in self._pan_submit_inflight_entries:
            lost |= set(entries)
        return lost

    def _submit_identity(self) -> tuple[int, int, str]:
        return (self._pan_share_generation, self._pan_submit_batch, self._pan_submit_session)

    def _submit_is_current(self, identity: tuple[int, int, str]) -> bool:
        generation, batch, session = identity
        return (
            generation == self._pan_share_generation
            and batch == self._pan_submit_batch
            and session == self._pan_submit_session
            and session == self._private_pan_session
        )

    def _invalidate_pan_submit(self, message: str) -> None:
        """Drop any in-flight submission and its pending batches.

        The share generation and batch counter move on, so a late reply from the
        old share or the old batch can no longer modify rows or continue the
        queue.
        """
        had_pending = bool(self._pan_submit_queue) or self._pan_submit_done < self._pan_submit_total
        # The entries that were sent but never answered must not become
        # submittable again: they are kept as "unknown" in the ledger of the
        # share they belonged to.
        lost = self._pan_submit_inflight()
        if lost:
            self._pan_model.release_unknown_rows(lost, self._pan_submit_share_key)
        self._pan_submit_queue.clear()
        self._pan_submit_seen.clear()
        self._pan_submit_unknown.clear()
        self._pan_submit_inflight_entries.clear()
        self._pan_submit_batch += 1
        self._pan_submit_session = ""
        self._pan_submit_share_key = ""
        self._pan_submit_history_id = ""
        if had_pending:
            self._pan_model.set_submit_progress(
                operation="idle", done=self._pan_submit_done, total=self._pan_submit_total, stopped=True
            )
            self.toast.emit(message, "warning")

    def _submit_next_pan_chunk(self) -> None:
        if self._pan_stop_add or not self._pan_submit_queue:
            stopped = bool(self._pan_stop_add and self._pan_submit_queue)
            remaining = self._pan_submit_total - self._pan_submit_done
            if stopped:
                self._finish_pan_submit(
                    True,
                    f"已停止后续提交：已确认提交 {self._pan_submit_done} 项，剩余 {remaining} 项未提交可重试。",
                    "info",
                )
            else:
                self._finish_pan_submit(False, f"已确认提交 {self._pan_submit_done} 项网盘任务。", "success")
            return
        chunk = self._pan_submit_queue.pop(0)
        if not self._pan_engine_available():
            # The engine went offline or is closing before this batch left:
            # put the batch back and stop. These entries were never sent, so
            # they stay retryable and must not be marked pending/unknown.
            self._pan_submit_queue.insert(0, chunk)
            remaining = sum(len(queued) for queued in self._pan_submit_queue)
            self._pan_submit_queue.clear()
            self._pan_stop_add = False
            self._pan_model.set_submit_progress(
                operation="idle", done=self._pan_submit_done, total=self._pan_submit_total, stopped=True
            )
            self.toast.emit(
                f"网盘引擎已断开：已确认 {self._pan_submit_done} 项，剩余 {remaining} 项未提交可重试。",
                "warning",
            )
            return
        save_dir = self._pan_submit_dir
        # Freeze the session and the identity of this batch: a reply that
        # arrives after the share was closed, replaced or after a newer batch
        # started is dropped instead of touching the current model.
        sid = self._pan_submit_session
        identity = self._submit_identity()
        # All callbacks below use the context frozen at submit start; they must
        # never look up the current page/session/history for attribution.
        submit_history = self._pan_submit_history_id
        submit_share_key = self._pan_submit_share_key
        submit_provider = self._pan_submit_provider
        submit_seen = self._pan_submit_seen

        replied = {"done": False}

        def _done(res, err):
            if replied["done"]:
                # A duplicated reply for the same batch must never be applied
                # twice: it would unlock rows, move counters or bind again.
                return
            replied["done"] = True
            result = res if isinstance(res, dict) else {}
            added, valid = share_index.receipt(result.get("added"), submit_seen, len(chunk))
            # Bind only valid engine task ids that the receipt explicitly
            # accepted for this request. A partial receipt still binds its
            # confirmed tasks even when they cannot be mapped to file rows.
            # No binding is guessed from position, count, filename or entry id.
            if submit_history:
                for task in added:
                    task_id = task.get("id") if isinstance(task, dict) else None
                    if not isinstance(task_id, str) or not task_id.strip():
                        continue
                    # bind() is idempotent and flushes a completion that arrived
                    # first; conflicts never move another history's ownership.
                    self._history_bridge.bind(submit_history, task_id.strip())
            if not self._submit_is_current(identity):
                # Late reply for a closed/replaced share or a superseded batch:
                # the verified receipt may only be bound above, to the original
                # history; never touch rows or the new share's interface.
                return
            self._pan_submit_inflight_entries = [
                pending for pending in self._pan_submit_inflight_entries
                if pending is not inflight_ids
            ]
            chunk_ids = [str(entry.get("id", "")) for entry in chunk if str(entry.get("id", ""))]
            errors = result.get("errors")
            errors_present = bool(errors)
            # The engine's `added` array contains queue.TaskView objects whose
            # `id` is a new task id, not the selected share.Entry id. A fully
            # confirmed batch is therefore mapped back by the original chunk.
            confirmed = not err and valid and not errors_present
            if confirmed:
                self._pan_submit_done += len(chunk_ids)
                self._pan_model.lock_submitted_rows(set(chunk_ids), submit_share_key)
                self._pan_model.set_submit_progress(
                    operation="add", done=self._pan_submit_done, total=self._pan_submit_total, stopped=self._pan_stop_add
                )
                self._submit_next_pan_chunk()
                return
            # Entries of later batches were never sent: they are explicitly
            # not submitted and stay retryable.
            queued_ids = {
                str(entry.get("id", ""))
                for queued in self._pan_submit_queue
                for entry in queued
                if str(entry.get("id", ""))
            }
            self._pan_submit_queue.clear()
            reason = pan_engine.error_text(str(err), "", provider=submit_provider) if err else ""
            engine_alive = bool(getattr(self._engine, "online", True)) and self._engine_online
            if err and not added and not errors_present and engine_alive:
                # The engine answered with a protocol rejection while it is
                # still online: nothing was queued for this request, so the
                # batch is explicitly NOT submitted and stays retryable.
                outcome = "not_submitted"
                # Nothing was queued: the entries become selectable again.
                self._pan_model.clear_pending_rows(set(chunk_ids), submit_share_key)
                message = f"已确认 {self._pan_submit_done} 项，剩余 {len(chunk_ids)} 项未提交可重试。"
                if reason:
                    message += f"（{reason}）"
            else:
                # No receipt at all while the engine is gone, or a partial /
                # ambiguous receipt: upstream AddBatch persists the task before
                # it answers and TaskView ids do not identify the selected
                # files, so the result of this batch is UNKNOWN. The rows are
                # released without re-checking them so nothing is blindly
                # retried and duplicated.
                outcome = "unknown"
                self._pan_submit_unknown.update(chunk_ids)
                if err and not added and not errors_present:
                    message = (
                        f"本批结果未知（{len(chunk_ids)} 项未确认）："
                        "引擎可能已建任务，请先核对下载队列再决定是否重试；"
                    )
                else:
                    received = len(added)
                    error_count = len(errors) if isinstance(errors, list) else 0
                    message = (
                        f"本批回执未完整确认（{received} 个任务、{error_count} 条错误）："
                        "无法对应到所选文件，请先核对下载队列；"
                    )
                message += f"已确认 {self._pan_submit_done} 项，{len(chunk_ids)} 项待核对"
                if queued_ids:
                    message += f"，{len(queued_ids)} 项可重试"
                message += "。"
                if reason:
                    message += f"（{reason}）"
            if queued_ids:
                # Never sent: explicitly not submitted, still retryable.
                self._pan_model.retain_submit_rows(queued_ids)
            if chunk_ids and outcome == "unknown":
                # Unknown rows are released without re-checking them, so a
                # duplicate submission is never triggered automatically. The
                # ledger is written for the share the request belonged to, so
                # an entry that left the visible rows is still protected.
                self._pan_model.release_unknown_rows(chunk_ids, submit_share_key)
                self._pan_submit_unknown.update(chunk_ids)
            self._pan_model.set_submit_progress(
                operation="idle", done=self._pan_submit_done, total=self._pan_submit_total, stopped=True
            )
            self.toast.emit(message, "error")
            if self._engine_online:
                self._engine.request("pendingCaptchas", {}, self._on_pending_captchas)

        # Record the in-flight entries before the request leaves, so a share
        # switch cannot make them submittable again while the reply is
        # outstanding.
        chunk_ids = [str(entry.get("id", "")) for entry in chunk if str(entry.get("id", ""))]
        inflight_ids = set(chunk_ids)
        if not self._pan_model.mark_pending_rows(inflight_ids, submit_share_key):
            # Durable pending is a precondition for sending.  This batch and
            # every later queued batch were never sent, so keep them
            # explicitly retryable and stop instead of risking duplicates
            # after a restart.
            unsubmitted = set(chunk_ids)
            for queued in self._pan_submit_queue:
                unsubmitted.update(str(entry.get("id", "")) for entry in queued if str(entry.get("id", "")))
            self._pan_submit_queue.clear()
            self._pan_stop_add = False
            if unsubmitted:
                self._pan_model.retain_submit_rows(unsubmitted)
            remaining = self._pan_submit_total - self._pan_submit_done
            self._pan_model.set_submit_progress(
                operation="idle", done=self._pan_submit_done, total=self._pan_submit_total, stopped=True
            )
            message = (
                f"回执账本写入失败：已确认 {self._pan_submit_done} 项，"
                f"剩余 {remaining} 项未发送，选择已保留；恢复数据目录写入后可重新提交，"
                "若仍失败请重启后再试。"
            )
            warning = self._pan_model.receiptWarning
            if warning:
                message += f"（{warning}）"
            self.toast.emit(message, "warning")
            return
        self._pan_submit_inflight_entries.append(inflight_ids)
        payload = {"sessionId": sid, "entries": [dict(entry) for entry in chunk], "saveDir": save_dir}
        self._engine.request("addShareTasks", payload, _done)

    @Slot()
    def panStopSubmitting(self) -> None:
        if self._pan_submit_queue:
            self._pan_stop_add = True
            self._pan_model.set_submit_progress(
                operation="add", done=self._pan_submit_done, total=self._pan_submit_total, stopped=True
            )

    @Property("QVariantList", notify=panAccountsChanged)
    def panSignedInProviders(self) -> list[str]:
        return [key for key, account in self._accounts_map.items() if account.get("loggedIn")]

    @Property("QVariantMap", notify=panAccountsChanged)
    def panLoginStates(self):
        return {key: "expired" if acc.get("expired") else "valid" if acc.get("loggedIn") else "missing"
                for key, acc in self._accounts_map.items() if key in ("pan123", "baidu", "quark")}

    def _set_pan_login(self, provider, logged_in, expired=False):
        active = bool(logged_in and not expired)
        self._accounts_map[provider] = dict(provider=provider, loggedIn=active, expired=bool(expired))
        if self._pan_model.provider == provider and not pan_engine.is_loginless(provider):
            self._pan_model.set_account_status("logged_in" if active else "logged_out",
                                               "已登录" if active else "登录已过期" if expired else "未登录")

    @Slot(str, result=bool)
    def panOpenText(self, text: str) -> bool:
        """Open one share without changing the workbench draft or parsing queue."""
        items = link_input.parse_with_bt(text)
        if len(items) != 1 or not isinstance(items[0], link_input.LinkCandidate):
            self.toast.emit("请粘贴一条完整的网盘分享链接，可附带提取码。", "warning")
            return False
        item = items[0]
        if item.source not in pan_engine.PROVIDERS:
            self.toast.emit("这里仅打开网盘分享、磁力或种子。其他链接请在工作台解析。", "warning")
            return False
        return self.panLoadShare(item.source, item.url, item.password or "", False)

    @Slot()
    def panRefreshAccounts(self) -> None:
        if not self._engine_online:
            return
        self._accounts_epoch += 1
        epoch = self._accounts_epoch

        def _loaded(result, error):
            rows = result.get("accounts") if isinstance(result, dict) else result
            if epoch != self._accounts_epoch or error or not isinstance(rows, list):
                return
            self._accounts_map.clear()
            for acc in rows:
                if isinstance(acc, dict) and isinstance(acc.get("provider"), str) and acc["provider"] in pan_engine.PROVIDERS:
                    self._set_pan_login(acc["provider"], acc.get("loggedIn"), acc.get("expired"))

            self.panAccountsChanged.emit()

        self._engine.request("accounts", {}, _loaded)

    def _emit_pan_auth(self) -> None:
        self._sync_modal()
        self.panAuthChanged.emit()

    def _stop_qr_polling(self) -> None:
        self._pan_qr_epoch += 1
        self._qr_poll_timer.stop()
        if self._pan_auth_req_id and hasattr(self._engine, "cancel"):
            self._engine.cancel(self._pan_auth_req_id)
        self._pan_auth_req_id = 0

    @Slot(str)
    def panLogin(self, provider: str) -> None:
        if provider not in pan_engine.PROVIDERS or pan_engine.is_loginless(provider):
            return
        if not self._engine_online:
            self.toast.emit("网盘引擎尚未就绪，请先点击重连。", "warning")
            return
        self._stop_qr_polling()
        if self._pan_auth_image_key and self._image_provider is not None:
            self._image_provider.put_image(self._pan_auth_image_key, None)
        self._pan_auth_open = True
        self._pan_auth_mode = "qr"
        self._pan_auth_provider = provider
        self._pan_auth_title = f"{pan_engine.PROVIDERS[provider]}扫码登录"
        self._pan_auth_instruction = (
            "打开夸克 App，使用扫一扫并在手机上确认登录。" if provider == "quark"
            else ("打开 123云盘 App 或使用微信扫一扫，并在手机上确认登录。" if provider == "pan123"
                  else "打开百度网盘 App，使用首页的扫码功能并确认登录。")
        )
        self._pan_auth_status = "正在获取二维码…"
        self._pan_auth_image_key = ""
        self._pan_auth_error = ""
        self._pan_auth_qr_id = ""
        self._emit_pan_auth()
        epoch = self._pan_qr_epoch
        self._pan_auth_req_id = self._engine.request(
            "startQR", {"provider": provider},
            lambda data, error: self._on_qr_started(data, error) if epoch == self._pan_qr_epoch else None)

    def _on_qr_started(self, code: Any, error: str) -> None:
        self._pan_auth_req_id = 0
        if not self._pan_auth_open or self._pan_auth_mode != "qr":
            return
        if error or not isinstance(code, dict):
            self._pan_auth_error = "二维码获取失败，请检查网络后重试。"
            self._pan_auth_status = ""
            self._emit_pan_auth()
            return
        pix = decode_image(code.get("image"))
        qr_id = str(code.get("id") or "")
        if pix.isNull() or not qr_id:
            self._pan_auth_error = "未收到有效二维码，请点击换一张。"
            self._pan_auth_status = ""
            self._emit_pan_auth()
            return
        self._seq += 1
        img_key = f"qr-{self._pan_auth_provider}-{self._seq}"
        if self._image_provider is not None:
            self._image_provider.put_image(img_key, pix.toImage())
        self._pan_auth_qr_id = qr_id
        self._pan_auth_image_key = img_key
        self._pan_auth_error = ""
        self._pan_auth_status = "等待扫码…"
        self._emit_pan_auth()
        self._qr_poll_timer.start(500)

    def _poll_pan_qr(self) -> None:
        if not self._pan_auth_open or self._pan_auth_mode != "qr" or not self._pan_auth_qr_id:
            return
        epoch = self._pan_qr_epoch
        self._pan_auth_req_id = self._engine.request(
            "pollQR",
            {"provider": self._pan_auth_provider, "qrId": self._pan_auth_qr_id},
            lambda data, error: self._on_qr_polled(data, error) if epoch == self._pan_qr_epoch else None,
        )

    def _on_qr_polled(self, result: Any, error: str) -> None:
        self._pan_auth_req_id = 0
        if not self._pan_auth_open or self._pan_auth_mode != "qr":
            return
        state = (result or {}).get("state") if isinstance(result, dict) else ""
        if error:
            self._pan_auth_error = pan_engine.error_text(error, "暂时无法确认扫码结果，请重试。")
            self._pan_auth_status = ""
            self._emit_pan_auth()
        elif state == "confirmed":
            self._accounts_epoch += 1
            prov = self._pan_auth_provider
            self._set_pan_login(prov, True)
            self.panAccountsChanged.emit()
            self.toast.emit(f"{pan_engine.PROVIDERS.get(prov, prov)} 登录成功。", "success")
            self._close_pan_auth_state()
        elif state in {"waiting", "scanned"}:
            self._pan_auth_status = "已扫码，请在手机上确认。" if state == "scanned" else "等待扫码…"
            self._emit_pan_auth()
            self._qr_poll_timer.start(1200)
        else:
            if self._pan_auth_image_key and self._image_provider is not None:
                self._image_provider.put_image(self._pan_auth_image_key, None)
            self._pan_auth_image_key = ""
            self._pan_auth_error = "二维码已过期，请点击换一张。" if state == "expired" else "登录未完成，请重新获取二维码。"
            self._pan_auth_status = ""
            self._emit_pan_auth()

    def _on_pending_captchas(self, result: Any, error: str) -> None:
        if error or not result:
            return
        items = result if isinstance(result, list) else result.get("items") or result.get("challenges") or []
        for ch in items:
            if isinstance(ch, dict) and ch.get("id"):
                self._enqueue_captcha(ch)

    def _enqueue_captcha(self, challenge: dict[str, Any]) -> None:
        cid = str(challenge.get("id") or "")
        if not cid or cid == self._pan_auth_captcha_id:
            return
        if any(str(x.get("id") or "") == cid for x in self._pending_captchas):
            return
        self._pending_captchas.append(dict(challenge))
        if not self._pan_auth_open:
            self._show_next_captcha()

    def _show_next_captcha(self) -> None:
        if not self._pending_captchas:
            return
        ch = self._pending_captchas.pop(0)
        cid = str(ch.get("id") or "")
        self._seq += 1
        img_key = f"cap-{cid}-{self._seq}"
        pix = decode_image(ch.get("image"))
        if not pix.isNull() and self._image_provider is not None:
            self._image_provider.put_image(img_key, pix.toImage())
        self._pan_auth_open = True
        self._pan_auth_mode = "captcha"
        self._pan_auth_captcha_id = cid
        self._pan_auth_title = "网盘图片验证码"
        self._pan_auth_instruction = "请输入网盘返回的图片验证码以继续下载。"
        self._pan_auth_status = ""
        self._pan_auth_image_key = img_key if not pix.isNull() else ""
        self._pan_auth_error = ""
        self._emit_pan_auth()

    def _close_pan_auth_state(self) -> None:
        self._stop_qr_polling()
        if self._pan_auth_image_key and self._image_provider is not None:
            self._image_provider.put_image(self._pan_auth_image_key, None)
        self._pan_auth_open = False
        self._pan_auth_mode = ""
        self._pan_auth_image_key = ""
        self._pan_auth_qr_id = ""
        self._pan_auth_captcha_id = ""
        self._pan_auth_error = ""
        self._pan_auth_status = ""
        self._emit_pan_auth()
        if self._pending_captchas:
            self._show_next_captcha()

    @Slot()
    def panAuthRefresh(self) -> None:
        if self._pan_auth_mode == "qr" and self._pan_auth_provider:
            self.panLogin(self._pan_auth_provider)

    @Slot()
    def panAuthClose(self) -> None:
        if self._pan_auth_mode == "captcha" and self._pan_auth_captcha_id:
            self.panCancelCaptcha(self._pan_auth_captcha_id)
            return
        self._close_pan_auth_state()

    @Slot()
    def panReconnect(self) -> None:
        self._pan_dirs.sync_engine(self._engine)
        self._engine_state = "connecting"
        self.engineStateChanged.emit()
        self._engine.start()

    @Slot(str, str)
    def panSubmitCaptcha(self, challengeId: str, code: str) -> None:
        cid = challengeId or self._pan_auth_captcha_id
        clean = code.strip()
        if not cid or not clean:
            self._pan_auth_error = "验证码不能为空。"
            self._emit_pan_auth()
            return
        if self._engine_online:
            self._engine.request("submitCaptcha", {"id": cid, "code": clean})
        self._close_pan_auth_state()

    @Slot(str)
    def panCancelCaptcha(self, challengeId: str) -> None:
        cid = challengeId or self._pan_auth_captcha_id
        if cid and self._engine_online:
            self._engine.request("cancelCaptcha", {"id": cid})
        self._close_pan_auth_state()

    @Slot()
    def panChooseTorrentFile(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(None, "选择校验用 BT v1 种子", "", "种子 (*.torrent)")
        if not filename:
            return
        self._choose_torrent_target_and_verify(Path(filename))

    def _choose_torrent_target_and_verify(self, torrent_path: Path) -> None:
        try:
            info, identity = torrent_input._read_metadata(torrent_path)
        except (ValueError, OSError) as err:
            self._pan_model.set_verify_state(active=False, percent=-1, state="failed", text=str(err))
            self.toast.emit(str(err), "error")
            return
        if b"files" in info:
            target = QFileDialog.getExistingDirectory(None, "选择包含全部种子文件的根目录")
        else:
            target, _ = QFileDialog.getOpenFileName(None, "选择要校验的完整文件")
        if not target:
            return
        self._torrent_verify_args = (str(torrent_path), str(target), identity)
        self.panStartOfflineVerify()

    @Slot()
    def panStartOfflineVerify(self) -> None:
        if self._verify_proc.state() != QProcess.ProcessState.NotRunning:
            self.panCancelOfflineVerify()
            return
        if not self._torrent_verify_args:
            self.panChooseTorrentFile()
            return
        filename, target, identity = self._torrent_verify_args
        self._verify_cancelled = False
        self._verify_buf = b""
        self._verify_result = {}
        self._pan_model.set_verify_state(active=True, percent=0, state="running", text="正在离线校验分块…")
        self._verify_proc.setWorkingDirectory(str(Path(__file__).resolve().parents[2]))
        python_exe = Path(sys.executable)
        if python_exe.name.lower() == "pythonw.exe":
            python_exe = python_exe.with_name("python.exe")
        self._verify_proc.start(
            str(python_exe),
            ["-m", "link_downloader.torrent_input", "--identity", identity.hex(), filename, target],
        )

    @Slot()
    def panCancelOfflineVerify(self) -> None:
        if self._verify_proc.state() != QProcess.ProcessState.NotRunning:
            self._verify_cancelled = True
            self._verify_proc.kill()

    def _on_verify_output(self) -> None:
        self._verify_buf += bytes(self._verify_proc.readAllStandardOutput())
        *lines, self._verify_buf = self._verify_buf.split(b"\n")
        for line in lines:
            try:
                frame = json.loads(line)
            except ValueError:
                continue
            if not isinstance(frame, dict):
                continue
            if "pct" in frame:
                pct = int(frame["pct"])
                self._pan_model.set_verify_state(active=True, percent=pct, state="running", text=f"正在离线校验 · {pct}%")
            else:
                self._verify_result = frame

    def _on_verify_error(self, error: Any) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._on_verify_finished(1, None)

    def _on_verify_finished(self, code: int, status: Any) -> None:
        self._on_verify_output()
        if self._verify_cancelled:
            self._pan_model.set_verify_state(active=False, percent=-1, state="cancelled", text="已停止校验，未修改本地文件。")
        elif not code and status == QProcess.ExitStatus.NormalExit and self._verify_result.get("verified"):
            cnt = self._verify_result["verified"]
            self._pan_model.set_verify_state(active=False, percent=100, state="passed", text=f"校验通过 · {cnt} 个分块一致")
        else:
            err = str(self._verify_result.get("error") or "离线校验未完成，请检查文件和目录。")
            self._pan_model.set_verify_state(active=False, percent=-1, state="failed", text=err)

    @Slot()
    def panCloseShare(self) -> None:
        self._pan_open_flow.cancel()
        self.panConfirmChanged.emit()
        self._pan_nav_token = None
        sid = self._private_pan_session
        closed_key = self._pan_model._state_share
        self._private_pan_session = ""
        self._pan_open_in_progress = False
        self._pan_pending_open = {}
        self._pan_share_generation += 1
        # Closing the share page also ends a pending open: clear the busy
        # state so the page is usable again and a late reply of that open is
        # ignored by the generation check in _opened.
        if self._busy_operation == "opening":
            self._busy_operation = ""
            self.busyOperationChanged.emit()
        self._invalidate_pan_submit("已关闭分享，未确认的提交批次已作废。")
        # Forget the state of the closed share and invalidate a pending open
        # reply, so it cannot reopen the share behind the user's back.
        if closed_key:
            self._pan_model.clear_state_share(closed_key)
        self._pan_model.set_state_share("")
        self._pan_root_entries.clear()
        self._pan_crumb_entries.clear()
        self._private_pan_raw_rows.clear()
        self._private_pan_share_meta.clear()
        self._pan_history_id = ""
        self._share_scanner.reset()
        if sid and self._engine_online:
            self._engine.request("closeShare", {"sessionId": sid})
        self._pan_model.load_pan(None)


    # ---- Pan parity bridges (parity127 H1/H2/M2): dispatch, settings, lanes ----
    def _pan_flow_detect(self, text: str, callback=None):
        return self._engine.request("detect", {"text": text}, callback)

    def _pan_flow_open_share(self, link: dict[str, Any], pwd: str, callback=None):
        return self._engine.request("openShare", {"link": link, "pwd": pwd}, callback)

    def _refresh_engine_settings(self, callback=None) -> bool:
        """Read the engine scheduling settings and mirror them into params."""
        if not self._engine_online:
            return False

        def done(settings, error):
            if isinstance(settings, dict):
                self._sync_engine_param_fields(pan_parity.params_from_settings(settings))
            if callback is not None:
                callback(settings, error)

        return self._pan_settings.refresh(done)

    def _sync_engine_param_fields(self, values: dict[str, int]) -> None:
        changed = False
        for key, value in values.items():
            if self._params.get(key) != value:
                self._params[key] = value
                changed = True
        if changed:
            self.paramsChanged.emit()

    def _push_engine_settings(self, patch: dict[str, Any], before: dict[str, int] | None = None) -> None:
        """Send only the engine scheduling keys of ``patch`` through the bridge.

        ``before`` holds the params values confirmed before this patch.  On
        any failure params go back to the engine-confirmed state (or to
        ``before`` when no snapshot is available) and the error is toasted, so
        the UI never shows a value the engine did not accept.  The user is
        told that the *engine* did not change; the fallback does not claim a
        restore for a write the engine rejected in the first place.
        """
        changes = pan_parity.settings_patch_from_params(patch)
        if not changes:
            return
        if not self._engine_online:
            if before:
                self._sync_engine_param_fields(before)
            self.toast.emit("网盘引擎未连接，调度设置未保存。", "warning")
            return

        def done(settings, error):
            if isinstance(settings, dict):
                self._sync_engine_param_fields(pan_parity.params_from_settings(settings))
                self.toast.emit("网盘调度设置已保存。", "success")
            elif error:
                confirmed = self._pan_settings.settings
                if isinstance(confirmed, dict) and pan_parity.valid_engine_settings(confirmed):
                    self._sync_engine_param_fields(pan_parity.params_from_settings(confirmed))
                elif before:
                    self._sync_engine_param_fields(before)
                self.toast.emit(error, "error")

        self._pan_settings.apply(changes, done)

    def _invalidate_platform_share(self, provider: str, reason: str = "") -> bool:
        """Forget the workbench share that belongs to a logged-out platform.

        The old session is closed at the engine, every late callback of that
        share (open, directory, submit) is invalidated by the generation bump
        and the cleared session, and the private rows of the share are
        dropped. Shares of other platforms and unresolved receipt records are
        left untouched.
        """
        provider = str(provider or "")
        if not provider:
            return False
        changed = False
        pending = self._pan_pending_open or {}
        if pending.get("provider") == provider:
            # Cancel a pending open of this platform without moving the share
            # generation of another platform's effective share.
            self._pan_pending_open = {}
            self._pan_open_in_progress = False
            self._pan_nav_token = None
            if self._busy_operation == "opening":
                self._busy_operation = ""
                self.busyOperationChanged.emit()
            changed = True
        open_provider = str(self._private_pan_share_meta.get("provider") or self._pan_model.provider or "")
        if open_provider == provider and (self._private_pan_session or self._pan_model._all_rows):
            sid = self._private_pan_session
            closed_key = self._pan_model._state_share
            self._pan_nav_token = None
            self._private_pan_session = ""
            self._pan_open_in_progress = False
            self._pan_pending_open = {}
            self._pan_share_generation += 1
            if self._busy_operation == "opening":
                self._busy_operation = ""
                self.busyOperationChanged.emit()
            # In-flight entries stay protected as unknown in the share ledger;
            # never-sent batches are dropped as not submitted.
            self._invalidate_pan_submit(reason or "已退出该平台账号，未确认的提交批次已作废。")
            if closed_key:
                self._pan_model.clear_state_share(closed_key)
            self._pan_model.set_state_share("")
            self._pan_root_entries.clear()
            self._pan_crumb_entries.clear()
            self._private_pan_raw_rows.clear()
            self._private_pan_share_meta.clear()
            self._pan_history_id = ""
            self._share_scanner.reset()
            if sid and self._pan_engine_available():
                self._engine.request("closeShare", {"sessionId": sid})
            self._pan_model.load_pan(None)
            changed = True
        return changed

    # ---- E. Real HistoryBridge Operations ----
    @Slot(str)
    def historyReopen(self, historyId: str) -> None:
        entry = self._private_history_entries.get(historyId)
        if not entry or not entry.reopen_url:
            return
        if entry.source == "video":
            self.submitMixedText(entry.reopen_url)
        else:
            self.panLoadShare(entry.source, entry.reopen_url, "", True)

    @Slot(str, str)
    def historyToolbox(self, historyId, fileTaskId):
        entry = self._private_history_entries.get(historyId)
        file = next((f for f in entry.files if f.task_id == fileTaskId), None) if entry else None
        self._toolbox.select("source", file.path if file else None, file.stamp if file else None)

    @Slot(str, str)
    def historyOpenFile(self, historyId: str, fileTaskId: str) -> None:
        self._open_history_target(historyId, fileTaskId, folder=False)

    @Slot(str, str)
    def historyOpenFolder(self, historyId: str, fileTaskId: str) -> None:
        self._open_history_target(historyId, fileTaskId, folder=True)

    def _open_history_target(self, historyId: str, fileTaskId: str, *, folder: bool) -> None:
        entry = self._private_history_entries.get(historyId)
        f = next((x for x in entry.files if x.task_id == fileTaskId), None) if entry else None
        if not f:
            self.toast.emit("历史记录已变化，请刷新后重试。", "warning")
            return
        target = f.path.parent if folder else f.path
        try:
            available = target.is_dir() if folder else f.state() == "present"
        except OSError:
            available = False
        if not available:
            self._history_debounce.start()
            self.toast.emit("原目录不可用，请检查路径和访问权限。" if folder else
                            "原文件已变化或不可用，请核对后重新关联。", "warning")
        elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))):
            self.toast.emit("系统无法打开目录。" if folder else "系统无法打开文件，请检查默认应用。", "warning")

    @Slot(str, str)
    def historyCopyPath(self, historyId: str, fileTaskId: str) -> None:
        entry = self._private_history_entries.get(historyId)
        if not entry:
            return
        f = next((x for x in entry.files if x.task_id == fileTaskId), None)
        if f and f.state() == "present":
            cb = QGuiApplication.clipboard()
            if cb:
                cb.setText(str(f.path))
            self.toast.emit("已复制本地文件路径。", "success")

    @Property("QVariantMap", notify=pendingRelocateChanged)
    def pendingRelocate(self) -> dict[str, Any]:
        return dict(self._pending_relocate)

    def _clear_pending_relocate(self) -> None:
        had = bool(self._pending_relocate or self._private_pending_relocate)
        self._pending_relocate = {}
        self._private_pending_relocate = {}
        if had:
            self.pendingRelocateChanged.emit()

    @Slot(str, str)
    def historyRelocate(self, historyId: str, fileTaskId: str) -> None:
        entry = self._private_history_entries.get(historyId)
        if not entry:
            return
        f = next((x for x in entry.files if x.task_id == fileTaskId), None)
        if not f or f.state() not in {"missing", "moved", "replaced"}:
            return
        self._pick_relocation(entry, f)

    def _pick_relocation(self, entry, f, queue_key=""):
        historyId, fileTaskId = entry.history_id, f.task_id
        picked, _ = QFileDialog.getOpenFileName(None, f"重新定位 {f.path.name}", str(f.path.parent))
        if not picked:
            self._clear_pending_relocate()
            return
        if (self._active_route != "queue" if queue_key else self._selected_history_id != historyId):
            self._clear_pending_relocate()
            self.toast.emit("选中记录已变化，未重新关联。", "warning")
            return
        target = Path(picked)
        live_entry = self._queue_product(queue_key) if queue_key else self._private_history_entries.get(historyId)
        live_file = next((x for x in live_entry.files if x.task_id == fileTaskId), None) if live_entry else None
        if (not live_entry or live_entry.history_id != historyId or not live_file
                or live_file.path != f.path or live_file.stamp != f.stamp
                or live_file.state() not in {"missing", "moved", "replaced"}):
            self._clear_pending_relocate()
            self.toast.emit("历史记录已变化，请刷新后重试。", "warning")
            return
        stamp = library.local_info(target)[1]
        if not stamp or not stamp[0]:
            self._clear_pending_relocate()
            self.toast.emit("所选文件不可用或为空文件。", "warning")
            return
        exact_match = (
            live_file.stamp is not None
            and stamp == live_file.stamp
            and target.suffix.lower() == live_file.path.suffix.lower()
        )
        if exact_match:
            self._clear_pending_relocate()
            if self._history_bridge.relocate(live_entry, live_file, target, confirmed=False, expected_stamp=stamp):
                self._reload_history_now()
                self.toast.emit("已重新定位文件。", "success")
            else:
                self.toast.emit("文件信息不匹配或已关联，请核对后重试。", "warning")
            return
        if target.name != live_file.path.name:
            self._clear_pending_relocate()
            self.toast.emit("请选择与原文件同名的现有文件，或与原文件指纹一致的文件。", "warning")
            return
        message = (
            "已选中同名文件，但无法校验文件内容是否与历史记录一致。"
            "只会修改历史记录中的文件路径，不会移动、复制或删除文件。是否继续？"
        )
        self._private_pending_relocate = {
            "queueKey": queue_key,
            "historyId": historyId,
            "taskId": fileTaskId,
            "entry": live_entry,
            "file": live_file,
            "target": target,
            "targetStamp": stamp,
        }
        self._pending_relocate = {
            "fromQueue": bool(queue_key),
            "active": True,
            "historyId": historyId,
            "taskId": fileTaskId,
            "fileName": target.name,
            "message": message,
        }
        self.pendingRelocateChanged.emit()

    @Slot(result=bool)
    def confirmHistoryRelocate(self) -> bool:
        pending = dict(self._private_pending_relocate)
        if not pending:
            return False
        self._clear_pending_relocate()
        historyId = pending["historyId"]
        fileTaskId = pending["taskId"]
        orig_file = pending["file"]
        target = pending["target"]
        picked_stamp = pending.get("targetStamp")
        queue_key = pending.get("queueKey")
        if (self._active_route != "queue" if queue_key else self._selected_history_id != historyId):
            self.toast.emit("选中记录已变化，已取消重新关联。", "warning")
            return False
        live_entry = self._queue_product(queue_key) if queue_key else self._private_history_entries.get(historyId)
        live_file = next((x for x in live_entry.files if x.task_id == fileTaskId), None) if live_entry else None
        if (not live_entry or live_entry.history_id != historyId or not live_file
                or live_file.path != orig_file.path or live_file.stamp != orig_file.stamp
                or live_file.state() not in {"missing", "moved", "replaced"}):
            self.toast.emit("历史记录已变化，已取消重新关联。", "warning")
            return False
        current_stamp = library.local_info(target)[1]
        if not current_stamp or not current_stamp[0] or (picked_stamp and current_stamp != picked_stamp):
            self.toast.emit("所选文件已变化或不可用，请重新选择后再确认。", "warning")
            return False
        if self._history_bridge.relocate(live_entry, live_file, target, confirmed=True, expected_stamp=picked_stamp):
            self._reload_history_now()
            self.toast.emit("已更新历史中的文件路径，文件未被移动。", "success")
            return True
        self.toast.emit("文件信息不匹配或已关联，请核对后重试。", "warning")
        return False

    @Slot()
    def cancelHistoryRelocate(self) -> None:
        if self._pending_relocate or self._private_pending_relocate:
            self._clear_pending_relocate()
            self.toast.emit("已取消重新关联，原路径仍保留在历史中。", "info")

    @Slot(str)
    def historyRemove(self, historyId):
        if historyId and historyId == self._selected_history_id and self._history_bridge.remove(historyId):
            if self._pending_relocate.get("historyId") == historyId:
                self._clear_pending_relocate()
            self._reload_history_now()
            self.toast.emit("已移出资源库，本地文件已保留。", "success")

    @Slot()
    def historyRefresh(self) -> None:
        self._reload_history_now()

    def _active_auth_image_keys(self) -> frozenset[str]:
        auth_key = getattr(self, "_pan_auth_image_key", "")
        return frozenset({auth_key}) if auth_key else frozenset()

    @Slot(result="QVariantMap")
    def coverCacheUsage(self) -> dict[str, Any]:
        """Count session covers and owned on-disk public thumbnails without decoding."""
        keep = self._active_auth_image_keys()
        if self._image_provider is not None and hasattr(self._image_provider, "count"):
            provider_count = self._image_provider.count(exclude=keep)
        else:
            provider_count = 0
        bridge_count = len(getattr(self._preview_bridge, "_images", {}) or {})
        memory_count = provider_count + bridge_count
        disk = PublicCovers(self._data_dir)
        try:
            files = disk.entries()
            disk_bytes = sum(p.lstat().st_size for p in files)
            summary = (
                f"会话预览 {memory_count} 张，本地封面缓存 {len(files)} 个文件（{format_size_bytes(disk_bytes)}）。"
                "清理保留历史记录、登录状态和下载文件。"
            )
            return {
                "available": True,
                "memoryCount": memory_count,
                "diskFiles": len(files),
                "diskBytes": disk_bytes,
                "summary": summary,
            }
        except OSError:
            return {
                "available": False,
                "memoryCount": memory_count,
                "diskFiles": -1,
                "diskBytes": -1,
                "summary": (
                    "当前无法统计本地封面缓存容量，清理将作用于会话预览与本地封面。"
                    "历史记录、登录状态和下载文件都会保留。"
                ),
            }

    @Slot()
    def clearCoverCache(self) -> None:
        if self._preview_bridge.is_busy:
            self.cancelParsing()
        self._preview_bridge.clear_cache()
        keep = self._active_auth_image_keys()
        if self._image_provider is not None:
            try:
                self._image_provider.clear(keep=keep)
            except TypeError:
                self._image_provider.clear()
        cleared = PublicCovers(self._data_dir).clear()
        if cleared:
            self.toast.emit("封面缓存已清理，历史记录与下载文件不受影响。", "info")
        else:
            self.toast.emit("部分本地封面缓存无法清除，请检查目录权限。", "warning")

    # ---- F. Clipboard ----
    def _on_clipboard_found(self, text: str, count: int) -> None:
        if not text or count <= 0:
            return
        self._clipboard_raw_text = text
        self._clipboard_offer_visible = True
        self._clipboard_offer_count = int(count)
        self._clipboard_offer_preview = f"检测到剪贴板中有 {int(count)} 条链接"
        self.clipboardOfferVisibleChanged.emit()
        self.clipboardOfferCountChanged.emit()
        self.clipboardOfferPreviewChanged.emit()

    @Slot()
    def acceptClipboardOffer(self) -> None:
        payload = self._clipboard_raw_text
        self.dismissClipboardOffer()
        if payload:
            self.submitMixedText(payload)

    @Slot()
    def dismissClipboardOffer(self) -> None:
        payload = self._clipboard_raw_text
        self._clipboard_raw_text = ""
        if payload:
            self._clipboard_watcher.forget(payload)
        if self._clipboard_offer_visible:
            self._clipboard_offer_visible = False
            self._clipboard_offer_count = 0
            self._clipboard_offer_preview = ""
            self.clipboardOfferVisibleChanged.emit()
            self.clipboardOfferCountChanged.emit()
            self.clipboardOfferPreviewChanged.emit()
