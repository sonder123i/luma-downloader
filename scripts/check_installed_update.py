"""Run only inside a disposable hosted Windows runner with the installed interpreter."""

import hashlib
import os
from pathlib import Path
import sys


def main():
    root = Path(sys.argv[1]).resolve()
    if (os.getenv("GITHUB_ACTIONS") != "true"
            or root != Path(os.environ["RUNNER_TEMP"]).resolve() / "LumaUpgrade"
            or Path(sys.executable).resolve() != root / "runtime/python/python.exe"
            or not (root / "luma-install.ini").is_file()):
        raise RuntimeError("Expected a disposable runner installation")
    sys.path.insert(0, str(root))
    from link_downloader.next_ui import updater_bridge

    assert Path(updater_bridge.__file__).resolve().is_relative_to(root)
    bridge = updater_bridge.UpdaterBridge()
    print("Installed", bridge.currentVersion, flush=True)
    offered = bridge.check_now_sync()
    print("Channel check", bridge.status, bridge.version, flush=True)
    if sys.argv[2] == "after":
        assert bridge.currentVersion == "0.2.1" and not offered and bridge.status == "up_to_date"
        return
    assert sys.argv[2] == "before" and bridge.currentVersion == "0.1.0"
    assert offered and bridge.version == "0.2.1"
    if not bridge.download_now_sync() or not bridge.canInstall:
        raise RuntimeError(bridge.message)
    with bridge._downloaded_path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != bridge._info.sha256:
        raise RuntimeError("Unexpected installer")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as output:
        print(f"digest={digest}", file=output)
    print("Verified downloaded installer", digest, flush=True)
    if not bridge.installUpdate():
        raise RuntimeError(bridge.message)
    print("Launched in-place update", flush=True)


if __name__ == "__main__":
    main()
