"""Opt-in Linux storage checks. Run only in a private mount namespace."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from contextlib import contextmanager

from link_downloader import queue_publish
from link_downloader.downloads.context import OpToken, TaskContext
from link_downloader.downloads.errors import DownloadError
from link_downloader.downloads.models import DownloadRequest, make_plan
from link_downloader.downloads.native_engine import NativeEngine
from link_downloader.downloads.persist import atomic_write_json
from link_downloader.downloads.ratelimit import DualPacer, TokenBucket
from link_downloader.downloads.transport import loopback_test_resolver
from tests.download_helpers import SyntheticConfig, SyntheticHTTPServer

M = 1024 ** 2


def command(*args):
    return subprocess.run(args, check=True, timeout=10, capture_output=True).stdout


@contextmanager
def mounted(folder, *options):
    command("mount", *options, folder)
    try:
        assert folder.is_mount() and shutil.disk_usage(folder).total <= 40*M
        yield
    finally:
        command("umount", folder)


def transfer(out, srv, binding, progress):
    req = DownloadRequest("fixture", srv.url, str(out), "sample.bin", size=8*M,
                          etag='"fixture-etag-v1"', range_supported=True,
                          expected_sha256=srv.state.expected_sha256)
    ctx = TaskContext(req.task_id, 1, binding, DualPacer(TokenBucket(), TokenBucket()),
                      OpToken(), progress, auto_retries=0)
    plan = make_plan(req, req.size, True, req.etag)
    return NativeEngine(resolver=loopback_test_resolver).run(req, plan, ctx)


def check(out, srv):
    assert srv.state.requests[-1]["range"] == "bytes=2097152-"
    assert sorted(p.name for p in out.iterdir()) == ["sample (2).bin", "sample.bin"]
    assert (out / "sample.bin").read_bytes() == b"original"
    assert hashlib.sha256((out / "sample (2).bin").read_bytes()).hexdigest() == srv.state.expected_sha256


def full(out):
    with mounted(out, "-t", "tmpfs", "-o", "size=16m", "tmpfs"):
        (out / "sample.bin").write_bytes(b"original")
        pad = out / "pad"
        binding = queue_publish.new_binding()
        with SyntheticHTTPServer(SyntheticConfig(size=8*M, per_conn_rate_bps=4*M, filename="sample.bin")) as srv:
            pad.write_bytes(bytes(shutil.disk_usage(out).free))
            assert transfer(out, srv, binding, lambda p: None).error_code == "disk_full"
            assert not (out / (binding["name"] + ".owner")).exists(), "orphan blocks retry"
            pad.write_bytes(bytes(10*M))
            try:
                transfer(out, srv, binding, lambda p: None)
            except DownloadError as exc:
                assert exc.code == "disk_full" and not srv.state.requests
            else:
                raise AssertionError("preflight")
            pad.unlink()

            def fill(p):
                if p.downloaded_bytes >= 3*M and not pad.exists():
                    pad.write_bytes(bytes(10*M))
            result = transfer(out, srv, binding, fill)
            print("full", result.status, result.error_code, shutil.disk_usage(out).free)
            assert result.error_code == "disk_full" and not (out / "sample (2).bin").exists()
            pad.unlink()
            print("saved", json.loads((out / binding["name"] / "segments.json").read_text())["offset"])
            result = transfer(out, srv, binding, lambda p: None)
            print("retry", result.status, result.error_code, srv.state.requests[-1]["range"])
            assert result.status == "completed"
            check(out, srv)


def short(out):
    with mounted(out, "-t", "tmpfs", "-o", "size=1m", "tmpfs"):
        path = out / "tasks.json"
        atomic_write_json(path, {"old": 1})
        original = path.read_bytes()
        (out / "pad").write_bytes(bytes(shutil.disk_usage(out).free - 4096))
        try:
            atomic_write_json(path, {"new": "a" * 8192})
        except OSError as exc:
            assert exc.errno == 28
        assert path.read_bytes() == original, "partial JSON replaced old snapshot"
        assert not list(out.glob("*.tmp"))


def crash(volume):
    disk = volume.parent / "source.img"
    copy = volume.parent / "interrupted.img"
    out = volume / "downloads"
    with disk.open("xb") as f:
        f.truncate(32*M)
    command("mkfs.ext4", "-q", disk)
    binding = queue_publish.new_binding()
    with SyntheticHTTPServer(SyntheticConfig(size=8*M, per_conn_rate_bps=4*M, filename="sample.bin")) as srv:
        with mounted(volume, "-o", "loop", disk):
            out.mkdir()
            (out / "sample.bin").write_bytes(b"original")
            command("sync", "-f", out)
            # Make a crash image without clean unmount or flushing the writer's cache.
            def cut(p):
                if p.downloaded_bytes >= 3*M:
                    shutil.copyfile(disk, copy)
                    raise SystemExit(73)
            try:
                transfer(out, srv, binding, cut)
            except SystemExit as exc:
                assert exc.code == 73
            assert copy.exists()
        assert b"needs_recovery" in command("dumpe2fs", "-h", copy)
        with mounted(volume, "-o", "loop", copy):
            print("saved", json.loads((out / binding["name"] / "segments.json").read_text())["offset"])
            result = transfer(out, srv, binding, lambda p: None)
            print("replay", result.status, result.error_code, srv.state.requests[-1]["range"])
            assert result.status == "completed"
            check(out, srv)


if __name__ == "__main__":
    import sys
    assert os.readlink("/proc/self/ns/mnt") != os.readlink("/proc/1/ns/mnt")
    for name in sys.argv[1:]:
        with tempfile.TemporaryDirectory(prefix="luma-m1-", dir="/tmp") as td:
            out = Path(td) / "out"
            out.mkdir()
            {"short": short, "full": full, "crash": crash}[name](out)
            print(name, "ok")
