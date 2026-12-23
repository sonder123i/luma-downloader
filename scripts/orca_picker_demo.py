"""Offscreen demo and evidence run for the episode picker.

Four screenshots cover 940x620 / 1200x880 in light and dark. Five additional
screenshots cover the 1/20/100/500/2000 row scales at 940x620 light. All data is
generated locally: no network, account, tray, notification, clipboard or real
window is used.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from link_downloader.ui import theme as theme_module  # noqa: E402
from link_downloader.ui.components import PageHeader  # noqa: E402
from link_downloader.ui.episode_picker import EpisodePicker, EpisodeRow  # noqa: E402
from link_downloader.ui.media_card_format import ensure_cjk_fonts  # noqa: E402

OUT = ROOT / ".tmp" / "orca-picker"
SHOTS = OUT / "shots"
SIZES = ((940, 620), (1200, 880))
THEMES = ("light", "dark")
SCALES = (1, 20, 100, 500, 2000)

LONG_TITLE = (
    "第 4 集 · 【4K 修复】这是一个刻意写得很长的中文剧集标题，"
    "用于检查纯文本省略、全文提示与右侧时长大小不会互相遮挡"
)

failures: list[str] = []


def primary_rows(count: int = 100) -> list[EpisodeRow]:
    rows = []
    for index in range(count):
        number = index + 1
        if number == 2:
            title = "合集 · 重复标题"
        elif number == 3:
            title = "合集 · 重复标题"
        elif number == 4:
            title = LONG_TITLE
        else:
            title = f"第 {number} 集 · 中文剧情标题与花絮"
        reason = ""
        if number == 3:
            reason = "需要大会员"
        elif number in (7, 23, 51):
            reason = "地区限制，无法下载"
        rows.append(EpisodeRow(
            uid=f"p{number}",
            number=number,
            title=title,
            duration_ms=None if number in (1, 5, 11) else 60000 + number * 1000,
            size_bytes=0 if number == 1 else (
                None if number in (5, 12) else 1024 * 1024 * number
            ),
            reason=reason,
        ))
    return rows


def scale_rows(count: int) -> list[EpisodeRow]:
    rows = []
    for number in range(1, count + 1):
        rows.append(EpisodeRow(
            uid=f"s{count}-{number}",
            number=number,
            title=f"第 {number} 集 · 五档规模中文样例",
            duration_ms=None if number % 7 == 0 else 30000 + number * 1000,
            size_bytes=0 if number % 11 == 0 else (
                None if number % 5 == 0 else 512 * 1024 * number
            ),
            reason="已下架" if number % 31 == 0 else "",
        ))
    return rows


class Stage(QWidget):
    def __init__(self, title, subtitle, size):
        super().__init__()
        self.setObjectName("page")
        self.resize(*size)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 14)
        outer.setSpacing(10)
        outer.addWidget(PageHeader(title, subtitle))
        self.caption = QLabel(
            f"{size[0]}×{size[1]} · 离屏绘制 · 本地样例数据，不代表真实站点"
        )
        self.caption.setObjectName("pageSubtitle")
        outer.addWidget(self.caption)
        self.picker = None
        self.outer = outer

    def add_picker(self, picker):
        self.picker = picker
        self.outer.addWidget(picker, 1)


def build_picker(rows, checked=(), width=880, height=560):
    picker = EpisodePicker()
    picker.resize(width, height)
    picker.set_rows(rows, checked)
    picker.show()
    QApplication.instance().processEvents()
    return picker


def save_shot(widget, filename: str) -> bool:
    target = SHOTS / filename
    pixmap = widget.grab()
    if pixmap.isNull() or not pixmap.save(str(target)):
        failures.append(f"截图保存失败：{filename}")
        return False
    return True


def scenario_checks(picker, label: str) -> dict:
    stats = picker.stats()
    rows = picker.model().rows()
    result = {
        "total": stats.total,
        "selected": stats.selected,
        "filtered": stats.filtered,
        "hidden_selected": stats.hidden_selected,
        "known_size_bytes": stats.known_size_bytes,
        "unknown_size": stats.unknown_size,
        "disabled_rows": sum(1 for row in rows if not row.selectable),
        "duplicate_title_rows": sum(1 for row in rows if row.title == "合集 · 重复标题"),
        "long_title_rows": sum(1 for row in rows if row.title == LONG_TITLE),
        "row_widgets": len(picker.view.findChildren(QWidget)),
        "visible_rows": picker.view.visible_slice()[1] - picker.view.visible_slice()[0] + 1,
    }
    if stats.hidden_selected < 1:
        failures.append(f"{label}: 隐藏已选数未展示")
    if stats.unknown_size < 1:
        failures.append(f"{label}: 未知大小项未统计")
    if not result["disabled_rows"] or not result["duplicate_title_rows"]:
        failures.append(f"{label}: 缺少禁选或重复标题样例")
    if not result["long_title_rows"]:
        failures.append(f"{label}: 缺少长标题样例")
    if result["row_widgets"] > 10:
        failures.append(f"{label}: 每行创建 QWidget，数量 {result['row_widgets']}")
    return result


def measure_scale(count: int) -> dict:
    app = QApplication.instance()
    rows = scale_rows(count)
    checked = [row.uid for row in rows[: min(5, count)]]
    started = time.perf_counter()
    picker = build_picker(rows, checked, 940, 620)
    build_ms = round((time.perf_counter() - started) * 1000, 1)
    first, last = picker.view.visible_slice()
    summary = picker.summary.text()
    started = time.perf_counter()
    bar = picker.view.verticalScrollBar()
    if bar.maximum():
        bar.setValue(bar.maximum())
        app.processEvents()
    scroll_ms = round((time.perf_counter() - started) * 1000, 1)
    after_first, after_last = picker.view.visible_slice()
    filename = f"scale-{count}-940x620-light.png"
    saved = save_shot(picker, filename)
    record = {
        "rows": count,
        "build_ms": build_ms,
        "scroll_to_end_ms": scroll_ms,
        "widget_count": len(picker.view.findChildren(QWidget)),
        "visible_rows": last - first + 1,
        "first_visible": first,
        "last_visible": last,
        "after_scroll": [after_first, after_last],
        "selected": len(picker.checked_ids()),
        "zero_bytes_shown": "已知大小 0 B" in summary if count == 1 else None,
        "screenshot": f"shots/{filename}" if saved else None,
    }
    if record["widget_count"] > 10:
        failures.append(f"{count} 行: QWidget 数量 {record['widget_count']}")
    if last - first + 1 >= 40:
        failures.append(f"{count} 行: 可见行数 {last - first + 1} 过多")
    if after_last != count - 1 and count > 1:
        failures.append(f"{count} 行: 滚到底后末行 {after_last}")
    picker.close()
    picker.deleteLater()
    app.processEvents()
    return record


def signal_checks() -> dict:
    app = QApplication.instance()
    rows = primary_rows(40)
    initial = [rows[0].uid, rows[1].uid, rows[3].uid, rows[4].uid]
    picker = build_picker(rows, initial, 880, 560)
    seen: list[tuple[str, ...]] = []
    picker.selection_changed.connect(lambda value: seen.append(tuple(value)))
    deltas: dict[str, int] = {}

    def step(name, action, expected_max=None, expected=None):
        before = len(seen)
        action()
        app.processEvents()
        delta = len(seen) - before
        deltas[name] = delta
        if expected is not None and delta != expected:
            failures.append(f"信号 {name}: 期望 {expected} 次，实际 {delta} 次")
        if expected_max is not None and delta > expected_max:
            failures.append(f"信号 {name}: 批量操作发出 {delta} 次，超过 {expected_max}")

    step("set_rows_empty_signal", lambda: picker.set_rows(rows, initial),
         expected=0)
    step("filter_switch", lambda: picker.set_query("第 "), expected=0)
    step("filter_clear", lambda: picker.set_query(""), expected=0)
    step("filter_reapply", lambda: picker.set_query("第 "), expected=0)
    picker.view.setFocus()

    def press_space():
        QTest.keyClick(picker.view, Qt.Key.Key_Space)

    step("space_toggle", press_space, expected=1)

    def click_row():
        filtered = picker.model().filtered_rows()
        index = next(
            i for i in range(1, min(12, len(filtered)))
            if filtered[i].selectable and not picker.model().is_checked(filtered[i].uid)
        )
        rect = picker.view.row_rect(index)
        QTest.mouseClick(
            picker.view.viewport(), Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier, rect.center(),
        )

    step("mouse_toggle", click_row, expected=1)
    step("select_all_filtered", picker.select_all_button.click, expected_max=1, expected=1)
    step("invert_filtered", picker.invert_button.click, expected_max=1, expected=1)
    step("clear_all", picker.clear_button.click, expected_max=1, expected=1)

    def valid_range():
        if not picker.apply_range("1-8"):
            failures.append("信号 range_valid: 合法范围被拒绝")

    step("range_valid", valid_range, expected_max=1, expected=1)

    def invalid_range():
        if picker.apply_range("8-1"):
            failures.append("信号 range_invalid: 倒序输入未被拒绝")

    step("range_invalid", invalid_range, expected=0)
    invalid_visible = picker.message.isVisible() and picker.message.property("state") == "error"
    if not invalid_visible:
        failures.append("信号 range_invalid: 未显示错误提示")

    def rebatch():
        picker.set_rows(rows[:20], picker.checked_ids())

    step("cross_batch_refresh", rebatch, expected=0)
    result = {
        "deltas": deltas,
        "total_signals": len(seen),
        "first_payload": list(seen[0]) if seen else [],
        "last_payload": list(seen[-1]) if seen else [],
        "invalid_message_visible": invalid_visible,
        "final_checked": list(picker.checked_ids()),
    }
    picker.close()
    picker.deleteLater()
    app.processEvents()
    return result


def main() -> int:
    SHOTS.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    theme_module.configure_application(app)
    families = ensure_cjk_fonts()

    index_rows: list[dict] = []
    checks: list[dict] = []
    for mode in THEMES:
        palette = theme_module.apply_theme(app, mode)
        for width, height in SIZES:
            subtitle = "分集选择：搜索、范围、全选反选、隐藏已选与大小统计"
            stage = Stage("分集选择 · 离屏演示", subtitle, (width, height))
            picker = build_picker(
                primary_rows(100), ["p1", "p2", "p4", "p5"], width, height
            )
            picker.refresh(palette)
            picker.set_query("第 ")
            stage.add_picker(picker)
            stage.show()
            app.processEvents()

            label = f"picker-{width}-{mode}"
            details = scenario_checks(picker, label)
            details.update({"size": f"{width}×{height}", "theme": mode})
            checks.append(details)
            filename = f"picker-{width}x{height}-{mode}.png"
            if save_shot(stage, filename):
                index_rows.append({
                    "file": f"shots/{filename}",
                    "scenario": "分集选择",
                    "size": f"{width}×{height}",
                    "theme": mode,
                    **details,
                })
            stage.close()
            stage.deleteLater()
            app.processEvents()

    theme_module.apply_theme(app, "light")
    scales = [measure_scale(count) for count in SCALES]
    signals = signal_checks()
    if not families:
        failures.append("未加载到中文字体，截图中文可能缺字")

    widget_counts = {record["widget_count"] for record in scales}
    if len(widget_counts) != 1:
        failures.append(f"五档 QWidget 数量不一致：{widget_counts}")

    index = [
        "# 截图索引 · 分集选择离屏演示",
        "",
        f"共 {len(index_rows) + len(scales)} 张（{len(index_rows)} 张双尺寸浅深 + "
        f"{len(scales)} 张五档规模），均为本地样例数据。",
        "",
        "| 文件 | 场景 | 尺寸 | 主题 | 行数 | 已选 | 隐藏已选 | 禁选 | 控件数 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for row in index_rows:
        index.append(
            f"| {row['file']} | {row['scenario']} | {row['size']} | {row['theme']} | "
            f"{row['total']} | {row['selected']} | {row['hidden_selected']} | "
            f"{row['disabled_rows']} | {row['row_widgets']} |"
        )
    for record in scales:
        index.append(
            f"| {record['screenshot']} | 规模 {record['rows']} 行 | 940×620 | light | "
            f"{record['rows']} | {record['selected']} | 0 | "
            f"{record['rows'] // 31} | {record['widget_count']} |"
        )
    (SHOTS / "INDEX.md").write_text("\n".join(index) + "\n", encoding="utf-8")

    all_shots = [row["file"] for row in index_rows]
    all_shots.extend(record["screenshot"] for record in scales if record["screenshot"])
    summary = {
        "screenshots": len(all_shots),
        "screenshot_paths": all_shots,
        "scales": scales,
        "signals": signals,
        "scenario_checks": checks,
        "fonts": list(families),
        "failures": failures,
        "status": "ok" if not failures else "failed",
    }
    (OUT / "demo-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"截图 {len(all_shots)} 张 -> {SHOTS}")
    for record in scales:
        print(
            f"{record['rows']:>4} 行: 构建 {record['build_ms']} ms，滚到底 {record['scroll_to_end_ms']} ms，"
            f"控件 {record['widget_count']}，可见行 {record['visible_rows']}"
        )
    print(f"信号次数: {signals['deltas']}（合计 {signals['total_signals']}）")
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
