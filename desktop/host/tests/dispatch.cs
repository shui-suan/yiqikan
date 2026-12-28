using System;
using System.Collections.Generic;
using System.IO;
using System.Threading.Tasks;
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

    static void FolderRequests()
    {
        var start = new System.Diagnostics.ProcessStartInfo { UseShellExecute = false };
        start.EnvironmentVariables["NO_PROXY"] = "intranet.example";
        Player.ProtectLoopback(start);
        Check(start.EnvironmentVariables["no_proxy"] == "intranet.example,127.0.0.1,localhost,::1", "agent bypass");
        MainWindow.CheckWebRequest("window.open_folder", Json.Obj());
        MainWindow.CheckWebRequest("window.drop", Json.Obj("mode", "folder", "entry", null, "to", 0));
        foreach (string key in new[] { "path", "Path", "folder", "directory", "files", "args" })
            Reject(() => MainWindow.CheckWebRequest("window.drop", Json.Obj("mode", "folder", key, @"C:\private")), "BAD_REQUEST");
        foreach (string raw in new[] { "path", "Path", "mode", "room_session", "files", "directory" })
            Reject(() => MainWindow.CheckWebRequest("window.open_folder", Json.Obj(raw, null)), "BAD_REQUEST");
        foreach (string type in new[] { "queue.import_folder", " Queue.Import_Folder ", "import_folder" })
        {
            Reject(() => MainWindow.CheckWebRequest(type, Json.Obj()), "BAD_REQUEST");
            Reject(() => MainWindow.CheckWebRequest("plugin.call",
                Json.Obj("action", type, "plugin_id", "queue")), "BAD_REQUEST");
        }
        MainWindow.CheckWebRequest("window.open_library", Json.Obj());
        foreach (string raw in new[] { "url", "username", "password", "allow_private", "allow_http" })
            Reject(() => MainWindow.CheckWebRequest("window.open_library", Json.Obj(raw, "x")), "BAD_REQUEST");
        foreach (string type in new[] { "library.connect", " LIBRARY.CONNECT ", "library_connect" })
        {
            Reject(() => MainWindow.CheckWebRequest(type, Json.Obj()), "BAD_REQUEST");
            Reject(() => MainWindow.CheckWebRequest("plugin.call", Json.Obj("action", type)), "BAD_REQUEST");
        }
        var reply = Json.Obj("added", 2, "total", 3, "duplicates", 1, "rev", 4, "path", @"C:\private");
        var data = Json.Dict(MainWindow.FolderResult(reply));
        Check(data.Count == 5 && !Json.Text(data).Contains("private") &&
            Json.Num(data, "added", -1) == 2 && !Json.Bool(data, "cancelled"), "private folder result");
        reply["added"] = @"C:\private";
        Reject(() => MainWindow.FolderResult(reply), "BAD_REQUEST");
    }

    static void FolderDrops(string dir)
    {
        string season = Path.Combine(dir, "Season 1.srt"), link = Path.Combine(dir, "alias");
        Directory.CreateDirectory(season);
        try
        {
            string video = Path.Combine(season, "EP01.mkv");
            File.WriteAllText(video, "test");
            foreach (string mode in new[] { "play", "queue", "subtitle", "room", "folder" })
                Check(MainWindow.IsFolderDrop(new[] { season }, mode), "misclassified directory");
            Check(!MainWindow.IsFolderDrop(new[] { video }, "play"), "misclassified video");
            Reject(() => MainWindow.IsFolderDrop(new[] { video }, "folder"), "INVALID_FOLDER");
            Reject(() => MainWindow.IsFolderDrop(new[] { video, season }, "room"), "INVALID_FOLDER");
            foreach (string path in new[] { null, "", "relative", @"\\server\share", @"\\.\PhysicalDrive0", @"\\?\" + season,
                @"C:\NUL", dir + @"\..", dir + ":stream", dir + @"\LPT1.mp4", "https://example.org" })
                Reject(() => MainWindow.IsFolderDrop(new[] { path }, "play"), "INVALID_FOLDER");
            if (CreateSymbolicLink(link, dir, 3) || CreateSymbolicLink(link, dir, 1))
            {
                try
                {
                    Reject(() => MainWindow.IsFolderDrop(new[] { link }, "folder"), "INVALID_FOLDER");
                    Reject(() => MainWindow.IsFolderDrop(new[] { Path.Combine(link, "Season 1.srt") }, "room"), "INVALID_FOLDER");
                }
                finally { Directory.Delete(link); }
            }
            else Console.WriteLine("SKIP: directory symlinks unavailable");
            Console.WriteLine("PASS native drop dispatch, path privacy, mixed files and invalid paths");
        }
        finally { Directory.Delete(season, true); }
    }

    static void MediaRequests(string dir)
    {
        foreach (var name in new[] { "window.open_audio", "window.open_playlist", "control.screenshot" })
        {
            MainWindow.CheckWebRequest(name, Json.Obj());
            foreach (var key in new[] { "path", "Path", "entry", "files", "args", "filename", "room_session" })
                Reject(() => MainWindow.CheckWebRequest(name, Json.Obj(key, dir)), "BAD_REQUEST");
        }
        foreach (var name in new[] { "control.audio_file", " CONTROL_AUDIO_FILE ", "audio.file", "audio_file",
            "queue.import_playlist", " queue_IMPORT_playlist ", "import.playlist", "import_playlist",
            "subtitle_file", "control.subtitle.file", "screenshot", " control_SCREENSHOT " })
        {
            Reject(() => MainWindow.CheckWebRequest(name, Json.Obj("path", dir)), "BAD_REQUEST");
            Reject(() => MainWindow.CheckWebRequest(" Plugin.Call ", Json.Obj("action", name)), "BAD_REQUEST");
            Reject(() => MainWindow.CheckWebRequest("PLUGIN_CALL", Json.Obj("action", name)), "BAD_REQUEST");
        }
        Reject(() => MainWindow.CheckWebRequest("plugin.call", Json.Obj("action", "control.screenshot")), "BAD_REQUEST");
        foreach (var mode in new[] { "audio", "playlist" })
        {
            Reject(() => MainWindow.CheckWebRequest("window.drop", Json.Obj("mode", mode, "path", dir)), "BAD_REQUEST");
            Reject(() => MainWindow.IsFolderDrop(new[] { dir }, mode), "BAD_REQUEST");
            Reject(() => LocalMedia.Route(new string[0], mode, true), "BAD_REQUEST");
            Reject(() => LocalMedia.Route(new[] { "film.mkv" }, mode, true), "BAD_REQUEST");
        }
        string path = Path.Combine(dir, "私有.WaV");
        File.WriteAllText(path, "sample");
        try
        {
            Check(!MainWindow.IsFolderDrop(new[] { path }, "audio"), "ordinary audio file");
            var link = Path.Combine(dir, "alias.wav");
            if (CreateSymbolicLink(link, path, 2) || CreateSymbolicLink(link, path, 0))
            {
                try { Reject(() => MainWindow.IsFolderDrop(new[] { link }, "audio"), "INVALID_FOLDER"); }
                finally { File.Delete(link); }
            }
        }
        finally { File.Delete(path); }
        foreach (var mode in new[] { "play", "queue", "room" })
        {
            foreach (string ext in "mka flac aac ac3 opus wav mp3 ogg m4a dts eac3 wma".Split(' '))
                Check(LocalMedia.Route(new[] { "voice." + ext.ToUpperInvariant() }, mode, true) == "audio", "audio drop");
            Check(LocalMedia.Route(new[] { "list.m3U" }, mode, true) == "playlist", "playlist drop");
            Check(LocalMedia.Route(new[] { "list.M3U8" }, mode, false) == "playlist", "idle playlist");
            Check(LocalMedia.Route(new[] { path }, mode, false) == (mode == "room" ? "audio" : null), "idle audio");
            Check(LocalMedia.Route(new[] { "film.mkv", "film2.mp4" }, mode, true) == null, "legacy video batch");
            foreach (var files in new[] { new[] { path, path }, new[] { path, "film.mkv" }, new[] { "film.mkv", "list.m3u" },
                new[] { "sub.ass", path }, new[] { path, "list.m3u8" }, new[] { "a.m3u", "b.m3u" } })
                Reject(() => LocalMedia.Route(files, mode, true), "BAD_REQUEST");
        }
        Reject(() => LocalMedia.Route(new[] { path }, "playlist", true), "BAD_REQUEST");
        Reject(() => LocalMedia.Route(new[] { "a.m3u" }, "audio", true), "BAD_REQUEST");
        var mapping = new Dictionary<string, string> { { "audio", "control.audio_file" },
            { "playlist", "queue.import_playlist" }, { "screenshot", "control.screenshot" } };
        foreach (var pair in mapping)
        {
            var response = Json.Obj("added", 1, "duplicates", 0, "total", 2, "rev", 4, "path", path,
                "filename", "Yiqikan-20261228-124959-012345abcdef.png");
            Func<string, Dictionary<string, object>, Task<object>> backend = (kind, args) => {
                Check(kind == pair.Value, "unexpected bridge command");
                if (kind == "control.screenshot") Check(args.Count == 0, "screenshot parameters");
                else
                {
                    Check(Json.Str(args, "path") == path, "wrong local file");
                    Check(kind == "control.audio_file" ? args.Count == 2 && object.Equals(args["entry"], 7)
                        : args.Count == 1, "unsafe bridge payload");
                }
                return Task.FromResult<object>(response);
            };
            if (pair.Key == "audio")
                foreach (var entry in new object[] { null, false, "7", 0, -1 })
                    Reject(() => LocalMedia.Request(pair.Key, path, backend, entry).GetAwaiter().GetResult(), "STALE_MEDIA");
            var data = Json.Dict(LocalMedia.Request(pair.Key, path, backend, 7).GetAwaiter().GetResult());
            Check(!Json.Text(data).Contains("yqk-dispatch-"), "unsanitized receipt");
            if (pair.Key == "screenshot")
            {
                Check(data.Count == 1 && data.ContainsKey("filename"), "screenshot receipt");
                response["filename"] = path;
                Reject(() => LocalMedia.Request(pair.Key, path, backend).GetAwaiter().GetResult(), "SCREENSHOT_FAILED");
            }
            else Check(Json.Bool(data, pair.Key) && data.Count == (pair.Key == "audio" ? 1 : 6), "file receipt");
            Reject(() => LocalMedia.Request(pair.Key, path, (k, a) => {
                throw new BridgeFailure(Json.Obj("code", "BAD_REQUEST", "message", path, "detail", dir));
            }, 7).GetAwaiter().GetResult(), "BAD_REQUEST");
        }
        Console.WriteLine("PASS audio, playlist and screenshot routing, aliases, privacy and error redaction");
    }

    static void SubstituteRequests()
    {
        const string session = "abcdef0123456789abcdef01";
        const string picker = "window.open_substitute";
        var ids = Json.Obj("room_session", session, "room_item_id", "42");
        MainWindow.CheckWebRequest("queue.poster", ids);
        MainWindow.CheckWebRequest("queue.poster", Json.Obj("id", "it_42"));
        var link = Json.Obj("input", "https://example.org/video?x=1");
        MainWindow.CheckWebRequest("open", link);
        MainWindow.CheckWebRequest("plugin.call", Json.Obj("plugin_id", "sync", "action", "room.add", "args", link));
        foreach (var invalid in new[] { Json.Obj("room_session", session, "room_item_id", "9007199254740992"),
            Json.Obj("room_session", session, "room_item_id", 42), Json.Obj("id", "https://example.org/"),
            Json.Obj("id", "it_42", "uri", "https://example.org/") })
            Reject(() => MainWindow.CheckWebRequest("queue.poster", invalid), "BAD_REQUEST");
        MainWindow.CheckWebRequest("queue.add", Json.Dict(Json.Parse(Json.Text(Json.Obj("items", new object[] { link })))));
        foreach (string source in new[] { @"C:\private.mkv", @"\\host\share\x.mp4", "file:///x", "edl://x", "../x" })
        {
            var row = Json.Obj("input", source);
            Reject(() => MainWindow.CheckWebRequest("queue.poster", Json.Obj("id", source)), "BAD_REQUEST");
            Reject(() => MainWindow.CheckWebRequest("queue.poster", Json.Obj("id", "it_42", "path", source)), "BAD_REQUEST");
            Reject(() => MainWindow.CheckWebRequest("open", row), "BAD_REQUEST");
            Reject(() => MainWindow.CheckWebRequest("queue.add", Json.Obj("items", new object[] { link, row })), "BAD_REQUEST");
            foreach (string action in new[] { "room.add", "add", "room.add_files", "add_files" })
                Reject(() => MainWindow.CheckWebRequest("plugin.call", Json.Obj("plugin_id", "sync", "action", action,
                    "args", Json.Obj("input", source, "files", new[] { source }))), "BAD_REQUEST");
        }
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

    static void ReplayRequests()
    {
        const string open = "window.open_replay", save = "window.save_replay";
        foreach (var name in new[] { " replay.import ", "replay.export", "IMPORT", "ExPoRt", "replay_import", "replay_export" })
        {
            Reject(() => MainWindow.CheckWebRequest(name, Json.Obj()), "BAD_REQUEST");
            Reject(() => MainWindow.CheckWebRequest("plugin.call", Json.Obj("action", name)), "BAD_REQUEST");
            Reject(() => MainWindow.CheckWebRequest("plugin.call", Json.Obj("plugin_id", "Replay", "action", name)), "BAD_REQUEST");
        }
        MainWindow.CheckWebRequest("plugin.call", Json.Obj("plugin_id", "hall", "action", "import"));
        MainWindow.CheckWebRequest("bookmark.export", Json.Obj());
        MainWindow.CheckWebRequest("replay.answer", Json.Obj());
        MainWindow.CheckWebRequest(open, Json.Obj("entry", 1, "offset", -600));
        MainWindow.CheckWebRequest(save, Json.Obj("entry", 1, "mode", "receipt", "rev", 0));
        MainWindow.CheckWebRequest(save, Json.Dict(Json.Parse(
            "{\"entry\":1,\"mode\":\"create\",\"events\":[{\"kind\":\"note\",\"text\":\"你好\",\"at\":1}]}")));
        foreach (var bad in new[] { Json.Obj(), Json.Obj("entry", "1"), Json.Obj("entry", false),
            Json.Obj("entry", 1, "offset", 601), Json.Obj("entry", 1, "offset", "2"),
            Json.Obj("entry", 1, "path", "file"), Json.Obj("entry", 1, "text", "{}") })
            Reject(() => MainWindow.CheckWebRequest(open, bad), "BAD_REQUEST");
        foreach (var bad in new[] { Json.Obj("entry", 1, "mode", "receipt"),
            Json.Obj("entry", 1, "mode", "receipt", "rev", -1),
            Json.Obj("entry", 1, "mode", "receipt", "rev", 3, "path", "x"),
            Json.Obj("entry", 1, "mode", "create", "include_notes", true),
            Json.Obj("entry", 1, "mode", "create", "events", new object[201]),
            Json.Obj("entry", 1, "mode", "create", "events", "[]"),
            Json.Obj("entry", 1, "mode", "create", "text", "x"),
            Json.Obj("entry", 1, "mode", "create", "include_bookmarks", true, "Path", "x") })
            Reject(() => MainWindow.CheckWebRequest(save, bad), "BAD_REQUEST");
    }

    static void Replays(string dir)
    {
        ReplayRequests();
        string path = Path.Combine(dir, "追番 🎬.yqk-replay.json");
        const string body = "{\"format\":\"yiqikan.replay\",\"version\":1,\"events\":[{\"at\":2,\"kind\":\"note\",\"text\":\"🎊\"}]}";
        var open = Json.Obj("entry", 6, "offset", .25);
        var save = Json.Obj("entry", 6, "mode", "create", "include_bookmarks", true);
        int calls = 0, count = 1;
        bool active = true, lose = false;
        bool filtered = false;
        string document = body;
        Func<string, Dictionary<string, object>, Task<object>> backend = (kind, args) => {
            calls++;
            Check(!args.ContainsKey("path") && !Json.Text(args).Contains(dir), "file path in bridge call");
            if (lose) active = false;
            if (kind == "replay.import")
            {
                Check(Json.Str(args, "text") == document && Json.Num(args, "offset", -1) == .25, "import mismatch");
                return Task.FromResult<object>(Json.Obj("entry", 6, "count", count, "loaded", true, "rev", 3,
                    "quizzes", new object[0], "text", document, "answer", "private"));
            }
            Check(kind == "replay.export" && Json.Text(args) == Json.Text(save), "export payload");
            if (filtered)
                return Task.FromResult<object>(Json.Obj("entry", 6, "count", count, "text", document,
                    "merged", 2, "skipped", 1, "hidden_notes", 1, "damaged", true, "notes", "private"));
            return Task.FromResult<object>(Json.Obj("entry", 6, "count", count, "text", document));
        };
        Func<bool, string, bool, Dictionary<string, object>> transfer = (writing, filename, confirm) =>
            Json.Dict(LocalDocument.For("window.open_replay").Transfer(writing, writing ? save : open, backend, () => active,
                () => filename, () => confirm).GetAwaiter().GetResult());
        foreach (bool writing in new[] { true, false })
        {
            var cancel = transfer(writing, null, false);
            Check(Json.Bool(cancel, "cancelled") && !Json.Bool(cancel, "saved"), "cancelled picker");
            foreach (string bad in new[] { "", path + ".md", @"C:\nul.yqk-replay.json", path + ":s.yqk-replay.json",
                @"\\server\share\file.yqk-replay.json", @"\\?\C:\file.yqk-replay.json",
                Path.Combine(dir, "a", "..", "test.yqk-replay.json"), "relative.yqk-replay.json" })
                Reject(() => transfer(writing, bad, true), "INVALID_PATH");
        }
        Check(calls == 0, "invalid selection called bridge");
        active = false;
        Reject(() => transfer(true, path, true), "STALE_MEDIA");
        active = true;
        lose = true;
        Reject(() => transfer(true, path, true), "STALE_MEDIA");
        Check(!File.Exists(path), "saved after reconnect");
        active = true;
        lose = false;
        var saved = transfer(true, path, false);
        Check(saved.Count == 3 && Json.Bool(saved, "saved") && Json.Num(saved, "count", 0) == 1, "export result");
        filtered = true;
        var summary = transfer(true, path, true);
        Check(summary.Count == 7 && Json.Num(summary, "merged", 0) == 2 && Json.Num(summary, "hidden_notes", 0) == 1 &&
              Json.Num(summary, "skipped", 0) == 1 && Json.Bool(summary, "damaged") &&
              !summary.ContainsKey("text") && !summary.ContainsKey("notes"), "redacted export summary");
        filtered = false;
        Check(Encoding.UTF8.GetString(File.ReadAllBytes(path)) == body, "exact UTF8 export");
        Check(Json.Bool(transfer(true, path, false), "cancelled"), "declined overwrite");
        var loaded = transfer(false, path, false);
        Check(Json.Bool(loaded, "loaded") && Json.Num(loaded, "rev", 0) == 3 &&
            !loaded.ContainsKey("text") && !loaded.ContainsKey("answer") && !open.ContainsKey("text"), "private import");
        count = 201;
        Reject(() => transfer(true, path, true), "INVALID_REPLAY");
        count = 1;
        document = body + new string(' ', 65536 - Encoding.UTF8.GetByteCount(body));
        transfer(true, path, true);
        Check(new FileInfo(path).Length == 65536 && Json.Bool(transfer(false, path, true), "loaded"), "64KiB");
        document += "a";
        Reject(() => transfer(true, path, true), "INVALID_REPLAY");
        Check(new FileInfo(path).Length == 65536, "oversize failed to preserve original");
        File.AppendAllText(path, "a");
        int before = calls;
        Reject(() => transfer(false, path, false), "INVALID_REPLAY");
        File.WriteAllBytes(path, new byte[] { 255, 254, 123, 125 });
        Reject(() => transfer(false, path, false), "INVALID_REPLAY");
        Check(calls == before, "read invalid data");
        string link = Path.Combine(dir, "link.yqk-replay.json");
        if (CreateHardLink(link, path, IntPtr.Zero))
        {
            Reject(() => transfer(false, link, false), "INVALID_PATH");
            Reject(() => transfer(true, path, true), "INVALID_PATH");
            File.Delete(link);
        }
        if (CreateSymbolicLink(link, path, 2) || CreateSymbolicLink(link, path, 0))
        {
            try
            {
                Reject(() => transfer(false, link, false), "INVALID_PATH");
                Reject(() => transfer(true, link, true), "INVALID_PATH");
            }
            finally { File.Delete(link); }
        }
        Console.WriteLine("PASS replay file gate, frame limit, import privacy, overwrite, cancellation and reconnect");
    }

    static void PublicLists(string dir)
    {
        const string open = "window.open_list", save = "window.save_list";
        foreach (string method in new[] { "queue.public.import", " QUEUE.PUBLIC.EXPORT ",
                                          "queue_public_export", "public.import", "public_export" })
        {
            Reject(() => MainWindow.CheckWebRequest(method, Json.Obj()), "BAD_REQUEST");
            Reject(() => MainWindow.CheckWebRequest("plugin.call", Json.Obj("plugin_id", "queue",
                "action", method)), "BAD_REQUEST");
        }
        Reject(() => MainWindow.CheckWebRequest("plugin.call", Json.Obj("plugin_id", "queue.public",
            "action", "import")), "BAD_REQUEST");
        MainWindow.CheckWebRequest("queue.public.add", Json.Obj("token", "123", "indices", new object[] {1}));
        MainWindow.CheckWebRequest(open, Json.Obj());
        MainWindow.CheckWebRequest(save, Json.Obj());
        var selection = Json.Dict(Json.Parse("{\"ids\":[\"a_B.1\",\"b-2\"]}"));
        MainWindow.CheckWebRequest(save, selection);
        Reject(() => MainWindow.CheckWebRequest(open, selection), "BAD_REQUEST");
        foreach (var invalid in new[] { Json.Obj("text", "{}"), Json.Obj("path", @"C:\doc"),
            Json.Obj("room_session", "room"), Json.Obj("ids", "not-a-list"), Json.Obj("ids", null),
            Json.Obj("ids", new object[0]), Json.Obj("ids", new object[201]), Json.Obj("ids", new object[] { false }),
            Json.Obj("ids", new object[] { "" }), Json.Obj("ids", new object[] { @"D:\file" }),
            Json.Obj("ids", new object[] { "1", "1" }), Json.Obj("ids", new object[] { new string('x', 129) }),
            Json.Obj("ids", new object[] { "ok" }, "path", "x") })
        {
            Reject(() => MainWindow.CheckWebRequest(open, invalid), "BAD_REQUEST");
            Reject(() => MainWindow.CheckWebRequest(save, invalid), "BAD_REQUEST");
        }
        string path = Path.Combine(dir, "客厅 🎬.yqk-list.json");
        string doc = "{\"format\":\"yiqikan.list\",\"version\":1,\"items\":[{\"url\":\"https://www.bilibili.com/video/BV17Ky6zqETA/\",\"title\":\"🎬\"}]}";
        int count = 1, calls = 0;
        bool connected = true, reconnect = false;
        Func<string, Dictionary<string, object>, Task<object>> backend = (kind, args) => {
            ++calls;
            if (reconnect) connected = false;
            Check(!Json.Text(args).Contains(dir), "local list path sent to bridge");
            if (kind == "queue.public.import")
            {
                Check(args.Count == 1 && Json.Str(args, "text") == doc, "list import payload");
                var row = Json.Obj("index", 1, "url", "https://www.bilibili.com/video/BV17Ky6zqETA/",
                                   "title", "🎬", "path", "private");
                return Task.FromResult<object>(Json.Obj("token", "123", "count", count, "items", new object[] { row },
                    "text", doc, "metadata", "private"));
            }
            Check(kind == "queue.public.export" && Json.Text(args) == Json.Text(selection), "list selection");
            return Task.FromResult<object>(Json.Obj("text", doc, "count", count, "skipped", 1, "path", path));
        };
        Func<bool, string, bool, Dictionary<string, object>> transfer = (writing, filename, confirm) =>
            Json.Dict(LocalDocument.For(writing ? save : open).Transfer(writing, writing ? selection : Json.Obj(),
                backend, () => connected, () => filename, () => confirm).GetAwaiter().GetResult());
        foreach (bool writing in new[] { false, true })
        {
            Check(Json.Bool(transfer(writing, null, false), "cancelled"), "cancelled list picker");
            foreach (string bad in new[] { @"\\server\share\doc.yqk-list.json", @"\\?\C:\doc.yqk-list.json",
                @"C:\CON.yqk-list.json", @"C:\doc.yqk-list.json:x.yqk-list.json", path + ".yqk-replay.json",
                path + ".exe", "doc.yqk-list.json" })
                Reject(() => transfer(writing, bad, false), "INVALID_PATH");
        }
        Check(calls == 0, "invalid list selection called bridge");
        reconnect = true;
        Reject(() => transfer(true, path, false), "STALE_LIST");
        Check(!File.Exists(path), "wrote list after reconnect");
        reconnect = false;
        connected = true;
        var saved = transfer(true, path, false);
        Check(saved.Count == 4 && Json.Bool(saved, "saved") && Json.Num(saved, "skipped", -1) == 1 &&
              Json.Num(saved, "count", -1) == 1 && Encoding.UTF8.GetString(File.ReadAllBytes(path)) == doc, "save result");
        int before = calls;
        Check(Json.Bool(transfer(true, path, false), "cancelled") && before == calls, "declined replacement");
        var preview = transfer(false, path, true);
        Check(preview.Count == 4 && Json.Str(preview, "token") == "123" &&
              !Json.Text(preview).Contains("private") && !preview.ContainsKey("text"), "list preview leaked metadata");
        count = 2;
        Reject(() => transfer(false, path, false), "INVALID_LIST");
        count = 201;
        Reject(() => transfer(true, path, true), "INVALID_LIST");
        count = 1;
        doc += new string(' ', 65536 - Encoding.UTF8.GetByteCount(doc));
        transfer(true, path, true);
        Check(new FileInfo(path).Length == 65536 && Json.Str(transfer(false, path, false), "token") == "123",
              "64 KiB public list");
        doc += "a";
        Reject(() => transfer(true, path, true), "INVALID_LIST");
        Check(new FileInfo(path).Length == 65536, "failed export replaced list");
        before = calls;
        File.AppendAllText(path, "a");
        Reject(() => transfer(false, path, false), "INVALID_LIST");
        File.WriteAllBytes(path, new byte[] { 255, 254, 123 });
        Reject(() => transfer(false, path, false), "INVALID_LIST");
        string link = Path.Combine(dir, "link.yqk-list.json");
        if (CreateHardLink(link, path, IntPtr.Zero))
        {
            try
            {
                Reject(() => transfer(false, link, false), "INVALID_PATH");
                Reject(() => transfer(true, link, true), "INVALID_PATH");
            }
            finally { File.Delete(link); }
        }
        Check(before == calls, "unreadable or linked list reached bridge");
        Console.WriteLine("PASS list dialog limits, selection, isolation, redaction and atomic overwrite");
    }

    static void NetworkAddresses()
    {
        Func<string, bool, string> kind = (s, vpn) => MainWindow.RoomNetworkKind(System.Net.IPAddress.Parse(s), vpn);
        foreach (string bad in new[] { "::", "::1", "fe80::1%2", "ff02::1", "fec0::1",
                                       "::ffff:10.0.0.1", "fd00::1%5", "169.254.1.2", "127.0.0.1" })
            Check(kind(bad, true) == null, "unusable room interface");
        foreach (string addr in new[] { "240e::1", "fd00::2", "fc01::abcd", "192.168.2.1" })
            Check(kind(addr, false) == "lan" && kind(addr, true) == "vpn", "IPv4 + IPv6 selection");
        Check(kind("fd7a:115c:a1e0::42", false) == "vpn" && kind("100.64.0.1", false) == "vpn", "overlay");
        Console.WriteLine("PASS IPv6 public, ULA, VPN and scope filtering");
    }

    static void Main()
    {
        NetworkAddresses();
        MainWindow.CheckWebRequest("window.components", Json.Obj());
        foreach (string component in new[] { "mpv", "yt-dlp", "deno", "browser" })
        {
            MainWindow.CheckWebRequest("window.component_install", Json.Obj("id", component, "replace", false));
            foreach (string field in new[] { "url", "path", "args", "sha256", "manifest", "registry" })
                Reject(() => MainWindow.CheckWebRequest("window.component_install",
                    Json.Obj("id", component, field, "x")), "BAD_REQUEST");
        }
        MainWindow.CheckWebRequest("window.component_remove", Json.Obj("id", "browser"));
        Reject(() => MainWindow.CheckWebRequest("window.component_remove", Json.Obj("id", "mpv")), "BAD_REQUEST");
        Reject(() => MainWindow.CheckWebRequest("window.component_install", Json.Obj("id", "../deno")), "BAD_REQUEST");
        Reject(() => MainWindow.CheckWebRequest("window.component_install", Json.Obj("id", "mpv", "replace", 1)), "BAD_REQUEST");
        Reject(() => MainWindow.CheckWebRequest("components.reload", Json.Obj("id", "yt-dlp")), "BAD_REQUEST");
        SubstituteRequests();
        FolderRequests();
        string dir = Path.Combine(Path.GetTempPath(), "yqk-dispatch-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        try { FolderDrops(dir); MediaRequests(dir); Tickets(dir); Replays(dir); PublicLists(dir); }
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
