"""Queue-side privacy boundary for persisted task URLs.

Only a URL that can be safely reopened is stored in ``video-tasks.json``:
trusted canonical pages keep their identity parameters (B 站分 P, YouTube
``v``/``list``, Xiaohongshu note plus ``#media=`` selection), while private
query keys, fragments, URL user information and signed direct links are
reduced to a secret-free placeholder with an ``authRequired`` marker.

The original URL is never written to a task, history row, recovery record,
log, exception, UI text or shared cache.  It lives only in a process-private
map keyed by the unique task id and is injected into the worker request at
execution time.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from urllib.parse import unquote, urlsplit, urlunsplit

from . import domestic_share, history, social_media, x_gallery, xiaohongshu_gallery

# Identity parameters a plain video page may keep.  Everything else is
# treated as private unless a trusted canonical form is available.
IDENTITY_KEYS = frozenset({
    "p", "v", "list", "index", "id", "fid", "sid", "bvid",
    "season_id", "series_id", "mid", "type",
})
SENSITIVE_KEYS = frozenset(key.casefold() for key in history.SIGNATURE_PARAMS)
# Internal selectors are not private: they name the chosen media/identity.
_SELECTOR = re.compile(r"media=(?:image|live|video|audio)\.(?:0|[1-9][0-9]{0,3})\.[0-9a-f]{16,64}\Z")
REPASTE_ERROR = "该任务需要重新粘贴完整链接以获取授权后重试。"


@dataclass(frozen=True)
class Privacy:
    stored: str
    raw: str | None
    auth_required: bool
    placeholder: bool

    @property
    def private(self):
        return self.raw is not None


def _parsed(url):
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url.strip())
        if parts.hostname is None or parts.port is None and "\x00" in url:
            return None
        return parts
    except (ValueError, UnicodeError):
        return None


def _query_keys(parts):
    return {unquote(part.partition("=")[0]).casefold()
            for part in parts.query.split("&") if part}


def _has_userinfo(parts):
    return parts.username is not None or parts.password is not None or "@" in parts.netloc


def _trusted_selection(parts):
    """Return an internal selector fragment, or None for a private fragment."""
    fragment = parts.fragment
    if _SELECTOR.fullmatch(fragment):
        return fragment
    # Only the X worker understands the optional GIF output suffix. Never
    # whitelist arbitrary fragments with a .gif extension on other hosts.
    if (fragment.startswith("media=video.") and fragment.endswith(".gif")
            and x_gallery.is_selection(fragment[6:-4]) and not parts.query
            and x_gallery.gallery_ref(parts.geturl()) is not None):
        return fragment
    marker = social_media.MARKER.lstrip("#")
    if marker in fragment:
        page, token = fragment.split(marker, 1)
        return fragment if social_media.TOKEN.fullmatch(token) else None
    return None


def _private_parts(parts):
    keys = _query_keys(parts)
    if _has_userinfo(parts) or keys & SENSITIVE_KEYS:
        return True
    if parts.fragment and _trusted_selection(parts) is None:
        return True
    # An unrecognised query key cannot be proved to be a stable identity
    # parameter, so it is treated as private unless a trusted canonical form
    # below strips it.  This is not just a signature-key blacklist.
    if keys - IDENTITY_KEYS:
        return True
    return False


def _trusted_canonical(url, parts):
    """Canonical reopenable page from existing trusted project helpers."""
    try:
        info = domestic_share.identity(url)
    except (ValueError, KeyError, TypeError):
        info = {}
    page = info.get("canonicalUrl") if isinstance(info, dict) else None
    if not isinstance(page, str) or not page:
        return None
    try:
        canonical = urlsplit(page)
    except (ValueError, UnicodeError):
        return None
    if not canonical.hostname or _has_userinfo(canonical) or canonical.fragment:
        return None
    if _query_keys(canonical) & SENSITIVE_KEYS:
        return None
    return page


def _placeholder(parts):
    """Secret-free stand-in: scheme, host (without user info) and path only."""
    host = parts.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    port = parts.port
    if port is not None and port not in (80, 443):
        host = f"{host}:{port}"
    scheme = parts.scheme.lower() or "https"
    path = parts.path or ""
    return urlunsplit((scheme, host, path, "", ""))


def classify(url):
    """Return :class:`Privacy` for one enqueue URL.

    ``raw`` is set only when the URL carries temporary/private material; the
    caller must keep it in the process-private per-task map.  A placeholder
    also sets ``auth_required``: a restart without the memory-only URL must
    not send a degraded request and must ask the user to paste again.
    """
    if not isinstance(url, str) or not url.strip():
        return Privacy(stored=url if isinstance(url, str) else "", raw=None,
                       auth_required=False, placeholder=False)
    text = url.strip()
    parts = _parsed(text)
    if parts is None or parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        return Privacy(stored=text, raw=None, auth_required=False, placeholder=False)
    selection = _trusted_selection(parts)
    private = _private_parts(parts)
    if not private:
        return Privacy(stored=text, raw=None, auth_required=False, placeholder=False)
    canonical = _trusted_canonical(text, parts)
    if canonical:
        if selection:
            canonical = canonical.split("#", 1)[0] + "#" + selection
        # Xiaohongshu share context is memory-only; a canonical note selected
        # with #media= still needs the pasted token at execution time.
        auth = bool(selection) or xiaohongshu_gallery.gallery_ref(canonical) is not None
        return Privacy(stored=canonical, raw=text, auth_required=auth, placeholder=False)
    stored = _placeholder(parts)
    return Privacy(stored=stored, raw=text, auth_required=True, placeholder=True)


def stored_url(url):
    return classify(url).stored


def display_url(url):
    """Secret-free text for a result row or tooltip."""
    return classify(url).stored
