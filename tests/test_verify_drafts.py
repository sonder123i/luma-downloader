"""Small in-memory regressions for the offline draft verifier."""
import hashlib
import unittest
from copy import deepcopy

from scripts.verify_drafts import verify, candidates, expected_libraries


class DraftTests(unittest.TestCase):
    def setUp(self):
        digest = hashlib.sha256(b"abc").hexdigest()
        self.files = {"sample.zip": b"abc", "SHA256SUMS.txt": f"{digest}  sample.zip\n".encode()}
        self.receipt = dict(draft=True, prerelease=True, published_at=None,
                            tag_name="v1", assets=self.assets())

    def assets(self):
        return [dict(name=name, size=len(data), state="uploaded",
                     digest="sha256:" + hashlib.sha256(data).hexdigest())
                for name, data in self.files.items()]

    def check(self):
        from io import BytesIO
        verify(self.receipt, "v1", {k: lambda k=k: BytesIO(self.files[k]) for k in self.files})

    def test_valid(self):
        self.check()

    def test_metadata(self):
        for key, value in (("draft", False), ("prerelease", False),
                           ("tag_name", "v2"), ("published_at", "today")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.receipt[key] = value
                self.check()
            self.setUp()

    def test_assets(self):
        original = self.assets()
        for change in (dict(state="pending"), dict(size=4), dict(name="../sample.zip"),
                       dict(digest="sha256:" + "0"*64)):
            self.receipt["assets"] = deepcopy(original)
            self.receipt["assets"][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check()

    def test_duplicate_or_missing(self):
        for assets in (self.assets() * 2, self.assets()[1:]):
            self.receipt["assets"] = assets
            with self.assertRaises(ValueError):
                self.check()

    def test_same_length_change(self):
        self.files["sample.zip"] = b"abd"
        with self.assertRaises(ValueError):
            self.check()

    def test_bad_list_even_when_receipt_matches(self):
        line = self.files["SHA256SUMS.txt"]
        for bad in (b"", line * 2, line.replace(b"sample", b"other"), b"0"*64 + line[64:]):
            self.files["SHA256SUMS.txt"] = bad
            self.receipt["assets"] = self.assets()
            with self.assertRaises(ValueError):
                self.check()

    def test_candidate_layout(self):
        self.assertEqual({key: len(value[2]) for key, value in candidates().items()},
                         {"windows": 7, "android": 11})

    def test_native_layout(self):
        runtime = {lib: {"sha256": "a"*64}
                   for lib in ("libpython.so", "libpython.zip.so", "libqjs.so")}
        manifest = {"runtime_version": "0.18.1-ndk-r2",
                    "abis": dict.fromkeys(("arm64-v8a", "armeabi-v7a", "x86", "x86_64"), runtime)}
        for path in candidates()["android"][2]:
            if path.suffix == ".apk":
                libs = expected_libraries(path.name, manifest)
                expected = 12 if "-Lite-" in path.name else 24 if path.name == "Luma-0.1.0-beta.1.apk" else 6
                self.assertEqual(len(libs), expected)
        with self.assertRaises(ValueError):
            expected_libraries("Luma-Full-unknown.apk", manifest)
        manifest["runtime_version"] = "0.18.1-ndk-r1"
        with self.assertRaises(ValueError):
            expected_libraries("Luma-Full-universal.apk", manifest)
