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
            Native.EndChildrenWithUs();
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new MainWindow(s));
        }
    }

    /// <summary>程序旁边的 desktop.json。相对路径从这个文件所在的文件夹算起。</summary>
    class Settings
    {
        public string Ui, Page, Mpv, MpvConfig, Data, Title, AppVersion;
        public string BrowserArguments = "";         // 测试用，只有 --debug 时才读
        public bool Debug;
        public bool Dual;                            // "windows": "dual"：放映窗和面板窗分开（Test14 双窗口，默认关）
        public List<string> Open = new List<string>();

        public static Settings Load(string[] args)
        {
            string file = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "desktop.json");
            var s = new Settings();
            for (int i = 0; i < args.Length; i++)
            {
                if (args[i] == "--config" && i + 1 < args.Length) file = Path.GetFullPath(args[++i]);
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
            if (s.Mpv == null || !File.Exists(s.Mpv))
            {
                if (File.Exists(Path.Combine(dir, "Setup.cmd")) && File.Exists(Path.Combine(dir, "setup_media.py")))
                    throw new Exception("首次使用联网便携版，请先双击同目录的 Setup.cmd 下载并校验播放组件。准备完成后再打开 Yiqikan.exe。");
                throw new Exception("找不到播放器 mpv.exe，请重新完整解压。");
            }
            Directory.CreateDirectory(s.Data);
            return s;
        }

        static string Full(string dir, string p)
        {
            return string.IsNullOrEmpty(p) ? null : Path.GetFullPath(Path.Combine(dir, Environment.ExpandEnvironmentVariables(p)));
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
