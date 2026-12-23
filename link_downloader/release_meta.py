"""Read-only Windows source preflight. Run with python -B -m link_downloader.release_meta."""

from hashlib import file_digest, sha256
from importlib import metadata
import json
from pathlib import Path
import subprocess
import sys
import tomllib
from zipfile import BadZipFile, ZipFile

from .brand import CHANNEL, PRODUCT, RELEASE_LABEL, VERSION

# Exact bytes of the source inputs reviewed for this preview. Never refresh on check.
INPUTS = {
    "pyproject.toml": "3387d82f6ece467ec35628070e096f92907bb5f210a0eda81c5f7a36766a79c6",
    "uv.lock": "1a3de531df267f8cb2cd16ecf150b586dd15bceb0affc37bb7d701942e641a2d",
    "engines.lock.json": "7490a3ce98e6bda284c13ed16b110d4ff72187d85d66bb824a9a9a8654a32c46",
}


def _hash(stream):
    return file_digest(stream, "sha256").hexdigest()


def read_locks(root):
    """Read the pinned source inputs; return (hashes, trusted texts, errors).

    A file whose bytes differ from the reviewed digest is reported and never
    parsed, so filenames or distribution names from a changed lock are not
    followed.
    """
    root = Path(root)
    hashes = {}
    trusted = {}
    errors = []
    for name, expected in INPUTS.items():
        try:
            data = (root / name).read_bytes()
        except OSError:
            errors.append(f"{name}:missing_or_unreadable")
            continue
        hashes[name] = sha256(data).hexdigest()
        if hashes[name] != expected:
            errors.append(f"{name}:sha256")
            continue  # Never follow filenames or distribution names from a changed lock.
        trusted[name] = data.decode("utf-8")
    return hashes, trusted, errors


def lock_version_errors(trusted):
    """Project version consistency for the trusted pyproject/uv lock texts."""
    errors = []
    if "pyproject.toml" in trusted:
        if tomllib.loads(trusted["pyproject.toml"])["project"]["version"] != VERSION:
            errors.append("pyproject.toml:version")
    if "uv.lock" in trusted:
        for package in tomllib.loads(trusted["uv.lock"])["package"]:
            if package["name"] == "link-download-desktop" and package["version"] != VERSION:
                errors.append("uv.lock:version")
    return errors


def locked_dependencies(uv_text):
    """Third-party (name, version) pairs that apply to this Windows CPython."""
    result = []
    for package in tomllib.loads(uv_text)["package"]:
        name, version = package["name"], package["version"]
        if name == "link-download-desktop":
            continue
        if name == "brotlicffi":  # This lock selects it only outside CPython.
            continue
        result.append((name, version))
    return result


def _normalise_name(name):
    return name.lower().replace("_", "-")


def installed_versions(site_packages):
    """Installed distribution versions inside the selected site-packages only."""
    found = {}
    for distribution in metadata.distributions(path=[str(site_packages)]):
        name = distribution.metadata["Name"]
        if name:
            found[_normalise_name(name)] = distribution.version
    return found


def dependency_report(locked, installed):
    """Compare locked (name, version) pairs against a selected environment."""
    report = {}
    errors = []
    for name, version in locked:
        actual = installed.get(_normalise_name(name))
        report[name] = {"locked": version, "installed": actual}
        if actual != version:
            errors.append(f"{name}:version" if actual else f"{name}:missing")
    return report, errors


def verify_runtime(python_dir, expected_version):
    """Check the selected runtime directory, not the interpreter running this check."""
    python_dir = Path(python_dir)
    info = {"version": expected_version, "build": python_dir.name, "actual": None}
    errors = []
    executable = python_dir / "python.exe"
    if not executable.is_file():
        errors.append("python:missing_executable")
    if (python_dir / "pyvenv.cfg").exists():
        errors.append("python:pyvenv.cfg")
    if not (python_dir / "pythonw.exe").is_file():
        errors.append("python:missing_pythonw")
    parts = str(expected_version).split(".")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        dll = f"python{parts[0]}{parts[1]}.dll"
        if not (python_dir / dll).is_file():
            errors.append(f"python:missing_{dll}")
    else:
        errors.append("python:bad_expected_version")
    if executable.is_file():
        code = (
            "import json,sys; print(json.dumps({'implementation': sys.implementation.name, "
            "'version': '.'.join(str(p) for p in sys.version_info[:3])}))"
        )
        try:
            completed = subprocess.run(
                [str(executable), "-E", "-s", "-c", code],
                capture_output=True, text=True, encoding="utf-8", timeout=30, check=True,
            )
            data = json.loads(completed.stdout.strip().splitlines()[-1])
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            errors.append("python:unreadable")
        else:
            info["actual"] = data.get("version")
            if data.get("implementation") != "cpython":
                errors.append("python:expected_cpython")
            if info["actual"] != expected_version:
                errors.append(f"python:version_{info['actual']}")
    return info, errors


def verify_engine_files(entries, bin_dir, archive_dir):
    """Check locked archives and their members against the selected binaries.

    Returns ``(archives, tools, errors)``: archive name -> actual SHA-256,
    tool name -> actual SHA-256, and a list of ``<name>:<problem>`` codes.
    """
    bin_dir = Path(bin_dir)
    archive_dir = Path(archive_dir)
    archives = {}
    tools = {}
    errors = []
    for entry in entries:
        name = entry["name"]
        try:
            with (archive_dir / name).open("rb") as archive:
                digest = archives[name] = _hash(archive)
                if digest != entry["sha256"]:
                    errors.append(f"{name}:sha256")
                    continue
                with ZipFile(archive) as bundle:
                    for member in entry["members"]:
                        tool = Path(member).name
                        matches = [item for item in bundle.infolist()
                                   if item.filename == member or item.filename.endswith("/" + member)]
                        if len(matches) != 1:
                            errors.append(f"{tool}:archive_member")
                            continue
                        with bundle.open(matches[0]) as source:
                            expected = _hash(source)
                        try:
                            with (bin_dir / tool).open("rb") as binary:
                                actual = _hash(binary)
                        except OSError:
                            errors.append(f"{tool}:missing_or_unreadable")
                            continue
                        tools[tool] = actual
                        if actual != expected:
                            errors.append(f"{tool}:sha256")
        except FileNotFoundError:
            errors.append(f"{name}:missing")
        except (OSError, BadZipFile, KeyError):
            errors.append(f"{name}:unreadable")
    return archives, tools, errors


def _tools(root, entries, report):
    archives, tools, errors = verify_engine_files(
        entries, root / ".tools/bin", root / ".tools/downloads"
    )
    report["archives"].update(archives)
    report["tools"].update(tools)
    report["errors"].extend(errors)


def preflight(root: Path) -> dict:
    report = dict(product=PRODUCT, version=VERSION, channel=CHANNEL, label=RELEASE_LABEL,
                  inputs={}, dependencies={}, archives={}, tools={}, errors=[])
    errors = report["errors"]
    hashes, trusted, lock_errors = read_locks(root)
    report["inputs"] = hashes
    errors.extend(lock_errors)
    if sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 12):
        errors.append("python:expected_cpython_3.12")
    errors.extend(lock_version_errors(trusted))
    if "uv.lock" in trusted:
        for name, version in locked_dependencies(trusted["uv.lock"]):
            try:
                installed = metadata.version(name)
            except (metadata.PackageNotFoundError, OSError):
                installed = None
            report["dependencies"][name] = {"locked": version, "installed": installed}
            if installed != version:
                errors.append(f"{name}:version" if installed else f"{name}:missing")
    if "engines.lock.json" in trusted:
        _tools(root, json.loads(trusted["engines.lock.json"]), report)
    return report


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    result = preflight(Path(__file__).resolve().parents[1])
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(int(bool(result["errors"])))
