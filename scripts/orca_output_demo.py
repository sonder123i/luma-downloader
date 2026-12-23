"""Offscreen demo and evidence run for the output-options component (O16).

Produces light/dark screenshots at 900x560 and 1200x800, 150% scaled renders
for both sizes, an error state, and scroll-to-preview supplementary shots.
Every saved PNG is read back and its real pixel size is asserted. The sample
preview is derived from the sample selection (video + cover + danmaku, three
files, no disabled subtitle). All data is local: no network, account,
clipboard, real download directory or visible window.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from link_downloader.ui import theme as theme_module  # noqa: E402
from link_downloader.ui.components import PageHeader  # noqa: E402
from link_downloader.ui.media_card_format import ensure_cjk_fonts  # noqa: E402
from link_downloader.ui.output_options import (  # noqa: E402
    OutputChoice,
    OutputOptions,
    OutputPreview,
    Resource,
)

OUT = ROOT / ".tmp" / "orca-output"
SHOTS = OUT / "shots"
SIZES = ((900, 560), (1200, 800))
THEMES = ("light", "dark")

SAMPLE_RESOURCES = [
    Resource("video", "完整视频（1080P · MP4）"),
    Resource("audio", "仅音频（MP3）"),
    Resource("cover", "封面"),
    Resource("subtitle", "字幕", "本条视频没有可用字幕"),
    Resource("danmaku", "弹幕"),
    Resource("clip", "视频片段", "片段时间需在主页面设置"),
]
# The sample selection: video primary, cover + danmaku extras. Subtitle has a
# reason and is disabled, so it must never appear in the preview files.
SAMPLE_EXTRAS = ("cover", "danmaku")
STEM = "UP主名字 - 这是一个用于演示的中文视频标题"

failures: list[str] = []


class Stage(QWidget):
    """Fixed-size window; a QScrollArea keeps the real viewport at that size."""

    def __init__(self, size, title, subtitle):
        super().__init__()
        self.setObjectName("page")
        self.resize(*size)
        self.setFixedSize(*size)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(8)
        outer.addWidget(PageHeader(title, subtitle))
        self.caption = QLabel(f"{size[0]}×{size[1]} · 离屏绘制 · 本地模拟数据，不代表真实下载")
        self.caption.setObjectName("pageSubtitle")
        outer.addWidget(self.caption)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("pageScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.inner = QWidget()
        self.inner_layout = QVBoxLayout(self.inner)
        self.inner_layout.setContentsMargins(0, 0, 4, 0)
        self.inner_layout.setSpacing(8)
        self.scroll.setWidget(self.inner)
        outer.addWidget(self.scroll, 1)
        self.options = None

    def mount(self, options):
        self.options = options
        self.inner_layout.addWidget(options, 1)
        self.inner_layout.addStretch(1)

    def scroll_to_preview(self):
        bar = self.scroll.verticalScrollBar()
        bar.setValue(bar.maximum())
        QApplication.instance().processEvents()
        return bar.value() == bar.maximum() and bar.maximum() > 0


def build_options(choice_value, preview, revision=1):
    options = OutputOptions()
    options.set_options(SAMPLE_RESOURCES, choice_value, revision)
    if preview is not None:
        accepted = options.set_preview(revision, options.choice(), preview)
        if not accepted:
            failures.append("预览被拒绝：revision 或 choice 不匹配")
    options.show()
    QApplication.instance().processEvents()
    return options


def save_shot(widget, filename, scaled=False, expected=None):
    """Save a shot, then read it back and assert its real pixel dimensions."""
    target = SHOTS / filename
    if scaled:
        pixmap = QPixmap(widget.width() * 3 // 2, widget.height() * 3 // 2)
        pixmap.fill(QColor("#f4f6fa"))
        painter = QPainter(pixmap)
        painter.scale(1.5, 1.5)
        widget.render(painter, QPoint(0, 0))
        painter.end()
    else:
        pixmap = widget.grab()
    if pixmap.isNull() or not pixmap.save(str(target)):
        failures.append(f"截图保存失败：{filename}")
        return False
    saved = QImage(str(target))
    if saved.isNull():
        failures.append(f"截图无法读回：{filename}")
        return False
    actual = (saved.width(), saved.height())
    if expected is not None and actual != expected:
        failures.append(f"截图实际像素 {actual} 与期望 {expected} 不符：{filename}")
        return False
    return True


def base_choice():
    return OutputChoice("video", SAMPLE_EXTRAS, "{author} - {title}", "rename")


def sample_files(stem=STEM):
    """Three files matching video + cover + danmaku; no subtitle extension."""
    return (f"{stem}.mp4", f"{stem}.jpg", f"{stem}.xml")


def base_preview():
    return OutputPreview(
        "D:\\视频下载\\收藏合集",
        sample_files(),
        3,
        786432000,
        53687091200,
    )


def error_preview():
    long_stem = "这是一个刻意写得很长的中文文件名用于检查文字裁切与横向滚动是否完整显示"
    return OutputPreview(
        "D:\\视频下载\\合集名称超长目录示例\\第二层子目录\\第三层子目录",
        sample_files(long_stem),
        3,
        1536,
        512,
        warning="可用空间不足，请更换目录",
        error="预览失败：目标目录不可写（本地模拟错误态）",
    )


def preview_visible_in_viewport(stage, options):
    """True when the names preview sits fully inside the scroll viewport."""
    viewport = stage.scroll.viewport()
    top = options.names_view.mapTo(viewport, QPoint(0, 0))
    return top.y() >= 0 and top.y() + options.names_view.height() <= viewport.height()


def preview_matches_choice(options, preview):
    """Check the sample only claims files the selection can actually produce."""
    names = tuple(preview.names)
    lower = tuple(name.lower() for name in names)
    return {
        "count": preview.count,
        "names_count": len(names),
        "has_video": any(name.endswith(".mp4") for name in lower),
        "has_cover": any(name.endswith(".jpg") for name in lower),
        "has_danmaku_xml": any(name.endswith(".xml") for name in lower),
        "has_subtitle_file": any(
            name.endswith((".ass", ".srt", ".vtt")) for name in lower
        ),
        "subtitle_selected": "subtitle" in options.choice().extras,
    }


def scenario_checks(stage, options, preview, scrolled):
    choice_value = options.choice()
    names_lines = options.names_view.toPlainText().splitlines()
    match = preview_matches_choice(options, preview)
    return {
        "primary": choice_value.primary,
        "extras": list(choice_value.extras),
        "template": choice_value.template,
        "conflict": choice_value.conflict,
        "primary_widgets": len(options.primary_buttons),
        "extra_widgets": len(options.extra_buttons),
        "disabled_primary": sum(
            1 for rb in options.primary_buttons.values() if not rb.isEnabled()
        ),
        "error_text": options.error_label.text(),
        "names_shown": len(names_lines),
        "directory_has_tooltip": bool(options.directory_edit.toolTip()),
        "scrollable": stage.scroll.verticalScrollBar().maximum() > 0,
        "keyboard_focusable": all(
            rb.focusPolicy() != Qt.FocusPolicy.NoFocus
            for rb in options.primary_buttons.values()
        ),
        "preview_match": match,
        "scrolled_to_preview": scrolled,
        "preview_reachable": preview_visible_in_viewport(stage, options) if scrolled else None,
    }


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    theme_module.configure_application(app)
    families = ensure_cjk_fonts()

    index_rows: list[dict] = []
    checks: list[dict] = []

    def emit(size, mode, scaled, error, filename, scroll=False):
        palette = theme_module.apply_theme(app, mode)
        stage = Stage(
            size,
            "下载前确认 · 输出选项",
            "完整视频、附加文件、命名模板与成品预览（模拟数据）",
        )
        preview = error_preview() if error else base_preview()
        options = build_options(base_choice(), preview)
        options.refresh(palette)
        stage.mount(options)
        stage.show()
        app.processEvents()
        scrolled = stage.scroll_to_preview() if (scroll or error) else False
        details = scenario_checks(stage, options, preview, scrolled)
        details.update({
            "size": f"{size[0]}×{size[1]}",
            "theme": mode,
            "scaled": scaled,
            "error_state": error,
        })
        checks.append(details)
        factor = 3 / 2 if scaled else 1
        expected = (int(size[0] * factor), int(size[1] * factor))
        if save_shot(stage, filename, scaled=scaled, expected=expected):
            index_rows.append({"file": f"shots/{filename}", **details})
        stage.close()
        stage.deleteLater()
        app.processEvents()

    for mode in THEMES:
        for width, height in SIZES:
            size_label = f"{width}x{height}"
            emit((width, height), mode, False, False, f"output-{size_label}-{mode}.png")

    # 150% scaled renders for both sizes.
    emit(SIZES[0], "light", True, False, "output-900x560-light-150.png")
    emit(SIZES[1], "light", True, False, "output-1200x800-light-150.png")

    # Error state at both themes/sizes; one 150% error shot.
    emit(SIZES[0], "light", False, True, "output-900x560-light-error.png")
    emit(SIZES[1], "dark", False, True, "output-1200x800-dark-error.png")
    emit(SIZES[0], "light", True, True, "output-900x560-light-error-150.png")

    # Supplementary shots scrolled to the preview, proving main actions and
    # the preview stay reachable inside the fixed viewport.
    emit(SIZES[0], "dark", False, False, "output-900x560-dark-preview.png", scroll=True)
    emit(SIZES[1], "light", False, False, "output-1200x800-light-preview.png", scroll=True)

    if not families:
        failures.append("未加载到中文字体，截图中文可能缺字")
    for details in checks:
        label = details["file"] if "file" in details else details["size"]
        if details["primary_widgets"] != 6 or details["extra_widgets"] != 3:
            failures.append("输出控件数量异常")
        if not details["disabled_primary"]:
            failures.append("演示缺少禁选项样例")
        if details["names_shown"] > 3:
            failures.append("预览名称超过三条")
        if not details["directory_has_tooltip"]:
            failures.append("目录缺少全文提示")
        if not details["keyboard_focusable"]:
            failures.append("主输出不可键盘聚焦")
        if details["error_state"] and not details["error_text"]:
            failures.append("错误态截图缺少错误信息")
        if details["scrolled_to_preview"] and not details["preview_reachable"]:
            failures.append(f"{label}: 滚到底后预览仍不可达")
        match = details["preview_match"]
        if match["count"] != 3 or match["names_count"] != 3:
            failures.append(f"{label}: 预览计数与名称数不是 3")
        if not (match["has_video"] and match["has_cover"] and match["has_danmaku_xml"]):
            failures.append(f"{label}: 预览文件与视频+封面+弹幕选择不匹配")
        if match["has_subtitle_file"] and not match["subtitle_selected"]:
            failures.append(f"{label}: 禁用字幕仍出现在预览中")

    index = [
        "# 截图索引 · 输出选项离屏演示",
        "",
        f"共 {len(index_rows)} 张：双尺寸浅深 4 张、150% 缩放 2 张、错误态 3 张、滚到预览补图 2 张。",
        "每张 PNG 均读回断言实际像素；示例预览按 video+cover+danmaku（弹幕 xml、无字幕、计数 3）匹配。",
        "",
        "| 文件 | 尺寸 | 主题 | 150% | 错误态 | 滚到预览 | 预览可达 | 主输出 | 可滚动 | 名称数 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in index_rows:
        reachable = row["preview_reachable"]
        index.append(
            f"| {row['file']} | {row['size']} | {row['theme']} | "
            f"{'是' if row['scaled'] else '否'} | "
            f"{'是' if row['error_state'] else '否'} | "
            f"{'是' if row['scrolled_to_preview'] else '否'} | "
            f"{'是' if reachable else ('否' if reachable is False else '-')} | "
            f"{row['primary']} | "
            f"{'是' if row['scrollable'] else '否'} | {row['names_shown']} |"
        )
    (SHOTS / "INDEX.md").write_text("\n".join(index) + "\n", encoding="utf-8")

    summary = {
        "screenshots": len(index_rows),
        "screenshot_paths": [row["file"] for row in index_rows],
        "pixel_assertions": "all PNGs read back and matched expected dimensions",
        "checks": checks,
        "fonts": list(families),
        "failures": failures,
        "status": "ok" if not failures else "failed",
    }
    (OUT / "demo-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"截图 {len(index_rows)} 张 -> {SHOTS}")
    for row in index_rows:
        print(f" - {row['file']}")
    if failures:
        print("失败项:")
        for failure in failures:
            print(f" - {failure}")
        return 1
    print("全部检查通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
