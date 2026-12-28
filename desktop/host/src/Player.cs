// 启动 mpv，并连上它：一条管道管窗口相关的按键（Player），一条管道连本机桥（Bridge）。
// 播放和片单只走本机桥；mpv 自己的管道只给窗口用，网页碰不到。
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Pipes;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace Yiqikan
{
    /// <summary>一行一个 JSON 的命名管道。所有回调都在界面线程上。</summary>
    class LinePipe
    {
        NamedPipeClientStream pipe;
        readonly SemaphoreSlim writing = new SemaphoreSlim(1);
        public Action<string> Line;
        public Action Closed;

        public async Task<bool> Connect(string path, int timeoutMs, Func<bool> stop)
        {
            string name = path.Substring(path.LastIndexOf('\\') + 1);
            var clock = Stopwatch.StartNew();
            while (clock.ElapsedMilliseconds < timeoutMs && !stop())
            {
                var p = new NamedPipeClientStream(".", name, PipeDirection.InOut, PipeOptions.Asynchronous);
                try
                {
                    // Connect 没有异步版本；管道还不存在时会一直占着 CPU 重试，所以每次只试一下
                    await Task.Run(delegate { p.Connect(0); });
                    pipe = p;
                    Read();
                    return true;
                }
                catch (TimeoutException) { p.Dispose(); }
                catch (IOException) { p.Dispose(); }
                await Task.Delay(50);
            }
            return false;
        }

        async void Read()
        {
            var mine = pipe;
            try
            {
                var r = new StreamReader(mine, new UTF8Encoding(false), false, 65536);
                string line;
                while ((line = await r.ReadLineAsync()) != null)
                {
                    try { if (Line != null) Line(line); }
                    catch (Exception e) { Log.Write("pipe line: " + e); }
                }
            }
            catch (IOException) { }
            catch (ObjectDisposedException) { }
            catch (InvalidOperationException) { }
            if (Closed != null) Closed();
        }

        // 长度检查和管道写入使用同一份 UTF-8 数据。桥的帧上限包含换行并预留一字节。
        internal static byte[] Encode(object msg, int maxFrame = int.MaxValue)
        {
            string text = Json.Text(msg);
            int size = Encoding.UTF8.GetByteCount(text);
            if (size > maxFrame - 2) throw new AppError("MESSAGE_TOO_LARGE", "内容太长了");
            var data = new byte[size + 1];
            Encoding.UTF8.GetBytes(text, 0, text.Length, data, 0);
            data[size] = (byte)'\n';
            return data;
        }

        public async Task<bool> Write(byte[] data)
        {
            if (pipe == null) return false;
            await writing.WaitAsync();
            try
            {
                await pipe.WriteAsync(data, 0, data.Length);
                return true;
            }
            catch (Exception e)
            {
                if (!(e is IOException || e is ObjectDisposedException || e is InvalidOperationException)) throw;
                return false;
            }
            finally { writing.Release(); }
        }

        public void Close() { if (pipe != null) pipe.Dispose(); }
    }

    class Player
    {
        readonly Settings settings;
        readonly IntPtr parent;
        Process process;
        LinePipe ipc;
        bool stopping;
        readonly Queue<DateTime> crashes = new Queue<DateTime>();

        public Action<string> Message;              // 在画面上按了键：fullscreen、escape、chat、click、close
        public Action<int> Started;                 // mpv 的进程号
        public Action<bool> Exited;                 // true = 会自己再开一个
        public Action<double> Shape;                // 影片显示出来的宽高比

        public Player(Settings s, IntPtr video) { settings = s; parent = video; }

        // The per-playback capability in a relay URL must never reach an HTTP proxy.
        internal static void ProtectLoopback(ProcessStartInfo info)
        {
            string old = info.EnvironmentVariables["no_proxy"];
            info.EnvironmentVariables["no_proxy"] = (string.IsNullOrWhiteSpace(old) ? "" : old + ",")
                + "127.0.0.1,localhost,::1";
        }

        public async Task Start()
        {
            string name = "yiqikan-desktop-" + Process.GetCurrentProcess().Id + "-" + Guid.NewGuid().ToString("N").Substring(0, 12);
            string path = "\\\\.\\pipe\\" + name;
            var args = new List<string> {
                "--wid=" + parent.ToInt64(), "--input-ipc-server=" + path,
                "--idle=yes", "--force-window=yes", "--keep-open=yes", "--ontop=no", "--fullscreen=no",
                "--osc=no", "--window-dragging=no", "--save-position-on-quit=no", "--auto-window-resize=no",
                // The desktop bridge validates sidecars before opening them, including reparse points.
                "--sub-auto=no",
                // 解析网站视频时优先清晰度，其次是帧率、码率；保留分离音轨和单文件片源的回退。
                "--ytdl-format=bestvideo*+bestaudio/bestvideo+bestaudio/best",
                "--ytdl-raw-options-append=format-sort=res,fps,br",
                "--script-opts-append=ytdl_hook-all_formats=yes",
                "--script-opts-append=yiqikan-desktop=yes" };
            if (settings.MpvConfig != null) args.Insert(0, "--config-dir=" + settings.MpvConfig);
            string app = Path.GetDirectoryName(settings.BundledMpv);
            bool external = settings.External;
            var exe = settings.Mpv;
            string extractor = null;
            if (external)
            {
                // The host follows its own companion, never a player's pre-existing process.
                exe = Path.Combine(app, "python", "python.exe");
                string script = Path.Combine(settings.MpvConfig, "scripts", "yiqikan", "yiqikan_companion.py");
                args = new List<string> { "-I", "-B", "-u", script, "--ipc", name, "--external", settings.Engine,
                    "--conf", Path.Combine(settings.MpvConfig, "script-opts", "yiqikan.conf"),
                    "--log", Path.Combine(settings.Data, "companion.log") };
            }
            else
            {
                extractor = await Task.Run(() => PlayerChoice.Extractor(settings.BundledMpv, exe));
                if (stopping) return;
                args.Add(extractor == null ? "--ytdl=no" :
                    "--script-opts-append=ytdl_hook-ytdl_path=" + extractor.Replace('\\', '/'));
            }
            var info = new ProcessStartInfo(exe, string.Join(" ", args.ConvertAll<string>(Quote)))
            {
                UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = app, RedirectStandardInput = external
            };
            // The local bridge inherits this decision. Do not expose it to the web UI.
            info.EnvironmentVariables["YQK_DESKTOP_YTDLP"] = external ? "bundled" :
                extractor == null ? "missing" :
                string.Equals(Path.GetDirectoryName(extractor), app, StringComparison.OrdinalIgnoreCase)
                    ? "bundled" : "adjacent";
            if (external) info.EnvironmentVariables["YQK_EXTERNAL_PLAYER"] = settings.Mpv;
            else
            {
                ProtectLoopback(info);
                info.EnvironmentVariables["YQK_DESKTOP_MPV"] = settings.Mpv;
            }
            info.EnvironmentVariables["YQK_RUNTIME_DIR"] = settings.Data;       // 片单和桥的登记放在这里
            Process p = null;
            try { p = process = Process.Start(info); }
            catch (Exception)
            {
                if (!settings.UseBundled()) throw;
            }
            if (p == null) { await Start(); return; }
            Log.Write(settings.Engine + " started, pid " + p.Id);
            var ui = SynchronizationContext.Current;
            p.Exited += delegate { ui.Post(delegate { OnExit(p); }, null); };
            p.EnableRaisingEvents = true;
            if (external)
            {
                if (!stopping && !p.HasExited && Started != null) Started(p.Id);
                return;
            }

            var link = ipc = new LinePipe();
            link.Line = OnLine;
            if (!await link.Connect(path, 15000, delegate { return p.HasExited; }))
            {
                if (!p.HasExited)
                {
                    Log.Write("mpv pipe did not open");
                    if (p == process && !stopping && settings.Mpv != settings.BundledMpv)
                        try { p.Kill(); } catch (InvalidOperationException) { }
                }
                return;
            }
            if (p != process) { link.Close(); return; }
            // The user may close the panel before the IPC pipe exists.
            if (stopping) { await Command("quit"); return; }
            await Command("observe_property", 1, "video-out-params");
            // 用户自己绑定的级别，比脚本里的默认按键优先
            foreach (var b in new[] {
                new[] { "f", "fullscreen" }, new[] { "ESC", "escape" },
                new[] { "p", "pip" }, new[] { "w", "wide" },
                new[] { "ENTER", "chat" }, new[] { "KP_ENTER", "chat" },
                new[] { "CLOSE_WIN", "close" }, new[] { "ALT+F4", "close" } })
                await Command("keybind", b[0], "script-message yqk-desktop " + b[1]);
            // 画面上的鼠标由窗口程序认（见 VideoSurface），万一 mpv 还是收到了，也不让它自己处理
            foreach (string key in new[] { "q", "Q", "Ctrl+c", "Ctrl+w", "POWER", "MBTN_LEFT", "MBTN_LEFT_DBL", "MBTN_RIGHT",
                                           "MBTN_MID", "MBTN_BACK", "MBTN_FORWARD", "WHEEL_UP", "WHEEL_DOWN", "WHEEL_LEFT", "WHEEL_RIGHT" })
                await Command("keybind", key, "ignore");
            if (!stopping && p == process && !p.HasExited && Started != null) Started(p.Id);
        }

        static string Quote(string s) { return s.IndexOf(' ') < 0 ? s : "\"" + s + "\""; }

        public async Task Command(params object[] words)
        {
            if (ipc != null) await ipc.Write(LinePipe.Encode(Json.Obj("command", words)));
        }

        void OnLine(string line)
        {
            var d = Json.Dict(Json.Parse(line));
            if (Json.Str(d, "event") == "property-change" && Json.Str(d, "name") == "video-out-params")
            {
                var shape = Json.Dict(Json.Get(d, "data"));
                double w = Json.Num(shape, "dw", 0), h = Json.Num(shape, "dh", 0);
                if (Json.Num(shape, "rotate", 0) % 180 != 0) { double t = w; w = h; h = t; }
                if (w > 0 && h > 0 && Shape != null) Shape(w / h);
                return;
            }
            if (Json.Str(d, "event") != "client-message") return;
            var args = Json.Get(d, "args") as object[];
            if (args != null && args.Length == 2 && (args[0] as string) == "yqk-desktop" && Message != null)
                Message(args[1] as string);
        }

        async void OnExit(Process p)
        {
            if (stopping || p != process) return;
            Log.Write(settings.Engine + " worker exited by itself, code " + p.ExitCode);
            if (p.ExitCode != 0 && settings.UseBundled()) Log.Write("using bundled mpv after player failure");
            while (crashes.Count > 0 && DateTime.Now - crashes.Peek() > TimeSpan.FromMinutes(2)) crashes.Dequeue();
            crashes.Enqueue(DateTime.Now);
            bool again = crashes.Count <= 3;
            if (Exited != null) Exited(again);
            if (!again) return;
            await Task.Delay(400);
            if (!stopping)
                try { await Start(); }
                catch (Exception e) { Log.Write("player restart: " + e.GetType().Name); }
        }

        public async Task Stop()
        {
            stopping = true;
            var p = process;
            if (p == null || p.HasExited) return;
            if (p.StartInfo.RedirectStandardInput)
            {
                try { p.StandardInput.Close(); } catch (IOException) { }
            }
            else await Command("quit");
            for (int i = 0; i < (p.StartInfo.RedirectStandardInput ? 100 : 40) && !p.HasExited; i++) await Task.Delay(50);
            if (!p.HasExited)
            {
                Log.Write("mpv did not quit, ending it");
                try { p.Kill(); } catch (Exception e) { Log.Write("kill: " + e.Message); }
            }
        }
    }

    /// <summary>连本机桥（BRIDGE_PROTOCOL.md）。令牌只留在这里，不给网页。</summary>
    class Bridge
    {
        const int MaxFrame = 64 * 1024;
        readonly string dataDir;
        LinePipe link;
        string token;
        int seq, run;
        readonly Dictionary<string, TaskCompletionSource<object>> waiting = new Dictionary<string, TaskCompletionSource<object>>();

        public Action<string, object> Event;
        public Action<bool> Changed;
        bool subscribed;
        public bool Ready { get { return link != null && subscribed; } }
        // A reconnect on the same Bridge object starts a new media-entry namespace.
        public object Session { get { return Ready ? link : null; } }

        // Only the authenticated bridge can identify the video behind a native drop.
        Dictionary<string, object> capabilities = Json.Obj();
        public bool Supports(string name) { return Ready && Json.Bool(capabilities, name); }
        public object VideoEntry { get; private set; }

        void Snapshot(Dictionary<string, object> snapshot)
        {
            var player = Json.Dict(Json.Get(snapshot, "player"));
            capabilities = Json.Dict(Json.Get(player, "capabilities"));
            Playback(Json.Dict(Json.Get(snapshot, "playback")));
        }

        void Playback(Dictionary<string, object> state)
        {
            VideoEntry = Json.Bool(state, "ready") && Json.Bool(state, "has_video") && !Json.Bool(state, "loading")
                ? Json.Get(state, "entry") : null;
        }

        public Bridge(string dir) { dataDir = dir; }

        /// <summary>等这个 mpv 的伴随程序登记好，然后连上去。</summary>
        public async Task Connect(int mpvPid)
        {
            int mine = ++run;
            var clock = Stopwatch.StartNew();
            while (mine == run && clock.ElapsedMilliseconds < 30000)
            {
                var found = Find(mpvPid);
                if (found != null)
                {
                    var p = new LinePipe();
                    if (await p.Connect(Json.Str(found, "endpoint"), 450, delegate { return mine != run; }))
                    {
                        if (mine != run) { p.Close(); return; }
                        p.Line = OnLine;
                        var disconnected = new TaskCompletionSource<bool>();
                        p.Closed = delegate {
                            if (link == p) Lost();
                            disconnected.TrySetResult(true);
                        };
                        link = p;
                        token = Json.Str(found, "token");
                        try
                        {
                            var hello = Json.Dict(await Request("hello", Json.Obj()));
                            Snapshot(Json.Dict(Json.Get(hello, "snapshot")));
                            await Request("subscribe", Json.Obj("topics", new[] { "playback", "queue", "plugins", "toast", "history" }));
                        }
                        catch (Exception e)
                        {
                            if (!(e is AppError || e is BridgeFailure)) throw;
                            Log.Write("bridge handshake: " + e.GetType().Name);
                            p.Close();
                            if (link == p) Lost();
                        }
                        if (mine != run) return;
                        if (link != p) { await Task.Delay(250); continue; }
                        subscribed = true;
                        Log.Write("bridge connected");
                        if (Changed != null) Changed(true);
                        // A control channel can disconnect independently of mpv.
                        // Re-read runtime.json for the replacement, never replay requests.
                        await disconnected.Task;
                        if (mine != run) return;
                        clock.Restart();
                        await Task.Delay(300);
                        continue;
                    }
                }
                await Task.Delay(clock.ElapsedMilliseconds < 300 ? 40 : 120);
            }
            if (mine == run) Log.Write("bridge did not come up");
        }

        Dictionary<string, object> Find(int pid)
        {
            try
            {
                string text;
                using (var f = new FileStream(Path.Combine(dataDir, "runtime.json"), FileMode.Open, FileAccess.Read,
                                              FileShare.ReadWrite | FileShare.Delete))
                using (var r = new StreamReader(f, Encoding.UTF8)) text = r.ReadToEnd();
                foreach (object o in (Json.Get(Json.Dict(Json.Parse(text)), "instances") as object[]) ?? new object[0])
                {
                    var d = Json.Dict(o);
                    if ((int)Json.Num(d, "mpv_pid", -1) == pid && Json.Str(d, "endpoint") != null && Json.Str(d, "token") != null) return d;
                }
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
            catch (ArgumentException) { }
            return null;
        }

        void Lost()
        {
            subscribed = false;
            VideoEntry = null;
            link = null;
            foreach (var t in new List<TaskCompletionSource<object>>(waiting.Values))
                t.TrySetException(new AppError("PLAYER_UNAVAILABLE", "播放器断开了"));
            waiting.Clear();
            if (Changed != null) Changed(false);
        }

        public void Drop()
        {
            run++;
            if (link != null) { link.Close(); if (link != null) Lost(); }
        }

        public async Task<object> Request(string type, Dictionary<string, object> payload)
        {
            var p = link;
            if (p == null) throw new AppError("PLAYER_UNAVAILABLE", "播放器还没准备好，请稍等");
            if (type == "hello")
            {
                payload = new Dictionary<string, object>(payload);
                payload["token"] = token;
                payload["queue_view"] = "display";
            }
            string id = "d" + (++seq);
            var msg = Json.Obj("v", 1, "kind", "req", "id", id, "type", type, "origin", "entry:desktop", "payload", payload);
            // The 64 KiB document can expand up to six-fold inside a JSON string.
            bool file = type == "replay.import" || type == "replay.export" || type == "queue.public.import";
            byte[] frame = LinePipe.Encode(msg, file ? 512 * 1024 : MaxFrame);
            var done = waiting[id] = new TaskCompletionSource<object>();
            if (!await p.Write(frame))
            {
                waiting.Remove(id);
                throw new AppError("PLAYER_UNAVAILABLE", "播放器断开了");
            }
            return await done.Task;
        }

        void OnLine(string line)
        {
            var d = Json.Dict(Json.Parse(line));
            string kind = Json.Str(d, "kind");
            if (kind == "evt")
            {
                var type = Json.Str(d, "type");
                var payload = Json.Get(d, "payload");
                if (type == "playback.updated") Playback(Json.Dict(payload));
                if (type == "state.snapshot") Snapshot(Json.Dict(payload));
                if (Event != null) Event(type, payload);
                return;
            }
            string id = Json.Str(d, "id");
            TaskCompletionSource<object> done;
            if (kind != "res" || id == null || !waiting.TryGetValue(id, out done)) return;
            waiting.Remove(id);
            if (Json.Bool(d, "ok")) done.TrySetResult(Json.Get(d, "data"));
            else done.TrySetException(new BridgeFailure(Json.Dict(Json.Get(d, "error"))));
        }
    }

    /// <summary>桥返回的错误，原样交给网页。</summary>
    class BridgeFailure : Exception
    {
        public readonly Dictionary<string, object> Error;
        public BridgeFailure(Dictionary<string, object> e) : base(Json.Str(e, "message") ?? "出错了") { Error = e; }
    }
}
