"""Q3 portable upgrade rehearsal. Only pinned local packages and synthetic profiles."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / "dist/LumaDownloader-0.1.0-win64-portable.zip"
RC = ROOT / "build/win020-rc2/LumaDownloader-0.2.0-win64-portable.zip"
DIGESTS = {
    OLD: "eee96a85cd9fa77fe6bf2d93d12360c025e9ff5026f343148cbb47f65e02312d",
    RC: "0db2a9fc47d1c7e04adf9908086a5dd6a03e736bec955416fff43268fc750949",
}


def profile(mode, home, data, save, url, report):
    from unittest.mock import patch
    from PySide6.QtCore import QCoreApplication
    from link_downloader import video_queue
    from link_downloader.history import HistoryStore
    from link_downloader.settings import SettingsStore

    assert Path(video_queue.__file__).resolve().is_relative_to(home.resolve())
    app = QCoreApplication([])
    prefs = data / "settings.json"
    settings = SettingsStore(prefs)
    history = HistoryStore(data / "history.sqlite3")
    queue = video_queue.VideoQueue(data)
    assert queue.writable
    if mode == "seed":
        assert settings.set("theme", "dark")
        hid = history.record_parsed(source="video", reopen_url=None, title="升级 前")
        history.bind_task(history_id=hid, task_id="old-job")
        history.record_completed(source="video", task_id="old-job", file_path=save/"sample.mp4")
        with patch.object(video_queue.VideoQueue, "schedule"):
            for name, suffix in (("公开", ""), ("占位", "?token=fixture-only")):
                task = queue.enqueue(url=url+suffix, name=name, directory=str(save), height=None)
                assert task, queue.error
                task["status"] = "paused"
            queue.save()
    elif mode == "fault":
        before = prefs.read_bytes()
        with patch("link_downloader.settings.os.replace", side_effect=OSError("Q3 injected failure")) as fail:
            assert not settings.set("theme", "light") and fail.called
        assert prefs.read_bytes() == before and settings.get("theme") == "dark"
        assert settings.set("theme", "light") and settings.set("theme", "dark")
    assert settings.get("theme") == "dark"
    entries = history.search()
    assert len(entries) == 1 and entries[0].title == "升级 前" and len(entries[0].files) == 1
    history.close()
    assert len(queue.tasks) == 2
    assert all(t["status"] == "paused" for t in queue.tasks.values())
    assert "fixture-only" not in queue.path.read_text(encoding="utf-8")
    public, = [t for t in queue.tasks.values() if not t.get("authRequired")]
    assert public["url"] == url and public["saveDir"] == str(save)
    assert sum(bool(t.get("authRequired")) for t in queue.tasks.values()) == 1
    report.write_text(json.dumps([entries[0].history_id, public["id"], sorted(queue.tasks)]))


def rehearse(work, candidate=None, digest=None):
    import verify_portable as tools
    from zipfile import ZipFile
    target = candidate or RC
    if candidate and (not digest or target.stem == OLD.stem):
        raise ValueError("Use a distinct candidate and a verified SHA-256")
    for archive, expected in ((OLD, DIGESTS[OLD]), (target, digest if candidate else DIGESTS[RC])):
        if tools.sha256(archive) != expected:
            raise ValueError("Unexpected package " + archive.name)
        if candidate and archive == target and tools.validate_zip_members(archive):
            raise ValueError("Invalid candidate ZIP paths")
        with ZipFile(archive) as z:
            member = next(m for m in z.namelist() if m.endswith("/link_downloader/video_queue.py"))
            home = work / archive.stem
            z.extractall(home)
            assert (home/member).is_file()
    old, rc = (work / p.stem / p.stem for p in (OLD, target))
    save = work/"中文 成品"
    save.mkdir()
    source = work/"source"
    source.mkdir()
    server, thread, sample, _ = tools.start_fixture(ROOT, work)
    try:
        url = f"http://fixture.public.test:{server.server_port}/sample.mp4"
        original = save/"sample.mp4"
        original.write_bytes(b"x"*sample.stat().st_size)
        report = work/"report.json"

        def run(home, data, mode):
            env = tools.clean_env(PYTHONPATH=str(home), QT_QPA_PLATFORM="offscreen",
                                  LOCALAPPDATA=str(data), APPDATA=str(data), USERPROFILE=str(data),
                                  TEMP=str(work), TMP=str(work))
            python = sys.executable if home == ROOT else home/"runtime/python/python.exe"
            if mode == "reopen":
                args = [ROOT/"scripts/portable_checks/queue_reopen.py", mode, data, save,
                        report, "--fixture-port", str(server.server_port)]
            else:
                args = [Path(__file__).resolve(), mode, home, data, save, url, report]
            subprocess.run(tools.python_utf8(python, *args), cwd=home, env=env, check=True, timeout=35)
            return json.loads(report.read_text(encoding="utf-8"))

        expected = run(old, source, "seed")
        backup = shutil.copytree(source, work/"backup")

        def hashes(folder):
            return {p.relative_to(folder): tools.sha256(p) for p in folder.rglob("*") if p.is_file()}

        baseline = hashes(backup)
        assert baseline == hashes(source)
        paths = [("rc", rc)]
        if not candidate:
            paths.extend([("dev", ROOT), ("rollback", old)])
        for label, home in paths:
            data = shutil.copytree(backup, work/label)
            if home != old:
                assert run(home, data, "fault") == expected
            assert run(home, data, "check") == expected
            before = hashes(save)
            result = run(home, data, "reopen")
            task = result["task"]
            assert task["id"] == expected[1] and task["status"] == "completed", task.get("error")
            path = Path(task["filePath"])
            assert path.parent == save and tools.sha256(path) == tools.sha256(sample)
            assert hashes(save) == {**before, path.relative_to(save): tools.sha256(sample)}
            assert path.relative_to(save) not in before and not result["stage_leftovers"]
            assert hashes(backup) == baseline == hashes(source)
            print("PASS", label, "profile, original IDs, retry, protected files, backup", flush=True)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(3)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Requires assertions")
    if len(sys.argv) == 1 or sys.argv[1].startswith("-"):
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--candidate", type=Path, help="Test only this new upgrade path")
        parser.add_argument("--sha256", help="Expected digest from independent verification")
        args = parser.parse_args()
        if bool(args.candidate) != bool(args.sha256):
            parser.error("--candidate and --sha256 must be used together")
        with tempfile.TemporaryDirectory(dir=ROOT/".tmp", prefix="m2-") as folder:
            rehearse(Path(folder), args.candidate, args.sha256)
    else:
        mode, home, data, save, url, report = sys.argv[1:]
        profile(mode, Path(home), Path(data), Path(save), url, Path(report))
