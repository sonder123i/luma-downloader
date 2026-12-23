"""Run the offline queue regression suite under an offscreen Qt platform."""

import os
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    all_suites = "--all" in argv
    unknown = [item for item in argv if item != "--all"]
    if unknown:
        raise SystemExit(f"Unknown arguments: {' '.join(unknown)}")

    from PySide6 import __version__ as pyside_version
    from PySide6.QtCore import qVersion

    engine = ROOT / ".tools" / "bin" / "pan-engine.exe"
    print(
        f"Python {sys.version.split()[0]} | PySide6 {pyside_version} | "
        f"Qt {qVersion()} | QT_QPA_PLATFORM={os.environ['QT_QPA_PLATFORM']}",
        flush=True,
    )
    print(
        "pan-engine.exe: "
        + ("present (real-engine restart test enabled)" if engine.is_file()
           else "absent (real-engine restart test skipped)"),
        flush=True,
    )

    names = ["tests.test_queue_regression"]
    if all_suites:
        # Discover every ``tests/test_*.py`` suite so a new provider suite is
        # picked up without editing this runner again.
        names = [
            f"tests.{path.stem}"
            for path in sorted((ROOT / "tests").glob("test_*.py"))
        ]
        print(
            "Running all discovered suites: " + ", ".join(names),
            flush=True,
        )
    else:
        print("Running queue regression suite (use --all for A/B suites too)", flush=True)

    suite = unittest.TestSuite(
        unittest.TestLoader().loadTestsFromName(name) for name in names
    )
    result = unittest.TextTestRunner(verbosity=2, stream=sys.stdout).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
