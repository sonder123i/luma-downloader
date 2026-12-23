"""Strict schema validator and fixture loader per bridge_contract Section 4."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

_ALLOWED_TOP_KEYS = {
    "schemaVersion",
    "fixtureId",
    "label",
    "themeTier",
    "renderTier",
    "ambientPalette",
    "entries",
    "pan",
    "tasks",
    "history",
    "timeline",
}

_THEME_TIERS = {"night", "day", "contrast"}
_RENDER_TIERS = {"full", "balanced", "safe"}
_SOURCES = {"video", "baidu", "quark", "pan123", "mega", "torrent", "telegram", "pikpak", "invalid"}
_ENTRY_STATUSES = {"issue", "pending", "parsing", "waiting", "ready", "queued", "failed", "cancelled"}
_TASK_STATUSES = {"queued", "running", "paused", "completed", "failed", "cancelled", "cancelling", "skipped"}
_PAN_PROVIDERS = {"baidu", "quark", "pan123", "mega", "pikpak", "torrent"}
_ACCOUNT_STATES = {"unknown", "loginless", "logged_in", "logged_out"}
_TIMELINE_PATCH_KEYS = {
    "progress",
    "progressText",
    "downloadedBytes",
    "speedBytesPerSec",
    "etaSeconds",
    "transferText",
    "waveform",
    "chunkMap",
    "stages",
    "status",
    "statusText",
    "phase",
}

_RAW_URL_RE = re.compile(r"https?://", re.IGNORECASE)


class FixtureValidationError(ValueError):
    """Raised when a fixture violates bridge_contract schema or privacy rules."""


def validate_fixture_dict(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise FixtureValidationError("Fixture root must be a JSON object")

    unknown = set(data.keys()) - _ALLOWED_TOP_KEYS
    if unknown:
        raise FixtureValidationError(f"Unknown top-level keys rejected: {sorted(unknown)}")

    if data.get("schemaVersion") != 1:
        raise FixtureValidationError("schemaVersion must equal 1")

    for req in ("fixtureId", "label", "themeTier", "renderTier", "ambientPalette", "entries"):
        if req not in data:
            raise FixtureValidationError(f"Missing required top-level key: {req}")

    if data["themeTier"] not in _THEME_TIERS:
        raise FixtureValidationError(f"Invalid themeTier: {data['themeTier']}")
    if data["renderTier"] not in _RENDER_TIERS:
        raise FixtureValidationError(f"Invalid renderTier: {data['renderTier']}")

    palette = data["ambientPalette"]
    if not isinstance(palette, dict) or palette.get("source") not in {"cover", "source", "fallback"}:
        raise FixtureValidationError("Invalid ambientPalette")

    seen_entries: set[str] = set()
    for entry in data.get("entries", []):
        ek = str(entry.get("entryKey", ""))
        if not ek or ek in seen_entries:
            raise FixtureValidationError(f"Duplicate or empty entryKey: {ek!r}")
        seen_entries.add(ek)
        if entry.get("source") not in _SOURCES:
            raise FixtureValidationError(f"Invalid entry source: {entry.get('source')}")
        if entry.get("status") not in _ENTRY_STATUSES:
            raise FixtureValidationError(f"Invalid entry status: {entry.get('status')}")
        seen_sub: set[str] = set()
        for sub in entry.get("subItems", []):
            ik = str(sub.get("itemKey", ""))
            if not ik or ik in seen_sub:
                raise FixtureValidationError(f"Duplicate or empty subItem itemKey in {ek}: {ik!r}")
            seen_sub.add(ik)

    pan = data.get("pan")
    if pan is not None:
        if pan.get("provider") not in _PAN_PROVIDERS:
            raise FixtureValidationError(f"Invalid pan.provider: {pan.get('provider')}")
        if pan.get("accountState") not in _ACCOUNT_STATES:
            raise FixtureValidationError(f"Invalid pan.accountState: {pan.get('accountState')}")
        seen_rows: set[str] = set()
        for row in pan.get("rows", []):
            rk = str(row.get("rowKey", ""))
            if not rk or rk in seen_rows:
                raise FixtureValidationError(f"Duplicate or empty pan rowKey: {rk!r}")
            seen_rows.add(rk)

    seen_tasks: set[str] = set()
    for task in data.get("tasks", []):
        tk = str(task.get("taskKey", ""))
        if not tk or tk in seen_tasks:
            raise FixtureValidationError(f"Duplicate or empty taskKey: {tk!r}")
        seen_tasks.add(tk)
        if task.get("status") not in _TASK_STATUSES:
            raise FixtureValidationError(f"Invalid task status: {task.get('status')}")

    seen_hist: set[str] = set()
    for h in data.get("history", []):
        hid = str(h.get("historyId", ""))
        if not hid or hid in seen_hist:
            raise FixtureValidationError(f"Duplicate or empty historyId: {hid!r}")
        seen_hist.add(hid)

    for step in data.get("timeline", []):
        patch = step.get("patch", {})
        bad_patch = set(patch.keys()) - _TIMELINE_PATCH_KEYS
        if bad_patch:
            raise FixtureValidationError(f"Disallowed timeline patch keys: {sorted(bad_patch)}")

    # Ensure zero raw http(s) URLs exist anywhere inside serialized fixture payload (Z4)
    serialized = json.dumps(data, ensure_ascii=False)
    if _RAW_URL_RE.search(serialized):
        raise FixtureValidationError("Raw http(s):// URL detected in fixture payload (violates Z4)")

    return data


def list_builtin_fixtures(fixtures_dir: Path | None = None) -> list[dict[str, str]]:
    root = fixtures_dir or FIXTURES_DIR
    items: list[dict[str, str]] = []
    for path in sorted(root.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        validate_fixture_dict(payload)
        items.append({"id": str(payload["fixtureId"]), "label": str(payload["label"])})
    return items


def load_fixture_by_id(fixture_id: str, fixtures_dir: Path | None = None) -> dict[str, Any]:
    root = fixtures_dir or FIXTURES_DIR
    for path in sorted(root.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("fixtureId") == fixture_id:
            return validate_fixture_dict(payload)
    raise FixtureValidationError(f"Fixture not found: {fixture_id!r}")
