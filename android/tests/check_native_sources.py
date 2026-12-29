"""Check every shipped ELF against both Linux builds and source data, offline."""
import hashlib, io, json, tarfile, zipfile
from pathlib import Path

android = Path(__file__).resolve().parents[1]
sources = android.parent / "build/android-0.1.0-beta.1/native-review"
native = android / "native-runtime"
machines = {"arm64-v8a": 183, "armeabi-v7a": 40, "x86": 3, "x86_64": 62}


def require(condition, label):
    if not condition:
        raise SystemExit("Native evidence mismatch: " + label)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def main():
    meta = json.loads((native / "manifest.json").read_bytes())
    proof = (native / "linux-evidence.json").read_bytes()
    require(meta["rebuilt_from_source"] and sha(proof) == meta["evidence_sha256"], "build evidence")
    report = json.loads(proof)
    require(report["identical_builds"] == 2 and report["elf"].keys() == machines.keys(), "ABI coverage")
    lock = json.loads((android / "licenses/native-sources.json").read_bytes())
    for filename, entry in lock.items():
        with (sources / filename).open("rb") as f:
            require(hashlib.file_digest(f, "sha256").hexdigest() == entry["sha256"], filename)
    with zipfile.ZipFile(sources / "termux.zip") as recipes:
        require(recipes.comment == b"1632e9353cc6c994feaafa16598ad3be6903ab8a", "patch snapshot")
    python = {}
    for package, filename in [("mutagen", "mutagen-git.tgz"), ("Cryptodome", "pycryptodomex.tgz")]:
        with tarfile.open(sources / filename) as archive:
            for member in archive:
                if member.isfile() and f"/{package}/" in member.name and member.name.endswith(".py") and "/SelfTest/" not in member.name:
                    key = package + "/" + member.name.split(f"/{package}/", 1)[1]
                    python[key] = archive.extractfile(member).read()
    require(len(python) == 166, "Python module inventory")
    with zipfile.ZipFile(sources / "certifi.whl") as cert:
        ca = cert.read("certifi/cacert.pem")
    recipe = json.loads((native / "modules.json").read_bytes())
    require(recipe["source_sha256"] == lock["pycryptodomex.tgz"]["sha256"], "extension source")
    total = 0
    for abi, machine in machines.items():
        root = android / "build/generated/webEngine/jni" / abi
        files = {}
        for name in ("libpython.so", "libpython.zip.so", "libqjs.so"):
            data = (root / name).read_bytes()
            require(sha(data) == meta["abis"][abi][name]["sha256"], abi + "/" + name)
            if name != "libpython.zip.so":
                files[name] = data
                continue
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                require(len(z.namelist()) == len(set(z.namelist())), abi + " duplicate")
                require(z.read("usr/etc/tls/cert.pem") == ca, "CA")
                require(z.read("usr/lib/libpython3.12.so") == b"libpython3.12.so.1.0", "link")
                require("usr/lib/python3.12/_sysconfigdata__linux_.py" in z.namelist(), "sysconfig")
                modules = {}
                for n in z.namelist():
                    b = z.read(n)
                    if b.startswith(b"\x7fELF"):
                        files[n.removeprefix("usr/lib/").removeprefix("python3.12/")] = b
                    elif "/site-packages/" in n:
                        modules[n.split("site-packages/")[1]] = b
                require(modules == python, "Python package sources")
        ctypes = {k.removeprefix("site-packages/") for k in files if k.startswith("site-packages/")}
        require(ctypes == recipe["modules"][abi].keys() and len(ctypes) == (42 if abi.startswith("x86") else 40), abi)
        expected = report["elf"][abi]
        require(expected.keys() == files.keys(), abi + " ELF inventory")
        for n, b in files.items():
            item = expected[n]
            require(item["sha256"] == sha(b) and item["bytes"] == len(b), abi + "/" + n)
            require(int.from_bytes(b[18:20], "little") == item["machine"] == machine, n)
            require(item["alignment"] >= 16384, n)
            if "android_api" in item:
                require(item["android_api"] <= meta["min_sdk"], f"{abi}/{n} api {item['android_api']} > {meta['min_sdk']}")
        total += len(files)
    print("PASS", len(lock), "locked inputs,", total, "ELFs, 164 ctypes extensions, 664 Python files")


if __name__ == "__main__":
    main()
