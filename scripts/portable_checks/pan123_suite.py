"""Run tests/test_pan123.py against the application unpacked from the ZIP.

Invoked with the bundle's interpreter and the bundle root as cwd:

    runtime\\python\\python.exe scripts\\portable_checks\\pan123_suite.py \\
        <bundle-root> <test-staging-dir> <report-json>

The staging directory holds a copy of ``tests/test_pan123.py`` (the bundle
deliberately ships no tests) plus ``.tmp`` for scratch files and a junction
``.tools`` pointing at the bundle's own engines.  Nothing is written inside the
bundle, and ``link_downloader`` resolves to the bundle root supplied through
``PYTHONPATH``, never to the checkout.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path


def main(argv):
    root = Path(argv[1]).resolve()
    stage = Path(argv[2]).resolve()
    report_path = Path(argv[3]).resolve()

    import link_downloader

    app_file = Path(link_downloader.__file__).resolve()
    inside = True
    try:
        app_file.relative_to(root)
    except ValueError:
        inside = False

    test_file = stage / "tests" / "test_pan123.py"
    spec = importlib.util.spec_from_file_location("test_pan123_bundled", test_file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)

    suite = unittest.TestLoader().loadTestsFromModule(module)
    result = unittest.TextTestRunner(verbosity=2, stream=sys.stdout).run(suite)

    engine = (stage / ".tools" / "bin" / "pan-engine.exe").resolve()
    engine_inside = True
    try:
        engine.relative_to(root)
    except ValueError:
        engine_inside = False

    report = {
        "app_file": str(app_file),
        "app_inside_bundle": inside,
        "engine_resolved": str(engine),
        "engine_inside_bundle": engine_inside,
        "python": sys.version.split()[0],
        "tests_run": result.testsRun,
        "failures": [str(test) for test, _ in result.failures],
        "errors": [str(test) for test, _ in result.errors],
        "skipped": [str(test) for test, _ in result.skipped],
        "successful": result.wasSuccessful(),
        "engine": str(stage / ".tools" / "bin" / "pan-engine.exe"),
    }
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))
    return 0 if result.wasSuccessful() and inside and engine_inside else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
