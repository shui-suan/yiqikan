using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Pipes;
using System.Threading;
using Yiqikan;

// This executable also doubles as a harmless fake player for launcher/timeout checks.
class PlayerChoiceChecks
{
    static string data, config, fake, bundle;

    static void Check(bool ok, string why) { if (!ok) throw new Exception(why); }

    static Dictionary<string, object> Pick(Dictionary<string, object> payload, Func<string> browse = null, Func<string, bool> confirm = null)
    {
        var answer = PlayerChoice.ChooseWith(data, bundle, payload,
            browse ?? delegate { throw new Exception("unexpected browse"); },
            confirm ?? delegate { throw new Exception("unexpected confirmation"); }).GetAwaiter().GetResult();
        Check(!Json.Text(answer).Contains("yqk-choice-"), "path in answer");
        return Json.Dict(answer);
    }

    static void Reject(string code, Action action)
    {
        try { action(); }
        catch (AppError e)
        {
            Check(e.Code == code && !Json.Text(e.ToDict()).Contains("yqk-choice-"), "wrong error: " + e.Code);
            return;
        }
        throw new Exception("expected " + code);
    }

    static void Invalid()
    {
        string wrongType = Path.Combine(Directory.CreateDirectory("invalid").FullName, "vlc.exe");
        File.WriteAllText(wrongType, "This is not a program.");
        foreach (var bad in new[] { null, "mpvnet.exe", "mpv.net.exe", "mpv.cmd", "MPV.EXE ", "player-mpv.exe", "vlc.exe:mpv.exe",
            "mpc-be32.exe", "mpc-hc64.exe.exe", "mpv.exe\n", "mpv.com" })
            Check(PlayerChoice.Kind(bad) == null, "unexpected name");
        foreach (var bad in new[] { fake + ":mpv.exe", fake + ".exe", "mpv.exe", @"C:mpv.exe", @"\\localhost\share\mpv.exe",
            @"\\?\" + fake, @"\\.\pipe\mpv.exe", data + @"\.\mpv.exe", data + @"\NUL\mpv.exe",
            data + @"\linked\mpv.exe", data + @"\link\vlc.exe", wrongType })
        {
            File.WriteAllText(config, Json.Text(Json.Obj("path", bad, "engine", PlayerChoice.Kind(bad))));
            Check(PlayerChoice.SavedPath(data) == null, "unsafe saved path");
            Reject("INVALID_PLAYER", () => Pick(Json.Obj("choice", "browse"), () => bad));
        }
        foreach (var bad in new[] { "bad json", new string(' ', 8193), Json.Text(Json.Obj("engine", "vlc", "path", fake)),
            Json.Text(Json.Obj("engine", "mpv", "path", fake, "args", new string[0])) })
        {
            File.WriteAllText(config, bad);
            Check(PlayerChoice.SavedPath(data) == null, "bad settings");
        }
        foreach (var payload in new[] { null, Json.Obj(), Json.Obj("choice", 1), Json.Obj("choice", fake), Json.Obj("path", fake),
            Json.Obj("choice", "browse", "path", fake), Json.Obj("choice", "bundled", "x", 0), Json.Obj("choice", new string('0', 32)) })
            Reject("BAD_REQUEST", () => Pick(payload));
        Check(!File.Exists("started"), "launched untrusted executable");
        var fallback = Settings.Load(new string[0]);
        Check(fallback.Mpv == bundle && fallback.Fallback && !fallback.External, "damaged configuration startup");
    }

    static void Candidates()
    {
        var before = File.ReadAllText(config);
        var list = PlayerChoice.List(data, bundle);
        Check(Json.Bool(list, "bundled") && Json.Str(list, "saved") == "bundled", "default");
        Check(!Json.Text(list).Contains("yqk-choice-"), "path in listing");
        var candidates = (List<object>)list["candidates"];
        var ids = new Dictionary<string, string>();
        foreach (var item in candidates)
        {
            var c = Json.Dict(item);
            if (Json.Str(c, "source") != "path") continue;
            string engine = Json.Str(c, "engine");
            Check(Json.Bool(c, "supported") == (engine != "mpv.net"), "support flag");
            ids[engine] = Json.Str(c, "id");
        }
        Check(ids.Count == 5, "unexpected PATH candidates");
        Check(Json.Bool(Pick(Json.Obj("choice", "browse"), () => null), "cancelled"), "browse cancelled");
        Reject("INVALID_PLAYER", () => Pick(Json.Obj("choice", ids["mpv.net"])));
        Check(Json.Bool(Pick(Json.Obj("choice", ids["mpv"]), null, p => p != fake), "cancelled"), "candidate cancelled");
        Check(!File.Exists("started") && File.ReadAllText(config) == before, "consent bypass");
        Environment.SetEnvironmentVariable("PATH", "");
        Reject("BAD_REQUEST", () => Pick(Json.Obj("choice", ids["vlc"])));
        Environment.SetEnvironmentVariable("PATH", data);
        foreach (var name in new[] { "vlc", "MPC-HC", "mpc-hc64", "mpc-be", "MPC-BE64" })
        {
            string path = Path.Combine(data, name + ".exe"), kind = name.ToLowerInvariant().Replace("64", "");
            var result = name == "vlc" ? Pick(Json.Obj("choice", ids[kind]), null, p => p == path)
                : Pick(Json.Obj("choice", "browse"), () => path, p => p == path);
            Check(Json.Bool(result, "saved") && Json.Bool(result, "restart_required") && Json.Str(result, "engine") == kind, "save");
            Check(PlayerChoice.SavedPath(data) == path && !File.Exists("started"), "external player probe must not execute it");
            Check(Json.Str(PlayerChoice.List(data, bundle), "saved") == kind, "saved label");
        }
        Reject("INVALID_PLAYER", () => Pick(Json.Obj("choice", "browse"), () => bundle));
        string previous = File.ReadAllText(config);
        using (var locked = File.Open(config, FileMode.Open, FileAccess.Read, FileShare.Read))
            Reject("STORAGE_ERROR", () => Pick(Json.Obj("choice", "browse"), () => Path.Combine(data, "vlc.exe"), p => true));
        Check(File.ReadAllText(config) == previous, "save failure overwrote settings");
        File.Delete(bundle);
        var external = Settings.Load(new string[0]);
        Check(external.External && external.Dual && external.Engine == "mpc-be" && !external.Fallback,
            "saved external choice without bundled mpv");
        Check(Settings.Load(new[] { "--choose-player" }).ChoosePlayer && !File.Exists("started"), "standalone picker");
        Reject("PLAYER_UNAVAILABLE", () => Pick(Json.Obj("choice", "bundled")));
        Check(PlayerChoice.SavedPath(data) != null, "lost preference on missing bundle");
        foreach (var mode in new[] { "version", "no-pipe", "no-reply" })
        {
            Environment.SetEnvironmentVariable("YQK_TEST_HANG", mode);
            File.Delete("started");
            var timer = Stopwatch.StartNew();
            Reject("INVALID_PLAYER", () => Pick(Json.Obj("choice", "browse"), () => fake, p => p == fake));
            Check(timer.ElapsedMilliseconds < 8500 && File.Exists("started"), "probe timeout: " + mode);
            string[] launches = File.ReadAllLines("started");
            Check(launches[0].Contains("--no-config --version"), "version arguments");
            if (mode != "version")
                Check(launches.Length == 2 && launches[1].Contains("--no-config --load-scripts=no --ytdl=no") &&
                    launches[1].Contains("--input-ipc-server="), "IPC arguments");
            int pid = int.Parse(File.ReadAllText("sleeping"));
            try { using (var p = Process.GetProcessById(pid)) Check(p.HasExited, "surviving probe: " + mode); }
            catch (ArgumentException) { } // The process is already gone.
            File.Delete("sleeping");
        }
        Environment.SetEnvironmentVariable("YQK_TEST_HANG", null);
        Check(File.ReadAllText(config) == previous, "failed probe overwrote settings");
        File.Copy(fake, bundle);
        Check(Json.Str(Pick(Json.Obj("choice", "bundled")), "engine") == "bundled" && !File.Exists(config), "reset");
    }

    static void Main(string[] args)
    {
        Check(!PlayerChoice.Compatible(null) && !PlayerChoice.Compatible("mpv 0.37.0") &&
            !PlayerChoice.Compatible("mpv.net 6.0") && PlayerChoice.Compatible("mpv 0.38.0") &&
            PlayerChoice.Compatible("mpv v0.42.0-269") && PlayerChoice.Compatible("mpv 1.0.1"), "minimum version");
        string exe = System.Reflection.Assembly.GetExecutingAssembly().Location;
        if (Path.GetFileName(exe) != "check.exe")
        {
            File.AppendAllText("started", string.Join(" ", args) + "\n");
            string mode = Environment.GetEnvironmentVariable("YQK_TEST_HANG");
            if (Array.IndexOf(args, "--version") >= 0 && mode != "version") return;
            File.WriteAllText("sleeping", Process.GetCurrentProcess().Id.ToString());
            if (mode == "no-reply")
            {
                string name = Path.GetFileName(Array.Find(args, a => a.StartsWith("--input-ipc-server=")));
                using (var server = new NamedPipeServerStream(name))
                {
                    server.WaitForConnection();
                    Thread.Sleep(15000);
                }
            }
            else Thread.Sleep(15000);
            return;
        }
        data = Directory.GetCurrentDirectory();
        config = PlayerChoice.ConfigFile(data);
        fake = Path.Combine(data, "mpv.exe");
        bundle = Path.Combine(Directory.CreateDirectory("bundle").FullName, "mpv.exe");
        File.WriteAllText("index.html", "");
        File.WriteAllText("desktop.json", Json.Text(Json.Obj("ui", data, "data", data, "mpv", bundle, "mpv_config", data)));
        Environment.SetEnvironmentVariable("PATH", data + ";." + ";" + data);
        foreach (var file in new[] { "mpv.exe", "mpvnet.exe", "vlc.exe", "mpc-hc.exe", "mpc-hc64.exe", "mpc-be.exe", "mpc-be64.exe",
            bundle, @"linked\vlc.exe" }) File.Copy(exe, file);
        Check(PlayerChoice.Extractor(bundle, fake) == null, "must not scan PATH for yt-dlp");
        var bogus = Path.Combine(data, "yt-dlp.exe");
        File.Copy(exe, bogus);
        Check(PlayerChoice.Extractor(bundle, fake) == null, "must not launch an unrelated executable near selected mpv");
        File.Delete(bogus);
        Invalid();
        Candidates();
        Console.WriteLine("Passed local path, discovery, consent, timeout, storage and privacy checks");
        if (args[0].Length == 0) { Console.WriteLine("Skipped real mpv (set YQK_MPV)"); return; }
        Check(Json.Bool(Pick(Json.Obj("choice", "browse"), () => args[0], p => p == args[0]), "saved"), "real mpv");
        Check(PlayerChoice.SavedPath(data) == args[0], "mpv saved path");
        var settings = Settings.Load(new string[0]);
        Check(settings.Engine == "mpv" && settings.Mpv == args[0] && !settings.Fallback && !settings.External, "local mpv startup");
        Console.WriteLine("Passed real mpv version and JSON IPC probe");
        string tool = Environment.GetEnvironmentVariable("YQK_TEST_YTDLP");
        if (!String.IsNullOrEmpty(tool))
        {
            var local = Directory.CreateDirectory("本机 播放器,乙").FullName;
            var player = Path.Combine(local, "mpv.exe");
            File.Copy(fake, player);
            var bundledTool = Path.Combine(Path.GetDirectoryName(bundle), "yt-dlp.exe");
            var adjacent = Path.Combine(local, "yt-dlp.exe");
            File.Copy(tool, adjacent);
            Check(PlayerChoice.Extractor(bundle, player) == adjacent, "adjacent tool not found");
            Check(PlayerChoice.Extractor(bundle, bundle) == null, "unexpected bundled fallback");
            File.Copy(tool, bundledTool);
            Check(PlayerChoice.Extractor(bundle, player) == bundledTool, "bundled tool must win");
            Console.WriteLine("Passed pinned yt-dlp priority and adjacent fallback");
        }
    }
}
