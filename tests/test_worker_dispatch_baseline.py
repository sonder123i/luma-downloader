"""Offline tests for scripts/audit_worker_dispatch.py (static AST only, no worker import)."""

import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "audit_worker_dispatch.py"
FIXTURE = ROOT / "tests" / "fixtures" / "worker-dispatch-v1.json"
WORKER_PATH = "link_downloader/worker.py"

spec = importlib.util.spec_from_file_location("audit_worker_dispatch", SCRIPT)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


# Typed by hand from a second manual pass over worker._run source branches,
# independent of extractor output and of the JSON fixture.
HAND_VERIFIED_OPERATIONS = frozenset({
    "expand_share",
    "inspect_web_media", "download_web_media",
    "inspect_douyin_series",
    "inspect_douyin_gallery", "download_douyin_media",
    "inspect_kuaishou_gallery", "download_kuaishou_media",
    "inspect_instagram_gallery", "download_instagram_media",
    "inspect_x_gallery", "download_x_media",
    "inspect_xiaohongshu_gallery", "download_xiaohongshu_media",
    "download_danmaku", "bili_tv_status", "core_update_status",
    "inspect_youtube_playlist", "inspect_space", "inspect_favorites",
    "inspect_bilibili_opus", "download_bilibili_media",
    "sniff_static", "check_login", "inspect_collection", "inspect_parts",
    "download_comments", "record_live", "inspect_subscription", "inspect",
    "download_subtitle", "download_cover", "download_clip",
    "download_audio", "download_original_audio",
})

BASE_SRC = '''def _run(request):
    operation = request["operation"]
    if operation == "inspect":
        info = engine.extract_info(request["url"])
        send("result", title=info.get("title"))
        return
    check_url(request["url"])
    if operation in {"download", "download_audio"}:
        filename = engine.download(request["url"], request.get("stage"))
        if request.get("embed_source"):
            mux(filename)
        send("result", filename=filename)
        return
    send("result", filename=default_download(request))
'''


def expected_entry(ops, calls=(), sub_branches=None, options=()):
    return {
        "operations": sorted(ops),
        "calls": sorted(calls),
        "sub_branches": list(sub_branches or []),
        "options": sorted(options),
    }


def expected_doc(entries, prelude_calls=(), default_mode="fallthrough", default_rejects=False, default_calls=()):
    summaries = {
        ("explicit_else", True): "显式 else 分支直接拒绝未知 operation",
        ("explicit_else", False): "显式 else 分支作为兜底处理路径",
        ("fallthrough", True): "末尾默认路径含无条件 raise 拒绝未知值",
        ("fallthrough", False): "未匹配顶层分支后顺序落入末尾默认路径，无显式未知 operation 拒绝",
        ("none", False): "无独立默认路径（无剩余末尾语句或显式 else）",
    }
    return {
        "version": 1,
        "source": WORKER_PATH,
        "function": "_run",
        "entries": entries,
        "prelude_calls": sorted(prelude_calls),
        "default": {
            "mode": default_mode,
            "rejects_unknown": default_rejects,
            "calls": sorted(default_calls),
            "summary": summaries[(default_mode, default_rejects)],
        },
    }


BASELINE_A = expected_doc(
    [
        expected_entry(["inspect"], calls=["engine.extract_info", "info.get", "send"]),
        expected_entry(
            ["download", "download_audio"],
            calls=["engine.download", "mux", "request.get", "send"],
            options=["request.get('embed_source')"],
        ),
    ],
    prelude_calls=["check_url"],
    default_calls=["default_download", "send"],
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class RealBaselineTests(unittest.TestCase):
    def setUp(self):
        self.fixture_text = FIXTURE.read_text(encoding="utf-8-sig")
        self.fixture = json.loads(self.fixture_text)
        self.source = (ROOT / WORKER_PATH).read_text(encoding="utf-8-sig")

    def test_real_source_matches_frozen_fixture_without_importing_worker(self):
        before = set(sys.modules)
        result = audit.analyze(self.source, WORKER_PATH)
        self.assertNotIn("link_downloader.worker", set(sys.modules) - before)
        self.assertNotIn("link_downloader.worker", sys.modules)
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(result["duplicates"], [])
        self.assertEqual(audit.compare_documents(result["document"], self.fixture), [])
        self.assertEqual(result["document"], self.fixture)

    def test_fixture_matches_hand_verified_actions_groups_and_high_risk_calls(self):
        doc = self.fixture
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["source"], WORKER_PATH)
        self.assertEqual(doc["function"], "_run")
        self.assertEqual(len(doc["entries"]), 27)
        ops_flat = [op for e in doc["entries"] for op in e["operations"]]
        self.assertEqual(len(ops_flat), len(set(ops_flat)))
        self.assertEqual(set(ops_flat), set(HAND_VERIFIED_OPERATIONS))
        self.assertEqual(len(HAND_VERIFIED_OPERATIONS), 35)
        # Bare "download" has no top-level if: it is routed by the default tail.
        self.assertNotIn("download", ops_flat)

        by_ops = {tuple(e["operations"]): e for e in doc["entries"]}
        for key in [
            ("download_web_media", "inspect_web_media"),
            ("download_douyin_media", "inspect_douyin_gallery"),
            ("download_kuaishou_media", "inspect_kuaishou_gallery"),
            ("download_instagram_media", "inspect_instagram_gallery"),
            ("download_x_media", "inspect_x_gallery"),
            ("download_xiaohongshu_media", "inspect_xiaohongshu_gallery"),
            ("download_bilibili_media", "inspect_bilibili_opus"),
            ("download_audio", "download_original_audio"),
        ]:
            self.assertIn(key, by_ops)

        clip = by_ops[("download_clip",)]["calls"]
        for name in ("clip_download.validate_clip_range", "clip_download.verify_output", "discard_stage", "verify_selected_output"):
            self.assertIn(name, clip)
        sub = by_ops[("download_subtitle",)]
        self.assertIn("subtitle_download.download_subtitle", sub["calls"])
        self.assertIn("product_check.mux", sub["calls"])
        self.assertIn("request.get('embed_source')", sub["options"])
        audio = by_ops[("download_audio", "download_original_audio")]
        self.assertIn("native_audio.extract", audio["calls"])
        self.assertEqual(audio["sub_branches"], [
            {"operations": ["download_original_audio"], "has_orelse": False},
            {"operations": ["download_original_audio"], "has_orelse": False},
        ])

        default = doc["default"]
        self.assertEqual(default["mode"], "fallthrough")
        self.assertIs(default["rejects_unknown"], False)
        self.assertIn("product_check.inspect", default["calls"])

        forbidden_keys = {"lineno", "end_lineno", "col_offset", "end_col_offset", "timestamp"}
        stack = [doc]
        while stack:
            cur = stack.pop()
            if isinstance(cur, dict):
                self.assertTrue(forbidden_keys.isdisjoint(cur), f"volatile key in {cur.keys()}")
                stack.extend(cur.values())
            elif isinstance(cur, list):
                stack.extend(cur)
        self.assertNotIn(":\\users\\", self.fixture_text.lower())


class SyntheticDriftTests(unittest.TestCase):
    def test_base_sample_matches_handwritten_expectation(self):
        r = audit.analyze(BASE_SRC)
        self.assertEqual(r["unresolved"], [])
        self.assertEqual(r["duplicates"], [])
        self.assertEqual(r["document"], BASELINE_A)
        self.assertEqual(audit.compare_documents(r["document"], BASELINE_A), [])

    def test_added_operation_reported_as_extra(self):
        src = BASE_SRC.replace(
            '    send("result", filename=default_download(request))',
            '    if operation == "extra_op":\n        extra_run()\n        return\n    send("result", filename=default_download(request))',
        )
        r = audit.analyze(src)
        issues = audit.compare_documents(r["document"], BASELINE_A, r["unresolved"], r["duplicates"])
        self.assertTrue(issues)
        self.assertTrue(any("多余动作" in i and "extra_op" in i for i in issues), issues)

    def test_missing_operation_reported_as_missing(self):
        src = BASE_SRC.replace(
            '    if operation == "inspect":\n        info = engine.extract_info(request["url"])\n        send("result", title=info.get("title"))\n        return\n',
            "",
        )
        r = audit.analyze(src)
        issues = audit.compare_documents(r["document"], BASELINE_A)
        self.assertTrue(any("缺失动作" in i and "inspect" in i for i in issues), issues)

    def test_duplicate_top_level_entry_is_detected_and_nonzero(self):
        src = BASE_SRC.replace(
            '    send("result", filename=default_download(request))',
            '    if operation == "inspect":\n        send("result")\n        return\n    send("result", filename=default_download(request))',
        )
        r = audit.analyze(src)
        self.assertEqual(len(r["duplicates"]), 1)
        self.assertEqual(r["duplicates"][0]["operation"], "inspect")
        lines = r["duplicates"][0]["lines"]
        self.assertEqual(len(lines), 2)
        self.assertLess(lines[0], lines[1])
        issues = audit.compare_documents(r["document"], BASELINE_A, r["unresolved"], r["duplicates"])
        self.assertTrue(any("重复入口" in i for i in issues), issues)

    def test_group_internal_repeated_check_is_not_duplicate_entry(self):
        src = '''def _run(request):
    operation = request["operation"]
    if operation in ("download_audio", "download_original_audio"):
        if operation == "download_original_audio":
            prepare()
        if operation == "download_original_audio":
            extract()
        send("result")
        return
    send("result", filename=default_download(request))
'''
        r = audit.analyze(src)
        self.assertEqual(r["duplicates"], [])
        self.assertEqual(r["unresolved"], [])
        expected = expected_doc(
            [expected_entry(
                ["download_audio", "download_original_audio"],
                calls=["extract", "prepare", "send"],
                sub_branches=[
                    {"operations": ["download_original_audio"], "has_orelse": False},
                    {"operations": ["download_original_audio"], "has_orelse": False},
                ],
            )],
            default_calls=["default_download", "send"],
        )
        self.assertEqual(r["document"], expected)
        self.assertEqual(audit.compare_documents(r["document"], expected), [])

    def test_reverse_comparison_matches_normal_equality(self):
        src = BASE_SRC.replace('if operation == "inspect":', 'if "inspect" == operation:')
        r = audit.analyze(src)
        self.assertEqual(r["document"], BASELINE_A)
        self.assertEqual(audit.compare_documents(r["document"], BASELINE_A), [])

    def test_set_order_and_tuple_membership_do_not_drift(self):
        for expr in ('{"download_audio", "download"}', '("download_audio", "download")', '["download_audio", "download"]'):
            src = BASE_SRC.replace('{"download", "download_audio"}', expr)
            r = audit.analyze(src)
            self.assertEqual(r["document"], BASELINE_A, expr)
            self.assertEqual(audit.compare_documents(r["document"], BASELINE_A), [])

    def test_comments_and_string_literals_are_ignored(self):
        src = (
            '# if operation == "comment_fake": pass\n'
            + BASE_SRC.replace(
                '        info = engine.extract_info(request["url"])\n',
                '        note = "if operation == \'str_fake\': pass"\n        info = engine.extract_info(request["url"])\n',
            )
            + '\nFAKE = "operation in {\'outside_str_fake\'}"\n'
        )
        r = audit.analyze(src)
        self.assertEqual(r["document"], BASELINE_A)

    def test_fake_branches_outside_target_and_in_nested_functions_ignored(self):
        src = (
            'operation = "outside"\nif operation == "outside_fake":\n    outside_call()\n'
            + BASE_SRC.replace(
                '        return\n    check_url',
                '        def helper():\n            if operation == "nested_fake":\n                nested_call()\n        return\n    check_url',
            )
            + '\ndef main():\n    operation = request["operation"]\n    if operation == "main_fake":\n        main_fake_call()\n'
            + '\ndef download_diagnostic(error, operation):\n    if operation == "diag_fake":\n        return "x"\n'
        )
        r = audit.analyze(src)
        self.assertEqual(r["document"], BASELINE_A)

    def test_unknown_dynamic_membership_top_level_marked_unresolved(self):
        src = BASE_SRC.replace('if operation == "inspect":', 'if operation in DYNAMIC_OPS:')
        rel = "custom/rel_worker.py"
        r = audit.analyze(src, rel)
        self.assertEqual(len(r["unresolved"]), 1)
        item = r["unresolved"][0]
        expected_line = src[:src.index("if operation in DYNAMIC_OPS")].count("\n") + 1
        self.assertEqual(item["path"], rel)
        self.assertEqual(item["line"], expected_line)
        self.assertEqual(item["kind"], "top_dispatch")
        issues = audit.compare_documents(r["document"], BASELINE_A, r["unresolved"], r["duplicates"])
        self.assertTrue(any("未解析" in i and f"{rel}:{expected_line}" in i for i in issues), issues)

    def test_unknown_dynamic_set_element_and_inner_condition_unresolved(self):
        src1 = BASE_SRC.replace('{"download", "download_audio"}', '("download", dynamic_name)')
        r1 = audit.analyze(src1)
        self.assertTrue(any(u["kind"] == "top_dispatch" for u in r1["unresolved"]))
        self.assertTrue(audit.compare_documents(r1["document"], BASELINE_A, r1["unresolved"]))

        src2 = BASE_SRC.replace("if request.get(\"embed_source\"):", "if operation == flag_name:")
        r2 = audit.analyze(src2)
        inner = [u for u in r2["unresolved"] if u["kind"] == "group_branch"]
        self.assertEqual(len(inner), 1)
        expected_line = src2[:src2.index("if operation == flag_name:")].count("\n") + 1
        self.assertEqual(inner[0]["line"], expected_line)
        self.assertEqual(inner[0]["path"], WORKER_PATH)
        self.assertTrue(audit.compare_documents(r2["document"], BASELINE_A, r2["unresolved"]))

    def test_default_branch_rejection_and_removal_changes_detected(self):
        src_add_raise = BASE_SRC.replace(
            '    send("result", filename=default_download(request))\n',
            '    send("result", filename=default_download(request))\n    raise ValueError("unknown operation")\n',
        )
        r = audit.analyze(src_add_raise)
        self.assertIs(r["document"]["default"]["rejects_unknown"], True)
        issues = audit.compare_documents(r["document"], BASELINE_A)
        self.assertTrue(any("默认分支差异" in i for i in issues), issues)

        src_drop_tail = BASE_SRC.replace('    send("result", filename=default_download(request))\n', "")
        r2 = audit.analyze(src_drop_tail)
        self.assertEqual(r2["document"]["default"]["mode"], "none")
        self.assertTrue(any("默认分支差异" in i for i in audit.compare_documents(r2["document"], BASELINE_A)))

    def test_if_elif_chain_and_explicit_else_in_source_order(self):
        src = '''def _run(request):
    operation = request["operation"]
    if operation == "b":
        b_handler()
    elif operation in {"c", "a"}:
        ca_handler()
    else:
        raise ValueError("unknown operation")
'''
        r = audit.analyze(src)
        self.assertEqual(r["document"]["entries"], [
            expected_entry(["b"], calls=["b_handler"]),
            expected_entry(["a", "c"], calls=["ca_handler"]),
        ])
        default = r["document"]["default"]
        self.assertEqual(default["mode"], "explicit_else")
        self.assertIs(default["rejects_unknown"], True)
        self.assertIn("ValueError", default["calls"])
        self.assertEqual(r["document"]["prelude_calls"], [])

    def test_line_number_and_blank_comment_changes_do_not_drift(self):
        base = audit.analyze(BASE_SRC)
        shifted_src = (
            "\n\n# leading shift\n\n"
            + BASE_SRC.replace("\n    if operation", "\n\n\n    # spacer comment\n    if operation")
        )
        shifted = audit.analyze(shifted_src)
        self.assertGreater(shifted["locations"]["function"][0], base["locations"]["function"][0])
        self.assertNotEqual(shifted["locations"]["entry_lines"], base["locations"]["entry_lines"])
        self.assertEqual(shifted["document"], base["document"])
        self.assertEqual(audit.compare_documents(shifted["document"], BASELINE_A), [])

    def test_pure_group_order_change_reported_as_order_only(self):
        g1 = '    if operation == "inspect":\n        info = engine.extract_info(request["url"])\n        send("result", title=info.get("title"))\n        return\n'
        g2 = '    if operation in {"download", "download_audio"}:\n        filename = engine.download(request["url"], request.get("stage"))\n        if request.get("embed_source"):\n            mux(filename)\n        send("result", filename=filename)\n        return\n'
        mid = "    check_url(request[\"url\"])\n"
        self.assertIn(g1 + mid + g2, BASE_SRC)
        src = BASE_SRC.replace(g1 + mid + g2, g2 + mid + g1)
        r = audit.analyze(src)
        issues = audit.compare_documents(r["document"], BASELINE_A)
        self.assertTrue(any("顺序" in i and "entry order changed" in i for i in issues), issues)
        self.assertFalse(any("缺失" in i or "多余" in i for i in issues), issues)

    def test_group_call_and_subbranch_changes_reported_as_branch_drift(self):
        src_calls = BASE_SRC.replace("        send(\"result\", title=info.get(\"title\"))\n", "        extra_helper()\n        send(\"result\", title=info.get(\"title\"))\n")
        issues = audit.compare_documents(audit.analyze(src_calls)["document"], BASELINE_A)
        self.assertTrue(any("分支差异" in i and "calls" in i and "extra_helper" in i for i in issues), issues)

        src_sub = '''def _run(request):
    operation = request["operation"]
    if operation in {"a", "b"}:
        if operation == "a":
            do_a()
        else:
            do_b()
        return
'''
        base_sub = audit.analyze(src_sub)["document"]
        src_sub_changed = src_sub.replace('if operation == "a":', 'if operation == "b":')
        r = audit.analyze(src_sub_changed)
        self.assertEqual(r["duplicates"], [])
        issues = audit.compare_documents(r["document"], base_sub)
        self.assertTrue(any("sub_branches" in i and "分支差异" in i for i in issues), issues)


class CliBehaviorTests(unittest.TestCase):
    def run_cli(self, *args):
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        proc = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *args],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        return proc

    def test_real_cli_default_and_check_are_readonly_and_exit_zero(self):
        before_hash = sha256_file(FIXTURE)
        before_mtime = FIXTURE.stat().st_mtime_ns
        for args in ((), ("--check",)):
            proc = self.run_cli(*args)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("RESULT: OK", proc.stdout)
            self.assertIn("groups=27", proc.stdout)
            self.assertIn("unique_operations=35", proc.stdout)
        self.assertEqual(sha256_file(FIXTURE), before_hash)
        self.assertEqual(FIXTURE.stat().st_mtime_ns, before_mtime)

    def test_argument_errors_exit_two_in_process_and_subprocess(self):
        for bad in (["--write"], ["--bogus-flag"]):
            with self.assertRaises(SystemExit) as cm:
                audit.main(bad)
            self.assertEqual(cm.exception.code, 2)
            proc = self.run_cli(*bad)
            self.assertEqual(proc.returncode, 2)

    def test_subprocess_exit_one_for_drift_syntax_missing_baseline_and_dynamic(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bad_doc = copy.deepcopy(json.loads(FIXTURE.read_text(encoding="utf-8-sig")))
            removed_entry = copy.deepcopy(bad_doc["entries"][0])
            bad_doc["entries"] = bad_doc["entries"][1:]
            drift_json = tmp_path / "drift.json"
            drift_json.write_text(json.dumps(bad_doc, ensure_ascii=False), encoding="utf-8")
            proc = self.run_cli("--check", "--baseline", str(drift_json))
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("多余", proc.stdout)
            self.assertIn(removed_entry["operations"][0], proc.stdout)

            extra_doc = json.loads(FIXTURE.read_text(encoding="utf-8-sig"))
            extra_doc["entries"].append(expected_entry(["phantom_op"], calls=["phantom"]))
            extra_json = tmp_path / "extra_baseline.json"
            extra_json.write_text(json.dumps(extra_doc, ensure_ascii=False), encoding="utf-8")
            proc_extra = self.run_cli("--check", "--baseline", str(extra_json))
            self.assertEqual(proc_extra.returncode, 1)
            self.assertIn("缺失", proc_extra.stdout)
            self.assertIn("phantom_op", proc_extra.stdout)

            proc_missing = self.run_cli("--check", "--baseline", str(tmp_path / "does-not-exist.json"))
            self.assertEqual(proc_missing.returncode, 1)

            bad_syntax = tmp_path / "bad_syntax.py"
            bad_syntax.write_text("def _run(:\n    pass\n", encoding="utf-8")
            proc_syn = self.run_cli("--check", "--source", str(bad_syntax))
            self.assertEqual(proc_syn.returncode, 1)
            self.assertIn("error", (proc_syn.stdout + proc_syn.stderr).lower())

            dyn_src = tmp_path / "dynamic.py"
            dyn_src.write_text(
                'def _run(request):\n    operation = request["operation"]\n    if operation in OPS:\n        send("result")\n',
                encoding="utf-8",
            )
            proc_dyn = self.run_cli("--check", "--source", str(dyn_src), "--baseline", str(drift_json))
            self.assertEqual(proc_dyn.returncode, 1)

    def test_cli_utf8_sig_source_with_bom_matches_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            bom_src = Path(tmp) / "worker_bom.py"
            raw = (ROOT / WORKER_PATH).read_text(encoding="utf-8-sig")
            bom_src.write_bytes(b"\xef\xbb\xbf" + (raw + "\n# 中文注释测试\n").encode("utf-8"))
            proc = self.run_cli("--check", "--source", str(bom_src))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
