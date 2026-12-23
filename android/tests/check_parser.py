"""Generate JVM assertions from the shared synthetic fixture, without a device."""
import json
import os
import subprocess
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sample = json.loads((root / "tests/fixtures/share-import.json").read_text(encoding="utf8"))
expected = sample["expected"]
jdk = Path(os.environ["JAVA_HOME"]) / "bin"
parser = root / "android/src/app/link/mobile/ShareParser.java"
checks = [
    "import app.link.mobile.ShareParser;",
    "class Check { public static void main(String[] args) {",
    "var rows=ShareParser.parse(" + json.dumps("\r\n".join(sample["lines"])) + ");",
    f"assert rows.size()=={len(expected)};",
]
for i, row in enumerate(expected):
    checks.append(f'assert rows.get({i}).line=={row["line"]};')
    for key in (["code"] if "code" in row else ["source", "url", "password", "code"]):
        checks.append(f'assert rows.get({i}).{key}.equals({json.dumps(row.get(key,""))});')
for url, valid in [
    ("https://example.org/demo.mp4?x=1", True),
    ("http://example.org/demo.mp4", False),
    ("https://example.org/clip.html", False),
    ("https://pan.baidu.com/s/fixture.mp4", False),
    ("https://example.org/demo.mp4#x", False),
    ("https://user@example.org/demo.mp4", False),
]:
    checks.append(f'assert ShareParser.parse("{url}").get(0).downloadable()=={str(valid).lower()};')
checks.append('System.out.println("PASS shared 10-line fixture and 6 routing cases"); }}')
with tempfile.TemporaryDirectory() as folder:
    src = Path(folder) / "Check.java"
    src.write_text("\n".join(checks), encoding="utf8")
    subprocess.run([jdk/"javac.exe", "-encoding", "UTF-8", "-d", folder, parser, src], check=True)
    subprocess.run([jdk/"java.exe", "-ea", "-cp", folder, "Check"], check=True)
