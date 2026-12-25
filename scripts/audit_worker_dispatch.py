#!/usr/bin/env python3
"""Static, read-only baseline of link_downloader.worker._run operation dispatch.

Uses only ast.parse over source read as utf-8-sig; never imports or runs worker.
Default invocation and --check both compare read-only against the frozen v1 JSON
fixture and never rewrite it. Exit codes: 0 clean, 1 drift/unresolved/error, 2 bad args.
"""

from __future__ import annotations

import argparse
from collections import Counter
import ast
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = "link_downloader/worker.py"
DEFAULT_BASELINE = "tests/fixtures/worker-dispatch-v1.json"
FUNCTION_NAME = "_run"
VERSION = 1

_SCOPE_NODES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


class AnalysisError(Exception):
    """Raised when _run structure cannot be recognized statically."""


def _is_operation_subscript(node) -> bool:
    return (
        isinstance(node, ast.Subscript)
        and isinstance(node.value, ast.Name)
        and node.value.id == "request"
        and isinstance(node.slice, ast.Constant)
        and node.slice.value == "operation"
    )


def _is_operation_ref(node, names: set[str]) -> bool:
    return (isinstance(node, ast.Name) and node.id in names) or _is_operation_subscript(node)


def _refs_operation(node, names: set[str]) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and sub.id in names and isinstance(sub.ctx, ast.Load):
            return True
        if _is_operation_subscript(sub):
            return True
    return False


def _refs_request(node) -> bool:
    return any(isinstance(sub, ast.Name) and sub.id == "request" for sub in ast.walk(node))


def _literal_strings(node) -> list[str] | None:
    if isinstance(node, ast.Constant):
        return [node.value] if isinstance(node.value, str) else None
    if isinstance(node, (ast.Tuple, ast.Set, ast.List)):
        out = []
        for elt in node.elts:
            if not (isinstance(elt, ast.Constant) and isinstance(elt.value, str)):
                return None
            out.append(elt.value)
        return out
    return None


def _match_operation_test(test, names: set[str]) -> list[str] | None:
    """Return matched string literals, or None when not statically resolvable."""
    if not _refs_operation(test, names):
        return None
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or):
        merged = []
        for value in test.values:
            part = _match_operation_test(value, names)
            if part is None:
                return None
            merged.extend(part)
        return merged
    if isinstance(test, ast.Compare) and len(test.ops) == 1:
        op = test.ops[0]
        left, right = test.left, test.comparators[0]
        if isinstance(op, ast.Eq):
            if _is_operation_ref(left, names) and isinstance(right, ast.Constant) and isinstance(right.value, str):
                return [right.value]
            if _is_operation_ref(right, names) and isinstance(left, ast.Constant) and isinstance(left.value, str):
                return [left.value]
        elif isinstance(op, ast.In):
            if _is_operation_ref(left, names):
                values = _literal_strings(right)
                if values is not None:
                    return values
    return None


def _walk_no_nested(node):
    """Walk node without descending into nested functions/classes bodies."""
    yield node
    if isinstance(node, _SCOPE_NODES):
        return
    for child in ast.iter_child_nodes(node):
        yield from _walk_no_nested(child)


def _dotted_name(node) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _dotted_name(node.value)
        return f"{parent}.{node.attr}" if parent else None
    return None


def _static_calls(statements) -> list[str]:
    calls = set()
    for st in statements:
        for sub in _walk_no_nested(st):
            if isinstance(sub, ast.Call):
                name = _dotted_name(sub.func)
                if name:
                    calls.add(name)
    return sorted(calls)


def _group_details(body, rel_path: str, names: set[str]):
    inner_ifs = []
    for st in body:
        for sub in _walk_no_nested(st):
            if isinstance(sub, ast.If):
                inner_ifs.append(sub)
    inner_ifs.sort(key=lambda n: (n.lineno, n.col_offset))

    sub_branches = []
    options = set()
    unresolved = []
    for node in inner_ifs:
        if _refs_operation(node.test, names):
            matched = _match_operation_test(node.test, names)
            if matched is None:
                unresolved.append({
                    "path": rel_path,
                    "line": node.lineno,
                    "kind": "group_branch",
                    "detail": "group-internal operation condition is not literal equality/membership",
                })
            else:
                sub_branches.append({
                    "operations": sorted(set(matched)),
                    "has_orelse": bool(node.orelse),
                })
        elif _refs_request(node.test):
            options.add(ast.unparse(node.test))
    return sub_branches, sorted(options), unresolved


def _operation_binding_names(fn) -> set[str]:
    names = set()
    for st in fn.body:
        if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
            if _is_operation_subscript(st.value):
                names.add(st.targets[0].id)
    return names


def _summary_for_default(mode: str, rejects_unknown: bool) -> str:
    if mode == "explicit_else":
        return "显式 else 分支直接拒绝未知 operation" if rejects_unknown else "显式 else 分支作为兜底处理路径"
    if mode == "fallthrough":
        return "未匹配顶层分支后顺序落入末尾默认路径，无显式未知 operation 拒绝" if not rejects_unknown else "末尾默认路径含无条件 raise 拒绝未知值"
    return "无独立默认路径（无剩余末尾语句或显式 else）"


def analyze(source_text: str, rel_path: str = DEFAULT_SOURCE) -> dict:
    """Analyze _run source text; return JSON-stable document plus line diagnostics."""
    rel_path = Path(rel_path).as_posix() if not Path(rel_path).is_absolute() else Path(rel_path).name
    tree = ast.parse(source_text)
    targets = [
        n for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name == FUNCTION_NAME
    ]
    if len(targets) != 1:
        raise AnalysisError(f"expected exactly 1 module-level {FUNCTION_NAME}(...), found {len(targets)}")

    fn = targets[0]
    names = _operation_binding_names(fn)
    if not names:
        raise AnalysisError("operation = request[\"operation\"] binding not found in _run")

    entries = []
    entry_lines = []
    unresolved = []
    explicit_default = []
    last_dispatch_idx = None

    for idx, st in enumerate(fn.body):
        if not (isinstance(st, ast.If) and _refs_operation(st.test, names)):
            continue
        last_dispatch_idx = idx
        link = st
        while True:
            matched = _match_operation_test(link.test, names)
            if matched is None:
                unresolved.append({
                    "path": rel_path,
                    "line": link.lineno,
                    "kind": "top_dispatch",
                    "detail": "top-level operation condition is not statically resolvable to string literals",
                })
            else:
                sub_branches, options, inner_unresolved = _group_details(link.body, rel_path, names)
                unresolved.extend(inner_unresolved)
                entries.append({
                    "operations": sorted(set(matched)),
                    "calls": _static_calls(link.body),
                    "sub_branches": sub_branches,
                    "options": options,
                })
                entry_lines.append(link.lineno)

            orelse = link.orelse
            if len(orelse) == 1 and isinstance(orelse[0], ast.If) and _refs_operation(orelse[0].test, names):
                link = orelse[0]
                continue
            if orelse:
                explicit_default.extend(orelse)
            break

    prelude_end = (last_dispatch_idx + 1) if last_dispatch_idx is not None else 0
    prelude_stmts = [
        st for st in fn.body[:prelude_end]
        if not (isinstance(st, ast.If) and _refs_operation(st.test, names))
    ]
    prelude_calls = _static_calls(prelude_stmts)

    tail = fn.body[prelude_end:]
    default_stmts = explicit_default + tail
    if explicit_default:
        mode = "explicit_else"
    elif tail:
        mode = "fallthrough"
    else:
        mode = "none"
    rejects_unknown = any(isinstance(s, ast.Raise) for s in default_stmts)
    default_doc = {
        "mode": mode,
        "rejects_unknown": rejects_unknown,
        "calls": _static_calls(default_stmts),
        "summary": _summary_for_default(mode, rejects_unknown),
    }

    op_counts = Counter(op for e in entries for op in e["operations"])
    duplicates = []
    for op in sorted(op for op, cnt in op_counts.items() if cnt > 1):
        lines = sorted(line for e, line in zip(entries, entry_lines) if op in e["operations"])
        duplicates.append({"operation": op, "path": rel_path, "lines": lines})

    document = {
        "version": VERSION,
        "source": rel_path,
        "function": FUNCTION_NAME,
        "entries": entries,
        "prelude_calls": prelude_calls,
        "default": default_doc,
    }
    locations = {
        "function": [fn.lineno, fn.end_lineno],
        "entry_lines": entry_lines,
        "default_lines": ([tail[0].lineno, tail[-1].end_lineno] if tail else []),
    }
    return {
        "document": document,
        "unresolved": unresolved,
        "duplicates": duplicates,
        "locations": locations,
    }


def _fmt_groups(groups) -> str:
    return json.dumps([list(g) for g in groups], ensure_ascii=False)


def _list_delta(actual, expected) -> str:
    a, b = set(actual), set(expected)
    missing = sorted(b - a)
    extra = sorted(a - b)
    parts = []
    if missing:
        parts.append(f"missing={json.dumps(missing, ensure_ascii=False)}")
    if extra:
        parts.append(f"extra={json.dumps(extra, ensure_ascii=False)}")
    return " ".join(parts) if parts else "changed"


def compare_documents(document: dict, baseline: dict, unresolved=None, duplicates=None) -> list[str]:
    """Compare current document with frozen baseline; return list of issues."""
    unresolved = unresolved or []
    duplicates = duplicates or []
    issues = []

    if not isinstance(baseline, dict) or baseline.get("version") != VERSION or not isinstance(baseline.get("entries"), list):
        return ["baseline schema invalid (基线格式无效): expected version 1 with entries list"]
    if document.get("version") != baseline.get("version") or document.get("function") != baseline.get("function"):
        issues.append("branch difference (分支差异): version or target function changed")

    base_entries = baseline["entries"]
    cur_entries = document["entries"]
    base_groups = [tuple(sorted(e.get("operations", []))) for e in base_entries]
    cur_groups = [tuple(sorted(e.get("operations", []))) for e in cur_entries]
    base_counter, cur_counter = Counter(base_groups), Counter(cur_groups)

    base_ops = {op for g in base_groups for op in g}
    cur_ops = {op for g in cur_groups for op in g}
    missing_ops, extra_ops = sorted(base_ops - cur_ops), sorted(cur_ops - base_ops)
    if missing_ops:
        issues.append(f"missing operations (缺失动作): {json.dumps(missing_ops, ensure_ascii=False)}")
    if extra_ops:
        issues.append(f"extra operations (多余动作): {json.dumps(extra_ops, ensure_ascii=False)}")
    missing_groups = sorted((base_counter - cur_counter).elements())
    extra_groups = sorted((cur_counter - base_counter).elements())
    if missing_groups:
        issues.append(f"missing entries (缺失分组): {_fmt_groups(missing_groups)}")
    if extra_groups:
        issues.append(f"extra entries (多余分组): {_fmt_groups(extra_groups)}")

    if base_groups != cur_groups and base_groups and cur_groups:
        pos = next(
            (i for i, (b, c) in enumerate(zip(base_groups, cur_groups)) if b != c),
            min(len(base_groups), len(cur_groups)),
        )
        b_at = list(base_groups[pos]) if pos < len(base_groups) else None
        c_at = list(cur_groups[pos]) if pos < len(cur_groups) else None
        issues.append(
            f"entry order changed (入口顺序差异): first group index {pos}, "
            f"expected={b_at} actual={c_at}"
        )

    base_map = {}
    for e, key in zip(base_entries, base_groups):
        base_map.setdefault(key, e)
    cur_map = {}
    for e, key in zip(cur_entries, cur_groups):
        cur_map.setdefault(key, e)
    for key in sorted(set(base_map) & set(cur_map)):
        b, c = base_map[key], cur_map[key]
        label = _fmt_groups([key])
        for field in ("calls", "options"):
            if b.get(field) != c.get(field):
                issues.append(
                    f"branch difference (分支差异) group={label} field={field}: {_list_delta(c.get(field, []), b.get(field, []))}"
                )
        if b.get("sub_branches") != c.get("sub_branches"):
            issues.append(
                f"branch difference (分支差异) group={label} field=sub_branches: "
                f"expected={json.dumps(b.get('sub_branches'), ensure_ascii=False)} "
                f"actual={json.dumps(c.get('sub_branches'), ensure_ascii=False)}"
            )

    if "prelude_calls" in baseline and document.get("prelude_calls") != baseline.get("prelude_calls"):
        issues.append(
            f"branch difference (分支差异) field=prelude_calls: {_list_delta(document.get('prelude_calls', []), baseline.get('prelude_calls', []))}"
        )

    b_def = baseline.get("default") or {}
    c_def = document.get("default") or {}
    default_diff = []
    for field in ("mode", "rejects_unknown"):
        if b_def.get(field) != c_def.get(field):
            default_diff.append(f"{field}: expected={b_def.get(field)!r} actual={c_def.get(field)!r}")
    if b_def.get("calls") != c_def.get("calls"):
        default_diff.append(f"calls: {_list_delta(c_def.get('calls', []), b_def.get('calls', []))}")
    if default_diff:
        issues.append("default branch difference (默认分支差异): " + "; ".join(default_diff))

    for item in unresolved:
        issues.append(
            f"unresolved dispatch condition (未识别/未解析动态分派): {item['path']}:{item['line']} ({item['kind']}) {item['detail']}"
        )
    for item in duplicates:
        issues.append(
            f"duplicate top-level operation entry (重复入口): {item['operation']} at {item['path']}:{item['lines']}"
        )
    return issues


def _resolve_under_root(raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else ROOT / p


def _display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return path.name


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="audit_worker_dispatch.py", description="Read-only AST baseline check for worker._run dispatch.")
    parser.add_argument("--check", action="store_true", help="read-only check against frozen baseline (default; never writes)")
    parser.add_argument("--source", default=DEFAULT_SOURCE, help="worker.py path (default: link_downloader/worker.py)")
    parser.add_argument("--baseline", default=DEFAULT_BASELINE, help="v1 fixture path (read-only)")
    args = parser.parse_args(argv)

    source_path = _resolve_under_root(args.source)
    baseline_path = _resolve_under_root(args.baseline)
    rel_path = _display_path(source_path)

    try:
        source_text = source_path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        print(f"source read error (源码读取失败): {rel_path}: {type(exc).__name__}", file=sys.stderr)
        return 1

    try:
        result = analyze(source_text, rel_path)
    except (SyntaxError, AnalysisError, ValueError) as exc:
        line = getattr(exc, "lineno", None)
        suffix = f" line {line}" if line else ""
        print(f"syntax/analysis error (语法或结构错误): {type(exc).__name__}{suffix}: {exc if not isinstance(exc, SyntaxError) else exc.msg}", file=sys.stderr)
        return 1

    try:
        baseline = json.loads(baseline_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(f"baseline read error (基线读取失败): {_display_path(baseline_path)}: {type(exc).__name__}", file=sys.stderr)
        return 1

    doc = result["document"]
    all_ops = sorted({op for e in doc["entries"] for op in e["operations"]})
    loc = result["locations"]
    issues = compare_documents(doc, baseline, result["unresolved"], result["duplicates"])

    print(f"source={rel_path} function={FUNCTION_NAME} lines={loc['function'][0]}-{loc['function'][1]}")
    print(f"entry_lines={loc['entry_lines']} default_lines={loc['default_lines']}")
    print(
        f"groups={len(doc['entries'])} unique_operations={len(all_ops)} "
        f"baseline_groups={len(baseline.get('entries', [])) if isinstance(baseline, dict) else 'invalid'} "
        f"unresolved={len(result['unresolved'])} duplicates={len(result['duplicates'])}"
    )
    if issues:
        for issue in issues:
            print(f"- {issue}")
        print(f"RESULT: FAIL ({len(issues)} issue(s), exit 1)")
        return 1
    print("RESULT: OK (0 differences, read-only, exit 0)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
