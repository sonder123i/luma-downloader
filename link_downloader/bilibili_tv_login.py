"""Standalone Bilibili TV-client long-term QR login and refresh helpers.

This module is deliberately separate from :mod:`link_downloader.bilibili_login`
so the existing web QR flow and its tests remain untouched.  No client appkey
or appsec is hardcoded in source: callers pass :class:`TvCredentials` or set
``LUMA_BILI_TV_APPKEY`` / ``LUMA_BILI_TV_APPSEC`` at runtime.

Cookies and ``tv_refresh_token`` are encrypted with the Windows DPAPI protector
(reusing :class:`bilibili_login.DpapiProtector`) and replaced atomically under
a ``BTV1`` header.  Tokens, keys, and raw cookies never appear in ``repr`` or
error messages.
"""

from __future__ import annotations

import hashlib
import json
import os
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Protocol

from . import bilibili_login

AUTH_CODE_URL = "https://passport.bilibili.com/x/passport-tv-login/qrcode/auth_code"
POLL_URL = "https://passport.bilibili.com/x/passport-tv-login/qrcode/poll"

WAITING = bilibili_login.WAITING
SCANNED = bilibili_login.SCANNED
EXPIRED = bilibili_login.EXPIRED
SUCCESS = bilibili_login.SUCCESS
ERROR = bilibili_login.ERROR

_TV_POLL_STATES = {
    86039: WAITING,
    86090: SCANNED,
    86038: EXPIRED,
    0: SUCCESS,
}

APPKEY_ENV = "LUMA_BILI_TV_APPKEY"
APPSEC_ENV = "LUMA_BILI_TV_APPSEC"
SESSION_FILE = "bilibili_tv_session.bin"
SESSION_MAGIC = b"BTV1"
SESSION_VERSION = 1

_ERROR_UNCONFIGURED = "未配置 B 站长效扫码客户端参数，请改用网页扫码登录或先配置环境变量。"
_ERROR_GENERATE = "获取长效登录二维码失败，请稍后重试。"
_ERROR_NETWORK = "连接 B 站登录服务失败，请检查网络后重试。"
_ERROR_RESPONSE = "B 站返回的内容无法识别，请稍后重试。"
_ERROR_NO_WEB_COOKIES = "B 站没有返回网页登录信息，请重试。"
_ERROR_STATE = "请先获取二维码再轮询登录状态。"


class TvLoginError(RuntimeError):
    """Fixed, credential-free error from the TV QR flow."""


@dataclass(frozen=True)
class TvCredentials:
    """Caller-supplied TV client parameters (never hardcoded in source)."""

    appkey: str
    appsec: str

    def __post_init__(self) -> None:
        if not isinstance(self.appkey, str) or not self.appkey.strip():
            raise TvLoginError(_ERROR_UNCONFIGURED)
        if not isinstance(self.appsec, str) or not self.appsec.strip():
            raise TvLoginError(_ERROR_UNCONFIGURED)

    def __repr__(self) -> str:
        return "TvCredentials(<redacted>)"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "TvCredentials":
        source = os.environ if env is None else env
        return cls(
            appkey=str(source.get(APPKEY_ENV) or "").strip(),
            appsec=str(source.get(APPSEC_ENV) or "").strip(),
        )


@dataclass(frozen=True)
class TvSession:
    """Saved TV-originated web session metadata and cookies."""

    cookies: tuple[bilibili_login.SessionCookie, ...]
    saved_at: float
    expires_at: float
    refresh_token: str = ""

    def __repr__(self) -> str:
        return (
            f"TvSession(cookies={len(self.cookies)}, saved_at={self.saved_at:.0f}, "
            f"expires_at={self.expires_at:.0f}, has_refresh={bool(self.refresh_token)})"
        )


class TvTransport(Protocol):
    def post_form(
        self, url: str, data: Mapping[str, str], *, timeout: float = 12.0
    ) -> Mapping[str, Any]: ...


class _TvRedirectGuard(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not bilibili_login.trusted_url(newurl):
            raise urllib.error.HTTPError(newurl, code, "untrusted redirect", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class UrllibTvTransport:
    """HTTPS-only form transport restricted to trusted Bilibili domains."""

    def __init__(self, timeout: float = 12.0):
        self.timeout = timeout
        self._opener = urllib.request.build_opener(_TvRedirectGuard())

    def post_form(
        self, url: str, data: Mapping[str, str], *, timeout: float | None = None
    ) -> Mapping[str, Any]:
        if not bilibili_login.trusted_url(url):
            raise TvLoginError(_ERROR_GENERATE)
        body = urllib.parse.urlencode(dict(data)).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            headers={
                "User-Agent": "Mozilla/5.0 BiliTV",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )
        try:
            with self._opener.open(
                request, timeout=self.timeout if timeout is None else timeout
            ) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError:
            raise TvLoginError(_ERROR_GENERATE) from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise TvLoginError(_ERROR_NETWORK) from None
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise TvLoginError(_ERROR_RESPONSE) from None
        if not isinstance(payload, Mapping):
            raise TvLoginError(_ERROR_RESPONSE)
        return payload


def sign_params(
    params: Mapping[str, Any],
    credentials: TvCredentials,
    *,
    ts: int | None = None,
) -> dict[str, str]:
    """Build sorted query parameters signed with MD5(query + appsec)."""
    signed = {str(k): str(v) for k, v in params.items()}
    signed["appkey"] = credentials.appkey
    signed["local_id"] = "0"
    signed["ts"] = str(int(time.time() if ts is None else ts))
    query = urllib.parse.urlencode(sorted(signed.items()))
    signed["sign"] = hashlib.md5((query + credentials.appsec).encode("utf-8")).hexdigest()
    return signed


def needs_refresh(
    session: TvSession | None,
    *,
    now: float | None = None,
    within_seconds: float = 7 * 86400,
) -> bool:
    """True when a saved TV session is close to expiry and has a refresh token."""
    if session is None or not session.refresh_token:
        return False
    ts = time.time() if now is None else now
    if session.expires_at <= 0:
        return False
    return (session.expires_at - ts) <= within_seconds


def is_expired(session: TvSession | None, *, now: float | None = None) -> bool:
    if session is None:
        return True
    ts = time.time() if now is None else now
    return session.expires_at > 0 and ts >= session.expires_at


def _build_cookies(raw_cookies: Any) -> tuple[bilibili_login.SessionCookie, ...]:
    if not isinstance(raw_cookies, list):
        return ()
    out: list[bilibili_login.SessionCookie] = []
    for item in raw_cookies:
        if not isinstance(item, Mapping):
            continue
        name = str(item.get("name") or "")
        value = str(item.get("value") or "")
        domain = str(item.get("domain") or ".bilibili.com")
        if not name or not value or not bilibili_login.trusted_host(domain.lstrip(".")):
            continue
        raw_exp = item.get("expires")
        expires = int(raw_exp) if isinstance(raw_exp, (int, float)) and not isinstance(raw_exp, bool) and raw_exp > 0 else None
        out.append(
            bilibili_login.SessionCookie(
                name=name,
                value=value,
                domain=domain,
                path=str(item.get("path") or "/"),
                secure=bool(item.get("secure", False)),
                expires=expires,
            )
        )
    return tuple(out)


def _session_payload(session: TvSession) -> bytes:
    payload = {
        "version": SESSION_VERSION,
        "saved_at": session.saved_at,
        "expires_at": session.expires_at,
        "refresh_token": session.refresh_token,
        "cookies": [
            {
                "name": c.name,
                "value": c.value,
                "domain": c.domain,
                "path": c.path,
                "secure": c.secure,
                "expires": c.expires,
            }
            for c in session.cookies
        ],
    }
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")


def _parse_session_payload(raw: bytes) -> TvSession | None:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("version") != SESSION_VERSION:
        return None
    cookies = _build_cookies(data.get("cookies"))
    if not any(c.name == "SESSDATA" for c in cookies):
        return None
    saved_at = float(data.get("saved_at") or 0.0)
    expires_at = float(data.get("expires_at") or 0.0)
    refresh_token = str(data.get("refresh_token") or "")
    return TvSession(
        cookies=cookies,
        saved_at=saved_at,
        expires_at=expires_at,
        refresh_token=refresh_token,
    )


def save_session(
    store_dir: Path | str,
    session: TvSession,
    *,
    protector: Any | None = None,
) -> Path:
    """Encrypt and atomically store a TV session under ``store_dir``."""
    target_dir = Path(store_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    prot = protector if protector is not None else bilibili_login.DpapiProtector()
    blob = prot.protect(_session_payload(session))
    header = SESSION_MAGIC + struct.pack(">BI", SESSION_VERSION, len(blob))
    dest = target_dir / SESSION_FILE
    tmp = target_dir / f".{SESSION_FILE}.{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_bytes(header + blob)
        os.replace(tmp, dest)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return dest


def load_session(
    store_dir: Path | str,
    *,
    protector: Any | None = None,
) -> TvSession | None:
    """Load and decrypt a saved TV session, returning ``None`` if absent/invalid."""
    dest = Path(store_dir) / SESSION_FILE
    if not dest.is_file():
        return None
    try:
        raw = dest.read_bytes()
    except OSError:
        return None
    if len(raw) < 9 or raw[:4] != SESSION_MAGIC:
        return None
    version, length = struct.unpack(">BI", raw[4:9])
    if version != SESSION_VERSION or 9 + length != len(raw):
        return None
    prot = protector if protector is not None else bilibili_login.DpapiProtector()
    try:
        plain = prot.unprotect(raw[9:])
    except Exception:
        return None
    return _parse_session_payload(plain)


def clear_session(store_dir: Path | str) -> bool:
    dest = Path(store_dir) / SESSION_FILE
    try:
        dest.unlink()
        return True
    except FileNotFoundError:
        return False


class TvQrLoginClient:
    """State machine for Bilibili TV-client QR login."""

    def __init__(
        self,
        credentials: TvCredentials | None = None,
        *,
        transport: TvTransport | None = None,
        protector: Any | None = None,
        store_dir: Path | str | None = None,
        clock: Any = time.time,
    ):
        self._credentials = credentials if credentials is not None else TvCredentials.from_env()
        self._transport = transport if transport is not None else UrllibTvTransport()
        self._protector = protector
        self._store_dir = Path(store_dir) if store_dir is not None else bilibili_login.default_session_dir()
        self._clock = clock
        self._lock = threading.Lock()
        self._auth_code: str | None = None

    def generate(self) -> bilibili_login.QrUrl:
        """Fetch a TV QR URL while keeping ``auth_code`` private."""
        params = sign_params({}, self._credentials, ts=int(self._clock()))
        payload = self._transport.post_form(AUTH_CODE_URL, params)
        data = payload.get("data") if isinstance(payload.get("data"), Mapping) else {}
        url = str(data.get("url") or "")
        auth_code = str(data.get("auth_code") or "")
        if payload.get("code") != 0 or not url or not auth_code:
            raise TvLoginError(_ERROR_GENERATE)
        with self._lock:
            self._auth_code = auth_code
        return bilibili_login.QrUrl(url)

    def poll(self) -> bilibili_login.QrStatus:
        """Poll the current QR login; persist encrypted cookies on confirmation."""
        with self._lock:
            auth_code = self._auth_code
        if not auth_code:
            raise TvLoginError(_ERROR_STATE)
        params = sign_params({"auth_code": auth_code}, self._credentials, ts=int(self._clock()))
        payload = self._transport.post_form(POLL_URL, params)
        code = payload.get("code")
        state = _TV_POLL_STATES.get(code, ERROR)
        if state == SUCCESS:
            data = payload.get("data") if isinstance(payload.get("data"), Mapping) else {}
            cookie_info = data.get("cookie_info") if isinstance(data.get("cookie_info"), Mapping) else {}
            cookies = _build_cookies(cookie_info.get("cookies"))
            if not any(c.name == "SESSDATA" for c in cookies):
                return bilibili_login.QrStatus(ERROR, _ERROR_NO_WEB_COOKIES)
            now = float(self._clock())
            expires_in = int(data.get("expires_in") or 0)
            session = TvSession(
                cookies=cookies,
                saved_at=now,
                expires_at=(now + expires_in) if expires_in > 0 else 0.0,
                refresh_token=str(data.get("refresh_token") or ""),
            )
            save_session(self._store_dir, session, protector=self._protector)
            with self._lock:
                self._auth_code = None
            return bilibili_login.QrStatus(SUCCESS, "")
        if state == EXPIRED:
            with self._lock:
                self._auth_code = None
        message = "" if state in (WAITING, SCANNED, EXPIRED) else _ERROR_GENERATE
        return bilibili_login.QrStatus(state, message)
