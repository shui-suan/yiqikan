// 一起看的桌面窗口：网页界面（WebView2）和 mpv 画面放在同一个窗口里。
// 只用 Windows 自带的 C# 编译器能编译的写法（C# 5）。
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace Yiqikan
{
    static class Program
    {
        [STAThread]
        static void Main(string[] args)
        {
            Native.EndChildrenWithUs();
            Settings s;
            try { s = Settings.Load(args); }
            catch (Exception e)
            {
                MessageBox.Show(e.Message, "一起看", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }
            Log.Open(Path.Combine(s.Data, "desktop.log"));
            AppDomain.CurrentDomain.UnhandledException += delegate(object o, UnhandledExceptionEventArgs e) { Log.Write("crash: " + e.ExceptionObject); };
            Application.ThreadException += delegate(object o, System.Threading.ThreadExceptionEventArgs e) { Log.Write("error: " + e.Exception); };
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            if (s.ChoosePlayer)
            {
                using (var prompt = new Form { Text = "一起看 · 选择播放器", StartPosition = FormStartPosition.CenterScreen,
                    Size = new System.Drawing.Size(380, 110), FormBorderStyle = FormBorderStyle.FixedDialog,
                    ControlBox = false })
                {
                    prompt.Controls.Add(new Label { Dock = DockStyle.Fill, TextAlign = System.Drawing.ContentAlignment.MiddleCenter,
                        Text = "正在检查播放器，请稍候…" });
                    prompt.Shown += async delegate
                    {
                        try
                        {
                            string choice = "browse";
                            if (PlayerChoice.Bundled(s.BundledMpv))
                            {
                                var answer = MessageBox.Show(prompt, "要恢复内置 mpv 吗？选“否”可浏览电脑上的播放器。",
                                    prompt.Text, MessageBoxButtons.YesNoCancel, MessageBoxIcon.Question);
                                if (answer == DialogResult.Cancel) return;
                                if (answer == DialogResult.Yes) choice = "bundled";
                            }
                            var result = await PlayerChoice.Choose(prompt, s.Data, s.BundledMpv, Json.Obj("choice", choice));
                            if (Json.Bool(Json.Dict(result), "saved"))
                                MessageBox.Show(prompt, "播放器已保存，下次打开一起看时生效。", prompt.Text);
                        }
                        catch (AppError e) { MessageBox.Show(prompt, e.Message, prompt.Text); }
                        finally { prompt.Close(); }
                    };
                    Application.Run(prompt);
                }
                return;
            }
            if (s.NeedsPlayer)
            {
                using (var prompt = new FirstPlayer(s))
                    if (prompt.ShowDialog() != DialogResult.OK) return;
                try
                {
                    s = Settings.Load(args);
                    if (s.NeedsPlayer) throw new Exception("播放器不可用，请重新选择或运行 Setup.cmd。");
                }
                catch (Exception e)
                {
                    MessageBox.Show(e.Message, "一起看", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    return;
                }
            }
            var main = new MainWindow(s);
            Application.Run(main);
            // 先断开桥、停掉播放器，再等用户确认错误，避免对话框期间继续播放或自动重启。
            if (main.StartupError != null)
                MessageBox.Show(main.StartupError, "一起看", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    /// <summary>程序旁边的 desktop.json。相对路径从这个文件所在的文件夹算起。</summary>
    class Settings
    {
        public string Ui, Page, Mpv, MpvConfig, Data, Title, AppVersion;
        public string BrowserArguments = "";         // 测试用，只有 --debug 时才读
        public bool Debug, ChoosePlayer, Fallback, NeedsPlayer;
        public string BundledMpv, Engine = "mpv";
        public bool External { get { return Engine != "mpv"; } }
        public bool UseBundled()
        {
            if (Mpv == BundledMpv || !PlayerChoice.Bundled(BundledMpv)) return false;
            Mpv = BundledMpv;
            Engine = "mpv";
            Fallback = true;
            return true;
        }
        public bool Dual;                            // "windows": "dual"：放映窗和面板窗分开（Test14 双窗口，默认关）
        public List<string> Open = new List<string>();

        public static Settings Load(string[] args)
        {
            string file = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "desktop.json");
            var s = new Settings();
            for (int i = 0; i < args.Length; i++)
            {
                if (args[i] == "--config" && i + 1 < args.Length) file = Path.GetFullPath(args[++i]);
                else if (args[i] == "--choose-player") s.ChoosePlayer = true;
                else if (args[i] == "--debug") s.Debug = true;
                else if (!args[i].StartsWith("--")) s.Open.Add(args[i]);
            }
            if (!File.Exists(file)) throw new Exception("缺少设置文件：" + file);
            var d = Json.Dict(Json.Parse(File.ReadAllText(file, Encoding.UTF8)));
            string dir = Path.GetDirectoryName(Path.GetFullPath(file));
            s.Ui = Full(dir, Json.Str(d, "ui"));
            s.Page = Json.Str(d, "page") ?? "index.html";
            s.Mpv = Full(dir, Json.Str(d, "mpv"));
            s.MpvConfig = Full(dir, Json.Str(d, "mpv_config"));
            s.Data = Full(dir, Json.Str(d, "data") ?? "%LOCALAPPDATA%\\yiqikan");
            s.Title = Json.Str(d, "title") ?? "一起看";
            s.AppVersion = Json.Str(d, "app_version");
            s.Dual = Json.Str(d, "windows") == "dual";
            if (s.Debug) s.BrowserArguments = Json.Str(d, "browser_arguments") ?? "";
            if (s.Ui == null || !File.Exists(Path.Combine(s.Ui, s.Page))) throw new Exception("找不到界面文件，请重新完整解压。");
            Directory.CreateDirectory(s.Data);
            if (s.Mpv == null) s.Mpv = Path.Combine(dir, "app", "mpv.exe");
            s.BundledMpv = s.Mpv;
            if (s.ChoosePlayer) return s;
            if (File.Exists(PlayerChoice.ConfigFile(s.Data)))
            {
                string candidate = PlayerChoice.SavedPath(s.Data);
                if (candidate != null && PlayerChoice.Probe(candidate).GetAwaiter().GetResult())
                {
                    s.Mpv = candidate;
                    s.Engine = PlayerChoice.Kind(candidate);
                    if (s.External) { s.Dual = true; s.MpvConfig = s.MpvConfig ?? Path.Combine(dir, "app", "portable_config"); } // only the independent companion panel is shown
                }
                else s.Fallback = true;
            }
            if (!File.Exists(s.Mpv) || (s.Fallback && !PlayerChoice.Bundled(s.Mpv)))
            {
                if (File.Exists(Path.Combine(dir, "Setup.cmd")) && File.Exists(Path.Combine(dir, "setup_media.py")))
                {
                    if (!Array.Exists(args, arg => arg.StartsWith("--", StringComparison.Ordinal)) && Components.Standard(s))
                    {
                        s.NeedsPlayer = true;
                        return s;
                    }
                    throw new Exception("请双击同目录的 Setup.cmd，选择电脑上已有的播放器或下载内置组件。");
                }
                throw new Exception("找不到播放器，请运行 Yiqikan.exe --choose-player 重新选择或完整解压。");
            }
            return s;
        }

        static string Full(string dir, string p)
        {
            return string.IsNullOrEmpty(p) ? null : Path.GetFullPath(Path.Combine(dir, Environment.ExpandEnvironmentVariables(p)));
        }
    }

    /// <summary>网页只提供观影票根，目标文件始终由用户在原生对话框内选择。</summary>
    static class TicketFile
    {
        const string Name = "Yiqikan.md";
        const string Header = "# 一起看 · 观影票根";
        const int Limit = 64 * 1024;

        public static object Save(IWin32Window owner, Dictionary<string, object> p)
        {
            return SaveWith(p, delegate
            {
                using (var d = new SaveFileDialog {
                    Title = "保存观影票根", FileName = Name, Filter = "Markdown 文档 (*.md)|*.md",
                    DefaultExt = "md", RestoreDirectory = true, DereferenceLinks = false,
                    // 检查扩展名、目录和目标文件后再确认覆盖，避免重复询问。
                    OverwritePrompt = false
                })
                    return d.ShowDialog(owner) == DialogResult.OK ? d.FileName : null;
            }, delegate
            {
                return MessageBox.Show(owner, "所选文档已存在，要用这张观影票根替换它吗？", "保存观影票根",
                    MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) == DialogResult.Yes;
            });
        }

        static byte[] Encode(Dictionary<string, object> p)
        {
            var invalid = new AppError("INVALID_TEXT", "只能保存不超过 64 KB 的观影票根");
            string text = Json.Str(p, "text");
            if (p.Count != (p.ContainsKey("name") ? 2 : 1) ||
                (p.ContainsKey("name") && Json.Str(p, "name") != Name) ||
                text == null || text.Length > Limit ||
                !(text.StartsWith(Header + "\n", StringComparison.Ordinal) ||
                  text.StartsWith(Header + "\r\n", StringComparison.Ordinal))) throw invalid;
            foreach (char c in text)
                if (char.IsControl(c) && c != '\n' && c != '\r' && c != '\t') throw invalid;
            byte[] bytes;
            try { bytes = new UTF8Encoding(false, true).GetBytes(text); }
            catch (EncoderFallbackException) { throw invalid; }
            if (bytes.Length > Limit) throw invalid;
            return bytes;
        }

        internal static bool CheckDestination(string path, string extension = ".md", bool reading = false)
        {
            var invalid = new AppError("INVALID_PATH", "请选择本机文件夹中的普通 " + extension + " 文档");
            if (string.IsNullOrEmpty(path) || path.Length > 259 ||
                !path.EndsWith(extension, StringComparison.OrdinalIgnoreCase) ||
                !System.Text.RegularExpressions.Regex.IsMatch(path, @"\A[A-Za-z]:\\") ||
                path.IndexOf(':', 2) >= 0 ||
                System.Text.RegularExpressions.Regex.IsMatch(path, @"[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]")) throw invalid;
            DriveType drive = new DriveInfo(path.Substring(0, 3)).DriveType;
            if (drive != DriveType.Fixed && drive != DriveType.Removable && drive != DriveType.Ram) throw invalid;
            string dir = path.Substring(0, 3), folder = Path.GetDirectoryName(path);
            var parts = path.Substring(3).Split('\\');
            foreach (string part in parts)
            {
                if (part.Length == 0 || part[0] == '.' || part != part.TrimEnd(' ', '.') ||
                    part.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 ||
                    System.Text.RegularExpressions.Regex.IsMatch(part.Split('.')[0].TrimEnd(),
                        @"^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[0-9¹²³]|LPT[0-9¹²³])$",
                        System.Text.RegularExpressions.RegexOptions.IgnoreCase | System.Text.RegularExpressions.RegexOptions.CultureInvariant))
                    throw invalid;
            }
            foreach (string part in parts)
            {
                dir = Path.Combine(dir, part);
                if (dir == path) break;
                var flags = File.GetAttributes(dir);
                if ((flags & (FileAttributes.ReparsePoint | FileAttributes.Device | FileAttributes.Offline)) != 0 ||
                    (flags & FileAttributes.Directory) == 0 ||
                    (dir == folder && (flags & (FileAttributes.Hidden | FileAttributes.System)) != 0)) throw invalid;
            }
            // GetFullPath may expand 8.3 directory names. Inspect the components before expansion.
            string full = Path.GetFullPath(path);
            if (path != full && (path.IndexOf('~') < 0 ||
                !Path.GetFileName(path).Equals(Path.GetFileName(full), StringComparison.OrdinalIgnoreCase))) throw invalid;
            FileAttributes attributes;
            try { attributes = File.GetAttributes(path); }
            catch (FileNotFoundException) { return false; }
            if ((!reading && (attributes & FileAttributes.ReadOnly) != 0) ||
                (attributes & (FileAttributes.Hidden | FileAttributes.System | FileAttributes.Device |
                FileAttributes.Offline | FileAttributes.Directory | FileAttributes.ReparsePoint)) != 0) throw invalid;
            return true;
        }

        internal static void WriteAtomic(string path, bool replace, byte[] bytes)
        {
            // 同目录写完再替换。取消或写入失败时保留原文档，不截断硬链接指向的文件。
            string temp = Path.Combine(Path.GetDirectoryName(path), Path.GetRandomFileName());
            bool created = false;
            try
            {
                using (var file = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                {
                    created = true;
                    file.Write(bytes, 0, bytes.Length);
                }
                if (replace) File.Replace(temp, path, null);
                else File.Move(temp, path);
                created = false;
            }
            finally { if (created) File.Delete(temp); }
        }

        internal static object SaveWith(Dictionary<string, object> p, Func<string> choose, Func<bool> confirm)
        {
            byte[] bytes = Encode(p);
            var cancelled = Json.Obj("saved", false, "cancelled", true);
            try
            {
                string path = choose();
                if (path == null) return cancelled;
                bool replace = CheckDestination(path);
                if (replace && !confirm()) return cancelled;
                if (replace && !CheckDestination(path)) throw new IOException();
                WriteAtomic(path, replace, bytes);
                return Json.Obj("saved", true, "cancelled", false);
            }
            catch (AppError) { throw; }
            // 系统错误常带完整路径，不能回传给网页或落进宿主日志。
            catch (Exception) { throw new AppError("SAVE_FAILED", "票根保存失败，请换一个文件夹再试"); }
        }
    }

    static class Log
    {
        static string path;
        static readonly object gate = new object();

        public static void Open(string p)
        {
            path = p;
            try { if (File.Exists(p) && new FileInfo(p).Length > 1000000) File.Delete(p); }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }

        public static void Write(string text)
        {
            if (path == null) return;
            lock (gate)
                try { File.AppendAllText(path, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss.fff ") + text + "\r\n", Encoding.UTF8); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
        }
    }

    static class Json
    {
        static JavaScriptSerializer New() { return new JavaScriptSerializer { MaxJsonLength = 4 * 1024 * 1024, RecursionLimit = 32 }; }
        public static object Parse(string s) { return New().DeserializeObject(s); }
        public static string Text(object o) { return New().Serialize(o); }

        public static Dictionary<string, object> Dict(object o)
        {
            return o as Dictionary<string, object> ?? new Dictionary<string, object>();
        }

        public static object Get(Dictionary<string, object> d, string key)
        {
            object v;
            return d.TryGetValue(key, out v) ? v : null;
        }

        public static string Str(Dictionary<string, object> d, string key) { return Get(d, key) as string; }

        public static bool Bool(Dictionary<string, object> d, string key) { return Get(d, key) is bool && (bool)Get(d, key); }

        public static double Num(Dictionary<string, object> d, string key, double other)
        {
            object v = Get(d, key);
            if (v == null || v is string || v is bool) return other;
            try
            {
                double x = Convert.ToDouble(v);
                return double.IsNaN(x) || double.IsInfinity(x) ? other : x;
            }
            catch (Exception) { return other; }
        }

        public static Dictionary<string, object> Obj(params object[] pairs)
        {
            var d = new Dictionary<string, object>();
            for (int i = 0; i + 1 < pairs.Length; i += 2) d[(string)pairs[i]] = pairs[i + 1];
            return d;
        }
    }

    /// <summary>给用户看的错误，字段和本机桥协议一致。</summary>
    class AppError : Exception
    {
        public readonly string Code;
        public AppError(string code, string message) : base(message) { Code = code; }
        public Dictionary<string, object> ToDict() { return Json.Obj("code", Code, "message", Message); }
    }
}
