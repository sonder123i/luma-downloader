"""Shared comic download-plan contract: Android pure-JVM verification.

Reads the same synthetic vector as the Windows test, validates the container,
compiles the independent ComicPlanContract.java with the local JDK into an
isolated temporary directory, sends only input facts and events over a typed
binary frame, and compares the Java model's decisions field by field against
the expected rows.

Python never computes plan results and never sends expected values, case ids
or case names to Java.  Logs contain only synthetic case ids, field paths and
error categories.
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "contracts" / "comic-plan-v1.json"
JAVA_SRC = ROOT / "android" / "tests" / "ComicPlanContract.java"
TEMP_BASE = ROOT / ".tmp" / "m01" / "20261224-m01" / "jvm"
SHARE_DRIVER_DIR = Path(__file__).resolve().parent

if str(SHARE_DRIVER_DIR) not in sys.path:
    sys.path.insert(0, str(SHARE_DRIVER_DIR))
import check_share_routing_contract as share  # noqa: E402  (shared JDK probing only)

MAX_FIXTURE_BYTES = 4 * 1024 * 1024
MAX_CASES = 200
MAX_EVENTS = 400
MAX_DEPTH = 12
SENTINEL = "SENTINEL-COMIC-CRED-9f3a"
ID_PATTERN = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
CASE_ID_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")
PLAN_ID_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")
COVERAGE_PATTERN = re.compile(r"C[0-9]{2}(?:-[A-Z])?")
SEMVER_PATTERN = re.compile(r"(?:0|[1-9][0-9]{0,3})\.(?:0|[1-9][0-9]{0,3})\.(?:0|[1-9][0-9]{0,3})")
CAP_PATTERN = re.compile(r"[a-z][a-z0-9_]{0,31}")
CHAPTER_KEY_PATTERN = re.compile(r"[A-Za-z0-9_.:-]{1,64}/[A-Za-z0-9_.:-]{1,64}")
PAGE_KEY_PATTERN = re.compile(
    r"[A-Za-z0-9_.:-]{1,64}/[A-Za-z0-9_.:-]{1,64}#[1-9][0-9]{0,5}:[A-Za-z0-9_.:-]{1,64}"
)
WRITTEN_PATTERN = re.compile(r"[A-Za-z0-9_.:-]{1,64}#[A-Za-z0-9_.:-]{1,64}")
SAFE_NAME_PATTERN = re.compile(r"[^/\\\x00-\x1f\x7f]{1,255}")

ACCEPT_CODE = "ok"
REJECT_CODES = frozenset({
    "empty_selection", "catalog_incomplete", "catalog_unavailable",
    "chapter_identity_mismatch", "chapter_missing", "chapter_not_in_catalog",
    "page_order_conflict", "duplicate_page", "page_index_gap", "empty_pages",
    "missing_pages", "retry_exhausted", "confirmation_required",
    "identity_unclear", "interrupted", "manual_review", "download_forbidden",
    "authorization_required", "version_unsupported", "unsupported_requirement",
    "concurrency_violation", "retry_too_early",
})
COMPLETENESS = frozenset({
    "none", "complete", "manifest_only", "missing_pages", "empty", "conflict",
})
CATALOG_STATUS = frozenset({"none", "complete", "incomplete", "unavailable"})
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
    "planId", "decision", "code", "completeness", "catalogStatus", "chapters",
    "previewed", "pages", "retainedPages", "refetchPages", "pageRequests",
    "publishCount", "indexActions", "outputs", "peakConcurrency", "staleIgnored",
    "writtenPages", "visibleProducts", "targetRef",
)

T_NULL, T_FALSE, T_TRUE, T_INT, T_STR, T_LIST, T_MAP = range(7)


class ContractError(Exception):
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


def _check_depth(value, depth=0):
    if depth > MAX_DEPTH:
        raise ContractError("-", -1, "fixture", "too_deep")
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or len(key) > 128:
                raise ContractError("-", -1, "fixture", "invalid_structure")
            _check_depth(item, depth + 1)
    elif isinstance(value, list):
        if len(value) > 100000:
            raise ContractError("-", -1, "fixture", "too_large")
        for item in value:
            _check_depth(item, depth + 1)
    elif isinstance(value, str):
        if len(value) > 4096:
            raise ContractError("-", -1, "fixture", "too_large")


LOCAL_OVERRIDE_ENV = "LUMA_COMIC_PLAN_FIXTURE"
REQUIRED_COVERAGE = frozenset({
    "C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08", "C09", "C10",
    "C11", "C12", "C01-Z", "C02-B", "C04-C", "C04-Z", "C07-B",
})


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


def coverage_gaps(data):
    present = {case.get("coverage") for case in data.get("cases", [])}
    return sorted(REQUIRED_COVERAGE - present)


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
        data = json.loads(text, object_pairs_hook=_pairs_hook,
                         parse_constant=_reject_constant)
    except _DuplicateKey:
        raise ContractError("-", -1, "fixture", "duplicate_key")
    except (ValueError, RecursionError):
        raise ContractError("-", -1, "fixture", "invalid_json")
    _check_depth(data)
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
    if keys - required - optional:
        raise ContractError(case_id, index, field, "unknown_field")


def _validate_tokens(value, case_id, index, field, maximum=200):
    if not isinstance(value, list) or len(value) > maximum:
        raise ContractError(case_id, index, field, "invalid_structure")
    for item in value:
        if not _is_str(item, ID_PATTERN):
            raise ContractError(case_id, index, field, "invalid_structure")


def _validate_input(inp, case_id, index):
    _require_keys(inp, case_id, index, "input",
                  ("source", "workId", "auth", "request", "limits", "output"),
                  ("optionalNotes",))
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
    _require_keys(auth, case_id, index, "input.auth",
                  ("downloadAllowed", "authorization", "pluginVersion",
                   "minPluginVersion", "hostVersion", "minHostVersion",
                   "requiredCapabilities", "optionalCapabilities"),
                  ("credential",))
    if type(auth["downloadAllowed"]) is not bool:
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
    if type(request["acceptManifestOnly"]) is not bool:
        raise ContractError(case_id, index, "input.request.acceptManifestOnly",
                            "invalid_structure")

    limits = inp["limits"]
    _require_keys(limits, case_id, index, "input.limits",
                  ("maxPages", "maxRetries", "sourceInFlight", "baseBackoffMs",
                   "maxBackoffMs"))
    bounds = {
        "maxPages": (1, 10000), "maxRetries": (0, 5), "sourceInFlight": (1, 8),
        "baseBackoffMs": (0, 60000), "maxBackoffMs": (0, 600000),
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
        raise ContractError(case_id, index, "input.output.maxStemCodepoints",
                            "invalid_structure")
    names = output["existingNames"]
    if not isinstance(names, list) or len(names) > 100:
        raise ContractError(case_id, index, "input.output.existingNames", "invalid_structure")
    for name in names:
        if not _is_str(name, SAFE_NAME_PATTERN):
            raise ContractError(case_id, index, "input.output.existingNames",
                                "invalid_structure")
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
        if not re.fullmatch(r"[1-9][0-9]{0,5}", key) or not _is_str(value, ID_PATTERN):
            raise ContractError(case_id, index, f"{field}.digestOverrides", "invalid_structure")
    states = gen.get("stateOverrides", {})
    if not isinstance(states, dict) or len(states) > 100:
        raise ContractError(case_id, index, f"{field}.stateOverrides", "invalid_structure")
    for key, value in states.items():
        if not re.fullmatch(r"[1-9][0-9]{0,5}", key) or value not in PAGE_STATES:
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
        if type(event["ok"]) is not bool:
            raise ContractError(case_id, index, f"{field}.ok", "invalid_structure")
        _validate_tokens(event["groupOrder"], case_id, index, f"{field}.groupOrder", 32)
        if event["declaredTotal"] is not None and not _is_int(
            event["declaredTotal"], 0, 100000
        ):
            raise ContractError(case_id, index, f"{field}.declaredTotal", "invalid_structure")
        if not isinstance(event["chapters"], list) or len(event["chapters"]) > 100000:
            raise ContractError(case_id, index, f"{field}.chapters", "invalid_structure")
        for entry_index, entry in enumerate(event["chapters"]):
            efield = f"{field}.chapters[{entry_index}]"
            _require_keys(entry, case_id, index, efield,
                          ("groupId", "chapterId", "title", "order"))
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
        if "truncated" in event and type(event["truncated"]) is not bool:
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
            if type(resp["ok"]) is not bool:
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
            _validate_page_generation(event["page_generation"], case_id, index,
                                      f"{field}.page_generation")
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
            if type(event[key]) is not bool:
                raise ContractError(case_id, index, f"{field}.{key}", "invalid_structure")
        visible = event["visible"]
        if visible is not None:
            vfield = f"{field}.visible"
            _require_keys(visible, case_id, index, vfield,
                          ("owned", "digestMatches", "name"))
            for key in ("owned", "digestMatches"):
                if type(visible[key]) is not bool:
                    raise ContractError(case_id, index, f"{vfield}.{key}", "invalid_structure")
            if not _is_str(visible["name"], SAFE_NAME_PATTERN):
                raise ContractError(case_id, index, f"{vfield}.name", "invalid_structure")
    elif kind in ("schedule_start", "cancel_task"):
        expected = (("taskId", "pageId", "attempt", "at") if kind == "schedule_start"
                    else ("taskId", "at"))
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


def _validate_expected(expected, case_id, index, plan_id):
    if not isinstance(expected, dict):
        raise ContractError(case_id, index, "expected", "invalid_structure")
    _require_keys(expected, case_id, index, "expected", RESULT_KEYS)
    if expected["planId"] != plan_id:
        raise ContractError(case_id, index, "expected.planId", "invalid_structure")
    if expected["decision"] not in ("accept", "reject"):
        raise ContractError(case_id, index, "expected.decision", "invalid_structure")
    if expected["decision"] == "accept":
        if expected["code"] != ACCEPT_CODE:
            raise ContractError(case_id, index, "expected.code", "invalid_structure")
    elif expected["code"] not in REJECT_CODES:
        raise ContractError(case_id, index, "expected.code", "invalid_structure")
    if expected["completeness"] not in COMPLETENESS:
        raise ContractError(case_id, index, "expected.completeness", "invalid_structure")
    if expected["catalogStatus"] not in CATALOG_STATUS:
        raise ContractError(case_id, index, "expected.catalogStatus", "invalid_structure")
    for key in ("chapters", "pages", "retainedPages", "refetchPages"):
        value = expected[key]
        if not isinstance(value, list) or len(value) > 5000:
            raise ContractError(case_id, index, f"expected.{key}", "invalid_structure")
        pattern = CHAPTER_KEY_PATTERN if key == "chapters" else PAGE_KEY_PATTERN
        for item in value:
            if not _is_str(item, pattern):
                raise ContractError(case_id, index, f"expected.{key}", "invalid_structure")
    previewed = expected["previewed"]
    if previewed != "" and not _is_str(previewed, CHAPTER_KEY_PATTERN):
        raise ContractError(case_id, index, "expected.previewed", "invalid_structure")
    for key in ("pageRequests", "publishCount", "peakConcurrency", "staleIgnored",
                "visibleProducts"):
        if not _is_int(expected[key], 0, 1000000):
            raise ContractError(case_id, index, f"expected.{key}", "invalid_structure")
    for key in ("indexActions", "writtenPages"):
        value = expected[key]
        if not isinstance(value, list) or len(value) > 5000:
            raise ContractError(case_id, index, f"expected.{key}", "invalid_structure")
        for item in value:
            pattern = None if key == "indexActions" else WRITTEN_PATTERN
            if key == "indexActions":
                if item != "index":
                    raise ContractError(case_id, index, "expected.indexActions",
                                        "invalid_structure")
            elif not _is_str(item, pattern):
                raise ContractError(case_id, index, f"expected.{key}", "invalid_structure")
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
        _validate_expected(case["expected"], case_id, case_index,
                           case["input"]["request"]["planId"])


# ---------------------------------------------------------------- framing
def encode_value(value):
    if value is None:
        return bytes([T_NULL])
    if value is False:
        return bytes([T_FALSE])
    if value is True:
        return bytes([T_TRUE])
    if type(value) is int:
        return bytes([T_INT]) + struct.pack(">q", value)
    if isinstance(value, str):
        raw = value.encode("utf-8")
        return bytes([T_STR]) + struct.pack(">i", len(raw)) + raw
    if isinstance(value, list):
        out = bytearray([T_LIST])
        out += struct.pack(">i", len(value))
        for item in value:
            out += encode_value(item)
        return bytes(out)
    if isinstance(value, dict):
        out = bytearray([T_MAP])
        out += struct.pack(">i", len(value))
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError
            out += encode_value(key)
            out += encode_value(item)
        return bytes(out)
    raise TypeError


def _decode_str(raw, offset):
    if offset + 4 > len(raw):
        raise ValueError
    length = struct.unpack(">i", raw[offset:offset + 4])[0]
    offset += 4
    if length < 0 or offset + length > len(raw):
        raise ValueError
    try:
        text = raw[offset:offset + length].decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        raise ValueError
    return text, offset + length


def decode_value(raw, offset=0, depth=0):
    if depth > MAX_DEPTH + 2 or offset >= len(raw):
        raise ValueError
    tag = raw[offset]
    offset += 1
    if tag == T_NULL:
        return None, offset
    if tag == T_FALSE:
        return False, offset
    if tag == T_TRUE:
        return True, offset
    if tag == T_INT:
        if offset + 8 > len(raw):
            raise ValueError
        return struct.unpack(">q", raw[offset:offset + 8])[0], offset + 8
    if tag == T_STR:
        return _decode_str(raw, offset)
    if tag == T_LIST:
        if offset + 4 > len(raw):
            raise ValueError
        count = struct.unpack(">i", raw[offset:offset + 4])[0]
        offset += 4
        if count < 0 or count > 100000:
            raise ValueError
        rows = []
        for _ in range(count):
            item, offset = decode_value(raw, offset, depth + 1)
            rows.append(item)
        return rows, offset
    if tag == T_MAP:
        if offset + 4 > len(raw):
            raise ValueError
        count = struct.unpack(">i", raw[offset:offset + 4])[0]
        offset += 4
        if count < 0 or count > 100000:
            raise ValueError
        result = {}
        for _ in range(count):
            key, offset = decode_value(raw, offset, depth + 1)
            if not isinstance(key, str) or key in result:
                raise ValueError
            item, offset = decode_value(raw, offset, depth + 1)
            result[key] = item
        return result, offset
    raise ValueError


def parse_driver_output(raw):
    if not raw:
        raise ValueError
    value, offset = decode_value(raw, 0, 0)
    if offset != len(raw) or not isinstance(value, dict):
        raise ValueError
    if set(value) != {"results"} or not isinstance(value["results"], list):
        raise ValueError
    rows = []
    for row in value["results"]:
        if not isinstance(row, dict) or set(row) != {"tag", "result"}:
            raise ValueError
        if not isinstance(row["tag"], str) or not isinstance(row["result"], dict):
            raise ValueError
        rows.append(row)
    return rows


# ---------------------------------------------------------------- compare
def _compare_value(path, got, want):
    if type(got) is not type(want):
        return (path, "type_mismatch")
    if isinstance(want, dict):
        if set(got) != set(want):
            diff = sorted(set(got) ^ set(want))[0]
            return (f"{path}.{diff}", "missing_field" if diff not in got else "extra_field")
        for key in sorted(want):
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


# ---------------------------------------------------------------- jvm
def build_items(cases):
    """Only an opaque correlation tag, input facts and observed events."""
    items = []
    for index, case in enumerate(cases):
        items.append({
            "tag": str(index),
            "input": copy.deepcopy(case["input"]),
            "events": copy.deepcopy(case["events"]),
        })
    return items


def _child_env(bin_dir, workdir):
    return share._child_env(bin_dir, workdir)


def resolve_jdk(workdir):
    return share.resolve_jdk(workdir)


def compile_model(javac, workdir):
    classes = workdir / "classes"
    classes.mkdir()
    try:
        done = subprocess.run(
            [str(javac), "-encoding", "UTF-8", "-d", str(classes), str(JAVA_SRC)],
            capture_output=True,
            cwd=str(workdir),
            env=_child_env(javac.parent, workdir),
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError):
        raise ContractError("-", -1, "compile", "javac_failed")
    if done.returncode != 0 or not (classes / "ComicPlanContract.class").is_file():
        raise ContractError("-", -1, "compile", "javac_failed")
    return classes


def run_java(java, classes, workdir, items, timeout=60):
    payload = encode_value({"items": items})
    try:
        done = subprocess.run(
            [str(java), "-cp", str(classes), "ComicPlanContract"],
            input=payload,
            capture_output=True,
            cwd=str(workdir),
            env=_child_env(java.parent, workdir),
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise ContractError("-", -1, "java", "timeout")
    except (OSError, subprocess.SubprocessError):
        raise ContractError("-", -1, "java", "process_failed")
    if done.returncode != 0:
        raise ContractError("-", -1, "java", "process_failed")
    if not done.stdout:
        raise ContractError("-", -1, "java", "missing_output")
    try:
        return parse_driver_output(done.stdout)
    except (ValueError, UnicodeError):
        raise ContractError("-", -1, "java", "invalid_output")


def _verify_rows(cases, rows):
    if len(rows) != len(cases):
        raise ContractError("-", -1, "results", "count_mismatch")
    tags = [row["tag"] for row in rows]
    if len(set(tags)) != len(tags):
        raise ContractError("-", -1, "results", "duplicate_output")
    expected_tags = {str(i) for i in range(len(cases))}
    if set(tags) != expected_tags:
        raise ContractError("-", -1, "results", "tag_mismatch")
    by_tag = {row["tag"]: row["result"] for row in rows}
    mismatches = []
    for index, case in enumerate(cases):
        error = compare_result(case["caseId"], by_tag[str(index)], case["expected"])
        if error is not None:
            mismatches.append(error)
    return mismatches


def verify_injection(java, classes, workdir, cases):
    """Prove missing, duplicate and Java-failure branches are rejected."""
    proof = []
    items = build_items(cases[:3])
    rows = run_java(java, classes, workdir, items)
    if len(rows) != 3:
        raise ContractError("-", -1, "inject", "baseline_failed")

    for label, mutate in (
        ("missing_output", lambda rs: rs[:-1]),
        ("duplicate_output", lambda rs: rs[:-1] + [copy.deepcopy(rs[0])]),
        ("extra_output", lambda rs: rs + [{"tag": "999", "result": rs[0]["result"]}]),
    ):
        mutated = mutate(copy.deepcopy(rows))
        try:
            _verify_rows(cases[:3], mutated)
        except ContractError as exc:
            if exc.category in ("count_mismatch", "duplicate_output", "tag_mismatch"):
                proof.append((label, exc.category))
                continue
        raise ContractError("-", -1, "inject", f"{label}_undetected")

    bad_frame = b"\x06" + struct.pack(">i", 1) + encode_value("items")
    try:
        done = subprocess.run(
            [str(java), "-cp", str(classes), "ComicPlanContract"],
            input=bad_frame,
            capture_output=True,
            cwd=str(workdir),
            env=_child_env(java.parent, workdir),
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        raise ContractError("-", -1, "inject", "java_failure_probe")
    if done.returncode == 0:
        raise ContractError("-", -1, "inject", "java_failure_undetected")
    proof.append(("java_failure", "process_failed"))

    missing_class = workdir / "empty-classes"
    missing_class.mkdir(exist_ok=True)
    try:
        run_java(java, missing_class, workdir, items)
    except ContractError as exc:
        if exc.category != "process_failed":
            raise ContractError("-", -1, "inject", "missing_class_probe")
        proof.append(("missing_class", "process_failed"))
    else:
        raise ContractError("-", -1, "inject", "missing_class_undetected")

    full = encode_value({"results": rows})
    bad_utf8 = (
        b"\x06" + struct.pack(">i", 1) + encode_value("results")
        + b"\x05" + struct.pack(">i", 1)
        + b"\x06" + struct.pack(">i", 2)
        + encode_value("tag") + b"\x04" + struct.pack(">i", 1) + b"\xff"
        + encode_value("result") + encode_value({})
    )
    for label, payload in (
        ("truncated_output", full[:-1]),
        ("trailing_garbage", full + b"\x00"),
        ("bad_utf8_string", bad_utf8),
    ):
        try:
            parse_driver_output(payload)
        except (ValueError, UnicodeError):
            proof.append((label, "invalid_output"))
        else:
            raise ContractError("-", -1, "inject", f"{label}_undetected")

    # Timeout/process failure branch: an absent main class must fail non-zero.
    try:
        done = subprocess.run(
            [str(java), "-cp", str(classes), "NoSuchContractClass"],
            input=encode_value({"items": []}),
            capture_output=True,
            cwd=str(workdir),
            env=_child_env(java.parent, workdir),
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        raise ContractError("-", -1, "inject", "java_missing_entry")
    if done.returncode == 0:
        raise ContractError("-", -1, "inject", "java_missing_entry")
    proof.append(("missing_entry_class", "process_failed"))
    return proof


def main():
    workdir = None
    started = time.time()
    try:
        data = load_contract()
        validate_contract(data)
        gaps = coverage_gaps(data)
        if gaps:
            raise ContractError("-", -1, "coverage", "missing_case")
        cases = data["cases"]
        if len(cases) < 60:
            raise ContractError("-", -1, "cases", "too_few_cases")

        TEMP_BASE.mkdir(parents=True, exist_ok=True)
        workdir = Path(tempfile.mkdtemp(prefix="run-", dir=str(TEMP_BASE)))

        resolved = resolve_jdk(workdir)
        if resolved is None:
            print("BLOCKED comic-plan-contract v1: jdk=unavailable")
            return 2
        bin_dir, jdk_major = resolved
        java = bin_dir / ("java.exe" if os.name == "nt" else "java")
        javac = bin_dir / ("javac.exe" if os.name == "nt" else "javac")
        classes = compile_model(javac, workdir)

        items = build_items(cases)
        rows = run_java(java, classes, workdir, items)
        mismatches = _verify_rows(cases, rows)
        if mismatches:
            print(mismatches[0])
            return 1
        java_cases = len(rows)

        # In-memory expected tampering must be reported as a result mismatch,
        # not as a load failure.
        success_index = next(
            i for i, case in enumerate(cases) if case["caseId"] == "C02-B-exact-id"
        )
        tampered = copy.deepcopy(cases)
        tampered[success_index]["expected"]["publishCount"] = 0
        tampered_rows = run_java(java, classes, workdir, build_items([tampered[success_index]]))
        error = compare_result(
            tampered[success_index]["caseId"],
            tampered_rows[0]["result"],
            tampered[success_index]["expected"],
        )
        if error is None or "field=publishCount error=mismatch" not in error:
            raise ContractError("-", -1, "negative", "tamper_undetected")

        tampered_chapter = copy.deepcopy(cases[success_index])
        tampered_chapter["expected"]["chapters"][0] = "main/A"
        chapter_rows = run_java(java, classes, workdir, build_items([tampered_chapter]))
        error = compare_result(
            tampered_chapter["caseId"], chapter_rows[0]["result"],
            tampered_chapter["expected"],
        )
        if error is None or "field=chapters[0] error=mismatch" not in error:
            raise ContractError("-", -1, "negative", "chapter_tamper_undetected")

        dropped = copy.deepcopy(cases)
        drop_index = next(
            i for i, case in enumerate(cases) if case["caseId"] == "C04-complete-12"
        )
        dropped[drop_index]["expected"]["pages"].pop()
        drop_rows = run_java(java, classes, workdir, build_items([dropped[drop_index]]))
        error = compare_result(
            dropped[drop_index]["caseId"], drop_rows[0]["result"],
            dropped[drop_index]["expected"],
        )
        if error is None or "field=pages error=count_mismatch" not in error:
            raise ContractError("-", -1, "negative", "page_tamper_undetected")

        stale = copy.deepcopy(cases)
        stale_index = next(
            i for i, case in enumerate(cases)
            if case["caseId"] == "C08-stale-attempt-ignored"
        )
        for event in stale[stale_index]["events"]:
            if event["kind"] == "schedule_end" and event["attempt"] == 2:
                event["attempt"] = 1
        stale_rows = run_java(java, classes, workdir, build_items([stale[stale_index]]))
        if stale_rows[0]["result"].get("writtenPages") != []:
            raise ContractError("-", -1, "negative", "stale_attempt_accepted")

        proof = verify_injection(java, classes, workdir, cases)

        validation_negatives = 0
        base = data

        def expect(mutator, category, field):
            mutated = copy.deepcopy(base)
            mutator(mutated)
            try:
                validate_contract(mutated)
            except ContractError as exc:
                if exc.category != category or exc.field != field:
                    raise ContractError("-", -1, field, category)
                message = str(exc)
                if not re.fullmatch(
                    r"case=[^\s]+ index=-?\d+ field=\S+ error=[a-z_]+", message
                ):
                    raise ContractError("-", -1, field, category)
                if SENTINEL in message or "https://" in message:
                    raise ContractError("-", -1, field, category)
                return 1
            return 0

        checks = [
            (lambda d: d.__setitem__("version", 2), "unsupported_version", "version"),
            (lambda d: d.__setitem__("version", True), "unsupported_version", "version"),
            (lambda d: d.__setitem__("cases", []), "empty_cases", "cases"),
            (lambda d: d["cases"][1].__setitem__("caseId", d["cases"][0]["caseId"]),
             "duplicate_id", "caseId"),
            (lambda d: d["cases"][0].pop("intent"), "missing_field", "case.intent"),
            (lambda d: d["cases"][0]["input"]["request"].__setitem__("mode", "fetch"),
             "invalid_structure", "input.request.mode"),
            (lambda d: d["cases"][0]["input"]["auth"].__setitem__("downloadAllowed", 1),
             "invalid_structure", "input.auth.downloadAllowed"),
            (lambda d: d["cases"][0]["input"]["limits"].__setitem__("maxPages", 1000001),
             "invalid_structure", "input.limits.maxPages"),
            (lambda d: d["cases"][0]["input"].__setitem__("unknownCritical", 1),
             "unknown_field", "input"),
            (lambda d: d["cases"][0]["events"][0].__setitem__("kind", "download_now"),
             "unknown_kind", "events[0].kind"),
            (lambda d: d["cases"][0]["events"][0].__setitem__("bonus", 1),
             "unknown_field", "events[0]"),
            (lambda d: d["cases"][0]["expected"].pop("publishCount"),
             "missing_field", "expected.publishCount"),
            (lambda d: d["cases"][0]["expected"].__setitem__("unexpected", 1),
             "unknown_field", "expected"),
        ]
        for mutator, category, field in checks:
            validation_negatives += expect(mutator, category, field)

        strict_probes = [
            (b'{"version": 1, "contract": "comic-plan-v1", "cases": [], "cases": []}',
             "duplicate_key"),
            (b'{"version": NaN, "contract": "comic-plan-v1", "cases": []}', "invalid_json"),
            (b'{"version": 1, "contract": "\xff"}', "invalid_encoding"),
            (b"[" * 40 + b"]" * 40, "too_deep"),
        ]
        for payload, category in strict_probes:
            probe = workdir / f"probe-{category}.json"
            probe.write_bytes(payload)
            try:
                loaded = load_contract(probe)
                validate_contract(loaded)
            except ContractError as exc:
                if exc.category != category:
                    raise ContractError("-", -1, "fixture", category)
                validation_negatives += 1
            else:
                raise ContractError("-", -1, "fixture", category)

        duration = time.time() - started
        print(
            "PASS comic-plan-contract v1: "
            f"cases={len(cases)} java_cases={java_cases} "
            f"tamper_negatives=4 stale_injection=1 "
            f"output_injections={len(proof)} validation_negatives={validation_negatives} "
            f"jdk_major={jdk_major} seconds={duration:.2f}"
        )
        return 0
    except ContractError as exc:
        print(str(exc))
        return 1
    except Exception:
        print("case=- index=- field=script error=internal")
        return 1
    finally:
        if workdir is not None:
            shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
