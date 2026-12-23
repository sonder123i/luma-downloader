"""Shared presentation layer: theme tokens, drawing helpers and widgets.

Only this package owns the look of the desktop client. Business modules keep
their own behaviour and expose the same widget attributes as before.
"""

from .theme import (
    DARK,
    LIGHT,
    Palette,
    apply_theme,
    configure_application,
    current_mode,
    normalize_mode,
    palette_for,
    system_mode,
)
from .components import (
    Card,
    EmptyState,
    NavButton,
    PageHeader,
    SideBar,
    ToolbarRow,
    elide_middle,
)
from .gemini_workspace import (
    ComposerShell,
    SectionHeader,
    WorkspaceHeroBanner,
)
from .icons import icon

__all__ = [
    "DARK",
    "LIGHT",
    "Palette",
    "apply_theme",
    "configure_application",
    "current_mode",
    "normalize_mode",
    "palette_for",
    "system_mode",
    "Card",
    "ComposerShell",
    "EmptyState",
    "NavButton",
    "PageHeader",
    "SectionHeader",
    "SideBar",
    "ToolbarRow",
    "WorkspaceHeroBanner",
    "elide_middle",
    "icon",
]
