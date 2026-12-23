"""Offline update metadata comparison only. A signature claim never establishes trust."""

from dataclasses import dataclass
import re

from .brand import CHANNEL, VERSION

_NUMBER = r"(0|[1-9][0-9]*)"
_IDS = r"[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*"
_VERSION = re.compile(r"\.".join([_NUMBER] * 3) + rf"(?:-({_IDS}))?(?:\+{_IDS})?")
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
# Protocol v1 uses static public artifact paths on DNS names and the default HTTPS port.
_ARTIFACT = re.compile(rf"https://((?:{_LABEL}\.)+[A-Za-z]{{2,63}})(/[A-Za-z0-9._~-]+)+")


def version_key(value: str) -> tuple:
    match = _VERSION.fullmatch(value) if type(value) is str and len(value) <= 128 else None
    if not match:
        raise ValueError("version")
    major, minor, patch, pre = match.groups()
    parts = []
    for part in pre.split(".") if pre else ():
        if part.isdigit():
            if len(part) > 1 and part.startswith("0"):
                raise ValueError("version")
            parts.append((0, int(part)))
        else:
            parts.append((1, part))
    return int(major), int(minor), int(patch), pre is None, tuple(parts)


@dataclass(frozen=True)
class Manifest:
    schema: int
    version: str
    channel: str
    notes: str
    url: str
    size: int
    sha256: str
    min_data_version: int
    signature: str


def validate_manifest(data: dict, *, channel: str = CHANNEL) -> Manifest:
    if type(data) is not dict or data.keys() != Manifest.__annotations__.keys():
        raise ValueError("fields")
    manifest = Manifest(**data)
    for name in ("version", "channel", "notes", "url", "sha256", "signature"):
        if type(data[name]) is not str:
            raise ValueError(name)
    for name in ("schema", "size", "min_data_version"):
        if type(data[name]) is not int or not 0 <= data[name] < 2**63:
            raise ValueError(name)
    if manifest.schema != 1 or manifest.size == 0:
        raise ValueError("schema_or_size")
    if channel not in ("preview", "stable") or manifest.channel != channel:
        raise ValueError("channel")
    stable_version = version_key(manifest.version)[3]
    if manifest.signature not in ("signed", "unsigned") or (
        channel == "stable" and (manifest.signature != "signed" or not stable_version)
    ):
        raise ValueError("stable_signature_or_version")
    if not manifest.notes.strip() or len(manifest.notes) > 8192:
        raise ValueError("notes")
    if not re.fullmatch("[0-9a-fA-F]{64}", manifest.sha256):
        raise ValueError("sha256")
    url = manifest.url
    match = _ARTIFACT.fullmatch(url) if len(url) <= 2048 else None
    if not match or len(match[1]) > 253 or any(p in (".", "..") for p in url.split("/")):
        raise ValueError("url")
    return manifest


def check_update(data: dict, *, data_version: int, current: str = VERSION,
                 channel: str = CHANNEL) -> bool:
    """True means newer compatible metadata only. Never use as installation permission."""
    if type(data_version) is not int or data_version < 0:
        raise ValueError("data_version")
    manifest = validate_manifest(data, channel=channel)
    return data_version >= manifest.min_data_version and (
        version_key(manifest.version) > version_key(current)
    )
