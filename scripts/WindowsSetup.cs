// Per-user install. Only the Start menu shortcuts switch between versions.
using Microsoft.Win32;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Drawing;
using System.Threading;
using System.Windows.Forms;

class WindowsSetup {
    const string Name = "Luma";
    const string Product = "Luma Downloader · 微光下载器";
    const string LegacyName = "Link 链接下载";
    const string LegacyWorkbench = "Link 光学工作台";
    // Old opt-in workbench entry (pre-dual-shortcut layout); superseded by the
    // workbench primary entry and cleaned up on upgrade.
    const string OldWorkbenchName = "Luma 工作台";
    // Secondary classic entry of the new dual-shortcut layout.
    const string ClassicName = "Luma 经典界面";
    const string Entry = @"runtime\python\pythonw.exe";
    const string ClassicArgs = "-E -s -B -m link_downloader";
    const string NextUiArgs = "-E -s -B -m link_downloader --next-ui";
    const string ClassicUiArgs = "-E -s -B -m link_downloader --classic";
    const string IconFile = @"link_downloader\assets\luma.ico";
    const string PreviousBackup = "previous.bak";
    const string BackupManifest = "manifest.txt";
    const string InstallManifest = "install-manifest.txt";
    const string UpdateErrorLog = "update-error.txt";
    const string DesktopLinkName = Name + ".lnk";
    const string UninstallRegistryPath = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\LumaDownloader";
    const string AppVersion = "0.0.0-preview";
    static readonly string[] ManagedLinks = new string[] {
        Name + ".lnk", ClassicName + ".lnk", OldWorkbenchName + ".lnk",
        LegacyName + ".lnk", LegacyWorkbench + ".lnk"
    };

    static string Hash(Stream stream) {
        using (var sha = SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
    }

    static string HashBytes(byte[] data) {
        using (var sha = SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(data)).Replace("-", "").ToLowerInvariant();
    }

    static void RejectReparsePoints(string folder) {
        if ((File.GetAttributes(folder) & FileAttributes.ReparsePoint) != 0)
            throw new InvalidDataException("安装包含重解析点。");
        foreach (string entry in Directory.EnumerateFileSystemEntries(folder)) {
            FileAttributes attributes = File.GetAttributes(entry);
            if ((attributes & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("安装包含重解析点。");
            if ((attributes & FileAttributes.Directory) != 0) RejectReparsePoints(entry);
        }
    }

    static void RejectReparseChain(string stage, string folder) {
        string relative = folder.Substring(stage.Length).TrimStart(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        string current = stage;
        foreach (string segment in relative.Split(Path.DirectorySeparatorChar)) {
            if (segment.Length == 0) continue;
            current = Path.Combine(current, segment);
            if ((File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("安装包含重解析点。");
        }
    }

    static void DeleteStage(string folder) {
        try {
            if (!Directory.Exists(folder)) return;
            foreach (string entry in Directory.EnumerateFileSystemEntries(folder)) {
                FileAttributes attributes = File.GetAttributes(entry);
                if ((attributes & FileAttributes.ReparsePoint) != 0) {
                    if ((attributes & FileAttributes.Directory) != 0) Directory.Delete(entry);
                    else File.Delete(entry);
                } else if ((attributes & FileAttributes.Directory) != 0) {
                    DeleteStage(entry);
                } else {
                    File.Delete(entry);
                }
            }
            Directory.Delete(folder);
        } catch (IOException) {
        } catch (UnauthorizedAccessException) {
        }
    }

    static bool AllHex(string text) {
        for (int i = 0; i < text.Length; i++) {
            char c = text[i];
            if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F')))
                return false;
        }
        return true;
    }

    static bool AllDigits(string text) {
        if (text.Length == 0) return false;
        for (int i = 0; i < text.Length; i++)
            if (text[i] < '0' || text[i] > '9') return false;
        return true;
    }

    // The bundled launcher (Luma.cmd / 启动诊断.cmd) runs python without -B, so a
    // real launch writes __pycache__/<module>.cpython-3NN[.opt-N].pyc next to the
    // shipped sources. Only bytecode that corresponds to a manifest-listed *.py is
    // tolerated; anything else on disk is an unauthorized extra file.
    static bool IsAllowedBytecode(string relative, HashSet<string> listed) {
        string dir = Path.GetDirectoryName(relative);
        if (String.IsNullOrEmpty(dir) || !String.Equals(Path.GetFileName(dir), "__pycache__", StringComparison.OrdinalIgnoreCase))
            return false;
        string parent = Path.GetDirectoryName(dir);
        string fileName = Path.GetFileName(relative);
        int dot = fileName.IndexOf('.');
        if (dot <= 0) return false;
        string stem = fileName.Substring(0, dot);
        string rest = fileName.Substring(dot + 1);
        if (!rest.EndsWith(".pyc", StringComparison.OrdinalIgnoreCase)) return false;
        rest = rest.Substring(0, rest.Length - 4);
        if (!rest.StartsWith("cpython-", StringComparison.OrdinalIgnoreCase)) return false;
        string version = rest.Substring("cpython-".Length);
        int opt = version.IndexOf(".opt-", StringComparison.OrdinalIgnoreCase);
        string digits = opt >= 0 ? version.Substring(0, opt) : version;
        if (digits.Length < 2 || !AllDigits(digits)) return false;
        if (opt >= 0) {
            string level = version.Substring(opt + ".opt-".Length);
            if (level.Length != 1 || level[0] < '0' || level[0] > '9') return false;
        }
        string source = String.IsNullOrEmpty(parent) ? stem + ".py" : Path.Combine(parent, stem + ".py");
        return listed.Contains(source);
    }

    static void Verify(string folder) {
        string root = Path.GetFullPath(folder);
        string prefix = root.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar) + Path.DirectorySeparatorChar;
        RejectReparsePoints(root);
        var listed = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (string line in File.ReadLines(Path.Combine(root, "SHA256SUMS.txt"))) {
            if (line.Length < 67 || line[64] != ' ' || line[65] != ' ')
                throw new InvalidDataException("校验清单格式错误。");
            for (int i = 0; i < 64; i++) {
                char c = line[i];
                if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F')))
                    throw new InvalidDataException("校验清单格式错误。");
            }
            string path = Path.GetFullPath(Path.Combine(root, line.Substring(66)));
            if (!path.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("校验清单格式错误。");
            if (!File.Exists(path)) throw new InvalidDataException("安装文件校验失败。");
            if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("安装包含重解析点。");
            using (var file = File.OpenRead(path))
                if (Hash(file) != line.Substring(0, 64)) throw new InvalidDataException("安装文件校验失败。");
            listed.Add(path.Substring(prefix.Length));
        }
        if (!File.Exists(Path.Combine(root, Entry)) ||
            !File.Exists(Path.Combine(root, @"link_downloader\__main__.py")))
            throw new InvalidDataException("缺少启动文件。");
        foreach (string entry in Directory.EnumerateFiles(root, "*", SearchOption.AllDirectories)) {
            string relative = entry.Substring(prefix.Length);
            if (String.Equals(relative, "SHA256SUMS.txt", StringComparison.OrdinalIgnoreCase)) continue;
            if (listed.Contains(relative)) continue;
            if (IsAllowedBytecode(relative, listed)) continue;
            throw new InvalidDataException("安装目录包含未授权的额外文件：" + relative);
        }
    }

    static void RequireSafeDirectory(string path) {
        if (Directory.Exists(path) &&
            (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
            throw new InvalidDataException("安装目录无效。");
    }

    static string EntryRelative(string fullName, out bool directory) {
        if (String.IsNullOrEmpty(fullName) || fullName.IndexOf('\\') >= 0 ||
            fullName.IndexOf(':') >= 0 || fullName.IndexOf('\0') >= 0 || fullName[0] == '/')
            throw new InvalidDataException("安装路径无效。");
        int slash = fullName.IndexOf('/');
        if (slash <= 0) throw new InvalidDataException("安装包目录格式错误。");
        string relative = fullName.Substring(slash + 1);
        directory = relative.Length == 0 || relative[relative.Length - 1] == '/';
        if (directory && relative.Length > 0) relative = relative.Substring(0, relative.Length - 1);
        if (relative.Length == 0) {
            if (!directory) throw new InvalidDataException("安装包目录格式错误。");
            return "";
        }
        foreach (string segment in relative.Split('/')) {
            if (segment.Length == 0 || segment == "." || segment == "..")
                throw new InvalidDataException("安装路径无效。");
        }
        if (Path.IsPathRooted(relative) || Path.GetPathRoot(relative) != "")
            throw new InvalidDataException("安装路径无效。");
        return relative;
    }

    static dynamic Shortcut(string path) {
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell", true));
        return shell.CreateShortcut(path);
    }

    static bool AllowedArguments(string args) {
        return args == ClassicArgs || args == NextUiArgs || args == ClassicUiArgs;
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern uint GetLongPathName(string lpszShortPath, StringBuilder lpszLongPath, uint cchBuffer);

    static string CanonicalPath(string path) {
        if (String.IsNullOrEmpty(path)) return "";
        string full = Path.GetFullPath(path).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        var buf = new StringBuilder(1024);
        uint len = GetLongPathName(full, buf, (uint)buf.Capacity);
        if (len > buf.Capacity) {
            buf = new StringBuilder((int)len + 2);
            len = GetLongPathName(full, buf, (uint)buf.Capacity);
        }
        return (len > 0 && len < buf.Capacity) ? buf.ToString().TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar) : full;
    }

    static void ReadShortcut(string path, out string targetPath, out string workingDir, out string arguments) {
        // WScript.Shell mangles non-ASCII .lnk filenames under non-CJK ANSI code pages
        // (e.g. "Luma 经典界面.lnk" on en-US Windows returns empty fields). Read via an
        // ASCII temporary copy in the same directory so upgrades work on every locale.
        string probe = null;
        string readPath = path;
        if (HasNonAscii(Path.GetFileName(path))) {
            probe = Path.Combine(Path.GetDirectoryName(path), "tmp-rd-" + Guid.NewGuid().ToString("N").Substring(0, 12) + ".lnk");
            File.Copy(path, probe, true);
            readPath = probe;
        }
        try {
            dynamic link = Shortcut(readPath);
            targetPath = (string)link.TargetPath;
            workingDir = (string)link.WorkingDirectory;
            arguments = (string)link.Arguments;
        } finally {
            if (probe != null) {
                try { if (File.Exists(probe)) File.Delete(probe); } catch { }
            }
        }
    }

    static bool HasNonAscii(string text) {
        if (String.IsNullOrEmpty(text)) return false;
        for (int i = 0; i < text.Length; i++)
            if (text[i] > 127) return true;
        return false;
    }

    static string CheckedTarget(string root, string shortcut) {
        string rawTarget, rawDir, rawArgs;
        ReadShortcut(shortcut, out rawTarget, out rawDir, out rawArgs);
        string dir = CanonicalPath(rawDir);
        string expectedRoot = CanonicalPath(root);
        string targetPath = CanonicalPath(rawTarget);
        if (String.IsNullOrEmpty(dir) ||
            !String.Equals(Path.GetDirectoryName(dir), expectedRoot, StringComparison.OrdinalIgnoreCase) ||
            !String.Equals(targetPath, Path.Combine(dir, Entry), StringComparison.OrdinalIgnoreCase) ||
            !AllowedArguments(rawArgs))
            throw new IOException("启动入口不属于此安装目录，已停止切换。(" + Path.GetFileName(shortcut) + ": dir='" + rawDir + "' root='" + expectedRoot + "' target='" + rawTarget + "' args='" + rawArgs + "')");
        return dir;
    }

    static bool MatchesTarget(string path, string root, string folder, string args) {
        if (!File.Exists(path)) return false;
        try {
            string rawTarget, rawDir, rawArgs;
            ReadShortcut(path, out rawTarget, out rawDir, out rawArgs);
            string dir = CanonicalPath(rawDir);
            string expectedRoot = CanonicalPath(root);
            string expectedFolder = CanonicalPath(folder);
            string targetPath = CanonicalPath(rawTarget);
            return !String.IsNullOrEmpty(dir) &&
                String.Equals(dir, expectedFolder, StringComparison.OrdinalIgnoreCase) &&
                String.Equals(Path.GetDirectoryName(dir), expectedRoot, StringComparison.OrdinalIgnoreCase) &&
                String.Equals(targetPath, Path.Combine(dir, Entry), StringComparison.OrdinalIgnoreCase) &&
                rawArgs == args;
        } catch {
            return false;
        }
    }

    static void SaveShortcut(string path, string folder, string args, string description) {
        dynamic link = Shortcut(path);
        link.TargetPath = Path.Combine(folder, Entry);
        link.WorkingDirectory = folder;
        link.Arguments = args;
        link.Description = description;
        if (File.Exists(Path.Combine(folder, IconFile)))
            link.IconLocation = Path.Combine(folder, IconFile) + ",0";
        link.Save();
    }

    static bool IsManagedName(string name) {
        foreach (string item in ManagedLinks)
            if (String.Equals(item, name, StringComparison.OrdinalIgnoreCase)) return true;
        return false;
    }

    static void ValidateExistingLinks(string root, string menu) {
        foreach (string name in ManagedLinks) {
            string path = Path.Combine(menu, name);
            if (File.Exists(path)) CheckedTarget(root, path);
        }
    }

    static bool IsCurrentLayout(string root, string menu, string folder) {
        if (!MatchesTarget(Path.Combine(menu, Name + ".lnk"), root, folder, NextUiArgs)) return false;
        if (!MatchesTarget(Path.Combine(menu, ClassicName + ".lnk"), root, folder, ClassicUiArgs)) return false;
        if (File.Exists(Path.Combine(menu, OldWorkbenchName + ".lnk"))) return false;
        if (File.Exists(Path.Combine(menu, LegacyName + ".lnk"))) return false;
        if (File.Exists(Path.Combine(menu, LegacyWorkbench + ".lnk"))) return false;
        return true;
    }

    // Transactional dual-shortcut switch: the previous shortcut set is recorded in
    // previous.bak (directory + manifest) so Rollback restores the exact old
    // layout, and any failure while swapping the second shortcut restores the
    // first one and leaves previous.bak untouched.
    static void SwitchShortcuts(string root, string menu, string folder) {
        string mainLink = Path.Combine(menu, Name + ".lnk");
        string classicLink = Path.Combine(menu, ClassicName + ".lnk");
        string backup = Path.Combine(menu, PreviousBackup);

        var snapshot = new Dictionary<string, byte[]>(StringComparer.OrdinalIgnoreCase);
        foreach (string name in ManagedLinks) {
            string path = Path.Combine(menu, name);
            if (!File.Exists(path)) continue;
            CheckedTarget(root, path);
            snapshot[name] = File.ReadAllBytes(path);
        }

        string suffix = Guid.NewGuid().ToString("N").Substring(0, 12);
        string tmpMain = Path.Combine(menu, "tmp-new-" + suffix + ".lnk");
        string tmpClassic = Path.Combine(menu, "tmp-new-" + suffix + "-c.lnk");
        string pending = Path.Combine(menu, "tmp-backup-" + suffix);
        string oldBackupHolder = Path.Combine(menu, "tmp-old-" + suffix);
        bool oldBackupMoved = false;
        string stage = "准备新快捷方式";
        try {
            SaveShortcut(tmpMain, folder, NextUiArgs, Product + " · 微光工作台");
            SaveShortcut(tmpClassic, folder, ClassicUiArgs, Product + " · 经典界面");
            if (!MatchesTarget(tmpMain, root, folder, NextUiArgs) || !MatchesTarget(tmpClassic, root, folder, ClassicUiArgs))
                throw new IOException("新快捷方式校验失败。");

            if (snapshot.Count > 0) {
                stage = "写入回退记录";
                Directory.CreateDirectory(pending);
                var manifest = new StringBuilder();
                foreach (var pair in snapshot) {
                    File.WriteAllBytes(Path.Combine(pending, pair.Key), pair.Value);
                    manifest.Append(HashBytes(pair.Value)).Append("  ").Append(pair.Key).Append("\n");
                }
                File.WriteAllText(Path.Combine(pending, BackupManifest), manifest.ToString(), new UTF8Encoding(false));
            }

            stage = "创建「" + Name + "」快捷方式";
            if (File.Exists(mainLink)) File.Replace(tmpMain, mainLink, null);
            else File.Move(tmpMain, mainLink);

            stage = "创建「" + ClassicName + "」快捷方式";
            if (File.Exists(classicLink)) File.Replace(tmpClassic, classicLink, null);
            else File.Move(tmpClassic, classicLink);

            stage = "清理旧快捷方式";
            foreach (string oldName in new string[] { OldWorkbenchName + ".lnk", LegacyName + ".lnk", LegacyWorkbench + ".lnk" }) {
                string oldPath = Path.Combine(menu, oldName);
                if (File.Exists(oldPath)) File.Delete(oldPath);
            }

            if (snapshot.Count > 0) {
                stage = "提交回退记录";
                if (File.Exists(backup)) {
                    File.Move(backup, oldBackupHolder);
                    oldBackupMoved = true;
                } else if (Directory.Exists(backup)) {
                    Directory.Move(backup, oldBackupHolder);
                    oldBackupMoved = true;
                }
                Directory.Move(pending, backup);
                try {
                    if (Directory.Exists(oldBackupHolder)) Directory.Delete(oldBackupHolder, true);
                    else if (File.Exists(oldBackupHolder)) File.Delete(oldBackupHolder);
                } catch {
                }
            }
        } catch (Exception error) {
            // Best effort: put every managed shortcut back to its pre-switch bytes and
            // restore the previous previous.bak if it had been moved aside.
            foreach (string name in ManagedLinks) {
                string path = Path.Combine(menu, name);
                try {
                    if (File.Exists(path)) File.Delete(path);
                } catch {
                }
            }
            foreach (var pair in snapshot) {
                try {
                    File.WriteAllBytes(Path.Combine(menu, pair.Key), pair.Value);
                } catch {
                }
            }
            try {
                if (Directory.Exists(pending)) Directory.Delete(pending, true);
            } catch {
            }
            try {
                if (oldBackupMoved && !File.Exists(backup) && !Directory.Exists(backup)) {
                    if (Directory.Exists(oldBackupHolder)) Directory.Move(oldBackupHolder, backup);
                    else if (File.Exists(oldBackupHolder)) File.Move(oldBackupHolder, backup);
                }
            } catch {
            }
            try {
                if (File.Exists(tmpMain)) File.Delete(tmpMain);
            } catch {
            }
            try {
                if (File.Exists(tmpClassic)) File.Delete(tmpClassic);
            } catch {
            }
            throw new IOException("快捷方式切换失败（" + stage + "），已恢复原来的快捷方式：" + error.Message, error);
        }
    }

    public static void Install(Stream zip, string hash, string root, string menu) {
        Install(zip, hash, root, menu, false, null, null);
    }

    public static string Install(Stream zip, string hash, string root, string menu, bool createDesktopLink, string desktopDir, Action<int, string> progress) {
        if (progress != null) progress(2, "正在校验安装包完整性…");
        if (Hash(zip) != hash) throw new InvalidDataException("安装包校验失败，请重新获取安装包。");
        zip.Position = 0;
        Directory.CreateDirectory(root);
        Directory.CreateDirectory(menu);
        RequireSafeDirectory(root);
        RequireSafeDirectory(menu);
        ValidateExistingLinks(root, menu);
        string folder = Path.Combine(root, hash.Substring(0, 16));
        if (!Directory.Exists(folder)) {
            string stage = Path.GetFullPath(Path.Combine(root, "tmp-" + Guid.NewGuid().ToString("N").Substring(0, 12)));
            string stagePrefix = stage + Path.DirectorySeparatorChar;
            try {
                Directory.CreateDirectory(stage);
                using (var archive = new ZipArchive(zip, ZipArchiveMode.Read, true)) {
                    long totalBytes = 0;
                    int totalFiles = 0;
                    foreach (var entry in archive.Entries) {
                        bool isDir;
                        EntryRelative(entry.FullName, out isDir);
                        if (!isDir) { totalBytes += Math.Max(0, entry.Length); totalFiles++; }
                    }
                    long extractedBytes = 0;
                    int extractedFiles = 0;
                    int lastPercent = -1;
                    foreach (var item in archive.Entries) {
                        bool directory;
                        string relative = EntryRelative(item.FullName, out directory);
                        if (directory) continue;
                        string path = Path.GetFullPath(Path.Combine(stage, relative));
                        if (!path.StartsWith(stagePrefix, StringComparison.OrdinalIgnoreCase))
                            throw new InvalidDataException("安装路径无效。");
                        Directory.CreateDirectory(Path.GetDirectoryName(path));
                        RejectReparseChain(stage, Path.GetDirectoryName(path));
                        item.ExtractToFile(path);
                        if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                            throw new InvalidDataException("安装包含重解析点。");
                        extractedBytes += Math.Max(0, item.Length);
                        extractedFiles++;
                        if (progress != null) {
                            int pct = totalBytes > 0
                                ? Math.Min(88, 5 + (int)((extractedBytes * 83L) / totalBytes))
                                : Math.Min(88, 5 + (extractedFiles * 83) / Math.Max(1, totalFiles));
                            if (pct != lastPercent) {
                                lastPercent = pct;
                                double doneMb = extractedBytes / 1048576.0;
                                double allMb = totalBytes / 1048576.0;
                                progress(pct, String.Format(CultureInfo.InvariantCulture,
                                    "正在解压：{0:F1} / {1:F1} MB（{2}/{3} 个文件）",
                                    doneMb, allMb, extractedFiles, totalFiles));
                            }
                        }
                    }
                }
                if (progress != null) progress(90, "正在校验已解压文件 SHA-256…");
                RejectReparsePoints(stage);
                Verify(stage);
                RejectReparsePoints(stage);
                Directory.Move(stage, folder);
            } catch {
                DeleteStage(stage);
                throw;
            }
        } else {
            if (progress != null) progress(90, "正在复核已安装文件 SHA-256…");
            Verify(folder);
        }
        if (progress != null) progress(96, "正在更新启动入口…");
        if (!IsCurrentLayout(root, menu, folder)) SwitchShortcuts(root, menu, folder);
        if (createDesktopLink && !String.IsNullOrEmpty(desktopDir)) {
            Directory.CreateDirectory(desktopDir);
            RequireSafeDirectory(desktopDir);
            string deskLink = Path.Combine(desktopDir, DesktopLinkName);
            if (File.Exists(deskLink)) {
                try { CheckedTarget(root, deskLink); } catch (IOException) { deskLink = null; }
            }
            if (deskLink != null) {
                string tmpDesk = Path.Combine(desktopDir, "tmp-desk-" + Guid.NewGuid().ToString("N").Substring(0, 12) + ".lnk");
                try {
                    SaveShortcut(tmpDesk, folder, NextUiArgs, Product + " · 微光工作台");
                    if (File.Exists(deskLink)) File.Replace(tmpDesk, deskLink, null);
                    else File.Move(tmpDesk, deskLink);
                } finally {
                    try { if (File.Exists(tmpDesk)) File.Delete(tmpDesk); } catch { }
                }
            }
        }
        WriteInstallManifest(root, folder, hash);
        if (progress != null) progress(100, "安装完成");
        return folder;
    }

    static bool IsHex16(string name) {
        return name != null && name.Length == 16 && AllHex(name);
    }

    static void WriteInstallManifest(string root, string folder, string hash) {
        string path = Path.Combine(root, InstallManifest);
        var lines = new List<string> {
            "# Luma Downloader install manifest (managed files only)",
            "version=" + AppVersion,
            "active=" + Path.GetFileName(folder),
            "sha256=" + hash,
            "dir=" + Path.GetFileName(folder)
        };
        if (File.Exists(path)) {
            foreach (string existing in File.ReadLines(path)) {
                if (existing.StartsWith("dir=", StringComparison.Ordinal)) {
                    string oldDir = existing.Substring(4).Trim();
                    if (IsHex16(oldDir) && !String.Equals(oldDir, Path.GetFileName(folder), StringComparison.OrdinalIgnoreCase))
                        lines.Add("dir=" + oldDir);
                }
            }
        }
        File.WriteAllText(path, String.Join("\n", lines) + "\n", new UTF8Encoding(false));
    }

    static void RegisterUninstallEntry(string root) {
        string exe = Application.ExecutablePath;
        using (RegistryKey key = Registry.CurrentUser.CreateSubKey(UninstallRegistryPath)) {
            if (key == null) return;
            key.SetValue("DisplayName", Product, RegistryValueKind.String);
            key.SetValue("DisplayVersion", AppVersion, RegistryValueKind.String);
            key.SetValue("Publisher", "Luma Downloader Contributors", RegistryValueKind.String);
            key.SetValue("InstallLocation", root, RegistryValueKind.String);
            if (!String.IsNullOrEmpty(exe) && File.Exists(exe)) {
                key.SetValue("UninstallString", "\"" + exe + "\" --uninstall", RegistryValueKind.String);
                key.SetValue("DisplayIcon", exe + ",0", RegistryValueKind.String);
            }
            key.SetValue("NoModify", 1, RegistryValueKind.DWord);
            key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
        }
    }

    static void RemoveUninstallEntry() {
        try {
            Registry.CurrentUser.DeleteSubKeyTree(UninstallRegistryPath, false);
        } catch (ArgumentException) {
        }
    }

    static bool HasProcessUnder(string root) {
        string prefix = Path.GetFullPath(root).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar) + Path.DirectorySeparatorChar;
        int selfPid = Process.GetCurrentProcess().Id;
        foreach (Process proc in Process.GetProcesses()) {
            try {
                if (proc.Id == selfPid) continue;
                string file = proc.MainModule.FileName;
                if (!String.IsNullOrEmpty(file) && file.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
                    return true;
            } catch {
                // Access denied or exited process — ignore unrelated system processes.
            } finally {
                proc.Dispose();
            }
        }
        return false;
    }

    static void DeleteTreeNoReparse(string folder) {
        if (!Directory.Exists(folder)) return;
        if ((File.GetAttributes(folder) & FileAttributes.ReparsePoint) != 0) {
            Directory.Delete(folder, false);
            return;
        }
        foreach (string entry in Directory.EnumerateFileSystemEntries(folder)) {
            FileAttributes attrs = File.GetAttributes(entry);
            if ((attrs & FileAttributes.ReparsePoint) != 0) {
                if ((attrs & FileAttributes.Directory) != 0) Directory.Delete(entry, false);
                else File.Delete(entry);
            } else if ((attrs & FileAttributes.Directory) != 0) {
                DeleteTreeNoReparse(entry);
            } else {
                File.SetAttributes(entry, FileAttributes.Normal);
                File.Delete(entry);
            }
        }
        Directory.Delete(folder, false);
    }

    // Safe per-user uninstall: removes only verified managed shortcuts, managed
    // 16-hex version directories (never following reparse points), staging tmp-*
    // folders and the install manifest. User data (%LOCALAPPDATA%\LinkDownloadDesktop)
    // and downloaded files are never touched.
    public static void Uninstall(string root, string menu, bool removeRegistry) {
        Uninstall(root, menu, removeRegistry, null);
    }

    public static void Uninstall(string root, string menu, bool removeRegistry, string desktopDir) {
        string fullRoot = Path.GetFullPath(root);
        string fullMenu = Path.GetFullPath(menu);
        string rootVol = Path.GetPathRoot(fullRoot);
        string menuVol = Path.GetPathRoot(fullMenu);
        if (String.Equals(fullRoot, rootVol, StringComparison.OrdinalIgnoreCase) ||
            String.Equals(fullMenu, menuVol, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("拒绝卸载磁盘根目录。");

        if (Directory.Exists(fullRoot)) {
            if ((File.GetAttributes(fullRoot) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("安装目录是重解析点，已停止卸载。");
            if (HasProcessUnder(fullRoot))
                throw new IOException("检测到 Luma 正在运行，请先从托盘完全退出后再卸载。");
        }

        if (Directory.Exists(fullMenu) && (File.GetAttributes(fullMenu) & FileAttributes.ReparsePoint) == 0) {
            foreach (string name in ManagedLinks) {
                string linkPath = Path.Combine(fullMenu, name);
                if (!File.Exists(linkPath)) continue;
                try {
                    CheckedTarget(fullRoot, linkPath);
                } catch (IOException) {
                    continue; // Refuse to delete shortcuts that do not belong to this install.
                }
                File.Delete(linkPath);
            }
            string backup = Path.Combine(fullMenu, PreviousBackup);
            if (Directory.Exists(backup)) DeleteTreeNoReparse(backup);
            else if (File.Exists(backup)) File.Delete(backup);
            if (!Directory.EnumerateFileSystemEntries(fullMenu).GetEnumerator().MoveNext())
                Directory.Delete(fullMenu, false);
        }

        if (Directory.Exists(fullRoot)) {
            var managedDirs = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            string manifestPath = Path.Combine(fullRoot, InstallManifest);
            if (File.Exists(manifestPath) && (File.GetAttributes(manifestPath) & FileAttributes.ReparsePoint) == 0) {
                foreach (string line in File.ReadLines(manifestPath)) {
                    if (line.StartsWith("dir=", StringComparison.Ordinal) || line.StartsWith("active=", StringComparison.Ordinal)) {
                        string dirName = line.Substring(line.IndexOf('=') + 1).Trim();
                        if (IsHex16(dirName)) managedDirs.Add(dirName);
                    }
                }
            }

            foreach (string entry in Directory.EnumerateFileSystemEntries(fullRoot)) {
                string itemName = Path.GetFileName(entry);
                FileAttributes attrs = File.GetAttributes(entry);
                if ((attrs & FileAttributes.ReparsePoint) != 0) {
                    // Never recurse into junctions/symlinks; unlink the pointer only if it belongs to staging/managed name.
                    if (managedDirs.Contains(itemName) || itemName.StartsWith("tmp-", StringComparison.OrdinalIgnoreCase)) {
                        if ((attrs & FileAttributes.Directory) != 0) Directory.Delete(entry, false);
                        else File.Delete(entry);
                    }
                    continue;
                }
                if ((attrs & FileAttributes.Directory) != 0) {
                    bool isVersionDir = IsHex16(itemName) && (managedDirs.Contains(itemName) || File.Exists(Path.Combine(entry, "SHA256SUMS.txt")));
                    bool isStageDir = itemName.StartsWith("tmp-", StringComparison.OrdinalIgnoreCase);
                    if (isVersionDir || isStageDir) DeleteTreeNoReparse(entry);
                } else if (String.Equals(itemName, InstallManifest, StringComparison.OrdinalIgnoreCase)) {
                    File.Delete(entry);
                }
            }
            if (!Directory.EnumerateFileSystemEntries(fullRoot).GetEnumerator().MoveNext())
                Directory.Delete(fullRoot, false);
        }

        if (!String.IsNullOrEmpty(desktopDir) && Directory.Exists(desktopDir) &&
            (File.GetAttributes(desktopDir) & FileAttributes.ReparsePoint) == 0) {
            string deskLink = Path.Combine(desktopDir, DesktopLinkName);
            if (File.Exists(deskLink)) {
                bool owned = false;
                try { CheckedTarget(fullRoot, deskLink); owned = true; } catch (IOException) { }
                if (owned) File.Delete(deskLink);
            }
        }
        if (removeRegistry) RemoveUninstallEntry();
    }

    static void Rollback(string root, string menu) {
        RequireSafeDirectory(root);
        RequireSafeDirectory(menu);
        string backup = Path.Combine(menu, PreviousBackup);
        bool backupIsDir = Directory.Exists(backup);
        bool backupIsFile = !backupIsDir && File.Exists(backup);
        if (!backupIsDir && !backupIsFile) throw new IOException("尚无可回退的安装版本。");
        string current = Path.Combine(menu, Name + ".lnk");
        if (!File.Exists(current)) current = Path.Combine(menu, LegacyName + ".lnk");
        CheckedTarget(root, current);

        var restoreOrder = new List<string>();
        var restoreData = new Dictionary<string, byte[]>(StringComparer.OrdinalIgnoreCase);
        string probe = Path.Combine(menu, "tmp-probe-" + Guid.NewGuid().ToString("N").Substring(0, 10) + ".lnk");
        try {
            if (backupIsDir) {
                string backupRoot = Path.GetFullPath(backup);
                string backupPrefix = backupRoot.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar) + Path.DirectorySeparatorChar;
                string manifestPath = Path.Combine(backupRoot, BackupManifest);
                if (!File.Exists(manifestPath)) throw new InvalidDataException("回退记录格式错误。");
                var listed = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                string targetDir = null;
                foreach (string line in File.ReadLines(manifestPath)) {
                    if (line.Length < 67 || line[64] != ' ' || line[65] != ' ' || !AllHex(line.Substring(0, 64)))
                        throw new InvalidDataException("回退记录格式错误。");
                    string name = line.Substring(66);
                    if (!IsManagedName(name)) throw new InvalidDataException("回退记录格式错误。");
                    string file = Path.GetFullPath(Path.Combine(backupRoot, name));
                    if (!file.StartsWith(backupPrefix, StringComparison.OrdinalIgnoreCase) || !File.Exists(file) ||
                        (File.GetAttributes(file) & FileAttributes.ReparsePoint) != 0)
                        throw new InvalidDataException("回退记录不完整。");
                    byte[] data = File.ReadAllBytes(file);
                    if (HashBytes(data) != line.Substring(0, 64)) throw new InvalidDataException("回退记录校验失败。");
                    File.WriteAllBytes(probe, data);
                    string dir = CheckedTarget(root, probe);
                    Verify(dir);
                    if (targetDir == null) targetDir = dir;
                    else if (!String.Equals(targetDir, dir, StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException("回退记录不一致。");
                    if (!listed.Add(name)) throw new InvalidDataException("回退记录格式错误。");
                    restoreOrder.Add(name);
                    restoreData[name] = data;
                }
                if (restoreOrder.Count == 0) throw new InvalidDataException("回退记录为空。");
                foreach (string entry in Directory.EnumerateFileSystemEntries(backupRoot)) {
                    string item = Path.GetFileName(entry);
                    if (String.Equals(item, BackupManifest, StringComparison.OrdinalIgnoreCase) && File.Exists(entry)) continue;
                    if (Directory.Exists(entry) || !listed.Contains(item)) throw new InvalidDataException("回退记录格式错误。");
                }
            } else {
                byte[] data = File.ReadAllBytes(backup);
                File.WriteAllBytes(probe, data);
                string dir = CheckedTarget(root, probe);
                Verify(dir);
                restoreOrder.Add(Name + ".lnk");
                restoreData[Name + ".lnk"] = data;
            }
        } finally {
            if (File.Exists(probe)) File.Delete(probe);
        }

        // Validate the links that are about to be removed (refuse to delete foreign entries)
        // and snapshot them so a failed apply can be undone.
        var snapshot = new Dictionary<string, byte[]>(StringComparer.OrdinalIgnoreCase);
        foreach (string name in ManagedLinks) {
            string path = Path.Combine(menu, name);
            if (!File.Exists(path)) continue;
            CheckedTarget(root, path);
            snapshot[name] = File.ReadAllBytes(path);
        }
        bool backupIsDirNow = Directory.Exists(backup);
        try {
            foreach (string name in ManagedLinks) {
                string path = Path.Combine(menu, name);
                if (File.Exists(path)) File.Delete(path);
            }
            foreach (string name in restoreOrder) {
                File.WriteAllBytes(Path.Combine(menu, name), restoreData[name]);
            }
            foreach (string name in ManagedLinks) {
                string path = Path.Combine(menu, name);
                if (File.Exists(path) && !restoreOrder.Contains(name)) File.Delete(path);
            }
            if (backupIsDirNow) Directory.Delete(backup, true);
            else File.Delete(backup);
        } catch (Exception error) {
            foreach (string name in ManagedLinks) {
                string path = Path.Combine(menu, name);
                try {
                    if (File.Exists(path)) File.Delete(path);
                } catch {
                }
            }
            foreach (var pair in snapshot) {
                try {
                    File.WriteAllBytes(Path.Combine(menu, pair.Key), pair.Value);
                } catch {
                }
            }
            throw new IOException("回退未完成，已恢复原来的快捷方式：" + error.Message, error);
        }
    }

    static string DefaultInstallRoot() {
        string programs = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs");
        string legacyRoot = Path.Combine(programs, "LinkDesktop");
        string legacyMenu = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "LinkDesktop");
        if (HasExistingInstall(legacyRoot, legacyMenu)) return legacyRoot;
        return Path.Combine(programs, "LumaDownloader");
    }

    static string LaunchLuma(string folder) {
        string exe = Path.Combine(folder, Entry);
        if (!File.Exists(exe)) return "未找到启动文件：" + exe;
        var psi = new ProcessStartInfo {
            FileName = exe,
            Arguments = NextUiArgs,
            WorkingDirectory = folder,
            UseShellExecute = false
        };
        psi.EnvironmentVariables.Remove("PYTHONHOME");
        psi.EnvironmentVariables.Remove("PYTHONPATH");
        psi.EnvironmentVariables["PYTHONNOUSERSITE"] = "1";
        psi.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"] = "1";
        Process.Start(psi);
        return null;
    }

    static string InstallEmbedded(string root, string menu, bool registerUninstall, bool createDesktopLink, string desktopDir, Action<int, string> progress) {
        var assembly = Assembly.GetExecutingAssembly();
        string folder;
        using (var zip = assembly.GetManifestResourceStream("bundle"))
        using (var reader = new StreamReader(assembly.GetManifestResourceStream("sha256")))
            folder = Install(zip, reader.ReadToEnd().Trim(), root, menu, createDesktopLink, desktopDir, progress);
        if (registerUninstall) RegisterUninstallEntry(root);
        return folder;
    }

    static bool HasExistingInstall(string root, string menu) {
        if (File.Exists(Path.Combine(root, InstallManifest))) return true;
        foreach (string name in ManagedLinks)
            if (File.Exists(Path.Combine(menu, name))) return true;
        return false;
    }

    static string FriendlyError(Exception error) {
        if (error == null) return "操作失败。";
        string msg = error.Message ?? "";
        int hr = error.HResult & 0xFFFF;
        bool isLockOrAccess = error is UnauthorizedAccessException ||
            (error is IOException && (hr == 5 || hr == 32 || hr == 33));
        if (isLockOrAccess) {
            return "文件写入或替换被拒绝，多半是杀毒软件（360、火绒、电脑管家等）正在查杀拦截，或有残留程序占用。\n\n"
                + "请先确认已从托盘退出 Luma，等待几秒后重试；如仍失败，可暂时退出杀毒软件后重试。请勿强行跳过。\n\n"
                + "系统原因：" + msg;
        }
        return msg;
    }

    static int ShowSetup(string root, string menu, bool startInUninstallMode) {
        string desktopDir = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        Application.EnableVisualStyles();
        using (var window = new Form()) {
            window.Text = Product + " · Windows";
            window.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            window.Font = new Font("Microsoft YaHei UI", 10);
            window.StartPosition = FormStartPosition.CenterScreen;
            window.FormBorderStyle = FormBorderStyle.FixedDialog;
            window.MaximizeBox = false;
            window.ClientSize = new Size(512, 260);
            var title = new Label { Left=24, Top=20, Width=464, Height=34,
                Font=new Font(window.Font.FontFamily, 14, FontStyle.Bold),
                Text=startInUninstallMode ? "卸载 " + Product : "安装 " + Product };
            var note = new Label { Left=24, Top=62, Width=464, Height=68,
                Text=startInUninstallMode
                    ? "仅移除程序文件与自有快捷方式。\n用户设置、历史库和已下载文件会全部保留。\n" + root
                    : "免管理员安装，自带运行环境。已有设置和下载文件会保留。\n" + root,
                AutoEllipsis=true };
            var desktopCheck = new CheckBox { Left=24, Top=136, Width=300, Height=24,
                Text="创建桌面快捷方式（Luma）", Checked=true, Visible=!startInUninstallMode };
            var status = new Label { Left=24, Top=162, Width=464, Height=20,
                ForeColor=Color.FromArgb(80, 90, 105), Text="", Visible=false, AutoEllipsis=true };
            var bar = new ProgressBar { Left=24, Top=184, Width=464, Height=10,
                Style=ProgressBarStyle.Continuous, Minimum=0, Maximum=100, Value=0, Visible=false };
            string backupPath = Path.Combine(menu, PreviousBackup);
            var back = new Button { Left=24, Top=204, Width=108, Height=36, Text="回退上一版",
                Visible=!startInUninstallMode && (File.Exists(backupPath) || Directory.Exists(backupPath)) };
            var uninstallBtn = new Button { Left=140, Top=204, Width=82, Height=36, Text="卸载",
                Visible=startInUninstallMode || HasExistingInstall(root, menu) };
            var cancel = new Button { Left=266, Top=204, Width=88, Height=36, Text="取消", DialogResult=DialogResult.Cancel };
            var start = new Button { Left=364, Top=204, Width=124, Height=36, Text="安装或升级", Visible=!startInUninstallMode };
            var launch = new Button { Left=364, Top=204, Width=124, Height=36, Text="立即打开 Luma", Visible=false };
            if (startInUninstallMode) { uninstallBtn.Left = 364; uninstallBtn.Width = 124; uninstallBtn.Text = "确认卸载"; }
            window.Controls.AddRange(new Control[]{title,note,desktopCheck,status,bar,back,uninstallBtn,cancel,start,launch});
            window.CancelButton = cancel;
            bool busy = false;
            int result = 0;
            string installedFolder = null;
            window.FormClosing += (sender,e) => { if (busy) e.Cancel=true; };
            Action<string> run = action => {
                if (busy) return;
                busy=true;
                bool wantDesktop = desktopCheck.Checked;
                start.Visible=back.Visible=uninstallBtn.Visible=cancel.Visible=desktopCheck.Visible=launch.Visible=false;
                bar.Style = action=="install" ? ProgressBarStyle.Continuous : ProgressBarStyle.Marquee;
                bar.Value = 0;
                bar.Visible=true;
                status.Text = action=="install" ? "准备中…" : "";
                status.Visible = action=="install";
                title.Text=action=="uninstall" ? "正在卸载" : (action=="rollback" ? "正在回退" : "正在安装");
                note.Text=action=="uninstall"
                    ? "正在移除程序文件与快捷方式，保留用户数据。"
                    : "正在校验并部署程序文件，请稍候。";
                var worker = new Thread(() => {
                    string failure=null;
                    string folderOut=null;
                    try {
                        if (action=="uninstall") Uninstall(root, menu, true, desktopDir);
                        else if (action=="rollback") Rollback(root, menu);
                        else folderOut = InstallEmbedded(root, menu, true, wantDesktop, desktopDir, (pct, msg) => {
                            try {
                                window.BeginInvoke((Action)(() => {
                                    bar.Value = Math.Max(0, Math.Min(100, pct));
                                    status.Text = msg;
                                }));
                            } catch { }
                        });
                    } catch (Exception error) { failure=FriendlyError(error); }
                    window.BeginInvoke((Action)(() => {
                        busy=false;
                        installedFolder = folderOut;
                        result=failure==null ? 0 : 1;
                        title.Text=failure==null
                            ? (action=="uninstall" ? "卸载完成" : (action=="rollback" ? "已回退到上一版" : "安装完成"))
                            : "未能完成操作";
                        note.Text=failure ?? (action=="uninstall"
                            ? "程序文件与快捷方式已移除；用户设置与下载文件已保留。"
                            : (action=="install"
                                ? "已准备就绪！点击「立即打开 Luma」即可开始使用，也可随时从开始菜单打开。"
                                : "请从开始菜单打开「" + Name + "」。"));
                        bar.Visible=false;
                        status.Visible=false;
                        if (failure == null && action == "install" && installedFolder != null) {
                            cancel.Left = 266; cancel.Text = "稍后打开"; cancel.Visible = true;
                            launch.Visible = true;
                            window.AcceptButton = launch;
                        } else {
                            cancel.Left = 396; cancel.Text = "关闭"; cancel.Visible = true;
                        }
                    }));
                });
                worker.SetApartmentState(ApartmentState.STA);
                worker.Start();
            };
            start.Click += (sender,e) => run("install");
            back.Click += (sender,e) => run("rollback");
            launch.Click += (sender,e) => {
                if (installedFolder != null) {
                    string err = LaunchLuma(installedFolder);
                    if (err != null) MessageBox.Show(window, err, Name, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                }
                window.Close();
            };
            uninstallBtn.Click += (sender,e) => {
                if (!startInUninstallMode && MessageBox.Show(window,
                    "仅移除程序文件与自有快捷方式，设置、历史记录和下载文件会保留。确定继续吗？",
                    "卸载 " + Name, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return;
                run("uninstall");
            };
            window.ShowDialog();
            return result;
        }
    }

    [STAThread]
    static int Main(string[] args) {
        bool test = args.Length == 2 && args[0] == "--verify-install";
        bool testDesktop = args.Length == 2 && args[0] == "--verify-install-desktop";
        bool testUpgrade = args.Length == 2 && args[0] == "--verify-upgrade";
        bool testRollback = args.Length == 2 && args[0] == "--verify-rollback";
        bool testUninstall = args.Length == 2 && args[0] == "--verify-uninstall";
        bool silentUpdate = args.Length == 4 && args[0] == "--silent-update";
        bool interactiveUninstall = args.Length == 1 && args[0] == "--uninstall";
        bool headless = test || testDesktop || testUpgrade || testRollback || testUninstall || silentUpdate;
        string errorLog = null;
        try {
            string root = DefaultInstallRoot();
            string menu = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "LinkDesktop");
            string desktopDir = null;
            if (silentUpdate) {
                root = Path.GetFullPath(args[1]);
                menu = Path.GetFullPath(args[2]);
                errorLog = Path.Combine(root, UpdateErrorLog);
                bool relaunch = args[3] == "1" || String.Equals(args[3], "true", StringComparison.OrdinalIgnoreCase);
                string active = InstallEmbedded(root, menu, false, false, null, null);
                if (relaunch) LaunchLuma(active);
                return 0;
            }
            if (headless) {
                string scratch = Path.GetFullPath(args[1]);
                errorLog = scratch + ".error.txt";
                if ((test || testDesktop) && Directory.Exists(scratch)) return 2;
                if ((testUpgrade || testRollback || testUninstall) && !Directory.Exists(scratch)) return 2;
                if (testUpgrade || testRollback || testUninstall) {
                    string volume = Path.GetPathRoot(scratch);
                    if (String.Equals(volume, scratch, StringComparison.OrdinalIgnoreCase) ||
                        (File.GetAttributes(scratch) & FileAttributes.ReparsePoint) != 0)
                        return 2;
                }
                root = Path.Combine(scratch, "Programs");
                menu = Path.Combine(scratch, "Menu");
                desktopDir = Path.Combine(scratch, "Desktop");
            }
            if (!headless) return ShowSetup(root, menu, interactiveUninstall);
            if (testRollback) Rollback(root, menu);
            else if (testUninstall) Uninstall(root, menu, false, desktopDir);
            else InstallEmbedded(root, menu, false, testDesktop, desktopDir, null);
            return 0;
        } catch (Exception error) {
            if (headless && errorLog != null) File.WriteAllText(errorLog, error.ToString());
            else MessageBox.Show(FriendlyError(error), Name, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
