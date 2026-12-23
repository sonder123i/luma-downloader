"""Targeted offline contracts for the modern bilingual installer/uninstaller UI."""

from __future__ import annotations

import importlib.util
import json
import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
UI_CS = SCRIPTS / "LumaInstallerUI.cs"
STRINGS = SCRIPTS / "installer_strings.json"
BUILDER = SCRIPTS / "build_modern_ui.py"
ISS = SCRIPTS / "luma_installer.iss"
ACCEPTANCE = SCRIPTS / "acceptance_install_check.py"
ICON = ROOT / "link_downloader" / "assets" / "luma.ico"

CJK = re.compile(r"[\u3400-\u9fff]")
LATIN_WORD = re.compile(r"[A-Za-z]{3,}")
ALLOWED_LATIN_ZH = {"Luma", "GPL", "MB", "GB", "Windows", "GNU", "AND", "THE"}


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class TestInstallerStrings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(STRINGS.read_text(encoding="utf-8"))
        cls.zh = cls.data["zh-CN"]
        cls.en = cls.data["en-US"]

    def test_bilingual_keys_complete_and_default_chinese(self):
        self.assertEqual(set(self.zh), set(self.en))
        self.assertGreaterEqual(len(self.zh), 60)
        self.assertEqual(set(self.data), {"zh-CN", "en-US"})
        self.assertIn('LumaConfig.Lang = "zh-CN"', UI_CS.read_text(encoding="utf-8"))

    def test_no_mixed_language_or_jargon(self):
        zh_values = {k: v for k, v in self.zh.items() if k not in {"lang_en", "lang_zh"}}
        for key, value in zh_values.items():
            self.assertFalse(CJK.search(""), key)
            for word in LATIN_WORD.findall(value):
                self.assertIn(word, ALLOWED_LATIN_ZH, f"Chinese string {key} mixes English word {word!r}: {value}")
            self.assertNotIn("HKCU", value)
            self.assertNotIn("Inno Setup", value)
        for key, value in self.en.items():
            if key == "lang_zh":
                continue  # The language switch intentionally displays 中文 in both locales.
            self.assertIsNone(CJK.search(value), f"English string {key} contains Chinese: {value}")
            self.assertNotIn("HKCU", value)
            self.assertNotIn("Inno Setup", value)

    def test_disk_space_phrases_and_version_consistency(self):
        self.assertIn("521 MB", self.zh["install_space_format"])
        self.assertIn("521 MB", self.en["install_space_format"])
        self.assertIn("{0}", self.zh["install_space_format"])
        self.assertIn("{0}", self.en["install_space_format"])
        self.assertEqual(self.zh["version"], "v0.1.0")
        self.assertEqual(self.en["version"], "v0.1.0")
        self.assertIn("v0.1.0", self.zh["install_done_upgrade"])
        self.assertIn("v0.1.0", self.en["install_done_upgrade"])
        self.assertNotEqual(self.zh["install_done_body"], self.zh["install_done_upgrade_body"])
        self.assertNotEqual(self.en["install_done_body"], self.en["install_done_upgrade_body"])
        self.assertNotIn("原有设置", self.zh["install_done_body"])
        self.assertNotIn("preserved", self.en["install_done_body"])
        self.assertTrue(self.zh["install_license_accept"])
        self.assertTrue(self.en["install_license_accept"])


class TestModernShellContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cs = UI_CS.read_text(encoding="utf-8")
        cls.iss = ISS.read_text(encoding="utf-8-sig")

    def test_window_style_and_high_dpi(self):
        self.assertIn("WindowStyle = WindowStyle.None", self.cs)
        self.assertIn("AllowsTransparency = true", self.cs)
        self.assertIn("DropShadowEffect", self.cs)
        self.assertIn("SetProcessDpiAwarenessContext(new IntPtr(-4))", self.cs)
        self.assertIn("CornerRadius = new CornerRadius(16)", self.cs)
        self.assertIn("SizeToContent = SizeToContent.Height", self.cs)
        self.assertIn("IconBitmapDecoder", self.cs)
        self.assertIn("LumaProgressBar", self.cs)
        self.assertIn("SlimScrollBar", self.cs)
        self.assertIn("DragMove()", self.cs)
        self.assertNotIn("LinearGradientBrush", self.cs)
        self.assertNotIn("RadialGradientBrush", self.cs)

    def test_language_switch_and_persistence(self):
        self.assertIn('LumaConfig.Lang = "zh-CN"', self.cs)
        self.assertIn('LumaConfig.Lang = "en-US"', self.cs)
        self.assertIn("SavePreferenceLanguage(LumaConfig.Lang)", self.cs)
        self.assertIn('Software\\LumaDownloader\\Setup', self.cs)
        self.assertIn("ReadInstalledLanguage", self.cs)
        self.assertIn("SetIniString('ui', 'lang', UiLang", self.iss)
        self.assertIn("RegWriteStringValue(HKCU, 'Software\\LumaDownloader\\Setup', 'Language'", self.iss)
        self.assertIn("{param:UiLang|zh-CN}", self.iss)

    def test_silent_cli_and_forwarding(self):
        self.assertIn('HasArg(args, "/VERYSILENT")', self.cs)
        self.assertIn('HasArg(args, "/SILENT")', self.cs)
        self.assertIn('HasArg(args, "--silent")', self.cs)
        self.assertIn('low.StartsWith("/preview")', self.cs)
        self.assertIn('low.StartsWith("/lang=")', self.cs)
        self.assertIn("ExtractPayload(temp)", self.cs)
        self.assertIn("GetManifestResourceStream(\"payload\")", self.cs)
        self.assertIn("/VERYSILENT /SUPPRESSMSGBOXES /NORESTART", self.cs)

    def test_path_validation_and_disk_space(self):
        self.assertIn("public const long RequiredBytes = 521L * 1024 * 1024", self.cs)
        self.assertIn("GetDiskFreeSpaceEx", self.cs)
        self.assertIn("FileAttributes.ReparsePoint", self.cs)
        self.assertIn('return "low"', self.cs)
        self.assertIn('return "closed"', self.cs)
        self.assertIn('return "invalid"', self.cs)
        self.assertIn('installBtn.IsEnabled = status == "ok"', self.cs)

    def test_uninstall_data_retention_policy(self):
        self.assertIn("private bool _keepData = true", self.cs)
        self.assertIn("keep.IsChecked = _keepData", self.cs)
        self.assertIn("SetVis(\"ClearWarn\", _keepData ? Visibility.Collapsed : Visibility.Visible)", self.cs)
        self.assertIn("LumaConfig.T(\"uninstall_done_kept\")", self.cs)
        self.assertIn("LumaConfig.T(\"uninstall_done_cleared\")", self.cs)
        self.assertIn("ClearLocalSettingsSafely()", self.cs)
        self.assertIn("Name: \"startmenuicon\"", self.iss)
        self.assertIn("Tasks: startmenuicon", self.iss)
        self.assertIn("Name: \"{app}\\Luma-Uninstall.exe\"", self.iss)
        self.assertIn("UninstallString', '\"' + ModernUninstaller + '\"'", self.iss)
        self.assertIn("QuietUninstallString", self.iss)
        self.assertIn("Type: files; Name: \"{app}\\luma-install.ini\"", self.iss)
        self.assertIn("Type: files; Name: \"{app}\\Luma-Uninstall.exe\"", self.iss)
        self.assertNotIn("LinkDownloadDesktop", self.iss.split("[UninstallDelete]")[1])

    def test_version_consistency_and_original_icon(self):
        expected = "0.1.0"
        self.assertIn(f'VERSION = "{expected}"', (ROOT / "link_downloader" / "brand.py").read_text(encoding="utf-8"))
        self.assertIn(f'const string AppVersion = "{expected}";', (SCRIPTS / "WindowsSetup.cs").read_text(encoding="utf-8"))
        self.assertIn(f'#define AppVersion "{expected}"', self.iss)
        self.assertIn('[assembly: AssemblyVersion("0.1.0.0")]', self.cs)
        self.assertIn('LumaBuildInfo.Version', self.cs)
        self.assertIn(f'--version", default="{expected}"', BUILDER.read_text(encoding="utf-8"))
        self.assertTrue(ICON.is_file())
        icon_before = ICON.read_bytes()
        self.assertIn("win32icon:", BUILDER.read_text(encoding="utf-8"))
        self.assertIn("luma_icon", BUILDER.read_text(encoding="utf-8"))
        self.assertEqual(ICON.read_bytes(), icon_before)


class TestPackagingAndAcceptanceScripts(unittest.TestCase):
    def test_builder_generates_complete_strings_and_ui_command(self):
        builder = _load_module("build_modern_ui", BUILDER)
        with tempfile.TemporaryDirectory(prefix="luma-ui-gen-") as tmp:
            out = Path(tmp) / "Luma-Setup.exe"
            cmd = builder.compile_shell(out, version="0.1.0", uninstaller=False, gen_dir=Path(tmp))
            self.assertIn("/target:winexe", cmd)
            self.assertIn("/platform:x64", cmd)
            self.assertIn("/langversion:5", cmd)
            self.assertTrue((Path(tmp) / "LumaStrings.cs").is_file())
            self.assertTrue((Path(tmp) / "LumaBuildInfo.cs").is_file())
            self.assertIn(f"/win32icon:{ICON.resolve()}", cmd)

    def test_inno_command_includes_ui_build_dir(self):
        inno = _load_module("build_inno_setup", SCRIPTS / "build_inno_setup.py")
        cmd = inno.build_inno_command(
            Path("ISCC.exe"), Path("src"), Path("out"),
            version="0.1.0", compression="lzma2/max", output_name="Luma-Setup-kernel",
            use_chinese_isl=False, ui_build_dir=Path("ui"),
        )
        self.assertIn("/DUiBuildDir=" + str(Path("ui").resolve()), cmd)
        self.assertIn("/DOutputBaseFilename=Luma-Setup-kernel", cmd)

    def test_acceptance_script_accepts_modern_uninstaller(self):
        acceptance = _load_module("acceptance_install_check", ACCEPTANCE)
        with tempfile.TemporaryDirectory(prefix="luma-accept-") as tmp:
            exe = Path(tmp) / "Luma-Uninstall.exe"
            exe.write_bytes(b"stub")
            self.assertEqual(acceptance.parse_exe(f'"{exe}" /VERYSILENT'), exe)
            self.assertEqual(acceptance.parse_exe(f'"{Path(tmp) / "unins000.exe"}" /VERYSILENT'),
                             Path(tmp) / "unins000.exe")
        text = ACCEPTANCE.read_text(encoding="utf-8")
        self.assertIn("QuietUninstallString", text)
        self.assertIn('install_dir / "Luma-Uninstall.exe"', text)

    def test_acceptance_requires_official_is1_entry_for_target_dir(self):
        acceptance = _load_module("acceptance_install_check", ACCEPTANCE)
        inst = Path(r"C:\luma-test\inst")
        good = {
            "DisplayName": acceptance.APP_DISPLAY_NAME,
            "UninstallString": f'"{inst}\\Luma-Uninstall.exe"',
            "QuietUninstallString": f'"{inst}\\Luma-Uninstall.exe" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART',
            "InstallLocation": str(inst) + "\\",
        }
        sub = acceptance.OFFICIAL_UNINSTALL_SUBKEY
        self.assertTrue(acceptance.is_official_entry(sub, good, install_dir=inst))
        self.assertFalse(acceptance.is_official_entry(sub[:-4], good, install_dir=inst))
        bogus = dict(good, InstallLocation="")
        self.assertFalse(acceptance.is_official_entry("{{B9D3A74E-6C12-4F5A-8B2E-4C7A1E8F9D01}", bogus, install_dir=inst))
        self.assertFalse(acceptance.is_official_entry(sub, good, install_dir=Path(r"C:\other")))
        wrong_uninst = dict(good, UninstallString=f'"{inst}\\unins000.exe"')
        self.assertFalse(acceptance.is_official_entry(sub, wrong_uninst, install_dir=inst))
        wrong_quiet = dict(good, QuietUninstallString=f'"{inst}\\Luma-Uninstall.exe" /SILENT')
        self.assertFalse(acceptance.is_official_entry(sub, wrong_quiet, install_dir=inst))
        self.assertIn("_is1", ISS.read_text(encoding="utf-8-sig").split("[Code]")[1])
        self.assertIn("Uninstall\\LumaDownloader", ISS.read_text(encoding="utf-8-sig").split("[Code]")[1])

    def test_installer_shell_handles_legacy_cli_and_updater_flags_match(self):
        cs = UI_CS.read_text(encoding="utf-8")
        self.assertIn('"--silent-update"', cs)
        self.assertIn('"/LUMA_RELAUNCH="', cs)
        self.assertIn('"--uninstall"', cs)
        self.assertIn("RunLegacyUninstall", cs)
        self.assertIn('Uninstall\\{B9D3A74E-6C12-4F5A-8B2E-4C7A1E8F9D01}_is1', cs)

    def test_readme_version_and_release_workflow_binding(self):
        import tomllib
        ver = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("0.0.0", readme)
        self.assertIn(f"LumaDownloader-{ver}-win64-portable.zip", readme)
        self.assertIn("build_inno_setup.py", readme)
        self.assertIn("Luma-Uninstall.exe", readme)

        release_yml = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn("ref: ${{ github.event.inputs.tag || github.ref }}", release_yml)
        self.assertIn('git rev-parse "$tag^{commit}"', release_yml)
        self.assertIn("$headSha -ne $tagCommit", release_yml)
        self.assertIn("Run core offline unittest gates on the exact release commit", release_yml)
        self.assertIn("--source-sha", release_yml)
        self.assertIn('"--target", $env:SOURCE_SHA', release_yml)

        ci_yml = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("uv sync --locked", ci_yml)

        build_py = (ROOT / "android" / "build.py").read_text(encoding="utf-8")
        self.assertNotIn("E:/AndroidSdk", build_py)
        self.assertNotIn("Adoptium", build_py)


if __name__ == "__main__":
    unittest.main()
