#if YQK_WORKER
// Built separately and embedded in Yiqikan.exe. No command line, WebView, URL,
// Python runtime or configurable destination. All paths are relative to this
// host's own backups/YQK-update-<nonce> directory.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace Yiqikan
{
    internal sealed class UpdateWorker
    {
        const string Manifest = "tools/managed.json";
        const string Exe = "Yiqikan.exe";
        const int MB = 1024 * 1024;
        static readonly string[] MediaTools = { "app/mpv.exe", "app/yt-dlp.exe" };
        static readonly string[] Required = { Exe, "desktop.json", "interface/index.html", "app/python/python.exe",
            "app/portable_config/mpv.conf", "tools/doctor.py", "app/mpv.exe", "app/yt-dlp.exe" };
        static readonly string[] Top = { Exe, "desktop.json", "LICENSE", "Microsoft.Web.WebView2.Core.dll",
            "Microsoft.Web.WebView2.WinForms.dll", "WebView2Loader.dll", "setup_media.py", "Setup.cmd",
            "像素工坊.html", "安利票根工坊.html", "先读我.txt", "选择播放器.cmd" };
        static readonly JavaScriptSerializer Json = new JavaScriptSerializer { MaxJsonLength = MB, RecursionLimit = 8 };
        static readonly UTF8Encoding Utf8 = new UTF8Encoding(false, true);
        static readonly Regex VersionTag = new Regex(@"\Av(0|[1-9]\d{0,6})(\.(0|[1-9]\d{0,6})){2}\z");
        readonly string root, work, stage, backup;
        Dictionary<string, string> before, after;
        readonly List<string> changes = new List<string>();
        readonly HashSet<string> staged = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        readonly List<string> copied = new List<string>();
        bool committed;

        internal UpdateWorker(string dir)
        {
            work = Path.GetFullPath(dir).TrimEnd('\\');
            var area = Directory.GetParent(work);
            Check(area.Name == "backups" && Regex.IsMatch(Path.GetFileName(work), @"\AYQK-update-[a-f0-9]{32}\z")
                && Native.LocalAttributes(work).HasValue);
            root = area.Parent.FullName;
            stage = Path.Combine(work, "stage");
            backup = Path.Combine(work, "Program-before");
        }

        static void Check(bool ok) { if (!ok) throw new InvalidDataException(); }

        static void Name(string name)
        {
            Check(!string.IsNullOrEmpty(name) && name.Length <= 180 && name.IndexOfAny(new[] { '\\', ':', '~' }) < 0
                && !Regex.IsMatch(name, @"[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]"));
            var parts = name.Split('/');
            Check(Top.Contains(name) || (parts.Length > 1 &&
                (parts[0] == "interface" || parts[0] == "licenses" || parts[0] == "tools" ||
                 name.StartsWith("app/python/", StringComparison.Ordinal) ||
                 name.StartsWith("app/portable_config/", StringComparison.Ordinal))) || MediaTools.Contains(name));
            foreach (string part in parts)
                Check(part.Length != 0 && part == part.TrimEnd(' ', '.') && part.IndexOfAny(Path.GetInvalidFileNameChars()) < 0 &&
                    !Regex.IsMatch(part.Split('.')[0].TrimEnd(), @"\A(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[0-9¹²³]|LPT[0-9¹²³])\z",
                        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant));
        }

        // Only walk checked local directories. In particular, a missing leaf under
        // an existing junction must never be treated as a safe new destination.
        static string At(string dir, string name, bool createParents = false)
        {
            Name(name);
            Check(Native.LocalAttributes(dir).HasValue);
            string file = Path.Combine(dir, name.Replace('/', '\\'));
            string part = dir;
            foreach (string component in name.Split('/'))
            {
                part = Path.Combine(part, component);
                FileAttributes flags;
                try { flags = File.GetAttributes(part); }
                catch (FileNotFoundException) { if (!createParents || part == file) break; flags = Directory.CreateDirectory(part).Attributes; }
                catch (DirectoryNotFoundException) { if (!createParents || part == file) break; flags = Directory.CreateDirectory(part).Attributes; }
                Check((flags & (FileAttributes.ReparsePoint | FileAttributes.Device | FileAttributes.Offline)) == 0
                    && flags.HasFlag(FileAttributes.Directory) == (part != file));
            }
            return file;
        }

        static string Digest(Stream input)
        {
            using (var sha = SHA256.Create())
                return BitConverter.ToString(sha.ComputeHash(input)).Replace("-", "").ToLowerInvariant();
        }

        static string Hash(string file)
        {
            using (var s = File.Open(file, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                Check(Native.SingleLink(s) && s.Length <= 128L * MB);
                return Digest(s);
            }
        }

        static Dictionary<string, object> Read(string dir, string name)
        {
            string file = At(dir, name);
            Check(new FileInfo(file).Length <= MB);
            return Json.Deserialize<Dictionary<string, object>>(File.ReadAllText(file, Utf8));
        }

        static Dictionary<string, string> Inventory(string dir)
        {
            var data = Read(dir, Manifest);
            var files = data["sha256"] as Dictionary<string, object>;
            Check(data.Count == 2 && object.Equals(data["version"], 1) && files != null && files.Count <= 512);
            var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase) { Manifest };
            var result = new Dictionary<string, string>();
            foreach (var item in files)
            {
                Name(item.Key);
                var value = item.Value as string;
                Check(names.Add(item.Key) && value != null && Regex.IsMatch(value, @"\A[a-f0-9]{64}\z"));
                result.Add(item.Key, value);
            }
            Check(Required.All(result.ContainsKey));
            // Both media binaries are separate optional installations, even if
            // the release manifest contains their pinned hashes.
            foreach (string player in MediaTools) result.Remove(player);
            result.Add(Manifest, Hash(At(dir, Manifest)));
            return result;
        }

        void Unpack(string version, string expected)
        {
            string archive = Path.Combine(work, "package.zip");
            Check(Native.LocalAttributes(archive).HasValue && !Directory.Exists(stage));
            Directory.CreateDirectory(stage);
            string prefix = "Yiqikan-" + version + "-Win64-Online/";
            using (var input = File.Open(archive, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                Check(Native.SingleLink(input) && input.Length <= 256L * MB && Digest(input) == expected);
                input.Position = 0;
                using (var zip = new ZipArchive(input, ZipArchiveMode.Read))
                {
                    Check(zip.Entries.Count <= 514);
                    long total = 0;
                    var buffer = new byte[65536];
                    foreach (var entry in zip.Entries)
                    {
                        int kind = (entry.ExternalAttributes >> 16) & 0xf000;
                        Check(entry.FullName.StartsWith(prefix, StringComparison.Ordinal) &&
                            (kind == 0 || kind == 0x8000) && (entry.ExternalAttributes & 0x450) == 0 &&
                            entry.Length <= 128L * MB && (total += entry.Length) <= 512L * MB);
                        string name = entry.FullName.Substring(prefix.Length);
                        if (name == "media/SyncCheck.mkv") continue;
                        Check(!MediaTools.Contains(name) && !staged.Contains(name));
                        using (var output = new FileStream(At(stage, name, true), FileMode.CreateNew, FileAccess.Write))
                        using (var stream = entry.Open())
                        {
                            staged.Add(name);
                            long left = entry.Length;
                            int size;
                            while ((size = stream.Read(buffer, 0, buffer.Length)) != 0)
                            {
                                Check((left -= size) >= 0);
                                output.Write(buffer, 0, size);
                            }
                            Check(left == 0);
                        }
                    }
                }
            }
            after = Inventory(stage);
            Check(staged.SetEquals(after.Keys) && after.ContainsKey("Setup.cmd") && after.ContainsKey("setup_media.py"));
            Verify(stage, after);
        }

        static void Verify(string dir, Dictionary<string, string> entries)
        {
            foreach (var pair in entries) Check(Hash(At(dir, pair.Key)) == pair.Value);
        }

        internal void Prepare(string installed, string version, string digest)
        {
            Check(VersionTag.IsMatch(version) && VersionTag.IsMatch(installed) &&
                new Version(version.Substring(1)) > new Version(installed.Substring(1)));
            Unpack(version, digest);
            var incoming = Read(stage, "desktop.json");
            Check("v" + incoming["app_version"] == version && (string)incoming["data"] == "data"
                && (string)incoming["ui"] == "interface" && (string)incoming["mpv"] == "app/mpv.exe");
            before = Inventory(root);
            var current = Read(root, "desktop.json");
            Check("v" + current["app_version"] == installed);
            // The public ZIP is dual-window. Preserve an original single-window
            // installation and account for this one local edit in the inventory.
            if (!current.ContainsKey("windows") && incoming.Remove("windows"))
            {
                string config = At(stage, "desktop.json");
                File.WriteAllText(config, Json.Serialize(incoming), Utf8);
                var inventory = Read(stage, Manifest);
                ((Dictionary<string, object>)inventory["sha256"])["desktop.json"] = after["desktop.json"] = Hash(config);
                File.WriteAllText(At(stage, Manifest), Json.Serialize(inventory), Utf8);
                after[Manifest] = Hash(At(stage, Manifest));
            }
            Check(!Directory.Exists(backup));
            Directory.CreateDirectory(backup);
            foreach (var item in before)
            {
                string file = At(root, item.Key);
                if (Hash(file) != item.Value) throw new IOException("modified");
                File.Copy(file, At(backup, item.Key, true));
                copied.Add(item.Key);
            }
            Verify(backup, before);
            foreach (string name in after.Keys)
                if (!before.ContainsKey(name)) Check(!File.Exists(At(root, name)));
        }

        static void Retry(Action action)
        {
            for (int attempt = 0; ; attempt++)
            {
                try { action(); return; }
                catch (IOException) { if (attempt >= 12) throw; }
                catch (UnauthorizedAccessException) { if (attempt >= 12) throw; }
                Thread.Sleep(200);
            }
        }

        // Staging, backup and installation are on one volume. A throw leaves
        // the previous file in place. Never recurse over the installation.
        static void Put(string source, string destination, bool replace)
        {
            if (replace) File.Replace(source, destination, null, true);
            else File.Move(source, destination);
        }

        internal void Apply(Action restart)
        {
            Verify(stage, after);
            Verify(backup, before);
            Verify(root, before);
            var order = before.Keys.Union(after.Keys).OrderBy(n => n == Manifest ? 2 : n == Exe ? 1 : 0);
            foreach (string name in order)
            {
                string oldHash, newHash;
                bool old = before.TryGetValue(name, out oldHash);
                bool update = after.TryGetValue(name, out newHash);
                if (oldHash == newHash) continue;
                Retry(() =>
                {
                    string target = At(root, name, true);
                    Check(old ? Hash(target) == oldHash : !File.Exists(target));
                    if (update)
                    {
                        string file = At(stage, name);
                        Check(Hash(file) == newHash);
                        Put(file, target, old);
                    }
                    else File.Delete(target);
                });
                changes.Add(name);
            }
            Verify(root, after);
            restart();
        }

        internal bool Restore()
        {
            bool success = true;
            for (int i = changes.Count - 1; i >= 0; i--)
            {
                string name = changes[i];
                try
                {
                    Retry(() =>
                    {
                        string target = At(root, name);
                        bool exists = File.Exists(target);
                        if (exists) Check(after.ContainsKey(name) && Hash(target) == after[name]);
                        if (!before.ContainsKey(name)) { if (exists) File.Delete(target); return; }
                        string restore = At(stage, name, true);
                        if (!File.Exists(restore)) File.Copy(At(backup, name), restore);
                        Check(Hash(restore) == before[name]);
                        Put(restore, target, exists);
                    });
                }
                catch (Exception) { success = false; } // still restore all other files
            }
            try { Verify(root, before); }
            catch (Exception) { return false; }
            return success;
        }

        void Restart()
        {
            using (var next = Process.Start(new ProcessStartInfo(Path.Combine(root, Exe))
                { WorkingDirectory = root, UseShellExecute = false }))
                Check(next != null && (!next.WaitForExit(1500) || next.ExitCode == 0));
        }

        void Status(string text)
        {
            try { File.AppendAllText(Path.Combine(work, "update.log"), text + Environment.NewLine, Utf8); }
            catch (Exception) { }
        }

        static void Reply(string message)
        {
            Console.WriteLine(message);
            Console.Out.Flush();
        }

        int Run()
        {
            string[] hello = (Console.ReadLine() ?? "").Split(' ');
            Check(hello.Length == 4);
            using (var parent = Process.GetProcessById(int.Parse(hello[0])))
            using (var guard = new FileStream(Path.Combine(root, "backups", ".updating"),
                FileMode.CreateNew, FileAccess.ReadWrite, FileShare.None, 1, FileOptions.DeleteOnClose))
            {
                Check(parent.MainModule.FileName.Equals(Path.Combine(root, Exe), StringComparison.OrdinalIgnoreCase));
                Prepare(hello[1], hello[2], hello[3]);
                Reply("READY");
                if (Console.ReadLine() != "INSTALL") return 0; // cancelled, closed or crashed before consent
                committed = true;
                Reply("WAITING");
                if (!parent.WaitForExit(60000)) { Status("EXIT_TIMEOUT"); return 2; }
                try
                {
                    // Never swap a program still mapped by another running instance.
                    Retry(() => { using (File.Open(At(root, Exe), FileMode.Open, FileAccess.ReadWrite, FileShare.None)) { } });
                }
                catch (Exception)
                {
                    Status("BUSY");
                    MessageBox.Show("程序仍被占用，尚未更新。请关闭其他一起看窗口后再试。", "一起看 · 更新");
                    return 2;
                }
                try
                {
                    Apply(Restart);
                    Status("OK " + hello[2]);
                    return 0;
                }
                catch (Exception error)
                {
                    bool restored = Restore();
                    Status((restored ? "ROLLED_BACK " : "RESTORE_FAILED ") + error.GetType().Name);
                    if (restored)
                    {
                        try { Restart(); }
                        catch (Exception) { Status("RESTART_FAILED"); }
                    }
                    MessageBox.Show(restored ? "未能完成更新，已保留旧版。请关闭其他一起看窗口后再试。" :
                        "未能完整还原。请暂勿打开一起看，旧程序备份在 backups 下的 Program-before 目录。",
                        "一起看 · 更新", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    return 3;
                }
            }
        }

        // Clean only inventoried staging copies. Never traverse untrusted trees.
        static void Discard(string dir, ICollection<string> inventory)
        {
            try
            {
                if (inventory.Count != 0 && Native.LocalAttributes(dir).HasValue)
                {
                    var folders = new HashSet<string>();
                    foreach (string name in inventory)
                    {
                        string file = At(dir, name);
                        if (File.Exists(file)) File.Delete(file);
                        for (string parent = Path.GetDirectoryName(file); parent != dir; parent = Path.GetDirectoryName(parent))
                            folders.Add(parent);
                    }
                    foreach (string folder in folders.OrderByDescending(s => s.Length))
                        if (Directory.Exists(folder)) Directory.Delete(folder, false);
                    Directory.Delete(dir, false);
                }
            }
            catch (Exception) { }
        }

        void Cleanup()
        {
            try { if (Native.LocalAttributes(work).HasValue) File.Delete(Path.Combine(work, "package.zip")); }
            catch (Exception) { }
            Discard(stage, staged);
            if (!committed) Discard(backup, copied);
        }

        [STAThread]
        static int Main()
        {
            // The inbox compiler targets .NET 4.0 by default. Opt into the
            // installed .NET 4.8 runtime's long-path handling for backup files.
            AppContext.SetSwitch("Switch.System.IO.UseLegacyPathHandling", false);
            AppContext.SetSwitch("Switch.System.IO.BlockLongPaths", false);
            UpdateWorker worker = null;
            try
            {
                worker = new UpdateWorker(AppDomain.CurrentDomain.BaseDirectory);
                return worker.Run();
            }
            catch (Exception ex)
            {
                string code = ex is InvalidDataException ? "BAD_PACKAGE" : "BACKUP_FAILED";
                if (worker != null) worker.Status(code + " " + ex.GetType().Name);
                try { Reply(code); } catch (IOException) { }
                return 1;
            }
            finally { if (worker != null) worker.Cleanup(); }
        }
    }
}
#endif
