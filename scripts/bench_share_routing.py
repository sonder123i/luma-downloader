"""Offline Windows microbenchmark for link_input.parse_with_bt (TASK-011 / 011A).

Uses only the fixed synthetic share-routing v1 contract fixture and reuses the
existing contract validator and Windows case runner. Correctness (LF and CRLF)
is verified before timing; file I/O, joining, imports, normalization, contract
validation, logging and JSON output all stay outside the timed intervals.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import platform
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = ROOT / "tests" / "test_share_routing_contract.py"
FIXTURE_PATH = ROOT / "tests" / "fixtures" / "contracts" / "share-routing-v1.json"

SCHEMA_VERSION = 1
UNIT = "ns"
P95_METHOD = "nearest-rank"
DEFAULT_WARMUP = 5
DEFAULT_ROUNDS = 50
WARMUP_MIN = 0
WARMUP_MAX = 100
ROUNDS_MIN = 1
ROUNDS_MAX = 1000
LINE_ENDINGS = (("lf", "\n"), ("crlf", "\r\n"))

_SAFE_CASE_RE = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_SAFE_FIELD_RE = re.compile(r"[A-Za-z0-9_.\[\]-]{1,80}")
_SAFE_CATEGORY_RE = re.compile(r"[a-z_]{1,64}")
_SAFE_CONTRACT_ERROR_RE = re.compile(
    r"case=([A-Za-z0-9_.-]{1,64}) index=(-?\d{1,9}) "
    r"field=([A-Za-z0-9_.\[\]-]{1,80}) error=([a-z_]{1,64})"
)


class BenchError(Exception):
    """Error carrying only sanitized case id, index, field and category."""

    def __init__(self, case_id="-", index=-1, field="benchmark", category="error"):
        self.case_id = (
            case_id
            if isinstance(case_id, str) and _SAFE_CASE_RE.fullmatch(case_id)
            else "-"
        )
        self.index = index if type(index) is int else -1
        self.field = (
            field
            if isinstance(field, str) and _SAFE_FIELD_RE.fullmatch(field)
            else "-"
        )
        self.category = (
            category
            if isinstance(category, str) and _SAFE_CATEGORY_RE.fullmatch(category)
            else "error"
        )
        super().__init__(
            f"case={self.case_id} index={self.index} "
            f"field={self.field} error={self.category}"
        )


class _SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise BenchError("-", -1, "arguments", "invalid_argument")


def _ensure_root_on_path():
    root_str = str(ROOT)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)


def validate_params(warmup, rounds):
    if type(warmup) is not int or not (WARMUP_MIN <= warmup <= WARMUP_MAX):
        raise BenchError("-", -1, "warmup", "out_of_range")
    if type(rounds) is not int or not (ROUNDS_MIN <= rounds <= ROUNDS_MAX):
        raise BenchError("-", -1, "rounds", "out_of_range")


def load_contract_module(contract_path=CONTRACT_PATH):
    _ensure_root_on_path()
    spec = importlib.util.spec_from_file_location(
        "_share_routing_contract_local", Path(contract_path)
    )
    if spec is None or spec.loader is None:
        raise BenchError("-", -1, "contract", "load_failed")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception:
        raise BenchError("-", -1, "contract", "load_failed") from None
    for name in ("validate_vector", "run_windows_case", "normalize_windows"):
        if not callable(getattr(module, name, None)):
            raise BenchError("-", -1, "contract", "missing_function")
    return module


def load_fixture(fixture_path=FIXTURE_PATH, contract=None):
    path = Path(fixture_path)
    try:
        raw = path.read_bytes()
    except OSError:
        raise BenchError("-", -1, "fixture", "read_failed") from None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise BenchError("-", -1, "fixture", "invalid_json") from None
    if contract is None:
        contract = load_contract_module()
    try:
        contract.validate_vector(data)
    except Exception as exc:
        if all(hasattr(exc, attr) for attr in ("case_id", "index", "field", "category")):
            raise BenchError(exc.case_id, exc.index, exc.field, exc.category) from None
        raise BenchError("-", -1, "fixture", "validation_exception") from None
    return data, hashlib.sha256(raw).hexdigest()


def check_correctness(cases, run_case):
    """Run every case for LF and CRLF before any benchmark timing; None = pass."""
    for case in cases:
        case_id = case.get("id", "-") if isinstance(case, dict) else "-"
        for _label, newline in LINE_ENDINGS:
            try:
                error = run_case(case, newline)
            except Exception:
                raise BenchError(case_id, -1, "parse", "exception") from None
            if error is None:
                continue
            if isinstance(error, str):
                match = _SAFE_CONTRACT_ERROR_RE.fullmatch(error)
                if match:
                    raise BenchError(
                        match.group(1),
                        int(match.group(2)),
                        match.group(3),
                        match.group(4),
                    )
            raise BenchError(case_id, -1, "result", "mismatch")


def build_workloads(cases):
    """Pre-join sample lines outside the measurement interval."""
    return {
        key: [newline.join(case["lines"]) for case in cases]
        for key, newline in LINE_ENDINGS
    }


def median(values):
    if not values:
        raise BenchError("-", -1, "samples", "empty_samples")
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def nearest_rank(values, percent):
    if not values:
        raise BenchError("-", -1, "samples", "empty_samples")
    if type(percent) is not int or not (1 <= percent <= 100):
        raise BenchError("-", -1, "percentile", "out_of_range")
    ordered = sorted(values)
    n = len(ordered)
    rank = max(1, -(-percent * n // 100))  # ceil(percent * n / 100), exact int math
    return ordered[rank - 1]


def summarize_samples(values):
    if not values:
        raise BenchError("-", -1, "samples", "empty_samples")
    return {
        "min": min(values),
        "median": median(values),
        "p95": nearest_rank(values, 95),
        "max": max(values),
    }


def _run_pass(texts, parse_fn):
    for text in texts:
        try:
            parse_fn(text)
        except Exception:
            raise BenchError("-", -1, "parse", "exception") from None


def run_benchmark(workloads, *, warmup=DEFAULT_WARMUP, rounds=DEFAULT_ROUNDS,
                  parse_fn, clock=None):
    """Measure one full pass per sample set per round, per line ending.

    Returns raw per-round durations in nanoseconds: {"lf": [...], "crlf": [...]}.
    Normalization, comparison, file I/O and output are never called here.
    """
    validate_params(warmup, rounds)
    if not isinstance(workloads, dict):
        raise BenchError("-", -1, "workload", "invalid_structure")
    lf_texts = workloads.get("lf")
    crlf_texts = workloads.get("crlf")
    if not isinstance(lf_texts, list) or not isinstance(crlf_texts, list):
        raise BenchError("-", -1, "workload", "invalid_structure")
    if not lf_texts or len(lf_texts) != len(crlf_texts):
        raise BenchError("-", -1, "workload", "length_mismatch")
    if any(not isinstance(t, str) for t in (*lf_texts, *crlf_texts)):
        raise BenchError("-", -1, "workload", "invalid_structure")

    timer = time.perf_counter_ns if clock is None else clock
    passes = (("lf", lf_texts), ("crlf", crlf_texts))

    for _ in range(warmup):
        for _key, texts in passes:
            _run_pass(texts, parse_fn)

    samples = {"lf": [], "crlf": []}
    for _ in range(rounds):
        for key, texts in passes:
            start = timer()
            _run_pass(texts, parse_fn)
            end = timer()
            samples[key].append(end - start)
    return samples


def build_report(*, samples_ns, case_count, warmup, rounds, fixture_sha256,
                 python_version=None, implementation=None, system=None,
                 architecture=None):
    lf_samples = samples_ns["lf"]
    crlf_samples = samples_ns["crlf"]
    if len(lf_samples) != len(crlf_samples) or not lf_samples:
        raise BenchError("-", -1, "samples", "length_mismatch")
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "share-routing-python-microbench",
        "status": "ok",
        "scope": "dev-machine-microbenchmark",
        "parser": "link_downloader.link_input.parse_with_bt",
        "python_implementation": implementation or platform.python_implementation(),
        "python_version": python_version or platform.python_version(),
        "platform_system": system or platform.system(),
        "platform_architecture": architecture or platform.machine(),
        "fixture_sha256": fixture_sha256,
        "case_count": case_count,
        "calls_per_round": case_count,
        "warmup_rounds": warmup,
        "rounds": rounds,
        "valid_samples": len(lf_samples),
        "unit": UNIT,
        "p95_method": P95_METHOD,
        "line_endings": {
            "lf": summarize_samples(lf_samples),
            "crlf": summarize_samples(crlf_samples),
        },
    }


def _default_parser():
    _ensure_root_on_path()
    try:
        from link_downloader import torrent_input as _preloaded_torrent  # noqa: F401
        from link_downloader.link_input import parse_with_bt
    except Exception:
        raise BenchError("-", -1, "import", "failed") from None
    return parse_with_bt


def _format_human(report):
    lines = [
        f"kind={report['kind']} schema={report['schema_version']} status={report['status']}",
        (
            f"fixture_sha256={report['fixture_sha256']} cases={report['case_count']} "
            f"warmup={report['warmup_rounds']} rounds={report['rounds']} "
            f"valid_samples={report['valid_samples']} unit={report['unit']} "
            f"p95_method={report['p95_method']}"
        ),
    ]
    for key in ("lf", "crlf"):
        stats = report["line_endings"][key]
        lines.append(
            f"{key} min={stats['min']} median={stats['median']} "
            f"p95={stats['p95']} max={stats['max']} unit={report['unit']}"
        )
    return "\n".join(lines) + "\n"


def main(argv=None, *, clock=None, parse_fn=None, run_case=None,
         fixture_path=FIXTURE_PATH, contract_path=CONTRACT_PATH,
         stdout=None, stderr=None):
    out = sys.stdout if stdout is None else stdout
    err = sys.stderr if stderr is None else stderr

    parser = _SafeArgumentParser(
        description="Offline microbenchmark for parse_with_bt on fixed synthetic v1 fixture."
    )
    parser.add_argument("--warmup", type=int, default=DEFAULT_WARMUP,
                        help=f"warmup rounds ({WARMUP_MIN}..{WARMUP_MAX})")
    parser.add_argument("--rounds", type=int, default=DEFAULT_ROUNDS,
                        help=f"measured rounds ({ROUNDS_MIN}..{ROUNDS_MAX})")
    parser.add_argument("--json", action="store_true",
                        help="write sanitized JSON report to stdout")

    try:
        try:
            args = parser.parse_args(argv)
        except SystemExit as exc:
            return int(exc.code or 0)
        validate_params(args.warmup, args.rounds)

        contract = load_contract_module(contract_path)
        data, fixture_sha256 = load_fixture(fixture_path, contract=contract)
        cases = data["cases"]
        run_case_fn = run_case if run_case is not None else contract.run_windows_case

        # Hard gate: every LF and CRLF case must pass before any timed round.
        check_correctness(cases, run_case_fn)
        workloads = build_workloads(cases)

        parser_fn = parse_fn if parse_fn is not None else _default_parser()
        timer = time.perf_counter_ns if clock is None else clock
        samples_ns = run_benchmark(
            workloads,
            warmup=args.warmup,
            rounds=args.rounds,
            parse_fn=parser_fn,
            clock=timer,
        )
        report = build_report(
            samples_ns=samples_ns,
            case_count=len(cases),
            warmup=args.warmup,
            rounds=args.rounds,
            fixture_sha256=fixture_sha256,
        )
    except BenchError as exc:
        err.write(str(exc) + "\n")
        return 1
    except Exception:
        err.write(str(BenchError("-", -1, "benchmark", "internal_error")) + "\n")
        return 1

    if args.json:
        out.write(json.dumps(report, ensure_ascii=True, indent=2, sort_keys=True) + "\n")
    else:
        out.write(_format_human(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
