#!/usr/bin/env python3
"""Generate an ECDSA P-256 signed update manifest (schema v2).

Modeled after capybara-course-helper's ``make_update_manifest.py``.
Private keys MUST live outside the repository (pass via ``--key-file`` or
``LUMA_UPDATE_SIGNING_KEY_FILE``).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from Cryptodome.Hash import SHA256
from Cryptodome.PublicKey import ECC
from Cryptodome.Signature import DSS

from link_downloader import update_manifest

DEFAULT_KEY_ID = "luma-update-2026-12"


def _parse_mirror(spec: str) -> dict[str, str]:
    match = re.match(r'^([a-z0-9-]{1,32})=("?)([^"]{1,40})\2=(.+)$', spec)
    if not match:
        raise SystemExit(f'--mirror 格式应为 id="显示名"="https://..."，收到: {spec}')
    url = match.group(4).strip()
    if len(url) >= 2 and url[0] == url[-1] and url[0] in ('"', "'"):
        url = url[1:-1].strip()
    return {"id": match.group(1), "name": match.group(3), "url": url}


def _generate_key_pair(out_dir: Path, key_id: str) -> int:
    target = out_dir.resolve()
    if target == ROOT.resolve() or ROOT.resolve() in target.parents:
        raise SystemExit("安全拒绝：签名私钥严禁生成在仓库目录内，请指定仓库外路径。")
    target.mkdir(parents=True, exist_ok=True)
    key = ECC.generate(curve="P-256")
    priv_path = target / f"{key_id}-private.pem"
    pub_path = target / f"{key_id}-public.pem"
    if priv_path.exists() or pub_path.exists():
        raise SystemExit(f"目标密钥文件已存在，拒绝覆盖：{priv_path}")
    priv_path.write_text(key.export_key(format="PEM"), encoding="utf-8")
    pub_path.write_text(key.public_key().export_key(format="PEM"), encoding="utf-8")
    print(f"已生成私钥（请妥善保管并仅存入 GitHub Secrets）：{priv_path}")
    print(f"已生成公钥（可填入 link_downloader/assets/update-keys.json）：{pub_path}")
    return 0


def _git_head_sha() -> str:
    try:
        out = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], stderr=subprocess.DEVNULL)
        return out.decode("ascii").strip()
    except Exception:
        return ""


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generate-key-pair", metavar="DIR", help="在仓库外生成 ECDSA P-256 密钥对并退出")
    parser.add_argument("--artifact", help="更新包路径（如 Luma-Setup.exe 或便携 ZIP）")
    parser.add_argument("--version", help="语义版本号，如 0.1.0")
    parser.add_argument("--version-code", type=int, help="单调递增整型版本号（省略时按 version 自动推导）")
    parser.add_argument("--channel", default="stable", choices=list(update_manifest.VALID_CHANNELS))
    parser.add_argument("--mirror", action="append", default=[], help='id="显示名"="URL"，可重复 1..8 次')
    parser.add_argument("--notes", default="")
    parser.add_argument("--notes-file", default="")
    parser.add_argument("--key-file", default=os.environ.get("LUMA_UPDATE_SIGNING_KEY_FILE", ""))
    parser.add_argument("--key-id", default=DEFAULT_KEY_ID)
    parser.add_argument("--source-sha", default="")
    parser.add_argument("--force-update", action="store_true")
    parser.add_argument("--out", default="docs/update/stable.json")
    args = parser.parse_args(argv)

    if args.generate_key_pair:
        return _generate_key_pair(Path(args.generate_key_pair), args.key_id)

    if not args.artifact or not args.version:
        raise SystemExit("缺少必填参数：--artifact 与 --version")
    if not args.key_file:
        raise SystemExit("缺少签名私钥：请传 --key-file 或设置环境变量 LUMA_UPDATE_SIGNING_KEY_FILE")
    artifact = Path(args.artifact)
    if not artifact.is_file():
        raise SystemExit(f"找不到更新包：{artifact}")
    key_path = Path(args.key_file)
    if not key_path.is_file():
        raise SystemExit(f"找不到签名私钥：{key_path}")

    version_code = args.version_code if args.version_code is not None else update_manifest.parse_version_code(args.version)
    mirrors = [_parse_mirror(spec) for spec in args.mirror]
    if not (1 <= len(mirrors) <= 8):
        raise SystemExit("请至少提供 1 条、最多 8 条 --mirror 镜像地址。")

    notes = args.notes or (Path(args.notes_file).read_text(encoding="utf-8") if args.notes_file else "")
    data = artifact.read_bytes()
    manifest = {
        "schemaVersion": update_manifest.SCHEMA_VERSION,
        "channel": args.channel,
        "keyId": args.key_id,
        "version": args.version.strip(),
        "versionCode": int(version_code),
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest().lower(),
        "sourceSha": (args.source_sha or _git_head_sha()).strip(),
        "publishedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "releaseNotes": notes.strip(),
        "forceUpdate": bool(args.force_update),
        "mirrors": mirrors,
    }

    priv_key = ECC.import_key(key_path.read_text(encoding="utf-8"))
    signer = DSS.new(priv_key, "fips-186-3", encoding="der")
    digest = SHA256.new(update_manifest.canonical_payload_bytes(manifest))
    manifest["signature"] = base64.b64encode(signer.sign(digest)).decode("ascii")

    # Immediately self-verify against the derived public key before writing.
    pub_pem = priv_key.public_key().export_key(format="PEM")
    update_manifest.verify_manifest(
        manifest,
        {args.key_id: pub_pem},
        current_version_code=0,
        expected_channel=args.channel,
        require_newer=True,
    )

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已生成并自验更新清单：{out_path}（{args.version}, code={version_code}, {len(mirrors)} 条镜像）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
