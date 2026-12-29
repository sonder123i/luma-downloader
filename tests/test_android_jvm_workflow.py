"""Narrow static tests for .github/workflows/android-jvm.yml (stdlib only).

Parses only the restricted YAML subset emitted by android-jvm.yml; this is not
a general YAML parser. Every rejection must raise WorkflowError with the exact
expected error code, never an arbitrary exception.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "android-jvm.yml"

PREP_COMMAND = "New-Item -ItemType Directory -Force -Path .tmp"
EXPECTED_COMMANDS = (
    "python -B android/tests/test_run_jvm.py",
    "python -B android/tests/run_jvm.py --suite all",
    "python -B android/tests/check_share_routing_contract.py",
    "python -B android/tests/check_publication.py",
    "python -B android/tests/check_recovery.py",
    "python -B android/tests/check_general_download.py",
    "python -B android/tests/check_bili_selection.py",
    "python -B android/tests/check_batch_and_mux.py",
    "python -B android/tests/test_build_policy.py",
)
ALLOWED_USES = {
    "actions/checkout@v4",
    "actions/setup-python@v5",
    "actions/setup-java@v4",
}


class WorkflowError(ValueError):
    def __init__(self, code: str, detail: str):
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}")


def _split_kv(text: str, lineno: int) -> tuple[str, str | None]:
    m = re.fullmatch(r"([A-Za-z0-9_.-]+):(?:[ \t]+(.*))?", text)
    if not m:
        raise WorkflowError("syntax", f"line {lineno}: expected key: value, got {text!r}")
    return m.group(1), m.group(2)


def _unquote(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        inner = value[1:-1]
        if "\\" in inner or value[0] in inner:
            raise WorkflowError("syntax", f"escape/quote not supported: {value!r}")
        return inner
    return value


def _tokenize(text: str) -> list[tuple[int, int, str]]:
    normalized = text.replace("\r\n", "\n")
    if "\r" in normalized:
        raise WorkflowError("line_endings", "bare CR found")
    items = []
    for lineno, raw in enumerate(normalized.split("\n"), 1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        lead = raw[: len(raw) - len(raw.lstrip(" \t"))]
        if "\t" in lead or "\t" in raw:
            raise WorkflowError("indent", f"line {lineno}: tab not allowed")
        items.append((lineno, len(lead), stripped))
    return items


def _scalar_map(items, pos: int, indent: int, section: str):
    result: dict[str, str | None] = {}
    while pos < len(items) and items[pos][1] >= indent:
        lineno, ind, content = items[pos]
        if ind != indent:
            raise WorkflowError("syntax", f"line {lineno}: bad indent in {section}")
        key, val = _split_kv(content, lineno)
        if section in ("env", "step_env", "with") and key.lower() == "run":
            raise WorkflowError("env_run", f"line {lineno}: run nested under {section}")
        if key in result:
            raise WorkflowError("duplicate_key", f"line {lineno}: duplicate {section}.{key}")
        if val is None or val == "":
            raise WorkflowError("syntax", f"line {lineno}: {section}.{key} needs scalar value")
        result[key] = _unquote(val)
        pos += 1
    return result, pos


def _parse_on(items, pos: int):
    triggers: dict = {}
    while pos < len(items) and items[pos][1] >= 2:
        lineno, ind, content = items[pos]
        if ind != 2:
            raise WorkflowError("triggers", f"line {lineno}: bad trigger indent")
        key, val = _split_kv(content, lineno)
        if key in triggers:
            raise WorkflowError("duplicate_key", f"line {lineno}: duplicate trigger {key}")
        if key not in ("push", "pull_request", "workflow_dispatch"):
            raise WorkflowError("triggers", f"line {lineno}: unsupported trigger {key}")
        if val is not None:
            raise WorkflowError("triggers", f"line {lineno}: trigger must be block mapping")
        pos += 1
        if key == "workflow_dispatch":
            if pos < len(items) and items[pos][1] > 2:
                raise WorkflowError("triggers", f"line {lineno}: dispatch inputs unsupported")
            triggers[key] = {}
            continue
        branches = None
        while pos < len(items) and items[pos][1] > 2:
            cline, cind, ccontent = items[pos]
            if cind != 4:
                raise WorkflowError("triggers", f"line {cline}: bad branch indent")
            ck, cv = _split_kv(ccontent, cline)
            if ck != "branches" or branches is not None or cv is None:
                raise WorkflowError("triggers", f"line {cline}: only branches flow list allowed")
            fm = re.fullmatch(r"\[([^\]]*)\]", cv.strip())
            if not fm or not fm.group(1).strip():
                raise WorkflowError("triggers", f"line {cline}: branches must be non-empty [..]")
            branches = [_unquote(part.strip()) for part in fm.group(1).split(",")]
            pos += 1
        if branches is None:
            raise WorkflowError("triggers", f"line {lineno}: {key} missing branches")
        triggers[key] = {"branches": branches}
    return triggers, pos


def _parse_step(items, pos: int):
    lineno, ind, content = items[pos]
    if ind != 6 or not content.startswith("- "):
        raise WorkflowError("syntax", f"line {lineno}: expected '- ' step at indent 6")
    step: dict = {}

    def apply_prop(text: str, pline: int, cur_pos: int):
        k, v = _split_kv(text, pline)
        if k in step:
            raise WorkflowError("duplicate_key", f"line {pline}: duplicate step key {k}")
        if k == "continue-on-error":
            raise WorkflowError("continue_on_error", f"line {pline}: continue-on-error forbidden")
        if k == "if":
            raise WorkflowError("step_condition", f"line {pline}: step if condition forbidden")
        if k not in ("name", "uses", "shell", "run", "with", "env"):
            raise WorkflowError("step_key", f"line {pline}: unsupported step key {k}")
        if k in ("with", "env"):
            if v is not None:
                raise WorkflowError("syntax", f"line {pline}: {k} must be block mapping")
            section = "with" if k == "with" else "step_env"
            sub, nxt = _scalar_map(items, cur_pos + 1, 10, section)
            step[k] = sub
            return nxt
        if v is None or not v.strip():
            raise WorkflowError("run_multiline" if k == "run" else "syntax",
                                f"line {pline}: {k} needs single-line value")
        v = v.strip()
        if k == "run" and v in ("|", ">", "|-", ">-", "|+", ">+"):
            raise WorkflowError("run_multiline", f"line {pline}: block scalar run forbidden")
        step[k] = _unquote(v)
        return cur_pos + 1

    pos = apply_prop(content[2:].strip(), lineno, pos)
    while pos < len(items) and items[pos][1] > 6:
        pline, pind, pcontent = items[pos]
        if pind != 8:
            raise WorkflowError("syntax", f"line {pline}: unexpected indent {pind} in step")
        pos = apply_prop(pcontent, pline, pos)
    return step, pos


def _parse_job(items, pos: int):
    lineno, ind, content = items[pos]
    if ind != 2:
        raise WorkflowError("jobs", f"line {lineno}: bad job indent")
    job_id, jval = _split_kv(content, lineno)
    if jval is not None:
        raise WorkflowError("jobs", f"line {lineno}: job must be block mapping")
    job: dict = {}
    pos += 1
    while pos < len(items) and items[pos][1] > 2:
        jline, jind, jcontent = items[pos]
        if jind != 4:
            raise WorkflowError("syntax", f"line {jline}: bad job property indent")
        jk, jv = _split_kv(jcontent, jline)
        if jk in job:
            raise WorkflowError("duplicate_key", f"line {jline}: duplicate job key {jk}")
        if jk == "continue-on-error":
            raise WorkflowError("continue_on_error", f"line {jline}: continue-on-error forbidden")
        if jk == "permissions":
            raise WorkflowError("permissions", f"line {jline}: job permissions override forbidden")
        if jk not in ("runs-on", "timeout-minutes", "env", "steps"):
            raise WorkflowError("job_key", f"line {jline}: unsupported job key {jk}")
        if jk in ("runs-on", "timeout-minutes"):
            if jv is None:
                raise WorkflowError("syntax", f"line {jline}: {jk} needs scalar")
            job[jk] = _unquote(jv)
            pos += 1
        elif jk == "env":
            if jv is not None:
                raise WorkflowError("syntax", f"line {jline}: env must be block")
            job["env"], pos = _scalar_map(items, pos + 1, 6, "env")
        elif jk == "steps":
            if jv is not None:
                raise WorkflowError("syntax", f"line {jline}: steps must be block sequence")
            pos += 1
            steps = []
            while pos < len(items) and items[pos][1] >= 6:
                st, pos = _parse_step(items, pos)
                steps.append(st)
            job["steps"] = steps
    return job_id, job, pos


def parse_workflow(text: str) -> dict:
    items = _tokenize(text)
    model: dict = {"name": None, "on": None, "permissions": None, "jobs": {}}
    pos = 0
    seen_top: set[str] = set()
    while pos < len(items):
        lineno, indent, content = items[pos]
        if indent != 0:
            raise WorkflowError("indent", f"line {lineno}: top-level key must have indent 0")
        key, val = _split_kv(content, lineno)
        if key in seen_top:
            raise WorkflowError("duplicate_key", f"line {lineno}: duplicate top key {key}")
        seen_top.add(key)
        if key not in model:
            raise WorkflowError("top_key", f"line {lineno}: unexpected top key {key}")
        if key == "name":
            if val is None or not val.strip():
                raise WorkflowError("name", "name must be non-empty scalar")
            model["name"] = _unquote(val)
            pos += 1
        elif key == "on":
            if val is not None:
                raise WorkflowError("triggers", "on must be block mapping")
            model["on"], pos = _parse_on(items, pos + 1)
        elif key == "permissions":
            if val is not None:
                model["permissions"] = _unquote(val)
                pos += 1
            else:
                model["permissions"], pos = _scalar_map(items, pos + 1, 2, "permissions")
        elif key == "jobs":
            if val is not None:
                raise WorkflowError("jobs", "jobs must be block mapping")
            pos += 1
            while pos < len(items) and items[pos][1] >= 2:
                jid, job, pos = _parse_job(items, pos)
                if jid in model["jobs"]:
                    raise WorkflowError("duplicate_key", f"duplicate job {jid}")
                model["jobs"][jid] = job
    return model


def _non_comment_text(text: str) -> str:
    lines = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        s = raw.strip()
        if s and not s.startswith("#"):
            lines.append(s)
    return "\n".join(lines)


def validate_workflow(text: str) -> dict:
    model = parse_workflow(text)
    flat = _non_comment_text(text)
    if "pull_request_target" in flat:
        raise WorkflowError("triggers", "pull_request_target forbidden")
    if re.search(r"\bsecrets\b", flat, re.I):
        raise WorkflowError("secrets", "secrets reference forbidden")

    if not model["name"]:
        raise WorkflowError("name", "missing workflow name")

    trig = model["on"] or {}
    if set(trig) != {"push", "pull_request", "workflow_dispatch"}:
        raise WorkflowError("triggers", f"triggers mismatch: {sorted(trig)}")
    for k in ("push", "pull_request"):
        if trig[k].get("branches") != ["main"]:
            raise WorkflowError("triggers", f"{k} must target main only")

    if model["permissions"] != {"contents": "read"}:
        raise WorkflowError("permissions", f"permissions must be contents: read only, got {model['permissions']}")

    if list(model["jobs"]) != ["jvm"]:
        raise WorkflowError("jobs", f"expected single job jvm, got {list(model['jobs'])}")
    job = model["jobs"]["jvm"]
    runs_on = str(job.get("runs-on") or "")
    if not runs_on.startswith("windows-") or "self-hosted" in runs_on.lower() or "${{" in runs_on:
        raise WorkflowError("runner", f"must use GitHub-hosted Windows runner, got {runs_on!r}")
    timeout = str(job.get("timeout-minutes") or "")
    if not timeout.isdigit() or not (1 <= int(timeout) <= 60):
        raise WorkflowError("timeout", f"timeout-minutes out of range: {timeout!r}")
    env = job.get("env") or {}
    if env.get("PYTHONUTF8") != "1" or str(env.get("PYTHONIOENCODING", "")).lower() != "utf-8":
        raise WorkflowError("utf8", f"job env must set UTF-8 mode, got {env}")

    steps = job.get("steps") or []
    for s in steps:
        for k in s["env"] if "env" in s else {}:
            if k.lower() == "run":
                raise WorkflowError("env_run", "run under step env")

    for s in steps:
        if "run" not in s:
            continue
        cmd = s["run"]
        if re.match(r"(?i)^echo\b", cmd):
            raise WorkflowError("fake_command", f"echo cannot substitute check: {cmd}")
        if re.search(r"[|;&>`]|`\$|\$\(", cmd) or re.search(r"(?i)\bexit\b", cmd):
            raise WorkflowError("exit_masking", f"command may mask exit code: {cmd}")
        if ".venv" in cmd or re.search(r"[A-Za-z]:[\\/]", cmd) or re.search(r"/(?:Users|home)/", cmd):
            raise WorkflowError("hardcoded_path", f"local path or venv forbidden: {cmd}")
        if cmd.startswith("python") and not cmd.startswith("python "):
            raise WorkflowError("python_command", f"must invoke setup-python 'python': {cmd}")

    uses_steps = [s["uses"] for s in steps if "uses" in s]
    for u in uses_steps:
        if u not in ALLOWED_USES:
            raise WorkflowError("action", f"unapproved action or unpinned ref: {u}")

    def by_prefix(prefix: str):
        return [s for s in steps if s.get("uses", "").startswith(prefix)]

    checkout = by_prefix("actions/checkout@")
    if len(checkout) != 1 or checkout[0].get("with", {}) != {"persist-credentials": "false"}:
        raise WorkflowError("checkout", "checkout@v4 with persist-credentials: false required")

    py = by_prefix("actions/setup-python@")
    if len(py) != 1 or py[0].get("with", {}).get("python-version") != "3.12":
        raise WorkflowError("python", "setup-python@v5 with python-version 3.12 required")

    jd = by_prefix("actions/setup-java@")
    if len(jd) != 1:
        raise WorkflowError("jdk", "exactly one setup-java step required")
    jwith = jd[0].get("with", {})
    if jwith.get("distribution") != "temurin" or jwith.get("java-version") != "21":
        raise WorkflowError("jdk", f"Temurin JDK 21 required, got {jwith}")

    run_steps = [s for s in steps if "run" in s]
    for s in run_steps:
        if s.get("shell") != "pwsh":
            raise WorkflowError("shell", f"run steps must use shell: pwsh, got {s.get('shell')}")

    python_runs = [s["run"] for s in run_steps if s["run"].startswith("python")]
    missing = [c for c in EXPECTED_COMMANDS if c not in python_runs]
    if missing:
        raise WorkflowError("missing_command", f"missing direct check commands: {missing}")
    for c in EXPECTED_COMMANDS:
        if python_runs.count(c) > 1:
            raise WorkflowError("duplicate_command", f"command repeated: {c}")
    extra = [c for c in python_runs if c not in EXPECTED_COMMANDS]
    if extra:
        raise WorkflowError("unexpected_command", f"unexpected python commands: {extra}")

    actual_sequence = [s["run"] for s in run_steps]
    if actual_sequence != [PREP_COMMAND, *EXPECTED_COMMANDS]:
        raise WorkflowError("command_order", f"run sequence/order mismatch: {actual_sequence}")
    return model


RECOVERY_STEP = (
    "      - name: Recovery checks\n"
    "        shell: pwsh\n"
    "        run: python -B android/tests/check_recovery.py\n"
)
RECOVERY_RUN_LINE = "        run: python -B android/tests/check_recovery.py\n"


def build_mutations(base: str):
    assert RECOVERY_STEP in base and RECOVERY_RUN_LINE in base
    mutations = {}

    def add(name: str, text: str, code: str):
        assert text != base, f"mutation {name} did not change workflow"
        mutations[name] = (text, code)

    # 1. Comment out real run line (with a decoy comment still naming recovery).
    commented = base.replace(RECOVERY_RUN_LINE, f"        # run: {EXPECTED_COMMANDS[4]}\n", 1)
    add("commented_run", commented, "missing_command")
    add("comment_decoy_plus_comment_out",
        commented + f"# {EXPECTED_COMMANDS[4]}\n", "missing_command")

    # 2. env.run instead of direct step run (step env and job env).
    env_step = base.replace(RECOVERY_RUN_LINE, f"        env:\n          run: {EXPECTED_COMMANDS[4]}\n", 1)
    add("env_run_step", env_step, "env_run")
    env_job = base.replace("      PYTHONUTF8: \"1\"\n",
                           f"      run: {EXPECTED_COMMANDS[4]}\n      PYTHONUTF8: \"1\"\n", 1)
    add("env_run_job", env_job, "env_run")

    # 3. echo instead of real execution.
    add("echo_fake",
        base.replace(RECOVERY_RUN_LINE, f"        run: echo {EXPECTED_COMMANDS[4]}\n", 1),
        "fake_command")

    # 4. Missing recovery (whole step deleted).
    add("missing_recovery", base.replace(RECOVERY_STEP, "", 1), "missing_command")

    # 5. Duplicate step, and duplicate run key inside one step.
    add("duplicate_step", base.replace(RECOVERY_STEP, RECOVERY_STEP + RECOVERY_STEP, 1),
        "duplicate_command")
    add("duplicate_run_key",
        base.replace(RECOVERY_RUN_LINE, RECOVERY_RUN_LINE + RECOVERY_RUN_LINE, 1),
        "duplicate_key")

    # 6. continue-on-error at step and job level.
    add("continue_on_error_step",
        base.replace(RECOVERY_RUN_LINE, RECOVERY_RUN_LINE + "        continue-on-error: true\n", 1),
        "continue_on_error")
    add("continue_on_error_job",
        base.replace("    timeout-minutes: 20\n", "    timeout-minutes: 20\n    continue-on-error: true\n", 1),
        "continue_on_error")

    # 7. Write permissions.
    add("permissions_contents_write", base.replace("  contents: read\n", "  contents: write\n", 1),
        "permissions")
    add("permissions_extra_write", base.replace("  contents: read\n", "  contents: read\n  actions: write\n", 1),
        "permissions")
    add("permissions_write_all", base.replace("permissions:\n  contents: read\n", "permissions: write-all\n", 1),
        "permissions")

    # 8. Forged success / BLOCKED-to-pass masking.
    add("forged_exit_0",
        base.replace(RECOVERY_RUN_LINE, f"        run: {EXPECTED_COMMANDS[4]}; exit 0\n", 1),
        "exit_masking")
    add("forged_blocked_3_pass",
        base.replace(RECOVERY_RUN_LINE,
                     f"        run: {EXPECTED_COMMANDS[4]}; if ($LASTEXITCODE -eq 3) {{ exit 0 }}\n", 1),
        "exit_masking")
    add("forged_pipe_out_null",
        base.replace(RECOVERY_RUN_LINE, f"        run: {EXPECTED_COMMANDS[4]} | Out-Null\n", 1),
        "exit_masking")
    add("run_multiline_block",
        base.replace(RECOVERY_RUN_LINE, f"        run: |\n          {EXPECTED_COMMANDS[4]}\n", 1),
        "run_multiline")
    add("if_false",
        base.replace(RECOVERY_RUN_LINE, RECOVERY_RUN_LINE + "        if: false\n", 1),
        "step_condition")

    # 9. Additional policy mutations (order, JDK, triggers, runner, timeout, token).
    add("swapped_order",
        base.replace(EXPECTED_COMMANDS[0], "__TMP__", 1)
            .replace(EXPECTED_COMMANDS[1], EXPECTED_COMMANDS[0], 1)
            .replace("__TMP__", EXPECTED_COMMANDS[1], 1),
        "command_order")
    add("jdk_wrong_version", base.replace('java-version: "21"', 'java-version: "17"', 1), "jdk")
    add("jdk_wrong_dist", base.replace("distribution: temurin", "distribution: zulu", 1), "jdk")
    add("trigger_pr_target", base.replace("  pull_request:\n", "  pull_request_target:\n", 1), "triggers")
    add("runner_self_hosted", base.replace("runs-on: windows-latest", "runs-on: self-hosted", 1), "runner")
    add("timeout_removed", base.replace("    timeout-minutes: 20\n", "", 1), "timeout")
    for key, value in (("ref", "main"), ("repository", "other/project")):
        add("checkout_override_" + key, base.replace("persist-credentials: false",
            f"persist-credentials: false\n          {key}: {value}", 1), "checkout")
    add("checkout_credentials_kept", base.replace("persist-credentials: false", "persist-credentials: true", 1),
        "checkout")
    add("upload_artifact",
        base.replace(RECOVERY_STEP,
                     RECOVERY_STEP + "      - name: Upload\n        uses: actions/upload-artifact@v4\n", 1),
        "action")
    add("tab_indent", base.replace("  contents: read\n", "\t  contents: read\n", 1), "indent")
    return mutations


class AndroidJvmWorkflowTest(unittest.TestCase):
    def _base_text(self) -> str:
        self.assertTrue(WORKFLOW.is_file(), f"workflow not found: {WORKFLOW}")
        raw = WORKFLOW.read_bytes()
        text = raw.decode("utf-8")
        text = text.replace("\r\n", "\n")
        self.assertNotIn("\r", text, "standalone CR is unsupported")
        self.assertTrue(text.endswith("\n"), "workflow must end with newline")
        return text

    def test_real_workflow_lf_and_crlf_pass(self):
        base = self._base_text()
        for label, text in (("LF", base), ("CRLF", base.replace("\n", "\r\n"))):
            with self.subTest(eol=label):
                model = validate_workflow(text)
                self.assertEqual(model["name"], "Android JVM (Offline)")
                self.assertEqual(model["permissions"], {"contents": "read"})
                self.assertEqual(model["jobs"]["jvm"]["runs-on"], "windows-latest")

    def test_workflow_order_and_counts_explicit(self):
        base = self._base_text()
        model = validate_workflow(base)
        steps = model["jobs"]["jvm"]["steps"]
        run_cmds = [s["run"] for s in steps if "run" in s]
        self.assertEqual(run_cmds, [PREP_COMMAND, *EXPECTED_COMMANDS])
        for cmd in EXPECTED_COMMANDS:
            self.assertEqual(run_cmds.count(cmd), 1, cmd)

    def test_negative_variants_rejected_with_exact_code_lf_and_crlf(self):
        base = self._base_text()
        mutations = build_mutations(base)
        self.assertGreaterEqual(len(mutations), 20)
        for name, (mutated, expected_code) in sorted(mutations.items()):
            for eol_name, text in (("LF", mutated), ("CRLF", mutated.replace("\n", "\r\n"))):
                with self.subTest(case=name, eol=eol_name, expected=expected_code):
                    try:
                        validate_workflow(text)
                    except WorkflowError as exc:
                        self.assertEqual(
                            exc.code, expected_code,
                            f"{name}/{eol_name}: expected {expected_code}, got {exc.code} ({exc.detail})",
                        )
                    else:
                        self.fail(f"{name}/{eol_name}: mutation was accepted, expected {expected_code}")

    def test_validation_errors_are_workflow_error_not_arbitrary_exception(self):
        base = self._base_text()
        for bad in ("", "foo: bar\n", "jobs:\n\tjvm:\n"):
            with self.subTest(bad=bad):
                with self.assertRaises(WorkflowError) as ctx:
                    validate_workflow(bad)
                self.assertIsInstance(ctx.exception.code, str)
                self.assertTrue(ctx.exception.code)
        # Mutations must also be rejected independently of parser crashes:
        for name, (mutated, expected_code) in build_mutations(base).items():
            with self.subTest(code_type=name):
                with self.assertRaises(WorkflowError) as ctx:
                    validate_workflow(mutated)
                self.assertEqual(ctx.exception.code, expected_code)


if __name__ == "__main__":
    unittest.main()
