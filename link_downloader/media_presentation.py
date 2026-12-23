"""Read-only view data shared by the result, queue and history widgets.

Only pass presentation fields. Image delivery belongs to the controller.
"""
from dataclasses import dataclass, field
from typing import Literal

CoverState = Literal["empty", "loading", "ready", "failed"]
MediaState = Literal["parsing", "ready", "queued", "downloading", "processing",
                     "paused", "completed", "failed", "missing"]


@dataclass(frozen=True, slots=True, kw_only=True)
class MediaPresentation:
    # Opaque and unique for the lifetime of a row, never a URL or title.
    row_id: str
    # Increment for every reparse/rebind, even if the media ID is unchanged.
    revision: int
    title: str
    state: MediaState
    platform: str = ""
    author: str = ""
    published: str = ""
    description: str = ""
    tags: str = ""
    codec: str = ""
    bitrate: str = ""
    duration_ms: int | None = None
    quality: str = ""
    size_bytes: int | None = None
    estimated: bool = False
    # Optional B04 details, keyed by "auto" or a height string. Values are
    # bounded numbers and whitelist labels only; old data simply has none.
    quality_details: dict = field(default_factory=dict)
    quality_key: str = ""  # "auto" or the selected height string
    # Optional B03 details: bounded plain text, exact view count, explicit
    # live/replay state and explicit episode numbers. Old data has none, so
    # an empty details entry is never offered for it.
    video_details: dict = field(default_factory=dict)
    cover_state: CoverState = "empty"
    status_text: str = ""
    progress: float | None = None  # 0..1, None means indeterminate

    def accepts_cover(self, row_id: str, revision: int) -> bool:
        return (self.row_id, self.revision) == (row_id, revision)
