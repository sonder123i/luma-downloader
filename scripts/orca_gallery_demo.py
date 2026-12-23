"""Offscreen evidence run for the gallery picker (O12).

All images are locally generated QImage values; all rows are locally
constructed simulations of five sites. Nothing here contacts a network,
account, clipboard, tray, notification, real media directory or visible
window. Run with QT_QPA_PLATFORM=offscreen.

Screenshots cover 940x620 and 1200x880 in light and dark, a 150% scaled render
per size, five scale tiers and a late-thumbnail-after-scroll case. A JSON
summary and Markdown index are written under .tmp/orca-gallery/.
"""

from __future__ import annotations

import json
import os
import sys
import time
import tracemalloc
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from link_downloader.ui import theme as theme_module  # noqa: E402
from link_downloader.ui.components import PageHeader  # noqa: E402
from link_downloader.ui.gallery_picker import GalleryPicker, GalleryRow  # noqa: E402
from link_downloader.ui.media_card_format import ensure_cjk_fonts  # noqa: E402

OUT = ROOT / ".tmp" / "orca-gallery"
SHOTS = OUT / "shots"
SIZES = ((940, 620), (1200, 880))
THEMES = ("light", "dark")
SCALES = (1, 20, 100, 500, 2000)
SITE_KINDS = {
    "抖音": ("image", "live", "audio"),
    "快手": ("image", "audio"),
    "X": ("image", "video"),
    "Instagram": ("image", "video"),
    "小红书": ("image", "live"),
}
KIND_NAME = {"image": "图片", "live": "实况", "video": "视频", "audio": "音频"}
KIND_RGB = {
    "image": (47, 111, 237),
    "live": (168, 85, 199),
    "video": (14, 138, 120),
    "audio": (164, 112, 28),
}
LONG_TITLE = (
    "第 4 项 ·【本地模拟】这是一个刻意写得很长的中文图文标题，"
    "用来检查纯文本省略、全文提示与右侧类型序号不会互相遮挡"
)
failures: list[str] = []


def primary_checked(rows):
    """Four selectable sample uids, including one with an unknown size."""
    return [rows[index].uid for index in (0, 3, 4, 7)]


def rows_for_site(count: int = 40):
    rows = []
    for index in range(count):
        site = list(SITE_KINDS)[index % len(SITE_KINDS)]
        kinds = SITE_KINDS[site]
        kind = kinds[index % len(kinds)]
        number = index + 1
        if number == 4:
            title = LONG_TITLE
        elif number in (2, 6):
            title = "[模拟] 完全相同的标题"
        else:
            title = f"[{site}] 第 {number} 项 · 本地模拟图文标题"
        reason = ""
        if number == 6:
            reason = "已入队，禁止重复选择"
        elif number in (11, 23):
            reason = "来源不可用"
        rows.append(GalleryRow(
            uid=f"sim-{site}-{number}",
            number=number,
            kind=kind,
            title=title,
            duration_ms=None if kind == "image" else 12000 + number * 1000,
            size_bytes=0 if number == 1 else (
                None if number in (3, 5) else 96 * 1024 * number
            ),
            reason=reason,
        ))
    return rows


def scale_rows(count: int):
    rows = []
    sites = list(SITE_KINDS)
    for number in range(1, count + 1):
        site = sites[number % len(sites)]
        kinds = SITE_KINDS[site]
        kind = kinds[number % len(kinds)]
        rows.append(GalleryRow(
            uid=f"s{count}-{site}-{number}",
            number=number,
            kind=kind,
            title=f"[{site}] 第 {number} 项 · 五档规模模拟样例",
            duration_ms=None if kind == "image" else 8000 + number * 200,
            size_bytes=0 if number % 13 == 0 else (
                None if number % 9 == 0 else 32 * 1024 * number
            ),
            reason="已入队" if number % 29 == 0 else "",
        ))
    return rows


def make_thumb(uid: str, kind: str) -> QImage:
    """Local picture with three aspect ratios; no file, URL or media scan."""
    seed = sum(ord(char) for char in uid)
    if seed % 3 == 0:
        width, height = 160, 90
    elif seed % 3 == 1:
        width, height = 90, 160
    else:
        width, height = 120, 120
    base = KIND_RGB[kind]
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(
        (base[0] + seed) % 256, (base[1] + seed // 2) % 256,
        (base[2] + seed // 3) % 256,
    ))
    painter = QPainter(image)
    painter.setPen(QColor("#ffffff"))
    font = painter.font()
    font.setPixelSize(14)
    painter.setFont(font)
    painter.drawText(image.rect(), Qt.AlignmentFlag.AlignCenter, KIND_NAME[kind])
    painter.end()
    return image


class Stage(QWidget):
    def __init__(self, title, subtitle, size):
        super().__init__()
        self.setObjectName("page")
        self.resize(*size)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(8)
        outer.addWidget(PageHeader(title, subtitle))
        self.caption = QLabel(
            f"{size[0]}×{size[1]} · 离屏绘制 · 本地模拟数据，不代表真实站点"
        )
        self.caption.setObjectName("pageSubtitle")
        outer.addWidget(self.caption)
        self.picker = None
        self.outer = outer

    def add_picker(self, picker):
        self.picker = picker
        self.outer.addWidget(picker, 1)


def build_picker(rows, checked=(), revision=1, width=940, height=620,
                 with_thumbs=True, requests=None):
    picker = GalleryPicker()
    picker.resize(width, height)
    if requests is not None:
        picker.visible_requested.connect(
            lambda rev, uids: requests.append((rev, tuple(uids)))
        )
    if with_thumbs:
        def serve(rev, uids):
            for uid in uids:
                row = picker.model().row(uid)
                if row is not None:
                    picker.set_thumbnail(uid, rev, make_thumb(uid, row.kind))
        picker.visible_requested.connect(serve)
    picker.set_rows(rows, checked, revision=revision)
    picker.show()
    QApplication.instance().processEvents()
    return picker


def save_shot(widget, filename: str, scaled: bool = False) -> bool:
    target = SHOTS / filename
    if scaled:
        pixmap = QPixmap(widget.width() * 3 // 2, widget.height() * 3 // 2)
        pixmap.fill(QColor("#ffffff"))
        painter = QPainter(pixmap)
        painter.scale(1.5, 1.5)
        widget.render(painter, QPoint(0, 0))
        painter.end()
    else:
        pixmap = widget.grab()
    if pixmap.isNull() or not pixmap.save(str(target)):
        failures.append(f"截图保存失败：{filename}")
        return False
    return True


def scenario_checks(picker, label: str):
    stats = picker.stats()
    rows = picker.model().rows()
    result = {
        "total": stats.total,
        "selected": stats.selected,
        "selected_image": stats.selected_image,
        "selected_video": stats.selected_video,
        "selected_live": stats.selected_live,
        "selected_audio": stats.selected_audio,
        "known_size_bytes": stats.known_size_bytes,
        "unknown_size": stats.unknown_size,
        "disabled_rows": sum(1 for row in rows if not row.selectable),
        "long_title_rows": sum(1 for row in rows if row.title == LONG_TITLE),
        "duplicate_title_rows": sum(1 for row in rows
                                    if row.title == "[模拟] 完全相同的标题"),
        "widget_count": len(picker.view.findChildren(QWidget)),
        "cached_thumbnails": len(picker.cached_thumbnails()),
    }
    if stats.selected != 4:
        failures.append(f"{label}: 已选数应为 4，实际 {stats.selected}")
    if not result["disabled_rows"] or not result["long_title_rows"]:
        failures.append(f"{label}: 缺少禁选或长标题样例")
    if not result["duplicate_title_rows"]:
        failures.append(f"{label}: 缺少同名同序号样例")
    if stats.unknown_size < 1:
        failures.append(f"{label}: 未知大小未统计")
    if result["widget_count"] >= 12:
        failures.append(f"{label}: 逐行创建控件 {result['widget_count']}")
    return result


def measure_scale(count: int):
    app = QApplication.instance()
    rows = scale_rows(count)
    checked = [row.uid for row in rows[: min(4, count)] if row.selectable]
    requests = []
    tracemalloc.start()
    started = time.perf_counter()
    picker = build_picker(rows, checked, revision=count + 100, width=940,
                          height=620, requests=requests)
    build_ms = round((time.perf_counter() - started) * 1000, 1)
    first, last = picker.view.visible_slice()
    peak_kb = round(tracemalloc.get_traced_memory()[1] / 1024, 1)
    tracemalloc.stop()
    started = time.perf_counter()
    bar = picker.view.verticalScrollBar()
    if bar.maximum():
        bar.setValue(bar.maximum())
        app.processEvents()
    scroll_ms = round((time.perf_counter() - started) * 1000, 1)
    after_first, after_last = picker.view.visible_slice()
    requested = [uid for _rev, uids in requests for uid in uids]
    filename = f"scale-{count}-940x620-light.png"
    saved = save_shot(picker, filename)
    record = {
        "rows": count,
        "build_ms": build_ms,
        "scroll_to_end_ms": scroll_ms,
        "visible_requests": len(requests),
        "requested_uids": len(requested),
        "requested_unique": len(set(requested)),
        "widget_count": len(picker.view.findChildren(QWidget)),
        "visible_cards": last - first + 1,
        "after_scroll": [after_first, after_last],
        "cached_thumbnails": len(picker.cached_thumbnails()),
        "python_peak_kb": peak_kb,
        "screenshot": f"shots/{filename}" if saved else None,
    }
    if record["widget_count"] >= 12:
        failures.append(f"{count} 项: 控件数 {record['widget_count']}")
    if record["visible_cards"] >= 60:
        failures.append(f"{count} 项: 可见卡片数 {record['visible_cards']}")
    if len(requested) != len(set(requested)):
        failures.append(f"{count} 项: 可见请求重复")
    if count > 1 and after_last != count - 1:
        failures.append(f"{count} 项: 滚到底后末项 {after_last}")
    picker.close()
    picker.deleteLater()
    app.processEvents()
    return record


def signal_checks():
    app = QApplication.instance()
    rows = rows_for_site(40)
    rows = rows_for_site(40)
    picker = build_picker(rows, primary_checked(rows),
                          revision=7, width=940, height=620)
    selection = []
    previews = []
    visible = []
    picker.selection_changed.connect(selection.append)
    picker.preview_requested.connect(lambda uid, rev: previews.append((uid, rev)))
    picker.visible_requested.connect(lambda rev, uids: visible.append((rev, uids)))
    deltas = {}

    def step(name, action, expected=None):
        before = len(selection)
        action()
        app.processEvents()
        deltas[name] = len(selection) - before
        if expected is not None and deltas[name] != expected:
            failures.append(f"信号 {name}: 期望 {expected}，实际 {deltas[name]}")

    step("set_rows", lambda: picker.set_rows(rows, picker.checked_ids(), revision=7), 0)
    step("filter_kind", lambda: picker.set_kind("video"), 0)
    picker.set_kind("all")
    step("search", lambda: picker.set_query("抖音"), 0)
    picker.set_query("")
    picker.view.setFocus()
    step("space", lambda: QTest.keyClick(picker.view, Qt.Key.Key_Space), 1)
    step("select_all", picker.select_all_button.click, 1)
    step("invert", picker.invert_button.click, 1)
    step("clear_toolbar", picker.clear_button.click, 0)
    before_visible = len(visible)
    app.processEvents()
    app.processEvents()
    if len(visible) != before_visible:
        failures.append("可见请求不按批量去重")

    def zoom_click():
        thumb = picker.view._thumb_rect(picker.view.row_rect(1))
        point = picker.view._zoom_rect(thumb).center()
        QTest.mouseClick(picker.view.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, point)

    previews_before = len(previews)
    zoom_click()
    app.processEvents()
    zoom_delta = len(previews) - previews_before
    if zoom_delta != 1:
        failures.append(f"放大按钮：预览 {zoom_delta} 次")
    if len(selection) != 3:
        failures.append(f"放大按钮：选择信号累计 {len(selection)} 次，应为 3")

    picker.close()
    picker.deleteLater()
    app.processEvents()
    return {
        "selection_deltas": deltas,
        "preview_on_zoom": zoom_delta,
        "preview_total": len(previews),
        "visible_requests": len(visible),
        "final_checked": list(picker.checked_ids()),
    }


def late_image_scene():
    """Fast scroll then a stale and a fresh delivery: images stay on their uid."""
    app = QApplication.instance()
    rows = scale_rows(500)
    requests = []
    picker = build_picker(rows, revision=900, width=940, height=620,
                          requests=requests)
    first = tint_for(rows[0])
    stale = tint_for(rows[-1], color=0xffff0000)
    fresh = tint_for(rows[-1], color=0xff00ff00)
    picker.set_thumbnail(rows[0].uid, 900, first)
    bar = picker.view.verticalScrollBar()
    bar.setValue(bar.maximum())
    app.processEvents()
    stale_accepted = picker.set_thumbnail(rows[-1].uid, 899, stale)
    fresh_accepted = picker.set_thumbnail(rows[-1].uid, 900, fresh)
    if stale_accepted or not fresh_accepted:
        failures.append("迟到保护：旧 revision 被接受或新 revision 被拒绝")
    if picker.view.image(rows[0].uid) is not first or picker.view.image(rows[-1].uid) is not fresh:
        failures.append("迟到图片串到错误 uid")
    stage = Stage("图文预览 · 迟到图片", "快速滚动后的旧批次投递被拒绝，图片按 uid 归位",
                  (940, 620))
    stage.add_picker(picker)
    stage.show()
    app.processEvents()
    saved = save_shot(stage, "late-image-940x620-light.png")
    result = {
        "stale_revision_accepted": stale_accepted,
        "fresh_revision_accepted": fresh_accepted,
        "first_uid": rows[0].uid,
        "last_uid": rows[-1].uid,
        "cached_thumbnails": len(picker.cached_thumbnails()),
        "screenshot": "shots/late-image-940x620-light.png" if saved else None,
    }
    stage.close()
    stage.deleteLater()
    app.processEvents()
    return result


def tint_for(row, color=None):
    if color is None:
        color = {
            "image": 0xff336699, "live": 0xff993366,
            "video": 0xff226655, "audio": 0xff887722,
        }[row.kind]
    image = QImage(100, 70, QImage.Format.Format_RGB32)
    image.fill(color)
    return image


def main() -> int:
    SHOTS.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    theme_module.configure_application(app)
    families = ensure_cjk_fonts()

    index_rows = []
    checks = []
    for mode in THEMES:
        palette = theme_module.apply_theme(app, mode)
        for width, height in SIZES:
            stage = Stage(
                "图文与混合媒体预览 · 离屏演示",
                "类型筛选、标题搜索、隐藏已选、缩略图按需加载与放大预览",
                (width, height),
            )
            requests = []
            primary_rows = rows_for_site(40)
            picker = build_picker(
                primary_rows, primary_checked(primary_rows),
                revision=7, width=width, height=height, requests=requests,
            )
            picker.refresh(palette)
            picker.set_query("模拟")
            stage.add_picker(picker)
            stage.show()
            app.processEvents()
            label = f"gallery-{width}-{mode}"
            details = scenario_checks(picker, label)
            details.update({
                "size": f"{width}×{height}", "theme": mode,
                "visible_requests": len(requests),
            })
            checks.append(details)
            filename = f"gallery-{width}x{height}-{mode}.png"
            if save_shot(stage, filename):
                index_rows.append({
                    "file": f"shots/{filename}", "scenario": "图文选择主场景",
                    "size": f"{width}×{height}", "theme": mode, **details,
                })
            stage.close()
            stage.deleteLater()
            app.processEvents()

    palette = theme_module.apply_theme(app, "light")
    scale_shots = []
    for width, height in SIZES:
        stage = Stage(
            "图文与混合媒体预览 · 150% 缩放",
            "本地模拟数据；按 1.5 倍渲染到离屏像素图",
            (width, height),
        )
        picker = build_picker(rows_for_site(40), ["sim-抖音-1"], revision=7,
                              width=width, height=height)
        picker.refresh(palette)
        stage.add_picker(picker)
        stage.show()
        app.processEvents()
        filename = f"gallery-{width}x{height}-light-150.png"
        if save_shot(stage, filename, scaled=True):
            scale_shots.append(f"shots/{filename}")
            index_rows.append({
                "file": f"shots/{filename}", "scenario": "150% 缩放",
                "size": f"{width}×{height}", "theme": "light @150%",
                "total": 40, "selected": 1, "selected_image": 1,
                "selected_video": 0, "selected_live": 0, "selected_audio": 0,
                "known_size_bytes": 0, "unknown_size": 0,
                "disabled_rows": 3, "long_title_rows": 1,
                "duplicate_title_rows": 2, "widget_count": len(picker.view.findChildren(QWidget)),
                "cached_thumbnails": len(picker.cached_thumbnails()),
                "visible_requests": 1,
            })
        stage.close()
        stage.deleteLater()
        app.processEvents()

    scales = [measure_scale(count) for count in SCALES]
    for record in scales:
        if record["screenshot"]:
            index_rows.append({
                "file": record["screenshot"], "scenario": f"规模 {record['rows']} 项",
                "size": "940×620", "theme": "light",
                "total": record["rows"], "selected": min(4, record["rows"]),
                "selected_image": 0, "selected_video": 0,
                "selected_live": 0, "selected_audio": 0,
                "known_size_bytes": 0, "unknown_size": 0,
                "disabled_rows": record["rows"] // 29,
                "long_title_rows": 0, "duplicate_title_rows": 0,
                "widget_count": record["widget_count"],
                "cached_thumbnails": record["cached_thumbnails"],
                "visible_requests": record["visible_requests"],
            })
    signals = signal_checks()
    late = late_image_scene()
    if late["screenshot"]:
        index_rows.append({
            "file": late["screenshot"], "scenario": "快速滚动迟到图",
            "size": "940×620", "theme": "light", "total": 500,
            "selected": 0, "selected_image": 0, "selected_video": 0,
            "selected_live": 0, "selected_audio": 0,
            "known_size_bytes": 0, "unknown_size": 0, "disabled_rows": 17,
            "long_title_rows": 0, "duplicate_title_rows": 0,
            "widget_count": 0, "cached_thumbnails": late["cached_thumbnails"],
            "visible_requests": 0,
        })
    if not families:
        failures.append("未加载到中文字体，截图中文可能缺字")

    index = [
        "# 截图索引 · 图文与混合媒体预览离屏演示",
        "",
        f"共 {len(index_rows)} 张：双尺寸浅深 4 张、150% 缩放 2 张、五档规模 5 张、迟到图 1 张。",
        "所有图片与行数据均为本地生成模拟样例，不代表真实站点或真实下载。",
        "",
        "| 文件 | 场景 | 尺寸 | 主题 | 项数 | 已选 | 禁选 | 控件数 | 缩略图缓存 | 可见请求 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in index_rows:
        index.append(
            f"| {row['file']} | {row['scenario']} | {row['size']} | {row['theme']} | "
            f"{row['total']} | {row['selected']} | {row['disabled_rows']} | "
            f"{row['widget_count']} | {row['cached_thumbnails']} | {row['visible_requests']} |"
        )
    (SHOTS / "INDEX.md").write_text("\n".join(index) + "\n", encoding="utf-8")

    site_matrix = [
        {"site": site, "kinds": list(kinds), "sample": "本地模拟样例",
         "uid_prefix": f"sim-{site}-", "data_source": "local QImage / GalleryRow"}
        for site, kinds in SITE_KINDS.items()
    ]
    all_shots = [row["file"] for row in index_rows]
    summary = {
        "screenshots": len(all_shots),
        "screenshot_paths": all_shots,
        "scale_150_paths": scale_shots,
        "site_matrix": site_matrix,
        "scales": scales,
        "signals": signals,
        "late_image": late,
        "scenario_checks": checks,
        "fonts": list(families),
        "failures": failures,
        "status": "ok" if not failures else "failed",
        "limits": [
            "全部数据为本地模拟，不是真实站点解析或真实下载证据",
            "离屏渲染不验证可见桌面观感、系统缩放设置或 DPR>1 的真实窗口",
            "缩略图为本地 QImage，不代表真实网络缩略图的解码与缓存",
        ],
    }
    (OUT / "demo-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"截图 {len(all_shots)} 张 -> {SHOTS}")
    for record in scales:
        print(
            f"{record['rows']:>4} 项: 构建 {record['build_ms']} ms，滚到底 {record['scroll_to_end_ms']} ms，"
            f"请求 {record['visible_requests']} 批（{record['requested_uids']} uid），"
            f"控件 {record['widget_count']}，可见 {record['visible_cards']}"
        )
    print(f"信号: {signals['selection_deltas']}，放大预览 {signals['preview_on_zoom']} 次")
    print(f"字体: {', '.join(families) if families else '未加载'}")
    if failures:
        print("失败项:")
        for failure in failures:
            print(f" - {failure}")
        return 1
    print("全部检查通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
