"""Pure data and rules for the download-output options widget.

This module holds the frozen value objects and every deterministic decision
about which outputs are selectable, what a valid ``OutputChoice`` looks like
and how preview bytes are presented. It never imports Qt, touches the disk,
reads the network or generates final file names: the core owns those jobs.

The widget in :mod:`output_options` only renders these values and reports
intent through signals. Keeping the rules here makes them cheap to test with
plain unit tests.
"""

from __future__ import annotations

from dataclasses import dataclass

# Primary output keys, in the fixed order required by the interface.
PRIMARY_KEYS = ("video", "audio", "cover", "subtitle", "danmaku", "clip")
# Extras are only meaningful next to a complete video, in this fixed order.
EXTRA_KEYS = ("cover", "subtitle", "danmaku")
# Named naming templates; the template string itself is passed to the core as-is.
TEMPLATES = (
    ("{title}", "仅标题"),
    ("{author} - {title}", "作者 - 标题"),
    ("{collection} - {index} - {title}", "合集 - 序号 - 标题"),
)
# Fields a user may insert into a custom template.
TEMPLATE_FIELDS = ("title", "author", "collection", "index")
CONFLICT_RENAME = "rename"
CONFLICT_SKIP = "skip"
CONFLICTS = (CONFLICT_RENAME, CONFLICT_SKIP)


@dataclass(frozen=True)
class Resource:
    """One selectable output.

    ``key`` is one of ``PRIMARY_KEYS``. A non-empty ``reason`` means the
    resource is unavailable and cannot be selected; the reason is shown to
    the user instead of a fake value.
    """

    key: str
    label: str
    reason: str = ""

    @property
    def available(self) -> bool:
        return self.key in PRIMARY_KEYS and not self.reason


@dataclass(frozen=True)
class OutputChoice:
    """The user's selection.

    ``primary`` is empty when no resource is available. ``extras`` holds a
    tuple of attachable keys (cover/subtitle/danmaku) valid only with a video.
    ``template`` is forwarded verbatim to the core; ``conflict`` is either
    ``rename`` or ``skip``.
    """

    primary: str
    extras: tuple[str, ...]
    template: str
    conflict: str


@dataclass(frozen=True)
class OutputPreview:
    """A final-name preview produced by the core.

    ``names`` are the core's final example names (at most three are shown by
    the widget) and ``count`` is the total number of files. ``required_bytes``
    and ``free_bytes`` use ``None`` for unknown, never zero as a stand-in.
    """

    directory: str
    names: tuple[str, ...]
    count: int
    required_bytes: int | None
    free_bytes: int | None
    warning: str = ""
    error: str = ""

    def __post_init__(self):
        # Sequences are tuples; accept a list at the boundary and freeze it.
        if not isinstance(self.names, tuple):
            object.__setattr__(self, "names", tuple(self.names))


def available_keys(resources) -> tuple[str, ...]:
    """Return available resource keys in the fixed primary order."""
    present = {r.key for r in resources if r.key in PRIMARY_KEYS and not r.reason}
    return tuple(key for key in PRIMARY_KEYS if key in present)


def unavailable(resources) -> tuple[Resource, ...]:
    """Resources that cannot be selected, in the given order."""
    return tuple(r for r in resources if r.reason or r.key not in PRIMARY_KEYS)


def first_available(resources) -> str:
    """First available key, or an empty string when everything is disabled."""
    keys = available_keys(resources)
    return keys[0] if keys else ""


def normalize_choice(resources, choice) -> OutputChoice:
    """Coerce a choice into a valid one without emitting signals.

    - an unavailable/unknown primary falls back to the first available key,
      or becomes empty when nothing is selectable;
    - extras are kept only for a video, limited to available attachable keys,
      de-duplicated and returned in the fixed ``EXTRA_KEYS`` order;
    - an invalid conflict strategy falls back to ``rename``;
    - the template string is forwarded verbatim and never judged here.
    """
    resources = tuple(resources)
    allowed = set(available_keys(resources))
    primary = choice.primary if choice.primary in allowed else first_available(resources)

    requested = set(choice.extras or ())
    extras: tuple[str, ...] = ()
    if primary == "video":
        extras = tuple(key for key in EXTRA_KEYS if key in requested and key in allowed)

    conflict = choice.conflict if choice.conflict in CONFLICTS else CONFLICT_RENAME
    template = choice.template if isinstance(choice.template, str) else str(choice.template or "")
    return OutputChoice(primary, extras, template, conflict)


def empty_choice(resources) -> OutputChoice:
    """The initial choice for a batch: first available, default template/conflict."""
    return normalize_choice(
        resources,
        OutputChoice(first_available(resources), (), TEMPLATES[0][0], CONFLICT_RENAME),
    )


def display_size(value) -> str:
    """Bytes to a short label; ``None`` (unknown) is distinct from zero.

    Unknown values read "未知", zero reads "0 B". Negative/non-integer values
    are treated as unknown so no fake number is ever shown.
    """
    if value is None or isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return "未知"
    if value < 1024:
        return f"{value} B"
    number = float(value)
    for unit in ("KB", "MB", "GB", "TB"):
        number /= 1024
        if number < 1024 or unit == "TB":
            return f"{number:.1f} {unit}" if number < 10 else f"{number:.0f} {unit}"
    return "未知"


def space_warning(preview: OutputPreview) -> str:
    """Derive a space hint when both sizes are known, else return empty.

    The widget still shows the core's own ``warning``/``error`` unchanged;
    this only fills the informational gap when the core gives no message.
    """
    if preview.error or preview.warning:
        return ""
    required = preview.required_bytes
    free = preview.free_bytes
    for value in (required, free):
        if value is None or isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return ""
    if free < required:
        return "可用空间不足，请更换目录"
    return ""
