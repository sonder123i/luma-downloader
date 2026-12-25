"""Offline tests for scripts/bench_share_routing.py (synthetic fixtures only)."""

from __future__ import annotations

import copy
import hashlib
import io
import json
import os
import platform
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import scripts.bench_share_routing as bench  # noqa: E402

TMP_BASE = ROOT / ".tmp" / "batch-3" / "011A"


class FakeClock:
    """Returns scripted timestamps; fails if called more often than expected."""

    def __init__(self, timestamps):
        self._iter = iter(timestamps)
        self.calls = 0

    def __call__(self):
        self.calls += 1
        try:
            return next(self._iter)
        except StopIteration as exc:
            raise AssertionError("clock called more times than scripted") from exc

    def assert_exhausted(self):
        try:
            next(self._iter)
        except StopIteration:
            return
        raise AssertionError("clock script not fully consumed")


class SpyParser:
    def __init__(self, fail_on_call=None):
        self.calls = []
        self.fail_on_call = fail_on_call

    def __call__(self, text):
        self.calls.append(text)
        if self.fail_on_call is not None and len(self.calls) == self.fail_on_call:
            raise RuntimeError("boom secret https://private.example/s/Token123")
        return object()  # non-normalized sentinel proves normalization not used


def _temp_dir():
    TMP_BASE.mkdir(parents=True, exist_ok=True)
    return tempfile.TemporaryDirectory(prefix="ut-", dir=str(TMP_BASE))


class BenchParamsAndStatsTests(unittest.TestCase):
    def test_default_constants_and_param_limits(self):
        self.assertEqual(bench.DEFAULT_WARMUP, 5)
        self.assertEqual(bench.DEFAULT_ROUNDS, 50)
        bench.validate_params(0, 1)
        bench.validate_params(bench.WARMUP_MAX, bench.ROUNDS_MAX)

        for bad in (-1, bench.WARMUP_MAX + 1, True, False, 1.5, "5", None):
            with self.subTest(kind="warmup", value=bad):
                with self.assertRaises(bench.BenchError) as caught:
                    bench.validate_params(bad, 10)
                self.assertEqual(caught.exception.field, "warmup")

        for bad in (0, -3, bench.ROUNDS_MAX + 1, True, 2.0, "10", None):
            with self.subTest(kind="rounds", value=bad):
                with self.assertRaises(bench.BenchError) as caught:
                    bench.validate_params(1, bad)
                self.assertEqual(caught.exception.field, "rounds")

    def test_median_even_odd_and_no_mutation(self):
        even = [40, 10, 30, 20]
        odd = [9, 1, 5]
        summary_even = bench.summarize_samples(even)
        summary_odd = bench.summarize_samples(odd)
        self.assertEqual(even, [40, 10, 30, 20])
        self.assertEqual(
            summary_even, {"min": 10, "median": 25.0, "p95": 40, "max": 40}
        )
        self.assertEqual(summary_odd["median"], 5)
        self.assertEqual(summary_odd["min"], 1)
        self.assertEqual(summary_odd["max"], 9)
        self.assertEqual(bench.median([2, 2, 8, 10]), 5.0)
        with self.assertRaises(bench.BenchError):
            bench.summarize_samples([])

    def test_p95_nearest_rank_small_and_boundary_samples(self):
        self.assertEqual(bench.summarize_samples([7])["p95"], 7)
        self.assertEqual(bench.summarize_samples([10, 999])["p95"], 999)
        values = list(range(1, 21))  # n=20 -> rank ceil(0.95*20)=19 -> 19, not max 20
        self.assertEqual(bench.nearest_rank(values, 95), 19)
        self.assertEqual(bench.summarize_samples(values)["p95"], 19)
        shuffled = list(reversed(values))
        self.assertEqual(bench.nearest_rank(shuffled, 95), 19)
        self.assertEqual(bench.nearest_rank(list(range(1, 101)), 95), 95)


class BenchWorkloadAndTimingTests(unittest.TestCase):
    def test_workloads_lf_crlf_consistency_and_prejoined(self):
        data, _ = bench.load_fixture()
        workloads = bench.build_workloads(data["cases"])
        self.assertEqual(set(workloads), {"lf", "crlf"})
        self.assertEqual(len(workloads["lf"]), len(data["cases"]))
        self.assertEqual(len(workloads["crlf"]), len(data["cases"]))
        saw_multiline = False
        for case, lf_text, crlf_text in zip(
            data["cases"], workloads["lf"], workloads["crlf"]
        ):
            self.assertEqual(lf_text, "\n".join(case["lines"]))
            self.assertEqual(crlf_text, "\r\n".join(case["lines"]))
            self.assertEqual(crlf_text.replace("\r\n", "\n"), lf_text)
            self.assertEqual(lf_text.split("\n"), case["lines"])
            self.assertEqual(crlf_text.split("\r\n"), case["lines"])
            self.assertNotIn("\r", lf_text)
            if len(case["lines"]) > 1:
                saw_multiline = True
                self.assertIn("\r\n", crlf_text)
        self.assertTrue(saw_multiline)

    def test_warmup_excluded_per_round_calls_and_two_newlines(self):
        workloads = {"lf": ["l1", "l2", "l3"], "crlf": ["c1", "c2", "c3"]}
        # 3 measured rounds x 2 passes = 6 clock intervals.
        clock = FakeClock([
            100, 160,  # lf round 1 -> 60
            500, 600,  # crlf round 1 -> 100
            700, 790,  # lf round 2 -> 90
            1000, 1150,  # crlf round 2 -> 150
            2000, 2100,  # lf round 3 -> 100
            3000, 3150,  # crlf round 3 -> 150
        ])
        spy = SpyParser()
        samples = bench.run_benchmark(
            workloads, warmup=2, rounds=3, parse_fn=spy, clock=clock
        )
        clock.assert_exhausted()
        self.assertEqual(clock.calls, 12)  # warmup consumed zero clock calls
        self.assertEqual(samples["lf"], [60, 90, 100])
        self.assertEqual(samples["crlf"], [100, 150, 150])
        # Total calls: warmup 2*(3+3)=12 + measured 3*(3+3)=18 = 30.
        self.assertEqual(len(spy.calls), 30)
        expected_warmup = ["l1", "l2", "l3", "c1", "c2", "c3"] * 2
        self.assertEqual(spy.calls[:12], expected_warmup)
        expected_measured = ["l1", "l2", "l3", "c1", "c2", "c3"] * 3
        self.assertEqual(spy.calls[12:], expected_measured)

    def test_zero_warmup_still_times_each_pass_once_per_sample(self):
        workloads = {"lf": ["x", "y"], "crlf": ["x\r", "y\r"]}
        clock = FakeClock([10, 25, 30, 45, 50, 70, 80, 100])
        spy = SpyParser()
        samples = bench.run_benchmark(
            workloads, warmup=0, rounds=2, parse_fn=spy, clock=clock
        )
        clock.assert_exhausted()
        self.assertEqual(spy.calls, ["x", "y", "x\r", "y\r"] * 2)
        self.assertEqual(samples, {"lf": [15, 20], "crlf": [15, 20]})


class CorrectnessGateTests(unittest.TestCase):
    def test_real_fixture_passes_lf_and_crlf_before_timing(self):
        data, _ = bench.load_fixture()
        bench.check_correctness(data["cases"], bench.load_contract_module().run_windows_case)

    def test_only_none_is_success_and_newline_order(self):
        cases = [{"id": "case-a", "lines": ["a", "b"]}]
        seen = []

        def ok_run(case, newline):
            seen.append((case["id"], newline))
            return None

        bench.check_correctness(cases, ok_run)
        self.assertEqual(seen, [("case-a", "\n"), ("case-a", "\r\n")])

        def bad_crlf(case, newline):
            if newline == "\r\n":
                return "case=case-a index=1 field=source error=mismatch"
            return None

        with self.assertRaises(bench.BenchError) as caught:
            bench.check_correctness(cases, bad_crlf)
        msg = str(caught.exception)
        self.assertIn("case=case-a", msg)
        self.assertIn("field=source", msg)

        # Non-None non-string return is also failure (never treated as truthy pass).
        with self.assertRaises(bench.BenchError):
            bench.check_correctness(cases, lambda case, nl: 0)

    def test_run_case_exception_and_untrusted_error_redacted(self):
        cases = [{"id": "case-safe", "lines": ["https://secret.example/s/abc?pwd=xyz"]}]

        def raising_run(case, newline):
            raise ValueError("secret https://secret.example/s/abc?pwd=xyz")

        with self.assertRaises(bench.BenchError) as caught:
            bench.check_correctness(cases, raising_run)
        msg = str(caught.exception)
        self.assertIn("case=case-safe", msg)
        self.assertIn("field=parse", msg)
        self.assertNotIn("secret.example", msg)
        self.assertNotIn("xyz", msg)

        def malicious_return(case, newline):
            return "case=evil https://evil.example field=https://evil.example"

        with self.assertRaises(bench.BenchError) as caught2:
            bench.check_correctness(cases, malicious_return)
        self.assertNotIn("https://", str(caught2.exception))

    def test_main_correctness_failure_exits_1_no_report_no_benchmark(self):
        data, _ = bench.load_fixture()
        tampered = copy.deepcopy(data)
        tampered["cases"][0]["expected"][0]["line"] += 1
        spy = SpyParser()
        out, err = io.StringIO(), io.StringIO()
        with _temp_dir() as tmp:
            fixture_path = Path(tmp) / "tampered.json"
            fixture_path.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
            rc = bench.main(
                ["--warmup", "1", "--rounds", "2", "--json"],
                parse_fn=spy,
                fixture_path=fixture_path,
                stdout=out,
                stderr=err,
            )
        self.assertEqual(rc, 1)
        self.assertEqual(out.getvalue(), "")  # no passing performance report
        self.assertEqual(spy.calls, [])  # benchmark never started
        self.assertIn("field=line", err.getvalue())
        self.assertIn("error=mismatch", err.getvalue())
        self.assertNotIn("https://", err.getvalue())


class FixtureAndErrorHandlingTests(unittest.TestCase):
    def _run_with_bytes(self, raw_bytes):
        out, err = io.StringIO(), io.StringIO()
        with _temp_dir() as tmp:
            fixture_path = Path(tmp) / "fixture.json"
            fixture_path.write_bytes(raw_bytes)
            rc = bench.main(
                ["--warmup", "1", "--rounds", "2", "--json"],
                fixture_path=fixture_path,
                stdout=out,
                stderr=err,
            )
        return rc, out.getvalue(), err.getvalue()

    def test_bad_json_bad_version_and_missing_file_exit_1(self):
        rc, out, err = self._run_with_bytes(b"{not-json")
        self.assertEqual(rc, 1)
        self.assertEqual(out, "")
        self.assertIn("field=fixture", err)
        self.assertNotIn("not-json", err)

        data, _ = bench.load_fixture()
        bad_version = dict(data, version=2)
        rc2, out2, err2 = self._run_with_bytes(
            json.dumps(bad_version, ensure_ascii=False).encode("utf-8")
        )
        self.assertEqual(rc2, 1)
        self.assertEqual(out2, "")
        self.assertIn("field=version", err2)
        self.assertIn("error=unsupported_version", err2)

        out3, err3 = io.StringIO(), io.StringIO()
        with _temp_dir() as tmp:
            missing = Path(tmp) / "does-not-exist.json"
            rc3 = bench.main(["--json"], fixture_path=missing, stdout=out3, stderr=err3)
        self.assertEqual(rc3, 1)
        self.assertEqual(out3.getvalue(), "")
        self.assertNotIn(str(tmp), err3.getvalue())

    def test_benchmark_exception_during_warmup_and_measured_is_redacted(self):
        # Real correctness check passes via default run_case; parse_fn fails in benchmark.
        for fail_on in (1, 20):  # inside warmup (fail_on=1) and after warmup
            out, err = io.StringIO(), io.StringIO()
            spy = SpyParser(fail_on_call=fail_on)
            with _temp_dir() as tmp:
                fixture_path = Path(tmp) / "fixture.json"
                raw, _ = bench.load_fixture()
                fixture_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
                rc = bench.main(
                    ["--warmup", "1", "--rounds", "5", "--json"],
                    parse_fn=spy,
                    fixture_path=fixture_path,
                    stdout=out,
                    stderr=err,
                )
            self.assertEqual(rc, 1)
            self.assertEqual(out.getvalue(), "")
            self.assertIn("field=parse", err.getvalue())
            self.assertIn("error=exception", err.getvalue())
            self.assertNotIn("private.example", err.getvalue())
            self.assertNotIn("Traceback", err.getvalue())
            self.assertNotIn("Token123", err.getvalue())

    def test_invalid_cli_arguments_exit_1_without_echoing_raw_input(self):
        for argv in (
            ["--warmup", "-1", "--json"],
            ["--warmup", "999", "--json"],
            ["--rounds", "0", "--json"],
            ["--rounds", "999999", "--json"],
            ["--rounds", "abc-secret-value", "--json"],
            ["--unknown-flag", "x", "--json"],
        ):
            with self.subTest(argv=argv):
                out, err = io.StringIO(), io.StringIO()
                rc = bench.main(argv, stdout=out, stderr=err)
                self.assertEqual(rc, 1)
                self.assertEqual(out.getvalue(), "")
                self.assertTrue(err.getvalue().strip())
                self.assertNotIn("abc-secret-value", err.getvalue())
                self.assertNotIn("Traceback", err.getvalue())


class ReportSchemaAndRedactionTests(unittest.TestCase):
    def test_build_report_fields_and_nearest_rank_metadata(self):
        report = bench.build_report(
            samples_ns={"lf": [10, 20, 30, 40], "crlf": [5, 15, 25, 35]},
            case_count=4,
            warmup=2,
            rounds=4,
            fixture_sha256="a" * 64,
            python_version="3.12.0",
            implementation="CPython",
            system="Windows",
            architecture="AMD64",
        )
        self.assertEqual(report["schema_version"], bench.SCHEMA_VERSION)
        self.assertEqual(report["python_version"], "3.12.0")
        self.assertEqual(report["platform_architecture"], "AMD64")
        self.assertEqual(report["fixture_sha256"], "a" * 64)
        self.assertEqual(report["case_count"], 4)
        self.assertEqual(report["calls_per_round"], 4)
        self.assertEqual(report["valid_samples"], 4)
        self.assertEqual(report["unit"], "ns")
        self.assertEqual(report["p95_method"], "nearest-rank")
        self.assertEqual(set(report["line_endings"]), {"lf", "crlf"})
        self.assertEqual(
            set(report["line_endings"]["lf"]), {"min", "median", "p95", "max"}
        )
        self.assertEqual(report["line_endings"]["lf"]["median"], 25.0)
        self.assertEqual(report["line_endings"]["crlf"]["min"], 5)

    def test_cli_json_success_schema_fixture_hash_and_redaction(self):
        out, err = io.StringIO(), io.StringIO()
        rc = bench.main(["--warmup", "1", "--rounds", "4", "--json"], stdout=out, stderr=err)
        self.assertEqual(rc, 0, err.getvalue())
        self.assertEqual(err.getvalue(), "")
        raw_text = out.getvalue()
        report = json.loads(raw_text)
        data, _ = bench.load_fixture()
        fixture_bytes = Path(bench.FIXTURE_PATH).read_bytes()
        expected_hash = hashlib.sha256(fixture_bytes).hexdigest()
        self.assertEqual(report["fixture_sha256"], expected_hash)
        self.assertEqual(report["case_count"], len(data["cases"]))
        self.assertEqual(report["calls_per_round"], len(data["cases"]))
        self.assertEqual(report["valid_samples"], 4)
        self.assertEqual(report["warmup_rounds"], 1)
        self.assertEqual(report["unit"], "ns")
        for label in ("lf", "crlf"):
            stats = report["line_endings"][label]
            self.assertLessEqual(stats["min"], stats["median"])
            self.assertLessEqual(stats["median"], stats["max"])
            self.assertGreaterEqual(stats["p95"], stats["min"])
            self.assertLessEqual(stats["p95"], stats["max"])

        forbidden = [
            str(ROOT),
            str(Path.home()),
            "https://",
            "http://",
            platform.node(),
        ]
        for env_name in ("USERNAME", "COMPUTERNAME", "USERPROFILE", "APPDATA", "TEMP"):
            value = os.environ.get(env_name)
            if value and len(value) >= 4:
                forbidden.append(value)
        for needle in forbidden:
            if needle:
                self.assertNotIn(needle, raw_text, f"leaked token: {needle}")

    def test_non_json_cli_prints_safe_summary(self):
        out, err = io.StringIO(), io.StringIO()
        rc = bench.main(["--warmup", "0", "--rounds", "2"], stdout=out, stderr=err)
        self.assertEqual(rc, 0, err.getvalue())
        text = out.getvalue()
        self.assertIn("lf", text)
        self.assertIn("crlf", text)
        self.assertNotIn("https://", text)
        self.assertNotIn(str(ROOT), text)


if __name__ == "__main__":
    unittest.main()
