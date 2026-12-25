"""Shared subscription-share routing contract: Windows parser side.

The vector file is synthetic and deliberately omits extracted password values.
Failures report only case id, index, field and category.
"""

from __future__ import annotations

import copy
import json
import re
import unittest
from pathlib import Path

from link_downloader.link_input import InputIssue, LinkCandidate, parse_with_bt

FIXTURE = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "contracts"
    / "share-routing-v1.json"
)
ALLOWED_SOURCES = {"video", "baidu", "quark", "pan123", "mega", "pikpak"}
ALLOWED_CODES = {
    "no_url",
    "invalid_url",
    "unsupported_scheme",
    "conflicting_password",
}
SUCCESS_KEYS = (
    "line",
    "source",
    "url",
    "has_password",
)
FAILURE_KEYS = ("line", "code")
ID_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")


class ContractError(Exception):
    def __init__(self, case_id, index, field, category):
        self.case_id = _safe_case_id(case_id)
        self.index = index
        self.field = field
        self.category = category
        super().__init__(_error(self.case_id, index, field, category))


def _safe_case_id(value):
    return value if isinstance(value, str) and ID_PATTERN.fullmatch(value) else "-"


def _error(case_id, index, field, category):
    return (
        f"case={_safe_case_id(case_id)} index={index} "
        f"field={field} error={category}"
    )


def _is_int(value):
    return type(value) is int and value >= 1


def _validate_expected_row(case_id, index, row):
    if not isinstance(row, dict):
        raise ContractError(case_id, index, "expected", "invalid_result_structure")
    keys = set(row)
    if "code" in keys:
        if keys - set(FAILURE_KEYS):
            raise ContractError(
                case_id, index, f"expected[{index}]", "invalid_result_structure"
            )
        if "line" not in keys:
            raise ContractError(
                case_id, index, f"expected[{index}].line", "missing_field"
            )
        if not _is_int(row.get("line")):
            raise ContractError(
                case_id, index, f"expected[{index}].line", "invalid_result_structure"
            )
        if not isinstance(row.get("code"), str) or row["code"] not in ALLOWED_CODES:
            raise ContractError(
                case_id, index, f"expected[{index}].code", "invalid_result_structure"
            )
        return
    if not (keys & set(SUCCESS_KEYS)):
        raise ContractError(
            case_id, index, f"expected[{index}].line", "missing_field"
        )
    if keys - set(SUCCESS_KEYS):
        raise ContractError(
            case_id, index, f"expected[{index}]", "invalid_result_structure"
        )
    for key in SUCCESS_KEYS:
        if key not in keys:
            raise ContractError(
                case_id, index, f"expected[{index}].{key}", "missing_field"
            )
    if not _is_int(row.get("line")):
        raise ContractError(
            case_id, index, f"expected[{index}].line", "invalid_result_structure"
        )
    if row.get("source") not in ALLOWED_SOURCES:
        raise ContractError(
            case_id, index, f"expected[{index}].source", "invalid_result_structure"
        )
    if not isinstance(row.get("url"), str) or not row["url"]:
        raise ContractError(
            case_id, index, f"expected[{index}].url", "invalid_result_structure"
        )
    if type(row.get("has_password")) is not bool:
        raise ContractError(
            case_id,
            index,
            f"expected[{index}].has_password",
            "invalid_result_structure",
        )


def validate_vector(data):
    if not isinstance(data, dict):
        raise ContractError("-", -1, "root", "invalid_structure")
    if "version" not in data:
        raise ContractError("-", -1, "version", "missing_field")
    if type(data["version"]) is not int or data["version"] != 1:
        raise ContractError("-", -1, "version", "unsupported_version")
    if "cases" not in data:
        raise ContractError("-", -1, "cases", "missing_field")
    cases = data["cases"]
    if not isinstance(cases, list):
        raise ContractError("-", -1, "cases", "invalid_structure")
    if not cases:
        raise ContractError("-", -1, "cases", "empty_cases")
    seen = set()
    for case_index, case in enumerate(cases):
        if not isinstance(case, dict):
            raise ContractError("-", case_index, "case", "invalid_structure")
        raw_id = case.get("id", "-")
        case_id = _safe_case_id(raw_id)
        for key in ("id", "intent", "lines", "expected"):
            if key not in case:
                raise ContractError(case_id, case_index, key, "missing_field")
        if not isinstance(raw_id, str) or not ID_PATTERN.fullmatch(raw_id):
            raise ContractError(case_id, case_index, "id", "invalid_structure")
        if raw_id in seen:
            raise ContractError(case_id, case_index, "id", "duplicate_id")
        seen.add(raw_id)
        if not isinstance(case["intent"], str) or not case["intent"].strip():
            raise ContractError(case_id, case_index, "intent", "invalid_structure")
        lines = case["lines"]
        if not isinstance(lines, list):
            raise ContractError(case_id, case_index, "lines", "invalid_structure")
        if not lines:
            raise ContractError(case_id, case_index, "lines", "empty_case")
        if any(not isinstance(line, str) for line in lines):
            raise ContractError(case_id, case_index, "lines", "invalid_structure")
        expected = case["expected"]
        if not isinstance(expected, list):
            raise ContractError(case_id, case_index, "expected", "invalid_structure")
        if not expected:
            raise ContractError(case_id, case_index, "expected", "empty_expected")
        for expected_index, row in enumerate(expected):
            _validate_expected_row(case_id, expected_index, row)


def normalize_windows(items):
    rows = []
    for item in items:
        if isinstance(item, InputIssue):
            rows.append({"line": item.line, "code": item.code})
        elif isinstance(item, LinkCandidate):
            rows.append({
                "line": item.line,
                "source": item.source,
                "url": item.url,
                "has_password": bool(item.password),
            })
        else:
            raise TypeError("unexpected parser result")
    return rows


def compare_rows(case_id, actual, expected):
    if len(actual) != len(expected):
        return _error(case_id, min(len(actual), len(expected)), "rows", "count_mismatch")
    for index, (got, want) in enumerate(zip(actual, expected)):
        if ("code" in got) != ("code" in want):
            return _error(case_id, index, "kind", "mismatch")
        keys = FAILURE_KEYS if "code" in want else SUCCESS_KEYS
        for key in keys:
            if type(got.get(key)) is not type(want.get(key)) or got.get(key) != want.get(key):
                return _error(case_id, index, key, "mismatch")
    return None


def run_windows_case(case, newline):
    case_id = _safe_case_id(case.get("id"))
    try:
        items = parse_with_bt(newline.join(case["lines"]))
        actual = normalize_windows(items)
    except Exception:
        return _error(case_id, -1, "parse", "exception")
    return compare_rows(case_id, actual, case["expected"])


def load_vector():
    with FIXTURE.open(encoding="utf-8") as handle:
        return json.load(handle)


class ShareRoutingContractTests(unittest.TestCase):
    def test_fixture_is_valid_and_read_from_file(self):
        data = load_vector()
        validate_vector(data)
        self.assertGreaterEqual(len(data["cases"]), 12)

    def test_windows_parser_matches_expected_for_lf_and_crlf(self):
        data = load_vector()
        validate_vector(data)
        runs = 0
        for case in data["cases"]:
            for newline, label in (("\n", "LF"), ("\r\n", "CRLF")):
                with self.subTest(case=case["id"], newline=label):
                    error = run_windows_case(case, newline)
                    self.assertIsNone(error, error)
                runs += 1
        self.assertEqual(runs, 2 * len(data["cases"]))

    def test_detects_tampered_line_source_and_removed_last_expected(self):
        data = load_vector()
        source_case = next(
            case for case in data["cases"] if case["id"] == "mixed-punctuation"
        )

        tampered_line = copy.deepcopy(source_case)
        tampered_line["expected"][0]["line"] += 1
        error = run_windows_case(tampered_line, "\n")
        self.assertIsNotNone(error)
        self.assertIn("field=line error=mismatch", error)

        tampered_source = copy.deepcopy(source_case)
        tampered_source["expected"][0]["source"] = "baidu"
        error = run_windows_case(tampered_source, "\r\n")
        self.assertIsNotNone(error)
        self.assertIn("field=source error=mismatch", error)

        shortened = copy.deepcopy(source_case)
        shortened["expected"].pop()
        error = run_windows_case(shortened, "\n")
        self.assertIsNotNone(error)
        self.assertIn("field=rows error=count_mismatch", error)

    def test_rejects_invalid_vectors_with_sanitized_errors(self):
        base = load_vector()

        def expect(mutator, category, field):
            data = copy.deepcopy(base)
            mutator(data)
            with self.assertRaises(ContractError) as caught:
                validate_vector(data)
            exc = caught.exception
            self.assertEqual(exc.category, category)
            self.assertEqual(exc.field, field)
            message = str(exc)
            self.assertRegex(
                message,
                r"^case=[^\s]+ index=-?\d+ field=\S+ error=[a-z_]+$",
            )
            self.assertNotIn("https://", message)
            self.assertNotIn("Tst", message)

        expect(lambda data: data.__setitem__("version", 2), "unsupported_version", "version")
        expect(lambda data: data.__setitem__("cases", []), "empty_cases", "cases")
        expect(
            lambda data: data["cases"][1].__setitem__("id", data["cases"][0]["id"]),
            "duplicate_id",
            "id",
        )
        expect(
            lambda data: data["cases"][0].__setitem__("lines", []),
            "empty_case",
            "lines",
        )
        expect(
            lambda data: data["cases"][0].pop("intent"),
            "missing_field",
            "intent",
        )
        expect(
            lambda data: data["cases"][0]["expected"][0].pop("url"),
            "missing_field",
            "expected[0].url",
        )
        expect(
            lambda data: data["cases"][0]["expected"][0].__setitem__("unexpected", 1),
            "invalid_result_structure",
            "expected[0]",
        )


if __name__ == "__main__":
    unittest.main()
