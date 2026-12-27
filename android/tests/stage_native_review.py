from pathlib import Path
import hashlib, json, zipfile, tempfile, shutil

ANDROID = Path(__file__).resolve().parents[1]


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare():
    plan = json.loads((ANDROID / "licenses/source-release-plan.json").read_text("utf8"))
    lock = json.loads((ANDROID / "licenses/native-sources.json").read_text("utf8"))
    root = ANDROID.parent / "build" / ("android-" + plan["app_version"])
    files = {}
    for name, entry in sorted(lock.items()):
        if Path(name).name != name or ":" in name or "/" in name or "\\" in name:
            raise ValueError("Invalid archive name")
        files["native-review/" + name] = (root / "native-review" / name, entry["sha256"])
    if len(files) != plan["archive_count"] or sum(p.stat().st_size for p, _ in files.values()) != plan["archive_total_bytes"]:
        raise ValueError("Source count or total bytes differ from release plan")
    for name in ("licenses/native-sources.json", "licenses/source-release-plan.json",
                 "native-runtime/manifest.json", "native-runtime/upstream-manifest.json",
                 "native-runtime/rebuild.py", "native-runtime/modules.json",
                 "tests/check_native_sources.py", "tests/check_compact.py", "engine/prepare.py"):
        source = ANDROID / name
        files["android/" + name] = (source, hashlib.sha256(source.read_bytes()).hexdigest())
    for source in [ANDROID / "native-runtime/linux-evidence.json", *sorted((ANDROID / "native-runtime/linux").iterdir())]:
        if source.is_file() and source.suffix in {".json", ".sh", ".txt", ".md", ".py"}:
            files["android/" + source.relative_to(ANDROID).as_posix()] = (source, hashlib.sha256(source.read_bytes()).hexdigest())
    dest = root / "source-staging"
    dest.mkdir(exist_ok=True)
    # No network or plan mutation. This is evidence, not proof of binary provenance.
    with tempfile.TemporaryDirectory(dir=dest) as td:
        tmp = Path(td) / "review.zip"
        with zipfile.ZipFile(tmp, "w") as out:
            for name, (path, _) in files.items():
                with path.open("rb") as src, out.open(zipfile.ZipInfo(name), "w") as target:
                    shutil.copyfileobj(src, target, 1024 * 1024)
        with zipfile.ZipFile(tmp) as check:
            if check.namelist() != list(files):
                raise ValueError("Archive inventory mismatch")
            for name, (_, expected) in files.items():
                with check.open(name) as stream:
                    if digest(stream) != expected:
                        raise ValueError("SHA-256 mismatch: " + name)
        with tmp.open("rb") as stream:
            sha = digest(stream)
        target = dest / ("native-source-review-" + sha[:16] + ".zip")
        if target.exists():
            with target.open("rb") as stream:
                if digest(stream) != sha:
                    raise ValueError("Existing staged file differs")
        else:
            tmp.rename(target)
        print(target.name, sha, "verified", len(files), "files, internal only")


if __name__ == "__main__":
    prepare()
