# Luma Downloader

[简体中文](README.md) · [Build instructions](BUILDING.md) · [Licenses](LICENSES.md)

Luma manages media and file downloads on Windows and Android. Paste or share a link, review the selection and destination, then queue it. Resume depends on range support and an unchanged remote file.

## Choose a download

Check [Releases](https://github.com/sonder123i/luma-downloader/releases) for available versions. These filenames describe this source snapshot.

- **Android 12+** — `Luma-0.1.0-beta.2.apk` includes the full engine, in-app updates, and all four supported CPU architectures.
- **Windows x64** — use `Luma-Setup.exe` for installation or extract `LumaDownloader-0.2.0-win64-portable.zip` into a new directory and run `Luma.cmd`.

Compare your file with the release's SHA256SUMS.txt. Windows installers lack Authenticode signatures. The in-app updater verifies a separately signed manifest. Back up important data before upgrading.

Windows includes scheduling, bandwidth limits, a local library, and CBZ/EPUB export. Android supports shared links, gallery selection, background transfers and Wi-Fi restrictions. LAN pairing is experimental. Availability varies by site and region.

Only download content you are entitled to save. Redact account data, access tokens and private links from issues. First-party code is licensed under [GPL-3.0-or-later](LICENSE). Third-party notices are listed in [LICENSES.md](LICENSES.md).
