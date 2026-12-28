"""Extract routable video and network-drive links from pasted text.

The parser works on text only. It reports candidates and problems in original
line order; callers route each candidate to the matching engine.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import unquote, urlsplit

Source = Literal["video", "baidu", "quark", "pan123", "mega", "torrent", "telegram", "pikpak"]
IssueCode = Literal[
    "no_url", "invalid_url", "unsupported_scheme", "conflicting_password"
]


@dataclass(frozen=True)
class LinkCandidate:
    line: int
    source: Source
    url: str
    password: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class InputIssue:
    line: int
    code: IssueCode
    message: str


PAN_HOSTS: dict[str, Source] = {
    "pan.baidu.com": "baidu",
    "pan.quark.cn": "quark",
}
# 123 shares use several interchangeable front domains; the engine normalizes
# every one of them to https://www.123pan.com/s/<id>. Membership here is a
# strict, exact host match so lookalikes such as www.123pan.com.example.test
# keep routing to the video parser.
PAN123_HOSTS = frozenset({
    "123pan.com", "www.123pan.com", "123pan.cn", "www.123pan.cn",
    "123684.com", "www.123684.com", "123865.com", "www.123865.com",
    "123912.com", "www.123912.com", "123592.com", "www.123592.com",
})
PAN123_SHARE_HOST = re.compile(r"[0-9]+\.share\.123pan\.cn\Z")
# The upstream detector captures only [A-Za-z0-9_-]+ and silently ignores the
# rest of the path, so a longer path would open a different share. Match the
# whole path instead and allow only the suffix forms the engine is meant to
# accept: an optional .html and one trailing slash.
PAN123_ID = r"[A-Za-z0-9_-]+"
# re.ASCII keeps Python's IGNORECASE from folding non-ASCII letters (for
# example U+017F or U+212A) into the A-Z range.
PAN123_PATH_FLAGS = re.IGNORECASE | re.ASCII
PAN123_SHARE_PATH = re.compile(rf"/s/({PAN123_ID})(?:\.html)?/?\Z", PAN123_PATH_FLAGS)
PAN123_SUB_PATH = re.compile(rf"/123pan/({PAN123_ID})(?:\.html)?/?\Z", PAN123_PATH_FLAGS)
PAN123_PASSWORD_PARAMS = frozenset({"pwd", "password", "passcode"})
# MEGA has three interchangeable public hosts. Only the exact host is a
# MEGA share; unsupported variants of these hosts (subdomains, trailing dot,
# non-default ports) are rejected instead of falling through to the video
# parser, while third-party lookalikes stay on the video path.
MEGA_HOSTS = frozenset({"mega.nz", "mega.co.nz", "mega.io"})
MEGA_HANDLE = re.compile(r"[A-Za-z0-9_-]{8}\Z")
MEGA_KEY = re.compile(r"[A-Za-z0-9_-]{22,43}\Z")
MEGA_PATH = re.compile(
    r"/(file|folder)/([A-Za-z0-9_-]{8})(?:/(folder|file)/([A-Za-z0-9_-]{8}))?\Z"
)
MEGA_FRAGMENT_SUB = re.compile(r"/(folder|file)/([A-Za-z0-9_-]{8})\Z")
# The fragment may carry the decryption key and, after it, a sub-node path.
_MEGA_MARKER = re.compile(
    r"(?:解密密钥|密钥|[Kk]ey)\s*[:：]\s*([A-Za-z0-9_=+/\-]+)"
)
_MEGA_MARKER_LINE = re.compile(
    r"(?:解密密钥|密钥|[Kk]ey)\s*[:：]\s*([A-Za-z0-9_=+/\-]+)[。.]?"
)
PROVIDER_LABELS = {
    "baidu": "百度网盘",
    "quark": "夸克网盘",
    "pan123": "123云盘",
    "mega": "Mega",
}
DEFAULT_PORTS = {"http": 80, "https": 443}

# A scheme token starts a candidate. The lookbehind keeps the match from
# starting in the middle of a word such as "httpshttps://".
_SCHEME = re.compile(r"(?<![A-Za-z0-9+.\-])([A-Za-z][A-Za-z0-9+.\-]*)://")
_BARE_BV = re.compile(r"(?<![A-Za-z0-9])(BV1[0-9A-Za-z]{9})(?![A-Za-z0-9])")
# Keep brackets paired. A glued marker requires punctuation or an explicit 是.
_CODE = r"(?:〖\s*([A-Za-z0-9]+)\s*〗|【\s*([A-Za-z0-9]+)\s*】|([A-Za-z0-9]+))"
_LABEL_CODE = r"(?:提取码|访问码)\s*(?:是\s*)?[:：]?\s*"
_MARKER = re.compile(_LABEL_CODE + _CODE)
_MARKER_LINE = re.compile(_MARKER.pattern + r"[。.]?")
_MARKER_SUFFIX = re.compile(r"(?:提取码|访问码)(?:是|[:：])?\Z")
_MARKER_INLINE = re.compile(r"(?:提取码|访问码)(?:是[:：]?|[:：]|(?=[〖【]))" + _CODE + r"\Z")
_AFTER_MARKER = re.compile(r"(?:[:：]\s*|(?=[〖【]))" + _CODE)
_SPACED_CODE = re.compile(r"\s+([A-Za-z0-9]+)")
# Characters that end a pasted link: whitespace, HTML brackets, quotes and
# Chinese sentence punctuation. Parentheses and ASCII brackets stay inside a
# token so balanced pairs can be removed afterwards.
_STOP_CHARS = frozenset(
    " \t\r\n\v\f\u3000<>\"'“”‘’（）【】《》「」『』，。；：！？、…"
)
_LABEL = re.compile(r"[^\W_](?:[^\W_]|-)*\Z")


@dataclass
class _Token:
    start: int
    end: int
    text: str


@dataclass
class _Link:
    line: int
    order: int
    source: Source
    url: str
    key: tuple[object, ...]
    passwords: list[str] = field(default_factory=list)


def pikpak_url(text: str) -> str:
    match = re.fullmatch(r"(?i:https://(?:www\.)?mypikpak\.com)/s/([a-zA-Z0-9_][a-zA-Z0-9_-]{0,191})/?", text)
    return "https://mypikpak.com/s/" + match[1] if match else ""


def parse_with_bt(text: str, *, duplicate_lines: list[int] | None = None):
    """Reserve standalone BT lines before URL scanning, including tracker URLs."""
    from . import torrent_input
    lines = text.split("\n")
    extra = []
    seen = set()
    for index, raw in enumerate(lines):
        token = raw.strip()
        if not (token.lower().startswith(("magnet:", "thunder://")) or re.fullmatch("[0-9a-fA-F]{40}", token)):
            continue
        lines[index] = ""
        try:
            _, url, key = torrent_input.candidate(token)
        except ValueError as error:
            extra.append(InputIssue(index+1, "invalid_url", str(error)))
            continue
        if key not in seen:
            extra.append(LinkCandidate(index+1, "torrent", url))
            seen.add(key)
        elif duplicate_lines is not None:
            duplicate_lines.append(index+1)
    results=[]
    for item in parse_links("\n".join(lines), duplicate_lines=duplicate_lines):
        if isinstance(item,LinkCandidate) and item.source=="video":
            parsed=urlsplit(item.url)
            if parsed.scheme=="https" and parsed.netloc.lower() in ("t.me","telegram.me") and parsed.path.strip("/"):
                item=LinkCandidate(item.line,"telegram",item.url)
            elif parsed.scheme=="https" and parsed.netloc.lower() in ("mypikpak.com","www.mypikpak.com") and parsed.path.startswith("/s/"):
                locator = pikpak_url(item.url)
                if not locator:
                    item=InputIssue(item.line,"invalid_url","PikPak 仅接受不含提取码和参数的标准分享链接。")
                else:
                    item=LinkCandidate(item.line,"pikpak",locator)
        results.append(item)
    return tuple(sorted((*results,*extra),key=lambda r:r.line))


_MARKDOWN_URL = re.compile(r"\[([^\[\]\r\n]{1,512})\]\((https?://[^\s()<>]+)\)", re.I)


def _unwrap_link(match):
    label, url = match.groups()
    if _SCHEME.search(label) and label != url:
        # Never silently replace a displayed address by a different destination.
        return f" {label} "
    return f" {url} "


def parse_links(text: str, *, duplicate_lines: list[int] | None = None) -> tuple[LinkCandidate | InputIssue, ...]:
    """Return link candidates and input issues in original position order."""
    text = re.sub(r"(?<!\S)(https?)\\://", r"\1://", text, flags=re.I)
    lines = [_MARKDOWN_URL.sub(_unwrap_link, line) for line in text.split("\n")]
    tokens_by_line: dict[int, list[_Token]] = {}
    links_by_line: dict[int, list[tuple[_Token, _Link]]] = {}
    candidates: list[_Link] = []
    results: list[tuple[int, int, LinkCandidate | InputIssue]] = []

    for number, raw in enumerate(lines, start=1):
        line = raw[:-1] if raw.endswith("\r") else raw
        tokens = _scan(line)
        tokens_by_line[number] = tokens
        pairs: list[tuple[_Token, _Link]] = []
        row: list[_Link | None] = []
        for token in tokens:
            link, issue = _classify(token, number, line)
            if issue is not None:
                results.append((number, token.start, issue))
                row.append(None)
            elif link is not None:
                pairs.append((token, link))
                row.append(link)
                candidates.append(link)
        links_by_line[number] = pairs
        _attach_inline_passwords(line, tokens, row)

    consumed = _attach_password_lines(lines, tokens_by_line, links_by_line)
    _collect_no_url(lines, tokens_by_line, consumed, results)
    _append_candidates(candidates, results, duplicate_lines)

    results.sort(key=lambda item: (item[0], item[1]))
    return tuple(item[2] for item in results)


def _scan(line: str) -> list[_Token]:
    tokens: list[_Token] = []
    cursor = 0
    while True:
        match = _SCHEME.search(line, cursor)
        if match is None:
            break
        end = match.end()
        while end < len(line):
            char = line[end]
            if char in _STOP_CHARS or char.isspace():
                break
            end += 1
        # Mobile apps often glue their copy prompt to a short address.
        # Only split a recognized bare share path, never a query or fragment.
        raw = line[match.start():end]
        boundary = re.search(r"复制(?:此|该|链接)|打开(?:抖音|快手|小红书|哔哩哔哩)|[,;](?=https?://)|[.,;!]+$", raw, re.I)
        if boundary:
            prefix = raw[:boundary.start()]
            if "?" not in prefix and "#" not in prefix:
                from . import channels, domestic_share
                secure = re.sub("^http://", "https://", prefix, flags=re.I)
                if domestic_share.platform(secure) or channels.code(prefix):
                    end = match.start() + boundary.start()
        tokens.append(_Token(match.start(), end, line[match.start():end]))
        cursor = end
    existing_text = " ".join(tok.text for tok in tokens)
    seen_bv: set[str] = set()
    for bv_match in _BARE_BV.finditer(line):
        bv = bv_match.group(1)
        if bv in existing_text or bv in seen_bv:
            continue
        if any(tok.start <= bv_match.start() < tok.end for tok in tokens):
            continue
        seen_bv.add(bv)
        tokens.append(_Token(bv_match.start(), bv_match.end(), f"https://www.bilibili.com/video/{bv}"))
    tokens.sort(key=lambda tok: tok.start)
    return tokens


def _classify(
    token: _Token, line: int, raw_line: str
) -> tuple[_Link | None, InputIssue | None]:
    text = _trim(token.text)
    glued = _glued_password(raw_line, token, text)
    if glued is not None:
        text, glued_password = glued
    scheme = text.split("://", 1)[0].lower()
    if scheme not in DEFAULT_PORTS:
        if scheme == "ed2k":
            message = f"第 {line} 行的电驴（ed2k）链接暂不支持下载，建议使用支持离线下载的工具。"
        elif scheme == "ftp":
            message = f"第 {line} 行的 FTP 链接暂不支持下载，请使用浏览器或下载工具打开。"
        else:
            message = f"第 {line} 行的链接协议不受支持，已跳过。"
        return None, InputIssue(line, "unsupported_scheme", message)
    try:
        parts = urlsplit(text)
        host = parts.hostname
        port = parts.port
    except ValueError:
        return None, _invalid(line)
    if not host or "@" in parts.netloc or not _valid_host(host):
        return None, _invalid(line)

    mega_state = _mega_host_state(host)
    if mega_state == "invalid":
        return None, InputIssue(
            line,
            "invalid_url",
            f"第 {line} 行的 Mega 分享链接无效，已跳过。",
        )
    if mega_state == "mega":
        if (port is not None and port != DEFAULT_PORTS.get(parts.scheme)) or (
            _mega_explicit_empty_port(parts.netloc)
        ):
            return None, InputIssue(
                line,
                "invalid_url",
                f"第 {line} 行的 Mega 分享链接无效，已跳过。",
            )
        return _mega_link(line, token.start, parts)

    source = _pan_source(host, parts.scheme, port)
    if source == "video":
        # Upgrade supported mobile shares before grouping, so the clipboard
        # count and the parser both use the URL that will actually be opened.
        if parts.scheme == "http":
            from .domestic_share import platform
            from . import bilibili as _bili
            secure = parts._replace(scheme="https", netloc=host if port == 80 else parts.netloc)
            upgraded = secure.geturl()
            # Upgrade official short links and plain-HTTP Bilibili video pages
            # so the parse key, history and the worker all use the same https
            # canonical address instead of diverging between the two entries.
            if platform(upgraded) or _bili.video_ref(upgraded) is not None:
                parts = secure
                port = parts.port
                text = upgraded
        key = (source, parts.scheme, host, _bare_port(parts.scheme, port),
               parts.path, parts.query, parts.fragment)
        from .domestic_share import identity
        try:
            page = identity(text).get("canonicalUrl")
        except ValueError:
            page = None  # Keep the classic page’s explicit part-error flow.
        if page:
            key = (source, page)
        return _Link(line, token.start, source, text, key), None

    if source == "pan123":
        share_id = _pan123_id(host, parts.path)
        if not share_id:
            # Truncating the path would silently open a different share, so a
            # 123 host with an unsupported share path is rejected outright.
            return None, InputIssue(
                line,
                "invalid_url",
                f"第 {line} 行的 123 云盘分享链接无效，已跳过。",
            )
        query, passwords = _without_password(parts.query, PAN123_PASSWORD_PARAMS)
        url = f"https://www.123pan.com/s/{share_id}"
        key = ("pan123", "https", "www.123pan.com", None, f"/s/{share_id}", "", "")
    else:
        query, passwords = _without_pwd(parts.query)
        url = _rebuild(parts, query)
        key = (source, parts.scheme, host, _bare_port(parts.scheme, port),
               parts.path, query, parts.fragment)
    link = _Link(line, token.start, source, url, key)
    link.passwords.extend(passwords)
    if glued is not None:
        link.passwords.append(glued_password)
    return link, None


def _mega_explicit_empty_port(netloc: str) -> bool:
    """True for a malformed explicit empty port such as ``mega.nz:``.

    ``urlsplit`` reports such an address as port ``None``, indistinguishable
    from a default port, so the raw authority is checked instead.
    """
    return netloc.rsplit("@", 1)[-1].endswith(":")


def _mega_host_state(host: str) -> str | None:
    """Classify a hostname as a MEGA share, an unsupported MEGA variant or other.

    ``"mega"`` means an exact supported host; ``"invalid"`` means a known MEGA
    host in a shape the client does not support (subdomain, trailing dot);
    ``None`` means the host is unrelated and keeps the normal route. A
    trailing dot is stripped before the subdomain check, so ``www.mega.nz.``
    is still recognized as an unsupported MEGA variant rather than a
    third-party host.
    """
    folded = host.casefold()
    if folded in MEGA_HOSTS:
        return "mega"
    trimmed = folded[:-1] if folded.endswith(".") else folded
    if trimmed in MEGA_HOSTS:
        return "invalid"
    for base in MEGA_HOSTS:
        if trimmed.endswith("." + base):
            return "invalid"
    return None


def _mega_key(value: str | None) -> str | None:
    """Return a normalized decryption key, or ``None`` when the shape is wrong.

    A leading ``#`` is never part of a key: hand-typed input is normalized by
    :func:`mega_typed_key` first, while a fragment that still starts with ``#``
    after the URL split is malformed and must be rejected instead of accepted
    as a second delimiter.
    """
    if not isinstance(value, str):
        return None
    value = value.strip()
    if value.startswith("#"):
        return None
    if value.endswith("=="):
        value = value[:-2]
    elif value.endswith("="):
        value = value[:-1]
    return value if MEGA_KEY.fullmatch(value) else None


def mega_typed_key(value: str | None) -> str:
    """Normalize a hand-typed key: trim space and one leading ``#``.

    An empty string means the user supplied no key; the shape is checked by
    the engine, which reports a wrong key without touching the network.
    """
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if value.startswith("#"):
        value = value[1:]
    return value


def mega_locator(
    host: str, kind: str, handle: str,
    sub_kind: str | None = None, sub: str | None = None,
) -> str | None:
    """Return the canonical MEGA locator, or ``None`` for an invalid shape.

    The scheme is always https, the host always mega.nz, and the address never
    carries a port, query or fragment. Handle and sub keep their case.
    """
    if not isinstance(host, str) or host.casefold() not in MEGA_HOSTS:
        return None
    if kind not in ("file", "folder") or not MEGA_HANDLE.fullmatch(handle or ""):
        return None
    if sub_kind is None and sub is None:
        return f"https://mega.nz/{kind}/{handle}"
    if (
        kind != "folder"
        or sub_kind not in ("folder", "file")
        or not MEGA_HANDLE.fullmatch(sub or "")
    ):
        return None
    return f"https://mega.nz/folder/{handle}/{sub_kind}/{sub}"


def mega_parts(locator: str | None) -> tuple[str, str, str | None, str | None] | None:
    """Split a canonical locator into ``(kind, handle, sub_kind, sub)``."""
    if not isinstance(locator, str):
        return None
    try:
        parts = urlsplit(locator)
    except ValueError:
        return None
    if (
        parts.scheme != "https"
        or parts.netloc != "mega.nz"
        or parts.query
        or parts.fragment
    ):
        return None
    match = MEGA_PATH.fullmatch(parts.path)
    if match is None:
        return None
    return match.group(1), match.group(2), match.group(3), match.group(4)


def mega_reopen_url(url: str | None) -> str | None:
    """Return ``url`` only if it is exactly a canonical MEGA locator.

    Anything else (http, another host, a port, userinfo, a query, a fragment,
    a trailing slash or extra path) returns ``None`` so a history record never
    keeps an unrelated or secret-bearing address.
    """
    parts = mega_parts(url)
    if parts is None:
        return None
    kind, handle, sub_kind, sub = parts
    locator = mega_locator("mega.nz", kind, handle, sub_kind, sub)
    return locator if locator == url else None


def _mega_normalize(parts) -> tuple[str | None, str | None, bool] | None:
    """Return ``(locator, key, legacy_subnode)`` for split MEGA URL parts.

    This is the single normalization used by the pasted-link parser and by the
    history bridge, so both agree on every shape: a modern path plus an
    optional fragment key and sub-node, and an old-style ``#!``/``#F!``
    fragment. ``legacy_subnode`` marks an old-style link that also names a
    sub-node, which parsing refuses with a dedicated message. ``None`` means
    the address is not a supported MEGA share, so no locator may be kept.
    """
    fragment = parts.fragment
    path = parts.path
    if path.endswith("/") and path != "/":
        # One trailing slash is allowed and dropped, as for the other shares.
        path = path[:-1]
    if fragment.startswith("!") or fragment.startswith("F!"):
        # Legacy links carry the handle in the fragment and drop the path.
        if path not in ("", "/"):
            return None
        if "/folder/" in fragment or "/file/" in fragment:
            return None, None, True
        kind = "folder" if fragment.startswith("F!") else "file"
        body = fragment[2:] if fragment.startswith("F!") else fragment[1:]
        segments = body.split("!")
        if len(segments) > 2:
            return None, None, True
        if len(segments) != 2:
            return None
        handle, key_value = segments
        key = _mega_key(key_value)
        if key is None or not MEGA_HANDLE.fullmatch(handle):
            return None
        locator = mega_locator("mega.nz", kind, handle)
        return None if locator is None else (locator, key, False)

    match = MEGA_PATH.fullmatch(path)
    if match is None:
        return None
    kind, handle, sub_kind, sub = match.groups()

    key: str | None = None
    if fragment:
        key_part, separator, rest = fragment.partition("/")
        key = _mega_key(key_part)
        if key is None:
            return None
        if separator:
            sub_match = MEGA_FRAGMENT_SUB.fullmatch("/" + rest)
            if sub_match is None:
                return None
            frag_kind, frag_sub = sub_match.groups()
            if kind != "folder":
                return None
            if sub is not None and (frag_kind, frag_sub) != (sub_kind, sub):
                # Two different sub-nodes for one candidate: never guess.
                return None
            sub_kind, sub = frag_kind, frag_sub

    locator = mega_locator("mega.nz", kind, handle, sub_kind, sub)
    return None if locator is None else (locator, key, False)


def mega_share_matches(locator: str | None, link) -> bool:
    """True only when ``link`` is detect's exact echo of ``locator``.

    Both the unified entry and the cloud page use this one guard: the source,
    the full locator, the root handle, the kind and sub-node, and an empty
    password/key are checked, so a share the client did not itself normalize
    is never opened.
    """
    if not isinstance(locator, str) or not isinstance(link, dict):
        return False
    parts = mega_parts(locator)
    if parts is None:
        return False
    extra = link.get("extra")
    if not isinstance(extra, dict):
        return False
    kind, handle, _sub_kind, sub = parts
    return (
        link.get("provider") == "mega"
        and (link.get("url") or "") == locator
        and (link.get("id") or "") == handle
        and extra.get("kind") == kind
        and (extra.get("sub") or "") == (sub or "")
        and (link.get("pwd") or "") == ""
        and (extra.get("key") or "") == ""
    )


def mega_single_share(result, locator: str | None):
    """Return detect's only share when it is the exact echo of ``locator``.

    ``None`` covers a missing/mistyped ``shares`` value, any count other than
    one (a second share of any provider fails the item instead of being
    filtered away) and a share that is not a plain object.
    """
    shares = result.get("shares") if isinstance(result, dict) else None
    if not isinstance(shares, (list, tuple)) or len(shares) != 1:
        return None
    return shares[0] if mega_share_matches(locator, shares[0]) else None


def mega_locator_from_url(url: str | None) -> str | None:
    """Rebuild a canonical locator from a MEGA address, dropping query/fragment.

    The history bridge uses this to turn a pasted or engine-echoed address
    into a reopen address: the scheme becomes https, the host mega.nz, and a
    decryption key (fragment) or access-code query is discarded. The link
    parser's own normalization (including old-style and sub-node merging) is
    reused, so a modern sub-node keeps its identity and two conflicting
    sub-nodes yield ``None`` instead of a guessed address.
    """
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url.strip())
        host = parts.hostname
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in DEFAULT_PORTS or not host:
        return None
    if "@" in parts.netloc or _mega_host_state(host) != "mega":
        return None
    if port is not None and port != DEFAULT_PORTS.get(parts.scheme):
        return None
    if _mega_explicit_empty_port(parts.netloc):
        return None
    normalized = _mega_normalize(parts)
    return None if normalized is None else normalized[0]


def _mega_link(
    line: int, order: int, parts
) -> tuple[_Link | None, InputIssue | None]:
    """Build a normalized MEGA candidate from already-split URL parts."""
    normalized = _mega_normalize(parts)
    if normalized is None:
        return None, _mega_invalid(line)
    locator, key, legacy_subnode = normalized
    if legacy_subnode:
        return None, InputIssue(
            line,
            "invalid_url",
            f"第 {line} 行的 Mega 旧式链接包含子目录，请打开根目录后选择子目录。",
        )
    link = _Link(line, order, "mega", locator, ("mega", locator))
    if key is not None:
        link.passwords.append(key)
    return link, None


def _mega_invalid(line: int) -> InputIssue:
    return InputIssue(line, "invalid_url", f"第 {line} 行的 Mega 分享链接无效，已跳过。")


def _mega_tokens(text: str):
    """Yield ``(state, host, path)`` for every MEGA-looking token in ``text``."""
    for raw in text.split("\n"):
        line = raw[:-1] if raw.endswith("\r") else raw
        for token in _scan(line):
            value = _trim(token.text)
            try:
                parts = urlsplit(value)
                host = parts.hostname
            except ValueError:
                continue
            if not host:
                continue
            state = _mega_host_state(host)
            if state is None:
                continue
            if parts.scheme not in DEFAULT_PORTS:
                yield "invalid", host, parts.path
                continue
            try:
                port = parts.port
            except ValueError:
                yield "invalid", host, parts.path
                continue
            if "@" in parts.netloc or not _valid_host(host):
                state = "invalid"
            elif port is not None and port != DEFAULT_PORTS.get(parts.scheme):
                state = "invalid"
            elif _mega_explicit_empty_port(parts.netloc):
                state = "invalid"
            yield state, host, parts.path


def mega_input_rejected(text: str) -> bool:
    """True when a MEGA host token carries an unsupported port or host shape."""
    return any(state == "invalid" for state, _host, _path in _mega_tokens(text))


def mega_canonical(text: str) -> str | None:
    """Return the canonical address of the first valid MEGA share, if any."""
    for item in parse_links(text):
        if isinstance(item, LinkCandidate) and item.source == "mega":
            return item.url
    return None


def mega_share_input(text: str) -> tuple[LinkCandidate | None, str]:
    """Validate a MEGA-containing input for the single-share cloud page.

    Returns ``(candidate, "")`` for exactly one fully validated MEGA share,
    ``(None, "")`` when the text holds no MEGA host, and ``(None, message)``
    for an unsupported host shape, a malformed path, several shares or
    conflicting keys. Messages never repeat the address or a key.
    """
    tokens = list(_mega_tokens(text))
    if not tokens:
        return None, ""
    if any(state == "invalid" for state, _host, _path in tokens):
        return None, "Mega 分享链接无效，请检查链接后重试。"
    items = parse_links(text)
    if any(
        isinstance(item, InputIssue) and item.code == "conflicting_password"
        for item in items
    ):
        return None, "解密密钥不一致，请确认后重新提交。"
    pans = [
        item for item in items
        if isinstance(item, LinkCandidate) and item.source != "video"
    ]
    if not pans and any(
        isinstance(item, InputIssue) and item.code == "invalid_url" for item in items
    ):
        return None, "Mega 分享链接无效，请检查链接后重试。"
    if len(pans) != 1 or pans[0].source != "mega":
        return None, "一次请粘贴一条 Mega 分享链接，并确认解密密钥一致后重试。"
    return pans[0], ""


def _pan_source(host: str, scheme: str, port: int | None) -> Source:
    """Return the cloud source for an exact host, or ``video`` otherwise."""
    known = PAN_HOSTS.get(host)
    if known is not None:
        return known
    # A non-default port never reaches the 123 API; keep it on the video path
    # so the entry does not promise a share it cannot open.
    if port is not None and port != DEFAULT_PORTS.get(scheme):
        return "video"
    if host in PAN123_HOSTS or PAN123_SHARE_HOST.fullmatch(host):
        return "pan123"
    return "video"


def _pan123_id(host: str, path: str) -> str:
    """Return the share id of a normalized 123 address, or an empty string."""
    source = PAN123_SUB_PATH if PAN123_SHARE_HOST.fullmatch(host) else PAN123_SHARE_PATH
    match = source.fullmatch(path)
    return match.group(1) if match else ""


def _pan123_tokens(text: str):
    """Yield ``(host, path)`` for every 123 host token found in ``text``."""
    for raw in text.split("\n"):
        line = raw[:-1] if raw.endswith("\r") else raw
        for token in _scan(line):
            value = _trim(token.text)
            glued = _glued_password(line, token, value)
            if glued is not None:
                value = glued[0]
            try:
                parts = urlsplit(value)
                host, port = parts.hostname, parts.port
            except ValueError:
                continue
            if (parts.scheme not in DEFAULT_PORTS or not host
                    or "@" in parts.netloc or not _valid_host(host)):
                continue
            if _pan_source(host, parts.scheme, port) == "pan123":
                yield host, parts.path


def pan123_input_rejected(text: str) -> bool:
    """True when a 123 host token carries an unsupported share path.

    The pinned engine matches only the leading ``[A-Za-z0-9_-]+`` id and drops
    the rest of the path, so callers that hand raw text to ``detect`` must
    refuse such an address instead of opening a truncated share. The check
    never returns the address or a code.
    """
    return any(not _pan123_id(host, path) for host, path in _pan123_tokens(text))


def pan123_share_input(text: str) -> tuple[LinkCandidate | None, str]:
    """Validate a 123-containing input for a single-share page.

    Returns ``(candidate, "")`` when the text holds exactly one fully validated
    123 share and no conflicting code, ``(None, "")`` when it holds no 123 host
    at all, and ``(None, message)`` for a malformed path, multiple shares or a
    conflicting code. Messages never repeat the address or the code.
    """
    if next(_pan123_tokens(text), None) is None:
        return None, ""
    if pan123_input_rejected(text):
        return None, "123 云盘分享链接无效，请检查分享标识后重试。"
    items = parse_links(text)
    if any(
        isinstance(item, InputIssue) and item.code == "conflicting_password"
        for item in items
    ):
        return None, "提取码不一致，请确认后重新提交。"
    pans = [
        item for item in items
        if isinstance(item, LinkCandidate) and item.source != "video"
    ]
    if len(pans) != 1 or pans[0].source != "pan123":
        return None, "一次请粘贴一条分享链接，并确认提取码一致后重试。"
    return pans[0], ""


def pan123_canonical(text: str) -> str | None:
    """Return the canonical address of the first valid 123 share, if any."""
    for item in parse_links(text):
        if isinstance(item, LinkCandidate) and item.source == "pan123":
            return item.url
    return None


def _glued_password(
    raw_line: str, token: _Token, text: str
) -> tuple[str, str] | None:
    """Cut an explicit marker that the tokenizer absorbed into a pan URL."""
    inline = _MARKER_INLINE.search(text)
    if inline is not None:
        url, password = text[:inline.start()], inline.group(inline.lastindex)
    else:
        suffix = _MARKER_SUFFIX.search(text)
        if suffix is None:
            return None
        tail = raw_line[token.end:]
        if text.endswith((":", "：", "是")):
            code = _AFTER_MARKER.match(tail) or _SPACED_CODE.match(tail)
        else:
            code = _AFTER_MARKER.match(tail)
        if code is None:
            return None
        url, password = text[:suffix.start()], code.group(code.lastindex)
    try:
        parts = urlsplit(url)
        host = parts.hostname
        parts.port
    except ValueError:
        return None
    if parts.scheme not in DEFAULT_PORTS or not host or not _valid_host(host):
        return None
    if _pan_source(host, parts.scheme, parts.port) == "video":
        return None
    return url, password


def _invalid(line: int) -> InputIssue:
    return InputIssue(line, "invalid_url", f"第 {line} 行的链接无效，已跳过。")


def _valid_host(host: str) -> bool:
    if not host or len(host) > 253:
        return False
    if any(char.isspace() for char in host):
        return False
    if any(char in '<>"\\/[]{}|^`%' for char in host):
        return False
    candidate = host[:-1] if host.endswith(".") else host
    if not candidate or candidate.startswith(".") or ".." in candidate:
        return False
    try:
        ipaddress.ip_address(candidate)
    except ValueError:
        return all(len(label) <= 63 and _LABEL.fullmatch(label)
                   for label in candidate.split("."))
    return True


def _bare_port(scheme: str, port: int | None) -> int | None:
    if port is not None and port == DEFAULT_PORTS.get(scheme):
        return None
    return port


def _trim(token: str) -> str:
    while token and token[-1] in ")]}":
        opener = {")": "(", "]": "[", "}": "{"}[token[-1]]
        if token.count(token[-1]) > token.count(opener):
            token = token[:-1]
        else:
            break
    return token


def _without_pwd(query: str) -> tuple[str, list[str]]:
    return _without_password(query, frozenset({"pwd"}))


def _without_password(query: str, names: frozenset[str]) -> tuple[str, list[str]]:
    """Split a query into kept segments and access-code values.

    Parameter names are compared after percent-decoding, so ``%70wd`` is the
    same access-code parameter as ``pwd``; every other parameter keeps its
    original encoding and order.
    """
    if not query:
        return "", []
    kept: list[str] = []
    passwords: list[str] = []
    for segment in query.split("&"):
        key, separator, value = segment.partition("=")
        if unquote(key) in names:
            if separator and value:
                passwords.append(unquote(value))
            continue
        kept.append(segment)
    return "&".join(kept), passwords


def _rebuild(parts, query: str) -> str:
    url = f"{parts.scheme}://{parts.netloc}{parts.path}"
    if query:
        url += f"?{query}"
    if parts.fragment:
        url += f"#{parts.fragment}"
    return url


def _attach_inline_passwords(
    line: str, tokens: list[_Token], links: list[_Link | None]
) -> None:
    single_pan = len(tokens) == 1 and links and links[0] is not None
    for index, link in enumerate(links):
        if link is None or link.source == "video":
            continue
        end = tokens[index + 1].start if index + 1 < len(tokens) else len(line)
        if link.source == "mega":
            # A marker on a line with several links belongs to none of them.
            # Access codes are never MEGA decryption keys, so only the explicit
            # key marker is read here.
            if not single_pan:
                continue
            for match in _MEGA_MARKER.finditer(line[tokens[index].end:end]):
                if key := _mega_key(match.group(1)):
                    link.passwords.append(key)
            continue
        for match in _MARKER.finditer(line[tokens[index].end:end]):
            link.passwords.append(match.group(match.lastindex))


def _attach_password_lines(
    lines: list[str],
    tokens_by_line: dict[int, list[_Token]],
    links_by_line: dict[int, list[tuple[_Token, _Link]]],
) -> set[int]:
    consumed: set[int] = set()
    for number, raw in enumerate(lines, start=1):
        line = raw[:-1] if raw.endswith("\r") else raw
        stripped = line.strip()
        if not stripped:
            continue
        previous = number - 1
        if _MEGA_MARKER_LINE.fullmatch(stripped) is not None:
            # A key on its own line belongs only to a line that held exactly
            # one candidate and no other URL.
            if len(tokens_by_line.get(previous, [])) == 1:
                pairs = links_by_line.get(previous, [])
                if len(pairs) == 1 and pairs[0][1].source == "mega":
                    match = _MEGA_MARKER_LINE.fullmatch(stripped)
                    if key := _mega_key(match.group(1)):
                        pairs[0][1].passwords.append(key)
                        consumed.add(number)
            continue
        match = _MARKER_LINE.fullmatch(stripped)
        if match is None:
            continue
        if len(tokens_by_line.get(previous, [])) != 1:
            continue
        pairs = links_by_line.get(previous, [])
        if len(pairs) != 1:
            continue
        link = pairs[0][1]
        if link.source == "mega":
            # 4-8 character access codes are not MEGA keys and must not turn
            # into a conflicting password.
            consumed.add(number)
            continue
        if link.source == "video":
            continue
        link.passwords.append(match.group(match.lastindex))
        consumed.add(number)
    return consumed


def _collect_no_url(
    lines: list[str],
    tokens_by_line: dict[int, list[_Token]],
    consumed: set[int],
    results: list[tuple[int, int, LinkCandidate | InputIssue]],
) -> None:
    for number, raw in enumerate(lines, start=1):
        if number in consumed:
            continue
        line = raw[:-1] if raw.endswith("\r") else raw
        if not line.strip() or tokens_by_line[number]:
            continue
        results.append((
            number, -1,
            InputIssue(number, "no_url", f"第 {number} 行没有可识别的链接，已跳过。"),
        ))


def _append_candidates(
    candidates: list[_Link],
    results: list[tuple[int, int, LinkCandidate | InputIssue]],
    duplicate_lines: list[int] | None = None,
) -> None:
    groups: dict[tuple[object, ...], list[_Link]] = {}
    for link in candidates:
        groups.setdefault(link.key, []).append(link)

    for group in groups.values():
        first = group[0]
        passwords: list[str] = []
        seen: set[str] = set()
        for link in group:
            for password in link.passwords:
                if password and password not in seen:
                    seen.add(password)
                    passwords.append(password)
        if len(passwords) > 1:
            if first.source == "mega":
                message = (
                    f"第 {first.line} 行的 Mega 分享出现多个不同的解密密钥，"
                    "请确认后重新提交。"
                )
            else:
                label = PROVIDER_LABELS[first.source]
                message = (
                    f"第 {first.line} 行的{label}链接出现多个不同的提取码，"
                    "请确认后重新提交。"
                )
            results.append((
                first.line,
                first.order,
                InputIssue(first.line, "conflicting_password", message),
            ))
        else:
            if duplicate_lines is not None:
                duplicate_lines.extend(link.line for link in group[1:])
            results.append((
                first.line,
                first.order,
                LinkCandidate(
                    first.line,
                    first.source,
                    first.url,
                    passwords[0] if passwords else None,
                ),
            ))
