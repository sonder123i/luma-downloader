"""Offline secret and local-path leak scanner for tracked source and docs.

Scans Python/QML/JS/JSON plus scripts, extension, Android sources, workflows and
documentation for accidental hardcoded API keys, private keys, session cookies,
tokens or absolute user-home paths. Exits non-zero on any finding and reports
only file/line/rule (never echoes matched content).
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCAN_ROOTS = (
    "link_downloader/", "scripts/", "extension/", "android/", ".github/", "docs/",
)
ROOT_FILES = (
    "README.md", "ROADMAP.md", "CONTRIBUTING.md", "THIRD-PARTY-NOTICES.md",
    "pyproject.toml", "setup.ps1", "Luma.cmd", "Luma-Classic.cmd", "engines.lock.json",
)
TARGETS = (ROOT / "link_downloader",)
SUFFIXES = {
    ".py", ".qml", ".js", ".mjs", ".json", ".md", ".yml", ".yaml", ".ps1",
    ".cs", ".kts", ".xml", ".toml", ".java", ".html", ".iss", ".cmd", ".bat",
}
SKIP_PARTS = {"__pycache__", ".git", ".gradle", "build", "node_modules"}
MAX_FILE_BYTES = 2 * 1024 * 1024
RULES = (
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b")),
    ("api_key_sk", re.compile(r"\bsk-[A-Za-z0-9_-]{24,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("hardcoded_sessdata", re.compile(r"SESSDATA=[A-Za-z0-9%._-]{16,}")),
    ("user_home_path", re.compile(r"(?i)[a-z]:\\+users\\+(?!public\\|default\\)[a-z0-9._-]+\\")),
)


def _default_files() -> list[Path]:
    try:
        raw = subprocess.check_output(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=str(ROOT), stderr=subprocess.DEVNULL,
        ).decode("utf-8", errors="replace")
        rels = [rel for rel in raw.split("\x00") if rel]
    except (OSError, subprocess.SubprocessError):
        rels = []
        for base in SCAN_ROOTS:
            root = ROOT / base
            if root.is_dir():
                rels.extend(p.relative_to(ROOT).as_posix() for p in root.rglob("*") if p.is_file())
        rels.extend(ROOT_FILES)
    files = []
    for rel in rels:
        if not (rel.startswith(SCAN_ROOTS) or rel in ROOT_FILES):
            continue
        path = ROOT / rel
        parts = set(Path(rel).parts)
        if parts & SKIP_PARTS or not path.is_file():
            continue
        if path.suffix.lower() not in SUFFIXES:
            continue
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                continue
        except OSError:
            continue
        files.append(path)
    return sorted(set(files))


def scan(dirs=None) -> list[tuple[str, int, str]]:
    if dirs is None:
        paths = _default_files()
    else:
        paths = []
        for base in dirs:
            base = Path(base)
            if not base.is_dir():
                continue
            for path in sorted(base.rglob("*")):
                if (path.is_file() and path.suffix.lower() in SUFFIXES
                        and not (set(path.parts) & SKIP_PARTS)):
                    paths.append(path)
    findings: list[tuple[str, int, str]] = []
    for path in paths:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        rel = path.relative_to(ROOT).as_posix()
        for lineno, line in enumerate(lines, 1):
            for name, pattern in RULES:
                if pattern.search(line):
                    findings.append((rel, lineno, name))
    return findings


def main() -> int:
    findings = scan()
    if findings:
        for rel, lineno, name in findings:
            print(f"LEAK[{name}] {rel}:{lineno}")
        return 1
    print("scan_leaks: 0 issues")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
