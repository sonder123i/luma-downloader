"""Offline secret and local-path leak scanner for ``link_downloader/``.

Checks shipped Python/QML files for accidental hardcoded API keys, private
keys, session cookies, tokens or absolute user-home paths.  Exits non-zero on
any finding so it can run as a release hygiene gate.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGETS = (ROOT / "link_downloader",)
SUFFIXES = {".py", ".qml", ".js", ".json"}
RULES = (
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b")),
    ("api_key_sk", re.compile(r"\bsk-[A-Za-z0-9_-]{24,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("hardcoded_sessdata", re.compile(r"SESSDATA=[A-Za-z0-9%._-]{16,}")),
    ("user_home_path", re.compile(r"(?i)[a-z]:\\+users\\+(?!public\\|default\\)[a-z0-9._-]+\\")),
)


def scan(dirs=TARGETS) -> list[tuple[str, int, str]]:
    findings: list[tuple[str, int, str]] = []
    for base in dirs:
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in SUFFIXES:
                continue
            if "__pycache__" in path.parts:
                continue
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
