"""Run the isolated Link motion study. No app, data, engine or network needed."""
import sys
from pathlib import Path

from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine


if __name__ == "__main__":
    app = QGuiApplication(sys.argv)
    if app.platformName() == "offscreen":
        for font in ("msyh.ttc", "msyhbd.ttc"):
            path = Path("C:/Windows/Fonts") / font
            if path.is_file():
                QFontDatabase.addApplicationFont(str(path))
    engine = QQmlApplicationEngine()
    engine.load(str(Path(__file__).with_name("Study.qml").resolve()))
    if not engine.rootObjects():
        sys.exit(1)
    sys.exit(app.exec())
