"""Offline boundary checks for the queue-regression / real-engine split (005D).

Every check is synthetic or static AST analysis. The real ``pan-engine.exe`` is
never opened, hashed, copied, statted for content, or executed: tests point
``PAN_BINARY`` at harmless marker files or nonexistent paths inside temporary
directories, and use mock subprocess runners plus fake unittest runners.
"""

from __future__ import annotations

import ast
import contextlib
import fnmatch
import hashlib
import importlib.util
import io
import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

from tests import pan_engine_recovery_smoke as smoke  # noqa: E402
from tests import test_queue_regression as qr  # noqa: E402

EXPECTED_QUEUE_TESTS = {
    "test_web_controls_apply_to_new_transfers",
    "test_pan_completion_only_on_live_transition",
    "test_pan_directory_only_changes_before_launch",
    "test_dash_pause_is_enabled_only_after_a_checkpoint",
    "test_pause_then_remove_discards_bytes_and_drops_retired_stage",
    "test_pause_with_unpublished_product_still_blocks_removal",
    "test_web_and_video_run_independently_and_keep_lane_order",
    "test_pause_retry_ignores_previous_attempt_and_cancel_discards_checkpoint",
    "test_shutdown_waits_for_both_workers_before_unlocking",
    "test_video_baidu_and_quark_share_one_queue",
    "test_video_queued_cancel_and_failed_retry",
    "test_video_running_cancel_updates_the_row",
    "test_pan_controls_route_pause_and_resume_to_the_selected_task",
    "test_pan_storage_error_is_shown_and_action_error_keeps_rows",
    "test_pan_restart_reloads_tasks_into_the_same_tree",
    "test_restart_converts_interrupted_video_records_to_paused",
    "test_shutdown_while_running_persists_a_paused_record",
    "test_video_write_failure_is_reported_without_leaving_a_task",
    "test_failed_commit_reports_storage_error_and_rolls_back",
}

EXPECTED_REAL_METHOD = "test_two_provider_tasks_survive_engine_restart"
MOVED_OUT_IDS = ["PanEngineRecoveryTest.test_two_provider_tasks_survive_engine_restart"]

# Original AST dumps (include_attributes=False) captured before moving the class.
ORIGINAL_METHOD_AST_SHA256 = {
    "_run_engine": "1d452fa328b20987c6fd4b465c8b206ab5d5ba10e8dab3e817284b398e07e7bd",
    "test_two_provider_tasks_survive_engine_restart": (
        "ee9e04ae1b11d78decf491cf41859af60f0c8eb47c25603f3a8b089b657c4305"
    ),
}

_APP = None


def setUpModule():
    global _APP
    _APP = QApplication.instance() or QApplication([])


def _suite_test_ids(suite):
    ids = []
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            ids.extend(_suite_test_ids(item))
        else:
            ids.append(item.id())
    return ids


def _ast_method_hashes(module_path, class_name):
    tree = ast.parse(Path(module_path).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            return {
                item.name: hashlib.sha256(
                    ast.dump(item, include_attributes=False).encode("utf-8")
                ).hexdigest()
                for item in node.body
                if isinstance(item, ast.FunctionDef)
            }
    raise AssertionError(f"class {class_name} not found in {module_path}")


class QueueEngineBoundaryTest(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="queue-engine-boundary-")
        self.addCleanup(self._temp.cleanup)
        self.temp_dir = Path(self._temp.name)
        # Harmless non-executable marker standing in for "engine exists".
        self.marker_binary = self.temp_dir / "synthetic-pan-engine-marker.bin"
        self.marker_binary.write_bytes(b"NOT_AN_EXECUTABLE_005D_MARKER\n")
        self.missing_binary = self.temp_dir / "missing" / "pan-engine.exe"

    def test_queue_module_discovery_is_synthetic_only_and_exports_fixtures(self):
        self.assertFalse(hasattr(qr, "PanEngineRecoveryTest"))
        self.assertFalse(hasattr(qr, "PAN_BINARY"))
        for symbol in ("FakeDownloadJob", "FakePanEngine", "pan_task", "QueueTestCase",
                       "setUpModule", "_scratch"):
            self.assertTrue(hasattr(qr, symbol), f"missing legacy export {symbol}")

        suite = unittest.defaultTestLoader.loadTestsFromModule(qr)
        ids = _suite_test_ids(suite)
        self.assertEqual(len(ids), 19)
        expected_ids = {f"{qr.__name__}.QueueTestCase.{name}" for name in EXPECTED_QUEUE_TESTS}
        self.assertEqual(set(ids), expected_ids)
        self.assertFalse([i for i in ids if "PanEngineRecoveryTest" in i])

        # Default unittest discovery pattern must not match the smoke filename.
        self.assertFalse(fnmatch.fnmatch(Path(smoke.__file__).name, "test*.py"))
        self.assertTrue(fnmatch.fnmatch("test_queue_regression.py", "test*.py"))
        self.assertTrue(Path(qr.__file__).is_file())
        # Explicitly do NOT run discover('tests'): other test modules have import side effects.
        loader = unittest.defaultTestLoader
        self.assertEqual(loader.testMethodPrefix, "test")

    def test_old_and_new_method_union_matches_original_without_overlap(self):
        old_queue = {
            name for name in vars(qr.QueueTestCase)
            if name.startswith("test") and callable(getattr(qr.QueueTestCase, name))
        }
        new_smoke = {
            name for name in vars(smoke.PanEngineRecoveryTest)
            if name.startswith("test") and callable(getattr(smoke.PanEngineRecoveryTest, name))
        }
        self.assertEqual(old_queue, EXPECTED_QUEUE_TESTS)
        self.assertEqual(new_smoke, {EXPECTED_REAL_METHOD})
        self.assertEqual(old_queue & new_smoke, set())
        self.assertEqual(len(old_queue | new_smoke), 20)
        moved = sorted(
            (old_queue | new_smoke) ^ EXPECTED_QUEUE_TESTS
        )
        self.assertEqual(moved, [EXPECTED_REAL_METHOD])
        self.assertEqual(MOVED_OUT_IDS, ["PanEngineRecoveryTest.test_two_provider_tasks_survive_engine_restart"])

    def test_moved_real_test_preserves_original_data_timeout_and_assertions_ast(self):
        hashes = _ast_method_hashes(smoke.__file__, "PanEngineRecoveryTest")
        for method_name, expected_hash in ORIGINAL_METHOD_AST_SHA256.items():
            self.assertEqual(hashes.get(method_name), expected_hash, method_name)

    def test_queue_regression_ast_has_no_subprocess_or_engine_binary(self):
        tree = ast.parse(Path(qr.__file__).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                if isinstance(node, ast.Import):
                    self.assertFalse(any(a.name.split(".")[0] == "subprocess" for a in node.names))
                else:
                    self.assertNotEqual(node.module, "subprocess")
            if isinstance(node, ast.ClassDef):
                self.assertNotEqual(node.name, "PanEngineRecoveryTest")
            if isinstance(node, ast.Name):
                self.assertNotIn(node.id, {"PAN_BINARY", "PanEngineRecoveryTest"})
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                self.assertNotIn("pan-engine.exe", node.value)

    def test_fake_engine_error_pause_restart_and_cleanup_cases_still_exist(self):
        required = {
            "error": [
                "test_pan_storage_error_is_shown_and_action_error_keeps_rows",
                "test_video_write_failure_is_reported_without_leaving_a_task",
                "test_failed_commit_reports_storage_error_and_rolls_back",
            ],
            "pause": [
                "test_dash_pause_is_enabled_only_after_a_checkpoint",
                "test_pan_controls_route_pause_and_resume_to_the_selected_task",
            ],
            "restart": [
                "test_pan_restart_reloads_tasks_into_the_same_tree",
                "test_restart_converts_interrupted_video_records_to_paused",
            ],
            "cleanup": [
                "test_pause_then_remove_discards_bytes_and_drops_retired_stage",
                "test_shutdown_waits_for_both_workers_before_unlocking",
            ],
        }
        for group, names in required.items():
            for name in names:
                method = getattr(qr.QueueTestCase, name, None)
                self.assertTrue(callable(method), f"{group} case missing: {name}")
                self.assertIn(name, EXPECTED_QUEUE_TESTS)

        # Fake engine transport itself is in-memory only: error callback, listTasks, shutdown.
        engine = qr.FakePanEngine()
        self.addCleanup(engine.deleteLater)
        seen = []
        engine.fail_error = "engine refused"
        engine.request("pause", {"id": "b1"}, lambda result, err: seen.append((result, err)))
        self.assertEqual(seen, [(None, "engine refused")])
        engine.list_tasks = [{"id": "b1"}]
        engine.request("listTasks", callback=lambda result, err: seen.append((result, err)))
        self.assertEqual(seen[-1], ([{"id": "b1"}], ""))
        engine.shutdown()
        self.assertTrue(engine.closing)

    def test_no_flag_never_spawns_even_when_binary_exists(self):
        for candidate in (self.marker_binary, self.missing_binary):
            with self.subTest(binary_present=candidate.exists()):
                with mock.patch.object(smoke, "PAN_BINARY", candidate), \
                        mock.patch.object(smoke.subprocess, "run") as run_mock, \
                        mock.patch.object(smoke.unittest, "TextTestRunner") as runner_cls:
                    rc = smoke.main([])
                    self.assertEqual(rc, 0)
                    run_mock.assert_not_called()
                    runner_cls.assert_not_called()
                    self.assertFalse(smoke._REAL_ENGINE_ENABLED)

    def test_explicit_flag_with_missing_binary_is_blocked_nonzero(self):
        stderr = io.StringIO()
        with mock.patch.object(smoke, "PAN_BINARY", self.missing_binary), \
                mock.patch.object(smoke.subprocess, "run") as run_mock, \
                mock.patch.object(smoke.unittest, "TextTestRunner") as runner_cls, \
                contextlib.redirect_stderr(stderr):
            rc = smoke.main(["--run-real-engine"])
        self.assertNotEqual(rc, 0)
        self.assertEqual(rc, 2)
        self.assertIn("BLOCKED", stderr.getvalue())
        run_mock.assert_not_called()
        runner_cls.assert_not_called()
        self.assertFalse(smoke._REAL_ENGINE_ENABLED)

    def test_direct_unittest_load_and_env_vars_cannot_bypass_gate(self):
        env_vars = {
            "PAN_ENGINE_RECOVERY": "1",
            "RUN_REAL_ENGINE": "1",
            "LUMA_RUN_REAL_ENGINE": "1",
            "PAN_ENGINE_SMOKE": "1",
        }
        with mock.patch.object(smoke, "PAN_BINARY", self.marker_binary), \
                mock.patch.object(smoke.subprocess, "run") as run_mock, \
                mock.patch.dict(os.environ, env_vars):
            # Direct loadTestsFromModule / loadTestsFromName execution.
            result = unittest.TextTestRunner(stream=io.StringIO()).run(
                unittest.defaultTestLoader.loadTestsFromModule(smoke)
            )
            self.assertEqual(result.testsRun, 1)
            self.assertEqual(len(result.skipped), 1)
            self.assertEqual(result.failures, [])
            self.assertEqual(result.errors, [])

            by_name = unittest.defaultTestLoader.loadTestsFromName(
                "tests.pan_engine_recovery_smoke.PanEngineRecoveryTest"
            )
            result_named = unittest.TextTestRunner(stream=io.StringIO()).run(by_name)
            self.assertEqual(result_named.testsRun, 1)
            self.assertEqual(len(result_named.skipped), 1)

            # Fresh module object loaded directly from file (simulates fresh import).
            unique_name = f"pan_engine_recovery_smoke_fresh_{uuid.uuid4().hex}"
            spec = importlib.util.spec_from_file_location(unique_name, smoke.__file__)
            fresh = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(fresh)
            self.assertFalse(fresh._REAL_ENGINE_ENABLED)
            with mock.patch.object(fresh, "PAN_BINARY", self.marker_binary):
                fresh_result = unittest.TextTestRunner(stream=io.StringIO()).run(
                    unittest.defaultTestLoader.loadTestsFromTestCase(fresh.PanEngineRecoveryTest)
                )
                self.assertEqual(fresh_result.testsRun, 1)
                self.assertEqual(len(fresh_result.skipped), 1)
                self.assertFalse(fresh._REAL_ENGINE_ENABLED)
            run_mock.assert_not_called()

    def test_smoke_blocks_incomplete_and_invalid_invocations(self):
        flag = "--run-real-engine"
        with mock.patch.object(smoke, "PAN_BINARY", self.marker_binary), \
                mock.patch.object(smoke.subprocess, "run", side_effect=AssertionError), \
                mock.patch.object(smoke.unittest, "TextTestRunner") as runner, \
                contextlib.redirect_stderr(io.StringIO()):
            for argv in (["--typo"], [flag, flag], [flag, "--extra"]):
                self.assertEqual(smoke.main(argv), 2)
            runner.assert_not_called()
            for count, attr in ((0, None), (2, None), (1, "skipped"), (1, "expectedFailures")):
                result = unittest.TestResult()
                result.testsRun = count
                if attr:
                    getattr(result, attr).append((self, "synthetic"))
                runner.return_value.run.return_value = result
                self.assertEqual(smoke.main([flag]), 2)
                self.assertFalse(smoke._REAL_ENGINE_ENABLED)

    def test_explicit_flag_branch_with_fake_runner_and_harmless_marker(self):
        # Fake runner never executes tests: verifies explicit-branch wiring only.
        captured_suites = []

        class FakeRunner:
            def __init__(self, verbosity=0, ok=True):
                self.verbosity = verbosity

            def run(self, suite):
                captured_suites.append(suite)
                outcome = unittest.TestResult()
                outcome.testsRun = 1
                return outcome

        with mock.patch.object(smoke, "PAN_BINARY", self.marker_binary), \
                mock.patch.object(smoke.subprocess, "run") as run_mock, \
                mock.patch.object(smoke.unittest, "TextTestRunner", FakeRunner):
            self.assertFalse(smoke._REAL_ENGINE_ENABLED)
            rc = smoke.main(["--run-real-engine"])
            self.assertEqual(rc, 0)
            self.assertFalse(smoke._REAL_ENGINE_ENABLED)
            self.assertEqual(len(captured_suites), 1)
            ids = _suite_test_ids(captured_suites[0])
            self.assertEqual(
                ids,
                [f"{smoke.__name__}.PanEngineRecoveryTest.{EXPECTED_REAL_METHOD}"],
            )
            run_mock.assert_not_called()

        class FailingRunner(FakeRunner):
            def run(self, suite):
                outcome = mock.Mock()
                outcome.wasSuccessful.return_value = False
                return outcome

        with mock.patch.object(smoke, "PAN_BINARY", self.marker_binary), \
                mock.patch.object(smoke.unittest, "TextTestRunner", FailingRunner):
            self.assertEqual(smoke.main(["--run-real-engine"]), 1)
            self.assertFalse(smoke._REAL_ENGINE_ENABLED)


if __name__ == "__main__":
    unittest.main()
