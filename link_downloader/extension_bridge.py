"""One sendNativeMessage request per process. No browser data beyond public page IDs."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import logging
import re
import sqlite3
import struct
import sys
import uuid
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QIODevice, QObject, QSaveFile, QTimer, Signal, Slot
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from . import import_links, library
from .history import reopen_url_for

HOST = "com.luma.downloader"
MAX_BYTES, MAX_LINKS, MAX_URL = 32768, 20, 2048
LOG = logging.getLogger(__name__)
# Positive grammar, also applied before leaving the browser. No arbitrary
# hosts, escaped components, extra parameters, redirects or media addresses.
PAGE = re.compile(
    r"https://(?:"
    r"(?:(?:www|m)\.)?bilibili\.com/video/(?:BV[A-Za-z0-9]{10}|av[0-9]{1,16})/?(?:\?p=[1-9][0-9]{0,3})?"
    r"|(?:www\.)?douyin\.com/video/[0-9]{1,24}/?"
    r"|(?:www\.)?kuaishou\.com/short-video/[A-Za-z0-9_-]{1,40}/?"
    r"|(?:www\.)?xiaohongshu\.com/explore/[a-fA-F0-9]{24}/?"
    r"|(?:(?:(?:www|m)\.)?youtube\.com/watch\?v=|youtu\.be/)[A-Za-z0-9_-]{11})"
)


def origin_for(extension_id):
    if not re.fullmatch("[a-p]{32}", extension_id):
        raise ValueError("extension_id")
    return f"chrome-extension://{extension_id}/"


def _manifest(executable, extension_id):
    path = Path(executable)
    if not path.is_absolute():
        raise ValueError("host_path")
    return dict(name=HOST, description="Luma Downloader", path=str(path), type="stdio",
                allowed_origins=[origin_for(extension_id)])


def write_host_manifest(directory, executable, extension_id):
    data = _manifest(executable, extension_id)
    path = Path(directory) / (HOST + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2)
    return path


def remove_host_manifest(directory, executable, extension_id):
    path = Path(directory) / (HOST + ".json")
    if not path.exists():
        return False
    if path.is_symlink() or json.loads(path.read_text("utf-8")) != _manifest(executable, extension_id):
        raise ValueError("manifest_mismatch")
    path.unlink()
    return True


def frame(value):
    data = json.dumps(value, separators=(",", ":")).encode("utf-8")
    if len(data) > MAX_BYTES:
        raise ValueError("size")
    return struct.pack("<I", len(data)) + data


def _length(header):
    if len(header) != 4 or not 0 < (size := int.from_bytes(header, "little")) <= MAX_BYTES:
        raise ValueError("size")
    return size


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate_field")
    return dict(pairs)


def read_frame(stream):
    size = _length(stream.read(4))
    payload = stream.read(size)
    if len(payload) != size:
        raise ValueError("truncated")
    return json.loads(payload.decode("utf-8"), object_pairs_hook=_unique)


FILE_SECRET_PARAMS = frozenset({
    "token", "access_token", "signature", "sign", "x-amz-signature",
    "x-amz-credential", "x-amz-security-token", "password", "passwd", "auth",
    "authorization", "session", "sessionid", "sid", "cookie", "x-goog-signature", "x-goog-credential", "awsaccesskeyid",
})


def validate_files(message):
    """Validate explicit kind='files' link delivery. Never allows local paths or headers."""
    if type(message) is not dict or set(message) != {"deliveryId", "kind", "links"} or message.get("kind") != "files":
        raise ValueError("fields")
    key = message.get("deliveryId")
    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key):
        raise ValueError("id")
    links = message["links"]
    if not isinstance(links, list) or not 1 <= len(links) <= MAX_LINKS:
        raise ValueError("count")
    out = []
    seen = set()
    from urllib.parse import urlsplit, parse_qsl, unquote
    for url in links:
        if not isinstance(url, str) or len(url) > MAX_URL or re.search(r"[\s\x00-\x1f]", url):
            raise ValueError("page")
        try:
            p = urlsplit(url)
        except ValueError:
            raise ValueError("page") from None
        if p.scheme not in ("http", "https") or not p.hostname or p.username is not None or p.password is not None:
            raise ValueError("page")
        host = p.hostname.lower().rstrip(".")
        if host == "localhost" or host.endswith(".local") or host.endswith(".internal"):
            raise ValueError("page")
        import ipaddress
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        if ip is not None and (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast):
            raise ValueError("page")
        def _deep_unquote(v: str) -> str:
            prev = v
            for _ in range(3):
                nxt = unquote(prev)
                if nxt == prev:
                    break
                prev = nxt
            return prev
        raw_keys = [_deep_unquote(k.split("=", 1)[0]).lower() for k in p.query.replace(";", "&").split("&") if k]
        params = [k.lower() for k, _v in parse_qsl(p.query, keep_blank_values=True)]
        if any(k in FILE_SECRET_PARAMS for k in params + raw_keys):
            raise ValueError("page")
        if url not in seen:
            seen.add(url)
            out.append(url)
    if not out:
        raise ValueError("count")
    return key, out


def validate(message):
    if type(message) is dict and message.get("kind") == "files":
        key, files = validate_files(message)
        return key, {"__files__": files}
    if type(message) is not dict or message.keys() != {"deliveryId", "links"}:
        raise ValueError("fields")
    key, links = message["deliveryId"], message["links"]
    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key):
        raise ValueError("id")
    if not isinstance(links, list) or not 1 <= len(links) <= MAX_LINKS:
        raise ValueError("count")
    pages = {}
    for url in links:
        if not isinstance(url, str) or len(url) > MAX_URL or not PAGE.fullmatch(url):
            raise ValueError("page")
        work = library.public_identity(url)
        page = work.get("canonicalUrl")
        if not page or not reopen_url_for("video", page):
            raise ValueError("identity")
        pages[page] = work
    if import_links.link_lines("\n".join(pages)) != list(pages):
        raise ValueError("parser")
    return key, pages


def _reject(reason):
    LOG.warning("Extension rejected (%s)", reason)
    return "rejected"


def _invalid(error):
    # Never stringify decoder or parser exceptions, which may include input.
    reason = error.args[0] if error.args else ""
    return _reject(reason if reason in ("fields", "page", "count", "id", "identity", "parser",
                                        "size", "truncated", "duplicate_field") else "frame")


class Inbox(QObject):
    """One outstanding offer. Remember terminal decisions without storing URLs."""
    changed = Signal()

    def __init__(self, parent, directory, extension_id):
        super().__init__(parent)
        self.origin = origin_for(extension_id)
        self.key, self.pages = "", {}
        self.file_urls: list[str] = []
        self.kind = "pages"
        self.db = sqlite3.connect(Path(directory) / "extension.sqlite3", timeout=0.2)
        try:
            self.db.execute("CREATE TABLE IF NOT EXISTS decisions (id TEXT PRIMARY KEY, digest TEXT, result TEXT)")
        except sqlite3.Error:
            self.db.close()
            raise
        self.endpoint = Path(directory) / (extension_id + ".pipe")
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        self.server.newConnection.connect(self._accept)
        name = "luma-" + uuid.uuid4().hex
        if not self.server.listen(name):
            self.db.close()
            raise OSError("extension_pipe")
        marker = QSaveFile(str(self.endpoint))
        if (self.endpoint.is_symlink() or not marker.open(QIODevice.WriteOnly)
                or marker.write(name.encode("ascii")) != len(name) or not marker.commit()):
            self.close()
            raise OSError("extension_endpoint")

    def close(self):
        if self.server.isListening():
            try:
                if self.endpoint.read_text("ascii") == self.server.serverName():
                    self.endpoint.unlink()
            except (OSError, UnicodeError):
                pass
            self.server.close()
            for socket in self.server.findChildren(QLocalSocket):
                socket.abort()
        self.key, self.pages, self.file_urls, self.kind = "", {}, [], "pages"
        self.digest = ""
        self.db.close()

    def receive(self, origin, message):
        if origin != self.origin:
            return _reject("source")
        try:
            key, pages = validate(message)
        except ValueError as error:
            return _invalid(error)
        if isinstance(pages, dict) and "__files__" in pages:
            files = list(pages["__files__"])
            digest = hashlib.sha256(("files:" + "\n".join(files)).encode()).hexdigest()
            try:
                row = self.db.execute("SELECT digest,result FROM decisions WHERE id=?", (key,)).fetchone()
            except sqlite3.Error:
                return "unavailable"
            if row:
                return row[1] if row[0] == digest else _reject("conflict")
            if self.key == key:
                same = self.kind == "files" and list(self.file_urls) == files
                return "pending" if same else _reject("conflict")
            if self.key:
                return "busy"
            self.key, self.pages, self.file_urls, self.kind = key, {}, files, "files"
            self.digest = digest
            self.changed.emit()
            return "pending"
        digest = hashlib.sha256("\n".join(pages).encode()).hexdigest()
        try:
            row = self.db.execute("SELECT digest,result FROM decisions WHERE id=?", (key,)).fetchone()
        except sqlite3.Error:
            return "unavailable"
        if row:
            return row[1] if row[0] == digest else _reject("conflict")
        if self.key == key:
            return "pending" if self.pages == pages and self.kind == "pages" else _reject("conflict")
        if self.key:
            return "busy"
        self.key, self.pages, self.file_urls, self.kind = key, pages, [], "pages"
        self.digest = digest
        self.changed.emit()
        return "pending"

    def take(self, key, accept):
        if not self.key or key != self.key:
            return []
        # Consume before invoking UI code, including reentrant signal handlers.
        with self.db:
            self.db.execute("INSERT INTO decisions VALUES (?,?,?)",
                            (key, self.digest, "consumed" if accept else "cancelled"))
        pages = list(self.pages)
        files = list(self.file_urls)
        kind = self.kind
        self.key, self.pages, self.file_urls, self.kind = "", {}, [], "pages"
        self.changed.emit()
        if not accept:
            return []
        return {"files": files} if kind == "files" else pages

    @Slot()
    def _accept(self):
        socket = self.server.nextPendingConnection()
        socket.setReadBufferSize(MAX_BYTES + 5)
        socket.disconnected.connect(socket.deleteLater)
        timer = QTimer(socket)
        timer.setSingleShot(True)
        timer.timeout.connect(socket.abort)
        timer.start(3000)
        socket.readyRead.connect(self._read)
        if socket.bytesAvailable():
            self._respond(socket)

    @Slot()
    def _read(self):
        self._respond(self.sender())

    def _respond(self, socket):
        if socket.bytesAvailable() < 4:
            return
        try:
            size = _length(bytes(socket.peek(4)))
            if socket.bytesAvailable() < 4 + size:
                return
            if socket.bytesAvailable() != 4 + size:
                raise ValueError("trailing")
            packet = read_frame(io.BytesIO(bytes(socket.readAll())))
            if not isinstance(packet, list) or len(packet) != 2:
                raise ValueError("packet")
            status = self.receive(*packet)
        except (ValueError, RecursionError):
            status = _reject("frame")
        socket.readyRead.disconnect(self._read)
        socket.write(frame({"status": status}))
        socket.disconnectFromServer()


def forward(directory, extension_id, origin, stream):
    """Origin comes only from Chrome's launch argument, never from JSON."""
    try:
        if origin != origin_for(extension_id):
            return _reject("source")
        message = read_frame(stream)
        validate(message)
    except (ValueError, RecursionError) as error:
        return _invalid(error)
    try:
        name = (Path(directory) / (extension_id + ".pipe")).read_text("ascii")
    except (OSError, UnicodeError):
        return "offline"
    if not re.fullmatch("luma-[0-9a-f]{32}", name):
        return "offline"
    socket = QLocalSocket()
    socket.setReadBufferSize(256)
    socket.connectToServer(name)
    if not socket.waitForConnected(1000):
        return "offline"
    socket.write(frame([origin, message]))
    if socket.bytesToWrite() and not socket.waitForBytesWritten(1000):
        return "unavailable"
    try:
        while socket.bytesAvailable() < 4:
            if not socket.waitForReadyRead(3000):
                return "unavailable"
        size = _length(bytes(socket.peek(4)))
        while socket.bytesAvailable() < 4 + size:
            if size > 252 or not socket.waitForReadyRead(1000):
                return "unavailable"
        reply = read_frame(io.BytesIO(bytes(socket.readAll())))
        if isinstance(reply, dict) and reply.get("status") in (
                "pending", "consumed", "cancelled", "busy", "rejected", "unavailable"):
            return reply["status"]
    except (ValueError, RecursionError):
        pass
    return "unavailable"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("origin")
    parser.add_argument("--parent-window")
    parser.add_argument("--extension-id", required=True)
    parser.add_argument("--data-dir", required=True)
    args = parser.parse_args()
    app = QCoreApplication([])
    status = forward(args.data_dir, args.extension_id, args.origin, sys.stdin.buffer)
    sys.stdout.buffer.write(frame({"status": status}))
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
