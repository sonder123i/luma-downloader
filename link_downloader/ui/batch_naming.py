"""Compact, opt-in batch-naming row (C11-U).

Pure presentation. The row holds the user's intent -- an enable flag, an
editable naming template and a rename/skip choice -- and reports every user
edit through :attr:`BatchNaming.changed`. It never validates a template,
generates names, checks collisions, reads files or enqueues work; the
controller calls :meth:`BatchNaming.selection` and owns all of those jobs.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QWidget,
)

__all__ = ["BatchNaming", "DEFAULT_TEMPLATE", "TEMPLATE_PRESETS"]

DEFAULT_TEMPLATE = "{index} - {title}"

# The template string itself is the displayed item text and the item data,
# so currentText() is always the value passed through verbatim. The first
# entry is the default; the others are the collection and author presets.
TEMPLATE_PRESETS = (
    "{index} - {title}",
    "{collection} - {index} - {title}",
    "{author} - {title}",
)

CONFLICT_RENAME = "rename"
CONFLICT_SKIP = "skip"


class BatchNaming(QWidget):
    """One horizontal row: enable box, editable template, conflict combo.

    Signals
    -------
    changed()
        Emitted once for a user edit (including toggling the enable box), so
        the controller can refresh its preview by reading ``selection()``.
        Construction, ``reset()`` and internal sync never emit.
    """

    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("batchNaming")
        self.setAccessibleName("批量命名")
        self.setAccessibleDescription("为整批文件统一设置命名模板与重名处理")
        self.setMinimumWidth(0)
        # Suppress signals while the controls are populated; reset() clears it.
        self._applying = True
        self._last_selection = None
        self._build()
        self.reset()

    # -- construction --------------------------------------------------
    def _build(self) -> None:
        row = QHBoxLayout(self)
        row.setObjectName("batchNamingRow")
        row.setContentsMargins(6, 4, 6, 4)
        row.setSpacing(6)
        row.setSizeConstraint(QHBoxLayout.SizeConstraint.SetNoConstraint)

        self.enabled_box = QCheckBox("批量命名")
        self.enabled_box.setObjectName("batchNamingEnabled")
        self.enabled_box.setAccessibleName("启用批量命名")
        self.enabled_box.setAccessibleDescription("勾选后整批套用相同的命名设置")
        self.enabled_box.setToolTip("勾选后对整批文件应用下面的命名设置")
        self.enabled_box.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.enabled_box.toggled.connect(self._on_enabled)
        row.addWidget(self.enabled_box)

        self.template_label = QLabel("模板")
        self.template_label.setObjectName("batchNamingTemplateLabel")
        self.template_label.setAccessibleName("命名模板")
        self.template_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.template_label.setMinimumWidth(0)
        row.addWidget(self.template_label)

        self.template = QComboBox()
        self.template.setObjectName("batchNamingTemplate")
        self.template.setAccessibleName("命名模板，可直接输入或选择预设")
        self.template.setAccessibleDescription("包含合集、序号、作者与标题的预设，也可自由输入")
        self.template.setToolTip("可直接输入；预设包含合集与作者")
        self.template.setEditable(True)
        self.template.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.template.setMinimumWidth(56)
        for template in TEMPLATE_PRESETS:
            self.template.addItem(template, template)
        self.template.setCurrentIndex(0)
        self.template_label.setBuddy(self.template)
        self.template.editTextChanged.connect(self._emit_changed)
        self.template.activated.connect(self._emit_changed)
        row.addWidget(self.template, 1)

        self.conflict_label = QLabel("重名")
        self.conflict_label.setObjectName("batchNamingConflictLabel")
        self.conflict_label.setAccessibleName("重名处理")
        self.conflict_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.conflict_label.setMinimumWidth(0)
        row.addWidget(self.conflict_label)

        self.conflict = QComboBox()
        self.conflict.setObjectName("batchNamingConflict")
        self.conflict.setAccessibleName("重名处理")
        self.conflict.setAccessibleDescription("同名文件自动改名或直接跳过")
        self.conflict.setToolTip("同名文件时自动改名或跳过")
        self.conflict.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.conflict.setMinimumWidth(64)
        self.conflict.addItem("自动改名", CONFLICT_RENAME)
        self.conflict.addItem("跳过重名", CONFLICT_SKIP)
        self.conflict.setCurrentIndex(0)
        self.conflict_label.setBuddy(self.conflict)
        self.conflict.currentIndexChanged.connect(self._emit_changed)
        row.addWidget(self.conflict)

    # -- public interface ---------------------------------------------
    def selection(self) -> tuple[str, str] | None:
        """Return ``(template, conflict)`` verbatim, or ``None`` when off.

        Both values are read straight from the widgets: the template is the
        current editable text (spaces kept) and the conflict is the combo's
        ``rename``/``skip`` data. No validation, fallback or normalisation is
        applied here.
        """
        if not self.enabled_box.isChecked():
            return None
        return (self.template.currentText(), self.conflict.currentData())

    def reset(self) -> None:
        """Restore the initial state without emitting ``changed``."""
        self._applying = True
        try:
            self.enabled_box.setChecked(False)
            self.template.setCurrentIndex(0)
            self.template.setEditText(DEFAULT_TEMPLATE)
            self.conflict.setCurrentIndex(0)
            self.template.setEnabled(False)
            self.conflict.setEnabled(False)
            self._last_selection = None
        finally:
            self._applying = False

    # -- user intent ---------------------------------------------------
    def _on_enabled(self, checked: bool) -> None:
        self.template.setEnabled(checked)
        self.conflict.setEnabled(checked)
        self._emit_changed()

    def _emit_changed(self, *_args) -> None:
        if self._applying:
            return
        current = self.selection()
        if current == self._last_selection:
            return
        self._last_selection = current
        self.changed.emit()
