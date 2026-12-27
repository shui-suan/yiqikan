using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using Yiqikan;

// No WinForms windows, network or real media needed.
class DispatchChecks
{
    static void Check(bool ok, string why)
    {
        if (!ok) throw new Exception(why);
    }

    class Counter
    {
        int reads;
        public int Value { get { return ++reads; } }
        public int Reads() { return reads; }
    }

    static void Reject(Action action, string code)
    {
        try { action(); }
        catch (AppError e)
        {
            Check(e.Code == code, "expected " + code + ", got " + e.Code);
            Check(!Json.Text(e.ToDict()).Contains("yqk-dispatch-"), "path in error");
            return;
        }
        throw new Exception("expected " + code);
    }

    static void SubstituteRequests()
    {
        const string session = "abcdef0123456789abcdef01";
        const string picker = "window.open_substitute";
        var ids = Json.Obj("room_session", session, "room_item_id", "42");
        MainWindow.CheckWebRequest(picker, ids);
        foreach (var invalid in new[] { Json.Obj(), Json.Obj("room_session", session), Json.Obj("room_item_id", "42"),
            Json.Obj("room_session", session, "room_item_id", 42),
            Json.Obj("room_session", session, "room_item_id", "42", "path", null),
            Json.Obj("room_session", session, "room_item_id", "42", "Path", @"C:\private.mkv"),
            Json.Obj("room_session", session, "room_item_id", "42", "mode", "room") })
            Reject(() => MainWindow.CheckWebRequest(picker, invalid), "BAD_REQUEST");
        foreach (string bad in new[] { "", session.Substring(1), session + "0", session.ToUpperInvariant(), new string('z', 24) })
            Reject(() => MainWindow.CheckWebRequest(picker, Json.Obj("room_session", bad, "room_item_id", "42")), "BAD_REQUEST");
        foreach (string bad in new[] { "", "0", "01", "-2", "+1", "３", "1.5", " 1", "1\n", new string('1', 20) })
            Reject(() => MainWindow.CheckWebRequest(picker, Json.Obj("room_session", session, "room_item_id", bad)), "BAD_REQUEST");

        foreach (string action in new[] { "room.substitute", "substitute", "SUBSTITUTE", "  Room.Substitute\t" })
        {
            foreach (string type in new[] { "plugin.call", "PLUGIN.CALL" })
            {
                Reject(() => MainWindow.CheckWebRequest(type, Json.Obj("action", action)), "BAD_REQUEST");
                Reject(() => MainWindow.CheckWebRequest(type, Json.Obj("plugin_id", "sync", "action", action,
                    "args", Json.Obj("path", @"C:\private.mkv"))), "BAD_REQUEST");
            }
            foreach (string type in new[] { "window.drop", "window.open_files" })
                Reject(() => MainWindow.CheckWebRequest(type, Json.Obj("mode", action)), "BAD_REQUEST");
        }
        Reject(() => MainWindow.CheckWebRequest("control.subtitle_file", Json.Obj()), "BAD_REQUEST");
        MainWindow.CheckWebRequest("plugin.call", Json.Obj("plugin_id", "sync", "action", "room.source_offset", "args", ids));
        MainWindow.CheckWebRequest("window.drop", Json.Obj("mode", "room", "room_session", session));
        MainWindow.CheckWebRequest("window.open_files", Json.Obj("mode", "queue"));
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    static extern bool CreateHardLink(string path, string original, IntPtr reserved);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    [return: MarshalAs(UnmanagedType.I1)]
    static extern bool CreateSymbolicLink(string link, string target, int flags);

    static void Tickets(string dir)
    {
        const string ticket = "# 一起看 · 观影票根\n\n**影片** 动画 🎬\n\n## 书签（0）\n\n暂未添加书签。\n";
        string path = Path.Combine(dir, "票根.md");
        var plain = Json.Obj("text", ticket);
        var named = Json.Obj("name", "Yiqikan.md", "text", ticket);
        Func<bool> unexpected = () => { throw new Exception("unexpected overwrite prompt"); };
        bool asked = false;
        foreach (var invalid in new[] { Json.Obj(), Json.Obj("text", 1), Json.Obj("text", "hi"),
            Json.Obj("name", "other.md", "text", ticket), Json.Obj("path", path, "text", ticket),
            Json.Obj("text", ticket + "\0"), Json.Obj("text", ticket + "\ud800"),
            Json.Obj("text", ticket + new string('字', 22000)) })
            Reject(() => TicketFile.SaveWith(invalid, delegate { asked = true; return null; }, unexpected), "INVALID_TEXT");
        Check(!asked, "invalid text opened dialog");
        string maximum = ticket + new string('a', 65536 - Encoding.UTF8.GetByteCount(ticket));
        var result = Json.Dict(TicketFile.SaveWith(Json.Obj("text", maximum), () => null, unexpected));
        Check(result.Count == 2 && !Json.Bool(result, "saved") && Json.Bool(result, "cancelled"), "cancel");
        Reject(() => TicketFile.SaveWith(Json.Obj("text", maximum + "a"), () => null, unexpected), "INVALID_TEXT");
        foreach (string bad in new[] { "", "relative.md", @"\\computer\share\file.md", @"\\?\C:\folder\file.md",
            path + ".exe", path + ":stream.md", path + " ", Path.Combine(dir, "aux.md"), Path.Combine(dir, ".hide.md"),
            Path.Combine(dir, "a", "..", "file.md") })
            Reject(() => TicketFile.SaveWith(plain, () => bad, unexpected), "INVALID_PATH");

        result = Json.Dict(TicketFile.SaveWith(plain, () => path, unexpected));
        Check(result.Count == 2 && Json.Bool(result, "saved") && !Json.Bool(result, "cancelled"), "path-free receipt");
        Check(Encoding.UTF8.GetString(File.ReadAllBytes(path)) == ticket, "exact UTF-8 without BOM");
        File.WriteAllText(path, "original");
        result = Json.Dict(TicketFile.SaveWith(named, () => path, () => false));
        Check(Json.Bool(result, "cancelled") && File.ReadAllText(path) == "original", "declined overwrite");
        using (File.Open(path, FileMode.Open, FileAccess.Read, FileShare.None))
            Reject(() => TicketFile.SaveWith(named, () => path, () => true), "SAVE_FAILED");
        Check(File.ReadAllText(path) == "original" && Directory.GetFiles(dir).Length == 1, "failed save left artifacts");
        File.SetAttributes(path, FileAttributes.Hidden);
        Reject(() => TicketFile.SaveWith(named, () => path, unexpected), "INVALID_PATH");
        File.SetAttributes(path, FileAttributes.Normal);
        string link = Path.Combine(dir, "copy.md");
        if (CreateSymbolicLink(link, path, 2) || CreateSymbolicLink(link, path, 0))
        {
            try { Reject(() => TicketFile.SaveWith(named, () => link, unexpected), "INVALID_PATH"); }
            finally { File.Delete(link); }
        }
        else Console.WriteLine("SKIP: file symlinks unavailable");
        string folder = Path.Combine(dir, "folder.md");
        Directory.CreateDirectory(folder);
        try
        {
            Reject(() => TicketFile.SaveWith(named, () => folder, unexpected), "INVALID_PATH");
            if (CreateSymbolicLink(link, folder, 3) || CreateSymbolicLink(link, folder, 1))
            {
                try { Reject(() => TicketFile.SaveWith(named, () => Path.Combine(link, "foo.md"), unexpected), "INVALID_PATH"); }
                finally { Directory.Delete(link); }
            }
            else Console.WriteLine("SKIP: directory symlinks unavailable");
            File.SetAttributes(folder, FileAttributes.Hidden);
            Reject(() => TicketFile.SaveWith(named, () => Path.Combine(folder, "foo.md"), unexpected), "INVALID_PATH");
        }
        finally { Directory.Delete(folder); }
        bool hard = CreateHardLink(link, path, IntPtr.Zero);
        TicketFile.SaveWith(named, () => path, () => true);
        Check(File.ReadAllText(path) == ticket, "approved overwrite");
        if (hard) Check(File.ReadAllText(link) == "original", "modified hard-linked document");
        else Console.WriteLine("SKIP: hard links unavailable");
    }

    static void Main()
    {
        SubstituteRequests();
        string dir = Path.Combine(Path.GetTempPath(), "yqk-dispatch-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        try { Tickets(dir); }
        finally
        {
            foreach (string file in Directory.GetFiles(dir)) File.Delete(file);
            Directory.Delete(dir);
        }
        foreach (string name in new[] { "gesture", "pointer", "drag", "key", "float" })
            Check(MainWindow.EventPages("window." + name) == MainWindow.Pages.Player, name);
        Check(MainWindow.EventPages("window.go") == MainWindow.Pages.Panel, "panel navigation");
        foreach (string name in new[] { "plugin.event", "playback.updated", "queue.updated", "ui.toast" })
            Check(MainWindow.EventPages(name) == MainWindow.Pages.Both, name);

        var probe = new Counter();
        LinePipe.Encode(Json.Obj("payload", probe), 65536);
        Check(probe.Reads() == 1, "duplicate encoding");

        var msg = Json.Obj("type", "plugin.call", "payload", Json.Obj("text", "你好\\n\n🎬"));
        string json = Json.Text(msg);
        int limit = Encoding.UTF8.GetByteCount(json) + 2;
        Check(Encoding.UTF8.GetString(LinePipe.Encode(msg, limit)) == json + "\n", "UTF-8 frame boundary");
        Check(Encoding.UTF8.GetString(LinePipe.Encode(msg)) == json + "\n", "mpv frame");
        try
        {
            LinePipe.Encode(msg, limit - 1);
            throw new Exception("oversized frame was accepted");
        }
        catch (AppError e) { Check(e.Code == "MESSAGE_TOO_LARGE", "frame size error"); }
    }
}
