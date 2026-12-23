"""C26: Qt standard dialog buttons are Chinese in the running application.

Real offscreen Qt widgets only: no simulated drawing, no visible desktop, no
system interaction, clipboard or network. Screenshots are grabbed from actual
QMessageBox instances and written to .tmp/c26/.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QDialogButtonBox,
    QMessageBox,
    QWidget,
)

from link_downloader.ui import qt_labels, theme as theme_module  # noqa: E402
from link_downloader.ui.media_card_format import ensure_cjk_fonts  # noqa: E402

SHOTS = ROOT / ".tmp" / "c26"
SHOTS.mkdir(parents=True, exist_ok=True)

SB = QMessageBox.StandardButton
_APP = None
_FONTS: tuple[str, ...] = ()


def setUpModule():
    global _APP, _FONTS
    _APP = QApplication.instance() or QApplication([])
    theme_module.configure_application(_APP)
    _FONTS = ensure_cjk_fonts()
    theme_module.apply_theme(_APP, "light")


class QtLabelsTest(unittest.TestCase):
    # -- captions and Qt button identity --------------------------------

    def test_common_buttons_are_chinese_and_keep_identity(self):
        box = QMessageBox()
        self.addCleanup(box.deleteLater)
        flags = (SB.Yes | SB.No | SB.Cancel | SB.Ok | SB.Save | SB.Discard
                 | SB.Retry | SB.Ignore | SB.Close | SB.Help)
        box.setStandardButtons(flags)

        expected = {
            SB.Yes: "是", SB.No: "否", SB.Cancel: "取消", SB.Ok: "确定",
            SB.Save: "保存", SB.Discard: "放弃", SB.Retry: "重试",
            SB.Ignore: "忽略", SB.Close: "关闭", SB.Help: "帮助",
        }
        for standard, word in expected.items():
            button = box.button(standard)
            self.assertIsNotNone(button, f"missing button {standard}")
            self.assertIn(word, button.text(), f"{standard} was not translated")
            self.assertTrue(button.text(), f"{standard} was blanked")

        # Mnemonics survive: the same Alt+Y / Alt+N shortcuts still apply.
        self.assertIn("(&Y)", box.button(SB.Yes).text())
        self.assertIn("(&N)", box.button(SB.No).text())

        # Still the very same Qt standard buttons, not custom replacements.
        self.assertEqual(int(box.standardButtons()), int(flags))
        self.assertIs(box.button(SB.Yes), box.button(SB.Yes))
        self.assertEqual(
            box.buttonRole(box.button(SB.Yes)).value,
            QDialogButtonBox.ButtonRole.YesRole.value,
        )
        self.assertEqual(
            box.buttonRole(box.button(SB.No)).value,
            QDialogButtonBox.ButtonRole.NoRole.value,
        )

    # -- default No and Esc/reject path ---------------------------------

    def test_question_dialog_keeps_default_no_and_reject_path(self):
        parent = QWidget()
        self.addCleanup(parent.deleteLater)
        parent.show()
        seen: dict = {}

        def capture():
            dialog = _APP.activeModalWidget()
            if dialog is None:
                seen["dialog"] = None
                _APP.quit()
                return
            seen["dialog"] = dialog
            yes_button = dialog.button(SB.Yes)
            no_button = dialog.button(SB.No)
            seen["default_is_no"] = dialog.defaultButton() is no_button
            seen["yes_text"] = yes_button.text() if yes_button else ""
            seen["no_text"] = no_button.text() if no_button else ""
            seen["yes_role"] = dialog.buttonRole(yes_button).value if yes_button else None
            seen["no_role"] = dialog.buttonRole(no_button).value if no_button else None
            seen["image"] = dialog.grab().toImage()
            dialog.reject()  # the slot QDialog's Esc handling invokes

        def bail_out():
            dialog = _APP.activeModalWidget()
            if dialog is not None:
                dialog.reject()

        QTimer.singleShot(120, capture)
        QTimer.singleShot(1500, bail_out)
        answer = QMessageBox.question(
            parent, "清除封面缓存", "是否继续清除封面缓存？", SB.Yes | SB.No, SB.No
        )

        self.assertIsInstance(seen.get("dialog"), QMessageBox)
        self.assertTrue(seen.get("default_is_no"), "No is no longer the default")
        self.assertIn("是", seen["yes_text"])
        self.assertIn("否", seen["no_text"])
        self.assertEqual(seen["yes_role"], QDialogButtonBox.ButtonRole.YesRole.value)
        self.assertEqual(seen["no_role"], QDialogButtonBox.ButtonRole.NoRole.value)
        self.assertNotEqual(answer, SB.Yes, "reject/Esc must not count as Yes")
        self.assertFalse(seen["image"].isNull())
        image_path = SHOTS / "question.png"
        self.assertTrue(seen["image"].save(str(image_path), "PNG"))

    # -- repeated initialisation ----------------------------------------

    def test_repeated_configuration_is_idempotent(self):
        before = qt_labels.translator_for(_APP)
        self.assertIsNotNone(before)
        self.assertFalse(qt_labels.install_qt_labels(_APP))

        theme_module.configure_application(_APP)
        theme_module.configure_application(_APP)

        self.assertIs(qt_labels.translator_for(_APP), before)
        box = QMessageBox()
        self.addCleanup(box.deleteLater)
        box.setStandardButtons(SB.Yes | SB.No)
        self.assertEqual(box.button(SB.Yes).text(), "是(&Y)")
        self.assertEqual(box.button(SB.No).text(), "否(&N)")

    # -- forced offscreen real-widget screenshot ------------------------

    def test_offscreen_screenshot_of_real_message_box(self):
        self.assertEqual(_APP.platformName(), "offscreen")
        self.assertGreaterEqual(len(_FONTS), 1, "CJK fonts not loaded")

        box = QMessageBox()
        self.addCleanup(box.deleteLater)
        box.setWindowTitle("清除封面缓存")
        box.setText(
            "会话预览中有 3 张封面，本地封面缓存有 5 个文件（2.0 KB）。"
            "清理只作用于会话预览与本地封面；历史记录、登录状态和下载文件都会保留。是否继续？"
        )
        box.setStandardButtons(SB.Yes | SB.No)
        box.setDefaultButton(SB.No)
        box.show()
        _APP.processEvents()

        self.assertIs(box.defaultButton(), box.button(SB.No))
        image = box.grab().toImage()
        self.assertFalse(image.isNull(), "empty offscreen screenshot")
        self.assertGreater(image.width(), 100)
        self.assertGreater(image.height(), 60)
        colours = {
            image.pixel(x, y)
            for x in range(0, image.width(), 7)
            for y in range(0, image.height(), 7)
        }
        self.assertGreater(len(colours), 3, "screenshot looks like a blank canvas")

        path = SHOTS / "standard_buttons.png"
        self.assertTrue(image.save(str(path), "PNG"), f"cannot save {path}")
        self.assertTrue(path.exists())


if __name__ == "__main__":
    unittest.main()
