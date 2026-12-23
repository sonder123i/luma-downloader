# Luma Downloader

[简体中文](README.md) | English

A calm, open-source download workbench for **Windows 10 / 11 x64**: put video pages, share links, galleries, cloud-drive shares and magnet/torrent links into one queue — with resumable transfers, batch episode selection and protection for files you already have.

[![CI](https://github.com/sonder123i/luma-downloader/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/sonder123i/luma-downloader/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/sonder123i/luma-downloader)](https://github.com/sonder123i/luma-downloader/releases/latest)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue.svg)](LICENSE)
![Platform: Windows x64](https://img.shields.io/badge/platform-Windows%20x64-0078D4.svg)
![Status: 0.1.0 Beta](https://img.shields.io/badge/status-0.1.0%20beta-orange.svg)

> Current version: **v0.1.0 (unsigned beta)**. Please only download content you have the right to save and access.

## Download and install

- **GitHub Releases**: download `Luma-Setup.exe` (installer) or `LumaDownloader-0.1.0-win64-portable.zip` (portable) from the [Releases page](https://github.com/sonder123i/luma-downloader/releases); checksums are listed in `SHA256SUMS.txt`.
- **Install**: run `Luma-Setup.exe`. The installer defaults to Chinese (English is selectable), installs per-user without administrator rights, and defaults to `%LOCALAPPDATA%\Programs\LumaDownloader` (an existing legacy `LinkDesktop` install directory is kept).
- **Uninstall**: use Windows Settings → Apps → Installed apps → “Luma Downloader · 微光下载器”, or run `Luma-Uninstall.exe` in the install directory (`Luma-Setup.exe --uninstall` is also supported). Settings, history and downloaded files under `%LOCALAPPDATA%\LinkDownloadDesktop` are kept by default.
- **SmartScreen notice**: the installer is not code-signed, so Windows may warn about an unknown publisher. Verify the source and `SHA256SUMS.txt` before running it.

| Light workbench | Dark workbench |
| :---: | :---: |
| ![Luma light workbench](design/next_ui/preview/Luma-day.png) | ![Luma dark workbench](design/next_ui/preview/Luma-night.png) |

## What you can do

- **One entry point for many sources**: Bilibili videos/episodes/galleries, Xiaohongshu / Douyin / Kuaishou share links and galleries, YouTube, direct web links, 123/百度/夸克 cloud-drive shares and BT/magnet links (cloud drives are handled by the bundled `pan-engine`).
- **Protect existing files, resume safely**: staging directories carry ownership markers and finished files are published exclusively without overwriting same-name files; segmented and chunked transfers resume from checkpoints. Removing an unfinished task cleans up its own partial files, while completed tasks keep their output and history.
- **Verify before retrying**: after a network interruption the receipt state is checked before resending, avoiding duplicate submissions; unknown sizes are shown as “pending” instead of guessed, and failures include a reason and recovery hint.
- **Privacy and access boundaries**: account credentials are encrypted locally with Windows DPAPI; video/web parsing checks public addresses before connecting and re-checks every redirect (SSRF protection does not cover all traffic inside `pan-engine`).

## Known limitations (honest list)

- **Unsigned and not fully field-tested**: no code signing; real cross-version online upgrades (`v0.1.0 → v0.1.1`) and large-download speed when connecting directly to GitHub from mainland China have not been fully measured.
- **Account and membership limits**: long-lived login matrices for 123 / 百度 / 夸克, Bilibili premium-only quality, and some login-walled or DRM-protected videos are not guaranteed; PikPak and similar services are only partially supported.
- **Two UIs and companion apps**: the QML workbench is the default (`Luma.cmd` / `--next-ui`), while the classic five-page UI (`Luma-Classic.cmd` / `--classic`) remains as a compatibility fallback; `android/` and `extension/` are separately evolving experimental companions.
- See [docs/NEXT.md](docs/NEXT.md) for current status, [docs/KNOWN-ISSUES.md](docs/KNOWN-ISSUES.md) for known issues and [release-notes/v0.1.0.md](release-notes/v0.1.0.md) for the release notes (Chinese).

## Development: setup and run

```powershell
# 1. Bootstrap pinned CPython 3.12.16, uv.lock dependencies and pinned engines (about 300 MB on first run)
.\setup.ps1

# 2. Offline self-check (Qt / Deno / FFmpeg / FFprobe / yt-dlp / pan-engine)
.\.venv\Scripts\python.exe scripts\check.py

# 3. Launch the desktop app
.\Luma.cmd          # QML workbench (default)
.\Luma-Classic.cmd  # classic five-page UI
```

## Development: portable ZIP and installer

The official installer matches [release.yml](.github/workflows/release.yml): **Inno Setup 6 + WPF shell** (not the legacy `WindowsSetup.cs`):

```powershell
$env:SOURCE_DATE_EPOCH = 1767225600
$ver = "0.1.0"
.\.venv\Scripts\python.exe scripts\build_portable.py --include-next-ui --out build\portable
$zip = "build\portable\LumaDownloader-$ver-win64-portable.zip"
.\.venv\Scripts\python.exe scripts\build_inno_setup.py --zip $zip --out-dir build\release --output-name Luma-Setup --version $ver
.\.venv\Scripts\python.exe scripts\verify_portable.py --zip $zip --expect-pan123
```

If Inno Setup 6 is not installed in the default location, append `--iscc "C:\path\to\ISCC.exe"` to `build_inno_setup.py`.

### Silent install, upgrade and uninstall

- **Upgrade / rollback**: run the newer `Luma-Setup.exe` into the same directory; settings, history and downloaded files are preserved. Legacy `hash16` install roots are upgraded in place and the old hash subdirectory is removed.
- **Silent install / upgrade**: `Luma-Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR="D:\Luma"` (add `/LUMA_RELAUNCH=1` to start Luma afterwards). In-app updates and the legacy `--silent-update` protocol are handled by the installer.
- **Silent uninstall**: `Luma-Uninstall.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART` (or `Luma-Setup.exe --uninstall /VERYSILENT`).

## Contributing, security and docs

- [CONTRIBUTING.md](CONTRIBUTING.md) — development setup, local gates and contribution rules (Chinese)
- [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) — community code of conduct
- [.github/SECURITY.md](.github/SECURITY.md) — private vulnerability reporting and redaction rules
- [CHANGELOG.md](CHANGELOG.md) — version history
- [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) — third-party versions, source correspondence and bundled licenses
- [docs/README.md](docs/README.md) — documentation index (Chinese); [docs/architecture/ARCHITECTURE.md](docs/architecture/ARCHITECTURE.md) — architecture and module layers

## License

Project source code is licensed under the **[GNU General Public License v3.0 or later (GPL-3.0-or-later)](LICENSE)**. Release packages bundle a `licenses/` directory with third-party license texts and source notices (FFmpeg, `pan-engine`, Deno, Qt/PySide6, CPython, etc.); see [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
