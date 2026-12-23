"""Windows display identity shared by the workbench and classic application."""
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PySide6.QtGui import QIcon

BRAND = "Luma"
PRODUCT = "Luma Downloader"
VERSION = "0.1.0"
CHANNEL = "preview"
RELEASE_LABEL = "未签名测试版"
DISPLAY_NAME = f"{PRODUCT} · 微光下载器"
TAGLINE = "轻触微光，收藏所爱。"
ASSETS = Path(__file__).with_name("assets")


def app_icon() -> "QIcon":
    from PySide6.QtGui import QIcon

    return QIcon(str(ASSETS / "luma.ico"))


def configure_brand(app) -> None:
    # Preserve the legacy application identity for existing profile data.
    app.setApplicationName("LinkDownloadDesktop")
    app.setApplicationVersion(VERSION)
    app.setApplicationDisplayName(DISPLAY_NAME)
    app.setWindowIcon(app_icon())
