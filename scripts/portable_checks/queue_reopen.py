"""Exercise the bundled video queue across processes.

Modes:
* ``download`` -- enqueue one local HTTP fixture, run the real worker subprocess,
  wait for completion and report the recorded task and file.
* ``reopen``   -- load the existing task file, let ``VideoQueue`` convert an
  interrupted ``running`` record to ``paused``, then retry it and wait again.

Every path is passed in explicitly; nothing outside ``--data-dir`` and
``--save-dir`` is written.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from PySide6.QtCore import QCoreApplication

from link_downloader.video_queue import VideoQueue

TERMINAL = {"completed", "failed", "cancelled", "paused"}


def wait(app, queue, task_id, timeout):
    deadline = time.monotonic() + timeout
    task = queue.tasks.get(task_id)
    while time.monotonic() < deadline:
        app.processEvents()
        task = queue.tasks.get(task_id)
        if task and task.get("status") in TERMINAL:
            break
        time.sleep(0.05)
    app.processEvents()
    return queue.tasks.get(task_id)


def snapshot(queue):
    return {
        task_id: {
            "status": task.get("status"),
            "phase": task.get("phase", ""),
            "percent": task.get("percent"),
            "filePath": task.get("filePath"),
            "error": task.get("error", ""),
            "url": task.get("url"),
        }
        for task_id, task in queue.tasks.items()
    }


def _make_fixture_worker(port):
    from link_downloader.download_job import DownloadJob

    worker = DownloadJob()
    shim = (
        "import runpy, socket; "
        "from link_downloader import web_media; "
        "real = web_media.resolve_public_host; "
        f"web_media.resolve_public_host = lambda h, p: [(socket.AF_INET, ('127.0.0.1', {int(port)}))] "
        "if h == 'fixture.public.test' else real(h, p); "
        "runpy.run_module('link_downloader.worker', run_name='__main__')"
    )
    worker.process.setArguments(["-c", shim])
    return worker


def main(argv):
    mode = argv[1]
    data_dir = Path(argv[2]).resolve()
    save_dir = Path(argv[3]).resolve()
    report_path = Path(argv[4]).resolve()
    args = argv[5:]
    fixture_port = None
    if "--fixture-port" in args:
        idx = args.index("--fixture-port")
        fixture_port = int(args[idx + 1])
        args = args[:idx] + args[idx + 2:]
    url = args[0] if args else ""

    app = QCoreApplication.instance() or QCoreApplication([])
    worker = _make_fixture_worker(fixture_port) if fixture_port is not None else None
    queue = VideoQueue(data_dir, worker=worker)
    report = {
        "mode": mode,
        "data_dir": str(data_dir),
        "save_dir": str(save_dir),
        "writable": queue.writable,
        "error": queue.error,
        "before": snapshot(queue),
    }

    if mode == "download":
        task = queue.enqueue(url=url, name="portable fixture", directory=str(save_dir),
                             height=None)
        report["enqueued"] = bool(task)
        task = wait(app, queue, task["id"], 180) if task else {}
    elif mode == "reopen":
        paused = [task for task in queue.tasks.values() if task.get("status") == "paused"]
        report["paused_after_load"] = len(paused)
        if paused:
            queue.retry(paused[0]["id"])
            task = wait(app, queue, paused[0]["id"], 180)
        else:
            task = {}
    else:
        raise SystemExit(f"unknown mode: {mode}")

    report["task"] = task or {}
    report["after"] = snapshot(queue)
    report["stage_leftovers"] = sorted(
        path.name for path in save_dir.iterdir() if path.name.startswith(".link-download-")
    ) if save_dir.is_dir() else []
    report["saved_files"] = sorted(
        path.name for path in save_dir.iterdir()
    ) if save_dir.is_dir() else []
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
