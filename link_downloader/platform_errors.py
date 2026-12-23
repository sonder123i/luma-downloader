"""Shared base for fixed, displayable platform errors.

Worker error propagation catches this one base class, so a new platform or a
new error site cannot silently lose its message into the generic fallback.
Subclasses keep the exact same displayable text semantics as before.
"""


class PlatformError(Exception):
    """A displayable message that never echoes source responses or secrets."""
