"""Active read-only login health probe for supported video sites.

Checking only whether a cookie file exists gives false positives when a
session has been invalidated server-side or the critical auth cookie is
missing.  This module checks the real session state with read-only endpoints
and caches results for 10 minutes keyed by a SHA-256 digest of the active
login cookies (never raw cookie values).

The HTTP fetcher and cookie lookup are injectable so every site parser and
cache rule can be verified offline.  No cookie, bearer token, URL query, or
account handle is written to logs or exception messages.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import urllib.parse
from dataclasses import dataclass, replace
from typing import Any, Callable, Iterable, Mapping

NONE, OK, BAD, SAVED = "none", "ok", "bad", "saved"
TTL = 600.0
TIMEOUT = 12.0

# main domain -> (display name, cookie domains, auth cookie names on main domain)
SITES: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {
    "youtube.com": ("YouTube", ("youtube.com", "google.com"), ("LOGIN_INFO", "SAPISID", "__Secure-3PAPISID")),
    "tiktok.com": ("TikTok", ("tiktok.com",), ("sessionid",)),
    "x.com": ("X", ("x.com", "twitter.com"), ("auth_token",)),
    "instagram.com": ("Instagram", ("instagram.com",), ("sessionid",)),
    "vimeo.com": ("Vimeo", ("vimeo.com",), ("vimeo",)),
    "facebook.com": ("Facebook", ("facebook.com",), ("c_user",)),
    "twitch.tv": ("Twitch", ("twitch.tv",), ("auth-token",)),
    "nicovideo.jp": ("niconico", ("nicovideo.jp",), ("user_session",)),
    "weibo.com": ("微博", ("weibo.com", "weibo.cn", "sina.com.cn"), ("SUB",)),
    "xiaohongshu.com": ("小红书", ("xiaohongshu.com",), ("web_session",)),
    "douyin.com": ("抖音", ("douyin.com",), ("sessionid",)),
    "reddit.com": ("Reddit", ("reddit.com",), ("reddit_session",)),
    "tencent.com": ("腾讯元宝", ("tencent.com",), ("hy_token",)),
    "bilibili.com": ("B站", ("bilibili.com",), ("SESSDATA",)),
}

_NAMES = {
    "kuaishou.com": "快手",
    "pinterest.com": "Pinterest",
    "threads.net": "Threads",
    "threads.com": "Threads",
    "zhihu.com": "知乎",
    "baidu.com": "百度",
    "ixigua.com": "西瓜视频",
    "acfun.cn": "AcFun",
    "dailymotion.com": "Dailymotion",
    "pixiv.net": "pixiv",
    "soundcloud.com": "SoundCloud",
    "google.com": "谷歌",
    "bsky.app": "Bluesky",
    "tumblr.com": "Tumblr",
    "qq.com": "QQ",
}

_SHORT = {
    "youtu.be": "youtube.com",
    "b23.tv": "bilibili.com",
    "bili2233.cn": "bilibili.com",
    "bilibili.tv": "bilibili.com",
    "fb.watch": "facebook.com",
    "redd.it": "reddit.com",
    "t.co": "x.com",
    "t.cn": "weibo.com",
    "xhslink.com": "xiaohongshu.com",
    "xhslink.cn": "xiaohongshu.com",
    "rednote.com": "xiaohongshu.com",
}

ALIASES: dict[str, str] = {
    **_SHORT,
    **{
        domain: key
        for key, (_name, domains, _cookies) in SITES.items()
        for domain in domains
        if domain not in (key, "google.com")
    },
}

_CHANNELS_RE = re.compile(r"https?://(?:weixin\.qq\.com/sph/|channels\.weixin\.qq\.com/)", re.I)
_SUFFIX2 = {
    "co.uk", "org.uk", "ac.uk", "com.cn", "net.cn", "org.cn", "gov.cn", "edu.cn",
    "com.hk", "com.tw", "co.jp", "ne.jp", "or.jp", "co.kr", "com.au", "com.br",
    "com.sg", "co.in", "com.mx", "com.tr", "com.ru",
}


@dataclass(frozen=True)
class Login:
    """Result of checking a site's login health."""

    key: str
    name: str
    state: str = NONE
    who: str = ""
    offline: bool = False
    when: float = 0.0
    detail: str = ""

    @property
    def text(self) -> str:
        if self.state == OK:
            return "登录有效" + (f"（{self.who}）" if self.who else "")
        if self.state == BAD:
            return "登录已失效，请重新登录"
        if self.state == SAVED:
            if self.detail:
                return f"有登录信息，{self.detail}"
            if self.offline:
                return f"有登录信息，刚才没连上 {self.name}，没法确认"
            return "有登录信息，这个网站没法确认有没有效"
        return "未登录"

    def safe_text(self) -> str:
        """Display text with account name stripped, safe for logs and bug reports."""
        return replace(self, who="").text

    def __repr__(self) -> str:
        return (
            f"Login(key={self.key!r}, name={self.name!r}, state={self.state!r}, "
            f"offline={self.offline!r})"
        )


def main_domain(host: str | None) -> str:
    """Reduce ``www.m.example.com`` to ``example.com`` (respecting 2-part TLDs)."""
    parts = (host or "").lower().strip(".").split(".")
    if len(parts) >= 3 and ".".join(parts[-2:]) in _SUFFIX2:
        return ".".join(parts[-3:])
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return (host or "").lower().strip(".")


def match(host: str | None, domain: str) -> bool:
    """Return True if ``host`` equals ``domain`` or is one of its subdomains."""
    clean_host = (host or "").lower().lstrip(".").rstrip(".")
    clean_domain = (domain or "").lower().lstrip(".").rstrip(".")
    if not clean_host or not clean_domain:
        return False
    return clean_host == clean_domain or clean_host.endswith("." + clean_domain)


def host_key(host: str | None) -> str:
    key = main_domain(host)
    return ALIASES.get(key, key)


def key_of(url: str | None) -> str:
    """Map a URL to its normalized site key (including short-link aliases)."""
    raw = url or ""
    if _CHANNELS_RE.match(raw):
        return "tencent.com"
    try:
        host = (urllib.parse.urlsplit(raw).hostname or "").lower()
    except ValueError:
        return ""
    return host_key(host)


def name_of(key: str) -> str:
    if key in SITES:
        return SITES[key][0]
    return _NAMES.get(key, key)


def _cookie_field(cookie: Any, field: str, default: Any = None) -> Any:
    if isinstance(cookie, Mapping):
        return cookie.get(field, default)
    return getattr(cookie, field, default)


def _cookie_expired(cookie: Any, now: float) -> bool:
    checker = getattr(cookie, "is_expired", None)
    if callable(checker):
        try:
            return bool(checker(now))
        except TypeError:
            return bool(checker())
    expires = _cookie_field(cookie, "expires", None)
    if isinstance(expires, (int, float)) and not isinstance(expires, bool) and expires > 0:
        return expires <= now
    return False


def of_site(key: str, cookies: Iterable[Any]) -> list[Any]:
    """Return cookies whose domain belongs to ``key``."""
    domains = SITES[key][1] if key in SITES else (key,)
    out: list[Any] = []
    for cookie in cookies or ():
        domain = str(_cookie_field(cookie, "domain", "") or "")
        if any(match(domain, target) for target in domains):
            out.append(cookie)
    return out


def login_cookies(key: str, cookies: Iterable[Any], *, now: float | None = None) -> list[Any]:
    """Return unexpired primary auth cookies for ``key`` on its main domain."""
    names = SITES[key][2] if key in SITES else ()
    if not names:
        return []
    ts = time.time() if now is None else now
    out: list[Any] = []
    for cookie in cookies or ():
        name = str(_cookie_field(cookie, "name", "") or "")
        value = str(_cookie_field(cookie, "value", "") or "")
        domain = str(_cookie_field(cookie, "domain", "") or "")
        if name in names and value and match(domain, key) and not _cookie_expired(cookie, ts):
            out.append(cookie)
    return out


def sites_in(cookies: Iterable[Any], *, now: float | None = None) -> list[tuple[str, str]]:
    """Return ``[(key, display_name), ...]`` for sites with valid auth cookies."""
    items = list(cookies or ())
    return [(key, info[0]) for key, info in SITES.items() if login_cookies(key, items, now=now)]


def _parse_json(text: str) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _cookie_value(mine: list[Any], name: str) -> str:
    for cookie in mine:
        if str(_cookie_field(cookie, "name", "") or "") == name:
            value = str(_cookie_field(cookie, "value", "") or "")
            if value:
                return value
    return ""


Fetcher = Callable[[str, dict[str, str], bytes | None], tuple[int, str, str]]


def _probe_youtube(fetch: Fetcher, _mine: list[Any], _opt: Mapping[str, Any]) -> Any:
    _code, text, _final = fetch("https://www.youtube.com/", {}, None)
    found = re.search(r'"LOGGED_IN"\s*:\s*(true|false)', text)
    if not found:
        return SAVED
    return OK if found.group(1) == "true" else BAD


def _probe_x(fetch: Fetcher, mine: list[Any], opt: Mapping[str, Any]) -> Any:
    bearer = str(opt.get("x_bearer") or "").strip()
    if not bearer:
        return Login("x.com", "X", SAVED, detail="缺少检查凭据，登录状态未确认")
    code, text, final = fetch(
        "https://api.x.com/1.1/account/multi/list.json",
        {
            "Authorization": f"Bearer {bearer}",
            "x-csrf-token": _cookie_value(mine, "ct0"),
            "x-twitter-auth-type": "OAuth2Session",
            "x-twitter-active-user": "yes",
        },
        None,
    )
    host = urllib.parse.urlsplit(final).hostname or ""
    data = _parse_json(text) if host.lower() == "api.x.com" else {}
    users = data.get("users")
    if code == 200 and isinstance(users, list) and users and isinstance(users[0], dict):
        handle = users[0].get("screen_name")
        if isinstance(handle, str) and re.fullmatch(r"[A-Za-z0-9_]{1,15}", handle):
            return OK, "@" + handle
    errors = data.get("errors")
    if code == 401 and isinstance(errors, list) and any(
        isinstance(e, dict) and e.get("code") in (32, 89) for e in errors
    ):
        return BAD
    detail = "X 暂未允许检查" if code in (401, 403, 429) or code >= 500 else "无法识别 X 的检查结果"
    return Login("x.com", "X", SAVED, detail=detail + "，登录状态未确认，请稍后重新检查")


def _probe_tiktok(fetch: Fetcher, _mine: list[Any], _opt: Mapping[str, Any]) -> Any:
    _code, text, _final = fetch("https://www.tiktok.com/passport/web/account/info/?aid=1459", {}, None)
    data_root = _parse_json(text)
    data = data_root.get("data") if isinstance(data_root.get("data"), dict) else {}
    if data_root.get("message") == "success" and data.get("user_id_str"):
        user = data.get("username")
        return OK, (f"@{user}" if user else "")
    if data.get("name") == "session_expired" or data.get("error_code") == 13:
        return BAD
    return SAVED


def _probe_instagram(fetch: Fetcher, _mine: list[Any], _opt: Mapping[str, Any]) -> Any:
    _code, text, final = fetch("https://www.instagram.com/accounts/edit/", {}, None)
    path = urllib.parse.urlsplit(final).path
    if path.startswith("/accounts/edit"):
        found = re.search(r'"username"\s*:\s*"([\w.]+)"', text)
        return OK, (f"@{found.group(1)}" if found else "")
    if path == "/" or path.startswith("/accounts/login"):
        return BAD
    return SAVED


def _probe_vimeo(fetch: Fetcher, _mine: list[Any], _opt: Mapping[str, Any]) -> Any:
    _code, text, _final = fetch("https://vimeo.com/_next/viewer", {}, None)
    data = _parse_json(text)
    if "user" not in data:
        return SAVED
    user = data["user"]
    if not user:
        return BAD
    if isinstance(user, dict):
        return OK, str(user.get("display_name") or user.get("name") or "")
    return OK, ""


def _probe_facebook(fetch: Fetcher, _mine: list[Any], _opt: Mapping[str, Any]) -> Any:
    _code, text, _final = fetch("https://www.facebook.com/me", {}, None)
    found = re.search(r'"USER_ID"\s*:\s*"(\d+)"', text)
    if not found:
        return SAVED
    return BAD if found.group(1) == "0" else OK


def _probe_twitch(fetch: Fetcher, mine: list[Any], _opt: Mapping[str, Any]) -> Any:
    token = _cookie_value(mine, "auth-token")
    code, text, _final = fetch(
        "https://id.twitch.tv/oauth2/validate",
        {"Authorization": f"OAuth {token}"},
        None,
    )
    if code == 200:
        return OK, str(_parse_json(text).get("login") or "")
    if code == 401:
        return BAD
    return SAVED


def _probe_weibo(fetch: Fetcher, _mine: list[Any], _opt: Mapping[str, Any]) -> Any:
    # Guest sessions may still carry SUB, so false/missing must stay SAVED.
    _code, text, _final = fetch("https://m.weibo.cn/api/config", {}, None)
    data = _parse_json(text).get("data")
    return OK if isinstance(data, dict) and data.get("login") is True else SAVED


def _probe_xiaohongshu(fetch: Fetcher, _mine: list[Any], _opt: Mapping[str, Any]) -> Any:
    _code, text, final = fetch("https://www.xiaohongshu.com/explore", {}, None)
    if "/login" in urllib.parse.urlsplit(final).path:
        return BAD
    found = re.search(r'"loggedIn"\s*:\s*(true|false)', text)
    if not found:
        return SAVED
    return OK if found.group(1) == "true" else BAD


def _probe_yuanbao(fetch: Fetcher, _mine: list[Any], _opt: Mapping[str, Any]) -> Any:
    payload = json.dumps(
        {"type": "video_channel_url", "url": "https://weixin.qq.com/sph/A", "scene": 1}
    ).encode("utf-8")
    code, text, _final = fetch(
        "https://yuanbao.tencent.com/api/weixin/get_parse_result",
        {
            "Content-Type": "application/json",
            "Origin": "https://yuanbao.tencent.com",
            "Referer": "https://yuanbao.tencent.com/",
        },
        payload,
    )
    data = _parse_json(text)
    if code == 401 and data.get("error"):
        return BAD
    if code == 200 and data and not data.get("error"):
        return OK
    return SAVED


def _probe_bilibili(fetch: Fetcher, _mine: list[Any], _opt: Mapping[str, Any]) -> Any:
    _code, text, _final = fetch("https://api.bilibili.com/x/web-interface/nav", {}, None)
    root = _parse_json(text)
    data = root.get("data") if isinstance(root.get("data"), dict) else {}
    if not data:
        return SAVED
    if not data.get("isLogin"):
        return BAD
    name = str(data.get("uname") or "")
    vip_label = ""
    raw_vip = data.get("vip_label")
    if isinstance(raw_vip, dict):
        vip_label = str(raw_vip.get("text") or "")
    if not vip_label:
        vip_label = "大会员" if data.get("vipStatus") == 1 else "非大会员"
    who = f"{name}，{vip_label}" if name else vip_label
    return OK, who


_PROBES: dict[str, Callable[[Fetcher, list[Any], Mapping[str, Any]], Any]] = {
    "youtube.com": _probe_youtube,
    "x.com": _probe_x,
    "tiktok.com": _probe_tiktok,
    "instagram.com": _probe_instagram,
    "vimeo.com": _probe_vimeo,
    "facebook.com": _probe_facebook,
    "twitch.tv": _probe_twitch,
    "weibo.com": _probe_weibo,
    "xiaohongshu.com": _probe_xiaohongshu,
    "tencent.com": _probe_yuanbao,
    "bilibili.com": _probe_bilibili,
}

_cache: dict[str, tuple[str, float, Login]] = {}
_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


def _cookie_digest(cookies: Iterable[Any]) -> str:
    joined = "\n".join(
        sorted(
            f"{_cookie_field(c, 'name', '')}={_cookie_field(c, 'value', '')}"
            for c in cookies
        )
    )
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def clear_cache(key: str | None = None) -> None:
    with _guard:
        if key is None:
            _cache.clear()
        else:
            _cache.pop(key, None)


def check(
    key: str,
    cookies: Iterable[Any],
    *,
    saved: bool = False,
    force: bool = False,
    fetcher: Fetcher | None = None,
    log: Callable[[str, str], None] | None = None,
    now: Callable[[], float] = time.time,
    monotonic: Callable[[], float] = time.monotonic,
    ttl: float = TTL,
    options: Mapping[str, Any] | None = None,
) -> Login:
    """Check login health for ``key`` using cookies and an optional fetcher.

    When ``fetcher`` is omitted no outbound network request is performed and a
    site with valid login cookies returns ``SAVED`` (caller should supply a
    public-guarded/session-aware fetcher explicitly).
    """
    norm_key = host_key(key) if "." in (key or "") else (key or "").lower()
    name = name_of(norm_key)
    with _guard:
        lock = _locks.setdefault(norm_key, threading.Lock())
    with lock:
        ts_now = now()
        mine = of_site(norm_key, cookies)
        if not mine:
            return Login(norm_key, name, BAD if saved else NONE, when=ts_now)
        have = login_cookies(norm_key, mine, now=ts_now)
        if norm_key in SITES and not have:
            return Login(norm_key, name, BAD if saved else NONE, when=ts_now)
        probe = _PROBES.get(norm_key)
        if probe is None:
            return Login(norm_key, name, SAVED, when=ts_now)
        if fetcher is None:
            return Login(norm_key, name, SAVED, when=ts_now)

        digest = _cookie_digest(have)
        ts_mono = monotonic()
        with _guard:
            cached = _cache.get(norm_key)
        if cached and not force and cached[0] == digest and (ts_mono - cached[1]) < ttl:
            return cached[2]

        try:
            raw = probe(fetcher, mine, options or {})
            if isinstance(raw, Login):
                result = replace(raw, when=ts_now)
            elif isinstance(raw, tuple):
                state, who = raw[0], str(raw[1] or "")
                result = Login(norm_key, name, state, who, when=ts_now)
            else:
                result = Login(norm_key, name, str(raw), when=ts_now)
        except Exception as exc:  # noqa: BLE001 - never leak raw exception/URL/cookies
            if log:
                log("warning", f"检查 {name} 的登录未完成（{type(exc).__name__}）")
            timed_out = isinstance(exc, TimeoutError) or (
                isinstance(exc, OSError) and "timed out" in str(exc).lower()
            )
            offline = norm_key != "x.com" or timed_out or isinstance(exc, ConnectionError)
            detail = ""
            if norm_key == "x.com":
                detail = ("检查超时" if timed_out else "检查未完成") + "，登录状态未确认，请稍后重新检查"
            result = Login(norm_key, name, SAVED, offline=offline, when=ts_now, detail=detail)

        if log:
            log("info", f"{name}：{result.safe_text()}")

        with _guard:
            if norm_key == "x.com" and result.state == SAVED:
                _cache.pop(norm_key, None)
            elif not result.offline:
                _cache[norm_key] = (digest, ts_mono, result)
        return result
