// Load the actual release assembly. No host sources, WebView2, mouse or keyboard are needed.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading.Tasks;
using System.Windows.Forms;
using Map = System.Collections.Generic.Dictionary<string, object>;

class EngineSession
{
    static Assembly host;
    static object bridge;
    static int starts;
    static Task connection;
    static int updates;

    static Type HostType(string name) { return host.GetType("Yiqikan." + name, true); }
    static object Call(object obj, string method, params object[] args)
    {
        var type = obj as Type ?? obj.GetType();
        return type.GetMethod(method).Invoke(obj is Type ? null : obj, args);
    }

    static object Field(object obj, string name) { return obj.GetType().GetField(name).GetValue(obj); }
    static void Check(bool ok, string message) { if (!ok) throw new Exception(message); }

    [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] static extern IntPtr GetThreadDesktop(uint id);
    [DllImport("user32.dll")] static extern bool GetUserObjectInformationW(IntPtr handle, int which,
        out int value, int size, out int needed);
    [DllImport("kernel32.dll")] static extern bool QueryInformationJobObject(IntPtr job, int info,
        [Out] byte[] data, int size, out int used);

    // Native.EndChildrenWithUs installs the host's kill-on-close job. Keep handles for the
    // actual decoder and companion so shutdown is verified before the job is destroyed.
    static List<Process> Children()
    {
        byte[] bytes = new byte[4096];
        int size;
        Check(QueryInformationJobObject(IntPtr.Zero, 3, bytes, bytes.Length, out size), "host job unavailable");
        var result = new List<Process>();
        int self = Process.GetCurrentProcess().Id;
        for (int i = 0; i < BitConverter.ToInt32(bytes, 4); i++)
        {
            int pid = BitConverter.ToInt32(bytes, 8 + i * IntPtr.Size);
            if (pid == self) continue;
            var p = Process.GetProcessById(pid);
            Check(p.Handle != IntPtr.Zero, "child handle");
            result.Add(p);
        }
        return result;
    }

    static async Task<Map> Request(string type, Map payload = null)
    {
        var task = (Task<object>)Call(bridge, "Request", type, payload ?? new Map());
        Check(await Task.WhenAny(task, Task.Delay(25000)) == task, "request timed out: " + type);
        return (Map)await task;
    }

    static async Task<Map> Snapshot() { return (Map)(await Request("hello"))["snapshot"]; }

    static async Task<double> Position(bool paused, double min, double max)
    {
        var clock = Stopwatch.StartNew();
        double pos = -1;
        do
        {
            var state = (Map)(await Snapshot())["playback"];
            pos = Convert.ToDouble(state["pos"]);
            if ((bool)state["ready"] && (bool)state["paused"] == paused && pos >= min && pos <= max)
                return pos;
            await Task.Delay(120);
        } while (clock.ElapsedMilliseconds < 8000);
        throw new Exception("playback did not settle, paused=" + paused + ", position=" + pos);
    }

    static async Task Play(string engine, object player, string executable, List<Process> children)
    {
        await (Task)Call(player, "Start");
        var clock = Stopwatch.StartNew();
        while (!(bool)bridge.GetType().GetProperty("Ready").GetValue(bridge, null))
        {
            Check(starts == 1 && !connection.IsCompleted && clock.ElapsedMilliseconds < 29000,
                "player or companion not connected");
            await Task.Delay(80);
        }
        var state = (Map)(await Snapshot())["player"];
        var caps = (Map)state["capabilities"];
        Check((string)state["engine"] == engine && (bool)caps["embedded_video"] == (engine == "mpv")
            && (bool)caps["online_video"] == (engine == "mpv") && (bool)caps["seek"] && (bool)caps["room"], "hello capabilities");
        Console.WriteLine("hello OK, embedded={0}, seek={1}, room={2}", caps["embedded_video"], caps["seek"], caps["room"]);
        string clip = Path.GetFullPath(@"media\SyncCheck.mkv");
        var opened = await Request("open", new Map { { "input", clip } });
        Check((string)opened["status"] == "loaded" && (string)opened["driver"] == engine, "open failed");
        double playing = await Position(false, .25, 10);
        children.AddRange(Children());
        string name = Path.GetFileNameWithoutExtension(executable).ToLowerInvariant();
        Check(children.FindAll(p => p.ProcessName.ToLowerInvariant() == name).Count == 1, "missing or duplicate decoder");
        Check(children.Exists(p => p.ProcessName == "python" || p.ProcessName == "pythonw"), "missing companion");
        Check(engine == "mpv" || !children.Exists(p => p.ProcessName.ToLowerInvariant() == "mpv"), "unexpected mpv");
        await Request("control.pause");
        await Task.Delay(400);
        double paused = await Position(true, 0, 12);
        await Request("control.seek", new Map { { "mode", "absolute" }, { "pos", 20 } });
        // Let the decoder report the actual position after the bridge's immediate seek acknowledgement.
        await Task.Delay(650);
        double sought = await Position(true, 18.5, 21.5);
        await Request("control.play");
        double resumed = await Position(false, sought + .9, 35);
        Check(starts == 1 && updates > 0, "unexpected restart or missing playback events");
        Console.WriteLine("play {0:F2}, pause {1:F2}, seek {2:F2}, resume {3:F2}", playing, paused, sought, resumed);
    }

    static async Task Run(string[] args, IntPtr handle)
    {
        var settings = Call(HostType("Settings"), "Load", (object)new[] { "--config", Path.GetFullPath("desktop.json") });
        string data = (string)Field(settings, "Data"), executable = (string)Field(settings, "Mpv");
        bool fallback = args[1] == "fallback";
        Check((string)Field(settings, "Engine") == args[0] && (bool)Field(settings, "Fallback") == fallback &&
            (bool)Field(settings, "Dual") && File.Exists((string)Field(settings, "BundledMpv")) == fallback &&
            (executable == (string)Field(settings, "BundledMpv")) == fallback, "wrong selection");
        Call(HostType("Log"), "Open", Path.Combine(data, "desktop.log"));
        var player = Activator.CreateInstance(HostType("Player"), settings, handle);
        bridge = Activator.CreateInstance(HostType("Bridge"), data);
        bridge.GetType().GetField("Event").SetValue(bridge, new Action<string, object>((type, payload) => {
            if (type == "playback.updated") updates++;
        }));
        player.GetType().GetField("Started").SetValue(player, new Action<int>(pid => {
            starts++;
            connection = (Task)Call(bridge, "Connect", pid);
        }));
        var children = new List<Process>();
        Exception failure = null;
        try { await Play(args[0], player, executable, children); }
        catch (Exception e) { failure = e; }
        Call(bridge, "Drop");
        await (Task)Call(player, "Stop");
        foreach (var p in children)
            using (p) Check(p.WaitForExit(4500), "child still alive: " + p.ProcessName);
        if (failure != null) throw failure;
        Console.WriteLine("PASS {0} {1}, {2} children exited", args[0], args[1], children.Count);
    }

    [STAThread]
    static int Main(string[] args)
    {
        int input, needed;
        if (!GetUserObjectInformationW(GetThreadDesktop(GetCurrentThreadId()), 6, out input, 4, out needed) || input != 0)
        {
            Console.Error.WriteLine("Use an isolated desktop. Refusing to start players on the input desktop.");
            return 2;
        }
        host = Assembly.LoadFrom(Path.GetFullPath("Yiqikan.exe"));
        Call(HostType("Native"), "EndChildrenWithUs");
        int code = 1;
        using (var window = new Form { ShowInTaskbar = false, Width = 640, Height = 360 })
        {
            var handle = window.Handle;
            window.BeginInvoke(new Action(async delegate
            {
                try { await Run(args, handle); code = 0; }
                catch (Exception e) { Console.Error.WriteLine(e.GetBaseException().Message); }
                finally { Application.ExitThread(); }
            }));
            Application.Run();
        }
        return code;
    }
}
