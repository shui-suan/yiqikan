// 两类 JSON 文件共用原生文件框和边界检查。网页只接收明确允许展示的字段。
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Threading.Tasks;
using System.Text.RegularExpressions;
using System.Windows.Forms;

namespace Yiqikan
{
    sealed class ReplayFile : LocalDocument
    {
        public ReplayFile() : base(".yqk-replay.json", "回放票根", "replay", "INVALID_REPLAY", "STALE_MEDIA") { }

        static void Require(bool ok)
        {
            if (!ok) throw new AppError("BAD_REQUEST", "请核对回放票根参数");
        }

        static bool Index(object value)
        {
            return (value is int && (int)value >= 0) || (value is long && (long)value >= 0);
        }

        // 只验证请求信封。事件的字段、内容与时间线由本机桥的同一解析器校验。
        public override void Validate(string type, Dictionary<string, object> p)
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
            Require(!p.ContainsKey("events") || (events != null && events.Length <= MaxItems));
            Require(Json.Bool(p, "include_bookmarks") ||
                (events != null && events.Length != 0 && !Json.Bool(p, "include_notes")));
        }

        protected override object Summary(bool save, Dictionary<string, object> p,
            Dictionary<string, object> reply, int count)
        {
            CheckSession(object.Equals(Json.Get(reply, "entry"), Json.Get(p, "entry")));
            if (save)
            {
                var result = Json.Obj("saved", true, "cancelled", false, "count", count);
                // Optional aggregate bookmark feedback. Never forward a note, file name or ticket body.
                if (Json.Bool(p, "include_bookmarks"))
                {
                    foreach (var key in new[] { "skipped", "merged", "hidden_notes" })
                    {
                        object value = Json.Get(reply, key);
                        if (value is int && (int)value > 0 && (int)value <= MaxItems) result[key] = value;
                    }
                    if (Json.Bool(reply, "damaged")) result["damaged"] = true;
                }
                return result;
            }
            if (!Json.Bool(reply, "loaded")) throw Invalid();
            // Only the bridge knows which quizzes may already be shown.
            var summary = Json.Obj("cancelled", false);
            foreach (string name in new[] { "entry", "rev", "loaded", "offset", "count", "quizzes", "reactions" })
                if (reply.ContainsKey(name)) summary[name] = reply[name];
            return summary;
        }
    }

    sealed class PublicListFile : LocalDocument
    {
        public PublicListFile() : base(".yqk-list.json", "公开片单", "queue.public", "INVALID_LIST", "STALE_LIST") { }

        public override void Validate(string type, Dictionary<string, object> p)
        {
            if (p.Count == 0) return;
            var invalid = new AppError("BAD_REQUEST", "请仅选择个人片单中的 1 至 200 项");
            var ids = Json.Get(p, "ids") as object[];
            if (type != "window.save_list" || p.Count != 1 || ids == null ||
                ids.Length == 0 || ids.Length > MaxItems) throw invalid;
            var seen = new HashSet<string>(StringComparer.Ordinal);
            foreach (object value in ids)
            {
                string id = value as string;
                if (id == null || !Regex.IsMatch(id, @"\A[a-zA-Z0-9_.-]{1,128}\z") || !seen.Add(id))
                    throw invalid;
            }
        }

        protected override object Summary(bool save, Dictionary<string, object> p,
            Dictionary<string, object> reply, int count)
        {
            if (save)
            {
                object skipped = Json.Get(reply, "skipped");
                if (!(skipped is int) || (int)skipped < 0) throw Invalid();
                return Json.Obj("saved", true, "cancelled", false, "count", count, "skipped", skipped);
            }
            string token = Json.Str(reply, "token");
            object[] items = Json.Get(reply, "items") as object[];
            if (string.IsNullOrWhiteSpace(token) || items == null || items.Length != count) throw Invalid();
            // The bridge validates all public URLs. Keep internal metadata out of the preview.
            var rows = new object[count];
            for (int i = 0; i < items.Length; ++i)
            {
                var row = Json.Dict(items[i]);
                string url = Json.Str(row, "url"), title = Json.Str(row, "title");
                if (!object.Equals(Json.Get(row, "index"), i + 1) || title == null || string.IsNullOrEmpty(url))
                    throw Invalid();
                rows[i] = Json.Obj("index", i + 1, "url", url, "title", title);
            }
            return Json.Obj("cancelled", false, "token", token, "count", count, "items", rows);
        }
    }

    abstract class LocalDocument
    {
        const int MaxBytes = 65536;
        protected const int MaxItems = 200;
        static readonly UTF8Encoding Utf8 = new UTF8Encoding(false, true);
        static readonly LocalDocument Replay = new ReplayFile(), PublicList = new PublicListFile();
        readonly string suffix, label, prefix, invalidCode, staleCode;

        protected LocalDocument(string suffix, string label, string prefix, string invalidCode, string staleCode)
        {
            this.suffix = suffix;
            this.label = label;
            this.prefix = prefix;
            this.invalidCode = invalidCode;
            this.staleCode = staleCode;
        }

        public static LocalDocument For(string type)
        {
            switch (type)
            {
                case "window.open_replay": case "window.save_replay": return Replay;
                case "window.open_list": case "window.save_list": return PublicList;
                default: return null;
            }
        }

        public static bool Private(string type, string plugin = null)
        {
            switch ((type ?? "").Trim().ToLowerInvariant().Replace('_', '.'))
            {
                // The hall plugin has an unrelated "import" action for PNG avatars.
                case "import": case "export":
                    return string.IsNullOrWhiteSpace(plugin) ||
                        plugin.Trim().Equals("replay", StringComparison.OrdinalIgnoreCase) ||
                        plugin.Trim().Equals("queue.public", StringComparison.OrdinalIgnoreCase);
                case "replay.import": case "replay.export":
                case "library.connect":
                case "queue.import.folder": case "import.folder":
                case "queue.import.playlist": case "import.playlist":
                case "control.audio.file": case "audio.file":
                case "control.subtitle.file": case "subtitle.file":
                case "control.screenshot": case "screenshot":
                case "queue.public.import": case "queue.public.export":
                case "public.import": case "public.export": return true;
                default: return false;
            }
        }

        public abstract void Validate(string type, Dictionary<string, object> p);
        protected abstract object Summary(bool save, Dictionary<string, object> p,
            Dictionary<string, object> reply, int count);

        protected AppError Invalid()
        {
            return new AppError(invalidCode, "请选择不超过 64 KiB、含 1 至 200 项的 UTF-8 " + label);
        }

        public Task<object> Dialog(IWin32Window owner, string type, Dictionary<string, object> p,
            Func<string, Dictionary<string, object>, Task<object>> request, Func<bool> current)
        {
            bool save = type == "window.save_replay" || type == "window.save_list";
            return Transfer(save, p, request, current, delegate
            {
                using (FileDialog box = save
                    ? (FileDialog)new SaveFileDialog { FileName = "Yiqikan" + suffix, DefaultExt = suffix.Substring(1),
                        OverwritePrompt = false, Title = "导出" + label }
                    : new OpenFileDialog { CheckFileExists = true, Multiselect = false, Title = "打开" + label })
                {
                    box.DereferenceLinks = false;
                    box.SupportMultiDottedExtensions = true;
                    box.RestoreDirectory = true;
                    box.Filter = "一起看" + label + " (*" + suffix + ")|*" + suffix;
                    return box.ShowDialog(owner) == DialogResult.OK ? box.FileName : null;
                }
            }, delegate
            {
                return MessageBox.Show(owner, "已经存在同名" + label + "，确定替换吗？", "导出" + label,
                    MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) == DialogResult.Yes;
            });
        }

        protected void CheckSession(bool current)
        {
            if (!current) throw new AppError(staleCode, "播放器已切换，请重新选择" + label);
        }

        static void CheckLink(FileStream file)
        {
            if (!Native.SingleLink(file)) throw new AppError("INVALID_PATH", "请选择未链接的本机文件");
        }

        string Read(string path)
        {
            if (!TicketFile.CheckDestination(path, suffix, true)) throw Invalid();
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

        bool Exists(string path)
        {
            if (!TicketFile.CheckDestination(path, suffix)) return false;
            using (var file = File.Open(path, FileMode.Open, FileAccess.Read, FileShare.Read)) CheckLink(file);
            return true;
        }

        internal async Task<object> Transfer(bool save, Dictionary<string, object> p,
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
                var reply = Json.Dict(await request(prefix + (save ? ".export" : ".import"), args));
                CheckSession(current());
                object count = Json.Get(reply, "count");
                if (!(count is int) || (int)count < 1 || (int)count > MaxItems) throw Invalid();
                object result = Summary(save, p, reply, (int)count);
                if (!save) return result;
                string text = Json.Str(reply, "text");
                if (string.IsNullOrEmpty(text) || text.Length > MaxBytes || Utf8.GetByteCount(text) > MaxBytes) throw Invalid();
                if (Exists(path) != replace) throw new IOException();
                TicketFile.WriteAtomic(path, replace, Utf8.GetBytes(text));
                return result;
            }
            catch (AppError) { throw; }
            catch (BridgeFailure) { throw; }
            catch (Exception)
            {
                // File, encoding, and dialog exceptions can include paths or parts of the payload.
                if (save) throw new AppError("SAVE_FAILED", "保存文件失败，请换一个文件夹再试");
                throw new AppError("OPEN_FAILED", "无法读取文件，请检查文件");
            }
        }
    }
}
