"""In-process Chinese captions for Qt's standard dialog buttons.

Qt resolves the captions of ``QMessageBox`` / ``QDialogButtonBox`` standard
buttons through ``QCoreApplication.translate("QPlatformTheme", ...)``.  A
small :class:`QTranslator` installed at start-up rewrites those built-in
strings in memory, so no external ``.qm`` file has to be shipped.

The buttons themselves are still created by Qt.  Their ``StandardButton``
identity, roles, mnemonic shortcuts, default button and Esc/reject behaviour
are therefore left exactly as Qt defines them.
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QTranslator

_CONTEXT = "QPlatformTheme"

# Source strings are the exact ones Qt 6 asks for.  Yes/No (and their "to all"
# variants) keep the ampersand mnemonic, so Alt+Y / Alt+N still work.
_LABELS: dict[str, str] = {
    "OK": "确定",
    "Save": "保存",
    "Save All": "全部保存",
    "Open": "打开",
    "&Yes": "是(&Y)",
    "Yes to &All": "全部是(&A)",
    "&No": "否(&N)",
    "N&o to All": "全部否(&O)",
    "Abort": "中止",
    "Retry": "重试",
    "Ignore": "忽略",
    "Close": "关闭",
    "Cancel": "取消",
    "Discard": "放弃",
    "Help": "帮助",
    "Apply": "应用",
    "Reset": "重置",
    "Restore Defaults": "恢复默认值",
}

# Qt does not take ownership of an installed translator; keep a strong
# reference for as long as the application lives. This also makes repeated
# installation idempotent.
_INSTALLED: dict[QCoreApplication, QTranslator] = {}


class _StandardButtonTranslator(QTranslator):
    """Translate only the standard button captions, nothing else."""

    def translate(self, *args):
        if len(args) >= 2 and args[0] == _CONTEXT:
            # Returning None means "no translation" in PySide6; returning an
            # empty string would blank out strings we do not map.
            return _LABELS.get(args[1])
        return None


def install_qt_labels(app: QCoreApplication) -> bool:
    """Install the translator once per application.

    Returns ``True`` only when this call actually installed a translator, so
    calling ``configure_application`` twice has no additional effect.
    """
    if app is None or app in _INSTALLED:
        return False
    translator = _StandardButtonTranslator(app)
    app.installTranslator(translator)
    _INSTALLED[app] = translator
    return True


def translator_for(app: QCoreApplication) -> QTranslator | None:
    """Return the translator installed for *app*, if any."""
    return _INSTALLED.get(app)
