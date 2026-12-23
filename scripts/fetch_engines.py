"""Download and extract the locked Windows engine binaries into .tools."""

import hashlib
import json
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath


ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = ROOT / ".tools"


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(archive, cache):
    path = cache / archive["name"]
    if path.is_file() and sha256(path) == archive["sha256"]:
        return path

    print(f"Downloading {path.name}", flush=True)
    with tempfile.TemporaryDirectory(dir=cache) as staging:
        candidate = Path(staging) / path.name
        with urllib.request.urlopen(archive["url"], timeout=60) as response, candidate.open("wb") as stream:
            shutil.copyfileobj(response, stream)
        if sha256(candidate) != archive["sha256"]:
            raise ValueError(f"SHA-256 mismatch: {path.name}")
        candidate.replace(path)
    return path


def extract(archive, members, destination):
    with zipfile.ZipFile(archive) as package, tempfile.TemporaryDirectory(dir=destination) as staging:
        names = package.namelist()
        staged = []
        for suffix in members:
            matches = [name for name in names if name == suffix or name.endswith(f"/{suffix}")]
            if len(matches) != 1:
                raise ValueError(f"Expected one {suffix} in {archive.name}, found {matches}")
            candidate = Path(staging) / PurePosixPath(suffix).name
            with package.open(matches[0]) as source, candidate.open("wb") as target:
                shutil.copyfileobj(source, target)
            staged.append(candidate)
        for candidate in staged:
            candidate.replace(destination / candidate.name)
    print(f"Verified {archive.name}: {', '.join(path.name for path in staged)}", flush=True)


def main():
    cache = TOOLS_DIR / "downloads"
    destination = TOOLS_DIR / "bin"
    cache.mkdir(parents=True, exist_ok=True)
    destination.mkdir(parents=True, exist_ok=True)
    for archive in json.loads((ROOT / "engines.lock.json").read_text(encoding="utf-8")):
        extract(download(archive, cache), archive["members"], destination)


if __name__ == "__main__":
    main()
