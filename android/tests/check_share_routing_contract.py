"""Shared subscription-share routing contract: Android JVM parser side.

Reads the same synthetic vector as the Windows test, compiles the real
ShareParser.java with a minimal fixed driver in an isolated directory, and
checks LF/CRLF outputs plus negative cases. Logs contain only case id, index,
field and category.
"""

from __future__ import annotations

import base64
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "contracts" / "share-routing-v1.json"
PARSER = ROOT / "android" / "src" / "app" / "link" / "mobile" / "ShareParser.java"
TEMP_BASE = ROOT / ".tmp" / "batch-2" / "TASK-007A"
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

DRIVER_SOURCE = r"""
import app.link.mobile.ShareParser;
import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.List;

public final class ContractDriver {
    public static void main(String[] args) throws Exception {
        byte[] raw = System.in.readAllBytes();
        String text = new String(Base64.getDecoder().decode(raw), StandardCharsets.UTF_8);
        List<ShareParser.Row> rows = ShareParser.parse(text);
        StringBuilder out = new StringBuilder();
        for (ShareParser.Row row : rows) {
            if (!row.code.isEmpty()) {
                out.append("ERR\t").append(row.line).append('\t')
                   .append(row.code).append('\n');
            } else {
                out.append("OK\t").append(row.line).append('\t')
                   .append(row.source).append('\t').append(row.url).append('\t')
                   .append(row.password.isEmpty() ? "0" : "1").append('\n');
            }
        }
        System.out.write(out.toString().getBytes(StandardCharsets.UTF_8));
        System.out.flush();
    }
}
"""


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


def load_vector():
    try:
        with FIXTURE.open(encoding="utf-8") as handle:
            return json.load(handle)
    except OSError:
        raise ContractError("-", -1, "fixture", "unavailable")
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ContractError("-", -1, "fixture", "invalid_json")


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


def _child_env(bin_dir, workdir):
    env = os.environ.copy()
    env["JAVA_HOME"] = str(bin_dir.parent)
    env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    env["TEMP"] = str(workdir)
    env["TMP"] = str(workdir)
    env["TMPDIR"] = str(workdir)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _probe_jdk(bin_dir, workdir):
    java = bin_dir / ("java.exe" if os.name == "nt" else "java")
    javac = bin_dir / ("javac.exe" if os.name == "nt" else "javac")
    if not java.is_file() or not javac.is_file():
        return None
    env = _child_env(bin_dir, workdir)
    try:
        javac_done = subprocess.run(
            [str(javac), "-version"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=10,
            env=env,
        )
        java_done = subprocess.run(
            [str(java), "-version"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=10,
            env=env,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if javac_done.returncode != 0 or java_done.returncode != 0:
        return None
    javac_match = re.search(r"javac\s+(\d+)", javac_done.stdout + javac_done.stderr)
    java_match = re.search(r'version\s+"(\d+)', java_done.stdout + java_done.stderr)
    if javac_match is None or java_match is None:
        return None
    javac_major = int(javac_match.group(1))
    java_major = int(java_match.group(1))
    if javac_major != java_major:
        return None
    return bin_dir, java_major


def resolve_jdk(workdir):
    candidates = []
    java = shutil.which("java")
    javac = shutil.which("javac")
    if java and javac:
        java_dir = Path(java).resolve().parent
        javac_dir = Path(javac).resolve().parent
        if os.path.normcase(str(java_dir)) == os.path.normcase(str(javac_dir)):
            candidates.append(java_dir)
    home = os.environ.get("JAVA_HOME")
    if home:
        home_bin = Path(home) / "bin"
        if home_bin.is_dir():
            candidates.append(home_bin.resolve())
    unique = {}
    for item in candidates:
        unique.setdefault(os.path.normcase(str(item)), item)
    found = []
    for bin_dir in unique.values():
        probe = _probe_jdk(bin_dir, workdir)
        if probe is not None:
            found.append(probe)
    if not found:
        return None
    found.sort(key=lambda item: (item[1] >= 21, item[1]))
    return found[-1]


def _parse_driver_output(raw):
    if not raw:
        raise ValueError
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError
    if not text.endswith("\n"):
        raise ValueError
    rows = []
    for line in text.splitlines():
        cols = line.split("\t")
        if cols[0] == "OK" and len(cols) == 5:
            line_no = int(cols[1])
            if line_no < 1 or cols[4] not in ("0", "1"):
                raise ValueError
            rows.append({
                "line": line_no,
                "source": cols[2],
                "url": cols[3],
                "has_password": cols[4] == "1",
            })
        elif cols[0] == "ERR" and len(cols) == 3:
            line_no = int(cols[1])
            if line_no < 1:
                raise ValueError
            rows.append({"line": line_no, "code": cols[2]})
        else:
            raise ValueError
    return rows


def run_java_case(java, classes, workdir, case, newline):
    case_id = _safe_case_id(case.get("id"))
    payload = base64.b64encode(newline.join(case["lines"]).encode("utf-8"))
    try:
        done = subprocess.run(
            [str(java), "-ea", "-cp", str(classes), "ContractDriver"],
            input=payload,
            capture_output=True,
            cwd=str(workdir),
            env=_child_env(java.parent, workdir),
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return _error(case_id, -1, "java", "process_failed")
    if done.returncode != 0:
        return _error(case_id, -1, "java", "process_failed")
    if not done.stdout:
        return _error(case_id, -1, "java", "missing_output")
    try:
        actual = _parse_driver_output(done.stdout)
    except (ValueError, UnicodeError):
        return _error(case_id, -1, "java", "invalid_output")
    return compare_rows(case_id, actual, case["expected"])


def _compile(javac, parser, workdir):
    classes = workdir / "classes"
    classes.mkdir()
    driver = workdir / "ContractDriver.java"
    driver.write_text(DRIVER_SOURCE, encoding="utf-8")
    try:
        done = subprocess.run(
            [
                str(javac),
                "-encoding",
                "UTF-8",
                "-d",
                str(classes),
                str(parser),
                str(driver),
            ],
            capture_output=True,
            cwd=str(workdir),
            env=_child_env(javac.parent, workdir),
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError):
        raise ContractError("-", -1, "compile", "javac_failed")
    if done.returncode != 0 or not classes.is_dir():
        raise ContractError("-", -1, "compile", "javac_failed")
    return classes


def _check_negative_vectors(base):
    details = []

    def check_validation(mutator, category, field):
        data = copy.deepcopy(base)
        mutator(data)
        try:
            validate_vector(data)
        except ContractError as exc:
            if exc.category != category or exc.field != field:
                return False
            message = str(exc)
            if "https://" in message or "Tst" in message:
                return False
            if not re.fullmatch(
                r"case=[^\s]+ index=-?\d+ field=\S+ error=[a-z_]+", message
            ):
                return False
            return True
        return False

    checks = [
        (lambda d: d.__setitem__("version", 2), "unsupported_version", "version"),
        (lambda d: d.__setitem__("cases", []), "empty_cases", "cases"),
        (
            lambda d: d["cases"][1].__setitem__("id", d["cases"][0]["id"]),
            "duplicate_id",
            "id",
        ),
        (lambda d: d["cases"][0].__setitem__("lines", []), "empty_case", "lines"),
        (lambda d: d["cases"][0].pop("intent"), "missing_field", "intent"),
        (
            lambda d: d["cases"][0]["expected"][0].pop("url"),
            "missing_field",
            "expected[0].url",
        ),
        (
            lambda d: d["cases"][0]["expected"][0].__setitem__("unexpected", 1),
            "invalid_result_structure",
            "expected[0]",
        ),
    ]
    for mutator, category, field in checks:
        if not check_validation(mutator, category, field):
            details.append((category, field))
    return details


def main():
    workdir = None
    try:
        data = load_vector()
        validate_vector(data)
        cases = data["cases"]
        if len(cases) < 12:
            raise ContractError("-", -1, "cases", "too_few_cases")

        TEMP_BASE.mkdir(parents=True, exist_ok=True)
        workdir = Path(tempfile.mkdtemp(prefix="run-", dir=str(TEMP_BASE)))
        os.environ["TEMP"] = str(workdir)
        os.environ["TMP"] = str(workdir)
        os.environ["TMPDIR"] = str(workdir)

        resolved = resolve_jdk(workdir)
        if resolved is None:
            raise ContractError("-", -1, "jdk", "unavailable")
        bin_dir, jdk_major = resolved
        java = bin_dir / ("java.exe" if os.name == "nt" else "java")
        javac = bin_dir / ("javac.exe" if os.name == "nt" else "javac")
        classes = _compile(javac, PARSER, workdir)

        runs = 0
        for case in cases:
            for newline in ("\n", "\r\n"):
                error = run_java_case(java, classes, workdir, case, newline)
                if error is not None:
                    print(error)
                    return 1
                runs += 1
        if runs != 2 * len(cases):
            raise ContractError("-", -1, "rows", "run_count_mismatch")

        source_case = next(
            case for case in cases if case["id"] == "mixed-punctuation"
        )
        tampered_line = copy.deepcopy(source_case)
        tampered_line["expected"][0]["line"] += 1
        tampered_source = copy.deepcopy(source_case)
        tampered_source["expected"][0]["source"] = "baidu"
        shortened = copy.deepcopy(source_case)
        shortened["expected"].pop()
        negative_checks = [
            (tampered_line, "\n", "field=line error=mismatch"),
            (tampered_source, "\r\n", "field=source error=mismatch"),
            (shortened, "\n", "field=rows error=count_mismatch"),
        ]
        for case, newline, marker in negative_checks:
            error = run_java_case(java, classes, workdir, case, newline)
            if error is None or marker not in error:
                raise ContractError(
                    _safe_case_id(case.get("id")), -1, "negative", "undetected"
                )

        validation_failures = _check_negative_vectors(data)
        if validation_failures:
            category, field = validation_failures[0]
            raise ContractError("-", -1, field, category)

        print(
            "PASS share-routing-contract v1: "
            f"cases={len(cases)} newline_runs={runs} "
            f"java_cases={runs} negative_runs={len(negative_checks)} "
            f"validation_negatives=7 jdk_major={jdk_major}"
        )
        return 0
    except ContractError as exc:
        print(str(exc))
        return 1
    except Exception:
        print("case=- index=- field=script error=internal")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
