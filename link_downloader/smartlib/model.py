"""Core data model for the unified smart library (S01).

Four distinct concepts are kept separate:
- Work: a logical work/series/collection/album.
- Resource: one logical episode/chapter/image-set/track/file under a work.
- Variant (Artifact): a concrete downloaded file/format/quality version of a
  resource, with its own verified receipt. One resource may have many artifacts.
- Attachment: sidecar subtitles, covers, danmaku, NFO, etc. attached to a resource.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .identity import CONTENT_TYPES

FILE_STATES = (
    "unchecked",          # 尚未检查
    "ok",                 # 文件正常
    "moved",              # 已移动（同文件标识已确认）
    "missing",            # 原路径不存在（目录可访问且无同名同 inode 证据）
    "volume_offline",     # 存储设备未连接 / 挂载点不可达
    "dir_inaccessible",   # 目录暂时不可访问（网络盘/IO 异常）
    "permission_denied",  # 权限失效 / SAF 授权失效
    "uri_revoked",        # Android URI 授权失效或 MediaStore 不可读
    "content_changed",    # 文件大小/修改时间/文件号与完成回执不符
    "hash_mismatch",      # 内容摘要不一致
    "suspect_corrupt",    # 文件疑似损坏
    "missing_attachment", # 缺少部分附件
    "incomplete",         # 未完成下载 / 临时文件
)
INTEGRITY_STATES = ("unknown", "verified", "checksum_ok", "checksum_mismatch", "corrupt", "unverified")
LOCATOR_TYPES = ("path", "uri")
SUBSCRIPTION_STATES = (
    "ready", "has_updates", "checking", "waiting_network", "auth_required",
    "rate_limited", "paused", "source_unavailable", "failing", "needs_confirm",
    "baseline_imported", "quota", "window",
)

CATEGORY_FILTERS = (
    "all", "recent", "opened", "favorite", "video", "audio", "image", "comic",
    "pan", "file", "issues", "tag", "subscription", "author", "source",
)
SORT_FIELDS = ("updated_desc", "downloaded_desc", "opened_desc", "title_asc", "size_desc", "size_asc", "order_asc")


@dataclass
class Artifact:
    artifact_id: str
    resource_id: str
    variant_key: str
    locator: str                 # absolute local path OR content:// URI
    locator_type: str = "path"   # path | uri
    format_name: str = ""
    mime_type: str = ""
    quality: str = ""
    quality_rank: int = 0
    codec: str = ""
    audio_mode: str = ""
    language: str = ""
    size: int | None = None
    sha256: str = ""
    stamp_size: int | None = None
    stamp_mtime_ns: int | None = None
    file_id: str = ""
    file_state: str = "unchecked"
    integrity: str = "unknown"
    verified: bool = False
    published: bool = True       # False = staging/temp file, never listed as finished
    ownership_ok: bool = True    # False = belongs to another task
    last_checked: float = 0.0
    completed_at: float = 0.0
    source_task_id: str = ""
    source_kind: str = ""        # video | comic | general | history | manual | import
    receipt_id: str = ""
    rel_dir: str = ""
    is_primary: bool = True

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


@dataclass
class Resource:
    resource_id: str
    work_id: str
    source_id: str
    source_resource_id: str = ""      # site canonical id or comic chapterId
    item_key: str = "main"
    account_scope: str = ""
    content_type: str = "file"
    title: str = ""
    work_title: str = ""
    author: str = ""
    collection_id: str = ""
    collection_title: str = ""
    chapter_title: str = ""
    chapter_no: str = ""
    episode_no: int | None = None
    ordinal: int = 0
    language: str = ""
    cover_ref: str = ""
    source_url: str = ""
    cover_local: str = ""
    created_at: float = 0.0
    updated_at: float = 0.0
    downloaded_at: float = 0.0
    last_opened_at: float = 0.0
    favorite: bool = False
    following: bool = False
    archived: bool = False
    subscription_id: str = ""
    note: str = ""
    extra: dict = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    artifacts: list[Artifact] = field(default_factory=list)
    attachment_summary: dict = field(default_factory=dict)
    missing_attachments: int = 0

    def best_artifact(self, *, format_name: str | None = None) -> Artifact | None:
        """Highest-quality verified present artifact (format optional)."""
        candidates = [
            a for a in self.artifacts
            if a.published and a.ownership_ok
            and a.file_state in ("ok", "moved") and a.integrity in ("verified", "checksum_ok", "unknown")
            and (format_name is None or a.format_name.lower() == format_name.lower().lstrip("."))
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda a: (a.quality_rank, a.verified, a.completed_at))

    def summary_state(self) -> str:
        for a in self.artifacts:
            if a.published and a.ownership_ok and a.file_state == "ok" and a.integrity not in ("checksum_mismatch", "corrupt"):
                return "ok"
        for a in self.artifacts:
            if a.file_state == "incomplete":
                return "incomplete"
        if self.artifacts:
            return "issue"
        return "none"

    def to_dict(self, *, with_artifacts: bool = True) -> dict:
        d = {k: getattr(self, k) for k in self.__dataclass_fields__
             if k not in ("artifacts", "attachment_summary")}
        d["tags"] = list(self.tags)
        d["summaryState"] = self.summary_state()
        if with_artifacts:
            d["artifacts"] = [a.to_dict() for a in self.artifacts]
        return d


@dataclass
class FileCheckResult:
    file_state: str
    integrity: str = "unknown"
    exists: bool = False
    size: int | None = None
    mtime_ns: int | None = None
    file_id: str = ""
    new_locator: str = ""
    reason: str = ""


@dataclass
class ResourceQuery:
    category: str = "all"
    tag: str = ""
    query: str = ""
    source_id: str = ""
    author: str = ""
    work_id: str = ""
    subscription_id: str = ""
    integrity: str = ""
    file_state: str = ""
    format_name: str = ""
    since: float | None = None
    before: float | None = None
    sort: str = "updated_desc"
    limit: int = 60
    offset: int = 0

    def validate(self) -> None:
        if self.category not in CATEGORY_FILTERS:
            raise ValueError(f"invalid category {self.category}")
        if self.sort not in SORT_FIELDS:
            raise ValueError(f"invalid sort {self.sort}")
        if not 1 <= self.limit <= 500 or self.offset < 0:
            raise ValueError("invalid page bounds")


def validate_content_type(value: str) -> str:
    return value if value in CONTENT_TYPES else "file"
