"""Offscreen demo for the media card and virtual list.

Renders six scenarios at 940x620 and 1200x880 in both themes, records the
primary action reachability, long-title and keyboard checks, and measures the
100/500 row cost. Everything is local: no network, account, tray, clipboard,
hotkey or real window is used.
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget  # noqa: E402

from link_downloader.media_presentation import MediaPresentation  # noqa: E402
from link_downloader.ui import theme as theme_module  # noqa: E402
from link_downloader.ui.components import PageHeader  # noqa: E402
from link_downloader.ui.media_card import MediaCard  # noqa: E402
from link_downloader.ui.media_card_format import ensure_cjk_fonts  # noqa: E402
from link_downloader.ui.media_card_list import VirtualMediaList  # noqa: E402

OUT = ROOT / ".tmp" / "orca-media"
SHOTS = OUT / "shots"
SIZES = ((940, 620), (1200, 880))
THEMES = ("light", "dark")

LONG_TITLE = (
    "【4K 修复】这是一个刻意写得很长的中文视频标题，用来检查两行省略、全文提示"
    "以及主操作按钮在 940 宽度下是否仍然完整可见"
)

failures: list[str] = []


# --------------------------------------------------------------------------
# local artwork
# --------------------------------------------------------------------------
def cover_image(aspect: str, hue: int, label: str) -> QImage:
    if aspect == "portrait":
        width, height = 180, 320
    elif aspect == "square":
        width, height = 240, 240
    else:
        width, height = 320, 180
    image = QImage(width, height, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    gradient = QLinearGradient(0, 0, width, height)
    gradient.setColorAt(0.0, QColor.fromHsv(hue, 150, 220))
    gradient.setColorAt(1.0, QColor.fromHsv((hue + 40) % 360, 170, 150))
    painter.fillRect(0, 0, width, height, gradient)
    painter.setPen(QColor(255, 255, 255, 235))
    font = QFont()
    font.setPixelSize(26)
    font.setBold(True)
    painter.setFont(font)
    painter.drawText(QRectF(0, 0, width, height), Qt.AlignmentFlag.AlignCenter, label)
    font.setPixelSize(14)
    painter.setFont(font)
    painter.drawText(
        QRectF(8, height - 30, width - 16, 22),
        Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
        f"{width}×{height}",
    )
    painter.end()
    return image


def item(row_id, title, state="ready", **values) -> MediaPresentation:
    base = dict(row_id=row_id, revision=1, title=title, state=state)
    base.update(values)
    return MediaPresentation(**base)


# --------------------------------------------------------------------------
# stage
# --------------------------------------------------------------------------
class Stage(QWidget):
    def __init__(self, title: str, subtitle: str, size, theme_name: str):
        super().__init__()
        self.setObjectName("page")
        self.resize(*size)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 14)
        outer.setSpacing(10)
        outer.addWidget(PageHeader(title, subtitle))
        self.caption = QLabel(f"{size[0]}×{size[1]} · {theme_name} · 离屏演示，封面为本地色块")
        self.caption.setObjectName("pageSubtitle")
        outer.addWidget(self.caption)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(8)
        outer.addLayout(self.body, 1)
        self.pending = []

    def defer(self, callback):
        """Run after the first layout, when cards have a real viewport."""
        self.pending.append(callback)

    def flush(self):
        for callback in self.pending:
            callback()
        self.pending.clear()

    def add(self, widget, stretch=0):
        self.body.addWidget(widget, stretch)
        return widget


def card_in(stage, mode, presentation, cover=None, login_required=False, stretch=0):
    card = MediaCard(mode)
    card.bind(presentation)
    if login_required:
        card.set_login_required(True)
    if cover is not None:
        card.set_cover(presentation.row_id, presentation.revision, cover)
    stage.add(card, stretch)
    return card


def list_in(stage, mode, items, covers: dict[int, QImage], logins=(), stretch=1):
    widget = VirtualMediaList(mode)
    widget.set_items(items)
    stage.add(widget, stretch)

    def deliver():
        for index, image in covers.items():
            presentation = items[index]
            widget.set_cover(presentation.row_id, presentation.revision, image)
        for index in logins:
            card = widget.card_for_row(index)
            if card is not None:
                card.set_login_required(True)

    stage.defer(deliver)
    return widget


# --------------------------------------------------------------------------
# scenarios
# --------------------------------------------------------------------------
def scenario_single(stage):
    presentation = item(
        "single", LONG_TITLE, "ready",
        platform="哔哩哔哩", author="示例 UP 主", published="2026-12-10",
        duration_ms=734000, quality="1080P 60fps", size_bytes=734003200,
        estimated=False, cover_state="loading", status_text="解析完成，可加入队列",
    )
    card = card_in(stage, "detail", presentation, cover_image("landscape", 210, "B 站横屏"))
    stage.body.addStretch(1)
    return {"cards": [card], "long_title": True}


def scenario_mixed(stage):
    items = [
        item("m0", "横屏短视频：封面正常显示", platform="抖音", author="作者 A",
             duration_ms=61000, quality="720P", size_bytes=None, status_text="已解析",
             cover_state="loading"),
        item("m1", "竖屏作品：保留主体不裁切", platform="抖音", author="作者 B",
             duration_ms=15000, quality="1080P", size_bytes=18874368, status_text="已解析",
             cover_state="loading"),
        item("m2", "登录过期后失败的一条", "failed", platform="YouTube", author="频道 C",
             status_text="登录已过期，请重新登录", cover_state="failed"),
        item("m3", "已经加入队列等待下载", "queued", platform="哔哩哔哩", author="UP 主 D",
             duration_ms=302000, quality="1080P", size_bytes=157286400, status_text="排队中"),
        item("m4", "上次已完成的历史条目", "completed", platform="哔哩哔哩", author="UP 主 E",
             duration_ms=92000, quality="720P", size_bytes=52428800, status_text="已完成"),
        item("m5", "正在解析中的一条，暂无字段", "parsing", platform="小红书",
             status_text="正在解析"),
        item("m6", "封面下载失败的条目仍可入队", platform="快手", author="作者 F",
             duration_ms=45000, quality="", size_bytes=None, cover_state="failed",
             status_text="封面获取失败"),
        item("m7", LONG_TITLE, platform="哔哩哔哩", author="UP 主 G", duration_ms=600000,
             quality="4K", size_bytes=2147483648, estimated=True, status_text="已解析",
             cover_state="loading"),
    ]
    widget = list_in(stage, "compact", items, {
        0: cover_image("landscape", 200, "横屏"),
        1: cover_image("portrait", 320, "竖屏"),
        3: cover_image("landscape", 120, "待下载"),
    }, logins=(2,))
    return {"list": widget, "long_title": True}


def scenario_cover_failed(stage):
    items = [
        item("c0", "封面加载失败：显示占位但可下载", platform="哔哩哔哩",
             quality="1080P", size_bytes=104857600, cover_state="failed", status_text="已解析"),
        item("c1", "没有封面的音频条目", platform="网易云音乐", quality="320K",
             size_bytes=10485760, cover_state="empty", status_text="已解析"),
        item("c2", "封面仍在加载中", platform="哔哩哔哩", quality="720P",
             size_bytes=None, cover_state="loading", status_text="封面加载中"),
        item("c3", "封面地址过期，重新解析后重试", "failed", platform="YouTube",
             quality="1080P", size_bytes=209715200, cover_state="failed",
             status_text="封面请求超时"),
        item("c4", "损坏的封面数据回退为占位", platform="小红书", quality="",
             size_bytes=3145728, cover_state="empty", status_text="已解析"),
    ]
    widget = list_in(stage, "compact", items, {})
    return {"list": widget}


def scenario_login_expired(stage):
    detail_item = item(
        "l0", "需要重新登录才能继续的合集", "failed",
        platform="YouTube", author="示例频道", published="2026-12-01",
        duration_ms=1200000, quality="1080P", size_bytes=1073741824,
        status_text="登录状态已过期", cover_state="loading",
    )
    card = card_in(stage, "detail", detail_item,
                   cover_image("landscape", 260, "YouTube"), login_required=True)
    items = [
        item("l1", "批量中同样过期的条目", "failed", platform="YouTube",
             quality="720P", size_bytes=104857600, status_text="需要登录"),
        item("l2", "可以正常加入队列的条目", platform="哔哩哔哩", quality="1080P",
             size_bytes=52428800, status_text="已解析"),
    ]
    widget = list_in(stage, "compact", items, {1: cover_image("landscape", 90, "正常")},
                     logins=(0,))
    return {"cards": [card], "list": widget}


def scenario_queue(stage):
    items = [
        item("q0", "正在下载：合集第 3 集", "downloading", platform="哔哩哔哩",
             quality="1080P", size_bytes=734003200, progress=0.42,
             status_text="下载中 3.1 MB/s", cover_state="loading"),
        item("q1", "进度未知：等待分片信息", "downloading", platform="哔哩哔哩",
             quality="1080P", size_bytes=None, progress=None,
             status_text="等待服务器返回大小", cover_state="loading"),
        item("q2", "已暂停的任务", "paused", platform="哔哩哔哩", quality="720P",
             size_bytes=314572800, progress=0.67, status_text="已暂停，可继续"),
        item("q3", "合并处理中", "processing", platform="YouTube", quality="1080P",
             size_bytes=209715200, progress=None, status_text="正在合并音视频"),
        item("q4", "已完成并校验", "completed", platform="哔哩哔哩", quality="1080P",
             size_bytes=157286400, progress=1.0, status_text="已完成 · 校验通过"),
        item("q5", "下载失败等待重试", "failed", platform="哔哩哔哩", quality="720P",
             size_bytes=None, progress=None, status_text="网络中断，可重试"),
        item("q6", "排队等待开始", "queued", platform="哔哩哔哩", quality="1080P",
             size_bytes=104857600, progress=None, status_text="排队中"),
    ]
    widget = list_in(stage, "queue", items, {
        0: cover_image("landscape", 205, "下载中"),
        2: cover_image("landscape", 150, "暂停"),
        4: cover_image("portrait", 300, "完成"),
    })
    return {"list": widget}


def scenario_history(stage):
    items = [
        item("h0", "已完成的横屏视频", "completed", platform="哔哩哔哩",
             published="2026-12-09", quality="1080P", size_bytes=157286400,
             progress=1.0, status_text="已完成", cover_state="loading"),
        item("h1", "文件被移动后需要重新定位", "missing", platform="YouTube",
             published="2026-11-20", quality="720P", size_bytes=52428800,
             status_text="原文件已不在记录位置"),
        item("h2", "已完成但只剩标题的旧记录", "completed", platform="哔哩哔哩",
             quality="", size_bytes=None, status_text="旧版本记录"),
        item("h3", LONG_TITLE, "missing", platform="哔哩哔哩", published="2026-10-02",
             quality="1080P", size_bytes=734003200, status_text="磁盘已更换"),
        item("h4", "可打开并定位的竖屏作品", "completed", platform="抖音",
             published="2026-12-11", quality="1080P", size_bytes=18874368,
             progress=1.0, status_text="已完成", cover_state="loading"),
    ]
    widget = list_in(stage, "history", items, {
        0: cover_image("landscape", 215, "历史"),
        4: cover_image("portrait", 330, "竖屏"),
    })
    return {"list": widget, "long_title": True}


SCENARIOS = (
    ("single", "单条大卡", "单条成功结果：封面、标题、来源、画质、大小与主操作", scenario_single),
    ("mixed", "混合批量", "批量紧凑行：横竖图、失败、排队、完成、解析中与登录过期", scenario_mixed),
    ("cover_failed", "封面失败", "加载、空、失败三种占位，下载动作不受影响", scenario_cover_failed),
    ("login_expired", "登录过期", "失败卡片保留标题与来源，主操作改为重新登录", scenario_login_expired),
    ("queue", "队列", "进度、暂停、合并、完成、失败与未知进度", scenario_queue),
    ("history", "历史", "缩略图、质量、大小、日期，缺文件时提供重新定位", scenario_history),
)


# --------------------------------------------------------------------------
# checks
# --------------------------------------------------------------------------
def check_primary(cards, label):
    passed = 0
    for card in cards:
        if card is None or not card.isVisible():
            continue
        if not card.primary_action():
            continue
        button = card.button_for(card.primary_action())
        if button is None or not button.isVisible():
            failures.append(f"{label}: 主操作按钮缺失 ({card.title.text()[:12]})")
            continue
        geometry = button.geometry()
        if geometry.left() < 0 or geometry.right() > card.width() or geometry.bottom() > card.height():
            failures.append(f"{label}: 主操作超出卡片 ({card.title.text()[:12]})")
            continue
        passed += 1
    return passed


def check_list_geometry(widget, label):
    checked = 0
    viewport = widget.viewport().rect()
    for card in widget.cards():
        geometry = card.geometry()
        if geometry.left() < 0 or geometry.right() > viewport.width():
            failures.append(f"{label}: 卡片横向超出可视区 ({geometry})")
            continue
        if not viewport.intersects(geometry):
            # Buffer rows sit just outside the viewport by design.
            continue
        if viewport.contains(geometry):
            checked += 1
    return checked


def collect_cards(result):
    cards = list(result.get("cards", []))
    widget = result.get("list")
    if widget is not None:
        cards.extend(widget.cards())
    return cards


# --------------------------------------------------------------------------
# memory
# --------------------------------------------------------------------------
class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


_PSAPI_READY = False


def _prepare_psapi() -> bool:
    global _PSAPI_READY
    if os.name != "nt":
        return False
    if _PSAPI_READY:
        return True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(_ProcessMemoryCounters), wintypes.DWORD,
    ]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    _prepare_psapi.kernel32 = kernel32
    _prepare_psapi.psapi = psapi
    _PSAPI_READY = True
    return True


def working_set_mb(peak: bool = False) -> float:
    if not _prepare_psapi():
        return 0.0
    counters = _ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(_ProcessMemoryCounters)
    handle = _prepare_psapi.kernel32.GetCurrentProcess()
    if not _prepare_psapi.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
        return 0.0
    value = counters.PeakWorkingSetSize if peak else counters.WorkingSetSize
    return round(value / (1024 * 1024), 1)


# --------------------------------------------------------------------------
# performance
# --------------------------------------------------------------------------
def measure_rows(app, count: int) -> dict:
    widget = VirtualMediaList("compact")
    widget.resize(880, 560)
    items = [
        MediaPresentation(
            row_id=f"perf-{count}-{index}", revision=1,
            title=f"性能样例第 {index} 条：批量列表虚拟化测试标题",
            state="ready", platform="哔哩哔哩", author="作者", quality="1080P",
            size_bytes=1048576 * (index + 1),
        )
        for index in range(count)
    ]
    baseline = working_set_mb()
    started = time.perf_counter()
    widget.set_items(items)
    widget.show()
    app.processEvents()
    build_ms = (time.perf_counter() - started) * 1000

    decoded = 0
    for index in widget.visible_rows():
        presentation = items[index]
        widget.set_cover(
            presentation.row_id, presentation.revision,
            cover_image("landscape", (index * 7) % 360, f"#{index}"),
        )
        decoded += 1

    started = time.perf_counter()
    widget.verticalScrollBar().setValue(widget.verticalScrollBar().maximum())
    app.processEvents()
    scroll_ms = (time.perf_counter() - started) * 1000
    after_scroll = widget.created_cards()
    widget.clear()
    app.processEvents()
    return {
        "rows": count,
        "build_ms": round(build_ms, 1),
        "scroll_to_end_ms": round(scroll_ms, 1),
        "created_cards": after_scroll,
        "covers_decoded": decoded,
        "working_set_mb": working_set_mb(),
        "peak_working_set_mb": working_set_mb(peak=True),
        "baseline_working_set_mb": baseline,
    }


# --------------------------------------------------------------------------
# keyboard
# --------------------------------------------------------------------------
def keyboard_check(app) -> dict:
    widget = VirtualMediaList("queue")
    widget.resize(880, 420)
    items = [
        item(f"k{i}", f"键盘测试第 {i} 条", "downloading", progress=0.1 * i,
             quality="1080P", size_bytes=1048576)
        for i in range(6)
    ]
    widget.set_items(items)
    widget.show()
    app.processEvents()
    seen = []
    widget.action_requested.connect(lambda *args: seen.append(args))
    widget.setFocus()
    QTest.keyClick(widget, Qt.Key.Key_Down)
    QTest.keyClick(widget, Qt.Key.Key_Down)
    QTest.keyClick(widget, Qt.Key.Key_Return)
    result = {
        "has_focus": widget.hasFocus(),
        "current_row": widget.current_row(),
        "actions": seen,
        "focus_ring": widget.focus_ring_visible(),
    }
    if result["current_row"] != 2:
        failures.append(f"键盘: 期望当前行 2，实际 {result['current_row']}")
    if seen != [("k2", 1, "pause")]:
        failures.append(f"键盘: Enter 未触发主操作 {seen}")
    widget.close()
    return result


# --------------------------------------------------------------------------
# run
# --------------------------------------------------------------------------
def main() -> int:
    SHOTS.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    theme_module.configure_application(app)
    families = ensure_cjk_fonts()

    index_rows = []
    shot_count = 0
    primary_checked = 0
    geometry_checked = 0
    long_title_ok = 0

    for theme_name in THEMES:
        palette = theme_module.apply_theme(app, theme_name)
        for width, height in SIZES:
            for key, name, subtitle, builder in SCENARIOS:
                stage = Stage(f"{name} · 媒体展示", subtitle, (width, height), theme_name)
                result = builder(stage)
                stage.show()
                app.processEvents()
                stage.flush()
                app.processEvents()
                for widget in stage.findChildren(MediaCard) + stage.findChildren(VirtualMediaList):
                    widget.refresh(palette)
                app.processEvents()

                cards = collect_cards(result)
                primary_checked += check_primary(cards, f"{key}-{width}-{theme_name}")
                widget = result.get("list")
                if widget is not None:
                    geometry_checked += check_list_geometry(widget, f"{key}-{width}-{theme_name}")

                elided = False
                if result.get("long_title") and cards:
                    for card in cards:
                        if card.item is not None and card.item.title == LONG_TITLE:
                            shown = card.title.shown_text()
                            elided = shown == LONG_TITLE or shown.endswith("…")
                            if elided and card.title.toolTip() != LONG_TITLE:
                                failures.append(f"{key}-{width}-{theme_name}: 长标题缺少全文提示")
                            break
                    if not elided:
                        failures.append(f"{key}-{width}-{theme_name}: 长标题既未省略也未完整显示")
                    else:
                        long_title_ok += 1

                if key == "login_expired":
                    if not any(card.primary_action() == "login" for card in cards):
                        failures.append(f"{key}-{width}-{theme_name}: 主操作不是重新登录")

                if key == "queue" and widget is not None:
                    texts = [card.percent.text() for card in widget.cards()]
                    if "0%" in texts:
                        failures.append(f"{key}-{width}-{theme_name}: 未知进度显示为 0%")

                filename = f"{key}-{width}x{height}-{theme_name}.png"
                target = SHOTS / filename
                pixmap = stage.grab()
                if not pixmap.save(str(target)):
                    failures.append(f"截图保存失败: {filename}")
                shot_count += 1
                index_rows.append({
                    "file": f"shots/{filename}",
                    "scenario": name,
                    "size": f"{width}×{height}",
                    "theme": theme_name,
                    "cards": len(cards),
                    "long_title": elided,
                })
                stage.close()
                stage.deleteLater()
                app.processEvents()

    keyboard = keyboard_check(app)
    perf = [measure_rows(app, 100), measure_rows(app, 500)]

    if not families:
        failures.append("未加载到中文字体，截图中的中文可能缺字")
    for record in perf:
        if record["covers_decoded"] > record["created_cards"] + 4:
            failures.append(f"{record['rows']} 行: 解码封面数超过可视卡片数")
        if record["created_cards"] > 20:
            failures.append(f"{record['rows']} 行: 创建卡片数 {record['created_cards']} 超出预期")

    INDEX_MD = ["# 截图索引 · 媒体展示离屏演示", "",
                f"共 {shot_count} 张，均为本地色块封面，不代表真实网络验收。", "",
                "| 文件 | 场景 | 尺寸 | 主题 | 卡片 | 长标题 |",
                "|---|---|---|---|---|---|"]
    for row in index_rows:
        INDEX_MD.append(
            f"| {row['file']} | {row['scenario']} | {row['size']} | {row['theme']} | "
            f"{row['cards']} | {'是' if row['long_title'] else '—'} |"
        )
    (SHOTS / "INDEX.md").write_text("\n".join(INDEX_MD) + "\n", encoding="utf-8")

    summary = {
        "screenshots": shot_count,
        "primary_actions_checked": primary_checked,
        "list_geometry_checked": geometry_checked,
        "long_title_checked": long_title_ok,
        "keyboard": keyboard,
        "fonts": list(families),
        "perf": perf,
        "failures": failures,
        "status": "ok" if not failures else "failed",
    }
    (OUT / "demo-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (OUT / "perf.json").write_text(
        json.dumps(perf, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"截图 {shot_count} 张 -> {SHOTS}")
    print(f"主操作可达 {primary_checked} 项，列表几何 {geometry_checked} 项，长标题 {long_title_ok} 项")
    print(f"字体: {', '.join(families) if families else '未加载'}")
    print(f"键盘: 当前行 {keyboard['current_row']}，动作 {keyboard['actions']}")
    for record in perf:
        print(
            f"{record['rows']} 行: 构建 {record['build_ms']} ms，滚到底 {record['scroll_to_end_ms']} ms，"
            f"卡片 {record['created_cards']}，解码封面 {record['covers_decoded']}，"
            f"峰值内存 {record['peak_working_set_mb']} MB"
        )
    if failures:
        print("失败项:")
        for failure in failures:
            print(f" - {failure}")
        return 1
    print("全部检查通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
