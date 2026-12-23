"""Opt-in real-link smoke test. Read a private JSON array from a local file.
Use the app root on PYTHONPATH. No login, enqueue or external authorization.
"""
import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--shots", type=Path)
    parser.add_argument("--theme", choices=("night", "day", "contrast"), default="day")
    parser.add_argument("--width", type=int, default=1200)
    parser.add_argument("--height", type=int, default=820)
    args = parser.parse_args()
    samples = json.loads(args.file.read_text(encoding="utf-8-sig"))
    if args.shots:
        args.shots.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        os.environ.update(LOCALAPPDATA=temp, APPDATA=temp, LINK_DOWNLOADER_BILIBILI_SESSION_DIR=temp,
                          QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR="1")
        from PySide6.QtWidgets import QApplication
        from PySide6.QtTest import QTest
        from PySide6.QtCore import QPointF, Qt
        from link_downloader.next_ui.app import create_production_engine, _register_cjk_fonts_if_needed
        app = QApplication([])
        _register_cjk_fonts_if_needed()
        engine, c, window, provider, warnings = create_production_engine(
            data_dir=root, start_engine=False, enable_preview_jobs=True, theme_tier=args.theme,
            forced_render_tier="safe", width=args.width, height=args.height, hide_offscreen_window=True)
        failures = 0

        def elements(parent):
            for child in parent.childItems():
                yield child
                yield from elements(child)

        def find(name):
            return next((o for o in elements(window.contentItem()) if o.objectName() == name and o.isVisible()), None)

        def click(name):
            obj = find(name)
            if not obj or not obj.isEnabled():
                return False
            pos = obj.mapToScene(QPointF(obj.width()/2, obj.height()/2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos)
            QTest.qWait(130)
            return True

        try:
            for index, sample in enumerate(samples, 1):
                c.clearEntries()
                started = time.monotonic()
                c.submitMixedText(sample["input"])
                QTest.qWait(100)
                while c._preview_bridge.is_busy and time.monotonic() - started < 75:
                    QTest.qWait(100)
                timeout = c._preview_bridge.is_busy
                if timeout:
                    c.cancelParsing()
                row = c.parsedEntriesModel.activeEntry or {}
                facts = dict(status=row.get("status"), cover=row.get("coverState"),
                             duration=row.get("durationMs", -1), items=len(row.get("subItems", [])),
                             selected=row.get("selectedCount", 0), options=len(row.get("qualities", [])),
                             canQueue=bool(row.get("canEnqueue")), canAuthorize=bool(row.get("canAuthorize")),
                             single=c.parsedEntriesModel.rowCount() == 1)
                expected = sample["expected"]
                bad = [k for k, v in expected.items() if facts.get(k) != v]
                bad.extend(k for k, v in sample.get("minimum", {}).items() if facts.get(k, -1) < v)
                if timeout:
                    bad.append("timeout")
                if sample.get("titleContains", "") not in row.get("title", ""):
                    bad.append("title")
                if args.shots:
                    QTest.qWait(300)
                    window.grabWindow().save(str(args.shots / f"sample-{index}.png"))
                height = sample.get("checkHeight")
                if height:
                    QTest.qWait(150)
                    size = find("qualitySize")
                    before = size.property("text") if size else ""
                    changed = click(f"quality-{height}")
                    size = find("qualitySize")
                    if (not changed or c.params["qualityHeight"] != height or not size
                            or before == size.property("text")):
                        bad.append("qualitySwitch")
                    if not find("saveCurrentCover"):
                        bad.append("coverAction")
                    if args.shots:
                        window.grabWindow().save(str(args.shots / f"quality-{index}.png"))
                failures += bool(bad)
                print(json.dumps(dict(sample=index, seconds=round(time.monotonic()-started, 2),
                                      facts=facts, failed=bad), ensure_ascii=False), flush=True)
            print("QML warnings", len(warnings), "failures", failures, flush=True)
            return int(bool(warnings or failures))
        finally:
            c.shutdown()
            window.close()
            engine.deleteLater()
            QTest.qWait(100)


if __name__ == "__main__":
    sys.exit(main())
