"""Static Windows test module inventory. Never import or execute test modules."""
import argparse
import json
from pathlib import Path

if __package__:
    from . import gate
else:
    import gate

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "docs/plans/engineering-audit/windows-test-inventory.json"


def inventory(root=ROOT):
    files = {p.relative_to(root).as_posix() for p in (root / "tests").rglob("test_*.py")}
    suites = {}
    for key in ("ci", "release", *gate.strict_suites()):
        paths = [gate.module_relative_path(module).as_posix()
                 for group in gate.build_plan(key) for module in group.modules]
        if not paths or len(set(paths)) != len(paths):
            raise ValueError(f"Empty or duplicate suite: {key}")
        if missing := set(paths) - files:
            raise ValueError(f"Missing {key} modules: {sorted(missing)}")
        suites[key] = sorted(paths)
    # The legacy workflow groups are checked independently by tests/test_gate.py.
    workflow = (root / ".github/workflows/ci.yml").read_text(encoding="utf8").splitlines()
    steps = [line.strip() for line in workflow]
    expected = ["run: python -B scripts/windows_test_inventory.py --check",
                "run: python -B scripts/fetch_engines.py --media-cache",
                *(f"run: python -B scripts/gate.py --suite {s}" for s in gate.strict_suites())]
    for step in expected:
        if steps.count(step) != 1:
            raise ValueError(f"Missing or duplicate CI step: {step}")
    if steps.index(expected[1]) > steps.index("run: python -B scripts/gate.py --suite media"):
        raise ValueError("Media cache must precede media suite")
    ci = set(suites["ci"]).union(*(suites[s] for s in gate.strict_suites()))
    release = set(suites["release"])
    return {
        "scope": "tests/**/test_*.py, direct Windows unittest module membership only",
        "counts": {"modules": len(files), "ci": len(ci), "release": len(release),
                   "neither": len(files - ci - release)},
        "groups": suites,
        "neither": sorted(files - ci - release),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    try:
        data = inventory()
        print(json.dumps(data["counts"]))
        report = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        if args.write:
            REPORT.write_text(report, encoding="utf8", newline="\n")
        elif args.check and (not REPORT.is_file() or REPORT.read_text(encoding="utf8") != report):
            print("Inventory drift. Review suite membership and regenerate with --write.")
            return 1
    except (OSError, ValueError) as exc:
        print(f"Inventory failed: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
