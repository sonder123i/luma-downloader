"""Hold one locally supplied YouTube session and hand it to the media engine.

The first version of YouTube sign-in is deliberately manual: the user signs in
with their own browser through the site's ordinary flow, exports a Netscape
``cookies.txt`` and picks that file here.  Nothing in this module opens a login
page, reads a browser profile, asks for a password or performs a network
request.  An imported session is a local credential only; the application
never claims the account was verified, and the site may still ask for a
challenge on a later request, whose error is reported like any other.

Two shapes leave this module: fixed, redacted Chinese text for the UI, and an
in-memory cookie jar for the engine.  A cookie value is never logged, printed,
placed in an exception, written to the queue or history, or exported to a
plaintext file.  The store is one DPAPI-wrapped document in the same per-user
directory as the Bilibili session, replaced atomically.
"""

from __future__ import annotations

import json
import http.cookiejar
import os
import re
import threading
import time
import urllib.parse
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from . import bilibili_login

# The three public hosts a YouTube session may cover.  A trailing dot, a
# look-alike such as ``www.youtube.com.evil.test`` and every other sub-domain
# (``music.youtube.com``) are outside the contract.
YOUTUBE_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com"})
# Cookie names that only a signed-in YouTube session carries.  Any one of them
# is enough; ``PREF`` and similar preferences are kept as accompanying rows but
# never make a file a login on their own.
LOGIN_COOKIE_NAMES = frozenset({
    "SID",
    "SAPISID",
    "__Secure-1PAPISID",
    "__Secure-3PAPISID",
})

SESSION_FILE = "youtube_session.bin"
SESSION_MAGIC = b"YTS1"
SESSION_VERSION = 1

# Bounds that keep a hostile or accidental file from exhausting memory or
# producing an unreadable session.  A real browser export is far smaller.
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_LINE_CHARS = 8192
MAX_DOMAIN_CHARS = 253
MAX_PATH_CHARS = 1024
MAX_NAME_CHARS = 256
MAX_VALUE_CHARS = 4096
MAX_COOKIES = 512

_HTTP_ONLY_PREFIX = "#HttpOnly_"
_NAME = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+\Z")
_EXPIRES = re.compile(r"[0-9]{1,12}\Z")
# RFC 6265 ``cookie-octet``: printable US-ASCII minus space, double quote,
# comma, semicolon and backslash.  A retained value outside this set could
# change the structure of the ``Cookie`` header it is serialised into.
_COOKIE_OCTETS = re.compile(r"[!\x23-\x2B\x2D-\x3A\x3C-\x5B\x5D-\x7E]*\Z")

_ERR_UNREADABLE = "无法读取所选 cookies.txt，请确认文件存在且可读。"
_ERR_SOURCE = "不能导入本地会话文件本身，请选择 cookies.txt。"
_ERR_TOO_LARGE = "cookies.txt 过大，无法导入。"
_ERR_FORMAT = "cookies.txt 格式无效，请使用 Netscape 格式的导出文件。"
_ERR_NO_LOGIN = "没有找到可用的 YouTube 登录 Cookie，导入失败。"
_ERR_PROTECT = "登录信息加密失败，请重试。"
_ERR_SAVE = "无法保存登录信息，请检查数据目录的写入权限或可用空间。"
_ERR_CLEAR = "无法清除本地登录信息，请重试。"


class SessionError(RuntimeError):
    """An import, read or clear step failed; the message is fixed safe text."""


@dataclass(frozen=True)
class Cookie:
    """One retained cookie.  The value never appears in ``repr``."""

    name: str
    value: str
    domain: str
    path: str = "/"
    secure: bool = True
    expires: int | None = None
    http_only: bool = False

    def __repr__(self) -> str:  # keep values out of logs and tracebacks
        return (
            f"Cookie(name={self.name!r}, value=<redacted>, "
            f"domain={self.domain!r}, path={self.path!r})"
        )

    def expired(self, now: float | None = None) -> bool:
        if self.expires is None:
            return False
        moment = time.time() if now is None else now
        return self.expires <= moment

    @property
    def login(self) -> bool:
        return self.name in LOGIN_COOKIE_NAMES and bool(self.value)


def default_session_path() -> Path:
    """The independent session file beside the Bilibili one."""
    return bilibili_login.default_session_dir() / SESSION_FILE


def _accepted_domain(domain: str) -> str | None:
    """Return the folded bare host for an accepted domain, or ``None``."""
    base = domain[1:] if domain.startswith(".") else domain
    folded = base.casefold()
    return folded if folded in YOUTUBE_HOSTS else None


def _ambiguous_youtube_domain(domain: str) -> bool:
    """True for a YouTube-shaped domain that cannot be interpreted safely.

    A doubled leading dot or a trailing dot names an ambiguous host; such a row
    fails the import instead of being silently dropped, because the file is
    probably hand-edited.  A look-alike or an unrelated sub-domain is simply
    another site and is ignored by the caller.
    """
    folded = domain.casefold()
    if "youtube.com" not in folded:
        return False
    if domain.startswith(".."):
        return True
    if folded.endswith(".") and folded.rstrip(".").lstrip(".") in YOUTUBE_HOSTS:
        return True
    return False


def _valid_text(value: str, *, limit: int) -> bool:
    if not isinstance(value, str) or not value or len(value) > limit:
        return False
    return all(0x20 <= ord(char) < 0x7F for char in value)


def _cookie_value_ok(value: str) -> bool:
    """True for an RFC 6265 cookie value, optionally wrapped in one quote pair."""
    if not isinstance(value, str) or not value or len(value) > MAX_VALUE_CHARS:
        return False
    if _COOKIE_OCTETS.fullmatch(value):
        return True
    if len(value) > 2 and value.startswith('"') and value.endswith('"'):
        return bool(_COOKIE_OCTETS.fullmatch(value[1:-1]))
    return False


@dataclass(frozen=True)
class _Row:
    domain: str
    host_only: bool
    path: str
    expires: int | None
    name: str
    value: str
    http_only: bool


def _parse_row(line: str) -> _Row:
    """Parse one seven-column Netscape row, or raise :class:`SessionError`.

    Structural fields (column count, flags, expiry shape, absolute path, cookie
    name) are checked for every row because a file that is not seven-column
    Netscape is not a usable export at all.  The value's characters are checked
    later, only for a row this module would actually keep, so an unrelated
    site's unusual value does not spoil a YouTube import.
    """
    http_only = False
    if line.startswith(_HTTP_ONLY_PREFIX):
        http_only = True
        line = line[len(_HTTP_ONLY_PREFIX):]
    if len(line) > MAX_LINE_CHARS:
        raise SessionError(_ERR_FORMAT)
    fields = line.split("\t")
    if len(fields) != 7:
        raise SessionError(_ERR_FORMAT)
    domain, include, path, secure, expires, name, value = fields

    if not _valid_text(domain, limit=MAX_DOMAIN_CHARS):
        raise SessionError(_ERR_FORMAT)
    if include not in ("TRUE", "FALSE"):
        raise SessionError(_ERR_FORMAT)
    if secure not in ("TRUE", "FALSE"):
        raise SessionError(_ERR_FORMAT)
    if not path.startswith("/") or not _valid_text(path, limit=MAX_PATH_CHARS):
        raise SessionError(_ERR_FORMAT)
    if expires == "":
        expiry: int | None = None
    elif _EXPIRES.fullmatch(expires):
        expiry = int(expires)
        if expiry == 0:  # Netscape session cookie
            expiry = None
    else:
        raise SessionError(_ERR_FORMAT)
    if not _NAME.fullmatch(name) or len(name) > MAX_NAME_CHARS:
        raise SessionError(_ERR_FORMAT)
    return _Row(
        domain=domain,
        host_only=include == "FALSE",
        path=path,
        expires=expiry,
        name=name,
        value=value,
        http_only=http_only,
    )


def _row_cookie(row: _Row) -> Cookie | None:
    """Turn a parsed row into a retained cookie, or ``None`` to ignore it."""
    base = _accepted_domain(row.domain)
    if base is None:
        return None
    # Everything kept is domain-scoped to the YouTube host and forced Secure,
    # so a downgraded or redirected request can never carry it in the clear.
    domain = base if row.host_only else "." + base
    return Cookie(
        name=row.name,
        value=row.value,
        domain=domain,
        path=row.path,
        secure=True,
        expires=row.expires,
        http_only=row.http_only,
    )


def parse_cookies(text: str, *, now: float | None = None) -> tuple[Cookie, ...]:
    """Parse a Netscape document into the cookies a YouTube session keeps.

    Only rows for the three public YouTube hosts survive; an expired row is
    dropped, and the result is empty unless at least one live login cookie
    remains.  A malformed row or an ambiguous YouTube domain raises
    :class:`SessionError`.
    """
    moment = time.time() if now is None else now
    kept: list[Cookie] = []
    seen: set[tuple[str, str, str]] = set()
    for raw in text.split("\n"):
        line = raw[:-1] if raw.endswith("\r") else raw
        if not line.strip():
            continue
        if line.startswith(_HTTP_ONLY_PREFIX):
            body = line[len(_HTTP_ONLY_PREFIX):]
            if body.startswith(("#", "$")) or not body.strip():
                continue
        elif line.startswith(("#", "$")):
            continue
        row = _parse_row(line)
        bare = row.domain[1:] if row.domain.startswith(".") else row.domain
        if _ambiguous_youtube_domain(row.domain) or _ambiguous_youtube_domain(bare):
            raise SessionError(_ERR_FORMAT)
        if _accepted_domain(row.domain) is None:
            # Another site: ignored without imposing this module's value rules.
            continue
        if row.host_only and row.domain.startswith("."):
            # A leading dot means "include sub-domains"; the two disagree.
            raise SessionError(_ERR_FORMAT)
        if not _cookie_value_ok(row.value):
            raise SessionError(_ERR_FORMAT)
        cookie = _row_cookie(row)
        if cookie.expired(moment):
            continue
        key = (cookie.domain, cookie.path, cookie.name)
        if key in seen:
            # A later row for the same scope replaces the earlier one, which is
            # what a browser does; keeping the first would silently prefer a
            # stale value.
            kept = [item for item in kept if (item.domain, item.path, item.name) != key]
        seen.add(key)
        kept.append(cookie)
        if len(kept) > MAX_COOKIES:
            raise SessionError(_ERR_FORMAT)
    if not any(cookie.login for cookie in kept):
        raise SessionError(_ERR_NO_LOGIN)
    return tuple(kept)


def _live(cookies: Iterable[Cookie], *, now: float | None = None) -> tuple[Cookie, ...]:
    moment = time.time() if now is None else now
    alive = tuple(cookie for cookie in cookies if not cookie.expired(moment))
    if not any(cookie.login for cookie in alive):
        return ()
    return alive


def to_http_cookie(cookie: Cookie) -> Any:
    """Convert one retained cookie for a stdlib/yt-dlp cookie jar."""
    import http.cookiejar

    domain = cookie.domain
    specified = domain.startswith(".")
    return http.cookiejar.Cookie(
        version=0,
        name=cookie.name,
        value=cookie.value,
        port=None,
        port_specified=False,
        domain=domain,
        domain_specified=specified,
        domain_initial_dot=specified,
        path=cookie.path or "/",
        path_specified=True,
        secure=True,
        expires=cookie.expires,
        discard=cookie.expires is None,
        comment=None,
        comment_url=None,
        rest={"HttpOnly": None} if cookie.http_only else {},
        rfc2109=False,
    )


def _payload(cookies: Iterable[Cookie]) -> dict[str, Any]:
    return {
        "version": SESSION_VERSION,
        "saved_at": time.time(),
        "cookies": [
            {
                "name": cookie.name,
                "value": cookie.value,
                "domain": cookie.domain,
                "path": cookie.path,
                "secure": True,
                "expires": cookie.expires,
                "http_only": cookie.http_only,
            }
            for cookie in cookies
        ],
    }


def _cookies_from_payload(payload: Any) -> tuple[Cookie, ...]:
    if not isinstance(payload, dict) or payload.get("version") != SESSION_VERSION:
        return ()
    rows = payload.get("cookies")
    if not isinstance(rows, list):
        return ()
    result: list[Cookie] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = row.get("name")
        value = row.get("value")
        domain = row.get("domain")
        path = row.get("path", "/")
        expires = row.get("expires")
        if not isinstance(name, str) or not _NAME.fullmatch(name or ""):
            continue
        if not isinstance(value, str) or not _cookie_value_ok(value):
            continue
        if not isinstance(domain, str) or _accepted_domain(domain) is None:
            continue
        if _ambiguous_youtube_domain(domain):
            continue
        if not isinstance(path, str) or not path.startswith("/"):
            path = "/"
        if isinstance(expires, bool) or not isinstance(expires, int):
            expires = None
        result.append(
            Cookie(
                name=name,
                value=value,
                domain=domain,
                path=path,
                secure=True,
                expires=expires,
                http_only=bool(row.get("http_only")),
            )
        )
    return _live(result)


class SessionStore:
    """The one local YouTube session file: encrypted, atomic, safe to lose."""

    def __init__(self, path: Path | str | None = None, *, protector=None):
        self.path = Path(path) if path is not None else default_session_path()
        self._protector = (
            protector if protector is not None else bilibili_login.DpapiProtector()
        )
        self._lock = threading.Lock()

    # -- reading ---------------------------------------------------------

    def load(self) -> tuple[Cookie, ...]:
        """Return the usable cookies, or an empty tuple.

        Missing, corrupt, foreign-protector and expired files all read as
        empty, so the caller stays anonymous instead of failing.
        """
        blob = self._read()
        if blob is None:
            return ()
        try:
            payload = self._protector.unprotect(blob)
        except Exception:  # noqa: BLE001 - a corrupt file must never crash
            return ()
        try:
            data = json.loads(payload.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return ()
        return _cookies_from_payload(data)

    # -- writing ---------------------------------------------------------

    def import_file(self, source: Path | str) -> None:
        """Import one explicitly chosen Netscape file, or raise SessionError.

        The source is only ever read.  The parsed cookies are protected before
        anything is written, and the file is replaced atomically, so a failed
        import leaves the previous valid session exactly as it was.
        """
        path = Path(source) if not isinstance(source, Path) else source
        self._reject_self(path)
        text = self._read_source(path)
        cookies = parse_cookies(text)
        self._write(cookies)

    def clear(self) -> None:
        """Remove the local session and any staging copy; missing is cleared."""
        with self._lock:
            for target in self._staging_paths():
                try:
                    target.unlink()
                except FileNotFoundError:
                    continue
                except OSError:
                    raise SessionError(_ERR_CLEAR) from None

    def _staging_paths(self) -> list[Path]:
        """The session file plus its legacy and per-write staging names."""
        targets = [self.path, self.path.with_name(self.path.name + ".tmp")]
        try:
            targets.extend(self.path.parent.glob(self.path.name + ".*.tmp"))
        except OSError:
            pass
        return targets

    # -- internals -------------------------------------------------------

    def _reject_self(self, source: Path) -> None:
        try:
            if source.resolve() == self.path.resolve():
                raise SessionError(_ERR_SOURCE)
        except OSError:
            return
        try:
            if self.path.exists() and os.path.samefile(source, self.path):
                raise SessionError(_ERR_SOURCE)
        except OSError:
            return

    def _read_source(self, source: Path) -> str:
        # One bounded read: a sparse or growing file is never read past the
        # limit, and no stat-then-read race can change the bytes in between.
        try:
            with open(source, "rb") as handle:
                raw = handle.read(MAX_FILE_BYTES + 1)
        except OSError:
            raise SessionError(_ERR_UNREADABLE) from None
        if len(raw) > MAX_FILE_BYTES:
            raise SessionError(_ERR_TOO_LARGE)
        try:
            return raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise SessionError(_ERR_FORMAT) from None

    def _write(self, cookies: tuple[Cookie, ...]) -> None:
        try:
            data = json.dumps(
                _payload(cookies), ensure_ascii=False, separators=(",", ":")
            ).encode("utf-8")
        except (TypeError, ValueError):
            raise SessionError(_ERR_FORMAT) from None
        try:
            blob = SESSION_MAGIC + self._protector.protect(data)
        except Exception:  # noqa: BLE001 - never echo a credential or fall back
            # A failed protection must never fall back to a plaintext write.
            raise SessionError(_ERR_PROTECT) from None
        with self._lock:
            # A unique name per write: two instances of the app must never
            # stage over each other's encrypted temporary file.
            temporary = self.path.with_name(
                f"{self.path.name}.{os.getpid()}-{uuid.uuid4().hex}.tmp"
            )
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with open(temporary, "xb") as handle:
                    handle.write(blob)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, self.path)
            except OSError:
                try:
                    temporary.unlink()
                except OSError:
                    pass
                raise SessionError(_ERR_SAVE) from None

    def _read(self) -> bytes | None:
        try:
            with open(self.path, "rb") as handle:
                blob = handle.read(MAX_FILE_BYTES + 1)
        except OSError:
            return None
        if len(blob) > MAX_FILE_BYTES or not blob.startswith(SESSION_MAGIC):
            return None
        return blob[len(SESSION_MAGIC):]


def trusted_url(url: str | None) -> bool:
    """True only for the raw HTTPS address of one of the three public hosts.

    ``http``, ``youtu.be``, a look-alike, a trailing dot, embedded userinfo, a
    malformed or explicit empty port and any non-default port are all refused.
    """
    if not isinstance(url, str) or not url:
        return False
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
        host = parts.hostname
    except ValueError:
        return False
    if parts.scheme.casefold() != "https" or not host:
        return False
    if parts.username is not None or parts.password is not None:
        return False
    if host.casefold() not in YOUTUBE_HOSTS:
        return False
    if port not in (None, 443):
        return False
    if port is None and parts.netloc.rsplit("@", 1)[-1].endswith(":"):
        return False
    return True


def attach_session(engine: Any, source_url: str) -> bool:
    """Give an engine for a trusted YouTube address the stored cookies.

    The gate runs on the *raw* input the user supplied, before the session is
    read, so an http link, ``youtu.be``, a look-alike host or a non-default
    port stays anonymous.  Cookies go into the engine's own yt-dlp cookie jar
    with their domain, path and expiry, so only youtube.com requests can ever
    carry them; no global ``Cookie`` header, ``cookiefile`` option, browser
    extraction or temporary export is used.  ``False`` means anonymous.
    """
    if not trusted_url(source_url):
        return False
    jar = getattr(engine, "cookiejar", None)
    set_cookie = getattr(jar, "set_cookie", None)
    if not callable(set_cookie):
        # Do not read the session for an engine that cannot take it.
        return False
    cookies = SessionStore().load()
    if not cookies:
        return False
    _scope_jar(jar)
    for cookie in cookies:
        set_cookie(to_http_cookie(cookie))
    return True


class _ScopedCookiePolicy(http.cookiejar.DefaultCookiePolicy):
    """Release cookies only to the three public YouTube hosts over HTTPS.

    yt-dlp asks its jar for the cookies of every request URL, so the jar's own
    policy is where an imported session has to be bounded: a ``.youtube.com``
    cookie must not reach ``music.youtube.com`` or a non-default port just
    because the stdlib domain match is wider, and a request to Google, a media
    CDN, Bilibili or a third party must never carry it.  Host-only/domain and
    path matching still come from the stdlib implementation below.
    """

    def return_ok(self, cookie, request):
        if not trusted_url(request.get_full_url()):
            return False
        return super().return_ok(cookie, request)


def _scope_jar(jar: Any) -> None:
    """Install the scoped policy on an engine jar, preserving its settings."""
    set_policy = getattr(jar, "set_policy", None)
    if not callable(set_policy):
        # A foreign jar without a policy is left exactly as its owner made it.
        return
    current = getattr(jar, "_policy", None)
    strict = http.cookiejar.DefaultCookiePolicy.DomainStrictNonDomain
    if isinstance(current, http.cookiejar.DefaultCookiePolicy):
        policy = _ScopedCookiePolicy(
            blocked_domains=getattr(current, "_blocked_domains", ()) or None,
            allowed_domains=getattr(current, "_allowed_domains", None),
            netscape=current.netscape,
            rfc2965=current.rfc2965,
            rfc2109_as_netscape=current.rfc2109_as_netscape,
            hide_cookie2=current.hide_cookie2,
            strict_domain=current.strict_domain,
            strict_rfc2965_unverifiable=current.strict_rfc2965_unverifiable,
            strict_ns_unverifiable=current.strict_ns_unverifiable,
            strict_ns_domain=current.strict_ns_domain | strict,
            strict_ns_set_initial_dollar=current.strict_ns_set_initial_dollar,
            strict_ns_set_path=current.strict_ns_set_path,
            secure_protocols=current.secure_protocols,
        )
    else:
        policy = _ScopedCookiePolicy(strict_ns_domain=strict)
    try:
        set_policy(policy)
    except Exception:  # noqa: BLE001 - a foreign jar keeps its own policy
        return
