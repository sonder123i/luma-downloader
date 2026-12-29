"""Offline tests for scripts/gate.py and its mapping to real workflows."""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
GATE_PATH = ROOT / "scripts" / "gate.py"
WORKFLOW_CI = ROOT / ".github" / "workflows" / "ci.yml"
WORKFLOW_RELEASE = ROOT / ".github" / "workflows" / "release.yml"
TMP_BASE = ROOT / ".tmp" / "batch-2" / "R005"

_spec = importlib.util.spec_from_file_location("luma_gate_for_tests", GATE_PATH)
gate = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = gate
_spec.loader.exec_module(gate)

_MODULE_TOKEN = re.compile(r"^tests\.[a-z0-9_]+$")
_WORKFLOW_GROUP_NAMES = ("installer", "core-ui", "tray", "parity")
# Independent workflow baseline read from the real YAML files, not derived
# from gate.GROUP_SPECS or gate.build_plan().
_WORKFLOW_CI_GROUPS: tuple[tuple[str, ...], ...] = (
    (
        "tests.test_setup_uninstall",
        "tests.test_inno_setup",
        "tests.test_update_manifest",
        "tests.test_updater_bridge",
    ),
    (
        "tests.test_next_ui_contracts",
        "tests.test_next_ui_motion",
        "tests.test_next_ui_integration",
    ),
    ("tests.test_tray_coalesce",),
    (
        "tests.test_upstream_parity_abc",
        "tests.test_upstream_parity_d",
        "tests.test_upstream_parity_e",
        "tests.test_upstream_parity_f",
        "tests.test_upstream_parity_g",
        "tests.test_upstream_parity_h",
        "tests.test_upstream_parity_i",
    ),
)
_WORKFLOW_RELEASE_GROUPS: tuple[tuple[str, ...], ...] = (
    (
        "tests.test_setup_uninstall",
        "tests.test_inno_setup",
        "tests.test_installer_ui",
        "tests.test_update_manifest",
        "tests.test_updater_bridge",
    ),
    (
        "tests.test_next_ui_contracts",
        "tests.test_next_ui_motion",
        "tests.test_next_ui_integration",
    ),
    ("tests.test_tray_coalesce",),
    (
        "tests.test_upstream_parity_abc",
        "tests.test_upstream_parity_d",
        "tests.test_upstream_parity_e",
        "tests.test_upstream_parity_f",
        "tests.test_upstream_parity_g",
        "tests.test_upstream_parity_h",
        "tests.test_upstream_parity_i",
    ),
)
_YAML_KEY_LINE = re.compile(
    r"^(?P<indent> *)(?P<key>[A-Za-z_][A-Za-z0-9_-]*):(?P<rest>(?:\s.*)?)$"
)
_BLOCK_HEADER_ANY = re.compile(r"^[|>][0-9+-]*(?:\s+#.*)?\s*$")
_RUN_BLOCK_HEADER = re.compile(r"^\|(?:\s+#.*)?\s*$")
_UNITTEST_MARKER = re.compile(r"(?:^|\s)-m\s*unittest(?=\s|$)")
_UNITTEST_COMMAND = re.compile(
    r"^(?:(?:&\s+)?python(?:\.exe)?(?:\s+-B)?|&\s+\$py(?:\s+-B)?)"
    r"\s+-m\s+unittest(?=\s|$)(?P<modules>.*)$"
)


def _parse_failure(lineno: int, reason: str) -> AssertionError:
    return AssertionError(f"line {lineno}: {reason}")


def _indent_width(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _strip_shell_comment(text: str) -> str:
    for index, char in enumerate(text):
        if char == "#" and (index == 0 or text[index - 1].isspace()):
            return text[:index].rstrip()
    return text.rstrip()


def _parse_unittest_command(raw: str, lineno: int) -> list[str] | None:
    command = _strip_shell_comment(raw.strip())
    if not command or not _UNITTEST_MARKER.search(command):
        return None
    if command.endswith(("\\", "`")):
        raise _parse_failure(
            lineno, "unsupported line continuation in unittest command"
        )
    match = _UNITTEST_COMMAND.match(command)
    if not match:
        raise _parse_failure(
            lineno,
            "unrecognized unittest command start; expected a direct "
            "'python -m unittest ...' or '& $py -m unittest ...' command",
        )
    modules = (match.group("modules") or "").split()
    if not modules:
        raise _parse_failure(lineno, "empty unittest module list")
    bad = [token for token in modules if not _MODULE_TOKEN.fullmatch(token)]
    if bad:
        raise _parse_failure(
            lineno, f"invalid unittest module token(s): {bad!r}"
        )
    return modules


def _skip_indented_block(
    lines: list[str], key_index: int, key_indent: int
) -> int:
    index = key_index + 1
    while index < len(lines):
        line = lines[index]
        if not line.strip() or line.lstrip().startswith("#"):
            index += 1
            continue
        if _indent_width(line) <= key_indent:
            break
        index += 1
    return index


def _scan_powershell_line(
    text: str, in_block_comment: bool
) -> tuple[str, bool, str | None]:
    """Strip comments and detect here-string openers outside quoted text."""
    visible: list[str] = []
    index = 0
    length = len(text)
    in_single = False
    in_double = False
    here_closer: str | None = None
    while index < length:
        if in_block_comment:
            if text.startswith("#>", index):
                in_block_comment = False
                visible.append(" ")
                index += 2
            else:
                index += 1
            continue
        char = text[index]
        if in_single:
            visible.append(char)
            if char == "'":
                if index + 1 < length and text[index + 1] == "'":
                    visible.append("'")
                    index += 2
                    continue
                in_single = False
            index += 1
            continue
        if in_double:
            visible.append(char)
            if char == "`" and index + 1 < length:
                visible.append(text[index + 1])
                index += 2
                continue
            if char == '"':
                if index + 1 < length and text[index + 1] == '"':
                    visible.append('"')
                    index += 2
                    continue
                in_double = False
            index += 1
            continue
        if char == "'":
            in_single = True
            visible.append(char)
            index += 1
            continue
        if char == '"':
            in_double = True
            visible.append(char)
            index += 1
            continue
        if text.startswith("<#", index):
            in_block_comment = True
            index += 2
            continue
        if char == "#" and (index == 0 or text[index - 1].isspace()):
            break
        if (
            char == "@"
            and index + 1 < length
            and text[index + 1] in ("'", '"')
            and not text[index + 2 :].strip()
        ):
            here_closer = text[index + 1] + "@"
            break
        visible.append(char)
        index += 1
    return "".join(visible).rstrip(), in_block_comment, here_closer


def _parse_run_block(
    lines: list[str],
    key_index: int,
    key_indent: int,
    commands: list[list[str]],
) -> int:
    index = key_index + 1
    block_indent: int | None = None
    block_comment = False
    block_comment_line: int | None = None
    here_closer: str | None = None
    here_open_line: int | None = None
    while index < len(lines):
        line = lines[index]
        lineno = index + 1
        stripped = line.strip()
        if not stripped:
            index += 1
            continue
        indent = _indent_width(line)
        if indent <= key_indent:
            if here_closer is not None and here_open_line is not None:
                raise _parse_failure(
                    here_open_line,
                    "unterminated PowerShell here-string in run block",
                )
            if block_comment and block_comment_line is not None:
                raise _parse_failure(
                    block_comment_line,
                    "unterminated PowerShell block comment in run block",
                )
            break
        if here_closer is not None:
            if stripped == here_closer:
                here_closer = None
                here_open_line = None
            index += 1
            continue
        was_in_comment = block_comment
        visible, block_comment, opener = _scan_powershell_line(
            stripped, block_comment
        )
        if block_comment and not was_in_comment:
            block_comment_line = lineno
        elif not block_comment:
            block_comment_line = None
        if opener is not None:
            here_closer = opener
            here_open_line = lineno
            if block_indent is None:
                block_indent = indent
            index += 1
            continue
        if not visible:
            index += 1
            continue
        if block_indent is None:
            block_indent = indent
        elif indent < block_indent:
            break
        parsed = _parse_unittest_command(visible, lineno)
        if parsed is not None:
            commands.append(parsed)
        index += 1
    if here_closer is not None and here_open_line is not None:
        raise _parse_failure(
            here_open_line, "unterminated PowerShell here-string in run block"
        )
    if block_comment and block_comment_line is not None:
        raise _parse_failure(
            block_comment_line, "unterminated PowerShell block comment in run block"
        )
    return index


def _handle_step_property(
    lines: list[str],
    index: int,
    prop_indent: int,
    key: str,
    value: str,
    commands: list[list[str]],
) -> int:
    lineno = index + 1
    if key != "run":
        if not value or _BLOCK_HEADER_ANY.match(value):
            return _skip_indented_block(lines, index, prop_indent)
        return index + 1
    if value.startswith(("'", '"')):
        raise _parse_failure(
            lineno,
            "unsupported quoted run value; only plain commands and "
            "'run: |' blocks are accepted",
        )
    if value.startswith(("|", ">")):
        if not _RUN_BLOCK_HEADER.match(value):
            raise _parse_failure(
                lineno,
                f"unsupported run block scalar style: {value!r}; "
                "only exact 'run: |' is accepted",
            )
        return _parse_run_block(lines, index, prop_indent, commands)
    parsed = _parse_unittest_command(value, lineno)
    if parsed is not None:
        commands.append(parsed)
    return index + 1


def _parse_step_block(
    lines: list[str],
    item_index: int,
    item_indent: int,
    commands: list[list[str]],
) -> int:
    stripped = lines[item_index].strip()
    after_dash = stripped[1:]
    content = after_dash.lstrip(" ")
    leading_spaces = len(after_dash) - len(content)
    prop_indent = (
        item_indent + 1 + leading_spaces if content else item_indent + 2
    )
    index = item_index + 1
    if content and not content.startswith("#"):
        key_match = _YAML_KEY_LINE.match(content)
        if key_match:
            index = _handle_step_property(
                lines,
                item_index,
                prop_indent,
                key_match.group("key"),
                key_match.group("rest").strip(),
                commands,
            )
    while index < len(lines):
        line = lines[index]
        stripped_line = line.strip()
        if not stripped_line or stripped_line.startswith("#"):
            index += 1
            continue
        indent = _indent_width(line)
        if indent <= item_indent:
            break
        if indent != prop_indent:
            if indent < prop_indent:
                break
            index += 1
            continue
        key_match = _YAML_KEY_LINE.match(line)
        if not key_match:
            index += 1
            continue
        index = _handle_step_property(
            lines,
            index,
            prop_indent,
            key_match.group("key"),
            key_match.group("rest").strip(),
            commands,
        )
    return index


def _parse_steps_block(
    lines: list[str],
    steps_index: int,
    steps_indent: int,
    commands: list[list[str]],
) -> int:
    index = steps_index + 1
    item_indent: int | None = None
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            index += 1
            continue
        indent = _indent_width(line)
        if indent <= steps_indent:
            break
        if item_indent is None:
            if not (stripped == "-" or stripped.startswith("- ")):
                index += 1
                continue
            item_indent = indent
        if indent < item_indent:
            break
        if indent > item_indent:
            index += 1
            continue
        if not (stripped == "-" or stripped.startswith("- ")):
            index += 1
            continue
        index = _parse_step_block(lines, index, item_indent, commands)
    return index


def _parse_job_block(
    lines: list[str],
    job_index: int,
    job_indent: int,
    commands: list[list[str]],
) -> int:
    index = job_index + 1
    prop_indent: int | None = None
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            index += 1
            continue
        indent = _indent_width(line)
        if indent <= job_indent:
            break
        if prop_indent is None:
            prop_indent = indent
        if indent < prop_indent:
            break
        if indent > prop_indent:
            index += 1
            continue
        key_match = _YAML_KEY_LINE.match(line)
        if not key_match:
            index += 1
            continue
        key = key_match.group("key")
        value = key_match.group("rest").strip()
        if key == "steps" and not value:
            index = _parse_steps_block(lines, index, prop_indent, commands)
            continue
        if not value or _BLOCK_HEADER_ANY.match(value):
            index = _skip_indented_block(lines, index, prop_indent)
            continue
        index += 1
    return index


def _parse_jobs_block(
    lines: list[str],
    jobs_index: int,
    jobs_indent: int,
    commands: list[list[str]],
) -> int:
    index = jobs_index + 1
    job_indent: int | None = None
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            index += 1
            continue
        indent = _indent_width(line)
        if indent <= jobs_indent:
            break
        if job_indent is None:
            job_indent = indent
        if indent < job_indent:
            break
        if indent > job_indent:
            index += 1
            continue
        key_match = _YAML_KEY_LINE.match(line)
        if key_match and not key_match.group("rest").strip():
            index = _parse_job_block(lines, index, job_indent, commands)
            continue
        index += 1
    return index


def parse_workflow_unittest_commands(text: str) -> list[list[str]]:
    """Conservatively extract only explicit, current-form run commands.

    Accepts single-line plain `run:` scalars and exact `run: |` blocks that
    are direct properties of step items under `jobs.<job>.steps`. Comments,
    names, quoted values, other fields, nested blocks and other block
    scalars are not evaluated as commands. Inside `run: |` blocks,
    PowerShell here-strings and block comments are skipped; unterminated
    ones are rejected with their opening line number. No YAML is executed
    or evaluated.
    """
    lines = text.splitlines()
    commands: list[list[str]] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            index += 1
            continue
        key_match = _YAML_KEY_LINE.match(line)
        if not key_match:
            index += 1
            continue
        indent = len(key_match.group("indent"))
        key = key_match.group("key")
        value = key_match.group("rest").strip()
        if key == "jobs" and indent == 0 and not value:
            index = _parse_jobs_block(lines, index, indent, commands)
            continue
        if _BLOCK_HEADER_ANY.match(value):
            index = _skip_indented_block(lines, index, indent)
        else:
            index += 1
    return commands


def compare_workflow_groups(
    actual_groups: list[list[str]],
    plan: tuple[gate.GroupPlan, ...],
) -> None:
    expected = [list(group.modules) for group in plan]
    names = [group.name for group in plan]
    if len(actual_groups) != len(expected):
        raise AssertionError(
            f"workflow unittest group count changed: expected {len(expected)} "
            f"groups {names}, found {len(actual_groups)} commands"
        )
    problems: list[str] = []
    for index, (actual, want, name) in enumerate(
        zip(actual_groups, expected, names), 1
    ):
        if actual == want:
            continue
        missing = [module for module in want if module not in actual]
        unexpected = [module for module in actual if module not in want]
        first_diff = next(
            (
                pos
                for pos, (left, right) in enumerate(zip(actual, want))
                if left != right
            ),
            min(len(actual), len(want)),
        )
        problems.append(
            f"group {index} '{name}' changed at position {first_diff + 1}: "
            f"missing={missing}, unexpected={unexpected}, "
            f"actual={actual}, expected={want}"
        )
    if problems:
        raise AssertionError("; ".join(problems))


def invoke_main(args: list[str]) -> tuple[int, str, str]:
    stdout = StringIO()
    stderr = StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        code = gate.main(args)
    return code, stdout.getvalue(), stderr.getvalue()


class WindowsFastTests(unittest.TestCase):
    def test_fast_step_and_preview(self):
        workflow = WORKFLOW_CI.read_text(encoding="utf8")
        command = "        run: python -B scripts/gate.py --suite fast"
        self.assertEqual(workflow.splitlines().count(command), 1)
        self.assertLess(workflow.index("uv sync --locked"), workflow.index(command))
        with mock.patch.object(subprocess, "run", side_effect=AssertionError):
            code, out, _ = invoke_main(["--suite", "fast", "--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("0 subprocesses", out)
        modules = {line.split()[0] for line in out.splitlines()[1:]}
        expected = ("queue_regression queue_engine_boundary business_audit_regressions "
                    "public_network core_update_prefs desktop_harness_isolation "
                    "output_pipeline_isolation r2_mirror worker_dispatch_behavior "
                    "worker_dispatch_baseline probe_core_suites gate worker_gallery_dispatch windows_gates "
                    "download_checkpoint_quality download_dispatch_quality download_file_safety "
                    "general_download_bridge")
        self.assertEqual(modules, {"tests.test_" + key for key in expected.split()})

    def test_fast_does_not_accept_incomplete_or_failed_results(self):
        from scripts import probe_core_suites as probe
        for status, size, exit_class, expected in [
            ("PASS", 19, 0, 0), ("PASS", 18, 0, 3),
            ("PARTIAL_SKIP", 19, 3, 3), ("FAIL", 19, 1, 1),
        ]:
            row = dict(module="tests.test_queue_regression", status=status,
                       tests_run=size, exit_class=exit_class)
            with self.subTest(status=status, size=size), \
                    mock.patch.object(gate, "FAST_MINIMUM", {"queue_regression": 19}), \
                    mock.patch.object(probe, "execute_plan", return_value=[row]), \
                    mock.patch.object(probe, "format_results", return_value="synthetic"):
                self.assertEqual(invoke_main(["--suite", "fast"])[0], expected)
        with mock.patch.object(probe, "execute_plan", return_value=[]):
            self.assertNotEqual(invoke_main(["--suite", "fast"])[0], 0)


class GateTestBase(unittest.TestCase):
    def make_temp_dir(self) -> Path:
        TMP_BASE.mkdir(parents=True, exist_ok=True)
        path = Path(tempfile.mkdtemp(prefix="t-", dir=str(TMP_BASE)))
        self.addCleanup(shutil.rmtree, path, ignore_errors=True)
        return path

    def run_gate_process(
        self,
        *args: str,
        cwd: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        temp = self.make_temp_dir()
        temp_child = temp / "tmp"
        temp_child.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env["TEMP"] = str(temp_child)
        env["TMP"] = str(temp_child)
        return subprocess.run(
            [sys.executable, "-B", str(GATE_PATH), *args],
            cwd=str(cwd if cwd is not None else ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            shell=False,
            check=False,
        )


class WorkflowMappingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.ci_text = WORKFLOW_CI.read_text(encoding="utf-8")
        cls.release_text = WORKFLOW_RELEASE.read_text(encoding="utf-8")
        cls.ci_groups = parse_workflow_unittest_commands(cls.ci_text)
        cls.release_groups = parse_workflow_unittest_commands(cls.release_text)

    def _replace_unique_tray_line(
        self,
        text: str,
        old_lf: str,
        new_lf: str,
        eol: str,
    ) -> tuple[str, int]:
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")
        variant = normalized.replace("\n", eol) if eol != "\n" else normalized
        old = old_lf.replace("\n", eol)
        new = new_lf.replace("\n", eol)
        count = variant.count(old)
        self.assertEqual(
            count,
            1,
            f"expected the unique tray line exactly once, found {count}",
        )
        mutated = variant.replace(old, new)
        self.assertNotEqual(mutated, variant)
        line_number = variant[: variant.index(old)].count(eol) + 1
        return mutated, line_number

    def _assert_missing_tray_group(
        self, suite: str, mutated: str
    ) -> None:
        groups = parse_workflow_unittest_commands(mutated)
        self.assertEqual(len(groups), 3)
        with self.assertRaises(AssertionError) as ctx:
            compare_workflow_groups(groups, gate.build_plan(suite))
        message = str(ctx.exception)
        self.assertIn("group count changed", message)
        self.assertIn("expected 4 groups", message)
        self.assertIn("found 3 commands", message)

    def test_ci_groups_match_gate_plan_in_order(self) -> None:
        plan = gate.build_plan("ci")
        compare_workflow_groups(self.ci_groups, plan)
        self.assertEqual([len(group) for group in self.ci_groups], [4, 3, 1, 7])
        self.assertEqual(sum(len(group) for group in self.ci_groups), 15)
        self.assertEqual([group.name for group in plan], list(_WORKFLOW_GROUP_NAMES))

    def test_release_groups_match_gate_plan_in_order(self) -> None:
        plan = gate.build_plan("release")
        compare_workflow_groups(self.release_groups, plan)
        self.assertEqual(
            [len(group) for group in self.release_groups], [5, 3, 1, 7]
        )
        self.assertEqual(sum(len(group) for group in self.release_groups), 16)
        self.assertEqual([group.name for group in plan], list(_WORKFLOW_GROUP_NAMES))

    def test_release_only_adds_installer_ui_in_installer_process(self) -> None:
        ci_plan = gate.build_plan("ci")
        release_plan = gate.build_plan("release")
        self.assertNotIn("tests.test_installer_ui", ci_plan[0].modules)
        self.assertEqual(
            list(release_plan[0].modules),
            [
                "tests.test_setup_uninstall",
                "tests.test_inno_setup",
                "tests.test_installer_ui",
                "tests.test_update_manifest",
                "tests.test_updater_bridge",
            ],
        )
        self.assertIn("tests.test_installer_ui", self.release_groups[0])
        self.assertNotIn(
            "tests.test_installer_ui",
            [module for group in self.ci_groups for module in group],
        )
        for index in (1, 2, 3):
            self.assertEqual(ci_plan[index].modules, release_plan[index].modules)

    def test_workflow_groups_match_independent_expected_baseline(self) -> None:
        ci_expected = [list(group) for group in _WORKFLOW_CI_GROUPS]
        release_expected = [list(group) for group in _WORKFLOW_RELEASE_GROUPS]
        self.assertEqual(self.ci_groups, ci_expected)
        self.assertEqual(self.release_groups, release_expected)
        self.assertEqual([len(group) for group in self.ci_groups], [4, 3, 1, 7])
        self.assertEqual(
            [len(group) for group in self.release_groups], [5, 3, 1, 7]
        )
        self.assertEqual(sum(map(len, self.ci_groups)), 15)
        self.assertEqual(sum(map(len, self.release_groups)), 16)
        ci_modules = {module for group in ci_expected for module in group}
        release_modules = {
            module for group in release_expected for module in group
        }
        self.assertEqual(
            release_modules - ci_modules, {"tests.test_installer_ui"}
        )
        self.assertEqual(ci_modules - release_modules, set())
        for suite, expected in (
            ("ci", _WORKFLOW_CI_GROUPS),
            ("release", _WORKFLOW_RELEASE_GROUPS),
        ):
            plan = gate.build_plan(suite)
            self.assertEqual([group.name for group in plan], list(
                _WORKFLOW_GROUP_NAMES
            ))
            self.assertEqual(
                [list(group.modules) for group in plan],
                [list(group) for group in expected],
            )

    def test_tray_is_its_own_workflow_process_and_gate_group(self) -> None:
        for groups, plan in (
            (self.ci_groups, gate.build_plan("ci")),
            (self.release_groups, gate.build_plan("release")),
        ):
            tray_groups = [
                group
                for group in groups
                if "tests.test_tray_coalesce" in group
            ]
            self.assertEqual(tray_groups, [["tests.test_tray_coalesce"]])
            self.assertEqual(len(groups), 4)
            tray_plan = [group for group in plan if group.name == "tray"]
            self.assertEqual(len(tray_plan), 1)
            self.assertEqual(
                tray_plan[0].modules, ("tests.test_tray_coalesce",)
            )
        tray_only = gate.build_plan("tray")
        self.assertEqual([group.name for group in tray_only], ["tray"])
        self.assertEqual(tray_only[0].modules, ("tests.test_tray_coalesce",))

    def test_workflow_declares_offscreen_and_font_environment(self) -> None:
        for name, text in (("ci", self.ci_text), ("release", self.release_text)):
            self.assertIn("QT_QPA_PLATFORM: offscreen", text, name)
            self.assertIn(r"QT_QPA_FONTDIR: C:\Windows\Fonts", text, name)

    def test_synthetic_missing_module_is_rejected_with_group_name(self) -> None:
        mutated = self.ci_text.replace(" tests.test_update_manifest", "", 1)
        self.assertNotEqual(mutated, self.ci_text)
        groups = parse_workflow_unittest_commands(mutated)
        with self.assertRaises(AssertionError) as ctx:
            compare_workflow_groups(groups, gate.build_plan("ci"))
        message = str(ctx.exception)
        self.assertIn("installer", message)
        self.assertIn("tests.test_update_manifest", message)

    def test_synthetic_wrong_group_is_rejected_with_group_name(self) -> None:
        mutated = self.ci_text.replace(
            " tests.test_update_manifest tests.test_updater_bridge",
            " tests.test_updater_bridge",
            1,
        ).replace(
            "tests.test_next_ui_integration",
            "tests.test_next_ui_integration tests.test_update_manifest",
            1,
        )
        self.assertNotEqual(mutated, self.ci_text)
        groups = parse_workflow_unittest_commands(mutated)
        with self.assertRaises(AssertionError) as ctx:
            compare_workflow_groups(groups, gate.build_plan("ci"))
        message = str(ctx.exception)
        self.assertIn("installer", message)
        self.assertIn("core-ui", message)

    def test_lf_and_crlf_parse_identically_for_both_workflows(self) -> None:
        for suite, text in (
            ("ci", self.ci_text),
            ("release", self.release_text),
        ):
            with self.subTest(suite=suite):
                lf = text.replace("\r\n", "\n").replace("\r", "\n")
                crlf = lf.replace("\n", "\r\n")
                lf_groups = parse_workflow_unittest_commands(lf)
                crlf_groups = parse_workflow_unittest_commands(crlf)
                self.assertEqual(lf_groups, crlf_groups)
                compare_workflow_groups(crlf_groups, gate.build_plan(suite))

    def test_comment_copies_and_blank_lines_do_not_change_groups(self) -> None:
        ci_tray = "        run: python -m unittest tests.test_tray_coalesce\n"
        ci_mutated = self.ci_text.replace(
            ci_tray,
            "        # old copy: python -m unittest tests.test_tray_coalesce\n"
            "\n"
            "        run: python -m unittest tests.test_tray_coalesce # keep\n",
            1,
        )
        self.assertNotEqual(ci_mutated, self.ci_text)
        ci_groups = parse_workflow_unittest_commands(ci_mutated)
        self.assertEqual(ci_groups, self.ci_groups)
        compare_workflow_groups(ci_groups, gate.build_plan("ci"))

        rel_tray = "          & $py -m unittest tests.test_tray_coalesce\n"
        rel_mutated = self.release_text.replace(
            rel_tray,
            "          # old copy: & $py -m unittest tests.test_tray_coalesce\n"
            "\n"
            "          & $py -m unittest tests.test_tray_coalesce # keep\n",
            1,
        )
        self.assertNotEqual(rel_mutated, self.release_text)
        rel_groups = parse_workflow_unittest_commands(rel_mutated)
        self.assertEqual(rel_groups, self.release_groups)
        compare_workflow_groups(rel_groups, gate.build_plan("release"))

    def test_missing_whole_group_fails_comparison(self) -> None:
        ci_mutated = self.ci_text.replace(
            "        run: python -m unittest tests.test_tray_coalesce\n",
            "",
            1,
        )
        rel_mutated = self.release_text.replace(
            "          & $py -m unittest tests.test_tray_coalesce\n",
            "",
            1,
        )
        for suite, mutated in (("ci", ci_mutated), ("release", rel_mutated)):
            with self.subTest(suite=suite):
                groups = parse_workflow_unittest_commands(mutated)
                self.assertEqual(len(groups), 3)
                with self.assertRaises(AssertionError) as ctx:
                    compare_workflow_groups(groups, gate.build_plan(suite))
                message = str(ctx.exception)
                self.assertIn("group count changed", message)
                self.assertIn("expected 4 groups", message)
                self.assertIn("found 3 commands", message)

    def test_commented_commands_do_not_count_as_groups(self) -> None:
        ci_tray = "        run: python -m unittest tests.test_tray_coalesce\n"
        rel_tray = "          & $py -m unittest tests.test_tray_coalesce\n"
        cases = (
            (
                "ci-line-comment",
                self.ci_text.replace(
                    ci_tray,
                    "#       run: python -m unittest tests.test_tray_coalesce\n",
                    1,
                ),
            ),
            (
                "ci-run-key-comment",
                self.ci_text.replace(
                    ci_tray,
                    "        run: # python -m unittest tests.test_tray_coalesce\n",
                    1,
                ),
            ),
            (
                "release-line-comment",
                self.release_text.replace(
                    rel_tray,
                    "          # & $py -m unittest tests.test_tray_coalesce\n",
                    1,
                ),
            ),
        )
        for label, mutated in cases:
            with self.subTest(label=label):
                self.assertNotEqual(mutated, self.ci_text)
                self.assertNotEqual(mutated, self.release_text)
                groups = parse_workflow_unittest_commands(mutated)
                self.assertEqual(len(groups), 3)
                suite = "ci" if label.startswith("ci") else "release"
                with self.assertRaises(AssertionError) as ctx:
                    compare_workflow_groups(groups, gate.build_plan(suite))
                message = str(ctx.exception)
                self.assertIn("group count changed", message)
                self.assertIn("found 3 commands", message)

    def test_command_moved_out_of_run_key_does_not_count(self) -> None:
        ci_tray = "        run: python -m unittest tests.test_tray_coalesce\n"
        ci_mutated = self.ci_text.replace(ci_tray, "", 1).replace(
            "      - name: Tray coalescing tests (isolated process)\n",
            "      - name: python -m unittest tests.test_tray_coalesce\n",
            1,
        )
        self.assertNotEqual(ci_mutated, self.ci_text)
        groups = parse_workflow_unittest_commands(ci_mutated)
        self.assertEqual(len(groups), 3)
        with self.assertRaises(AssertionError) as ctx:
            compare_workflow_groups(groups, gate.build_plan("ci"))
        self.assertIn("found 3 commands", str(ctx.exception))

        rel_tray = "          & $py -m unittest tests.test_tray_coalesce\n"
        rel_mutated = self.release_text.replace(rel_tray, "", 1).replace(
            "      - name: Run core offline unittest gates on the exact release commit\n",
            "      - name: Run core offline unittest gates on the exact release "
            "commit python -m unittest tests.test_tray_coalesce\n",
            1,
        )
        self.assertNotEqual(rel_mutated, self.release_text)
        groups = parse_workflow_unittest_commands(rel_mutated)
        self.assertEqual(len(groups), 3)
        with self.assertRaises(AssertionError) as ctx:
            compare_workflow_groups(groups, gate.build_plan("release"))
        self.assertIn("found 3 commands", str(ctx.exception))

        synthetic = (
            "jobs:\n"
            "  demo:\n"
            "    steps:\n"
            "      - name: python -m unittest tests.test_fake_name\n"
            "        env:\n"
            '          NOTE: "python -m unittest tests.test_fake_env"\n'
            "        description: |\n"
            "          run: python -m unittest tests.test_fake_block\n"
            "      - name: real\n"
            "        run: python -m unittest tests.test_real\n"
        )
        self.assertEqual(
            parse_workflow_unittest_commands(synthetic),
            [["tests.test_real"]],
        )

    def test_echo_and_write_output_replacements_are_rejected(self) -> None:
        ci_tray = "        run: python -m unittest tests.test_tray_coalesce\n"
        rel_tray = "          & $py -m unittest tests.test_tray_coalesce\n"
        cases = (
            (
                "ci-echo",
                self.ci_text.replace(
                    ci_tray,
                    "        run: echo python -m unittest "
                    "tests.test_tray_coalesce\n",
                    1,
                ),
            ),
            (
                "ci-write-output",
                self.ci_text.replace(
                    ci_tray,
                    "        run: Write-Output python -m unittest "
                    "tests.test_tray_coalesce\n",
                    1,
                ),
            ),
            (
                "release-echo",
                self.release_text.replace(
                    rel_tray,
                    "          echo $py -m unittest tests.test_tray_coalesce\n",
                    1,
                ),
            ),
            (
                "release-write-output",
                self.release_text.replace(
                    rel_tray,
                    "          Write-Output $py -m unittest "
                    "tests.test_tray_coalesce\n",
                    1,
                ),
            ),
        )
        for label, mutated in cases:
            with self.subTest(label=label):
                with self.assertRaises(AssertionError) as ctx:
                    parse_workflow_unittest_commands(mutated)
                message = str(ctx.exception)
                self.assertIn("line ", message)
                self.assertIn("unrecognized unittest command start", message)

    def test_appended_comment_or_pseudo_command_cannot_fill_missing_group(
        self,
    ) -> None:
        ci_tray = "        run: python -m unittest tests.test_tray_coalesce\n"
        release_tray = (
            "          & $py -m unittest tests.test_tray_coalesce\n"
        )
        ci_without_tray = self.ci_text.replace(ci_tray, "", 1)
        rel_without_tray = self.release_text.replace(release_tray, "", 1)
        comment_ci = ci_without_tray + (
            "\n        # python -m unittest tests.test_tray_coalesce\n"
        )
        groups = parse_workflow_unittest_commands(comment_ci)
        self.assertEqual(len(groups), 3)
        with self.assertRaises(AssertionError) as ctx:
            compare_workflow_groups(groups, gate.build_plan("ci"))
        self.assertIn("found 3 commands", str(ctx.exception))

        comment_release = rel_without_tray + (
            "\n          # & $py -m unittest tests.test_tray_coalesce\n"
        )
        groups = parse_workflow_unittest_commands(comment_release)
        self.assertEqual(len(groups), 3)
        with self.assertRaises(AssertionError) as ctx:
            compare_workflow_groups(groups, gate.build_plan("release"))
        self.assertIn("found 3 commands", str(ctx.exception))

        pseudo_cases = (
            (
                "ci-echo-step",
                ci_without_tray
                + "\n      - name: fake\n"
                "        run: echo python -m unittest "
                "tests.test_tray_coalesce\n",
            ),
            (
                "release-write-step",
                rel_without_tray
                + "\n      - name: fake\n"
                "        run: Write-Output $py -m unittest "
                "tests.test_tray_coalesce\n",
            ),
        )
        for label, mutated in pseudo_cases:
            with self.subTest(label=label):
                with self.assertRaises(AssertionError) as ctx:
                    parse_workflow_unittest_commands(mutated)
                self.assertIn(
                    "unrecognized unittest command start",
                    str(ctx.exception),
                )

    def test_extra_valid_group_fails_group_count_comparison(self) -> None:
        extra = self.ci_text + (
            "\n      - name: Extra synthetic group\n"
            "        run: python -m unittest tests.test_extra_synthetic\n"
        )
        groups = parse_workflow_unittest_commands(extra)
        self.assertEqual(len(groups), 5)
        self.assertEqual(groups[-1], ["tests.test_extra_synthetic"])
        with self.assertRaises(AssertionError) as ctx:
            compare_workflow_groups(groups, gate.build_plan("ci"))
        message = str(ctx.exception)
        self.assertIn("group count changed", message)
        self.assertIn("expected 4 groups", message)
        self.assertIn("found 5 commands", message)

    def test_unknown_line_continuations_are_rejected_with_reason(self) -> None:
        ci_cont = self.ci_text.replace(
            "        run: python -m unittest tests.test_tray_coalesce\n",
            "        run: python -m unittest tests.test_tray_coalesce \\\n"
            "          tests.test_tray_extra\n",
            1,
        )
        rel_cont = self.release_text.replace(
            "          & $py -m unittest tests.test_tray_coalesce\n",
            "          & $py -m unittest tests.test_tray_coalesce `\n"
            "            tests.test_tray_extra\n",
            1,
        )
        for label, mutated in (
            ("ci-backslash", ci_cont),
            ("release-backtick", rel_cont),
        ):
            with self.subTest(label=label):
                with self.assertRaises(AssertionError) as ctx:
                    parse_workflow_unittest_commands(mutated)
                message = str(ctx.exception)
                self.assertIn("line ", message)
                self.assertIn("unsupported line continuation", message)

    def test_empty_list_and_invalid_modules_are_rejected_with_reason(
        self,
    ) -> None:
        ci_tray = "        run: python -m unittest tests.test_tray_coalesce\n"
        rel_tray = "          & $py -m unittest tests.test_tray_coalesce\n"
        empty_cases = (
            (
                "ci-empty",
                self.ci_text.replace(
                    ci_tray, "        run: python -m unittest\n", 1
                ),
            ),
            (
                "release-empty",
                self.release_text.replace(
                    rel_tray, "          & $py -m unittest\n", 1
                ),
            ),
        )
        for label, mutated in empty_cases:
            with self.subTest(label=label):
                with self.assertRaises(AssertionError) as ctx:
                    parse_workflow_unittest_commands(mutated)
                self.assertIn(
                    "empty unittest module list", str(ctx.exception)
                )

        bad_module_cases = (
            (
                "ci-uppercase",
                self.ci_text.replace(
                    "tests.test_tray_coalesce",
                    "tests.test_Tray_Coalesce",
                    1,
                ),
            ),
            (
                "ci-path",
                self.ci_text.replace(
                    "tests.test_tray_coalesce", "tests/tray.py", 1
                ),
            ),
            (
                "release-semicolon",
                self.release_text.replace(
                    "tests.test_tray_coalesce",
                    "tests.test_tray_coalesce;",
                    1,
                ),
            ),
        )
        for label, mutated in bad_module_cases:
            with self.subTest(label=label):
                with self.assertRaises(AssertionError) as ctx:
                    parse_workflow_unittest_commands(mutated)
                message = str(ctx.exception)
                self.assertIn("line ", message)
                self.assertIn("invalid unittest module token(s)", message)

    def test_mixed_shell_operations_and_new_run_forms_are_rejected(self) -> None:
        ci_tray = "        run: python -m unittest tests.test_tray_coalesce\n"
        rel_tray = "          & $py -m unittest tests.test_tray_coalesce\n"
        cases = (
            (
                "ci-suffix-and",
                self.ci_text.replace(
                    ci_tray,
                    "        run: python -m unittest tests.test_tray_coalesce "
                    "&& echo ok\n",
                    1,
                ),
                "invalid unittest module token(s)",
            ),
            (
                "release-suffix-semicolon",
                self.release_text.replace(
                    rel_tray,
                    "          & $py -m unittest tests.test_tray_coalesce "
                    "; Write-Output ok\n",
                    1,
                ),
                "invalid unittest module token(s)",
            ),
            (
                "ci-prefix-other-command",
                self.ci_text.replace(
                    ci_tray,
                    "        run: Set-Location . && python -m unittest "
                    "tests.test_tray_coalesce\n",
                    1,
                ),
                "unrecognized unittest command start",
            ),
            (
                "ci-uv-wrapper",
                self.ci_text.replace(
                    ci_tray,
                    "        run: uv run python -m unittest "
                    "tests.test_tray_coalesce\n",
                    1,
                ),
                "unrecognized unittest command start",
            ),
            (
                "ci-quoted",
                self.ci_text.replace(
                    ci_tray,
                    '        run: "python -m unittest '
                    'tests.test_tray_coalesce"\n',
                    1,
                ),
                "unsupported quoted run value",
            ),
            (
                "ci-folded",
                self.ci_text.replace(
                    ci_tray,
                    "        run: >\n"
                    "          python -m unittest tests.test_tray_coalesce\n",
                    1,
                ),
                "unsupported run block scalar style",
            ),
            (
                "ci-literal-strip",
                self.ci_text.replace(
                    ci_tray,
                    "        run: |-\n"
                    "          python -m unittest tests.test_tray_coalesce\n",
                    1,
                ),
                "unsupported run block scalar style",
            ),
        )
        for label, mutated, reason in cases:
            with self.subTest(label=label):
                with self.assertRaises(AssertionError) as ctx:
                    parse_workflow_unittest_commands(mutated)
                message = str(ctx.exception)
                self.assertIn("line ", message)
                self.assertIn(reason, message)

    def test_ci_env_run_variable_is_not_a_command(self) -> None:
        ci_tray = "        run: python -m unittest tests.test_tray_coalesce\n"
        negative = (
            "        run: echo noop\n"
            "        env:\n"
            "          run: python -m unittest tests.test_tray_coalesce\n"
        )
        positive = (
            "        run: python -m unittest tests.test_tray_coalesce\n"
            "        env:\n"
            "          run: python -m unittest tests.test_tray_coalesce\n"
        )
        for eol in ("\n", "\r\n"):
            with self.subTest(eol=repr(eol), case="env-run-only"):
                mutated, _ = self._replace_unique_tray_line(
                    self.ci_text, ci_tray, negative, eol
                )
                self._assert_missing_tray_group("ci", mutated)
            with self.subTest(eol=repr(eol), case="real-run-plus-env"):
                mutated, _ = self._replace_unique_tray_line(
                    self.ci_text, ci_tray, positive, eol
                )
                groups = parse_workflow_unittest_commands(mutated)
                self.assertEqual(len(groups), 4)
                self.assertEqual(
                    groups,
                    [list(group) for group in _WORKFLOW_CI_GROUPS],
                )
                self.assertEqual(groups[2], ["tests.test_tray_coalesce"])
                compare_workflow_groups(groups, gate.build_plan("ci"))

    def test_release_strings_and_comments_hide_tray_command(self) -> None:
        rel_tray = "          & $py -m unittest tests.test_tray_coalesce\n"
        cases = (
            (
                "single-here-string",
                "          $ignored = @'\n"
                "          & $py -m unittest tests.test_tray_coalesce\n"
                "          '@\n",
            ),
            (
                "double-here-string",
                '          $ignored = @"\n'
                "          & $py -m unittest tests.test_tray_coalesce\n"
                '          "@\n',
            ),
            (
                "block-comment",
                "          <#\n"
                "          & $py -m unittest tests.test_tray_coalesce\n"
                "          #>\n",
            ),
        )
        for label, replacement in cases:
            for eol in ("\n", "\r\n"):
                with self.subTest(label=label, eol=repr(eol)):
                    mutated, _ = self._replace_unique_tray_line(
                        self.release_text, rel_tray, replacement, eol
                    )
                    self._assert_missing_tray_group("release", mutated)

    def test_release_unterminated_text_is_rejected_with_line(self) -> None:
        rel_tray = "          & $py -m unittest tests.test_tray_coalesce\n"
        cases = (
            (
                "unclosed-single-here-string",
                "          $ignored = @'\n"
                "          & $py -m unittest tests.test_tray_coalesce\n",
                "unterminated PowerShell here-string",
            ),
            (
                "unclosed-double-here-string",
                '          $ignored = @"\n'
                "          & $py -m unittest tests.test_tray_coalesce\n",
                "unterminated PowerShell here-string",
            ),
            (
                "unclosed-block-comment",
                "          <#\n"
                "          & $py -m unittest tests.test_tray_coalesce\n",
                "unterminated PowerShell block comment",
            ),
        )
        for label, replacement, reason in cases:
            for eol in ("\n", "\r\n"):
                with self.subTest(label=label, eol=repr(eol)):
                    mutated, line_number = self._replace_unique_tray_line(
                        self.release_text, rel_tray, replacement, eol
                    )
                    with self.assertRaises(AssertionError) as ctx:
                        parse_workflow_unittest_commands(mutated)
                    message = str(ctx.exception)
                    self.assertIn(f"line {line_number}", message)
                    self.assertIn(reason, message)

    def test_release_bare_variable_command_is_rejected(self) -> None:
        rel_tray = "          & $py -m unittest tests.test_tray_coalesce\n"
        replacement = "          $py -m unittest tests.test_tray_coalesce\n"
        for eol in ("\n", "\r\n"):
            with self.subTest(eol=repr(eol)):
                mutated, line_number = self._replace_unique_tray_line(
                    self.release_text, rel_tray, replacement, eol
                )
                with self.assertRaises(AssertionError) as ctx:
                    parse_workflow_unittest_commands(mutated)
                message = str(ctx.exception)
                self.assertIn(f"line {line_number}", message)
                self.assertIn("unrecognized unittest command start", message)


class PlanAndCliTests(GateTestBase):
    def test_plan_shapes_and_real_test_files(self) -> None:
        ci_plan = gate.build_plan("ci")
        release_plan = gate.build_plan("release")
        tray_plan = gate.build_plan("tray")
        self.assertEqual([len(group.modules) for group in ci_plan], [4, 3, 1, 7])
        self.assertEqual(
            [len(group.modules) for group in release_plan], [5, 3, 1, 7]
        )
        self.assertEqual(len(tray_plan), 1)
        self.assertEqual(tray_plan[0].name, "tray")
        self.assertEqual(tray_plan[0].modules, ("tests.test_tray_coalesce",))
        for plan in (ci_plan, release_plan, tray_plan):
            for group in plan:
                for module in group.modules:
                    rel_path = Path(*module.split(".")).with_suffix(".py")
                    self.assertTrue((ROOT / rel_path).is_file(), module)

    def test_list_prints_all_suites_purposes_and_no_subprocess(self) -> None:
        with mock.patch.object(gate.subprocess, "run") as run:
            code, stdout, stderr = invoke_main(["--list"])
        self.assertEqual(code, 0)
        run.assert_not_called()
        self.assertEqual(stderr, "")
        for token in ("ci", "release", "tray", "15 modules", "16 modules", "1 modules"):
            self.assertIn(token, stdout)
        self.assertIn("CI offline workflow", stdout)
        self.assertIn("Release workflow", stdout)
        self.assertIn("Tray coalescing", stdout)
        self.assertIn("installer, core-ui, tray, parity", stdout)

    def test_help_prints_usage_and_exit_zero(self) -> None:
        with mock.patch.object(gate.subprocess, "run") as run:
            code, stdout, stderr = invoke_main(["--help"])
        self.assertEqual(code, 0)
        run.assert_not_called()
        self.assertEqual(stderr, "")
        for token in ("--suite", "--dry-run", "--list", "Exit codes:"):
            self.assertIn(token, stdout)

    def test_invalid_cli_combinations_return_2_without_subprocess(self) -> None:
        cases = [
            [],
            ["--dry-run"],
            ["--suite"],
            ["--suite", "--dry-run"],
            ["--suite", "invalid"],
            ["--suite", "repo/tests"],
            ["--suite=ci"],
            ["--suite", "ci", "extra"],
            ["--suite", "ci", "scripts/run.py"],
            ["--suite", "ci", "--shell"],
            ["--suite", "ci", "--dry-run", "--dry-run"],
            ["--suite", "ci", "--suite", "release"],
            ["--list", "--suite", "ci"],
            ["--list", "--dry-run"],
            ["--list", "--list"],
        ]
        for args in cases:
            with self.subTest(args=args):
                with mock.patch.object(gate.subprocess, "run") as run:
                    code, stdout, stderr = invoke_main(args)
                self.assertEqual(code, 2)
                self.assertEqual(stdout, "")
                self.assertIn("ERROR:", stderr)
                self.assertIn("usage:", stderr)
                run.assert_not_called()

    def test_unknown_suite_via_real_process_exits_2(self) -> None:
        result = self.run_gate_process("--suite", "invalid")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown suite", result.stderr)
        self.assertIn("usage:", result.stderr)
        self.assertEqual(result.stdout, "")


class DryRunAndPrerequisiteTests(GateTestBase):
    def test_ci_dry_run_shows_modules_per_process_without_subprocess(self) -> None:
        plan = gate.build_plan("ci")
        with mock.patch.object(gate.subprocess, "run") as run:
            code, stdout, stderr = invoke_main(["--suite", "ci", "--dry-run"])
        self.assertEqual(code, 0)
        run.assert_not_called()
        self.assertEqual(stderr, "")
        self.assertIn("DRY-RUN", stdout)
        self.assertIn("0 subprocesses", stdout)
        self.assertNotIn("PASS", stdout)
        self.assertNotIn("SUMMARY", stdout)
        self.assertEqual(
            stdout.count("command: python -B -m unittest"), len(plan)
        )
        for group in plan:
            self.assertIn(f"] {group.name}:", stdout)
            for module in group.modules:
                self.assertIn(module, stdout)
            command_line = "command: python -B -m unittest " + " ".join(
                group.modules
            )
            self.assertIn(command_line, stdout)

    def test_release_dry_run_puts_installer_ui_only_in_installer_process(self) -> None:
        with mock.patch.object(gate.subprocess, "run") as run:
            code, stdout, stderr = invoke_main(
                ["--suite", "release", "--dry-run"]
            )
        self.assertEqual(code, 0)
        run.assert_not_called()
        self.assertEqual(stderr, "")
        expected_line = (
            "command: python -B -m unittest "
            "tests.test_setup_uninstall tests.test_inno_setup "
            "tests.test_installer_ui tests.test_update_manifest "
            "tests.test_updater_bridge"
        )
        self.assertIn(expected_line, stdout)
        self.assertEqual(stdout.count("tests.test_installer_ui"), 2)
        self.assertEqual(
            stdout.count("command: python -B -m unittest"), 4
        )

    def test_dry_run_from_non_root_directory_uses_script_root(self) -> None:
        temp_cwd = self.make_temp_dir()
        result = self.run_gate_process(
            "--suite", "ci", "--dry-run", cwd=temp_cwd
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertIn("DRY-RUN suite 'ci'", result.stdout)
        self.assertEqual(
            result.stdout.count("command: python -B -m unittest"), 4
        )
        for group in gate.build_plan("ci"):
            for module in group.modules:
                self.assertIn(module, result.stdout)

    def test_missing_test_file_returns_3_and_names_group_without_spawn(self) -> None:
        fake_root = self.make_temp_dir()
        modules = [
            module
            for group in parse_workflow_unittest_commands(
                WORKFLOW_CI.read_text(encoding="utf-8")
            )
            for module in group
        ]
        for module in modules:
            rel_path = Path(*module.split(".")).with_suffix(".py")
            path = fake_root / rel_path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("raise RuntimeError('must not run')\n", encoding="utf-8")
        with mock.patch.object(gate, "ROOT", fake_root):
            with mock.patch.object(gate.subprocess, "run") as run:
                code, stdout, stderr = invoke_main(
                    ["--suite", "ci", "--dry-run"]
                )
                self.assertEqual(code, 0)
                self.assertEqual(stderr, "")
                self.assertIn("DRY-RUN", stdout)
                run.assert_not_called()

                (fake_root / "tests" / "test_next_ui_motion.py").unlink()
                code, stdout, stderr = invoke_main(["--suite", "ci"])
                self.assertEqual(code, 3)
                self.assertEqual(stdout, "")
                self.assertIn("MISSING PREREQUISITE", stderr)
                self.assertIn("core-ui", stderr)
                self.assertIn("tests/test_next_ui_motion.py", stderr)
                run.assert_not_called()


class RunExecutionTests(GateTestBase):
    def test_ci_pass_runs_four_isolated_unittest_processes(self) -> None:
        plan = gate.build_plan("ci")
        ok = subprocess.CompletedProcess(args=[], returncode=0)
        with mock.patch.object(gate.subprocess, "run", return_value=ok) as run:
            code, stdout, stderr = invoke_main(["--suite", "ci"])
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertEqual(run.call_count, 4)
        child_envs = []
        for call, group in zip(run.call_args_list, plan):
            args = call.args[0]
            self.assertEqual(
                args,
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "unittest",
                    *group.modules,
                ],
            )
            kwargs = call.kwargs
            self.assertEqual(kwargs["cwd"], str(ROOT))
            self.assertIs(kwargs["shell"], False)
            self.assertIs(kwargs["check"], False)
            self.assertIsInstance(kwargs["env"], dict)
            self.assertIsNot(kwargs["env"], os.environ)
            self.assertEqual(
                kwargs["env"]["QT_QPA_PLATFORM"], "offscreen"
            )
            self.assertEqual(
                kwargs["env"]["PYTHONDONTWRITEBYTECODE"], "1"
            )
            child_envs.append(kwargs["env"])
        self.assertEqual(len({id(env) for env in child_envs}), 4)
        self.assertIn("process-level results only", stdout)
        for group in plan:
            self.assertIn(f"RESULT {group.name}: PASS (exit_code=0", stdout)
        self.assertIn(
            "SUMMARY suite 'ci': PASS (groups=4, modules=15", stdout
        )
        self.assertIn("elapsed=", stdout)

    def test_second_group_failure_stops_and_marks_rest_not_run(self) -> None:
        results = [
            subprocess.CompletedProcess(args=[], returncode=0),
            subprocess.CompletedProcess(args=[], returncode=1),
            subprocess.CompletedProcess(args=[], returncode=0),
        ]
        with mock.patch.object(
            gate.subprocess, "run", side_effect=results
        ) as run:
            code, stdout, stderr = invoke_main(["--suite", "ci"])
        self.assertEqual(code, 1)
        self.assertEqual(run.call_count, 2)
        self.assertIn("RESULT installer: PASS (exit_code=0", stdout)
        self.assertIn(
            "RESULT core-ui: FAIL (exit_code=1", stdout
        )
        self.assertIn("NOT_RUN tray", stdout)
        self.assertIn("NOT_RUN parity", stdout)
        self.assertNotIn("RESULT tray", stdout)
        self.assertNotIn("RESULT parity", stdout)
        self.assertIn("SUMMARY suite 'ci': FAIL", stdout)
        self.assertLess(
            stdout.index("NOT_RUN tray"), stdout.index("NOT_RUN parity")
        )

    def test_launch_error_returns_1_and_marks_rest_not_run(self) -> None:
        with mock.patch.object(
            gate.subprocess, "run", side_effect=OSError("cannot start")
        ) as run:
            code, stdout, stderr = invoke_main(["--suite", "ci"])
        self.assertEqual(code, 1)
        self.assertEqual(run.call_count, 1)
        self.assertIn(
            "RESULT installer: FAIL (launch error: OSError: cannot start",
            stdout,
        )
        self.assertIn("exit_code=None", stdout)
        self.assertIn("NOT_RUN core-ui", stdout)
        self.assertIn("NOT_RUN tray", stdout)
        self.assertIn("NOT_RUN parity", stdout)
        self.assertIn("SUMMARY suite 'ci': FAIL (launch error", stdout)

    def test_tray_suite_runs_only_one_isolated_process(self) -> None:
        ok = subprocess.CompletedProcess(args=[], returncode=0)
        with mock.patch.object(gate.subprocess, "run", return_value=ok) as run:
            code, stdout, stderr = invoke_main(["--suite", "tray"])
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertEqual(run.call_count, 1)
        args = run.call_args.args[0]
        self.assertEqual(
            args,
            [
                sys.executable,
                "-B",
                "-m",
                "unittest",
                "tests.test_tray_coalesce",
            ],
        )
        self.assertNotIn("tests.test_next_ui_contracts", args)
        self.assertEqual(run.call_args.kwargs["cwd"], str(ROOT))
        self.assertEqual(
            run.call_args.kwargs["env"]["QT_QPA_PLATFORM"], "offscreen"
        )
        self.assertIn(
            "SUMMARY suite 'tray': PASS (groups=1, modules=1", stdout
        )

    def test_release_only_invokes_unittest_groups_not_build(self) -> None:
        plan = gate.build_plan("release")
        ok = subprocess.CompletedProcess(args=[], returncode=0)
        with mock.patch.object(gate.subprocess, "run", return_value=ok) as run:
            code, stdout, stderr = invoke_main(["--suite", "release"])
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertEqual(run.call_count, 4)
        seen_modules: list[str] = []
        for call, group in zip(run.call_args_list, plan):
            args = call.args[0]
            self.assertEqual(args[:4], [sys.executable, "-B", "-m", "unittest"])
            self.assertEqual(args[4:], list(group.modules))
            self.assertFalse(
                any(
                    token in arg
                    for arg in args
                    for token in ("build", "publish", "release_meta")
                )
            )
            seen_modules.extend(args[4:])
        self.assertEqual(seen_modules.count("tests.test_installer_ui"), 1)
        self.assertIn(
            "SUMMARY suite 'release': PASS (groups=4, modules=16", stdout
        )

    def test_interrupt_returns_failure_and_marks_rest_not_run(self) -> None:
        with mock.patch.object(
            gate.subprocess, "run", side_effect=KeyboardInterrupt
        ) as run:
            code, stdout, stderr = invoke_main(["--suite", "ci"])
        self.assertEqual(code, 1)
        self.assertEqual(run.call_count, 1)
        self.assertIn("RESULT installer: INTERRUPTED", stdout)
        self.assertIn("NOT_RUN core-ui", stdout)
        self.assertIn("NOT_RUN tray", stdout)
        self.assertIn("NOT_RUN parity", stdout)
        self.assertIn("SUMMARY suite 'ci': FAIL (interrupted", stdout)
        self.assertNotIn("SUMMARY suite 'ci': PASS", stdout)

    def test_parent_environment_unchanged_and_font_setting_preserved(self) -> None:
        with mock.patch.dict(
            os.environ,
            {
                "QT_QPA_PLATFORM": "minimal",
                "QT_QPA_FONTDIR": "Z:/custom/fonts",
            },
        ):
            before = dict(os.environ)
            ok = subprocess.CompletedProcess(args=[], returncode=0)
            with mock.patch.object(
                gate.subprocess, "run", return_value=ok
            ) as run:
                code, stdout, stderr = invoke_main(["--suite", "tray"])
            self.assertEqual(code, 0)
            self.assertEqual(stderr, "")
            self.assertEqual(dict(os.environ), before)
            self.assertEqual(os.environ["QT_QPA_PLATFORM"], "minimal")
            self.assertEqual(os.environ["QT_QPA_FONTDIR"], "Z:/custom/fonts")
            child_env = run.call_args.kwargs["env"]
            self.assertIsNot(child_env, os.environ)
            self.assertEqual(child_env["QT_QPA_PLATFORM"], "offscreen")
            self.assertEqual(child_env["QT_QPA_FONTDIR"], "Z:/custom/fonts")
            self.assertEqual(child_env["PYTHONDONTWRITEBYTECODE"], "1")

    def test_default_font_dir_and_fixed_cwd_from_non_root_caller(self) -> None:
        temp_cwd = self.make_temp_dir()
        original_cwd = Path.cwd()
        ok = subprocess.CompletedProcess(args=[], returncode=0)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("QT_QPA_FONTDIR", None)
            os.environ.pop("QT_QPA_PLATFORM", None)
            before = dict(os.environ)
            try:
                os.chdir(temp_cwd)
                with mock.patch.object(
                    gate.subprocess, "run", return_value=ok
                ) as run:
                    code, stdout, stderr = invoke_main(["--suite", "tray"])
            finally:
                os.chdir(original_cwd)
            self.assertEqual(code, 0)
            self.assertEqual(stderr, "")
            self.assertEqual(dict(os.environ), before)
            captured = run.call_args.kwargs
            self.assertEqual(captured["cwd"], str(ROOT))
            self.assertNotEqual(captured["cwd"], str(temp_cwd))
            self.assertEqual(
                captured["env"]["QT_QPA_FONTDIR"], r"C:\Windows\Fonts"
            )
            self.assertEqual(
                captured["env"]["QT_QPA_PLATFORM"], "offscreen"
            )


_PLACEHOLDER_MODULE = '''\
from pathlib import Path
import unittest

_marker = (
    Path(__file__).resolve().parents[1]
    / "markers"
    / (Path(__file__).stem + ".ran")
)
_marker.parent.mkdir(parents=True, exist_ok=True)
_marker.write_text("imported", encoding="utf-8")


class PlaceholderTest(unittest.TestCase):
    def test_placeholder(self):
        self.assertTrue(True)
'''

_FAILING_PLACEHOLDER_MODULE = '''\
from pathlib import Path
import unittest

_marker = (
    Path(__file__).resolve().parents[1]
    / "markers"
    / (Path(__file__).stem + ".ran")
)
_marker.parent.mkdir(parents=True, exist_ok=True)
_marker.write_text("imported", encoding="utf-8")


class PlaceholderTest(unittest.TestCase):
    def test_placeholder(self):
        self.fail("synthetic isolated failure")
'''


class IsolatedTreeTests(GateTestBase):
    def _write_tree_modules(self, tree: Path) -> set[str]:
        expected: dict[str, set[str]] = {"ci": set(), "release": set()}
        modules: set[str] = set()
        for suite, path in (
            ("ci", WORKFLOW_CI),
            ("release", WORKFLOW_RELEASE),
        ):
            for group in parse_workflow_unittest_commands(
                path.read_text(encoding="utf-8")
            ):
                for module in group:
                    modules.add(module)
                    expected[suite].add(module.rsplit(".", 1)[-1])
        tests_dir = tree / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)
        (tests_dir / "__init__.py").write_text("", encoding="utf-8")
        for module in sorted(modules):
            rel_path = Path(*module.split(".")).with_suffix(".py")
            target = tree / rel_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(_PLACEHOLDER_MODULE, encoding="utf-8")
        scripts_dir = tree / "scripts"
        scripts_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(GATE_PATH, scripts_dir / "gate.py")
        self._expected_stems = expected
        return modules

    def _run_tree_gate(
        self, tree: Path, temp_child: Path, *args: str
    ) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["TEMP"] = str(temp_child)
        env["TMP"] = str(temp_child)
        return subprocess.run(
            [
                sys.executable,
                "-B",
                str(tree / "scripts" / "gate.py"),
                *args,
            ],
            cwd=str(tree),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            shell=False,
            check=False,
        )

    def _marker_stems(self, tree: Path) -> set[str]:
        marker_dir = tree / "markers"
        if not marker_dir.is_dir():
            return set()
        return {
            path.name[: -len(".ran")]
            for path in marker_dir.glob("*.ran")
        }

    def _reset_markers(self, tree: Path) -> None:
        shutil.rmtree(tree / "markers", ignore_errors=True)

    def test_isolated_synthetic_tree_success_failure_and_missing(self) -> None:
        base = self.make_temp_dir()
        tree = base / "isolated tree with spaces"
        tree.mkdir(parents=True, exist_ok=True)
        temp_child = base / "tmp"
        temp_child.mkdir(parents=True, exist_ok=True)
        modules = self._write_tree_modules(tree)
        self.assertEqual(len(modules), 16)
        motion_path = tree / "tests" / "test_next_ui_motion.py"
        tray_stem = "test_tray_coalesce"
        parity_stems = {
            module.rsplit(".", 1)[-1]
            for module in modules
            if module.startswith("tests.test_upstream_parity_")
        }

        for suite, module_count in (("ci", 15), ("release", 16)):
            with self.subTest(suite=suite, phase="success"):
                motion_path.write_text(
                    _PLACEHOLDER_MODULE, encoding="utf-8"
                )
                self._reset_markers(tree)
                result = self._run_tree_gate(tree, temp_child, "--suite", suite)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(
                    f"SUMMARY suite '{suite}': PASS (groups=4, "
                    f"modules={module_count}",
                    result.stdout,
                )
                self.assertEqual(
                    result.stdout.count(": PASS (exit_code=0"), 4
                )
                self.assertEqual(
                    self._marker_stems(tree),
                    self._expected_stems[suite],
                )

            with self.subTest(suite=suite, phase="second-group-failure"):
                motion_path.write_text(
                    _FAILING_PLACEHOLDER_MODULE, encoding="utf-8"
                )
                self._reset_markers(tree)
                result = self._run_tree_gate(tree, temp_child, "--suite", suite)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("RESULT installer: PASS", result.stdout)
                self.assertIn("RESULT core-ui: FAIL", result.stdout)
                self.assertIn("NOT_RUN tray", result.stdout)
                self.assertIn("NOT_RUN parity", result.stdout)
                self.assertIn(
                    f"SUMMARY suite '{suite}': FAIL", result.stdout
                )
                markers = self._marker_stems(tree)
                self.assertIn("test_next_ui_motion", markers)
                self.assertFalse(
                    markers & ({tray_stem} | parity_stems), markers
                )

            with self.subTest(suite=suite, phase="missing-module"):
                motion_path.unlink()
                self._reset_markers(tree)
                result = self._run_tree_gate(tree, temp_child, "--suite", suite)
                self.assertEqual(result.returncode, 3, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertIn("MISSING PREREQUISITE", result.stderr)
                self.assertIn("core-ui", result.stderr)
                self.assertIn("tests/test_next_ui_motion.py", result.stderr)
                self.assertEqual(self._marker_stems(tree), set())


if __name__ == "__main__":
    unittest.main()
