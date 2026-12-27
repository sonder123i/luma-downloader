"""Audit youtubedl-android binary lineage without running upstream code."""
from pathlib import Path
import hashlib, io, json, subprocess, sys, tarfile, zipfile

ROOT = Path(__file__).resolve().parents[2]
REPO = ROOT / "build/android-0.1.0-beta.1/source-staging/upstream-history.git"
RELEASE = "d725d5c9a18c3a99a13ee0308bf78275dc310760"
QJS = "4e2bb8b4dbe15d13f57cf37c72e155b9f359d3fb"
X86 = "d2668591d3aa7f05cabeb3fba139b32db79c0e1c"
PY = "ed17169174832cbdd3839f7f5d5b35c9cc72e85f"


def git(*args):
    return subprocess.check_output(["git", "--no-lazy-fetch", "-C", str(REPO), *args], timeout=20)


def check(ok, label):
    if not ok:
        raise ValueError(label)


def members(z):
    return {n: hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist() if not n.endswith("/")}


def audit(apk=None):
    manifest = json.loads((ROOT/"android/native-runtime/upstream-manifest.json").read_text("utf8"))
    report = dict(source="https://github.com/yausername/youtubedl-android", release=RELEASE,
                  python=PY, x86=X86, quickjs=QJS, binaries={}, upstream_build_proven=False)
    for abi, libs in manifest["abis"].items():
        result = report["binaries"][abi] = {}
        for name, info in libs.items():
            path = f"library/src/main/jniLibs/{abi}/{name}"
            origin = PY if name == "libpython.so" else QJS
            oid = git("rev-parse", RELEASE+":"+path).decode().strip()
            check(git("rev-parse", origin+":"+path).decode().strip() == oid, path)
            if apk:
                data = apk.read("lib/"+abi+"/"+name)
            else:
                data = (ROOT/"android/build/generated/webEngine/jni"/abi/name).read_bytes()
            sha = hashlib.sha256(data).hexdigest()
            check(sha == info["sha256"] and git_hash(data) == oid, path)
            result[name] = dict(git_blob=oid, sha256=sha, commit=origin)
            if name != "libpython.zip.so":
                continue
            earlier = X86 if abi.startswith("x86") else PY
            prev = git("rev-parse", earlier+":"+path).decode().strip()
            check(prev == git("rev-parse", X86+":"+path).decode().strip(), abi)
            with zipfile.ZipFile(io.BytesIO(git("cat-file", "blob", prev))) as z:
                before = members(z)
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                after = members(z)
            exts = {n: h for n,h in after.items() if "/Cryptodome/" in n and n.endswith(".so")}
            check(exts and all(before.get(n) == h for n,h in exts.items()), abi+" extension lineage")
            result["extensions"] = exts
            result["previous"] = dict(commit=earlier, git_blob=prev, same=sum(after.get(k)==v for k,v in before.items()),
                                      changed=[k for k,v in before.items() if k in after and after[k]!=v],
                                      removed=sorted(before.keys()-after.keys()), added=sorted(after.keys()-before.keys()))
            diff = result["previous"]
            check(not diff["changed"] and not diff["removed"]
                  and diff["added"] == ["usr/lib/quickjs/libquickjs.a"], abi+" runtime repack delta")
            print(abi, len(exts), "extensions unchanged;", result["previous"]["same"], "identical members")
    report["candidate_recipe"] = verify_recipe()
    return report


def source_files(path):
    with tarfile.open(path) as archive:
        return {member.name.split("/",1)[1]:hashlib.sha256(archive.extractfile(member).read()).hexdigest()
                for member in archive if member.isfile() and "/" in member.name
                and (member.name.split("/",1)[1].startswith("src/") or member.name.split("/",1)[1]=="setup.py")}


def verify_recipe():
    base = ROOT/"build/android-0.1.0-beta.1"
    inputs = base/"source-staging/recipe-inputs"
    lock = json.loads((ROOT/"android/licenses/native-sources.json").read_text("utf8"))
    for name in ("termux.zip", "pycryptodomex.tgz"):
        with (base/"native-review"/name).open("rb") as stream:
            check(hashlib.file_digest(stream,"sha256").hexdigest() == lock[name]["sha256"], name)
    verified = {}
    with zipfile.ZipFile(base/"native-review/termux.zip") as snapshot:
        for pkg,name in [("python","Python-3.12.11.tar.xz"), ("python-pycryptodomex","v3.23.0x.tar.gz")]:
            script = snapshot.read(next(k for k in snapshot.namelist() if k.endswith("/packages/"+pkg+"/build.sh")))
            with (inputs/name).open("rb") as stream:
                sha = hashlib.file_digest(stream,"sha256").hexdigest()
            check(("TERMUX_PKG_SHA256="+sha).encode() in script.splitlines(),name)
            verified[name] = sha
        revision = snapshot.comment.decode()
    tag = source_files(inputs/"v3.23.0x.tar.gz")
    pypi = source_files(base/"native-review/pycryptodomex.tgz")
    check(len(pypi)==127 and all(tag.get(k)==v for k,v in pypi.items()), "candidate source differences")
    print(len(pypi), "matching PyCryptodome build/source files")
    return dict(candidate_only=True, revision=revision, locked_inputs=verified,
                matched_source_files=len(pypi), tag_only=sorted(tag.keys()-pypi.keys()))


def git_hash(data):
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


if __name__ == "__main__":
    if len(sys.argv) == 2:
        with zipfile.ZipFile(sys.argv[1]) as package:
            result = audit(package)
        with open(sys.argv[1], "rb") as f:
            result["apk_sha256"] = hashlib.file_digest(f,"sha256").hexdigest()
    else:
        result = audit()
    dest = ROOT/"build/android-0.1.0-beta.1/source-staging"
    dest.mkdir(exist_ok=True)
    (dest/"binary-lineage.json").write_text(json.dumps(result,indent=2),encoding="utf8")
