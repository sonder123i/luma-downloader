"""Optional, bounded cache for explicitly public anonymous video thumbnails."""
from hashlib import sha256
from pathlib import Path
from struct import Struct

from PySide6.QtCore import QIODevice, QSaveFile, Qt
from PySide6.QtGui import QImage

_HEADER = Struct(">4sHH")
_LIMIT = 128
_EDGE = 192


class PublicCovers:
    def __init__(self, root):
        self.root = Path(root) / "public-thumbs-v1"

    def path(self, kind, identity):
        token = sha256(f"{kind}/{identity}".encode()).hexdigest()
        return self.root / (token + ".rgba")

    def _check_root(self):
        if self.root.is_symlink() or self.root.is_junction():
            raise OSError("Redirected thumbnail cache")

    def entries(self):
        self._check_root()
        try:
            paths = list(self.root.iterdir())
        except FileNotFoundError:
            return []
        return [p for p in paths if p.suffix == ".rgba"
                and len(p.stem) == 64 and all(c in "0123456789abcdef" for c in p.stem)]

    def index(self):
        try:
            return set(self.entries())
        except OSError:
            return set()

    def load(self, kind, identity):
        try:
            self._check_root()
            with self.path(kind, identity).open("rb") as src:
                data = src.read(_HEADER.size + _EDGE * _EDGE * 4 + 1)
        except OSError:
            return None
        if len(data) < _HEADER.size:
            return None
        magic, w, h = _HEADER.unpack_from(data)
        pixels = data[_HEADER.size:]
        if (magic != b"LNK1" or not 0 < w <= _EDGE or not 0 < h <= _EDGE
                or len(pixels) != w * h * 4):
            return None
        return QImage(pixels, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()

    def save(self, kind, identity, image):
        if image is None or image.isNull():
            return
        try:
            self._check_root()
            self.root.mkdir(exist_ok=True)
            small = image
            if max(image.width(), image.height()) > _EDGE:
                small = image.scaled(_EDGE, _EDGE, Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
            small = small.convertToFormat(QImage.Format.Format_RGBA8888)
            if small.isNull():
                return
            raw = _HEADER.pack(b"LNK1", small.width(), small.height()) + bytes(small.constBits())
            out = QSaveFile(str(self.path(kind, identity)))
            if not out.open(QIODevice.OpenModeFlag.WriteOnly):
                return
            if out.write(raw) != len(raw):
                out.cancelWriting()
                return
            if not out.commit():
                return
            files = self.entries()
            if len(files) > _LIMIT:
                for p in sorted(files, key=lambda f: f.stat().st_mtime_ns)[:-_LIMIT]:
                    p.unlink(missing_ok=True)
        except OSError:
            return

    def discard(self, kind, identity):
        try:
            self._check_root()
            self.path(kind, identity).unlink(missing_ok=True)
        except OSError:
            pass

    def clear(self):
        try:
            for path in self.entries():
                path.unlink(missing_ok=True)
        except OSError:
            return False
        return True
