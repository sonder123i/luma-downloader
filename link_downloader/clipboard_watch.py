"""Watch the clipboard for links without ever storing what was copied.

The watcher stays disabled unless the user turns it on. When a copied text
contains a recognisable link it emits the text and how many links it holds; the
window then asks the user before importing anything. Nothing is written to
disk, and the same text is only offered once.
"""

from __future__ import annotations

from hashlib import sha256
import re

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QGuiApplication

from .link_input import LinkCandidate, parse_links
from .domestic_share import identity, parts

MAX_CLIPBOARD_CHARS = 8000


def public_links(text):
    """Extract only recognised pages. Never import surrounding clipboard text."""
    if not text or len(text) > MAX_CLIPBOARD_CHARS:
        return ()
    urls = []
    for item in parse_links(text):
        if not isinstance(item, LinkCandidate) or item.password:
            continue
        p = parts(item.url)
        if not p or p.fragment:
            continue
        if item.source == "video":
            try:
                info = identity(item.url)
            except ValueError:
                continue
            page = info.get("canonicalUrl")
            if info.get("mediaType") == "short":
                page = p._replace(query=f"p={info['part']}" if info.get("part") else "").geturl()
        elif item.source in {"baidu", "quark", "pan123"} and not p.query and re.fullmatch(
                r"/s/[A-Za-z0-9_-]{4,128}/?", p.path):
            page = item.url
        else:
            page = None
        if page and page not in urls:
            urls.append(page)
    return tuple(urls)


class ClipboardWatcher(QObject):
    found = Signal(str, int)

    def __init__(self, parent=None, *, delay: int = 400, links_only: bool = False):
        super().__init__(parent)
        self._enabled = False
        self._last = ""
        self._links_only = links_only
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(delay)
        self._timer.timeout.connect(self._scan)
        self.clipboard = None

    def set_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        self._enabled = enabled
        if enabled:
            self.clipboard = QGuiApplication.clipboard()
            self.clipboard.dataChanged.connect(self._changed)
            # Copying before enabling the switch must not trigger an offer.
            self.forget()
        else:
            if self.clipboard is not None:
                try:
                    self.clipboard.dataChanged.disconnect(self._changed)
                except (RuntimeError, TypeError):
                    pass
            self.clipboard = None
            self._timer.stop()
            self._last = ""

    def enabled(self) -> bool:
        return self._enabled

    def _changed(self) -> None:
        if self._enabled:
            self._timer.start()

    def _scan(self) -> None:
        if not self._enabled or self.clipboard is None:
            return
        text = self.clipboard.text() or ""
        try:
            links = public_links(text)
        except (ValueError, TypeError):
            return
        payload = "\n".join(links)
        digest = sha256(payload.encode()).digest()
        if links and digest != self._last:
            self._last = digest
            # The classic page preserves short captions for one public link.
            caption = (not self._links_only and len(links) == 1 and
                       re.fullmatch(r"[\u4e00-\u9fff ]{0,16}https://[^\s?#]+", text))
            self.found.emit(text if caption else payload, len(links))

    def forget(self, text: str = "") -> None:
        """Retain only a fingerprint, even when enabling over private text."""
        try:
            links = public_links(text or (self.clipboard.text() if self.clipboard else ""))
        except (ValueError, TypeError):
            links = ()
        self._last = sha256("\n".join(links).encode()).digest() if links else ""
