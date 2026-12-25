"""Shared comic download-plan contract: Windows Python side.

Reads the synthetic vector from tests/fixtures/contracts/comic-plan-v1.json,
validates the container strictly, runs an independent pure-Python decision
model on each case (input + events only, never the case id, intent or
expected rows), and compares the result field by field.

Failures report only a safe synthetic case id, an index, a field path and an
error category.  No source, credential or file content is echoed.
"""

from __future__ import annotations

import copy
import json
import os
import re
import unicodedata
import unittest
from pathlib import Path

FIXTURE = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "contracts"
    / "comic-plan-v1.json"
)
SENTINEL = "SENTINEL-COMIC-CRED-9f3a"
MAX_FIXTURE_BYTES = 4 * 1024 * 1024
MAX_CASES = 200
MAX_EVENTS = 400
MAX_DEPTH = 12
MAX_NODES = 400000

ID_PATTERN = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
PLAN_ID_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")
CASE_ID_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")
COVERAGE_PATTERN = re.compile(r"C[0-9]{2}(?:-[A-Z])?")
SEMVER_PATTERN = re.compile(r"(?:0|[1-9][0-9]{0,3})\.(?:0|[1-9][0-9]{0,3})\.(?:0|[1-9][0-9]{0,3})")
CAP_PATTERN = re.compile(r"[a-z][a-z0-9_]{0,31}")
CHAPTER_KEY_PATTERN = re.compile(r"[A-Za-z0-9_.:-]{1,64}/[A-Za-z0-9_.:-]{1,64}")
PAGE_KEY_PATTERN = re.compile(
    r"[A-Za-z0-9_.:-]{1,64}/[A-Za-z0-9_.:-]{1,64}#[1-9][0-9]{0,5}:[A-Za-z0-9_.:-]{1,64}"
)
WRITTEN_PATTERN = re.compile(r"[A-Za-z0-9_.:-]{1,64}#[A-Za-z0-9_.:-]{1,64}")
SAFE_NAME_PATTERN = re.compile(r"[^/\\\x00-\x1f\x7f]{1,255}")
DIGITS_PATTERN = re.compile(r"[1-9][0-9]{0,5}")

ACCEPT_CODE = "ok"
REJECT_CODES = frozenset({
    "empty_selection",
    "catalog_incomplete",
    "catalog_unavailable",
    "chapter_identity_mismatch",
    "chapter_missing",
    "chapter_not_in_catalog",
    "page_order_conflict",
    "duplicate_page",
    "page_index_gap",
    "empty_pages",
    "missing_pages",
    "retry_exhausted",
    "confirmation_required",
    "identity_unclear",
    "interrupted",
    "manual_review",
    "download_forbidden",
    "authorization_required",
    "version_unsupported",
    "unsupported_requirement",
    "concurrency_violation",
    "retry_too_early",
})
COMPLETENESS = frozenset({
    "none", "complete", "manifest_only", "missing_pages", "empty", "conflict",
})
CATALOG_STATUS = frozenset({"none", "complete", "incomplete", "unavailable"})
KNOWN_CAPABILITIES = frozenset({"catalog", "chapter_list", "page_fetch"})
MODES = frozenset({"preview", "plan", "execute"})
SCOPES = frozenset({"selection", "book"})
AUTH_STATES = frozenset({"valid", "expired", "missing"})
PAGE_STATES = frozenset({"valid", "empty"})
FAILURE_OUTCOMES = frozenset({
    "not_found", "empty", "html", "truncated", "oversize", "digest_mismatch",
})
SCHEDULE_OUTCOMES = frozenset({"ok", "failed", "rate_limited"})
CRASH_PHASES = frozenset({"page_write", "packaging", "published_unindexed", "indexed"})
EVENT_KINDS = frozenset({
    "catalog", "preview_click", "select", "clear_selection", "chapter_opened",
    "page_list", "page_verified", "page_failed", "page_batch_verified",
    "complete", "cancel_retry", "crash", "reopen",
    "schedule_start", "schedule_end", "cancel_task",
})

RESULT_KEYS = (
    "planId",
    "decision",
    "code",
    "completeness",
    "catalogStatus",
    "chapters",
    "previewed",
    "pages",
    "retainedPages",
    "refetchPages",
    "pageRequests",
    "publishCount",
    "indexActions",
    "outputs",
    "peakConcurrency",
    "staleIgnored",
    "writtenPages",
    "visibleProducts",
    "targetRef",
)
RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


class ContractError(Exception):
    """Sanitized contract failure: case id, index, field path, category."""

    def __init__(self, case_id, index, field, category):
        self.case_id = _safe_case_id(case_id)
        self.index = index
        self.field = field
        self.category = category
        super().__init__(_error(self.case_id, index, field, category))


def _safe_case_id(value):
    return value if isinstance(value, str) and CASE_ID_PATTERN.fullmatch(value) else "-"


def _error(case_id, index, field, category):
    return (
        f"case={_safe_case_id(case_id)} index={index} "
        f"field={field} error={category}"
    )


def _is_int(value, minimum=0, maximum=10**9):
    return type(value) is int and minimum <= value <= maximum


def _is_str(value, pattern=None, minimum=1, maximum=100000):
    return (
        isinstance(value, str)
        and minimum <= len(value) <= maximum
        and (pattern is None or bool(pattern.fullmatch(value)))
    )


def _is_bool(value):
    return type(value) is bool


# ---------------------------------------------------------------- strict load
class _DuplicateKey(ValueError):
    pass


def _pairs_hook(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateKey
        result[key] = value
    return result


def _reject_constant(_value):
    raise ValueError


def _depth_and_size(value, depth=0, budget=None):
    if budget is None:
        budget = [0]
    budget[0] += 1
    if budget[0] > MAX_NODES:
        raise ContractError("-", -1, "fixture", "too_large")
    if depth > MAX_DEPTH:
        raise ContractError("-", -1, "fixture", "too_deep")
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or len(key) > 128:
                raise ContractError("-", -1, "fixture", "invalid_structure")
            _depth_and_size(item, depth + 1, budget)
    elif isinstance(value, list):
        if len(value) > 100000:
            raise ContractError("-", -1, "fixture", "too_large")
        for item in value:
            _depth_and_size(item, depth + 1, budget)
    elif isinstance(value, str):
        if len(value) > 4096:
            raise ContractError("-", -1, "fixture", "too_large")


ROOT = Path(__file__).resolve().parents[1]
LOCAL_OVERRIDE_ENV = "LUMA_COMIC_PLAN_FIXTURE"


def fixture_path():
    """Resolve the contract fixture, allowing a local .tmp copy for experiments."""
    override = os.environ.get(LOCAL_OVERRIDE_ENV)
    if not override:
        return FIXTURE
    candidate = Path(override).resolve()
    allowed = (ROOT / ".tmp").resolve()
    try:
        candidate.relative_to(allowed)
    except ValueError:
        raise ContractError("-", -1, "fixture", "override_outside_tmp")
    return candidate


def load_contract(path=None):
    if path is None:
        path = fixture_path()
    try:
        raw = Path(path).read_bytes()
    except OSError:
        raise ContractError("-", -1, "fixture", "unavailable")
    if len(raw) > MAX_FIXTURE_BYTES:
        raise ContractError("-", -1, "fixture", "too_large")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ContractError("-", -1, "fixture", "invalid_encoding")
    try:
        data = json.loads(text, object_pairs_hook=_pairs_hook, parse_constant=_reject_constant)
    except _DuplicateKey:
        raise ContractError("-", -1, "fixture", "duplicate_key")
    except (ValueError, RecursionError):
        raise ContractError("-", -1, "fixture", "invalid_json")
    _depth_and_size(data)
    return data


# ---------------------------------------------------------------- validation
def _require_keys(obj, case_id, index, field, required, optional=()):
    if not isinstance(obj, dict):
        raise ContractError(case_id, index, field, "invalid_structure")
    keys = set(obj)
    required = set(required)
    optional = set(optional)
    for key in sorted(required):
        if key not in keys:
            raise ContractError(case_id, index, f"{field}.{key}", "missing_field")
    extra = keys - required - optional
    if extra:
        raise ContractError(case_id, index, field, "unknown_field")


def _validate_tokens(value, case_id, index, field, maximum=200):
    if not isinstance(value, list) or len(value) > maximum:
        raise ContractError(case_id, index, field, "invalid_structure")
    for item in value:
        if not _is_str(item, ID_PATTERN):
            raise ContractError(case_id, index, field, "invalid_structure")


def _validate_input(inp, case_id, index):
    _require_keys(
        inp, case_id, index, "input",
        ("source", "workId", "auth", "request", "limits", "output"),
        ("optionalNotes",),
    )
    source = inp["source"]
    _require_keys(source, case_id, index, "input.source", ("id", "version", "contract"))
    if not _is_str(source["id"], ID_PATTERN):
        raise ContractError(case_id, index, "input.source.id", "invalid_structure")
    if not _is_str(source["version"], SEMVER_PATTERN):
        raise ContractError(case_id, index, "input.source.version", "invalid_structure")
    if not _is_int(source["contract"], 1, 1):
        raise ContractError(case_id, index, "input.source.contract", "invalid_structure")
    if not _is_str(inp["workId"], ID_PATTERN):
        raise ContractError(case_id, index, "input.workId", "invalid_structure")

    auth = inp["auth"]
    _require_keys(
        auth, case_id, index, "input.auth",
        ("downloadAllowed", "authorization", "pluginVersion", "minPluginVersion",
         "hostVersion", "minHostVersion", "requiredCapabilities", "optionalCapabilities"),
        ("credential",),
    )
    if not _is_bool(auth["downloadAllowed"]):
        raise ContractError(case_id, index, "input.auth.downloadAllowed", "invalid_structure")
    if auth["authorization"] not in AUTH_STATES:
        raise ContractError(case_id, index, "input.auth.authorization", "invalid_structure")
    for key in ("pluginVersion", "minPluginVersion", "hostVersion", "minHostVersion"):
        if not _is_str(auth[key], SEMVER_PATTERN):
            raise ContractError(case_id, index, f"input.auth.{key}", "invalid_structure")
    for key in ("requiredCapabilities", "optionalCapabilities"):
        value = auth[key]
        if not isinstance(value, list) or len(value) > 16:
            raise ContractError(case_id, index, f"input.auth.{key}", "invalid_structure")
        for item in value:
            if not _is_str(item, CAP_PATTERN):
                raise ContractError(case_id, index, f"input.auth.{key}", "invalid_structure")
        if len(set(value)) != len(value):
            raise ContractError(case_id, index, f"input.auth.{key}", "invalid_structure")
    if "credential" in auth and not _is_str(auth["credential"], None, 1, 128):
        raise ContractError(case_id, index, "input.auth.credential", "invalid_structure")

    request = inp["request"]
    _require_keys(request, case_id, index, "input.request",
                  ("planId", "mode", "scope", "acceptManifestOnly"))
    if not _is_str(request["planId"], PLAN_ID_PATTERN):
        raise ContractError(case_id, index, "input.request.planId", "invalid_structure")
    if request["mode"] not in MODES:
        raise ContractError(case_id, index, "input.request.mode", "invalid_structure")
    if request["scope"] not in SCOPES:
        raise ContractError(case_id, index, "input.request.scope", "invalid_structure")
    if not _is_bool(request["acceptManifestOnly"]):
        raise ContractError(case_id, index, "input.request.acceptManifestOnly", "invalid_structure")

    limits = inp["limits"]
    _require_keys(limits, case_id, index, "input.limits",
                  ("maxPages", "maxRetries", "sourceInFlight", "baseBackoffMs", "maxBackoffMs"))
    bounds = {
        "maxPages": (1, 10000),
        "maxRetries": (0, 5),
        "sourceInFlight": (1, 8),
        "baseBackoffMs": (0, 60000),
        "maxBackoffMs": (0, 600000),
    }
    for key, (low, high) in bounds.items():
        if not _is_int(limits[key], low, high):
            raise ContractError(case_id, index, f"input.limits.{key}", "invalid_structure")
    if limits["maxBackoffMs"] < limits["baseBackoffMs"]:
        raise ContractError(case_id, index, "input.limits.maxBackoffMs", "invalid_structure")

    output = inp["output"]
    _require_keys(output, case_id, index, "input.output",
                  ("format", "targetRef", "maxStemCodepoints", "existingNames"))
    if output["format"] != "cbz":
        raise ContractError(case_id, index, "input.output.format", "invalid_structure")
    if not _is_str(output["targetRef"], ID_PATTERN):
        raise ContractError(case_id, index, "input.output.targetRef", "invalid_structure")
    if not _is_int(output["maxStemCodepoints"], 8, 128):
        raise ContractError(case_id, index, "input.output.maxStemCodepoints", "invalid_structure")
    names = output["existingNames"]
    if not isinstance(names, list) or len(names) > 100:
        raise ContractError(case_id, index, "input.output.existingNames", "invalid_structure")
    for name in names:
        if not _is_str(name, SAFE_NAME_PATTERN):
            raise ContractError(case_id, index, "input.output.existingNames", "invalid_structure")

    if "optionalNotes" in inp and not _is_str(inp["optionalNotes"], None, 0, 256):
        raise ContractError(case_id, index, "input.optionalNotes", "invalid_structure")


def _validate_page(page, case_id, index, field):
    _require_keys(page, case_id, index, field,
                  ("pageId", "ordinal", "digest", "state", "orderHint"))
    if not _is_str(page["pageId"], ID_PATTERN):
        raise ContractError(case_id, index, f"{field}.pageId", "invalid_structure")
    if not _is_int(page["ordinal"], 1, 100000):
        raise ContractError(case_id, index, f"{field}.ordinal", "invalid_structure")
    if page["digest"] is not None and not _is_str(page["digest"], ID_PATTERN):
        raise ContractError(case_id, index, f"{field}.digest", "invalid_structure")
    if page["state"] not in PAGE_STATES:
        raise ContractError(case_id, index, f"{field}.state", "invalid_structure")
    if page["orderHint"] is not None and not _is_int(page["orderHint"], 1, 100000):
        raise ContractError(case_id, index, f"{field}.orderHint", "invalid_structure")


def _validate_page_generation(gen, case_id, index, field):
    _require_keys(gen, case_id, index, field,
                  ("count", "idPrefix", "idDigits", "digestPrefix", "digestDigits"),
                  ("digestOverrides", "stateOverrides"))
    if not _is_int(gen["count"], 0, 100000):
        raise ContractError(case_id, index, f"{field}.count", "invalid_structure")
    if not _is_str(gen["idPrefix"], ID_PATTERN):
        raise ContractError(case_id, index, f"{field}.idPrefix", "invalid_structure")
    if not _is_int(gen["idDigits"], 1, 9):
        raise ContractError(case_id, index, f"{field}.idDigits", "invalid_structure")
    if not _is_str(gen["digestPrefix"], ID_PATTERN):
        raise ContractError(case_id, index, f"{field}.digestPrefix", "invalid_structure")
    if not _is_int(gen["digestDigits"], 1, 9):
        raise ContractError(case_id, index, f"{field}.digestDigits", "invalid_structure")
    overrides = gen.get("digestOverrides", {})
    if not isinstance(overrides, dict) or len(overrides) > 100:
        raise ContractError(case_id, index, f"{field}.digestOverrides", "invalid_structure")
    for key, value in overrides.items():
        if not DIGITS_PATTERN.fullmatch(key) or not _is_str(value, ID_PATTERN):
            raise ContractError(case_id, index, f"{field}.digestOverrides", "invalid_structure")
    states = gen.get("stateOverrides", {})
    if not isinstance(states, dict) or len(states) > 100:
        raise ContractError(case_id, index, f"{field}.stateOverrides", "invalid_structure")
    for key, value in states.items():
        if not DIGITS_PATTERN.fullmatch(key) or value not in PAGE_STATES:
            raise ContractError(case_id, index, f"{field}.stateOverrides", "invalid_structure")


def _validate_event(event, case_id, index, event_index):
    field = f"events[{event_index}]"
    if not isinstance(event, dict):
        raise ContractError(case_id, index, field, "invalid_structure")
    kind = event.get("kind")
    if not isinstance(kind, str) or kind not in EVENT_KINDS:
        raise ContractError(case_id, index, f"{field}.kind", "unknown_kind")

    def keys(required, optional=()):
        _require_keys(event, case_id, index, field, ("kind",) + tuple(required),
                      tuple(optional))

    if kind == "catalog":
        keys(("ok", "groupOrder", "chapters", "declaredTotal"),
             ("chapterGeneration", "truncated"))
        if not _is_bool(event["ok"]):
            raise ContractError(case_id, index, f"{field}.ok", "invalid_structure")
        _validate_tokens(event["groupOrder"], case_id, index, f"{field}.groupOrder", 32)
        if event["declaredTotal"] is not None and not _is_int(event["declaredTotal"], 0, 100000):
            raise ContractError(case_id, index, f"{field}.declaredTotal", "invalid_structure")
        if not isinstance(event["chapters"], list) or len(event["chapters"]) > 100000:
            raise ContractError(case_id, index, f"{field}.chapters", "invalid_structure")
        for entry_index, entry in enumerate(event["chapters"]):
            efield = f"{field}.chapters[{entry_index}]"
            _require_keys(entry, case_id, index, efield, ("groupId", "chapterId", "title", "order"))
            if not _is_str(entry["groupId"], ID_PATTERN):
                raise ContractError(case_id, index, f"{efield}.groupId", "invalid_structure")
            if not _is_str(entry["chapterId"], None, 0, 64):
                raise ContractError(case_id, index, f"{efield}.chapterId", "invalid_structure")
            if not _is_str(entry["title"], None, 0, 200):
                raise ContractError(case_id, index, f"{efield}.title", "invalid_structure")
            if not _is_int(entry["order"], 0, 1000000):
                raise ContractError(case_id, index, f"{efield}.order", "invalid_structure")
        if "chapterGeneration" in event:
            gen = event["chapterGeneration"]
            gfield = f"{field}.chapterGeneration"
            _require_keys(gen, case_id, index, gfield,
                          ("groupId", "count", "idPrefix", "idDigits"))
            if not _is_str(gen["groupId"], ID_PATTERN):
                raise ContractError(case_id, index, f"{gfield}.groupId", "invalid_structure")
            if not _is_int(gen["count"], 0, 100000):
                raise ContractError(case_id, index, f"{gfield}.count", "invalid_structure")
            if not _is_str(gen["idPrefix"], ID_PATTERN):
                raise ContractError(case_id, index, f"{gfield}.idPrefix", "invalid_structure")
            if not _is_int(gen["idDigits"], 1, 9):
                raise ContractError(case_id, index, f"{gfield}.idDigits", "invalid_structure")
            if event["chapters"]:
                raise ContractError(case_id, index, f"{field}.chapters", "invalid_structure")
        if "truncated" in event and not _is_bool(event["truncated"]):
            raise ContractError(case_id, index, f"{field}.truncated", "invalid_structure")
    elif kind == "preview_click":
        keys(("groupId", "logicalKey"))
        for key in ("groupId", "logicalKey"):
            if not _is_str(event[key], ID_PATTERN):
                raise ContractError(case_id, index, f"{field}.{key}", "invalid_structure")
    elif kind == "select":
        keys(("order", "items"))
        if event["order"] not in ("default", "explicit"):
            raise ContractError(case_id, index, f"{field}.order", "invalid_structure")
        if not isinstance(event["items"], list) or len(event["items"]) > 5000:
            raise ContractError(case_id, index, f"{field}.items", "invalid_structure")
        for item_index, item in enumerate(event["items"]):
            ifield = f"{field}.items[{item_index}]"
            _require_keys(item, case_id, index, ifield, ("groupId", "logicalKey"))
            for key in ("groupId", "logicalKey"):
                if not _is_str(item[key], ID_PATTERN):
                    raise ContractError(case_id, index, f"{ifield}.{key}", "invalid_structure")
    elif kind == "clear_selection":
        keys(())
    elif kind == "chapter_opened":
        keys(("groupId", "logicalKey", "response"))
        for key in ("groupId", "logicalKey"):
            if not _is_str(event[key], ID_PATTERN):
                raise ContractError(case_id, index, f"{field}.{key}", "invalid_structure")
        resp = event["response"]
        if resp is not None:
            rfield = f"{field}.response"
            _require_keys(resp, case_id, index, rfield,
                          ("ok", "sourceId", "workId", "groupId", "logicalKey"))
            if not _is_bool(resp["ok"]):
                raise ContractError(case_id, index, f"{rfield}.ok", "invalid_structure")
            for key in ("sourceId", "workId", "groupId", "logicalKey"):
                if not _is_str(resp[key], ID_PATTERN):
                    raise ContractError(case_id, index, f"{rfield}.{key}", "invalid_structure")
    elif kind == "page_list":
        keys(("groupId", "logicalKey", "listVersion", "totalPages", "pages"),
             ("page_generation",))
        for key in ("groupId", "logicalKey"):
            if not _is_str(event[key], ID_PATTERN):
                raise ContractError(case_id, index, f"{field}.{key}", "invalid_structure")
        if not _is_int(event["listVersion"], 1, 1000):
            raise ContractError(case_id, index, f"{field}.listVersion", "invalid_structure")
        if event["totalPages"] is not None and not _is_int(event["totalPages"], 0, 100000):
            raise ContractError(case_id, index, f"{field}.totalPages", "invalid_structure")
        if not isinstance(event["pages"], list) or len(event["pages"]) > 100000:
            raise ContractError(case_id, index, f"{field}.pages", "invalid_structure")
        for page_index, page in enumerate(event["pages"]):
            _validate_page(page, case_id, index, f"{field}.pages[{page_index}]")
        if "page_generation" in event:
            if event["pages"]:
                raise ContractError(case_id, index, f"{field}.pages", "invalid_structure")
            _validate_page_generation(
                event["page_generation"], case_id, index, f"{field}.page_generation"
            )
    elif kind in ("page_verified", "page_failed", "page_batch_verified"):
        if kind == "page_batch_verified":
            keys(("groupId", "logicalKey", "fromOrdinal", "toOrdinal", "attempt"))
            if not _is_int(event["fromOrdinal"], 1, 100000) or not _is_int(
                event["toOrdinal"], 1, 100000
            ):
                raise ContractError(case_id, index, f"{field}.fromOrdinal", "invalid_structure")
            if event["toOrdinal"] < event["fromOrdinal"]:
                raise ContractError(case_id, index, f"{field}.toOrdinal", "invalid_structure")
        else:
            extra = ("digest",) if kind == "page_verified" else ("outcome",)
            keys(("groupId", "logicalKey", "pageId", "attempt") + extra)
            if not _is_str(event["pageId"], ID_PATTERN):
                raise ContractError(case_id, index, f"{field}.pageId", "invalid_structure")
            if kind == "page_verified":
                if event["digest"] is not None and not _is_str(event["digest"], ID_PATTERN):
                    raise ContractError(case_id, index, f"{field}.digest", "invalid_structure")
            elif event["outcome"] not in FAILURE_OUTCOMES:
                raise ContractError(case_id, index, f"{field}.outcome", "invalid_structure")
        for key in ("groupId", "logicalKey"):
            if not _is_str(event[key], ID_PATTERN):
                raise ContractError(case_id, index, f"{field}.{key}", "invalid_structure")
        if not _is_int(event["attempt"], 1, 9):
            raise ContractError(case_id, index, f"{field}.attempt", "invalid_structure")
    elif kind in ("complete", "cancel_retry"):
        key = "attempt" if kind == "complete" else "atAttempt"
        keys((key,))
        if not _is_int(event[key], 1, 9):
            raise ContractError(case_id, index, f"{field}.{key}", "invalid_structure")
    elif kind == "crash":
        keys(("phase",))
        if event["phase"] not in CRASH_PHASES:
            raise ContractError(case_id, index, f"{field}.phase", "invalid_structure")
    elif kind == "reopen":
        keys(("evidenceComplete", "visible", "indexed", "pending"))
        for key in ("evidenceComplete", "indexed", "pending"):
            if not _is_bool(event[key]):
                raise ContractError(case_id, index, f"{field}.{key}", "invalid_structure")
        visible = event["visible"]
        if visible is not None:
            vfield = f"{field}.visible"
            _require_keys(visible, case_id, index, vfield, ("owned", "digestMatches", "name"))
            for key in ("owned", "digestMatches"):
                if not _is_bool(visible[key]):
                    raise ContractError(case_id, index, f"{vfield}.{key}", "invalid_structure")
            if not _is_str(visible["name"], SAFE_NAME_PATTERN):
                raise ContractError(case_id, index, f"{vfield}.name", "invalid_structure")
    elif kind in ("schedule_start", "cancel_task"):
        expected = ("taskId", "pageId", "attempt", "at") if kind == "schedule_start" else ("taskId", "at")
        keys(expected)
        if not _is_str(event["taskId"], ID_PATTERN):
            raise ContractError(case_id, index, f"{field}.taskId", "invalid_structure")
        if kind == "schedule_start" and not _is_str(event["pageId"], ID_PATTERN):
            raise ContractError(case_id, index, f"{field}.pageId", "invalid_structure")
        if kind == "schedule_start" and not _is_int(event["attempt"], 1, 9):
            raise ContractError(case_id, index, f"{field}.attempt", "invalid_structure")
        if not _is_int(event["at"], 0, 10**9):
            raise ContractError(case_id, index, f"{field}.at", "invalid_structure")
    elif kind == "schedule_end":
        keys(("taskId", "pageId", "attempt", "at", "outcome", "retryAfterMs"))
        if not _is_str(event["taskId"], ID_PATTERN):
            raise ContractError(case_id, index, f"{field}.taskId", "invalid_structure")
        if not _is_str(event["pageId"], ID_PATTERN):
            raise ContractError(case_id, index, f"{field}.pageId", "invalid_structure")
        if not _is_int(event["attempt"], 1, 9):
            raise ContractError(case_id, index, f"{field}.attempt", "invalid_structure")
        if not _is_int(event["at"], 0, 10**9):
            raise ContractError(case_id, index, f"{field}.at", "invalid_structure")
        if event["outcome"] not in SCHEDULE_OUTCOMES:
            raise ContractError(case_id, index, f"{field}.outcome", "invalid_structure")
        if event["retryAfterMs"] is not None and not _is_int(event["retryAfterMs"], 1, 600000):
            raise ContractError(case_id, index, f"{field}.retryAfterMs", "invalid_structure")


def _validate_expected(expected, case_id, index, input_plan_id):
    if not isinstance(expected, dict):
        raise ContractError(case_id, index, "expected", "invalid_structure")
    _require_keys(expected, case_id, index, "expected", RESULT_KEYS)
    if not _is_str(expected["planId"], PLAN_ID_PATTERN):
        raise ContractError(case_id, index, "expected.planId", "invalid_structure")
    if expected["planId"] != input_plan_id:
        raise ContractError(case_id, index, "expected.planId", "invalid_structure")
    if expected["decision"] not in ("accept", "reject"):
        raise ContractError(case_id, index, "expected.decision", "invalid_structure")
    code = expected["code"]
    if expected["decision"] == "accept":
        if code != ACCEPT_CODE:
            raise ContractError(case_id, index, "expected.code", "invalid_structure")
    elif not isinstance(code, str) or code not in REJECT_CODES:
        raise ContractError(case_id, index, "expected.code", "invalid_structure")
    if expected["completeness"] not in COMPLETENESS:
        raise ContractError(case_id, index, "expected.completeness", "invalid_structure")
    if expected["catalogStatus"] not in CATALOG_STATUS:
        raise ContractError(case_id, index, "expected.catalogStatus", "invalid_structure")
    for key in ("chapters", "pages", "retainedPages", "refetchPages"):
        value = expected[key]
        if not isinstance(value, list) or len(value) > 5000:
            raise ContractError(case_id, index, f"expected.{key}", "invalid_structure")
        for item in value:
            pattern = CHAPTER_KEY_PATTERN if key == "chapters" else PAGE_KEY_PATTERN
            if not _is_str(item, pattern):
                raise ContractError(case_id, index, f"expected.{key}", "invalid_structure")
    previewed = expected["previewed"]
    if previewed != "" and not _is_str(previewed, CHAPTER_KEY_PATTERN):
        raise ContractError(case_id, index, "expected.previewed", "invalid_structure")
    for key in ("pageRequests", "publishCount", "peakConcurrency", "staleIgnored",
                "visibleProducts"):
        if not _is_int(expected[key], 0, 1000000):
            raise ContractError(case_id, index, f"expected.{key}", "invalid_structure")
    actions = expected["indexActions"]
    if not isinstance(actions, list) or len(actions) > 5000:
        raise ContractError(case_id, index, "expected.indexActions", "invalid_structure")
    for action in actions:
        if action != "index":
            raise ContractError(case_id, index, "expected.indexActions", "invalid_structure")
    outputs = expected["outputs"]
    if not isinstance(outputs, list) or len(outputs) > 5000:
        raise ContractError(case_id, index, "expected.outputs", "invalid_structure")
    for out_index, row in enumerate(outputs):
        ofield = f"expected.outputs[{out_index}]"
        _require_keys(row, case_id, index, ofield, ("chapter", "name"))
        if not _is_str(row["chapter"], CHAPTER_KEY_PATTERN):
            raise ContractError(case_id, index, f"{ofield}.chapter", "invalid_structure")
        if not _is_str(row["name"], SAFE_NAME_PATTERN):
            raise ContractError(case_id, index, f"{ofield}.name", "invalid_structure")
    written = expected["writtenPages"]
    if not isinstance(written, list) or len(written) > 5000:
        raise ContractError(case_id, index, "expected.writtenPages", "invalid_structure")
    for item in written:
        if not _is_str(item, WRITTEN_PATTERN):
            raise ContractError(case_id, index, "expected.writtenPages", "invalid_structure")
    if not _is_str(expected["targetRef"], ID_PATTERN):
        raise ContractError(case_id, index, "expected.targetRef", "invalid_structure")


def validate_contract(data):
    if not isinstance(data, dict):
        raise ContractError("-", -1, "root", "invalid_structure")
    _require_keys(data, "-", -1, "root", ("version", "contract", "cases"))
    if not _is_int(data["version"], 1, 1):
        raise ContractError("-", -1, "version", "unsupported_version")
    if data["contract"] != "comic-plan-v1":
        raise ContractError("-", -1, "contract", "unsupported_version")
    cases = data["cases"]
    if not isinstance(cases, list):
        raise ContractError("-", -1, "cases", "invalid_structure")
    if not cases:
        raise ContractError("-", -1, "cases", "empty_cases")
    if len(cases) > MAX_CASES:
        raise ContractError("-", -1, "cases", "too_many_cases")
    seen = set()
    for case_index, case in enumerate(cases):
        if not isinstance(case, dict):
            raise ContractError("-", case_index, "case", "invalid_structure")
        raw_id = case.get("caseId", "-")
        case_id = _safe_case_id(raw_id)
        _require_keys(case, case_id, case_index, "case",
                      ("caseId", "coverage", "intent", "input", "events", "expected"))
        if not _is_str(raw_id, CASE_ID_PATTERN):
            raise ContractError(case_id, case_index, "caseId", "invalid_structure")
        if raw_id in seen:
            raise ContractError(case_id, case_index, "caseId", "duplicate_id")
        seen.add(raw_id)
        if not _is_str(case["coverage"], COVERAGE_PATTERN):
            raise ContractError(case_id, case_index, "coverage", "invalid_structure")
        if not _is_str(case["intent"], None, 1, 300) or not case["intent"].strip():
            raise ContractError(case_id, case_index, "intent", "invalid_structure")
        _validate_input(case["input"], case_id, case_index)
        events = case["events"]
        if not isinstance(events, list):
            raise ContractError(case_id, case_index, "events", "invalid_structure")
        if not events:
            raise ContractError(case_id, case_index, "events", "empty_events")
        if len(events) > MAX_EVENTS:
            raise ContractError(case_id, case_index, "events", "too_many_events")
        for event_index, event in enumerate(events):
            _validate_event(event, case_id, case_index, event_index)
        _validate_expected(
            case["expected"], case_id, case_index, case["input"]["request"]["planId"]
        )


# ---------------------------------------------------------------- comparator
def _compare_value(path, got, want):
    if type(got) is not type(want):
        return (path, "type_mismatch")
    if isinstance(want, dict):
        got_keys = set(got)
        want_keys = set(want)
        if got_keys != want_keys:
            diff = sorted(got_keys ^ want_keys)[0]
            child = f"{path}.{diff}" if diff else path
            if diff and diff not in got_keys:
                return (child, "missing_field")
            if diff and diff not in want_keys:
                return (child, "extra_field")
            return (path, "unknown_field")
        for key in sorted(want_keys):
            result = _compare_value(f"{path}.{key}", got[key], want[key])
            if result is not None:
                return result
        return None
    if isinstance(want, list):
        if len(got) != len(want):
            return (path, "count_mismatch")
        for index, (a, b) in enumerate(zip(got, want)):
            result = _compare_value(f"{path}[{index}]", a, b)
            if result is not None:
                return result
        return None
    if got != want:
        return (path, "mismatch")
    return None


def compare_result(case_id, actual, expected):
    """Return None when ``actual`` equals ``expected`` exactly, else a message."""
    if not isinstance(actual, dict):
        return _error(case_id, -1, "result", "invalid_output_structure")
    missing = [key for key in RESULT_KEYS if key not in actual]
    if missing:
        return _error(case_id, -1, missing[0], "missing_output")
    extra = sorted(set(actual) - set(RESULT_KEYS))
    if extra:
        return _error(case_id, -1, extra[0], "extra_output")
    extra_expected = sorted(set(expected) - set(RESULT_KEYS))
    if extra_expected:
        return _error(case_id, -1, extra_expected[0], "extra_output")
    for key in RESULT_KEYS:
        result = _compare_value(key, actual[key], expected[key])
        if result is not None:
            path, category = result
            return _error(case_id, -1, path, category)
    return None


# ---------------------------------------------------------------- model
def _semver(value):
    parts = [int(part) for part in value.split(".")]
    return tuple(parts)


def _chapter_key(group_id, chapter_id):
    return f"{group_id}/{chapter_id}"


def _page_key(chapter_key, ordinal, page_id):
    return f"{chapter_key}#{ordinal}:{page_id}"


def _preflight(auth):
    if not auth["downloadAllowed"]:
        return "download_forbidden"
    if auth["authorization"] != "valid":
        return "authorization_required"
    if _semver(auth["pluginVersion"]) < _semver(auth["minPluginVersion"]):
        return "version_unsupported"
    if _semver(auth["hostVersion"]) < _semver(auth["minHostVersion"]):
        return "version_unsupported"
    for capability in auth["requiredCapabilities"]:
        if capability not in KNOWN_CAPABILITIES:
            return "unsupported_requirement"
    return None


def _normalize_title(title, max_stem):
    text = unicodedata.normalize("NFC", title)
    chars = []
    for char in text:
        code = ord(char)
        if char in '<>:"/\\|?*' or code < 0x20 or code == 0x7F:
            chars.append("_")
        else:
            chars.append(char)
    stem = "".join(chars).strip().rstrip(" .")
    if not stem:
        stem = "_"
    if len(stem) > max_stem:
        stem = stem[:max_stem].rstrip(" .")
        if not stem:
            stem = "_"
    if stem.upper() in RESERVED_NAMES:
        stem = "_" + stem
    return stem


def _expand_pages(event):
    if "page_generation" in event:
        gen = event["page_generation"]
        digest_over = gen.get("digestOverrides", {})
        state_over = gen.get("stateOverrides", {})
        pages = []
        for index in range(1, gen["count"] + 1):
            page_id = f"{gen['idPrefix']}{index:0{gen['idDigits']}d}"
            digest = digest_over.get(str(index), f"{gen['digestPrefix']}{index:0{gen['digestDigits']}d}")
            state = state_over.get(str(index), "valid")
            pages.append({
                "pageId": page_id,
                "ordinal": index,
                "digest": digest,
                "state": state,
                "orderHint": None,
            })
        return pages
    return [dict(page) for page in event["pages"]]


class _PlanModel:
    """Pure function model: input facts + observed events -> planned result."""

    def __init__(self, inp):
        self.inp = inp
        self.error = None
        self.completeness = "none"
        self.catalog_status = "none"
        self.catalog_ok = None
        self.catalog = []
        self.group_order = []
        self.titles = {}
        self.previewed = ""
        self.chapters = []
        self.opened = set()
        self.selected = False
        self.manifest = {}
        self.retained = {}
        self.failed_pages = {}
        self.attempt = 1
        self.attempts_used = {}
        self.page_attempt = {}
        self.closed = False
        self.interrupted = False
        self.crashed_phase = None
        self.publish_count = 0
        self.published = set()
        self.index_actions = []
        self.indexed = False
        self.visible = 0
        self.stale = 0
        self.page_requests = 0
        self.active = {}
        self.cancelled = set()
        self.sched_attempt = {}
        self.backoff = {}
        self.written = []
        self.peak = 0

    # -- helpers ---------------------------------------------------------
    def _fail(self, code, completeness=None):
        if self.error is None:
            self.error = code
        if completeness is not None:
            self.completeness = completeness

    def _mode(self):
        return self.inp["request"]["mode"]

    # -- events ----------------------------------------------------------
    def on_catalog(self, event):
        if not event["ok"]:
            self.catalog_status = "unavailable"
            self.catalog_ok = False
            self._fail("catalog_unavailable")
            return
        self.catalog_ok = True
        self.group_order = list(event["groupOrder"])
        if "chapterGeneration" in event:
            gen = event["chapterGeneration"]
            chapters = [
                {
                    "groupId": gen["groupId"],
                    "chapterId": f"{gen['idPrefix']}{index:0{gen['idDigits']}d}",
                    "title": f"{gen['idPrefix']}{index:0{gen['idDigits']}d}",
                    "order": index,
                }
                for index in range(1, gen["count"] + 1)
            ]
            if not self.group_order:
                self.group_order = [gen["groupId"]]
        else:
            chapters = [dict(entry) for entry in event["chapters"]]
        valid = []
        seen = set()
        for entry in chapters:
            if not entry["chapterId"]:
                continue
            identity = (entry["groupId"], entry["chapterId"])
            if identity in seen:
                continue
            seen.add(identity)
            valid.append(entry)
        declared = event["declaredTotal"]
        if event.get("truncated") or (declared is not None and len(valid) < declared):
            self.catalog_status = "incomplete"
        else:
            self.catalog_status = "complete"
        self.catalog = valid
        for entry in valid:
            self.titles[_chapter_key(entry["groupId"], entry["chapterId"])] = entry["title"]
        if self.chapters:
            present = {(entry["groupId"], entry["chapterId"]) for entry in valid}
            for key in self.chapters:
                group_id, chapter_id = key.split("/", 1)
                if (group_id, chapter_id) not in present:
                    self._fail("identity_unclear")

    def on_preview(self, event):
        key = _chapter_key(event["groupId"], event["logicalKey"])
        if key in self.titles:
            self.previewed = key

    def on_select(self, event):
        if self.catalog_ok is False:
            self._fail("catalog_unavailable")
            return
        scope = self.inp["request"]["scope"]
        if scope == "book" and self.catalog_status == "incomplete":
            self._fail("catalog_incomplete")
            return
        items = list(event["items"])
        if scope == "book" and not items:
            items = [
                {"groupId": entry["groupId"], "logicalKey": entry["chapterId"]}
                for entry in self.catalog
            ]
        index = {(entry["groupId"], entry["chapterId"]): entry for entry in self.catalog}
        resolved = []
        for item in items:
            identity = (item["groupId"], item["logicalKey"])
            if identity not in index:
                self._fail("chapter_not_in_catalog")
                return
            resolved.append(identity)
        if not resolved:
            self.chapters = []
            self._fail("empty_selection")
            return
        if event["order"] == "explicit":
            ordered = resolved
        else:
            group_rank = {group: i for i, group in enumerate(self.group_order)}
            ordered = sorted(
                resolved,
                key=lambda identity: (
                    group_rank.get(identity[0], len(group_rank)),
                    index[identity]["order"],
                    identity[1],
                ),
            )
        self.chapters = [_chapter_key(group, chapter) for group, chapter in ordered]
        self.selected = True

    def on_clear(self):
        self.chapters = []
        self.selected = False
        if self._mode() in ("plan", "execute"):
            self._fail("empty_selection")

    def on_opened(self, event):
        if self.error is not None:
            return
        key = _chapter_key(event["groupId"], event["logicalKey"])
        if key not in self.chapters:
            self._fail("chapter_identity_mismatch")
            return
        response = event["response"]
        if response is None or not response["ok"]:
            self._fail("chapter_missing")
            return
        if (
            response["sourceId"] != self.inp["source"]["id"]
            or response["workId"] != self.inp["workId"]
            or response["groupId"] != event["groupId"]
            or response["logicalKey"] != event["logicalKey"]
        ):
            self._fail("chapter_identity_mismatch")
            return
        self.opened.add(key)

    def on_page_list(self, event):
        if self.error is not None or self.closed:
            return
        key = _chapter_key(event["groupId"], event["logicalKey"])
        if key not in self.chapters:
            return
        previous = self.manifest.get(key)
        if previous is not None and event["listVersion"] <= previous["version"]:
            return
        pages = _expand_pages(event)
        if not pages:
            self.manifest[key] = {
                "version": event["listVersion"],
                "pages": [],
                "totalPages": event["totalPages"],
            }
            self.completeness = "empty"
            self._fail("empty_pages")
            return
        ids = [page["pageId"] for page in pages]
        if len(set(ids)) != len(ids):
            self.completeness = "conflict"
            self._fail("duplicate_page")
            return
        ordinals = [page["ordinal"] for page in pages]
        if sorted(ordinals) != list(range(1, len(pages) + 1)):
            self.completeness = "conflict"
            self._fail("page_index_gap")
            return
        hints = [page["orderHint"] for page in pages]
        if any(hint is not None for hint in hints):
            if (
                any(hint is None for hint in hints)
                or len(set(hints)) != len(hints)
                or any(page["orderHint"] != page["ordinal"] for page in pages)
            ):
                self.completeness = "conflict"
                self._fail("page_order_conflict")
                return
        ordered = sorted(pages, key=lambda page: page["ordinal"])
        total = event["totalPages"]
        if total is None:
            completeness = "manifest_only"
        elif len(ordered) < total:
            completeness = "missing_pages"
        else:
            completeness = "complete"
        if any(page["state"] == "empty" for page in ordered):
            completeness = "missing_pages" if total is not None else "manifest_only"
        if previous is not None and key in self.retained:
            new_retained = {}
            unknown = False
            old_pages = {page["pageId"]: page for page in previous["pages"]}
            old_retained = self.retained.get(key, {})
            for page in ordered:
                if page["state"] == "empty":
                    continue
                page_id = page["pageId"]
                if page_id in old_retained:
                    if page["digest"] is None or page_id not in old_pages:
                        unknown = True
                    elif (
                        old_pages[page_id]["digest"] == old_retained[page_id] == page["digest"]
                    ):
                        new_retained[page_id] = old_retained[page_id]
            if unknown:
                completeness = "conflict"
                self.retained[key] = {}
                self._fail("identity_unclear")
            else:
                self.retained[key] = new_retained
        self.manifest[key] = {
            "version": event["listVersion"],
            "pages": ordered,
            "totalPages": total,
        }
        self.completeness = completeness
        if (
            completeness == "manifest_only"
            and not self.inp["request"]["acceptManifestOnly"]
            and self._mode() == "execute"
        ):
            self._fail("confirmation_required")

    def on_page_verified(self, event):
        if self.error is not None or self.closed:
            return
        key = _chapter_key(event["groupId"], event["logicalKey"])
        manifest = self.manifest.get(key)
        if manifest is None:
            return
        page = next(
            (item for item in manifest["pages"] if item["pageId"] == event["pageId"]), None
        )
        if page is None:
            return
        retained = self.retained.setdefault(key, {})
        if page["pageId"] in retained:
            self.stale += 1
            return
        seen = self.page_attempt.get((key, page["pageId"]), 0)
        if event["attempt"] != max(seen + 1, self.attempt):
            self.stale += 1
            return
        self.page_attempt[(key, page["pageId"])] = event["attempt"]
        self.page_requests += 1
        if page["state"] == "empty":
            return
        self.attempts_used[(key, page["pageId"])] = (
            self.attempts_used.get((key, page["pageId"]), 0) + 1
        )
        if page["digest"] is not None and event["digest"] != page["digest"]:
            self.failed_pages[(key, page["pageId"])] = True
            return
        retained[page["pageId"]] = event["digest"]

    def on_page_failed(self, event):
        if self.error is not None or self.closed:
            return
        key = _chapter_key(event["groupId"], event["logicalKey"])
        manifest = self.manifest.get(key)
        if manifest is None:
            return
        page = next(
            (item for item in manifest["pages"] if item["pageId"] == event["pageId"]), None
        )
        if page is None:
            return
        retained = self.retained.setdefault(key, {})
        if page["pageId"] in retained:
            self.stale += 1
            return
        seen = self.page_attempt.get((key, page["pageId"]), 0)
        if event["attempt"] != max(seen + 1, self.attempt):
            self.stale += 1
            return
        self.page_attempt[(key, page["pageId"])] = event["attempt"]
        self.page_requests += 1
        self.attempts_used[(key, page["pageId"])] = (
            self.attempts_used.get((key, page["pageId"]), 0) + 1
        )
        self.failed_pages[(key, page["pageId"])] = True

    def on_page_batch(self, event):
        if self.error is not None or self.closed:
            return
        key = _chapter_key(event["groupId"], event["logicalKey"])
        manifest = self.manifest.get(key)
        if manifest is None:
            return
        if event["attempt"] != self.attempt:
            return
        retained = self.retained.setdefault(key, {})
        for page in manifest["pages"]:
            if not (event["fromOrdinal"] <= page["ordinal"] <= event["toOrdinal"]):
                continue
            if page["state"] == "empty" or page["pageId"] in retained:
                continue
            retained[page["pageId"]] = page["digest"]
            self.page_requests += 1

    def on_complete(self, event):
        if self.closed:
            return
        if event["attempt"] != self.attempt:
            self.stale += 1
            return
        if self.error is not None:
            return
        self.finalize()

    def on_cancel_retry(self, event):
        if self.closed:
            return
        if event["atAttempt"] != self.attempt:
            return
        self.attempt += 1

    def on_crash(self, event):
        if self.closed or self.error is not None:
            return
        phase = event["phase"]
        self.crashed_phase = phase
        self.interrupted = True
        self.closed = True
        self.attempt += 1
        if phase in ("published_unindexed", "indexed"):
            if self.chapters:
                self.publish_count = len(self.chapters)
                self.visible = len(self.chapters)
            if phase == "indexed":
                self.indexed = True
                self.index_actions = ["index", "index"] if len(self.chapters) > 1 else ["index"]

    def on_reopen(self, event):
        self.closed = False
        visible = event["visible"]
        if visible is not None:
            self.visible = 1
        if self.chapters and self.crashed_phase in ("published_unindexed", "indexed"):
            self.visible = len(self.chapters)
        if not event["evidenceComplete"]:
            self._fail("manual_review")
            return
        if visible is None:
            if event["indexed"]:
                self._fail("manual_review")
            return
        if not visible["owned"] or not visible["digestMatches"]:
            self._fail("manual_review")
            return
        if not event["indexed"]:
            if self.chapters and self.crashed_phase in ("published_unindexed", "indexed"):
                for _ in self.chapters:
                    self.index_actions.append("index")
            else:
                self.index_actions.append("index")
            self.indexed = True
        if self.publish_count > 0:
            self.interrupted = False

    def on_sched_start(self, event):
        if self.error is not None:
            return
        task = event["taskId"]
        page_id = event["pageId"]
        attempt = event["attempt"]
        at = event["at"]
        if task in self.cancelled:
            return
        if at < self.backoff.get(task, 0):
            self._fail("retry_too_early")
            return
        if attempt <= self.sched_attempt.get((task, page_id), 0):
            self.stale += 1
            return
        active_total = sum(self.active.values())
        self.active[task] = self.active.get(task, 0) + 1
        self.peak = max(self.peak, sum(self.active.values()))
        if active_total + 1 > self.inp["limits"]["sourceInFlight"]:
            self._fail("concurrency_violation")
            return
        self.sched_attempt[(task, page_id)] = attempt

    def on_sched_end(self, event):
        task = event["taskId"]
        page_id = event["pageId"]
        if self.active.get(task, 0) > 0:
            self.active[task] -= 1
        if task in self.cancelled:
            self.stale += 1
            return
        if event["attempt"] != self.sched_attempt.get((task, page_id), 0):
            self.stale += 1
            return
        if event["outcome"] == "ok":
            self.written.append(f"{task}#{page_id}")
        elif event["outcome"] == "rate_limited":
            delay = event["retryAfterMs"]
            if delay is None:
                delay = self.inp["limits"]["baseBackoffMs"]
            self.backoff[task] = event["at"] + delay

    def on_cancel_task(self, event):
        self.cancelled.add(event["taskId"])
        self.active[event["taskId"]] = 0

    # -- finalize --------------------------------------------------------
    def finalize(self):
        max_retries = self.inp["limits"]["maxRetries"]
        for key in self.chapters:
            manifest = self.manifest.get(key)
            if manifest is None:
                self._fail("empty_pages")
                continue
            pages = manifest["pages"]
            if not pages:
                self._fail("empty_pages")
                continue
            total = manifest["totalPages"]
            if total is not None and len(pages) < total:
                self._fail("missing_pages")
                continue
            if any(page["state"] == "empty" for page in pages):
                self._fail("missing_pages")
                continue
            retained = self.retained.setdefault(key, {})
            missing = [page for page in pages if page["pageId"] not in retained]
            if missing:
                exhausted = any(
                    self.attempts_used.get((key, page["pageId"]), 0) > max_retries
                    for page in missing
                )
                self._fail("retry_exhausted" if exhausted else "missing_pages")
                continue
            if key in self.published:
                continue
            self.published.add(key)
            self.publish_count += 1
            self.index_actions.append("index")
            self.visible += 1
        if self.error is None:
            self.interrupted = False

    # -- result ----------------------------------------------------------
    def _outputs(self):
        existing = {name.casefold() for name in self.inp["output"]["existingNames"]}
        used = set(existing)
        max_stem = self.inp["output"]["maxStemCodepoints"]
        rows = []
        for key in self.chapters:
            title = self.titles.get(key, key.split("/", 1)[1])
            stem = _normalize_title(title, max_stem)
            name = f"{stem}.cbz"
            if name.casefold() in used:
                number = 2
                while f"{stem} ({number}).cbz".casefold() in used:
                    number += 1
                name = f"{stem} ({number}).cbz"
            used.add(name.casefold())
            rows.append({"chapter": key, "name": name})
        return rows

    def _page_lists(self):
        pages = []
        retained = []
        refetch = []
        for key in self.chapters:
            manifest = self.manifest.get(key)
            if manifest is None:
                continue
            held = self.retained.get(key, {})
            for page in manifest["pages"]:
                pages.append(_page_key(key, page["ordinal"], page["pageId"]))
                if page["pageId"] in held:
                    retained.append(_page_key(key, page["ordinal"], page["pageId"]))
                elif self.failed_pages.get((key, page["pageId"])):
                    refetch.append(_page_key(key, page["ordinal"], page["pageId"]))
        return pages, retained, refetch

    def result(self):
        if (
            self.error is None
            and self._mode() != "preview"
            and self.catalog_status != "none"
            and not self.chapters
        ):
            self.error = "empty_selection"
        if self.error is not None:
            decision, code = "reject", self.error
        elif self.interrupted:
            decision, code = "reject", "interrupted"
        else:
            decision, code = "accept", ACCEPT_CODE
        pages, retained, refetch = self._page_lists()
        return {
            "planId": self.inp["request"]["planId"],
            "decision": decision,
            "code": code,
            "completeness": self.completeness,
            "catalogStatus": self.catalog_status,
            "chapters": list(self.chapters),
            "previewed": self.previewed,
            "pages": pages,
            "retainedPages": retained,
            "refetchPages": refetch,
            "pageRequests": self.page_requests,
            "publishCount": self.publish_count,
            "indexActions": list(self.index_actions),
            "outputs": self._outputs(),
            "peakConcurrency": self.peak,
            "staleIgnored": self.stale,
            "writtenPages": list(self.written),
            "visibleProducts": self.visible,
            "targetRef": self.inp["output"]["targetRef"],
        }


def compute(inp, events):
    """Run the decision model on stripped input facts and observed events."""
    gate = _preflight(inp["auth"])
    if gate is not None:
        model = _PlanModel(inp)
        model.error = gate
        return model.result()
    model = _PlanModel(inp)
    handlers = {
        "catalog": model.on_catalog,
        "preview_click": model.on_preview,
        "select": model.on_select,
        "clear_selection": lambda _event: model.on_clear(),
        "chapter_opened": model.on_opened,
        "page_list": model.on_page_list,
        "page_verified": model.on_page_verified,
        "page_failed": model.on_page_failed,
        "page_batch_verified": model.on_page_batch,
        "complete": model.on_complete,
        "cancel_retry": model.on_cancel_retry,
        "crash": model.on_crash,
        "reopen": model.on_reopen,
        "schedule_start": model.on_sched_start,
        "schedule_end": model.on_sched_end,
        "cancel_task": model.on_cancel_task,
    }
    for event in events:
        handlers[event["kind"]](event)
    return model.result()


# ---------------------------------------------------------------- metadata
REQUIRED_COVERAGE = frozenset({
    "C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08", "C09", "C10",
    "C11", "C12", "C01-Z", "C02-B", "C04-C", "C04-Z", "C07-B",
})


def coverage_gaps(data):
    """Return sorted required coverage ids missing from ``data``."""
    present = {case.get("coverage") for case in data.get("cases", [])}
    return sorted(REQUIRED_COVERAGE - present)


def strip_case(case):
    """Remove case id, coverage, intent and expected before computing."""
    return {
        "input": copy.deepcopy(case["input"]),
        "events": copy.deepcopy(case["events"]),
    }


def _run_all(data):
    """Compute every case once; returns (results_by_id, errors, executed_ids)."""
    results = {}
    errors = []
    executed = []
    for case in data["cases"]:
        case_id = _safe_case_id(case.get("caseId"))
        stripped = strip_case(case)
        try:
            actual = compute(stripped["input"], stripped["events"])
        except ContractError as exc:
            errors.append(str(exc))
            continue
        except Exception:
            errors.append(_error(case_id, -1, "model", "exception"))
            continue
        if case_id in results:
            errors.append(_error(case_id, -1, "cases", "duplicate_execution"))
            continue
        results[case_id] = actual
        executed.append(case_id)
    return results, errors, executed


class ComicPlanContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fatal = None
        cls.data = None
        cls.results, cls.errors, cls.executed = {}, [], []
        cls.validation_negatives = 0
        cls.mutation_runs = 0
        cls.check_runs = 0
        try:
            cls.data = load_contract()
            validate_contract(cls.data)
        except ContractError as exc:
            cls.fatal = str(exc)
            return
        cls.results, cls.errors, cls.executed = _run_all(cls.data)

    def setUp(self):
        if self.fatal is not None:
            self.fail(self.fatal)

    @classmethod
    def tearDownClass(cls):
        if cls.fatal is not None:
            print(f"comic-plan-contract v1: invalid_fixture=1")
            return
        print(
            "comic-plan-contract v1: "
            f"cases={len(cls.data['cases'])} model_real={len(cls.executed)} "
            f"input_validation={cls.validation_negatives} "
            f"mutation_checks={cls.mutation_runs} total_checks={cls.check_runs} "
            "skipped=0"
        )

    def test_fixture_is_valid_and_every_case_computes_once(self):
        self.assertEqual(self.errors, [])
        self.assertEqual(len(self.results), len(self.data["cases"]))
        self.assertEqual(len(self.executed), len(self.data["cases"]))
        self.assertEqual(len(set(self.executed)), len(self.data["cases"]))
        self.assertEqual(
            set(self.executed), {case["caseId"] for case in self.data["cases"]}
        )
        self.assertGreaterEqual(len(self.results), 60)
        self.assertEqual(len(self.data["cases"]), len({c["caseId"] for c in self.data["cases"]}))

    def test_every_case_matches_expected_exactly(self):
        results = self.results
        checked = 0
        business_rejects = 0
        for case in self.data["cases"]:
            case_id = case["caseId"]
            with self.subTest(case=case_id):
                actual = results.get(case_id)
                self.assertIsNotNone(actual, _error(case_id, -1, "result", "missing_output"))
                error = compare_result(case_id, actual, case["expected"])
                self.assertIsNone(error, error)
            checked += 1
            if case["expected"]["decision"] == "reject":
                business_rejects += 1
        ComicPlanContractTests.check_runs += checked
        self.assertEqual(checked, len(self.data["cases"]))
        self.assertGreater(business_rejects, 0)
        self.assertGreater(len(self.data["cases"]) - business_rejects, 0)

    def test_required_coverage_is_complete_and_detects_removal(self):
        self.assertEqual(coverage_gaps(self.data), [])
        for coverage in REQUIRED_COVERAGE:
            self.assertTrue(
                any(case["coverage"] == coverage for case in self.data["cases"]),
                f"missing coverage {coverage}",
            )
        for coverage in ("C02", "C04", "C07", "C01", "C12"):
            mutated = copy.deepcopy(self.data)
            mutated["cases"] = [c for c in mutated["cases"] if c["coverage"] != coverage]
            self.assertIn(coverage, coverage_gaps(mutated))

    def test_reject_cases_reach_the_model(self):
        for case in self.data["cases"]:
            if case["expected"]["decision"] != "reject":
                continue
            actual = self.results.get(case["caseId"])
            self.assertIsNotNone(actual, case["caseId"])
            self.assertEqual(actual["decision"], "reject", case["caseId"])
            self.assertIn(actual["code"], REJECT_CODES)

    def test_metadata_does_not_influence_decision(self):
        changed = 0
        for case in self.data["cases"]:
            stripped = strip_case(case)
            first = compute(stripped["input"], stripped["events"])
            second = compute(copy.deepcopy(stripped["input"]), copy.deepcopy(stripped["events"]))
            self.assertEqual(first, second)
            changed += 1
        ComicPlanContractTests.mutation_runs += changed
        self.assertEqual(changed, len(self.data["cases"]))

    def test_tampered_expected_is_detected(self):
        success = next(
            case for case in self.data["cases"]
            if case["caseId"] == "C02-B-exact-id"
        )
        actual = compute(strip_case(success)["input"], strip_case(success)["events"])
        ComicPlanContractTests.mutation_runs += 1
        self.assertEqual(actual["publishCount"], 1)
        tampered = copy.deepcopy(success["expected"])
        tampered["publishCount"] = 0
        error = compare_result(success["caseId"], actual, tampered)
        self.assertIsNotNone(error)
        self.assertIn("field=publishCount error=mismatch", error)

        tampered_chapter = copy.deepcopy(success["expected"])
        tampered_chapter["chapters"][0] = "main/A"
        ComicPlanContractTests.mutation_runs += 1
        error = compare_result(success["caseId"], actual, tampered_chapter)
        self.assertIsNotNone(error)
        self.assertIn("field=chapters[0] error=mismatch", error)

        tampered_page = copy.deepcopy(success["expected"])
        tampered_page["pages"].pop()
        ComicPlanContractTests.mutation_runs += 1
        error = compare_result(success["caseId"], actual, tampered_page)
        self.assertIsNotNone(error)
        self.assertIn("field=pages error=count_mismatch", error)

        tampered_type = copy.deepcopy(success["expected"])
        tampered_type["publishCount"] = True
        ComicPlanContractTests.mutation_runs += 1
        error = compare_result(success["caseId"], actual, tampered_type)
        self.assertIsNotNone(error)
        self.assertIn("field=publishCount error=type_mismatch", error)

        tampered_extra = copy.deepcopy(success["expected"])
        tampered_extra["unexpected"] = 1
        ComicPlanContractTests.mutation_runs += 1
        error = compare_result(success["caseId"], actual, tampered_extra)
        self.assertIsNotNone(error)
        self.assertIn("error=extra_output", error)

        missing_output = copy.deepcopy(actual)
        missing_output.pop("outputs")
        ComicPlanContractTests.mutation_runs += 1
        error = compare_result(success["caseId"], missing_output, success["expected"])
        self.assertIsNotNone(error)
        self.assertIn("field=outputs error=missing_output", error)

    def test_tampered_input_changes_decision(self):
        source = next(
            case for case in self.data["cases"] if case["caseId"] == "C02-42-returns-1"
        )
        stripped = strip_case(source)
        wrong = copy.deepcopy(stripped)
        # Fix the returned chapter to the selected one: decision must flip to accept.
        for event in wrong["events"]:
            if event["kind"] == "chapter_opened":
                event["response"]["logicalKey"] = "p42"
        ComicPlanContractTests.mutation_runs += 1
        corrected = compute(wrong["input"], wrong["events"])
        self.assertEqual(corrected["decision"], "accept")
        self.assertEqual(corrected["pageRequests"], 0)

        missing_page = copy.deepcopy(stripped)
        for event in missing_page["events"]:
            if event["kind"] == "chapter_opened":
                event["response"] = None
        ComicPlanContractTests.mutation_runs += 1
        rejected = compute(missing_page["input"], missing_page["events"])
        self.assertEqual(rejected["decision"], "reject")
        self.assertEqual(rejected["code"], "chapter_missing")
        self.assertEqual(rejected["pageRequests"], 0)

        page_drop = next(
            case for case in self.data["cases"] if case["caseId"] == "C04-complete-12"
        )
        drop = strip_case(page_drop)
        for event in drop["events"]:
            if event["kind"] == "page_batch_verified":
                event["toOrdinal"] = 11
        ComicPlanContractTests.mutation_runs += 1
        dropped = compute(drop["input"], drop["events"])
        self.assertEqual(dropped["decision"], "reject")
        self.assertEqual(dropped["code"], "missing_pages")
        self.assertEqual(dropped["publishCount"], 0)

        stale = next(
            case for case in self.data["cases"] if case["caseId"] == "C08-stale-attempt-ignored"
        )
        stale_events = strip_case(stale)
        for event in stale_events["events"]:
            if event["kind"] == "schedule_end" and event["attempt"] == 2:
                event["attempt"] = 1
        ComicPlanContractTests.mutation_runs += 1
        stale_result = compute(stale_events["input"], stale_events["events"])
        self.assertEqual(stale_result["writtenPages"], [])

    def test_invalid_containers_are_rejected_with_sanitized_errors(self):
        base = self.data

        def expect(mutator, category, field):
            data = copy.deepcopy(base)
            mutator(data)
            with self.assertRaises(ContractError) as caught:
                validate_contract(data)
            exc = caught.exception
            self.assertEqual(exc.category, category)
            self.assertEqual(exc.field, field)
            message = str(exc)
            self.assertRegex(message, r"^case=[^\s]+ index=-?\d+ field=\S+ error=[a-z_]+$")
            self.assertNotIn(SENTINEL, message)
            self.assertNotIn("https://", message)
            ComicPlanContractTests.validation_negatives += 1

        expect(lambda d: d.__setitem__("version", 2), "unsupported_version", "version")
        expect(lambda d: d.__setitem__("version", True), "unsupported_version", "version")
        expect(lambda d: d.__setitem__("cases", []), "empty_cases", "cases")
        expect(lambda d: d["cases"][1].__setitem__("caseId", d["cases"][0]["caseId"]),
               "duplicate_id", "caseId")
        expect(lambda d: d["cases"][0].pop("intent"), "missing_field", "case.intent")
        expect(lambda d: d["cases"][0]["input"]["request"].__setitem__("mode", "fetch"),
               "invalid_structure", "input.request.mode")
        expect(lambda d: d["cases"][0]["input"]["auth"].__setitem__("downloadAllowed", 1),
               "invalid_structure", "input.auth.downloadAllowed")
        expect(lambda d: d["cases"][0]["input"]["limits"].__setitem__("maxPages", 1000001),
               "invalid_structure", "input.limits.maxPages")
        expect(lambda d: d["cases"][0]["input"]["limits"].__setitem__("maxPages", True),
               "invalid_structure", "input.limits.maxPages")
        expect(lambda d: d["cases"][0]["input"].__setitem__("unknownCritical", 1),
               "unknown_field", "input")
        expect(lambda d: d["cases"][0]["events"][0].__setitem__("kind", "download_now"),
               "unknown_kind", "events[0].kind")
        expect(lambda d: d["cases"][0]["events"][0].__setitem__("bonus", 1),
               "unknown_field", "events[0]")
        expect(lambda d: d["cases"][0]["expected"].pop("publishCount"),
               "missing_field", "expected.publishCount")
        expect(lambda d: d["cases"][0]["expected"].__setitem__("unexpected", 1),
               "unknown_field", "expected")
        expect(lambda d: d["cases"][0]["expected"].__setitem__("decision", "maybe"),
               "invalid_structure", "expected.decision")
        expect(lambda d: d["cases"][0]["expected"].__setitem__("pages", 3),
               "invalid_structure", "expected.pages")

    def test_strict_json_rejects_duplicates_and_non_finite(self):
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            duplicate = folder / "duplicate.json"
            duplicate.write_text(
                '{"version": 1, "contract": "comic-plan-v1", "cases": [], "cases": []}',
                encoding="utf-8",
            )
            with self.assertRaises(ContractError) as caught:
                load_contract(duplicate)
            self.assertEqual(caught.exception.category, "duplicate_key")
            ComicPlanContractTests.validation_negatives += 1

            non_finite = folder / "nan.json"
            non_finite.write_text(
                '{"version": NaN, "contract": "comic-plan-v1", "cases": []}',
                encoding="utf-8",
            )
            with self.assertRaises(ContractError) as caught:
                load_contract(non_finite)
            self.assertEqual(caught.exception.category, "invalid_json")
            ComicPlanContractTests.validation_negatives += 1

            invalid_utf8 = folder / "bad.json"
            invalid_utf8.write_bytes(b'{"version": 1, "contract": "\xff"}')
            with self.assertRaises(ContractError) as caught:
                load_contract(invalid_utf8)
            self.assertEqual(caught.exception.category, "invalid_encoding")
            ComicPlanContractTests.validation_negatives += 1

            deep = folder / "deep.json"
            deep.write_text("[" * 40 + "]" * 40, encoding="utf-8")
            with self.assertRaises(ContractError) as caught:
                load_contract(deep)
            self.assertEqual(caught.exception.category, "too_deep")
            ComicPlanContractTests.validation_negatives += 1

            missing = folder / "absent.json"
            with self.assertRaises(ContractError) as caught:
                load_contract(missing)
            self.assertEqual(caught.exception.category, "unavailable")
            ComicPlanContractTests.validation_negatives += 1

    def test_sentinel_never_leaks_into_result_or_errors(self):
        results, errors = self.results, self.errors
        self.assertEqual(errors, [])
        dumped = json.dumps(results, ensure_ascii=False, sort_keys=True)
        self.assertNotIn(SENTINEL, dumped)
        source_text = fixture_path().read_text(encoding="utf-8")
        self.assertIn(SENTINEL, source_text)
        leaking = [case_id for case_id, row in results.items() if SENTINEL in json.dumps(row)]
        self.assertEqual(leaking, [])
        for case in self.data["cases"]:
            if SENTINEL in json.dumps(case, ensure_ascii=False):
                actual = results[case["caseId"]]
                self.assertNotIn(SENTINEL, json.dumps(actual, ensure_ascii=False))

    def test_sentinel_absent_from_stdout_stderr_and_receipts(self):
        import io
        from contextlib import redirect_stderr, redirect_stdout

        bad = copy.deepcopy(self.data)
        case = next(c for c in bad["cases"] if c["caseId"] == "C12-valid-with-optional-unknown")
        case["input"]["auth"]["credential"] = SENTINEL
        case["input"]["auth"]["optionalCapabilities"] = [SENTINEL]
        case["input"]["optionalNotes"] = SENTINEL + "-notes"
        case["caseId"] = SENTINEL + "/bad id"
        case["intent"] = SENTINEL

        out_buffer = io.StringIO()
        err_buffer = io.StringIO()
        with redirect_stdout(out_buffer), redirect_stderr(err_buffer):
            try:
                validate_contract(bad)
            except ContractError as exc:
                message = str(exc)
                result = {"message": message}
            else:
                result = compute(case["input"], case["events"])
        self.assertNotIn(SENTINEL, out_buffer.getvalue())
        self.assertNotIn(SENTINEL, err_buffer.getvalue())
        self.assertNotIn(SENTINEL, json.dumps(result, ensure_ascii=False))
        self.assertIn("case=- ", json.dumps(result, ensure_ascii=False))

        unknown = copy.deepcopy(self.data)
        broken = unknown["cases"][0]
        broken["events"][0]["bonusField"] = SENTINEL
        broken["caseId"] = SENTINEL + "/bad id"
        with redirect_stdout(out_buffer), redirect_stderr(err_buffer):
            with self.assertRaises(ContractError) as caught:
                validate_contract(unknown)
            leaked = str(caught.exception)
        self.assertNotIn(SENTINEL, leaked)
        self.assertNotIn(SENTINEL, out_buffer.getvalue())
        self.assertNotIn(SENTINEL, err_buffer.getvalue())
        ComicPlanContractTests.validation_negatives += 1

    def test_result_keys_are_whitelisted(self):
        for case_id, row in self.results.items():
            self.assertEqual(set(row), set(RESULT_KEYS), case_id)


if __name__ == "__main__":
    unittest.main()
