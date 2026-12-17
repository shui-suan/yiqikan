// 主窗口：底下铺满网页，mpv 的画面盖在网页的 #video-slot 上。
// 网页说画面放哪、多大（window.video），别的请求转给本机桥。
using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace Yiqikan
{
    /// <summary>
    /// mpv 把自己的窗口建在这个控件里。mpv 的窗口被设成不接收鼠标，系统就把画面上的鼠标交给这里：
    /// 单击、双击、长按、滚轮都在这里认出来，再交给网页决定做什么（网页知道锁定、房间这些状态）。
    /// </summary>
    class VideoSurface : Control
    {
        public const int HoldMs = 350;
        /// <summary>kind 是 tap、double、hold_start、hold_end、wheel；wheel 时 step 是 +1 或 -1。</summary>
        public Action<string, Point, int> Gesture;

        readonly Timer tapTimer = new Timer();
        readonly Timer holdTimer = new Timer { Interval = HoldMs };
        readonly Timer idleTimer = new Timer { Interval = 250 };
        bool down, holding, dragged, swallowUp, pendingTap, cursorHidden;
        Point downAt, tapAt, lastMove;
        DateTime lastUp, movedAt = DateTime.UtcNow;
        int wheelRest;

        public VideoSurface()
        {
            SetStyle(ControlStyles.Opaque | ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint, true);
            SetStyle(ControlStyles.Selectable | ControlStyles.StandardDoubleClick, false);
            // 等系统的双击时间才认单击，否则双击全屏前会先暂停一下；太慢的系统设置也不超过 300 毫秒
            tapTimer.Interval = (int)Math.Max(150, Math.Min(300, Native.GetDoubleClickTime()));
            tapTimer.Tick += delegate { tapTimer.Stop(); if (pendingTap) { pendingTap = false; Fire("tap", tapAt, 0); } };
            holdTimer.Tick += delegate
            {
                holdTimer.Stop();
                if (!down || holding || dragged) return;
                holding = true;
                Fire("hold_start", downAt, 0);
            };
            idleTimer.Tick += delegate { HideCursorWhenIdle(); };
            idleTimer.Start();
        }

        void Fire(string kind, Point at, int step) { if (Gesture != null) Gesture(kind, at, step); }

        protected override void OnPaint(PaintEventArgs e) { e.Graphics.Clear(Color.Black); }

        protected override void OnMouseDown(MouseEventArgs e)
        {
            base.OnMouseDown(e);
            ShowCursor();
            if (e.Button != MouseButtons.Left) return;
            var near = SystemInformation.DoubleClickSize;
            if (pendingTap && (DateTime.UtcNow - lastUp).TotalMilliseconds <= tapTimer.Interval + 50 &&
                Math.Abs(e.X - tapAt.X) <= near.Width && Math.Abs(e.Y - tapAt.Y) <= near.Height)
            {
                tapTimer.Stop();
                pendingTap = false;
                swallowUp = true;           // 第二下的抬起不算单击
                Fire("double", e.Location, 0);
                return;
            }
            down = true;
            holding = dragged = false;
            downAt = e.Location;
            holdTimer.Stop();
            holdTimer.Start();
        }

        protected override void OnMouseMove(MouseEventArgs e)
        {
            base.OnMouseMove(e);
            if (e.Location != lastMove) { lastMove = e.Location; ShowCursor(); }
            if (down && !holding && !dragged)
            {
                var drag = SystemInformation.DragSize;
                if (Math.Abs(e.X - downAt.X) > drag.Width * 2 || Math.Abs(e.Y - downAt.Y) > drag.Height * 2)
                {
                    dragged = true;         // 按住拖开了：既不是单击也不是长按
                    holdTimer.Stop();
                }
            }
        }

        protected override void OnMouseUp(MouseEventArgs e)
        {
            base.OnMouseUp(e);
            if (e.Button != MouseButtons.Left) return;
            holdTimer.Stop();
            if (swallowUp) { swallowUp = false; down = false; return; }
            if (!down) return;
            down = false;
            if (holding) { holding = false; Fire("hold_end", e.Location, 0); return; }
            if (dragged) return;
            pendingTap = true;
            tapAt = e.Location;
            lastUp = DateTime.UtcNow;
            tapTimer.Stop();
            tapTimer.Start();
        }

        /// <summary>按住时窗口失去焦点、被别的窗口挡住，也要把长按结束掉，免得一直快进。</summary>
        protected override void OnMouseCaptureChanged(EventArgs e)
        {
            base.OnMouseCaptureChanged(e);
            if (Capture) return;
            swallowUp = false;
            if (!down) return;
            holdTimer.Stop();
            down = false;
            if (holding) { holding = false; Fire("hold_end", downAt, 0); }
        }

        protected override void OnMouseWheel(MouseEventArgs e)
        {
            base.OnMouseWheel(e);
            ShowCursor();
            wheelRest += e.Delta;           // 精细滚轮一次不到 120，攒够一格再算
            while (Math.Abs(wheelRest) >= 120)
            {
                int step = Math.Sign(wheelRest);
                wheelRest -= step * 120;
                // Use the location stamped on the event, even if the cursor
                // has already crossed the midpoint by the time it is handled.
                Fire("wheel", e.Location, step);
            }
        }

        // ------------------------------------------------------------ 光标
        void ShowCursor()
        {
            movedAt = DateTime.UtcNow;
            if (!cursorHidden) return;
            cursorHidden = false;
            if (Under()) Cursor.Current = Cursors.Default;
        }

        void HideCursorWhenIdle()
        {
            if (cursorHidden || down || !Visible || (DateTime.UtcNow - movedAt).TotalSeconds < 2.5 || !Under()) return;
            cursorHidden = true;
            Native.SetCursor(IntPtr.Zero);
        }

        bool Under()
        {
            Native.POINT p;
            return IsHandleCreated && Native.GetCursorPos(out p) && Native.WindowFromPoint(p) == Handle;
        }

        protected override void WndProc(ref Message m)
        {
            if (m.Msg == Native.WM_SETCURSOR && cursorHidden)
            {
                Native.SetCursor(IntPtr.Zero);
                m.Result = (IntPtr)1;
                return;
            }
            base.WndProc(ref m);
        }

        /// <summary>mpv 重开时会新建窗口，所以隔一会儿就看一眼。</summary>
        public void KeepPlayerOutOfInput()
        {
            if (!IsHandleCreated) return;
            Native.EnumChildWindows(Handle, delegate(IntPtr h, IntPtr l)
            {
                if (Native.IsWindowEnabled(h)) Native.EnableWindow(h, false);
                return true;
            }, IntPtr.Zero);
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing) { tapTimer.Dispose(); holdTimer.Dispose(); idleTimer.Dispose(); }
            base.Dispose(disposing);
        }
    }

    class MainWindow : Form
    {
        const string Origin = "https://ui.yiqikan.example/";       // 只在本机有效的地址，对应 ui 文件夹
        static readonly Color Dark = Color.FromArgb(18, 19, 23);

        readonly Settings settings;
        readonly WebView2 web = new WebView2();
        readonly VideoSurface video = new VideoSurface();
        readonly Timer pointer = new Timer { Interval = 100 };
        readonly Timer guard = new Timer { Interval = 1000 };
        Player player;
        Bridge bridge;
        bool playerRunning, closing, closed;

        bool fullscreen, pip, wide, normalWide;
        Rectangle pipBefore;
        FormWindowState pipBeforeState;
        bool returnToFullscreen;
        Rectangle before;
        FormWindowState beforeState;
        Native.POINT lastPointer;
        DateTime lastMove;
        bool pointerActive;

        public MainWindow(Settings s)
        {
            settings = s;
            Text = s.Title;
            BackColor = Dark;
            AutoScaleMode = AutoScaleMode.None;
            StartPosition = FormStartPosition.Manual;
            string icon = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "app.ico");
            if (File.Exists(icon)) Icon = new Icon(icon);

            web.Dock = DockStyle.Fill;
            web.DefaultBackgroundColor = Dark;
            video.Anchor = AnchorStyles.Left | AnchorStyles.Top | AnchorStyles.Right | AnchorStyles.Bottom;
            video.Visible = false;
            Controls.Add(video);
            Controls.Add(web);
            video.BringToFront();
            pointer.Tick += delegate { WatchPointer(); };
            guard.Tick += delegate { video.KeepPlayerOutOfInput(); };
            guard.Start();
            video.Gesture = OnGesture;
        }

        double Scale96 { get { return Native.GetDpiForWindow(Handle) / 96.0; } }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            int on = 1;
            Native.DwmSetWindowAttribute(Handle, 20, ref on, sizeof(int));     // 深色标题栏；旧系统不认识，忽略
        }

        protected override async void OnLoad(EventArgs e)
        {
            base.OnLoad(e);
            var area = Screen.FromPoint(Cursor.Position).WorkingArea;
            Location = area.Location;                                          // 先到那块屏幕上，缩放比例才对
            int w = Math.Min((int)(1280 * Scale96), area.Width), h = Math.Min((int)(800 * Scale96), area.Height);
            Bounds = new Rectangle(area.X + (area.Width - w) / 2, area.Y + (area.Height - h) / 2, w, h);
            try { await StartWeb(); }
            catch (Exception x)
            {
                Log.Write("webview: " + x);
                MessageBox.Show(this, x is WebView2RuntimeNotFoundException
                    ? "这台电脑缺少 Microsoft Edge WebView2 运行时，请到微软官网安装后再打开。"
                    : "界面打不开：" + x.Message, "一起看", MessageBoxButtons.OK, MessageBoxIcon.Error);
                Close();
                return;
            }
            bridge = new Bridge(settings.Data);
            bridge.Event = delegate(string type, object payload) { Send(type, payload); };
            bridge.Changed = delegate(bool up) { SendState(); if (up) OpenArguments(); };
            player = new Player(settings, video.Handle);
            player.Message = OnPlayerKey;
            player.Started = async delegate(int pid)
            {
                playerRunning = true;
                video.KeepPlayerOutOfInput();
                SendState();
                await bridge.Connect(pid);
            };
            player.Exited = delegate { playerRunning = false; bridge.Drop(); SendState(); };
            try { await player.Start(); }
            catch (Exception x) { Log.Write("mpv: " + x); }
            SendState();
        }

        async void OpenArguments()
        {
            if (settings.Open.Count == 0) return;
            var files = settings.Open.ToArray();
            settings.Open.Clear();
            try { await Open(files, true); }
            catch (Exception x) { Log.Write("open: " + x.Message); Send("ui.toast", Json.Obj("level", "error", "text", x.Message)); }
        }

        // ============================================================== 网页
        async Task StartWeb()
        {
            var options = new CoreWebView2EnvironmentOptions(settings.BrowserArguments);
            var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(settings.Data, "webview"), options);
            await web.EnsureCoreWebView2Async(env);
            var core = web.CoreWebView2;
            var s = core.Settings;
            s.AreDevToolsEnabled = settings.Debug;
            s.AreDefaultContextMenusEnabled = settings.Debug;
            s.AreBrowserAcceleratorKeysEnabled = settings.Debug;
            s.AreHostObjectsAllowed = false;
            s.IsStatusBarEnabled = false;
            s.IsZoomControlEnabled = false;
            s.IsPinchZoomEnabled = false;
            s.IsSwipeNavigationEnabled = false;
            s.IsGeneralAutofillEnabled = false;
            s.IsPasswordAutosaveEnabled = false;
            s.IsReputationCheckingRequired = false;
            core.SetVirtualHostNameToFolderMapping(new Uri(Origin).Host, settings.Ui, CoreWebView2HostResourceAccessKind.DenyCors);
            // 这个窗口只显示自己的界面，不当浏览器用
            core.NavigationStarting += delegate(object o, CoreWebView2NavigationStartingEventArgs a) { if (!a.Uri.StartsWith(Origin)) a.Cancel = true; };
            core.FrameNavigationStarting += delegate(object o, CoreWebView2NavigationStartingEventArgs a) { if (!a.Uri.StartsWith(Origin)) a.Cancel = true; };
            core.NewWindowRequested += delegate(object o, CoreWebView2NewWindowRequestedEventArgs a) { a.Handled = true; };
            core.DownloadStarting += delegate(object o, CoreWebView2DownloadStartingEventArgs a) { a.Cancel = true; };
            core.PermissionRequested += delegate(object o, CoreWebView2PermissionRequestedEventArgs a) { a.State = CoreWebView2PermissionState.Deny; };
            core.ProcessFailed += delegate(object o, CoreWebView2ProcessFailedEventArgs a)
            {
                Log.Write("webview process: " + a.ProcessFailedKind);
                if (a.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessExited) core.Reload();
            };
            core.WebMessageReceived += OnWebMessage;
            core.Navigate(Origin + settings.Page);
        }

        void Send(string type, object payload) { Post(Json.Obj("event", true, "type", type, "payload", payload)); }

        void Post(object msg)
        {
            if (!closing && web.CoreWebView2 != null) web.CoreWebView2.PostWebMessageAsJson(Json.Text(msg));
        }

        Dictionary<string, object> State()
        {
            return Json.Obj("fullscreen", fullscreen, "pip", pip, "wide", wide, "maximized", WindowState == FormWindowState.Maximized,
                            "minimized", WindowState == FormWindowState.Minimized,
                            "player", playerRunning, "bridge", bridge != null && bridge.Ready);
        }

        void SendState() { Send("window.state", State()); }

        async void OnWebMessage(object sender, CoreWebView2WebMessageReceivedEventArgs e)
        {
            if (!e.Source.StartsWith(Origin)) return;
            var msg = Json.Dict(Json.Parse(e.WebMessageAsJson));
            object id = Json.Get(msg, "id");
            string type = Json.Str(msg, "type") ?? "";
            var payload = Json.Dict(Json.Get(msg, "payload"));
            var dropped = new List<string>();
            if (type == "window.drop" && e.AdditionalObjects != null)
                foreach (object o in e.AdditionalObjects)
                    if (o is CoreWebView2File) dropped.Add(((CoreWebView2File)o).Path);
            object data = null, error = null;
            try
            {
                if (type == "window.drop") data = await Open(dropped, Json.Str(payload, "mode") != "queue");
                else if (type.StartsWith("window.")) data = await OnWindowRequest(type, payload);
                else if (bridge == null) throw new AppError("PLAYER_UNAVAILABLE", "播放器还没准备好，请稍等");
                else data = await bridge.Request(type, payload);
            }
            catch (AppError x) { error = x.ToDict(); }
            catch (BridgeFailure x) { error = x.Error; }
            catch (Exception x)
            {
                Log.Write("request " + type + ": " + x);
                error = Json.Obj("code", "INTERNAL_ERROR", "message", "出错了（详情见 desktop.log）");
            }
            if (id != null) Post(Json.Obj("id", id, "ok", error == null, "data", data, "error", error));
        }

        // Only the local desktop UI receives interface names. The backend validates
        // the selected address again and binds to one address, never to all of them.
        static object NetworkChoices()
        {
            var entries = new List<object>();
            var seen = new HashSet<string>();
            foreach (var nic in NetworkInterface.GetAllNetworkInterfaces())
            {
                if (nic.OperationalStatus != OperationalStatus.Up ||
                    nic.NetworkInterfaceType == NetworkInterfaceType.Loopback) continue;
                var name = nic.Name;
                var desc = (name + " " + nic.Description).ToLowerInvariant();
                bool vpn = nic.NetworkInterfaceType == NetworkInterfaceType.Tunnel;
                foreach (var word in new[] { "easytier", "tailscale", "zerotier", "wireguard", "hamachi",
                                               "radmin", "wintun", "tap-windows", "netbird" })
                    if (desc.Contains(word)) vpn = true;
                foreach (var unicast in nic.GetIPProperties().UnicastAddresses)
                {
                    var ip = unicast.Address;
                    if (ip.AddressFamily != AddressFamily.InterNetwork) continue;
                    var a = ip.GetAddressBytes();
                    bool overlay = (a[0] == 100 && a[1] >= 64 && a[1] <= 127) || a[0] == 25 || a[0] == 26;
                    bool local = a[0] == 10 || (a[0] == 172 && a[1] >= 16 && a[1] <= 31)
                                 || (a[0] == 192 && a[1] == 168);
                    if (!(overlay || local) || !seen.Add(ip.ToString())) continue;
                    entries.Add(Json.Obj("name", name, "address", ip.ToString(),
                                         "kind", vpn || overlay ? "vpn" : "lan"));
                }
            }
            return Json.Obj("networks", entries);
        }

        async Task<object> OnWindowRequest(string type, Dictionary<string, object> p)
        {
            switch (type)
            {
                case "window.state": return State();
                case "window.networks": return NetworkChoices();
                case "window.video": PlaceVideo(p); return null;
                case "window.pip":
                    SetPip(Json.Bool(p, "on"));
                    return State();
                case "window.wide":
                    if (fullscreen) SetFullscreen(false);
                    wide = Json.Bool(p, "on");
                    TrackPointer();
                    SendState();
                    return State();
                case "window.fullscreen":
                    if (pip) SetPip(false);
                    object on = Json.Get(p, "on");
                    SetFullscreen(on is bool ? (bool)on : !fullscreen);
                    return State();
                case "window.open_files":
                    using (var d = new OpenFileDialog())
                    {
                        d.Multiselect = true;
                        d.Title = "选择视频";
                        d.Filter = "视频和音频|*.mkv;*.mp4;*.webm;*.avi;*.mov;*.flv;*.ts;*.m2ts;*.wmv;*.m4v;*.mpg;*.mpeg;*.rmvb;*.ogv;*.mp3;*.flac;*.m4a;*.wav;*.ogg;*.opus|所有文件|*.*";
                        if (d.ShowDialog(this) != DialogResult.OK) return Json.Obj("cancelled", true);
                        return await Open(d.FileNames, Json.Str(p, "mode") != "queue");
                    }
                default: throw new AppError("BAD_REQUEST", "不认识的请求：" + type);
            }
        }

        /// <summary>路径只在这里用，网页看不到。play：第一个马上放，其余进待播列表。</summary>
        async Task<object> Open(IList<string> files, bool play)
        {
            if (files.Count == 0) throw new AppError("INVALID_MEDIA", "没有收到文件");
            if (bridge == null) throw new AppError("PLAYER_UNAVAILABLE", "播放器还没准备好，请稍等");
            for (int start = play ? 1 : 0; start < files.Count; start += 20)
            {
                var items = new List<object>();
                for (int i = start; i < Math.Min(files.Count, start + 20); i++) items.Add(Json.Obj("input", files[i]));
                await bridge.Request("queue.add", Json.Obj("items", items));
            }
            object opened = play ? await bridge.Request("open", Json.Obj("input", files[0])) : null;
            return Json.Obj("opened", opened, "added", files.Count);
        }

        // ============================================================== 画面
        void PlaceVideo(Dictionary<string, object> p)
        {
            double k = Json.Num(p, "dpr", Scale96);
            if (k < 0.5 || k > 8) k = Scale96;
            Rectangle r = ToPixels(p, k);
            bool show = Json.Bool(p, "visible") && r.Width > 1 && r.Height > 1;
            if (show)
            {
                r.Intersect(new Rectangle(Point.Empty, ClientSize));
                if (video.Bounds != r) video.Bounds = r;
                CutHoles(Json.Get(p, "holes") as object[], r, k);
            }
            if (video.Visible != show) video.Visible = show;
            video.KeepPlayerOutOfInput();
        }

        static Rectangle ToPixels(Dictionary<string, object> p, double k)
        {
            double x = Json.Num(p, "x", 0), y = Json.Num(p, "y", 0);
            int l = Limit(x * k), t = Limit(y * k);
            return Rectangle.FromLTRB(l, t, Limit((x + Json.Num(p, "width", 0)) * k), Limit((y + Json.Num(p, "height", 0)) * k));
        }

        static int Limit(double v) { return (int)Math.Round(Math.Max(-32000, Math.Min(32000, v))); }

        /// <summary>网页要盖在画面上的东西（全屏时的控制条、角标）：把画面窗口挖掉一块，露出底下的网页。</summary>
        void CutHoles(object[] holes, Rectangle r, double k)
        {
            if (holes == null || holes.Length == 0)
            {
                if (cut) { Native.SetWindowRgn(video.Handle, IntPtr.Zero, true); cut = false; }
                return;
            }
            IntPtr all = Native.CreateRectRgn(0, 0, r.Width, r.Height);
            for (int i = 0; i < Math.Min(holes.Length, 16); i++)
            {
                var d = Json.Dict(holes[i]);
                Rectangle h = ToPixels(d, k);
                h.Offset(-r.X, -r.Y);
                int round = 2 * Limit(Json.Num(d, "radius", 0) * k);
                IntPtr one = round > 0 ? Native.CreateRoundRectRgn(h.Left, h.Top, h.Right + 1, h.Bottom + 1, round, round)
                                       : Native.CreateRectRgn(h.Left, h.Top, h.Right, h.Bottom);
                Native.CombineRgn(all, all, one, Native.RGN_DIFF);
                Native.DeleteObject(one);
            }
            Native.SetWindowRgn(video.Handle, all, true);       // 之后归系统管，不用删
            cut = true;
        }
        bool cut;

        // ============================================================== 按键和全屏
        void OnPlayerKey(string what)
        {
            if (what == "fullscreen")
            {
                if (pip) SetPip(false);
                else SetFullscreen(!fullscreen);
            }
            else if (what == "escape")
            {
                if (pip) SetPip(false);
                else if (fullscreen) SetFullscreen(false);
                else if (wide) { wide = false; TrackPointer(); SendState(); }
            }
            else if (what == "pip") SetPip(!pip);
            else if (what == "wide" && !pip) {
                if (fullscreen) SetFullscreen(false);
                wide = !wide;
                TrackPointer();
                SendState();
            }
            else if (what == "close") Close();
            else
            {
                web.Focus();                    // 键盘一直归网页管，快捷键只有一处处理
                Send("window.key", Json.Obj("key", what));
            }
        }

        /// <summary>画面上的鼠标动作。位置按画面宽高折成 0~1，网页按左右半边决定调亮度还是音量。</summary>
        void OnGesture(string kind, Point at, int step)
        {
            if (kind != "wheel") web.Focus();       // 键盘一直归网页管
            double w = Math.Max(1, video.Width), h = Math.Max(1, video.Height);
            var p = Json.Obj("kind", kind, "x", Math.Round(Math.Max(0, Math.Min(1, at.X / w)), 3),
                             "y", Math.Round(Math.Max(0, Math.Min(1, at.Y / h)), 3),
                             "shift", (ModifierKeys & Keys.Shift) != 0, "ctrl", (ModifierKeys & Keys.Control) != 0);
            if (kind == "wheel") p["step"] = step;
            Send("window.gesture", p);
        }

        // Keep the existing mpv surface, room and playback state in a resizable tool window.
        void SetPip(bool on)
        {
            if (pip == on) return;
            if (on)
            {
                returnToFullscreen = fullscreen;
                if (fullscreen) SetFullscreen(false);
                pipBeforeState = WindowState;
                pipBefore = WindowState == FormWindowState.Normal ? Bounds : RestoreBounds;
                var area = Screen.FromHandle(Handle).WorkingArea;
                pip = true;
                WindowState = FormWindowState.Normal;
                FormBorderStyle = FormBorderStyle.SizableToolWindow;
                MaximizeBox = false;
                var width = Math.Min((int)(420 * Scale96), area.Width - 32);
                ClientSize = new Size(width, width * 9 / 16);
                Location = new Point(area.Right - Width - 16, area.Bottom - Height - 16);
                TopMost = true;
            }
            else
            {
                TopMost = false;
                changingMode = true;
                pip = false;
                FormBorderStyle = FormBorderStyle.Sizable;
                MaximizeBox = true;
                Bounds = pipBefore;
                if (pipBeforeState == FormWindowState.Maximized) WindowState = FormWindowState.Maximized;
                changingMode = false;
                if (returnToFullscreen) SetFullscreen(true);
            }
            TrackPointer();
            SendState();
        }

        void SetFullscreen(bool on)
        {
            if (on == fullscreen) return;
            fullscreen = on;
            if (on)
            {
                beforeState = WindowState == FormWindowState.Minimized ? FormWindowState.Normal : WindowState;
                before = WindowState == FormWindowState.Normal ? Bounds : RestoreBounds;
                var screen = Screen.FromHandle(Handle).Bounds;
                if (WindowState != FormWindowState.Normal) WindowState = FormWindowState.Normal;
                FormBorderStyle = FormBorderStyle.None;
                Bounds = screen;
            }
            else
            {
                FormBorderStyle = FormBorderStyle.Sizable;
                changingMode = true;
                Bounds = before;
                if (beforeState == FormWindowState.Maximized) WindowState = FormWindowState.Maximized;
                changingMode = false;
            }
            TrackPointer();
            SendState();
        }

        void TrackPointer()
        {
            pointer.Enabled = fullscreen || pip || wide || WindowState == FormWindowState.Maximized;
            Native.GetCursorPos(out lastPointer);
            lastMove = DateTime.UtcNow;
            pointerActive = true;
        }

        /// <summary>全屏时鼠标在 mpv 画面上动，网页收不到，由窗口告诉它该不该显示控制条。</summary>
        void WatchPointer()
        {
            Native.POINT p;
            if (!Native.GetCursorPos(out p)) return;
            bool moved = (p.X != lastPointer.X || p.Y != lastPointer.Y) && Bounds.Contains(p.X, p.Y)
                         && Native.GetAncestor(Native.WindowFromPoint(p), 2 /* GA_ROOT */) == Handle;
            if (moved) lastMove = DateTime.UtcNow;
            lastPointer = p;
            bool active = DateTime.UtcNow - lastMove < TimeSpan.FromSeconds(2.5);
            if (!moved && active == pointerActive) return;
            pointerActive = active;
            Send("window.pointer", Json.Obj("active", active));
        }

        bool changingMode;
        FormWindowState shown;
        protected override void OnSizeChanged(EventArgs e)
        {
            base.OnSizeChanged(e);
            if (WindowState == shown) return;
            if (!pip && !fullscreen && !changingMode)
            {
                if (WindowState == FormWindowState.Maximized && shown == FormWindowState.Normal)
                {
                    normalWide = wide;
                    wide = true;
                }
                if (WindowState == FormWindowState.Normal && shown == FormWindowState.Maximized)
                    wide = normalWide;
            }
            shown = WindowState;
            if (!closing && IsHandleCreated && pointer != null) { TrackPointer(); SendState(); }
        }

        protected override void WndProc(ref Message m)
        {
            if (m.Msg == Native.WM_DPICHANGED && !fullscreen)
            {
                var r = (Native.RECT)Marshal.PtrToStructure(m.LParam, typeof(Native.RECT));
                Bounds = Rectangle.FromLTRB(r.Left, r.Top, r.Right, r.Bottom);
                return;
            }
            if (m.Msg == Native.WM_GETMINMAXINFO && IsHandleCreated)
            {
                base.WndProc(ref m);
                var i = (Native.MINMAXINFO)Marshal.PtrToStructure(m.LParam, typeof(Native.MINMAXINFO));
                i.MinTrack.X = (int)((pip ? 300 : 720) * Scale96);
                i.MinTrack.Y = (int)((pip ? 192 : 480) * Scale96);
                Marshal.StructureToPtr(i, m.LParam, false);
                return;
            }
            base.WndProc(ref m);
        }

        // ============================================================== 退出
        protected override async void OnFormClosing(FormClosingEventArgs e)
        {
            base.OnFormClosing(e);
            if (closed) return;
            e.Cancel = true;                    // 先让 mpv 自己退干净，再真的关
            if (closing) return;
            closing = true;
            Hide();
            pointer.Dispose();
            guard.Dispose();
            if (bridge != null) bridge.Drop();
            if (player != null)
                try { await player.Stop(); }
                catch (Exception x) { Log.Write("stop: " + x); }
            closed = true;
            web.Dispose();
            Close();
        }
    }
}
