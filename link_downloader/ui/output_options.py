"""Download-output selection and final-name preview widget (O13-O16).

The widget renders resource availability, the user's primary/extras/template/
conflict choice and a core-produced preview. It only reports intent through
``changed`` and ``browse_requested``; it never probes resources, cleans file
names, reads the disk, decides conflicts, generates final names or downloads.
All of those belong to the core.

The public data objects live in :mod:`output_options_model` and are re-exported
here so callers can import everything from this module.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import theme as theme_module
from .output_options_model import (
    CONFLICTS,
    CONFLICT_RENAME,
    CONFLICT_SKIP,
    EXTRA_KEYS,
    PRIMARY_KEYS,
    TEMPLATE_FIELDS,
    TEMPLATES,
    OutputChoice,
    OutputPreview,
    Resource,
    available_keys,
    display_size,
    empty_choice,
    normalize_choice,
    space_warning,
)

__all__ = ["OutputOptions", "Resource", "OutputChoice", "OutputPreview"]

_DEFAULT_LABELS = {
    "video": "完整视频",
    "audio": "仅音频",
    "cover": "封面",
    "subtitle": "字幕",
    "danmaku": "弹幕",
    "clip": "视频片段",
}
_EXTRA_LABELS = {
    "cover": "附带封面",
    "subtitle": "附带字幕",
    "danmaku": "附带弹幕",
}


class OutputOptions(QWidget):
    """Independent output-options component driven entirely by the core.

    Signals
    -------
    changed(revision, OutputChoice)
        Emitted exactly once per valid user modification, carrying the current
        revision and the new choice. Programmatic ``set_options`` never emits.
    browse_requested(revision)
        Request that the core open its own directory picker. The core then
        increments the revision and supplies a fresh preview.
    """

    changed = Signal(int, object)
    browse_requested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("outputOptions")
        self.setAccessibleName("下载输出选项")
        self._palette = theme_module.LIGHT
        self._resources: tuple[Resource, ...] = ()
        self._choice = empty_choice(())
        self._revision = 0
        self._preview: OutputPreview | None = None
        self._applying = False
        self._detail_visible = False
        self._build()

    # -- construction --------------------------------------------------
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)

        outer.addWidget(self._build_selection())
        outer.addWidget(self._build_naming())
        outer.addWidget(self._build_preview())

        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setObjectName("outputDetail")
        self.detail.setAccessibleName("完整目录与名称预览")
        self.detail.setToolTip("完整显示目录与所有示例名称")
        self.detail.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.detail.setMaximumHeight(110)
        self.detail.hide()
        outer.addWidget(self.detail)

        self.detail_button = QToolButton()
        self.detail_button.setText("查看全文")
        self.detail_button.setObjectName("ghost")
        self.detail_button.setToolTip("展开或收起完整目录与名称")
        self.detail_button.setAccessibleName("查看全文")
        self.detail_button.clicked.connect(self._toggle_detail)
        outer.addWidget(self.detail_button, alignment=Qt.AlignmentFlag.AlignLeft)

        outer.addStretch(1)

    def _build_selection(self) -> QGroupBox:
        box = QGroupBox("输出内容")
        box.setObjectName("card")
        box.setAccessibleName("输出内容")
        layout = QVBoxLayout(box)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(6)

        self.primary_group = QButtonGroup(box)
        self.primary_group.setExclusive(True)
        self.primary_group.idClicked.connect(self._on_primary)
        self.primary_buttons: dict[str, QRadioButton] = {}
        for index, key in enumerate(PRIMARY_KEYS):
            radio = QRadioButton(_DEFAULT_LABELS[key])
            radio.setObjectName("outputPrimary")
            radio.setProperty("outputKey", key)
            radio.setAccessibleName(_DEFAULT_LABELS[key])
            radio.toggled.connect(lambda checked, k=key: self._on_primary_toggle(k, checked))
            self.primary_group.addButton(radio, index)
            self.primary_buttons[key] = radio
            layout.addWidget(radio)

        extras = QHBoxLayout()
        extras.setSpacing(10)
        self.extra_buttons: dict[str, QCheckBox] = {}
        for key in EXTRA_KEYS:
            check = QCheckBox(_EXTRA_LABELS[key])
            check.setObjectName("outputExtra")
            check.setProperty("outputKey", key)
            check.setToolTip("仅在选择完整视频时可用")
            check.setAccessibleName(_EXTRA_LABELS[key])
            check.toggled.connect(lambda checked, k=key: self._on_extra(k, checked))
            self.extra_buttons[key] = check
            extras.addWidget(check)
        extras.addStretch(1)
        layout.addLayout(extras)

        self.reason_label = QLabel("")
        self.reason_label.setObjectName("hint")
        self.reason_label.setWordWrap(True)
        self.reason_label.setAccessibleName("不可用原因")
        layout.addWidget(self.reason_label)
        return box

    def _build_naming(self) -> QGroupBox:
        box = QGroupBox("成品命名")
        box.setObjectName("card")
        box.setAccessibleName("成品命名")
        form = QFormLayout(box)
        form.setContentsMargins(12, 12, 12, 10)
        form.setSpacing(6)

        self.preset_combo = QComboBox()
        self.preset_combo.setObjectName("outputPreset")
        self.preset_combo.setAccessibleName("命名模板预设")
        for template, label in TEMPLATES:
            self.preset_combo.addItem(label, template)
        self.preset_combo.addItem("自定义", "")
        self.preset_combo.currentIndexChanged.connect(self._on_preset)
        form.addRow(QLabel("预设"), self.preset_combo)

        template_row = QHBoxLayout()
        self.template_edit = QLineEdit()
        self.template_edit.setObjectName("outputTemplate")
        self.template_edit.setAccessibleName("自定义命名模板")
        self.template_edit.setToolTip("可自由编辑，下方按钮可插入字段")
        self.template_edit.textChanged.connect(self._on_template_text)
        template_row.addWidget(self.template_edit, 1)
        for field in TEMPLATE_FIELDS:
            button = QToolButton()
            button.setText("{" + field + "}")
            button.setObjectName("ghost")
            button.setToolTip(f"插入字段 {field}")
            button.setAccessibleName(f"插入字段 {field}")
            button.clicked.connect(lambda _checked=False, f=field: self._insert_field(f))
            template_row.addWidget(button)
        form.addRow(QLabel("模板"), template_row)

        self.conflict_combo = QComboBox()
        self.conflict_combo.setObjectName("outputConflict")
        self.conflict_combo.setAccessibleName("重名处理")
        self.conflict_combo.addItem("自动改名", CONFLICT_RENAME)
        self.conflict_combo.addItem("跳过重名", CONFLICT_SKIP)
        self.conflict_combo.currentIndexChanged.connect(self._on_conflict)
        form.addRow(QLabel("重名"), self.conflict_combo)
        return box

    def _build_preview(self) -> QGroupBox:
        box = QGroupBox("成品预览")
        box.setObjectName("card")
        box.setAccessibleName("成品预览")
        layout = QVBoxLayout(box)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(6)

        dir_row = QHBoxLayout()
        self.directory_edit = QLineEdit()
        self.directory_edit.setReadOnly(True)
        self.directory_edit.setObjectName("filePath")
        self.directory_edit.setAccessibleName("保存目录")
        self.directory_edit.setPlaceholderText("等待预览")
        dir_row.addWidget(self.directory_edit, 1)
        self.browse_button = QPushButton("选择目录")
        self.browse_button.setObjectName("ghost")
        self.browse_button.setAccessibleName("选择保存目录")
        self.browse_button.setToolTip("由外部选择保存目录")
        self.browse_button.clicked.connect(self._on_browse)
        dir_row.addWidget(self.browse_button)
        layout.addLayout(dir_row)

        self.count_label = QLabel("共 0 个文件")
        self.count_label.setObjectName("badge")
        self.count_label.setAccessibleName("文件总数")
        layout.addWidget(self.count_label)

        self.names_view = QPlainTextEdit()
        self.names_view.setReadOnly(True)
        self.names_view.setObjectName("outputNames")
        self.names_view.setAccessibleName("示例文件名称")
        self.names_view.setMaximumHeight(74)
        self.names_view.setPlaceholderText("等待预览")
        layout.addWidget(self.names_view)

        self.bytes_label = QLabel("预计大小未知 · 可用空间未知")
        self.bytes_label.setObjectName("hint")
        self.bytes_label.setWordWrap(True)
        self.bytes_label.setAccessibleName("大小与空间")
        layout.addWidget(self.bytes_label)

        self.warning_label = QLabel("")
        self.warning_label.setObjectName("status")
        self.warning_label.setProperty("state", "warning")
        self.warning_label.setWordWrap(True)
        self.warning_label.setAccessibleName("空间警告")
        layout.addWidget(self.warning_label)

        self.error_label = QLabel("")
        self.error_label.setObjectName("status")
        self.error_label.setProperty("state", "error")
        self.error_label.setWordWrap(True)
        self.error_label.setAccessibleName("预览错误")
        layout.addWidget(self.error_label)
        return box

    # -- public interface ---------------------------------------------
    def set_options(self, resources, choice, revision) -> None:
        """Apply a new batch without emitting ``changed`` and clear the preview."""
        resources = tuple(resources)
        normalized = normalize_choice(resources, choice)
        self._resources = resources
        self._choice = normalized
        self._revision = int(revision)
        self._preview = None

        self._applying = True
        try:
            self._render_resources(resources)
            self._render_choice(normalized)
            self._render_reason(resources)
            self._sync_extra_enabled()
            self._clear_preview()
        finally:
            self._applying = False

    def choice(self) -> OutputChoice:
        """Return the current :class:`OutputChoice` (a frozen value)."""
        return self._choice

    def set_preview(self, revision, choice, preview) -> bool:
        """Render a core preview only for the current revision and choice.

        Returns ``False`` for stale or out-of-order results (batch changed or
        the user edited the choice after the preview was requested).
        """
        if int(revision) != self._revision or choice != self._choice:
            return False
        self._preview = preview
        self._render_preview(preview)
        return True

    def refresh(self, palette) -> None:
        """Re-apply theme tokens after a light/dark switch."""
        self._palette = palette
        self.style().unpolish(self)
        self.style().polish(self)
        for label in (self.reason_label, self.bytes_label, self.warning_label, self.error_label):
            self.style().unpolish(label)
            self.style().polish(label)
        self._render_preview(self._preview) if self._preview else self._clear_preview()

    # -- rendering -----------------------------------------------------
    def _render_resources(self, resources) -> None:
        labels = {r.key: r.label for r in resources}
        states = {r.key: r.reason for r in resources}
        present = set(labels)
        for key in PRIMARY_KEYS:
            radio = self.primary_buttons[key]
            reason = states.get(key, "")
            if key not in present and not reason:
                reason = "当前资源无此项"
            radio.setText(labels.get(key, _DEFAULT_LABELS[key]))
            radio.setEnabled(not reason)
            radio.setToolTip(reason or f"选择{labels.get(key, _DEFAULT_LABELS[key])}")
            radio.setAccessibleDescription(reason or "可选")

        available = set(available_keys(resources))
        for key in EXTRA_KEYS:
            check = self.extra_buttons[key]
            reason = states.get(key, "")
            if key not in present and not reason:
                reason = "当前资源无此项"
            check.setEnabled(key in available and not reason)
            check.setToolTip(reason or "仅在选择完整视频时可用")

    def _sync_extra_enabled(self) -> None:
        """Extras are only enabled next to an available video primary."""
        available = set(available_keys(self._resources))
        states = {r.key: r.reason for r in self._resources}
        video_selected = self.primary_buttons["video"].isChecked() and "video" in available
        for key, check in self.extra_buttons.items():
            check.setEnabled(video_selected and key in available and not states.get(key, ""))

    def _render_choice(self, choice: OutputChoice) -> None:
        radio = self.primary_buttons.get(choice.primary)
        if radio is not None:
            radio.setChecked(True)
        for key, check in self.extra_buttons.items():
            check.setChecked(key in choice.extras)

        index = self.preset_combo.findData(choice.template)
        if index < 0:
            index = self.preset_combo.count() - 1  # custom
        self.preset_combo.setCurrentIndex(index)
        if self.template_edit.text() != choice.template:
            self.template_edit.setText(choice.template)

        conflict_index = self.conflict_combo.findData(
            choice.conflict if choice.conflict in CONFLICTS else CONFLICT_RENAME
        )
        self.conflict_combo.setCurrentIndex(max(0, conflict_index))

    def _render_reason(self, resources) -> None:
        reasons = [
            f"{r.label or _DEFAULT_LABELS.get(r.key, r.key)}：{r.reason}"
            for r in resources
            if r.reason or r.key not in PRIMARY_KEYS
        ]
        self.reason_label.setText("不可用：" + "；".join(reasons) if reasons else "")

    def _clear_preview(self) -> None:
        self.directory_edit.clear()
        self.count_label.setText("共 0 个文件")
        self.names_view.clear()
        self.bytes_label.setText("预计大小未知 · 可用空间未知")
        self.warning_label.clear()
        self.error_label.clear()
        self.detail.clear()
        self.directory_edit.setToolTip("")

    def _render_preview(self, preview: OutputPreview) -> None:
        self.directory_edit.setText(preview.directory)
        self.directory_edit.setToolTip(preview.directory)
        self.directory_edit.setCursorPosition(0)
        self.count_label.setText(f"共 {preview.count} 个文件")
        self.names_view.setPlainText("\n".join(preview.names[:3]))
        self.bytes_label.setText(
            f"预计大小 {display_size(preview.required_bytes)} · "
            f"可用空间 {display_size(preview.free_bytes)}"
        )
        self.warning_label.setText(preview.warning or space_warning(preview))
        self.error_label.setText(preview.error)
        self.detail.setPlainText(
            "目录：" + preview.directory + "\n" + "\n".join(preview.names)
        )

    def _toggle_detail(self) -> None:
        self._detail_visible = not self._detail_visible
        self.detail.setVisible(self._detail_visible)
        self.detail_button.setText("收起全文" if self._detail_visible else "查看全文")

    # -- user intent ---------------------------------------------------
    def _current_from_ui(self) -> OutputChoice:
        primary = ""
        for key, radio in self.primary_buttons.items():
            if radio.isChecked() and key in set(available_keys(self._resources)):
                primary = key
                break
        extras = tuple(key for key in EXTRA_KEYS if self.extra_buttons[key].isChecked())
        conflict = self.conflict_combo.currentData()
        return normalize_choice(
            self._resources,
            OutputChoice(primary, extras, self.template_edit.text(), conflict),
        )

    def _emit_if_changed(self) -> None:
        if self._applying:
            return
        candidate = self._current_from_ui()
        if candidate == self._choice:
            return
        self._choice = candidate
        self.changed.emit(self._revision, candidate)

    def _on_primary_toggle(self, key: str, checked: bool) -> None:
        if self._applying or not checked:
            return
        if key not in available_keys(self._resources):
            return
        # Switching the primary output clears extras that no longer apply.
        self._applying = True
        try:
            if key != "video":
                for check in self.extra_buttons.values():
                    check.setChecked(False)
            self._sync_extra_enabled()
        finally:
            self._applying = False
        self._emit_if_changed()

    def _on_primary(self, _button_id: int) -> None:
        return  # toggled handler already emits once

    def _on_extra(self, _key: str, _checked: bool) -> None:
        if self._applying:
            return
        if self._choice.primary != "video":
            self._applying = True
            try:
                for check in self.extra_buttons.values():
                    check.setChecked(False)
            finally:
                self._applying = False
            return
        self._emit_if_changed()

    def _on_preset(self, _index: int) -> None:
        if self._applying:
            return
        template = self.preset_combo.currentData()
        if not isinstance(template, str):
            return
        # textChanged emits the single changed signal for this edit.
        self.template_edit.setText(template)

    def _on_template_text(self, _text: str) -> None:
        if self._applying:
            return
        self._applying = True
        try:
            index = self.preset_combo.findData(self.template_edit.text())
            self.preset_combo.setCurrentIndex(index if index >= 0 else self.preset_combo.count() - 1)
        finally:
            self._applying = False
        self._emit_if_changed()

    def _on_conflict(self, _index: int) -> None:
        self._emit_if_changed()

    def _insert_field(self, field: str) -> None:
        self.template_edit.insert("{" + field + "}")
        self.template_edit.setFocus()
        # textChanged emits the single changed signal for this insertion.

    def _on_browse(self) -> None:
        self.browse_requested.emit(self._revision)
