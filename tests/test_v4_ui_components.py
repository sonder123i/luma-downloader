"""Offline tests for cover_palette extraction and V4 QML component compilation."""
from __future__ import annotations

import os
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QUrl
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtQml import QQmlComponent, QQmlEngine

from link_downloader.next_ui.cover_palette import DEFAULT_PALETTE, extract_palette_from_qimage

QML_DIR = Path(__file__).resolve().parents[1] / "link_downloader" / "next_ui" / "qml"


class CoverPaletteAndV4QmlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def test_empty_and_solid_image_palettes(self):
        self.assertEqual(extract_palette_from_qimage(QImage()), DEFAULT_PALETTE)
        img = QImage(96, 64, QImage.Format.Format_RGBA8888)
        img.fill(QColor(230, 140, 50))
        pal = extract_palette_from_qimage(img)
        self.assertEqual(len(pal), 3)
        for c in pal:
            self.assertRegex(c, r"^#[0-9A-F]{6}$")

    def test_v4_modified_qml_files_compile_ready(self):
        engine = QQmlEngine()
        names = (
            "StageTokens.qml",
            "SettingsOverlay.qml",
            "TransferRow.qml",
            "GlyphRippleBackdrop.qml",
            "PixelHeatmap.qml",
            "ComicWorkspace.qml",
            "SmartWorkspace.qml",
            "PosterStage.qml",
            "QueueWorkspace.qml",
            "InspectorPod.qml",
            "Main.qml",
        )
        for name in names:
            comp = QQmlComponent(engine, QUrl.fromLocalFile(str(QML_DIR / name)))
            self.assertEqual(comp.status(), QQmlComponent.Status.Ready, f"{name}: {comp.errorString()}")


if __name__ == "__main__":
    unittest.main()
