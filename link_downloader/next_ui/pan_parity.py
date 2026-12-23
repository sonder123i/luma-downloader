"""Pan-only parity bridge for the workbench (parity127 H1/H2/M2).

The workbench controller is a shared file, so the pan-specific behaviour that
was missing or wrong lives here as a pure-Python module with explicit,
testable boundaries.  The wiring patch for the shared controller and the
shared QML lives in ``.tmp/parity127/网盘协议与路径修复/wiring/`` and has to be
applied by the integration owner; nothing in this module changes behaviour
until that patch is applied.

Three responsibilities:

* :class:`PanOpenFlow` - dispatch every pan/BT share through the engine's
  ``detect`` first and then ``openShare`` with the exact detected share object
  (the mature path the classic ``PanPage`` already uses), including the classic
  per-provider guards, the BT exposure confirmation, stale/duplicate reply
  protection and removal of echoed codes/addresses from the share title before
  the result reaches the visible model or the history record.
* :class:`PanSettingsBridge` - read ``getSettings``; validate and persist
  engine scheduling values through the nested ``{"settings": {...}}`` envelope
  with a full read-modify-write snapshot; verify the read-back receipt and roll
  back to the original snapshot when the write is rejected or not reflected.
* :class:`PanDirectoryRouter` - keep the pan and video save directories in
  separate persisted keys while still honouring the legacy keys written by the
  classic app and older workbench builds.

Pure standard library plus the project's pure-Python parsers; no Qt import.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlsplit

from .. import link_input, pan_engine, torrent_input
from ..settings import valid_download_dir as _valid_dir

PROVIDERS = pan_engine.PROVIDERS

# ---- directory persistence keys (compatible with classic settings.json) ----
PAN_DIR_KEY = "pan_download_dir"
VIDEO_DIR_KEY = "video_download_dir"
LEGACY_DIR_KEY = "default_download_dir"

_MEGA_KEY_FORMAT = "Mega 密钥格式无效，请核对后重试。"


# ===========================================================================
# Final-boundary share password validation (mirrors the controller boundary)
# ===========================================================================

def validate_pan_secret(provider: str, secret: Any, *, allow_empty: bool = False) -> tuple[str, str]:
    """Validate a share password/key at the final boundary without echoing it.

    MEGA uses the parser's existing key shape (one optional leading ``#`` plus
    22-43 URL-safe characters); other providers keep the 32-character and
    control-character guard.  Returns ``(normalized_value, error_message)``.
    """
    raw = str(secret or "")
    if provider == "mega":
        key = link_input.mega_typed_key(raw)
        if not key:
            if not raw.strip():
                return ("", "") if allow_empty else ("", "口令不能为空")
            return "", _MEGA_KEY_FORMAT
        if link_input.MEGA_KEY.fullmatch(key) is None:
            return "", _MEGA_KEY_FORMAT
        return key, ""
    if not raw.strip():
        return ("", "") if allow_empty else ("", "口令不能为空")
    if len(raw) > 32:
        return "", "口令长度不能超过 32 个字符"
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        return "", "口令不能包含控制字符"
    return raw.strip(), ""


# ===========================================================================
# Error wording (torrent/magnet branch + unchanged delegation for pan)
# ===========================================================================

_TORRENT_FIXED_ERRORS = (
    ("不认识的种子链接", "种子链接未被引擎识别，请重新粘贴完整磁力链接或重新选择 .torrent 文件。"),
    ("磁力链接里没有种子的特征码", "磁力链接缺少种子特征码（xt=urn:btih:…），请检查链接是否完整。"),
    ("等了 3 分钟还没拿到种子信息", "暂时无法获取磁力链接的种子信息：没有可用节点或网络无法访问 DHT/Tracker；请检查网络后重试，或改用 .torrent 文件。"),
    ("还没有拿到种子信息", "暂时无法获取磁力链接的种子信息：没有可用节点或网络无法访问 DHT/Tracker；请检查网络后重试，或改用 .torrent 文件。"),
    ("添加种子失败", "引擎无法添加种子任务，请检查 .torrent 文件或磁力链接后重试。"),
    ("这不是有效的种子文件", "这不是有效的 BT 种子文件，请重新选择 .torrent 文件。"),
    ("种子信息损坏", "种子信息损坏，无法读取。"),
    ("无法创建 bt 数据目录", "无法创建 BT 数据目录，请检查应用数据目录权限。"),
    ("分块哈希", "种子分块校验失败，文件可能已损坏。"),
)


def _looks_like_torrent_detail(message: str) -> bool:
    return any(token in message for token in ("种子", "magnet:", "btih", "thunder://", ".torrent"))


def pan_error_text(detail, fallback, *, provider=None, retry_at=0):
    """Return fixed, user-readable pan/torrent wording without echoing raw input.

    The shared ``pan_engine.error_text`` has no torrent branch; this wrapper
    adds one and otherwise delegates to it unchanged.  Fixed guard messages
    returned by :func:`prepare_open` / :func:`match_share` are delivered to
    callers directly and must never be routed through this mapper.
    """
    message = str(detail or "").lower()
    if provider == "torrent" or _looks_like_torrent_detail(message):
        if "已取消" in message:
            return "已取消读取种子。"
        for needle, text in _TORRENT_FIXED_ERRORS:
            if needle.lower() in message:
                return text
        if "urn:btmh" in message or "bt v2" in message or "纯 bt v2" in message:
            return torrent_input.V2
        if "私有" in message:
            return torrent_input.PRIVATE
        if "超时" in message or "timeout" in message or "deadline" in message:
            return "读取种子信息超时，请检查网络后重试。"
        return "种子链接或文件无效，请检查后重试。"
    return pan_engine.error_text(detail, fallback, provider=provider, retry_at=retry_at)


# ===========================================================================
# H1: prepare -> detect -> guard -> openShare
# ===========================================================================

@dataclass(frozen=True)
class PreparedShare:
    provider: str
    url: str                  # address sent to detect
    password: str             # normalized password sent to openShare as ``pwd``
    candidate: Any = None     # torrent candidate tuple or LinkCandidate


@dataclass(frozen=True)
class OpenOutcome:
    status: str               # opening | already_opening | confirm_required | error
    token: int = 0
    message: str = ""


def _torrent_problem(error: ValueError) -> str:
    fixed = {torrent_input.INVALID, torrent_input.V2, torrent_input.PRIVATE, torrent_input.BAD_MAGNET,
             "仅支持封装磁力链接或 40 位 BTIH 的迅雷链接。"}
    detail = str(error)
    return detail if detail in fixed else "种子链接或文件无效，请检查后重试。"


def prepare_open(provider: str, url: str, password: str = "") -> tuple[PreparedShare | None, str]:
    """Validate one share before any engine call; return ``(prepared, problem)``.

    The accepted URL shapes are exactly what the workbench input parser
    produces: baidu/quark share URLs, canonical pan123 URL, keyless MEGA
    locator (the key travels separately), PikPak locator, magnet/thunder or a
    40-char BTIH, and an absolute local ``.torrent`` path.
    """
    provider = str(provider or "")
    text = str(url or "").strip()
    if not text:
        return None, "分享链接为空，请重新粘贴。"
    if provider in ("baidu", "quark"):
        pwd, problem = validate_pan_secret(provider, password, allow_empty=True)
        if problem:
            return None, problem
        return PreparedShare(provider, text, pwd), ""
    if provider == "pan123":
        if link_input.pan123_input_rejected(text):
            return None, "123 云盘分享链接无效，请检查分享标识后重试。"
        candidate, problem = link_input.pan123_share_input(text)
        if problem:
            return None, problem
        if candidate is None or candidate.source != "pan123":
            return None, "123 云盘分享链接无效，请检查分享标识后重试。"
        typed, key_problem = validate_pan_secret(provider, password, allow_empty=True)
        if key_problem:
            return None, key_problem
        # A typed code overrides; otherwise the inline code travels with the candidate.
        return PreparedShare(provider, candidate.url, typed or (candidate.password or ""), candidate), ""
    if provider == "mega":
        candidate, problem = link_input.mega_share_input(text)
        if problem:
            return None, problem
        if candidate is None or candidate.source != "mega":
            return None, "Mega 分享链接无效，请检查链接后重试。"
        typed, key_problem = validate_pan_secret(provider, password, allow_empty=True)
        if key_problem:
            return None, key_problem
        return PreparedShare(provider, candidate.url, typed or (candidate.password or ""), candidate), ""
    if provider == "pikpak":
        locator = link_input.pikpak_url(text)
        if not locator:
            return None, "请仅粘贴一条不含提取码和参数的 PikPak 分享链接。"
        return PreparedShare(provider, locator, "", None), ""
    if provider == "torrent":
        try:
            candidate = torrent_input.candidate(text)
        except ValueError as error:
            return None, _torrent_problem(error)
        if not candidate:
            return None, "请粘贴磁力链接、40 位 BTIH 或选择本地 .torrent 文件。"
        return PreparedShare(provider, candidate[1], "", candidate), ""
    return None, "不支持的分享来源。"


def pan123_matches(text: str, link: dict[str, Any]) -> bool:
    """The detected 123 share must be the fully validated share from this input."""
    expected = link_input.pan123_canonical(text)
    if not expected:
        return False
    expected_id = expected.rsplit("/s/", 1)[-1]
    actual_id = str(link.get("id") or "")
    if actual_id:
        return actual_id == expected_id
    return (link.get("url") or "") == expected


def match_share(provider: str, text: str, result: Any, candidate: Any = None) -> tuple[dict[str, Any] | None, str]:
    """Guard the ``detect`` result and return the exact share object to open."""
    if not isinstance(result, dict):
        return None, "无法识别分享链接，请重试。"
    raw_shares = result.get("shares")
    if not isinstance(raw_shares, list):
        raw_shares = []
    if provider == "torrent":
        if candidate is None:
            try:
                candidate = torrent_input.candidate(text)
            except ValueError as error:
                return None, _torrent_problem(error)
        link = torrent_input.matched(candidate, result)
        if not link:
            return None, "种子识别失败，请检查文件或磁力链接是否完整。"
        return link, ""
    if provider == "mega":
        locator = getattr(candidate, "url", None)
        if not locator:
            prepared, problem = link_input.mega_share_input(text)
            if problem or prepared is None:
                return None, problem or "Mega 分享链接无效，请检查链接后重试。"
            locator = prepared.url
        link = link_input.mega_single_share(result, locator)
        if link is None:
            return None, "链接来源与识别结果不一致，请检查链接。"
        return link, ""
    links = [
        item for item in raw_shares
        if isinstance(item, dict) and item.get("provider") in PROVIDERS and item.get("provider") != "torrent"
    ]
    if len(links) != 1:
        return None, "一次请粘贴一条网盘分享。" if links else "没有找到可用的网盘分享链接。"
    link = links[0]
    if link.get("provider") != provider:
        return None, "链接来源与识别结果不一致，请检查链接。"
    if provider == "pan123" and not pan123_matches(text, link):
        return None, "123 云盘分享链接无效，请检查分享标识后重试。"
    if provider == "pikpak":
        locator = link_input.pikpak_url(text)
        if (not locator or len(raw_shares) != 1 or link.get("provider") != "pikpak"
                or link.get("url") != locator or link.get("id") != locator.rsplit("/", 1)[1]
                or link.get("pwd")):
            return None, "PikPak 分享编号不一致，请检查标准分享链接。"
    if provider in ("baidu", "quark", "pan123") and link.get("pwd"):
        # A share carrying a code inside the detected object would bypass the
        # separate password field; fail closed like the classic guard.
        return None, "链接来源与识别结果不一致，请检查链接。"
    if not str(link.get("url") or "").strip():
        return None, "没有找到可用的网盘分享链接。"
    return link, ""


def password_problem(result: dict[str, Any], provider: str, *, from_history: bool = False,
                     key_supplied: bool = False) -> str:
    """Fixed wording for a share that needs a password/key (no raw echo)."""
    label = result.get("passwordLabel") or ("解密密钥" if provider == "mega" else "")
    if label == "解密密钥":
        if result.get("wrongPassword"):
            return "解密密钥不正确，请核对链接 # 后的内容或重新粘贴。"
        if from_history and not key_supplied:
            return "该记录不含解密密钥，请在右侧粘贴 # 后的密钥。"
        return "此分享需要解密密钥（# 后的部分），请粘贴后重试。"
    return "提取码不正确，请重新输入。" if result.get("wrongPassword") else "此分享需要提取码。"


def display_host_label(provider: str, url: str) -> str:
    """Display-safe fallback label for a share title (same shape as the classic guard)."""
    if provider == "torrent":
        return "BT 磁力链接（隐藏参数）"
    if provider == "telegram":
        return "Telegram 频道/消息"
    if provider == "mega":
        return "mega.nz"
    try:
        host = (urlsplit(str(url or "")).hostname or "").strip().lower()
    except ValueError:
        host = ""
    return host or str(provider or "")


def sanitize_share_title(provider: str, url: str, title: Any, secret: str = "") -> str:
    """Return a title that never carries a typed code/key or a raw address.

    The engine reply is the first point where the title enters workbench state,
    so the same rule is applied here for the visible model, the history record
    and any later caller.  The typed code itself stays in memory only for the
    ``openShare`` request (``pwd``) and is never part of the returned title.
    """
    if title is None:
        text = ""
    elif isinstance(title, str):
        text = title
    else:
        text = str(title)
    if not text:
        return text
    secret_text = str(secret or "")
    lowered = text.lower()
    if ("://" in text or lowered.startswith(("magnet:", "thunder://")) or secret_text and secret_text in text):
        return display_host_label(provider, url)
    return text


class PanOpenFlow:
    """One-at-a-time guarded ``detect -> openShare`` flow.

    * Every provider goes through ``detect``; ``openShare`` receives the exact
      share object from the guarded detect reply (never a hand-built
      ``{"provider", "url"}``).
    * A torrent/magnet request waits for :meth:`confirm` unless the caller
      passes ``confirmed=True``.  Repeating the same request while the
      confirmation is pending or while it is opening reuses the same attempt
      and receives the same reply (anti-duplicate, no second engine call).
    * A different share supersedes the previous attempt: an in-flight
      ``openShare`` (which blocks the engine while magnet metadata is fetched)
      is cancelled, and every late reply of the old attempt is ignored.
    * Callback shape: ``callback(result, error, info)`` where ``info`` carries
      ``stage`` (prepare|unavailable|confirm|detect|openShare), ``provider``,
      ``canonical_url``, ``share_key`` and ``mapped=True``.  ``error`` is final
      user wording and must be shown as-is.
    """

    CONFIRM_TEXT = "解析磁力或种子会连接其他节点并暴露网络地址，下载期间可能上传分块。"

    def __init__(self, engine: Any) -> None:
        self.engine = engine
        self._generation = 0
        self._token = 0
        self._pending: dict[str, Any] | None = None
        self._awaiting: dict[str, Any] | None = None

    # ---- public state --------------------------------------------------
    @property
    def opening(self) -> bool:
        return self._pending is not None

    @property
    def awaiting_confirmation(self) -> bool:
        return self._awaiting is not None

    @property
    def confirmation(self) -> dict[str, Any]:
        """Display-safe description of the pending torrent confirmation."""
        entry = self._awaiting
        if entry is None:
            return {}
        provider = entry["provider"]
        return {
            "token": entry["token"],
            "provider": provider,
            "text": self.CONFIRM_TEXT,
            "label": "BT 磁力链接" if entry["prepared"].url.lower().startswith("magnet:") else "BT 种子文件",
        }

    def _available(self) -> bool:
        return bool(getattr(self.engine, "online", True)) and not getattr(self.engine, "closing", False)

    def _engine_cancel(self, req_id: Any) -> None:
        if req_id and hasattr(self.engine, "cancel"):
            try:
                self.engine.cancel(req_id)
            except (TypeError, ValueError, RuntimeError):
                pass

    def _supersede(self) -> None:
        previous = self._pending
        if previous and previous.get("stage") == "openShare":
            # An openShare waiting for magnet metadata blocks the engine until
            # cancelled; the detect request is local and quick.
            self._engine_cancel(previous.get("req_id"))
        self._generation += 1
        self._pending = None
        self._awaiting = None

    def cancel(self) -> bool:
        """Cancel a pending confirmation or an in-flight open."""
        had = self._pending is not None or self._awaiting is not None
        self._supersede()
        return had

    # ---- callbacks -------------------------------------------------------
    @staticmethod
    def _notify(callbacks: list[Callable], result, error: str, info: dict[str, Any]) -> None:
        for callback in list(callbacks):
            if callback is not None:
                callback(result, error, info)

    def _finish(self, entry: dict[str, Any], result, error: str, *, stage: str,
                canonical_url: str = "") -> None:
        if self._pending is entry:
            self._pending = None
        if self._awaiting is entry:
            self._awaiting = None
        password_in_title = self._password_in_title(entry, result)
        clean_result = result
        if stage == "openShare" and not error and isinstance(result, dict):
            prepared = entry.get("prepared")
            secret = str(getattr(prepared, "password", "") or "")
            raw_title = result.get("title")
            clean_title = sanitize_share_title(entry["provider"], canonical_url, raw_title, secret)
            if clean_title != raw_title:
                # The engine reply is copied before it reaches the visible model
                # so the raw title (possibly echoing the typed code) is dropped
                # here; the request-side secret stays in memory only.
                clean_result = dict(result)
                clean_result["title"] = clean_title
        info = {
            "stage": stage,
            "provider": entry["provider"],
            "canonical_url": canonical_url,
            "share_key": entry["share_key"],
            "token": entry["token"],
            "password_in_title": password_in_title,
            "mapped": True,
        }
        self._notify(entry["callbacks"], clean_result, error, info)

    @staticmethod
    def _password_in_title(entry: dict[str, Any], result: Any) -> bool:
        """True when an engine-supplied title echoes the secret (never the secret)."""
        if not isinstance(result, dict):
            return False
        prepared = entry.get("prepared")
        secret = str(getattr(prepared, "password", "") or "")
        title = result.get("title")
        return bool(secret and isinstance(title, str) and secret in title)

    # ---- open ------------------------------------------------------------
    def open(self, provider: str, url: str, password: str = "", *, confirmed: bool = False,
             from_history: bool = False,
             callback: Callable[[Any, str, dict[str, Any]], None] | None = None,
             on_start: Callable[[int, str, str], None] | None = None) -> OpenOutcome:
        provider = str(provider or "")
        prepared, problem = prepare_open(provider, url, password)
        if problem or prepared is None:
            message = problem or "分享链接无效，请检查后重试。"
            info = {"stage": "prepare", "provider": provider, "canonical_url": "", "share_key": "",
                    "token": self._token, "mapped": True}
            if callback is not None:
                callback(None, message, info)
            return OpenOutcome("error", self._token, message)
        share_key = f"{provider}|{prepared.url}"
        match_key = (share_key, prepared.password, bool(from_history))

        # Same request while a torrent confirmation is pending: reuse it.
        awaiting = self._awaiting
        if awaiting is not None and awaiting["match_key"] == match_key:
            if callback is not None:
                awaiting["callbacks"].append(callback)
            if on_start is not None:
                awaiting["on_start"].append(on_start)
            return OpenOutcome("already_opening", awaiting["token"], "")
        # Same request already in flight: reuse the attempt.
        if self._pending is not None and self._pending["match_key"] == match_key:
            if callback is not None:
                self._pending["callbacks"].append(callback)
            if on_start is not None:
                self._pending["on_start"].append(on_start)
            return OpenOutcome("already_opening", self._pending["token"], "")

        if not self._available():
            message = "网盘引擎尚未就绪，请稍后或点击重连。"
            info = {"stage": "unavailable", "provider": provider, "canonical_url": "", "share_key": share_key,
                    "token": self._token, "mapped": True}
            if callback is not None:
                callback(None, message, info)
            return OpenOutcome("error", self._token, message)

        # A different attempt supersedes every older confirmation / in-flight open.
        self._supersede()
        self._token += 1
        entry = {
            "generation": self._generation,
            "token": self._token,
            "match_key": match_key,
            "share_key": share_key,
            "provider": prepared.provider,
            "prepared": prepared,
            "from_history": bool(from_history),
            "confirmed": bool(confirmed),
            "callbacks": [callback] if callback is not None else [],
            "on_start": [on_start] if on_start is not None else [],
            "stage": "confirm",
            "req_id": 0,
            "link": None,
        }
        if prepared.provider == "torrent" and not confirmed:
            self._awaiting = entry
            return OpenOutcome("confirm_required", entry["token"], self.CONFIRM_TEXT)
        self._start_detect(entry)
        return OpenOutcome("opening", entry["token"], "")

    def confirm(self, token: int, callback: Callable[[Any, str, dict[str, Any]], None] | None = None,
                on_start: Callable[[int, str, str], None] | None = None) -> bool:
        """Confirm the torrent request that is waiting for consent."""
        entry = self._awaiting
        if entry is None or entry["token"] != token:
            return False
        self._awaiting = None
        if not self._available():
            self._finish(entry, None, "网盘引擎尚未就绪，请稍后或点击重连。", stage="unavailable")
            return False
        entry["confirmed"] = True
        if callback is not None:
            entry["callbacks"].append(callback)
        if on_start is not None:
            entry["on_start"].append(on_start)
        if self._pending is not None and self._pending["match_key"] == entry["match_key"]:
            # Same request already in flight: join it instead of opening twice.
            self._pending["callbacks"].extend(entry["callbacks"])
            self._pending["on_start"].extend(entry["on_start"])
            return True
        self._supersede()
        self._token += 1
        entry["generation"] = self._generation
        entry["token"] = self._token
        self._start_detect(entry)
        return True

    def dismiss_confirmation(self, token: int | None = None) -> bool:
        """Drop a pending torrent confirmation without opening anything."""
        entry = self._awaiting
        if entry is None or (token is not None and entry["token"] != token):
            return False
        self._awaiting = None
        return True

    # ---- steps -----------------------------------------------------------
    def _start_detect(self, entry: dict[str, Any]) -> None:
        self._pending = entry
        entry["stage"] = "detect"
        entry["req_id"] = 0
        generation = entry["generation"]
        token = entry["token"]
        prepared: PreparedShare = entry["prepared"]
        # Let the caller bind its own per-attempt state before any request is
        # sent: an adapter may call back synchronously from request().
        hooks, entry["on_start"] = list(entry.get("on_start") or []), []
        for hook in hooks:
            if hook is not None:
                hook(token, prepared.provider, prepared.url)

        def reply(result, error):
            self._on_detect(generation, token, result, error)

        rid = self.engine.request("detect", {"text": prepared.url}, reply)
        if self._pending is entry:
            if not rid:
                # Only reached when the adapter could not send and did not call
                # back (PanEngine itself calls back with an error first).
                self._finish(entry, None, "网盘引擎未连接，请重新连接后再试。", stage="detect")
            else:
                entry["req_id"] = rid

    def _on_detect(self, generation: int, token: int, result: Any, error: Any) -> None:
        entry = self._pending
        if entry is None or entry["generation"] != generation or entry["token"] != token:
            return
        if entry["stage"] != "detect":
            return
        prepared: PreparedShare = entry["prepared"]
        if error:
            self._finish(entry, None, pan_error_text(error, "无法识别分享链接，请重试。",
                                                      provider=entry["provider"]), stage="detect")
            return
        link, problem = match_share(entry["provider"], prepared.url, result, prepared.candidate)
        if problem or link is None:
            self._finish(entry, None, problem or "无法识别分享链接，请重试。", stage="detect")
            return
        entry["link"] = link
        entry["stage"] = "openShare"
        entry["req_id"] = 0
        canonical_url = str(link.get("url") or "")
        payload = {"link": link, "pwd": prepared.password}

        def reply(opened, failed):
            self._on_open(generation, token, opened, failed)

        rid = self.engine.request("openShare", payload, reply)
        if self._pending is entry:
            if not rid:
                self._finish(entry, None, "网盘引擎未连接，打开分享失败。", stage="openShare",
                             canonical_url=canonical_url)
            else:
                entry["req_id"] = rid

    def _on_open(self, generation: int, token: int, result: Any, error: Any) -> None:
        entry = self._pending
        if entry is None or entry["generation"] != generation or entry["token"] != token:
            return
        if entry["stage"] != "openShare":
            return
        provider = entry["provider"]
        prepared: PreparedShare = entry["prepared"]
        canonical_url = str((entry.get("link") or {}).get("url") or "")
        if error or not isinstance(result, dict):
            message = pan_error_text(error, "分享解析失败，请检查链接或提取码后重试。", provider=provider)
            self._finish(entry, None, message, stage="openShare", canonical_url=canonical_url)
            return
        if result.get("needPassword"):
            message = password_problem(result, provider, from_history=entry["from_history"],
                                       key_supplied=bool(prepared.password))
            self._finish(entry, None, message, stage="openShare", canonical_url=canonical_url)
            return
        if not str(result.get("sessionId") or ""):
            self._finish(entry, None, "网盘没有返回有效的分享目录。", stage="openShare",
                         canonical_url=canonical_url)
            return
        self._finish(entry, result, "", stage="openShare", canonical_url=canonical_url)


# ===========================================================================
# H2: engine scheduling settings (read, nested write, receipt, rollback)
# ===========================================================================

ENGINE_BOUNDS: dict[str, tuple[int, int]] = {
    "maxConcurrent": (1, 20),
    "speedLimitKB": (0, 1048576),
    "maxAutoRetries": (0, 20),
}
PARAM_TO_ENGINE = {
    "engineMaxConcurrent": "maxConcurrent",
    "engineSpeedLimitKB": "speedLimitKB",
    "engineMaxAutoRetries": "maxAutoRetries",
}
ENGINE_TO_PARAM = {value: key for key, value in PARAM_TO_ENGINE.items()}
PARAM_REASONS = {
    "engineMaxConcurrent": "引擎并发必须在 1..20",
    "engineSpeedLimitKB": "引擎限速范围 0..1048576",
    "engineMaxAutoRetries": "自动重试必须在 0..20",
}


def valid_engine_settings(value: Any) -> bool:
    """True when all three scheduling keys are valid integers of the engine object."""
    if not isinstance(value, dict):
        return False
    for key, (low, high) in ENGINE_BOUNDS.items():
        item = value.get(key)
        if type(item) is not int or not low <= item <= high:
            return False
    return True


def normalize_changes(patch: dict[str, Any]) -> tuple[dict[str, int] | None, str, str]:
    """Validate a schedule patch in engine or params keys.

    Returns ``(changes, bad_key, message)``; ``changes`` is ``None`` on error.
    """
    if not isinstance(patch, dict):
        return None, "", "调度参数格式不正确。"
    changes: dict[str, int] = {}
    for key, value in patch.items():
        if key in PARAM_TO_ENGINE:
            engine_key = PARAM_TO_ENGINE[key]
        elif key in ENGINE_BOUNDS:
            engine_key = key
        else:
            return None, str(key), f"未知调度参数：{key}"
        if engine_key in changes:
            return None, str(key), "调度参数重复。"
        reason = PARAM_REASONS[ENGINE_TO_PARAM[engine_key]]
        if type(value) is not int:
            return None, str(key), reason
        low, high = ENGINE_BOUNDS[engine_key]
        if not low <= value <= high:
            return None, str(key), reason
        changes[engine_key] = value
    return changes, "", ""


def params_from_settings(settings: Any) -> dict[str, int]:
    """Map an engine ``getSettings`` reply to workbench ``params`` keys."""
    out: dict[str, int] = {}
    if not isinstance(settings, dict):
        return out
    for engine_key, param_key in ENGINE_TO_PARAM.items():
        value = settings.get(engine_key)
        if type(value) is int and not isinstance(value, bool):
            out[param_key] = value
    return out


def settings_patch_from_params(patch: dict[str, Any]) -> dict[str, int]:
    """Return only the engine scheduling keys present in a params patch."""
    return {PARAM_TO_ENGINE[key]: int(value) for key, value in patch.items()
            if key in PARAM_TO_ENGINE and type(value) is int and not isinstance(value, bool)}


class PanSettingsBridge:
    """Engine scheduling settings with full-snapshot writes and receipts.

    The pinned engine expects ``saveSettings`` as ``{"settings": {...}}`` and
    decodes the inner object over zero-values: a partial inner object resets
    unrelated fields (probe: ``connsPerTask`` 8 -> 1, ``clipboardWatch`` true
    -> false).  Every write therefore:

    1. reads the full current object with ``getSettings``;
    2. sends the full object merged with the requested changes;
    3. reads it back with ``getSettings`` and checks the requested values;
    4. restores the original snapshot when the write failed or the read-back
       does not match, then reads back again to confirm the restore.

    A write identical to the confirmed state is a no-op receipt.  Identical
    writes while one is in flight are coalesced; a conflicting write or a
    refresh while a write is in flight is rejected with readable wording.
    Callback shape: ``callback(settings_or_None, error_or_empty)``.
    """

    def __init__(self, engine: Any) -> None:
        self.engine = engine
        self.settings: dict[str, Any] | None = None   # last confirmed engine snapshot
        self.status = "unknown"                       # unknown | loading | ready | saving | error
        self.error = ""
        self.last_receipt: dict[str, Any] | None = None
        self._generation = 0
        self._busy: dict[str, Any] | None = None

    def _available(self) -> bool:
        return bool(getattr(self.engine, "online", True)) and not getattr(self.engine, "closing", False)

    @property
    def busy(self) -> bool:
        return self._busy is not None

    def reject_reason(self, patch: dict[str, Any]) -> str:
        """Synchronous pre-check for a schedule patch ('' when ``apply`` may start).

        It mirrors the guards at the top of :meth:`apply` so the shared
        controller can return False / report ``paramsError`` before mutating
        its own params.  A patch identical to the in-flight write is allowed
        (it joins that write); an empty/unchanged patch is allowed.
        """
        changes, _bad_key, problem = normalize_changes(patch)
        if changes is None:
            return problem or "调度参数无效。"
        if not changes:
            return ""
        if not self._available():
            return "网盘引擎未连接，无法保存网盘调度设置。"
        if self._busy is not None:
            op = self._busy
            if op["kind"] == "write" and op.get("changes") == changes:
                return ""
            return "正在保存网盘调度设置，请稍候再试。"
        return ""

    def invalidate(self) -> None:
        """Forget engine state when the engine stops; fail pending callers."""
        self._generation += 1
        busy, self._busy = self._busy, None
        self.settings = None
        self.status = "unknown"
        self.error = ""
        if busy is not None:
            self._notify(busy, None, "网盘引擎已断开，调度设置未确认。")

    @staticmethod
    def _notify(op: dict[str, Any], settings: dict[str, Any] | None, error: str) -> None:
        for callback in list(op.get("callbacks") or []):
            if callback is not None:
                callback(copy.deepcopy(settings), error)

    def _reject(self, message: str, callback=None) -> bool:
        self.error = message
        if callback is not None:
            callback(None, message)
        return False

    # ---- refresh ---------------------------------------------------------
    def refresh(self, callback: Callable | None = None) -> bool:
        if not self._available():
            return self._reject("网盘引擎未连接，无法读取网盘调度设置。", callback)
        if self._busy is not None:
            return self._reject("正在处理网盘调度设置，请稍候再试。", callback)
        op = {"kind": "refresh", "generation": self._generation,
              "callbacks": [callback] if callback is not None else []}
        self._busy = op
        self.status = "loading"
        self.error = ""

        def reply(result, error):
            self._on_refresh(op, result, error)

        rid = self.engine.request("getSettings", {}, reply)
        if self._busy is op and not rid:
            self._on_refresh(op, None, "网盘引擎未连接，无法读取网盘调度设置。")
        return True

    def _on_refresh(self, op: dict[str, Any], result: Any, error: Any) -> None:
        if self._busy is not op or op["generation"] != self._generation:
            return
        self._busy = None
        if error:
            message = pan_error_text(error, "无法读取网盘调度设置。", provider="engine-settings")
            self.status = "error"
            self.error = message
            self._notify(op, None, message)
            return
        if not valid_engine_settings(result):
            message = "引擎返回的调度设置不可用。"
            self.status = "error"
            self.error = message
            self._notify(op, None, message)
            return
        self.settings = copy.deepcopy(result)
        self.status = "ready"
        self.error = ""
        self._notify(op, self.settings, "")

    # ---- apply -----------------------------------------------------------
    def apply(self, patch: dict[str, Any], callback: Callable | None = None) -> bool:
        changes, _bad_key, problem = normalize_changes(patch)
        if changes is None:
            return self._reject(problem, callback)
        if not changes:
            self._notify({"callbacks": [callback]}, self.settings if self.settings is not None else {}, "")
            return True
        if not self._available():
            return self._reject("网盘引擎未连接，无法保存网盘调度设置。", callback)
        if self._busy is not None:
            op = self._busy
            if op["kind"] == "write" and op.get("changes") == changes:
                if callback is not None:
                    op["callbacks"].append(callback)
                return True
            return self._reject("正在保存网盘调度设置，请稍候再试。", callback)
        if self.settings is not None and valid_engine_settings(self.settings) and all(
                self.settings.get(key) == value for key, value in changes.items()):
            self.status = "ready"
            self.error = ""
            before = {key: self.settings.get(key) for key in ENGINE_BOUNDS}
            self.last_receipt = {"changes": dict(changes), "before": before, "after": dict(before),
                                 "verified": True, "unchanged": True, "rolled_back": False}
            self._notify({"callbacks": [callback]}, self.settings, "")
            return True
        op = {"kind": "write", "stage": "snapshot", "generation": self._generation,
              "changes": changes, "callbacks": [callback] if callback is not None else [],
              "original": None, "expected": None, "reason": ""}
        self._busy = op
        self.status = "saving"
        self.error = ""

        def reply(result, error):
            self._on_write_snapshot(op, result, error)

        rid = self.engine.request("getSettings", {}, reply)
        if self._busy is op and not rid:
            self._on_write_snapshot(op, None, "网盘引擎未连接，无法读取当前网盘调度设置。")
        return True

    # ---- write phases ----------------------------------------------------
    def _fail_write(self, op: dict[str, Any], message: str, *, keep: dict[str, Any] | None = None) -> None:
        if self._busy is op:
            self._busy = None
        self.status = "error"
        self.error = message
        if keep is not None:
            self.settings = copy.deepcopy(keep)
        self.last_receipt = {"changes": dict(op.get("changes") or {}), "before": None, "after": None,
                             "verified": False, "unchanged": False, "rolled_back": False}
        self._notify(op, None, message)

    def _on_write_snapshot(self, op: dict[str, Any], result: Any, error: Any) -> None:
        if self._busy is not op or op["generation"] != self._generation:
            return
        if op.get("stage") != "snapshot":
            # A duplicated reply for an earlier phase must not write again.
            return
        if error:
            message = pan_error_text(error, "无法读取当前网盘调度设置，未保存。", provider="engine-settings")
            self._fail_write(op, message)
            return
        if not valid_engine_settings(result):
            self._fail_write(op, "引擎返回的调度设置不可用，未保存。")
            return
        original = copy.deepcopy(result)
        expected = copy.deepcopy(result)
        expected.update(op["changes"])
        op["original"] = original
        op["expected"] = expected
        op["stage"] = "save"
        # Full merged snapshot under the mandatory ``settings`` envelope so
        # unrelated engine fields (connsPerTask, clipboardWatch, downloadDir…)
        # survive the decode.
        payload = {"settings": copy.deepcopy(expected)}

        def reply(saved, failed):
            self._on_write_saved(op, saved, failed)

        rid = self.engine.request("saveSettings", payload, reply)
        if self._busy is op and not rid:
            self._on_write_saved(op, None, "网盘引擎未连接，保存未确认。")

    def _on_write_saved(self, op: dict[str, Any], result: Any, error: Any) -> None:
        if self._busy is not op or op["generation"] != self._generation:
            return
        if op.get("stage") != "save":
            return
        if error:
            if "缺少设置" in str(error):
                message = "网盘调度保存请求格式不正确，原设置未改变。"
            else:
                message = pan_error_text(error, "保存网盘调度设置失败，原设置未改变。", provider="engine-settings")
            # A rejected write did not apply: the snapshot read at the start of
            # this operation is still the confirmed engine state.
            self._fail_write(op, message, keep=op.get("original"))
            return
        # Success reply alone is not the receipt: read back and verify.
        op["stage"] = "verify"
        op["saved_reply"] = copy.deepcopy(result) if isinstance(result, dict) else None

        def reply(readback, failed):
            self._on_write_verify(op, readback, failed)

        rid = self.engine.request("getSettings", {}, reply)
        if self._busy is op and not rid:
            self._on_write_verify(op, None, "保存后无法读回网盘调度设置。")

    def _on_write_verify(self, op: dict[str, Any], result: Any, error: Any) -> None:
        if self._busy is not op or op["generation"] != self._generation:
            return
        if op.get("stage") != "verify":
            return
        expected = op["expected"]
        if error:
            self._rollback(op, "保存后无法读回网盘调度设置")
            return
        if not valid_engine_settings(result):
            self._rollback(op, "保存后读回网盘调度设置不可用")
            return
        for key, value in op["original"].items():
            if key in ENGINE_BOUNDS:
                continue
            if result.get(key) != value:
                # The full snapshot exists so unrelated engine preferences
                # (connsPerTask, clipboardWatch, proxy, theme, downloadDir…)
                # survive.  A read-back that lost one means the write was not
                # a faithful full-snapshot write: restore the original.
                self._rollback(op, "保存后读回丢失了无关设置")
                return
        if any(result.get(key) != expected.get(key) for key in ENGINE_BOUNDS):
            self._rollback(op, "保存后读回与请求不一致")
            return
        before = {key: op["original"].get(key) for key in ENGINE_BOUNDS}
        after = {key: result.get(key) for key in ENGINE_BOUNDS}
        self._busy = None
        self.settings = copy.deepcopy(result)
        self.status = "ready"
        self.error = ""
        self.last_receipt = {"changes": dict(op["changes"]), "before": before, "after": after,
                             "verified": True, "unchanged": False, "rolled_back": False}
        self._notify(op, self.settings, "")

    # ---- rollback --------------------------------------------------------
    def _rollback(self, op: dict[str, Any], reason: str) -> None:
        original = op.get("original")
        if not valid_engine_settings(original):
            self._fail_write(op, f"{reason}，且没有可恢复的原设置，请检查网盘调度设置。")
            return
        op["stage"] = "rollback"
        op["reason"] = reason

        def reply(result, error):
            self._on_rollback_saved(op, result, error)

        rid = self.engine.request("saveSettings", {"settings": copy.deepcopy(original)}, reply)
        if self._busy is op and not rid:
            self._on_rollback_saved(op, None, "网盘引擎未连接，恢复原设置失败。")

    def _on_rollback_saved(self, op: dict[str, Any], result: Any, error: Any) -> None:
        if self._busy is not op or op["generation"] != self._generation:
            return
        if op.get("stage") != "rollback":
            return
        if error:
            self._finish_rollback_failed(op, "恢复原设置失败，请立即检查网盘调度设置。")
            return
        op["stage"] = "rollback_verify"
        op["rollback_reply"] = copy.deepcopy(result) if isinstance(result, dict) else None

        def reply(readback, failed):
            self._on_rollback_verify(op, readback, failed)

        rid = self.engine.request("getSettings", {}, reply)
        if self._busy is op and not rid:
            self._on_rollback_verify(op, None, "无法读回网盘调度设置，恢复未确认。")

    def _on_rollback_verify(self, op: dict[str, Any], result: Any, error: Any) -> None:
        if self._busy is not op or op["generation"] != self._generation:
            return
        if op.get("stage") != "rollback_verify":
            return
        original = op["original"]
        restored = (not error) and valid_engine_settings(result) and all(
            result.get(key) == original.get(key) for key in ENGINE_BOUNDS)
        if not restored:
            self._finish_rollback_failed(op, "恢复原设置未确认，请立即检查网盘调度设置。")
            return
        self._busy = None
        self.settings = copy.deepcopy(result)
        self.status = "error"
        self.error = f"{op['reason']}，已恢复原设置，请检查后重试。"
        before = {key: original.get(key) for key in ENGINE_BOUNDS}
        self.last_receipt = {"changes": dict(op["changes"]), "before": before,
                             "after": {key: result.get(key) for key in ENGINE_BOUNDS},
                             "verified": False, "unchanged": False, "rolled_back": True}
        self._notify(op, None, self.error)

    def _finish_rollback_failed(self, op: dict[str, Any], suffix: str) -> None:
        self._busy = None
        self.settings = None
        self.status = "error"
        self.error = f"{op['reason']}，{suffix}"
        self.last_receipt = {"changes": dict(op["changes"]), "before": None, "after": None,
                             "verified": False, "unchanged": False, "rolled_back": False}
        self._notify(op, None, self.error)


# ===========================================================================
# M2: separate pan / video save directories, legacy-compatible
# ===========================================================================

def _source_dir(store: Any, keys: tuple[str, ...], fallback: str) -> tuple[str, str]:
    for key in keys:
        folder = _valid_dir(store.get(key))
        if folder:
            return folder, key
    return str(fallback or ""), ""


def pan_download_dir(store: Any, fallback: str) -> str:
    """Pan directory: pan key -> legacy default (classic global pan dir) -> fallback.

    ``video_download_dir`` is deliberately not consulted, so a video override
    can never leak into the pan destination again.
    """
    return _source_dir(store, (PAN_DIR_KEY, LEGACY_DIR_KEY), fallback)[0]


def video_download_dir(store: Any, fallback: str) -> str:
    """Video directory: video override -> legacy default -> fallback."""
    return _source_dir(store, (VIDEO_DIR_KEY, LEGACY_DIR_KEY), fallback)[0]


def download_dir_source(store: Any, target: str) -> str:
    """Return the settings key currently supplying ``target`` ('' for fallback)."""
    if target == "pan":
        return _source_dir(store, (PAN_DIR_KEY, LEGACY_DIR_KEY), "")[1]
    return _source_dir(store, (VIDEO_DIR_KEY, LEGACY_DIR_KEY), "")[1]


def download_dir_for(target: str, store: Any, fallback: str) -> str:
    return pan_download_dir(store, fallback) if target == "pan" else video_download_dir(store, fallback)


def engine_download_dir(store: Any, fallback: str) -> str:
    """The pan engine ``-download`` directory: the pan lane, explicit first."""
    return pan_download_dir(store, fallback)


def sync_engine_directory(engine: Any, store: Any, fallback: str) -> bool:
    """Point a not-yet-started engine at the current pan lane directory.

    Returns True when the engine already uses (or now accepts) that folder.
    Running engines ignore ``set_download_dir`` by design; their active
    transfers are never restarted, and the next start/reconnect re-syncs.
    """
    target = engine_download_dir(store, fallback)
    if not target or engine is None or not hasattr(engine, "set_download_dir"):
        return False
    try:
        return bool(engine.set_download_dir(target))
    except (TypeError, ValueError, OSError):
        return False


class PanDirectoryRouter:
    """Resolve and persist independent pan/video directories.

    * Choosing a pan folder writes only ``pan_download_dir``; choosing a video
      folder writes only ``video_download_dir``.  ``default_download_dir`` is
      the classic global default and is never rewritten here.
    * Legacy files stay valid: pan falls back to ``default_download_dir``
      (classic global / older workbench pan choice) then the platform default;
      video falls back to ``default_download_dir`` then the platform default.
    * A saved video directory can no longer override the pan directory after
      a restart.
    """

    def __init__(self, store: Any, fallback: str) -> None:
        self.store = store
        self.fallback = str(fallback or "")

    @property
    def pan_dir(self) -> str:
        return pan_download_dir(self.store, self.fallback)

    @property
    def video_dir(self) -> str:
        return video_download_dir(self.store, self.fallback)

    def for_target(self, target: str) -> str:
        return download_dir_for(target, self.store, self.fallback)

    def source_for(self, target: str) -> str:
        return download_dir_source(self.store, target)

    def sync_engine(self, engine: Any) -> bool:
        """Point a not-yet-running engine at the current pan lane directory."""
        return sync_engine_directory(engine, self.store, self.fallback)

    def _write(self, key: str, value: str, failure: str) -> tuple[bool, str]:
        previous = self.store.get(key)
        if previous == value:
            return True, ""
        try:
            self.store.set(key, value)
        except OSError:
            return False, failure
        if getattr(self.store, "error", ""):
            # Storage failed (permissions / disk): restore the previous value
            # so the UI never shows a directory that was not persisted.
            try:
                self.store.set(key, previous if isinstance(previous, str) else "")
            except Exception:
                pass
            return False, failure
        return True, ""

    def choose(self, target: str, folder: str) -> tuple[bool, str]:
        """Persist a chosen folder for ``pan`` or ``video`` only."""
        lane = "pan" if target == "pan" else "video"
        clean = _valid_dir(folder)
        if not clean:
            return False, "请选择一个存在的绝对目录。"
        key = PAN_DIR_KEY if lane == "pan" else VIDEO_DIR_KEY
        return self._write(key, clean, "保存目录失败，请检查设置文件权限后重试。")

    def reset(self, target: str) -> tuple[bool, str]:
        """Clear the lane override so it follows the legacy/default directory again."""
        key = PAN_DIR_KEY if target == "pan" else VIDEO_DIR_KEY
        return self._write(key, "", "恢复默认目录失败，请检查设置文件权限后重试。")
