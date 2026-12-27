using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32.SafeHandles;

namespace Yiqikan
{
    // 发现候选只读文件元数据。只有本机窗口确认后，才可探测或保存外部程序。
    static class PlayerChoice
    {
        static readonly string[] Names = { "mpv.exe", "vlc.exe", "mpc-hc.exe", "mpc-hc64.exe",
            "mpc-be.exe", "mpc-be64.exe", "mpvnet.exe", "mpv.net.exe" };
        static readonly byte[] SessionKey = Guid.NewGuid().ToByteArray();
        static readonly Regex Device = new Regex(@"^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[0-9¹²³]|LPT[0-9¹²³])$",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

        public static string ConfigFile(string data) { return Path.Combine(data, "player.json"); }

        public static string Kind(string path)
        {
            if (string.IsNullOrEmpty(path)) return null;
            string name = path.Substring(Math.Max(path.LastIndexOf('\\'), path.LastIndexOf('/')) + 1);
            switch (name.ToLowerInvariant())
            {
                case "mpv.exe": return "mpv";
                case "vlc.exe": return "vlc";
                case "mpc-hc.exe": case "mpc-hc64.exe": return "mpc-hc";
                case "mpc-be.exe": case "mpc-be64.exe": return "mpc-be";
                default: return null;
            }
        }

        [StructLayout(LayoutKind.Sequential)]
        struct FileInfoByHandle
        {
            public uint Attributes, CreatedLow, CreatedHigh, AccessLow, AccessHigh, WriteLow, WriteHigh;
            public uint Volume, SizeHigh, SizeLow, Links, IndexHigh, IndexLow;
        }

        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool GetFileInformationByHandle(SafeFileHandle file, out FileInfoByHandle info);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
        static extern bool GetBinaryType(string path, out uint type);

        static bool Local(string path, bool directory = false)
        {
            try
            {
                if (string.IsNullOrEmpty(path) || path.Length > 259 || !Regex.IsMatch(path, @"^[A-Za-z]:\\") ||
                    path.IndexOf(':', 2) >= 0 || Regex.IsMatch(path, @"[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]")) return false;
                string current = path.Substring(0, 3);
                var drive = new DriveInfo(current).DriveType;
                if (drive != DriveType.Fixed && drive != DriveType.Removable && drive != DriveType.Ram) return false;
                // 逐层检查，不能先对完整路径调用 File.Exists 穿过联接点。
                foreach (string part in path.Substring(3).Split('\\'))
                {
                    if (part.Length == 0 || part != part.TrimEnd(' ', '.') || part.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 ||
                        Device.IsMatch(part.Split('.')[0].TrimEnd())) return false;
                    current = Path.Combine(current, part);
                    var flags = File.GetAttributes(current);
                    if ((flags & (FileAttributes.ReparsePoint | FileAttributes.Device | FileAttributes.Offline)) != 0 ||
                        flags.HasFlag(FileAttributes.Directory) != (directory || current != path)) return false;
                }
                // GetFullPath expands valid 8.3 components (e.g. TEMP under ADMINI~1).
                // Check the expanded name too, after rejecting links and traversal.
                var full = Path.GetFullPath(path);
                if (path != full && (path.IndexOf('~') < 0 || (!directory &&
                    !Path.GetFileName(full).Equals(Path.GetFileName(path), StringComparison.OrdinalIgnoreCase)))) return false;
                if (directory) return true;
                FileInfoByHandle info;
                using (var input = File.Open(path, FileMode.Open, FileAccess.Read, FileShare.Read))
                {
                    if (!GetFileInformationByHandle(input.SafeFileHandle, out info) || info.Links != 1) return false;
                    // 与 Setup 一样，只读文件头确认 Win32 / Win64。程序来源由用户在本机核实。
                    uint type;
                    return !path.EndsWith(".exe", StringComparison.OrdinalIgnoreCase) ||
                        (GetBinaryType(path, out type) && (type == 0 || type == 6));
                }
            }
            catch (Exception) { return false; }
        }

        public static string SavedPath(string data)
        {
            try
            {
                string file = ConfigFile(data);
                if (!Local(file)) return null;
                using (var stream = File.OpenRead(file))
                using (var reader = new BinaryReader(stream))
                {
                    var bytes = reader.ReadBytes(8193);
                    if (bytes.Length > 8192) return null;
                    var entry = Json.Dict(Json.Parse(new UTF8Encoding(false, true).GetString(bytes).TrimStart('\uFEFF')));
                    string path = Json.Str(entry, "path"), engine = Kind(path);
                    return entry.Count == 2 && engine != null && engine == Json.Str(entry, "engine") && Local(path) ? path : null;
                }
            }
            catch (Exception) { return null; }
        }

        // 每次启动的标识不同。选择时重新发现候选，不能按网页提供的路径或序号取程序。
        class Candidate
        {
            public string Path, Source, Id;
            public Candidate(string path, string source)
            {
                Path = path;
                Source = source;
                using (var mac = new HMACSHA256(SessionKey))
                    Id = BitConverter.ToString(mac.ComputeHash(Encoding.UTF8.GetBytes(path)), 0, 16).Replace("-", "").ToLowerInvariant();
            }
        }

        static List<Candidate> Find(string saved, string bundled)
        {
            var found = new List<Candidate>();
            var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase) { bundled };
            if (saved != null && seen.Add(saved)) found.Add(new Candidate(saved, "saved"));
            var folders = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            Action<string, string> scan = delegate(string folder, string source)
            {
                folder = folder.Trim().Trim('"').TrimEnd('\\');
                if (!folders.Add(folder) || !Local(folder, true)) return;
                foreach (var name in Names)
                {
                    string path = Path.Combine(folder, name);
                    if (seen.Add(path) && File.Exists(path) && Local(path)) found.Add(new Candidate(path, source));
                }
            };
            foreach (var root in new[] { Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs") })
                foreach (var sub in new[] { "mpv", "mpv.net", "mpvnet", @"VideoLAN\VLC", "MPC-HC", "MPC-HC x64",
                    "MPC-BE", "MPC-BE x64", @"K-Lite Codec Pack\MPC-HC64", @"K-Lite Codec Pack\MPC-HC" })
                    scan(Path.Combine(root, sub), "common");
            int remaining = 128;
            foreach (string folder in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';'))
            {
                if (--remaining < 0 || found.Count >= 32) break;
                scan(folder, "path");
            }
            return found;
        }

        internal static bool Bundled(string path) { return Kind(path) == "mpv" && Local(path); }

        public static Dictionary<string, object> List(string data, string bundled)
        {
            string saved = SavedPath(data);
            if (string.Equals(saved, bundled, StringComparison.OrdinalIgnoreCase)) saved = null;
            var items = new List<object>();
            foreach (var c in Find(saved, bundled))
            {
                string engine = Kind(c.Path);
                string label = engine == "mpv" ? "mpv" : engine == null ? "mpv.net" : engine.ToUpperInvariant();
                items.Add(Json.Obj("id", c.Id, "engine", engine ?? "mpv.net", "label", label,
                    "source", c.Source, "supported", engine != null, "selected", c.Source == "saved"));
            }
            return Json.Obj("saved", Kind(saved) ?? "bundled", "bundled", Bundled(bundled), "candidates", items);
        }

        static Process Launch(string path, string arguments)
        {
            return Process.Start(new ProcessStartInfo(path, "--no-config " + arguments) {
                UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Path.GetDirectoryName(path),
                RedirectStandardOutput = true, RedirectStandardError = true
            });
        }

        static void Stop(Process p)
        {
            try { if (!p.HasExited) { p.Kill(); p.WaitForExit(500); } }
            catch (Exception) { }
        }

        internal static bool Compatible(string version)
        {
            // mpv 0.38 added the playlist-index argument used by loadfile.
            var match = Regex.Match(version ?? "", @"\Ampv v?(\d{1,3})\.(\d{1,3})(?:[.\s-]|$)");
            return match.Success && (int.Parse(match.Groups[1].Value) > 0 ||
                int.Parse(match.Groups[2].Value) >= 38);
        }

        static async Task<bool> Version(NamedPipeClientStream pipe)
        {
            var bytes = Encoding.UTF8.GetBytes("{\"command\":[\"get_property\",\"mpv-version\"],\"request_id\":1}\n");
            await pipe.WriteAsync(bytes, 0, bytes.Length);
            var buffer = new byte[4096];
            int used = 0, start = 0;
            while (used < buffer.Length)
            {
                int n = await pipe.ReadAsync(buffer, used, buffer.Length - used);
                if (n == 0) break;
                for (int i = used; i < used + n; i++)
                {
                    if (buffer[i] != '\n') continue;
                    var reply = Json.Dict(Json.Parse(Encoding.UTF8.GetString(buffer, start, i - start)));
                    if (Json.Num(reply, "request_id", 0) == 1)
                        return Json.Str(reply, "error") == "success" && Compatible(Json.Str(reply, "data"));
                    start = i + 1;
                }
                used += n;
            }
            return false;
        }

        public static Task<bool> Probe(string path)
        {
            return Task.Run(async delegate
            {
                try
                {
                    string engine = Kind(path);
                    if (engine == null || !Local(path)) return false;
                    if (engine != "mpv") return true;
                    using (var check = Launch(path, "--version --load-scripts=no"))
                    {
                        try { if (!check.WaitForExit(2000) || check.ExitCode != 0) return false; }
                        finally { Stop(check); }
                    }
                    string name = "yiqikan-probe-" + Guid.NewGuid().ToString("N");
                    using (var pipe = new NamedPipeClientStream(".", name, PipeDirection.InOut,
                        PipeOptions.Asynchronous, System.Security.Principal.TokenImpersonationLevel.Identification))
                    using (var p = Launch(path, @"--load-scripts=no --ytdl=no --idle=yes --force-window=no --terminal=no --vo=null --ao=null --input-ipc-server=\\.\pipe\" + name))
                    {
                        try
                        {
                            var clock = Stopwatch.StartNew();
                            while (!p.HasExited && clock.ElapsedMilliseconds < 3000)
                            {
                                try { pipe.Connect(0); break; }
                                catch (TimeoutException) { }
                                await Task.Delay(50);
                            }
                            if (!pipe.IsConnected) return false;
                            var reply = Version(pipe);
                            return await Task.WhenAny(reply, Task.Delay(1200)) == reply && await reply;
                        }
                        finally { Stop(p); }
                    }
                }
                catch (Exception) { return false; }
            });
        }

        static void Save(string data, string path)
        {
            string target = ConfigFile(data);
            if (!Local(Path.GetDirectoryName(target), true)) throw new IOException();
            bool replace = File.Exists(target);
            if (replace && !Local(target)) throw new IOException();
            if (path == null) { File.Delete(target); return; }
            var bytes = Encoding.UTF8.GetBytes(Json.Text(Json.Obj("engine", Kind(path), "path", path)));
            string temp = Path.Combine(data, Path.GetRandomFileName());
            bool created = false;
            try
            {
                using (var stream = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                {
                    created = true;
                    stream.Write(bytes, 0, bytes.Length);
                    stream.Flush(true);
                }
                if (replace) File.Replace(temp, target, null);
                else File.Move(temp, target);
                created = false;
            }
            finally { if (created) File.Delete(temp); }
        }

        public static Task<object> Choose(IWin32Window owner, string data, string bundled, Dictionary<string, object> payload)
        {
            return ChooseWith(data, bundled, payload, delegate
            {
                using (var dialog = new OpenFileDialog {
                    Title = "选择信任的本机播放器", RestoreDirectory = true, DereferenceLinks = false,
                    CheckFileExists = true, Filter = "播放器|mpv.exe;vlc.exe;mpc-hc.exe;mpc-hc64.exe;mpc-be.exe;mpc-be64.exe"
                })
                    return dialog.ShowDialog(owner) == DialogResult.OK ? dialog.FileName : null;
            }, delegate(string path)
            {
                string action = Kind(path) == "mpv" ? "确认后将立即运行此程序，检查 mpv 通信能力。" : "重启后会使用这个外部播放器。";
                return MessageBox.Show(owner, action + "\n请确认程序来自可信来源。\n\n" + path + "\n\n要使用它吗？",
                    "一起看 · 选择播放器", MessageBoxButtons.YesNo, MessageBoxIcon.Warning,
                    MessageBoxDefaultButton.Button2) == DialogResult.Yes;
            });
        }

        internal static async Task<object> ChooseWith(string data, string bundled, Dictionary<string, object> payload,
            Func<string> browse, Func<string, bool> confirm)
        {
            string choice = payload == null ? null : Json.Str(payload, "choice");
            if (string.IsNullOrEmpty(choice) || payload.Count != 1 ||
                (choice != "bundled" && choice != "browse" && !Regex.IsMatch(choice, @"\A[a-f0-9]{32}\z")))
                throw new AppError("BAD_REQUEST", "请从播放器列表中选择");
            var cancelled = Json.Obj("saved", false, "cancelled", true, "restart_required", false);
            try
            {
                string path = null;
                if (choice == "bundled")
                {
                    if (!Bundled(bundled)) throw new AppError("PLAYER_UNAVAILABLE", "内置播放器不可用，请先运行 Setup.cmd 或重新完整解压。");
                }
                else
                {
                    if (choice == "browse")
                    {
                        path = browse();
                        if (path == null) return cancelled;
                    }
                    else
                    {
                        var candidate = Find(SavedPath(data), bundled).Find(c => c.Id == choice);
                        if (candidate == null) throw new AppError("BAD_REQUEST", "请刷新播放器列表再选择");
                        path = candidate.Path;
                    }
                    if (Kind(path) == null || !Local(path))
                        throw new AppError("INVALID_PLAYER", "请选择本机安装的 mpv、VLC、MPC-HC 或 MPC-BE 程序");
                    if (string.Equals(path, bundled, StringComparison.OrdinalIgnoreCase))
                        throw new AppError("INVALID_PLAYER", "这是内置播放器，请直接选择内置 mpv");
                    if (!confirm(path)) return cancelled;
                    if (!await Probe(path)) throw new AppError("INVALID_PLAYER", "播放器不可用，请选用支持 JSON IPC 的 mpv 0.38 或更高版本");
                }
                Save(data, path);
                return Json.Obj("saved", true, "cancelled", false, "restart_required", true, "engine", Kind(path) ?? "bundled");
            }
            catch (AppError) { throw; }
            catch (Exception) { throw new AppError("STORAGE_ERROR", "无法保存播放器设置，请检查数据目录权限"); }
        }
    }
}
