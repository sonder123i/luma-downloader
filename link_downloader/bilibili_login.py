"""Bilibili web QR login and the local session it leaves behind.

The flow is the ordinary public web login: the client asks the passport
endpoint for a QR address, the page renders that address locally, and the
client polls the same endpoint until the phone confirms.  No TV-client secret,
no browser cookie import and no real scan is involved here.

Only two things ever leave this module: a QR address for local rendering and a
fixed status word.  The QR key, the session cookies and the signed jump address
stay inside :class:`QrLoginClient`.  Nothing here logs, prints or writes a
credential; the session file is a JSON document wrapped by the current Windows
user's DPAPI key and replaced atomically.

The transport, the store directory and the protector are injectable so the
whole state machine can be exercised offline with synthetic responses and a
temporary directory.
"""

from __future__ import annotations

import ctypes
import hashlib
import http.cookiejar
import json
import mmap
import os
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol, Sequence

# Poll states shared with the UI.  These are the only state words callers see.
WAITING = "waiting"
SCANNED = "scanned"
EXPIRED = "expired"
SUCCESS = "success"
ERROR = "error"

GENERATE_URL = "https://passport.bilibili.com/x/passport-login/web/qrcode/generate"
POLL_URL = "https://passport.bilibili.com/x/passport-login/web/qrcode/poll"
SOURCE = "main-fe-header"

# Same mapping as the pinned original web-login section: 86101 waiting,
# 86090 scanned, 86038 expired, 0 confirmed.
_POLL_STATES = {86101: WAITING, 86090: SCANNED, 86038: EXPIRED, 0: SUCCESS}

SESSION_ENV = "LINK_DOWNLOADER_BILIBILI_SESSION_DIR"
APP_DATA_NAME = "LinkDownloadDesktop"
SESSION_FILE = "bilibili_session.bin"
SESSION_MAGIC = b"BLS1"
SESSION_VERSION = 1

TRUSTED_DOMAIN = "bilibili.com"
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)
_HEADERS = {
    "User-Agent": _UA,
    "Referer": "https://www.bilibili.com/",
    "Origin": "https://www.bilibili.com",
    "Accept": "application/json, text/plain, */*",
}

_ERROR_GENERATE = "获取二维码失败，请检查网络后重试。"
_ERROR_NETWORK = "连接站点失败，请检查网络后重试。"
_ERROR_RESPONSE = "站点返回的内容无法识别，请稍后重试。"
_ERROR_LOGIN = "登录未完成，请重新获取二维码。"
_ERROR_CANCELLED = "登录已取消，请重新获取二维码。"
_ERROR_CLOSED = "登录窗口已关闭，请重新打开。"


def trusted_host(host: str | None) -> bool:
    """True only for ``bilibili.com`` and its sub-domains."""
    if not isinstance(host, str):
        return False
    value = host.strip().casefold().rstrip(".")
    if not value:
        return False
    return value == TRUSTED_DOMAIN or value.endswith("." + TRUSTED_DOMAIN)


def trusted_url(url: str | None) -> bool:
    """True for a credential-free HTTPS address on the trusted host, port 443.

    ``urlsplit().port`` raises ``ValueError`` for a malformed or out-of-range
    port (``https://host:abc/``, ``https://host:99999/``); such an address is
    simply not trusted instead of crashing the caller.
    """
    if not isinstance(url, str) or not url:
        return False
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
        host = parts.hostname
        username = parts.username
        password = parts.password
    except ValueError:
        return False
    return (
        parts.scheme.casefold() == "https"
        and username is None
        and password is None
        and trusted_host(host)
        and port in (None, 443)
    )


class QrLoginError(RuntimeError):
    """A login step failed; the message is fixed text safe to show."""


class SessionStoreError(RuntimeError):
    """The local session could not be written or removed."""


@dataclass(frozen=True)
class SessionCookie:
    """One Bilibili cookie held in memory; the value is never printed."""

    name: str
    value: str
    domain: str
    path: str = "/"
    secure: bool = True
    expires: int | None = None

    def __repr__(self) -> str:  # keep values out of logs and tracebacks
        return f"SessionCookie(name={self.name!r}, value=<redacted>, domain={self.domain!r})"


@dataclass(frozen=True)
class BilibiliSession:
    """A confirmed login: domain-checked cookies plus the confirmation time."""

    cookies: tuple[SessionCookie, ...]
    saved_at: float

    def __repr__(self) -> str:
        return f"BilibiliSession(cookies={len(self.cookies)}, saved_at={self.saved_at!r})"

    def cookie_value(self, name: str) -> str:
        return next((item.value for item in self.cookies if item.name == name and item.value), "")

    @property
    def logged_in(self) -> bool:
        return bool(self.cookie_value("SESSDATA"))


@dataclass(frozen=True)
class QrStatus:
    """One poll result.  ``state`` is one of the five words above."""

    state: str
    message: str = ""

    @property
    def status(self) -> str:
        """Alias, so a plain status mapping can be read either way."""
        return self.state

    def __repr__(self) -> str:
        return f"QrStatus(state={self.state!r}, message={self.message!r})"


class QrUrl(str):
    """The QR address, kept only for local rendering.

    It is a plain string for callers that render it, but its ``repr`` hides the
    address so tracebacks and debug output cannot expose the encoded login key.
    """

    __slots__ = ()

    @property
    def url(self) -> str:
        return str(self)

    def __repr__(self) -> str:
        return "QrUrl(<redacted>)"


class QrTransport(Protocol):
    """The two calls a QR client needs, plus the cookies the site returned."""

    def get_json(
        self,
        url: str,
        params: Mapping[str, str],
        *,
        timeout: float = 12.0,
    ) -> Mapping[str, Any]: ...

    def close(self) -> None: ...


class _RedirectGuard(urllib.request.HTTPRedirectHandler):
    """Follow redirects only while they stay on a trusted Bilibili host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not trusted_url(newurl):
            raise urllib.error.HTTPError(
                newurl, code, "untrusted redirect", headers, fp
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class UrllibQrTransport:
    """Default transport: an in-memory cookie jar over HTTPS.

    The jar only ever collects answers from the trusted endpoints; the client
    still re-filters every cookie by Bilibili domain before saving it.
    """

    def __init__(self, timeout: float = 12.0):
        self.timeout = timeout
        self._jar = http.cookiejar.CookieJar()
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self._jar), _RedirectGuard()
        )

    def get_json(
        self, url: str, params: Mapping[str, str], *, timeout: float | None = None
    ) -> Mapping[str, Any]:
        if not trusted_url(url):
            raise QrLoginError(_ERROR_GENERATE)
        separator = "&" if "?" in url else "?"
        target = f"{url}{separator}{urllib.parse.urlencode(dict(params))}"
        request = urllib.request.Request(target, headers=_HEADERS)
        try:
            with self._opener.open(
                request, timeout=self.timeout if timeout is None else timeout
            ) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            raise QrLoginError(_ERROR_GENERATE) from None
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise QrLoginError(_ERROR_NETWORK) from None
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise QrLoginError(_ERROR_RESPONSE) from None
        if not isinstance(payload, Mapping):
            raise QrLoginError(_ERROR_RESPONSE)
        return payload

    def cookies(self) -> Sequence[SessionCookie]:
        return _cookies_from_jar(self._jar)

    def close(self) -> None:
        self._jar.clear()


def _domain_ok(domain: str) -> bool:
    return trusted_host(domain.lstrip("."))


def _cookies_from_jar(raw: Any) -> tuple[SessionCookie, ...]:
    """Read a stdlib CookieJar (or any iterable of cookie-like rows)."""
    if raw is None:
        return ()
    if callable(raw):
        raw = raw()
    result: list[SessionCookie] = []
    try:
        iterator = iter(raw)
    except TypeError:
        return ()
    for item in iterator:
        if isinstance(item, SessionCookie):
            cookie = item
        else:
            try:
                name = getattr(item, "name", None)
                value = getattr(item, "value", None)
                domain = getattr(item, "domain", None)
                path = getattr(item, "path", "/") or "/"
                secure = getattr(item, "secure", True)
                expires = getattr(item, "expires", None)
            except Exception:  # noqa: BLE001 - foreign cookie objects are skipped
                continue
            if not isinstance(name, str) or not isinstance(value, str):
                continue
            cookie = SessionCookie(
                name=name,
                value=value,
                domain=str(domain or ""),
                path=str(path),
                secure=bool(secure),
                expires=int(expires) if isinstance(expires, int) and not isinstance(expires, bool) else None,
            )
        if cookie.name and cookie.value and _domain_ok(cookie.domain):
            result.append(cookie)
    return tuple(result)


class QrLoginClient:
    """One QR challenge at a time, with the key and cookies kept private.

    ``transport_factory`` is how a later attempt gets a transport of its own:
    the default factory is :class:`UrllibQrTransport`, so a client made by the
    app never shares its cookie jar with an earlier or later challenge.  A
    caller that injects a transport instance (the offline fixture) keeps that
    instance shared on purpose; :meth:`fork` says so explicitly.
    """

    def __init__(
        self,
        transport: QrTransport | None = None,
        *,
        transport_factory: Callable[[], QrTransport] | None = None,
    ):
        if transport is not None:
            self._transport = transport
            self._transport_factory = transport_factory
        elif transport_factory is not None:
            self._transport_factory = transport_factory
            self._transport = transport_factory()
        else:
            self._transport_factory = UrllibQrTransport
            self._transport = UrllibQrTransport()
        self._lock = threading.Lock()
        self._key: str | None = None
        self._epoch = 0
        self._closed = False
        self._session: BilibiliSession | None = None

    def fork(self) -> "QrLoginClient":
        """Return a fresh client for the next attempt, with separate state.

        With the default transport the new client also gets a new transport
        and cookie jar, so a superseded attempt cannot seed the next
        challenge.  An injected transport instance is shared, because its
        owner is the one holding the connection.
        """
        factory = self._transport_factory
        if factory is None:
            return QrLoginClient(transport=self._transport)
        return QrLoginClient(transport_factory=factory)

    def generate(self) -> QrUrl:
        """Start a new challenge and return only its locally rendered address."""
        with self._lock:
            if self._closed:
                raise QrLoginError(_ERROR_CLOSED)
            self._epoch += 1
            epoch = self._epoch
            self._key = None
            self._session = None
        try:
            payload = self._transport.get_json(
                GENERATE_URL, {"source": SOURCE}, timeout=12.0
            )
        except QrLoginError:
            raise
        except Exception:  # noqa: BLE001 - a transport must not leak its error
            raise QrLoginError(_ERROR_GENERATE) from None
        with self._lock:
            if self._closed or epoch != self._epoch:
                raise QrLoginError(_ERROR_CANCELLED)
            if not isinstance(payload, Mapping):
                raise QrLoginError(_ERROR_RESPONSE)
            data = payload.get("data")
            code = payload.get("code")
            if code != 0 or not isinstance(data, Mapping):
                raise QrLoginError(_ERROR_GENERATE)
            key = data.get("qrcode_key")
            url = data.get("url")
            if not isinstance(key, str) or not key or not isinstance(url, str):
                raise QrLoginError(_ERROR_GENERATE)
            if not trusted_url(url):
                raise QrLoginError(_ERROR_GENERATE)
            self._key = key
            return QrUrl(url)

    def poll(self) -> QrStatus | None:
        """Ask for the current challenge's state.

        ``None`` means there is no live challenge: the answer arrived after
        cancel, regenerate or close, or no code was requested at all.  Such a
        stale answer must never be shown as a result or saved.
        """
        with self._lock:
            if self._closed or not self._key:
                return None
            epoch = self._epoch
            key = self._key
        try:
            payload = self._transport.get_json(
                POLL_URL, {"qrcode_key": key, "source": SOURCE}, timeout=12.0
            )
        except QrLoginError as error:
            return self._stale_or(QrStatus(ERROR, str(error)), epoch)
        except Exception:  # noqa: BLE001 - a transport must not crash the UI
            return self._stale_or(QrStatus(ERROR, _ERROR_NETWORK), epoch)
        with self._lock:
            if self._closed or epoch != self._epoch:
                return None
            if not isinstance(payload, Mapping):
                return QrStatus(ERROR, _ERROR_RESPONSE)
            data = payload.get("data")
            if not isinstance(data, Mapping):
                return QrStatus(ERROR, _ERROR_RESPONSE)
            code = data.get("code")
            state = _POLL_STATES.get(code) if isinstance(code, int) and not isinstance(code, bool) else None
            if state is None:
                return QrStatus(ERROR, _ERROR_LOGIN)
            if state == EXPIRED:
                self._key = None
                return QrStatus(EXPIRED, "二维码已过期，请点击“重新获取二维码”。")
            if state != SUCCESS:
                return QrStatus(
                    state,
                    "已扫码，请在手机上确认登录。"
                    if state == SCANNED
                    else "等待扫码：请用哔哩哔哩手机客户端扫描二维码。",
                )
            # The web response may include a browser continuation URL.
            # This client does not open it: the trusted poll request already
            # received the session cookie in its own jar.
            session = self._confirmed_session()
            if session is None:
                return QrStatus(ERROR, _ERROR_LOGIN)
            self._key = None
            self._session = session
            return QrStatus(SUCCESS, "已登录 B 站。")

    def take_session(self) -> BilibiliSession | None:
        """Return the confirmed session once, for callers that need a handle."""
        with self._lock:
            session, self._session = self._session, None
            return session

    def cancel(self) -> None:
        """Drop the current challenge; a later generate() may start a new one."""
        with self._lock:
            self._epoch += 1
            self._key = None
            self._session = None
        self._discard_transport_cookies()

    def close(self) -> None:
        """Permanently close this client; late answers stay stale and ignored."""
        with self._lock:
            self._closed = True
            self._epoch += 1
            self._key = None
            self._session = None
        self._discard_transport_cookies()
        try:
            self._transport.close()
        except Exception:  # noqa: BLE001 - closing must not fail the UI
            pass

    def _stale_or(self, status: QrStatus, epoch: int) -> QrStatus | None:
        with self._lock:
            if self._closed or epoch != self._epoch:
                return None
        return status

    def _confirmed_session(self) -> BilibiliSession | None:
        cookies = _cookies_from_jar(getattr(self._transport, "cookies", None))
        if not cookies:
            return None
        session = BilibiliSession(cookies=cookies, saved_at=time.time())
        return session if session_is_valid(session) else None

    def _discard_transport_cookies(self) -> None:
        cookies = getattr(self._transport, "cookies", None)
        jar = cookies() if callable(cookies) else cookies
        clear = getattr(jar, "clear", None)
        if callable(clear):
            try:
                clear()
            except Exception:  # noqa: BLE001 - a foreign jar may not clear
                pass


def session_is_valid(session: BilibiliSession | None, *, now: float | None = None) -> bool:
    """A session counts only with an unexpired ``SESSDATA`` on a B站 domain."""
    if not isinstance(session, BilibiliSession) or not session.logged_in:
        return False
    moment = time.time() if now is None else now
    for cookie in session.cookies:
        if cookie.name != "SESSDATA" or not cookie.value:
            continue
        if not _domain_ok(cookie.domain):
            continue
        if cookie.expires is not None and cookie.expires <= moment:
            continue
        return True
    return False


class Protector(Protocol):
    def protect(self, data: bytes) -> bytes: ...

    def unprotect(self, blob: bytes) -> bytes: ...


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


class DpapiProtector:
    """Current-user DPAPI: only the signed-in Windows user can decrypt."""

    _FLAGS = 0x1  # CRYPTPROTECT_UI_FORBIDDEN

    def protect(self, data: bytes) -> bytes:
        if os.name != "nt":
            raise SessionStoreError("当前系统不支持安全保存登录信息。")
        return self._call(data, protect=True)

    def unprotect(self, blob: bytes) -> bytes:
        if os.name != "nt":
            raise SessionStoreError("当前系统不支持安全保存登录信息。")
        return self._call(blob, protect=False)

    def _call(self, data: bytes, *, protect: bool) -> bytes:
        if not isinstance(data, (bytes, bytearray)) or not data:
            raise SessionStoreError("登录信息为空，未保存。")
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        buffer = ctypes.create_string_buffer(bytes(data), len(data))
        source = _Blob(
            len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))
        )
        output = _Blob()
        function = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
        if not function(
            ctypes.byref(source), None, None, None, None, self._FLAGS,
            ctypes.byref(output),
        ):
            raise SessionStoreError("登录信息加密失败，请重试。")
        try:
            return ctypes.string_at(output.pbData, output.cbData)
        finally:
            kernel32.LocalFree(output.pbData)


def default_session_dir() -> Path:
    """The app data directory, or the test/portable override."""
    override = os.environ.get(SESSION_ENV)
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if not base:
        base = str(Path.home() / "AppData" / "Local")
    return Path(base) / APP_DATA_NAME


def session_to_payload(session: BilibiliSession) -> dict[str, Any]:
    """The JSON document our own store writes; no refresh token is kept."""
    return {
        "version": SESSION_VERSION,
        "saved_at": session.saved_at,
        "cookies": [
            {
                "name": cookie.name,
                "value": cookie.value,
                "domain": cookie.domain,
                "path": cookie.path,
                "secure": cookie.secure,
                "expires": cookie.expires,
            }
            for cookie in session.cookies
            if _domain_ok(cookie.domain)
        ],
    }


def session_from_payload(
    payload: Any, *, require_valid: bool = True
) -> BilibiliSession | None:
    """Rebuild a session from this module's own payload shape.

    ``require_valid=False`` is used only to tell an expired file apart from a
    missing one; the returned session still carries only trusted cookies.
    """
    if not isinstance(payload, dict) or payload.get("version") != SESSION_VERSION:
        return None
    saved_at = payload.get("saved_at")
    rows = payload.get("cookies")
    if not isinstance(saved_at, (int, float)) or isinstance(saved_at, bool):
        return None
    if not isinstance(rows, list):
        return None
    cookies: list[SessionCookie] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = row.get("name")
        value = row.get("value")
        domain = row.get("domain")
        path = row.get("path", "/")
        secure = row.get("secure", True)
        expires = row.get("expires")
        if not isinstance(name, str) or not isinstance(value, str):
            continue
        if not name or not value or not _domain_ok(domain if isinstance(domain, str) else ""):
            continue
        if not isinstance(path, str) or not path.startswith("/"):
            path = "/"
        if not isinstance(secure, bool):
            secure = True
        if isinstance(expires, bool) or not isinstance(expires, int):
            expires = None
        cookies.append(
            SessionCookie(
                name=name,
                value=value,
                domain=str(domain),
                path=path,
                secure=secure,
                expires=expires,
            )
        )
    if not cookies:
        return None
    session = BilibiliSession(cookies=tuple(cookies), saved_at=float(saved_at))
    if require_valid and not session_is_valid(session):
        return None
    return session


_WIN_MUTEX_WAIT_MS = 5000
_WIN_EPOCH_MASK = (1 << 64) - 1


def _win_object_names(path: Path) -> tuple[str, str]:
    """Two distinct, app-specific Local objects derived from a session path.

    Names are from the normalized absolute path digest only: no session data,
    no secrets.  Both live in the current Windows logon session (``Local\\``).
    """
    try:
        key = os.path.normcase(str(path.resolve()))
    except OSError:
        key = os.path.normcase(os.path.abspath(str(path)))
    digest = hashlib.sha256(key.encode("utf-8", "surrogatepass")).hexdigest()
    return (f"Local\\LumaBiliSession-{digest}-mutex",
            f"Local\\LumaBiliSession-{digest}-epoch")


class _WinEpoch:
    """Named mutex + pagefile-backed named mmap holding one 64-bit generation.

    The mapping is opened under the mutex and passed back as a lease handle;
    callers keep it open from the first generation read until the commit is
    finished so that the last handle cannot close and reset the value.  The
    mutex is released between the short read and the commit, never held during
    encryption.  WAIT_ABANDONED is accepted because the generation lives in
    the mapping, not in the mutex state.
    """

    __slots__ = ("mutex_name", "map_name", "kernel32")

    def __init__(self, path: Path):
        self.mutex_name, self.map_name = _win_object_names(path)
        self.kernel32 = ctypes.windll.kernel32
        self.kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        self.kernel32.CreateMutexW.restype = ctypes.c_void_p
        self.kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        self.kernel32.WaitForSingleObject.restype = ctypes.c_uint32
        self.kernel32.ReleaseMutex.argtypes = [ctypes.c_void_p]
        self.kernel32.ReleaseMutex.restype = ctypes.c_bool
        self.kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        self.kernel32.CloseHandle.restype = ctypes.c_bool

    def acquire(self) -> Any:
        handle = self.kernel32.CreateMutexW(None, False, self.mutex_name)
        if not handle:
            raise SessionStoreError("无法创建会话同步锁，未保存。")
        status = self.kernel32.WaitForSingleObject(ctypes.c_void_p(handle), _WIN_MUTEX_WAIT_MS)
        if status not in (0, 0x80):  # WAIT_OBJECT_0 / WAIT_ABANDONED
            self.kernel32.CloseHandle(ctypes.c_void_p(handle))
            raise SessionStoreError("等待会话同步锁超时或失败，未保存。")
        return handle

    def release(self, handle: Any) -> None:
        try:
            self.kernel32.ReleaseMutex(ctypes.c_void_p(handle))
        finally:
            self.kernel32.CloseHandle(ctypes.c_void_p(handle))

    def open(self) -> mmap.mmap:
        try:
            mapping = mmap.mmap(-1, 8, tagname=self.map_name)
        except (OSError, ValueError) as error:
            raise SessionStoreError("无法打开会话代际，未保存。") from error
        if len(mapping) != 8:
            mapping.close()
            raise SessionStoreError("会话代际格式异常，未保存。")
        return mapping

    @staticmethod
    def read(mapping: mmap.mmap) -> int:
        return struct.unpack("<Q", mapping[0:8])[0]

    @staticmethod
    def bump(mapping: mmap.mmap) -> None:
        value = (_WinEpoch.read(mapping) + 1) & _WIN_EPOCH_MASK
        mapping[0:8] = struct.pack("<Q", value)
        mapping.flush()


class _StoreGate:
    """Per-file ordering shared by every store instance in this process.

    ``generation`` is bumped by :meth:`SessionStore.clear`; a save captures it
    before encrypting and refuses to replace the file when it changed, so a
    confirmation that was already in flight can never resurrect a cleared
    session.  ``lock`` serialises the write/clear critical sections of all
    instances that point at the same session file.
    """

    __slots__ = ("lock", "generation")

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.generation = 0


_STORE_GATES: dict[str, _StoreGate] = {}
_STORE_GATES_LOCK = threading.Lock()


def _gate_for(path: Path) -> _StoreGate:
    try:
        key = os.path.normcase(str(path.resolve()))
    except OSError:
        key = os.path.normcase(os.path.abspath(str(path)))
    with _STORE_GATES_LOCK:
        gate = _STORE_GATES.get(key)
        if gate is None:
            gate = _STORE_GATES[key] = _StoreGate()
        return gate


class SessionStore:
    """The one local session file: encrypted, atomically replaced, safe to lose.

    Ordering: saves that started before a ``clear()`` are discarded, saves
    that start afterwards are written normally; concurrent saves complete in
    whichever order they reach the replacement step.  Each write stages into
    its own uniquely named temporary file so two instances never collide.
    """

    def __init__(
        self,
        directory: str | os.PathLike[str] | None = None,
        *,
        protector: Protector | None = None,
        filename: str = SESSION_FILE,
    ):
        self.directory = Path(directory) if directory is not None else default_session_dir()
        self.path = self.directory / filename
        self._protector = protector if protector is not None else DpapiProtector()
        self._gate = _gate_for(self.path)
        self._lock = self._gate.lock
        self._epoch = _WinEpoch(self.path) if os.name == "nt" else None

    def _prepare(self, session: BilibiliSession) -> tuple[bytes, Path]:
        payload = session_to_payload(session)
        try:
            data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        except (TypeError, ValueError) as error:
            raise SessionStoreError("登录信息格式异常，未保存。") from error
        try:
            blob = SESSION_MAGIC + self._protector.protect(data)
        except SessionStoreError:
            raise
        except Exception:  # noqa: BLE001 - never echo a credential
            raise SessionStoreError("登录信息加密失败，请重试。") from None
        temporary = self.path.with_name(
            f"{self.path.name}.{os.getpid()}-{uuid.uuid4().hex}.tmp"
        )
        return blob, temporary

    def _replace(self, blob: bytes, temporary: Path) -> None:
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            with open(temporary, "xb") as handle:
                handle.write(blob)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
        except OSError as error:
            try:
                temporary.unlink()
            except OSError:
                pass
            raise SessionStoreError(
                "无法保存登录信息，请检查数据目录写入权限或可用空间。"
            ) from error

    def _unlink_targets(self) -> None:
        for path in self._staging_paths():
            try:
                path.unlink()
            except FileNotFoundError:
                continue
            except OSError as error:
                raise SessionStoreError("无法清除本地登录信息，请重试。") from error

    def _staging_paths(self) -> list[Path]:
        """The session file, the legacy staging name and this module's per-write names."""
        targets = [self.path, self.path.with_name(self.path.name + ".tmp")]
        prefix = self.path.name + "."
        try:
            entries = list(self.path.parent.iterdir())
        except OSError:
            entries = []
        for entry in entries:
            name = entry.name
            if (name.startswith(prefix) and name.endswith(".tmp")
                    and entry not in targets and not entry.is_dir()):
                targets.append(entry)
        return targets

    def load(self) -> BilibiliSession | None:
        """Return a usable session, or ``None`` when missing, corrupt, foreign
        or expired.  An expired session is a deliberate logged-out answer. """
        return session_from_payload(self._read())

    def load_session(self) -> BilibiliSession | None:
        return self.load()

    def status(self) -> str:
        """``valid``, ``expired`` or ``missing`` for the UI's first prompt."""
        payload = self._read()
        if not isinstance(payload, dict) or payload.get("version") != SESSION_VERSION:
            return "missing"
        session = session_from_payload(payload, require_valid=False)
        if session is None:
            return "missing"
        return "valid" if session_is_valid(session) else "expired"

    def save(self, session: BilibiliSession) -> None:
        """Persist a confirmed session; an invalid one is never written.

        On Windows the generation is shared with other processes through a
        named mutex and a pagefile-backed mapping.  The mutex is held only for
        the short generation reads and the final replacement; encryption and
        staging happen outside both locks.  The mapping handle stays open
        from the first read until the commit finishes, so the value cannot
        reset while this save is in flight.  Non-Windows keeps the original
        in-process gate.
        """
        if not isinstance(session, BilibiliSession) or not session_is_valid(session):
            raise SessionStoreError("登录信息不完整，未保存。")
        if self._epoch is None:
            with self._lock:
                generation = self._gate.generation
            blob, temporary = self._prepare(session)
            with self._lock:
                if self._gate.generation != generation:
                    raise SessionStoreError("登录状态已清除，本次保存失败。")
                self._replace(blob, temporary)
            return

        epoch = self._epoch
        handle = epoch.acquire()
        mapping = None
        try:
            try:
                mapping = epoch.open()
                generation = epoch.read(mapping)
                with self._lock:
                    local_generation = self._gate.generation
            finally:
                epoch.release(handle)
            blob, temporary = self._prepare(session)
            handle = epoch.acquire()
            try:
                if epoch.read(mapping) != generation:
                    raise SessionStoreError("登录状态已清除，本次保存失败。")
                with self._lock:
                    if self._gate.generation != local_generation:
                        raise SessionStoreError("登录状态已清除，本次保存失败。")
                    self._replace(blob, temporary)
            finally:
                epoch.release(handle)
        finally:
            if mapping is not None:
                mapping.close()

    def clear(self) -> None:
        """Remove the local session and invalidate saves already in flight.

        A missing file is already logged out, but the generation still moves
        on so a confirmation that started before this call cannot restore the
        session afterwards.  On Windows the generation is advanced under the
        same named mutex used by :meth:`save`; a lock failure is reported
        instead of pretending the clear succeeded.
        """
        if self._epoch is None:
            with self._lock:
                self._gate.generation += 1
                self._unlink_targets()
            return

        epoch = self._epoch
        handle = epoch.acquire()
        mapping = None
        try:
            mapping = epoch.open()
            epoch.bump(mapping)
            with self._lock:
                self._gate.generation += 1
                self._unlink_targets()
        finally:
            if mapping is not None:
                mapping.close()
            epoch.release(handle)

    def _read(self) -> Any | None:
        with self._lock:
            try:
                blob = self.path.read_bytes()
            except OSError:
                return None
        if not blob.startswith(SESSION_MAGIC):
            return None
        try:
            payload = self._protector.unprotect(blob[len(SESSION_MAGIC):])
            data = json.loads(payload.decode("utf-8"))
        except (SessionStoreError, ValueError, UnicodeDecodeError, OSError):
            return None
        except Exception:  # noqa: BLE001 - a corrupt file must never crash the app
            return None
        return data if isinstance(data, (dict, list)) else None


def to_http_cookie(cookie: SessionCookie) -> http.cookiejar.Cookie:
    """Convert one validated cookie for an in-memory ``CookieJar``."""
    domain = cookie.domain
    return http.cookiejar.Cookie(
        version=0,
        name=cookie.name,
        value=cookie.value,
        port=None,
        port_specified=False,
        domain=domain,
        domain_specified=True,
        domain_initial_dot=domain.startswith("."),
        path=cookie.path or "/",
        path_specified=True,
        secure=bool(cookie.secure),
        expires=cookie.expires,
        discard=cookie.expires is None,
        comment=None,
        comment_url=None,
        rest={"HttpOnly": None},
        rfc2109=False,
    )


def session_cookiejar(session: BilibiliSession) -> http.cookiejar.CookieJar:
    """A fresh in-memory jar containing only the session's B站 cookies."""
    jar = http.cookiejar.CookieJar()
    for cookie in session.cookies:
        if _domain_ok(cookie.domain):
            jar.set_cookie(to_http_cookie(cookie))
    return jar


def _media_cookie(cookie: SessionCookie) -> SessionCookie:
    """The media engine only ever gets ``Secure`` session cookies.

    A cookie row saved without the flag still belongs to an HTTPS login; if it
    travelled unsecured, a redirect from HTTPS to plain HTTP in the engine
    could send it in the clear.
    """
    return cookie if cookie.secure else replace(cookie, secure=True)


def attach_session(engine: Any, url: str) -> bool:
    """Give a downloaded/parsed Bilibili video the stored in-memory cookies.

    Only an ``https`` B站 address on the default port with no embedded
    userinfo counts as the same origin as the login.  Anything else — plain
    HTTP, another host, a non-default port, ``user:password@`` — stays
    anonymous and the stored session is not even read.

    The jar stays in the worker's memory and its cookies are domain-bound and
    forced ``Secure``, so no plaintext file is created and no cookie ever
    reaches another site or a downgraded connection.
    ``False`` means anonymous: no session, another origin, or an engine
    without a cookie jar.
    """
    if not trusted_url(url):
        return False
    jar = getattr(engine, "cookiejar", None)
    set_cookie = getattr(jar, "set_cookie", None)
    if set_cookie is None:
        # Do not even read the session file for an engine that cannot take it.
        return False
    session = SessionStore().load()
    if session is None:
        return False
    for cookie in session.cookies:
        if _domain_ok(cookie.domain):
            set_cookie(to_http_cookie(_media_cookie(cookie)))
    return True
