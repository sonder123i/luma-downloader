"""Persist parsed link records, task bindings and completed download files."""

from __future__ import annotations

import ipaddress
import json
import re
import sqlite3
import stat
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Literal
from urllib.parse import unquote, urlsplit, urlunsplit

from . import library
from .link_input import mega_reopen_url, mega_locator_from_url

Source = Literal["video", "baidu", "quark", "pan123", "mega"]
FileStatus = Literal["present", "missing", "unavailable"]
CompletionResult = Literal["recorded", "duplicate", "unbound", "conflict"]

SOURCES: tuple[Source, ...] = ("video", "baidu", "quark", "pan123", "mega")

# Parameters that carry an access code or decryption key and must never be
# persisted. 123 accepts three spellings, including percent-encoded names.
PASSWORD_PARAMS = {
    "baidu": frozenset({"pwd"}),
    "quark": frozenset({"pwd"}),
    "pan123": frozenset({"pwd", "password", "passcode"}),
    "mega": frozenset({"pwd", "password", "passcode"}),
}

# A direct media address or a signed URL cannot be reopened later; only the
# finished file is kept for such records.
MEDIA_SUFFIXES = frozenset({
    ".3gp", ".aac", ".avi", ".flac", ".flv", ".m4a", ".m4s", ".m4v", ".mkv",
    ".mov", ".mp3", ".mp4", ".mpd", ".mpeg", ".mpg", ".m3u8", ".oga", ".ogg",
    ".ogv", ".opus", ".ts", ".wav", ".webm", ".wmv",
})
SIGNATURE_PARAMS = frozenset({
    "auth_key", "authkey", "deadline", "expire", "expires", "key-pair-id",
    "policy", "sign", "signature", "token", "access_token", "xsec_token",
    "authorization", "cookie", "auth", "session", "sessionid", "api_key", "apikey", "sig",
    "x-amz-credential", "x-amz-date", "x-amz-signature",
    "x-oss-credential", "x-oss-signature",
})


def reopen_url_for(source: str, url: str | None) -> str | None:
    """Return a stable reopen address, or ``None`` for an unsafe one."""
    if not url:
        return None
    if source == "mega":
        # Rebuild the canonical locator; a decryption key in a fragment, an
        # access-code query or any other shape is dropped rather than stored.
        return mega_locator_from_url(url)
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    host = parts.hostname.rstrip(".").lower()
    if "." not in host or host.endswith((".local", ".localhost", ".internal")) or "%" in host:
        return None
    try:
        if not ipaddress.ip_address(host).is_global:
            return None
    except ValueError:
        pass
    keys = {
        unquote(segment.partition("=")[0]).lower()
        for segment in parts.query.split("&")
        if segment
    }
    if (keys & SIGNATURE_PARAMS or len(url) > 4096 or re.search(r"[\x00-\x20\\\x7f]", url)
            or library.SENSITIVE.search(unquote(parts.path))
            or parts.fragment and source != "video"):
        return None
    if source == "video" and (parts.fragment or any(not re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", segment.partition("=")[2])
                                                 for segment in parts.query.split("&") if segment)):
        return None
    if source in PASSWORD_PARAMS:
        secret = PASSWORD_PARAMS[source]
        if keys - secret - {"shareid", "uk", "surl", "id", "fid", "path", "dir", "from"}:
            return None
        kept = [
            segment
            for segment in parts.query.split("&")
            if segment and unquote(segment.partition("=")[0]).lower() not in secret
        ]
        if any(not re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", segment.partition("=")[2]) for segment in kept):
            return None
        return urlunsplit((
            parts.scheme,
            parts.netloc,
            parts.path,
            "&".join(kept),
            parts.fragment,
        ))
    if Path(unquote(parts.path).rstrip("/")).suffix.lower() in MEDIA_SUFFIXES | library.PICTURES:
        return None
    if re.search(r"(?i)(?:^|[./-])(?:cdn|vod|stream|media|download)(?:[./-]|$)", parts.hostname):
        return None
    if re.search(r"(?i)/(?:download|stream|playback|videoplayback|manifest|cdn)(?:/|$)", unquote(parts.path)):
        return None
    if parts.fragment or keys - {"p", "v", "list", "index", "id", "fid", "sid", "bvid", "season_id", "series_id", "mid", "type"}:
        return None
    return url


SCHEMA_VERSION = 2


class HistoryStorageError(RuntimeError):
    """The history database could not be opened, read or written."""


class HistoryConflictError(RuntimeError):
    """A task is already bound to a different history record."""


@dataclass(frozen=True)
class HistoryFile:
    task_id: str
    path: Path
    completed_at: datetime
    spec: dict = field(default_factory=dict, compare=False)
    stamp: tuple | None = None

    def state(self, directories=None):
        return library.file_state(self.path, self.stamp, directories)


@dataclass(frozen=True)
class HistoryEntry:
    history_id: str
    source: Source
    reopen_url: str | None
    title: str
    last_parsed_at: datetime
    files: tuple[HistoryFile, ...]
    site: str = ""
    canonical_id: str = ""
    part: int | None = None
    activity: datetime | None = field(default=None, compare=False)


_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS histories (
        history_id TEXT PRIMARY KEY,
        source TEXT NOT NULL,
        reopen_url TEXT,
        reopen_key TEXT,
        title TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        last_parsed_at TEXT NOT NULL
    )
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS histories_source_key
        ON histories (source, reopen_key) WHERE reopen_key IS NOT NULL
    """,
    """
    CREATE TABLE IF NOT EXISTS task_bindings (
        source TEXT NOT NULL,
        task_id TEXT NOT NULL,
        history_id TEXT NOT NULL REFERENCES histories (history_id),
        bound_at TEXT NOT NULL,
        PRIMARY KEY (source, task_id)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS task_bindings_history
        ON task_bindings (history_id)
    """,
    """
    CREATE TABLE IF NOT EXISTS completed_files (
        source TEXT NOT NULL,
        task_id TEXT NOT NULL,
        history_id TEXT NOT NULL REFERENCES histories (history_id),
        path TEXT NOT NULL,
        completed_at TEXT NOT NULL,
        first_seen_at TEXT NOT NULL,
        PRIMARY KEY (source, task_id)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS completed_files_history
        ON completed_files (history_id)
    """,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _stamp(value: datetime) -> str:
    return _as_utc(value).isoformat(timespec="microseconds")


def _parse_stamp(value: str) -> datetime:
    return datetime.fromisoformat(value)


_CN_SENSITIVE = re.compile(r"(?:提取码|访问码|密码|口令)\s*[:：=]")


def _safe_title(value) -> str:
    if not isinstance(value, str):
        return ""
    if _CN_SENSITIVE.search(unquote(value)):
        return ""
    return library.safe_title(value)


def _check_source(source: str) -> None:
    if source not in SOURCES:
        raise ValueError(f"未知来源: {source!r}")


def _check_identifier(name: str, value: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} 不能为空")


def _reopen_key(url: str, source: Source) -> str:
    """Comparison key: scheme and host are case-insensitive, default ports drop.

    Rejects credentials and net-disk password parameters before any write. Error
    messages never repeat the URL so a password in it cannot be echoed back.
    """
    if source == "mega":
        # A MEGA reopen address must already be the exact canonical locator:
        # no fragment, query, userinfo, port, trailing slash or extra path.
        canonical = mega_reopen_url(url)
        if canonical is None:
            raise ValueError("Mega 重开地址不是规范分享地址，不能保存")
        return json.dumps(["mega", canonical], ensure_ascii=False)
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
        username = parts.username
        password_value = parts.password
    except ValueError as error:
        raise ValueError("重开地址无效") from error
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not host:
        raise ValueError("重开地址必须为 HTTP(S) 链接")
    if username is not None or password_value is not None:
        raise ValueError("重开地址包含用户名或密码，不能保存")
    if source in PASSWORD_PARAMS and any(
        unquote(segment.partition("=")[0]).lower() in PASSWORD_PARAMS[source]
        for segment in parts.query.split("&")
    ):
        raise ValueError("网盘重开地址包含提取码参数，不能保存")
    host = host.lower()
    if ":" in host:
        host = f"[{host}]"
    default_port = 443 if scheme == "https" else 80
    if port is not None and port != default_port:
        host = f"{host}:{port}"
    return json.dumps(
        [scheme, host, parts.path, parts.query, parts.fragment],
        ensure_ascii=False,
    )


def file_status(path: Path) -> FileStatus:
    """Classify the current state of a recorded download path."""
    try:
        info = Path(path).stat()
    except FileNotFoundError:
        return "missing"
    except NotADirectoryError:
        return "missing"
    except OSError:
        return "unavailable"
    if not stat.S_ISREG(info.st_mode):
        return "unavailable"
    return "present"


class HistoryStore:
    def __init__(self, db_path: Path):
        self._db_path = Path(db_path)
        self._connection: sqlite3.Connection | None = None
        connection: sqlite3.Connection | None = None
        try:
            connection = sqlite3.connect(
                str(self._db_path), isolation_level=None, timeout=10
            )
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA secure_delete = ON")
            if self._supported_version(connection) < SCHEMA_VERSION:
                self._create_schema(connection)
        except sqlite3.Error as error:
            if connection is not None:
                connection.close()
            raise HistoryStorageError(
                f"无法打开历史数据库 {self._db_path}"
            ) from error
        except BaseException:
            if connection is not None:
                connection.close()
            raise
        self._connection = connection

    @staticmethod
    def _supported_version(connection: sqlite3.Connection) -> int:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise HistoryStorageError(
                f"历史数据库版本 {version} 高于客户端支持的 {SCHEMA_VERSION}"
            )
        return version

    @staticmethod
    def _create_schema(connection: sqlite3.Connection) -> None:
        try:
            connection.execute("BEGIN IMMEDIATE")
            # Another process may have upgraded the file before we got the write lock.
            version = HistoryStore._supported_version(connection)
            if version == SCHEMA_VERSION:
                connection.execute("COMMIT")
                return
            for statement in _SCHEMA:
                connection.execute(statement)
            for statement in library.SCHEMA:
                connection.execute(statement)
            if version < 2:
                HistoryStore._migrate(connection)
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            connection.execute("COMMIT")
        except (sqlite3.Error, HistoryStorageError):
            try:
                connection.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise

    @staticmethod
    def _migrate(db):
        fallback_ts = _stamp(_utc_now())
        for row in db.execute("SELECT * FROM histories"):
            hid, source = row["history_id"], row["source"]
            raw_url = row["reopen_url"] if isinstance(row["reopen_url"], str) else None
            raw_title = row["title"] if isinstance(row["title"], str) else ""
            url = reopen_url_for(source, raw_url)
            title = _safe_title(raw_title)
            if url != raw_url or title != row["title"]:
                # Preserve both history IDs even when stripping an unsafe locator.
                if url != raw_url:
                    url = None
                db.execute("UPDATE histories SET reopen_url=?,reopen_key=?,title=? WHERE history_id=?",
                           (url, _reopen_key(url, source) if url else None, title, hid))
            if not db.execute("SELECT 1 FROM library_works WHERE history_id=?", (hid,)).fetchone():
                activity = row["last_parsed_at"] if isinstance(row["last_parsed_at"], str) and row["last_parsed_at"] else fallback_ts
                library.add_work(db, hid, source, url, activity)
        for row in db.execute("SELECT * FROM completed_files"):
            hid = row["history_id"]
            if not db.execute("SELECT 1 FROM library_works WHERE history_id=?", (hid,)).fetchone():
                # Skip orphan completed_files rows left by legacy DBs with foreign_keys=OFF.
                continue
            if db.execute("SELECT 1 FROM library_versions WHERE source=? AND task_id=?",
                          (row["source"], row["task_id"])).fetchone():
                continue
            if not isinstance(row["path"], str) or not row["path"]:
                continue
            completed_at = row["completed_at"] if isinstance(row["completed_at"], str) and row["completed_at"] else fallback_ts
            library.add_version(db, row["source"], row["task_id"], hid,
                                Path(row["path"]), completed_at)

    def close(self) -> None:
        connection = self._connection
        self._connection = None
        if connection is not None:
            connection.close()

    def _connection_or_raise(self) -> sqlite3.Connection:
        if self._connection is None:
            raise HistoryStorageError("历史数据库已关闭")
        return self._connection

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self._connection_or_raise()
        try:
            connection.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as error:
            raise HistoryStorageError("无法开始历史数据库事务") from error
        try:
            yield connection
        except sqlite3.Error as error:
            self._rollback(connection)
            raise HistoryStorageError("历史数据库写入失败") from error
        except BaseException:
            self._rollback(connection)
            raise
        else:
            try:
                connection.execute("COMMIT")
            except sqlite3.Error as error:
                self._rollback(connection)
                raise HistoryStorageError("无法提交历史数据库写入") from error

    @staticmethod
    def _rollback(connection: sqlite3.Connection) -> None:
        try:
            connection.execute("ROLLBACK")
        except sqlite3.Error:
            pass

    def record_parsed(
        self, *, source: Source, reopen_url: str | None, title: str = ""
    ) -> str:
        _check_source(source)
        if reopen_url is not None:
            reopen_url = reopen_url.strip()
            if not reopen_url:
                reopen_url = None
        key = None if reopen_url is None else _reopen_key(reopen_url, source)
        if reopen_url and reopen_url_for(source, reopen_url) != reopen_url:
            reopen_url = key = None
        title = _safe_title(title)
        now = _stamp(_utc_now())

        with self._transaction() as connection:
            if key is not None:
                row = connection.execute(
                    "SELECT history_id FROM histories WHERE source = ? AND reopen_key = ?",
                    (source, key),
                ).fetchone()
                if row is not None:
                    history_id = row["history_id"]
                    connection.execute("UPDATE library_works SET activity=max(activity,?) WHERE history_id=?", (now, history_id))
                    if title.strip():
                        connection.execute(
                            "UPDATE histories SET last_parsed_at = ?, title = ?"
                            " WHERE history_id = ?",
                            (now, title, history_id),
                        )
                    else:
                        connection.execute(
                            "UPDATE histories SET last_parsed_at = ? WHERE history_id = ?",
                            (now, history_id),
                        )
                    return history_id
            history_id = uuid.uuid4().hex
            connection.execute(
                "INSERT INTO histories"
                " (history_id, source, reopen_url, reopen_key, title, created_at, last_parsed_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (history_id, source, reopen_url, key, title, now, now),
            )
            library.add_work(connection, history_id, source, reopen_url, now)
            return history_id

    def bind_task(self, *, history_id: str, task_id: str) -> None:
        _check_identifier("history_id", history_id)
        _check_identifier("task_id", task_id)
        now = _stamp(_utc_now())

        with self._transaction() as connection:
            history = connection.execute(
                "SELECT source FROM histories WHERE history_id = ?", (history_id,)
            ).fetchone()
            if history is None:
                raise ValueError(f"未知的历史记录: {history_id}")
            source = history["source"]
            existing = connection.execute(
                "SELECT history_id FROM task_bindings WHERE source = ? AND task_id = ?",
                (source, task_id),
            ).fetchone()
            if existing is not None:
                if existing["history_id"] != history_id:
                    raise HistoryConflictError(
                        f"任务 {task_id} 已关联到历史记录 {existing['history_id']}"
                    )
                return
            connection.execute(
                "INSERT INTO task_bindings (source, task_id, history_id, bound_at)"
                " VALUES (?, ?, ?, ?)",
                (source, task_id, history_id, now),
            )

    def record_completed(
        self,
        *,
        source: Source,
        task_id: str,
        file_path: Path,
        completed_at: datetime | None = None,
        task: dict | None = None,
    ) -> CompletionResult:
        _check_source(source)
        _check_identifier("task_id", task_id)
        path = Path(file_path)
        if not path.is_absolute() or "://" in str(file_path):
            raise ValueError("完成文件路径必须为绝对路径")
        stored_path = str(path)
        observed_at = _stamp(_utc_now())
        timestamp = observed_at if completed_at is None else _stamp(completed_at)

        with self._transaction() as connection:
            binding = connection.execute(
                "SELECT history_id FROM task_bindings WHERE source = ? AND task_id = ?",
                (source, task_id),
            ).fetchone()
            if binding is None and source == "video" and task and library.atom(task.get("parent_id")):
                binding = connection.execute(
                    "SELECT history_id FROM task_bindings WHERE source=? AND task_id=?",
                    (source, task["parent_id"])).fetchone()
                if binding:
                    connection.execute("INSERT INTO task_bindings VALUES (?,?,?,?)",
                                       (source, task_id, binding["history_id"], observed_at))
            if binding is None:
                return "unbound"
            existing = connection.execute(
                "SELECT path FROM completed_files WHERE source = ? AND task_id = ?",
                (source, task_id),
            ).fetchone()
            if existing is not None:
                return "duplicate" if existing["path"] == stored_path else "conflict"
            connection.execute(
                "INSERT INTO completed_files"
                " (source, task_id, history_id, path, completed_at, first_seen_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (source, task_id, binding["history_id"], stored_path, timestamp, observed_at),
            )
            library.add_version(connection, source, task_id, binding["history_id"], path, timestamp, task)
            return "recorded"

    def relocate(self, entry: HistoryEntry, file: HistoryFile, target: Path, *, confirmed=False,
                 expected_stamp=None) -> bool:
        """Only explicit classic UI confirmation can attach a different same-name file."""
        if file not in entry.files or not target.is_absolute():
            return False
        stamp = library.local_info(target)[1]
        if expected_stamp is not None and stamp != expected_stamp:
            return False
        if not stamp or not stamp[0] or file.state() not in {"missing", "moved", "replaced"}:
            return False
        if file.stamp and stamp[:2] != file.stamp[:2] and not confirmed:
            return False
        if target.name != file.path.name and (not file.stamp or stamp != file.stamp or
                                              target.suffix.lower() != file.path.suffix.lower()):
            return False
        with self._transaction() as connection:
            result = connection.execute(
                "UPDATE completed_files SET path = ? WHERE source = ? AND history_id = ? "
                "AND task_id = ? AND path = ? AND NOT EXISTS "
                "(SELECT 1 FROM completed_files WHERE path = ? COLLATE NOCASE)",
                (str(target), entry.source, entry.history_id, file.task_id, str(file.path), str(target)),
            )
            if result.rowcount != 1:
                return False
            spec = file.spec
            if stamp != file.stamp:
                # A user-confirmed replacement is not a probed result.
                spec = dict(spec, verified=False)
            connection.execute("UPDATE library_versions SET size=?,modified=?,file_id=?,spec=? WHERE source=? AND task_id=?",
                               (*stamp, json.dumps(spec, ensure_ascii=False), entry.source, file.task_id))
            return True

    def set_title(self, history_id, title):
        title = _safe_title(title)
        if not title:
            return False
        with self._transaction() as db:
            return db.execute("UPDATE histories SET title=? WHERE history_id=? AND title!=?",
                              (title, history_id, title)).rowcount == 1

    def remove(self, history_id: str) -> bool:
        """Forget bindings and archive rows atomically. Never touch local files."""
        with self._transaction() as db:
            db.execute("DELETE FROM completed_files WHERE history_id=?", (history_id,))
            db.execute("DELETE FROM task_bindings WHERE history_id=?", (history_id,))
            return db.execute("DELETE FROM histories WHERE history_id=?", (history_id,)).rowcount == 1

    @staticmethod
    def _file(row):
        stamp = None if row["size"] is None else (row["size"], row["modified"], row["file_id"])
        return HistoryFile(row["task_id"], Path(row["path"]), _parse_stamp(row["completed_at"]),
                           json.loads(row["spec"]), stamp)

    _FILES = ("SELECT c.*,v.spec,v.size,v.modified,v.file_id FROM completed_files c "
              "JOIN library_versions v USING(source,task_id,history_id)")

    def verified_video(self, url, *, height, codec, policy="", extension=".mp4"):
        """Find a measured, unchanged, standalone video for a concrete subscription target."""
        identity = library.public_identity(url)
        if (not identity or identity.get("mediaType") != "video" or "#" in url
                or type(height) is not int or height <= 0 or not library.atom(codec)):
            return None
        args = (identity["site"], identity["canonicalId"], identity.get("part"))
        try:
            rows = self._connection_or_raise().execute(
                self._FILES + " WHERE v.site=? AND v.canonical_id=? AND v.part IS ?"
                " AND v.kind='video' AND v.parent_id='' ORDER BY c.completed_at DESC", args)
            for row in rows:
                file = self._file(row)
                spec = file.spec
                if (spec.get("verified") and spec.get("operation") == "download"
                        and not any(spec.get(k) for k in ("selection", "clip", "embedded", "track"))
                        and spec.get("height") == height and spec.get("codec") == codec
                        and spec.get("extension") == extension and spec.get("policy") == policy
                        and file.stamp and file.stamp[0] > 0 and file.state() == "present"):
                    return file
        except sqlite3.Error as error:
            raise HistoryStorageError("无法核对成品") from error
        return None

    def page(self, query="", *, site="", kind="", status="", since=None, before=None,
             limit=60, offset=0, canonical_id="", part=None, shares=False, product=None):
        """Return (matching count, activity-ordered entries). A version must match all file filters."""
        if not 1 <= limit <= 200 or offset < 0:
            raise ValueError("分页范围无效")
        db = self._connection_or_raise()
        clauses, args, versions, params = [], [], [], []
        if product:
            clauses.append("h.history_id=(SELECT history_id FROM completed_files WHERE source=? AND task_id=?)")
            args.extend(product)
        if shares:
            clauses.append("h.source!='video'")
        if since:
            clauses.append("w.activity>=?")
            args.append(_stamp(since))
        if before:
            clauses.append("w.activity<?")
            args.append(_stamp(before))
        if site:
            if canonical_id or part is not None or kind:
                versions.append("v.site=?")
                params.append(site)
            else:
                clauses.append("w.site=?")
                args.append(site)
        if query.strip():
            clauses.append("""(instr(lower(h.title),?) OR instr(lower(w.canonical_id),?)
                OR instr(lower(w.site),?) OR EXISTS (SELECT 1 FROM completed_files c
                JOIN library_versions v USING(source,task_id,history_id) WHERE c.history_id=h.history_id
                AND (instr(lower(c.path),?) OR instr(lower(v.canonical_id),?))))""")
            args.extend([query.strip().lower()] * 5)
        for field_name, value in (("kind", kind), ("canonical_id", canonical_id), ("part", part)):
            if value is not None and value != "":
                versions.append(f"v.{field_name}=?")
                params.append(value)
        directories = {}
        if status == "parsed":
            clauses.append("NOT EXISTS (SELECT 1 FROM completed_files WHERE history_id=h.history_id)")
        elif status:
            def check(path, size, modified, file_id):
                return library.file_state(Path(path), (size, modified, file_id) if size is not None else None, directories)
            db.create_function("file_state", 4, check)
            versions.append("file_state(c.path,v.size,v.modified,v.file_id)=?")
            params.append(status)
        if versions:
            clauses.append("EXISTS (SELECT 1 FROM library_versions v JOIN completed_files c "
                           "USING(source,task_id,history_id) WHERE v.history_id=h.history_id AND "
                           + " AND ".join(versions) + ")")
            args.extend(params)
        sql = " FROM library_works w JOIN histories h USING(history_id)"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        order = "h.last_parsed_at DESC,h.history_id" if shares else "w.activity DESC,w.history_id"
        try:
            # Materialize matching IDs once for live state filters, avoiding a second filesystem pass.
            if status and status != "parsed":
                ids = [r[0] for r in db.execute("SELECT h.history_id" + sql + " ORDER BY " + order, args)]
                count = len(ids)
                args = ids[offset:offset+limit]
                sql = " FROM library_works w JOIN histories h USING(history_id) WHERE h.history_id IN (" + ",".join("?"*len(args)) + ")"
                offset = 0
            else:
                count = db.execute("SELECT count(*)" + sql, args).fetchone()[0]
            rows = db.execute("SELECT h.*,w.site,w.canonical_id,w.part,w.activity" + sql +
                              " ORDER BY " + order + " LIMIT ? OFFSET ?", (*args, limit, offset)).fetchall()
            files = {r["history_id"]: [] for r in rows}
            if files and not shares:
                restrict = " AND c.source=? AND c.task_id=?" if product else ""
                for f in db.execute(self._FILES + " WHERE c.history_id IN (" + ",".join("?"*len(files)) +
                                    ")" + restrict + " ORDER BY c.completed_at DESC,c.task_id", tuple(files) + (product or ())):
                    files[f["history_id"]].append(self._file(f))
            return count, tuple(HistoryEntry(r["history_id"], r["source"], r["reopen_url"], r["title"],
                                             _parse_stamp(r["last_parsed_at"]), tuple(files[r["history_id"]]),
                                             r["site"], r["canonical_id"], r["part"], _parse_stamp(r["activity"]))
                                for r in rows)
        except sqlite3.Error as error:
            raise HistoryStorageError("无法读取资源库") from error
        finally:
            if status and status != "parsed":
                db.create_function("file_state", 4, None)

    def total(self):
        try:
            return self._connection_or_raise().execute("SELECT count(*) FROM library_works").fetchone()[0]
        except sqlite3.Error as error:
            raise HistoryStorageError("无法读取资源库总数") from error

    def sites(self):
        try:
            return [r[0] for r in self._connection_or_raise().execute("SELECT DISTINCT site FROM library_works ORDER BY site")]
        except sqlite3.Error as error:
            raise HistoryStorageError("无法读取站点") from error

    def search(
        self, query: str = "", *, source: Source | None = None
    ) -> tuple[HistoryEntry, ...]:
        if source is not None:
            _check_source(source)
        needle = query.strip().casefold()
        connection = self._connection_or_raise()
        try:
            history_sql = (
                "SELECT history_id, source, reopen_url, title, last_parsed_at,site,canonical_id,part,activity"
                " FROM histories JOIN library_works USING(history_id)"
            )
            params: tuple[object, ...] = ()
            if source is not None:
                history_sql += " WHERE source = ?"
                params = (source,)
            history_rows = connection.execute(history_sql, params).fetchall()
            file_rows = connection.execute(
                self._FILES + " ORDER BY completed_at DESC, task_id ASC"
            ).fetchall()
        except sqlite3.Error as error:
            raise HistoryStorageError("无法读取历史数据库") from error

        files_by_history: dict[str, list[sqlite3.Row]] = {}
        latest_recorded: dict[str, str] = {}
        for row in file_rows:
            files_by_history.setdefault(row["history_id"], []).append(row)
            current = latest_recorded.get(row["history_id"])
            if current is None or row["first_seen_at"] > current:
                latest_recorded[row["history_id"]] = row["first_seen_at"]

        selected: list[tuple[HistoryEntry, str]] = []
        for row in history_rows:
            history_id = row["history_id"]
            file_rows_for_entry = files_by_history.get(history_id, ())
            files = tuple(
                self._file(file_row)
                for file_row in file_rows_for_entry
            )
            if needle:
                haystacks = [
                    row["title"],
                    row["reopen_url"] or "",
                    *(str(item.path) for item in files),
                ]
                if not any(needle in value.strip().casefold() for value in haystacks):
                    continue
            entry = HistoryEntry(
                history_id=history_id,
                source=row["source"],
                reopen_url=row["reopen_url"],
                title=row["title"],
                last_parsed_at=_parse_stamp(row["last_parsed_at"]),
                files=files, site=row["site"], canonical_id=row["canonical_id"], part=row["part"],
                activity=_parse_stamp(row["activity"]),
            )
            # A newly recorded file moves its entry; replaying an existing task does not.
            activity = max(row["last_parsed_at"], latest_recorded.get(history_id, ""))
            selected.append((entry, activity))

        selected.sort(key=lambda item: item[0].history_id)
        selected.sort(key=lambda item: item[1], reverse=True)
        return tuple(entry for entry, _activity in selected)
