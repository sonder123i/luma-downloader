// Compile alongside scripts/WindowsSetup.cs with /main:WindowsSetupTest.
using System;
using System.IO;
using System.Security.Cryptography;

class WindowsSetupTest {
    static string root, menu;
    static string Install(string zipPath) {
        using (var zip = File.OpenRead(zipPath))
        using (var sha = SHA256.Create()) {
            var hash = BitConverter.ToString(sha.ComputeHash(zip)).Replace("-", "").ToLowerInvariant();
            zip.Position = 0;
            WindowsSetup.Install(zip, hash, root, menu);
            return Path.Combine(root, hash.Substring(0, 16));
        }
    }
    static void Check(string expected) {
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell", true));
        dynamic link = shell.CreateShortcut(Directory.GetFiles(menu, "*.lnk")[0]);
        if (link.WorkingDirectory != expected || link.TargetPath != Path.Combine(expected, @"runtime\python\pythonw.exe"))
            throw new Exception("Wrong active installation");
    }
    [STAThread]
    static int Main(string[] args) {
        try {
            string scratch = Path.GetFullPath(args[0]);
            if (Directory.Exists(scratch)) throw new IOException("Use a fresh test directory");
            root = Path.Combine(scratch, "Programs");
            menu = Path.Combine(scratch, "Menu");
            string old = Install(args[1]);
            Check(old);
            Console.WriteLine("PASS initial installation");
            try {
                using (var bad = new MemoryStream(new byte[]{1,2,3}))
                    WindowsSetup.Install(bad, new string('0',64), root, menu);
                throw new Exception("Corrupt bundle accepted");
            } catch (InvalidDataException) {}
            Check(old);
            Console.WriteLine("PASS bad hash preserved previous shortcut");
            string next = Install(args[2]);
            Check(next);
            if (next == old || !Directory.Exists(old)) throw new Exception("Previous version missing");
            Console.WriteLine("PASS upgrade");
            Install(args[2]);
            Check(next);
            Console.WriteLine("PASS repeat install");
            WindowsSetup.Rollback(root,menu);
            Check(old);
            Console.WriteLine("PASS rollback");
            return 0;
        } catch (Exception error) {
            Console.Error.WriteLine(error);
            return 1;
        }
    }
}
