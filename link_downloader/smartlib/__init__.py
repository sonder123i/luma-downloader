"""S01-S08 unified smart resource management and automation core.

Self-contained package with its own SQLite store (``smart_library.sqlite3``).
It never alters legacy ``history.sqlite3`` tables or user media files, and all
file operations default to dry-run unless explicitly confirmed by the caller.
"""

from .identity import (
    ACCOUNT_ANON,
    CONTENT_TYPES,
    RESOURCE_SCHEMA,
    canonical_url_locator,
    comic_chapter_identity,
    file_identity,
    make_item_key,
    quality_rank,
    redact_text,
    resource_identity,
    scrub_mapping,
)
from .model import (
    FILE_STATES,
    INTEGRITY_STATES,
    LOCATOR_TYPES,
    SUBSCRIPTION_STATES,
    Artifact,
    FileCheckResult,
    Resource,
    ResourceQuery,
)

__all__ = [
    "ACCOUNT_ANON",
    "CONTENT_TYPES",
    "RESOURCE_SCHEMA",
    "canonical_url_locator",
    "comic_chapter_identity",
    "file_identity",
    "make_item_key",
    "quality_rank",
    "redact_text",
    "resource_identity",
    "scrub_mapping",
    "FILE_STATES",
    "INTEGRITY_STATES",
    "LOCATOR_TYPES",
    "SUBSCRIPTION_STATES",
    "Artifact",
    "FileCheckResult",
    "Resource",
    "ResourceQuery",
]
