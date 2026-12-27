// 本机票根只经过原生文件框与受信任的本机桥。网页不接收路径、原文或未公开的答案。
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace Yiqikan
{
    static class ReplayFile
    {
        const string Suffix = ".yqk-replay.json";
        const string Filter = "一起看回放票根 (*.yqk-replay.json)|*.yqk-replay.json";
        const int MaxBytes = 65536, MaxEvents = 200;
        static readonly UTF8Encoding Utf8 = new UTF8Encoding(false, true);

        public static bool Private(string type, string plugin = null)
        {
            switch ((type ?? "").Trim().ToLowerInvariant())
            {
                // The hall plugin has an unrelated "import" action for PNG avatars.
                case "import": case "export":
                    return string.IsNullOrWhiteSpace(plugin) || plugin.Trim().Equals("replay", StringComparison.OrdinalIgnoreCase);
                case "replay.import": case "replay.export":
                case "replay_import": case "replay_export": return true;
                default: return false;
            }
        }

        static void Require(bool ok)
        {
            if (!ok) throw new AppError("BAD_REQUEST", "请核对回放票根参数");
        }

        static bool Index(object value)
        {
            return (value is int && (int)value >= 0) || (value is long && (long)value >= 0);
        }

        // 只验证请求信封。事件的字段、内容与时间线由本机桥的同一解析器校验。
        public static void Validate(string type, Dictionary<string, object> p)
        {
            Require(Index(Json.Get(p, "entry")));
            if (type == "window.open_replay")
            {
                if (p.Count != 1)
                    Require(p.Count == 2 && Math.Abs(Json.Num(p, "offset", double.PositiveInfinity)) <= 600);
                return;
            }
            string mode = Json.Str(p, "mode");
            Require(type == "window.save_replay" && (mode == "receipt" || mode == "create"));
            if (mode == "receipt")
            {
                Require(p.Count == 3 && Index(Json.Get(p, "rev")));
                return;
            }
            foreach (var name in p.Keys)
                if (name != "entry" && name != "mode" && name != "events")
                    Require((name == "include_bookmarks" || name == "include_notes") && p[name] is bool);
            object[] events = Json.Get(p, "events") as object[];
            Require(!p.ContainsKey("events") || (events != null && events.Length <= MaxEvents));
            Require(Json.Bool(p, "include_bookmarks") ||
                (events != null && events.Length != 0 && !Json.Bool(p, "include_notes")));
        }

        public static Task<object> Dialog(IWin32Window owner, string type, Dictionary<string, object> p,
            Func<string, Dictionary<string, object>, Task<object>> request, Func<bool> current)
        {
            bool save = type == "window.save_replay";
            return Transfer(save, p, request, current, delegate
            {
                using (FileDialog box = save
                    ? (FileDialog)new SaveFileDialog { FileName = "Yiqikan" + Suffix, DefaultExt = Suffix.Substring(1),
                        OverwritePrompt = false, Title = "导出回放票根" }
                    : new OpenFileDialog { CheckFileExists = true, Multiselect = false, Title = "打开回放票根" })
                {
                    box.DereferenceLinks = false;
                    box.RestoreDirectory = true;
                    box.Filter = Filter;
                    return box.ShowDialog(owner) == DialogResult.OK ? box.FileName : null;
                }
            }, delegate
            {
                return MessageBox.Show(owner, "已经存在同名回放票根，确定替换吗？", "导出回放票根",
                    MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) == DialogResult.Yes;
            });
        }

        static AppError Invalid()
        {
            return new AppError("INVALID_REPLAY", "请选择不超过 64 KiB、含 1 至 200 条事件的 UTF-8 回放票根");
        }

        static void CheckSession(bool current)
        {
            if (!current) throw new AppError("STALE_MEDIA", "播放器已切换，请重新选择票根");
        }

        static void CheckLink(FileStream file)
        {
            if (!Native.SingleLink(file)) throw new AppError("INVALID_PATH", "请选择未链接的本机票根");
        }

        static string Read(string path)
        {
            if (!TicketFile.CheckDestination(path, Suffix, true)) throw Invalid();
            using (var file = File.Open(path, FileMode.Open, FileAccess.Read, FileShare.Read))
            using (var input = new BinaryReader(file))
            {
                CheckLink(file);
                if (file.Length == 0 || file.Length > MaxBytes) throw Invalid();
                var bytes = input.ReadBytes(MaxBytes + 1);
                if (bytes.Length == 0 || bytes.Length > MaxBytes) throw Invalid();
                try { return Utf8.GetString(bytes); }
                catch (DecoderFallbackException) { throw Invalid(); }
            }
        }

        static bool Exists(string path)
        {
            if (!TicketFile.CheckDestination(path, Suffix)) return false;
            using (var file = File.Open(path, FileMode.Open, FileAccess.Read, FileShare.Read)) CheckLink(file);
            return true;
        }

        internal static async Task<object> Transfer(bool save, Dictionary<string, object> p,
            Func<string, Dictionary<string, object>, Task<object>> request, Func<bool> current,
            Func<string> choose, Func<bool> confirm)
        {
            try
            {
                CheckSession(current());
                string path = choose();
                if (path == null) return save ? Json.Obj("saved", false, "cancelled", true) : Json.Obj("cancelled", true);
                CheckSession(current());
                bool replace = save && Exists(path);
                if (replace && !confirm()) return Json.Obj("saved", false, "cancelled", true);
                var args = new Dictionary<string, object>(p);
                if (!save) args["text"] = Read(path);
                CheckSession(current());
                var reply = Json.Dict(await request(save ? "replay.export" : "replay.import", args));
                CheckSession(current());
                CheckSession(object.Equals(Json.Get(reply, "entry"), Json.Get(p, "entry")));
                object count = Json.Get(reply, "count");
                if (!(count is int) || (int)count < 1 || (int)count > MaxEvents) throw Invalid();
                if (!save)
                {
                    if (!Json.Bool(reply, "loaded")) throw Invalid();
                    // Only the bridge knows which quizzes may already be shown.
                    var summary = Json.Obj("cancelled", false);
                    foreach (string name in new[] { "entry", "rev", "loaded", "offset", "count", "quizzes", "reactions" })
                        if (reply.ContainsKey(name)) summary[name] = reply[name];
                    return summary;
                }
                string text = Json.Str(reply, "text");
                if (string.IsNullOrEmpty(text) || text.Length > MaxBytes || Utf8.GetByteCount(text) > MaxBytes) throw Invalid();
                if (Exists(path) != replace) throw new IOException();
                TicketFile.WriteAtomic(path, replace, Utf8.GetBytes(text));
                return Json.Obj("saved", true, "cancelled", false, "count", count);
            }
            catch (AppError) { throw; }
            catch (BridgeFailure) { throw; }
            catch (Exception)
            {
                // File, encoding, and dialog exceptions can include paths or parts of the payload.
                if (save) throw new AppError("SAVE_FAILED", "保存回放票根失败，请换一个文件夹再试");
                throw new AppError("OPEN_FAILED", "无法读取回放票根，请检查文件");
            }
        }
    }
}
