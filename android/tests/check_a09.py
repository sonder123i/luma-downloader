"""Run the A09 offline checks (baseline A08 suites + new A09 pure-Java decoupling suites)."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[2]
mobile = root / "android/src/app/link/mobile"
tests = root / "android/tests"
jdk = Path(os.environ["JAVA_HOME"]) / "bin"

SUITES = [
    ("core", ["DirectBatch.java", "DocumentCopy.java", "ErrorMapper.java", "LinkPlanner.java",
              "RetryBudget.java", "RangeFile.java", "SegmentedRangeDownloader.java", "ServiceExit.java", "ShareParser.java", "Sources.java",
              "TaskSnapshot.java", "TransferQueue.java"],
     ["CoreChecks.java"], "app.link.mobile.CoreChecks"),
    ("batch", ["DirectBatch.java", "ShareParser.java"],
     ["BatchChecks.java"], "app.link.mobile.BatchChecks"),
    ("queue", ["TransferQueue.java"],
     ["QueueChecks.java"], "app.link.mobile.QueueChecks"),
    ("index", ["DirectBatch.java", "TaskIndex.java"],
     ["TaskIndexChecks.java"], "app.link.mobile.TaskIndexChecks"),
    ("exit", ["TransferQueue.java", "DirectBatch.java", "ServiceExit.java"],
     ["ServiceExitChecks.java"], "app.link.mobile.ServiceExitChecks"),
    ("document", ["DocumentCopy.java"],
     ["DocumentChecks.java"], "app.link.mobile.DocumentChecks"),
]

result = {"suites": [], "passed": 0, "failed": 0}
for name, sources, checks, main in SUITES:
    want = [mobile / source for source in sources] + [tests / check for check in checks]
    missing = [str(path) for path in want if not path.exists()]
    if missing:
        result["suites"].append({"suite": name, "status": "failed", "error": f"missing {missing}"})
        result["failed"] += 1
        continue
    with tempfile.TemporaryDirectory() as folder:
        compile_task = subprocess.run(
            [jdk / "javac.exe", "-encoding", "UTF-8", "-d", folder, *map(str, want)],
            capture_output=True, text=True)
        if compile_task.returncode != 0:
            result["suites"].append({"suite": name, "status": "failed", "error": compile_task.stderr[-2000:]})
            result["failed"] += 1
            continue
        run_task = subprocess.run([jdk / "java.exe", "-ea", "-cp", folder, main],
                                  capture_output=True, text=True)
        line = (run_task.stdout.strip().splitlines() or [""])[-1]
        status = "passed" if run_task.returncode == 0 else "failed"
        result["suites"].append({"suite": name, "status": status, "output": line,
                                 "error": run_task.stderr[-2000:] if status == "failed" else ""})
        result[status] += 1

print(json.dumps(result, ensure_ascii=False, indent=2))
sys.exit(0 if result["failed"] == 0 else 1)
