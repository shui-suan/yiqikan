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
    /// <summary>画面和浮动按钮都把滚动时的修饰键与坐标一起转发。处理消息时按键可能已经变了。</summary>
    abstract class GestureSurface : Control
    {
        const int WM_MOUSEWHEEL = 0x020A, MK_SHIFT = 4, MK_CONTROL = 8;
        Keys wheelKeys;
        public Action<string, Point, int, Keys> Gesture;

        protected override void WndProc(ref Message m)
        {
            if (m.Msg != WM_MOUSEWHEEL) { base.WndProc(ref m); return; }
            // WinForms 的 MouseEventArgs 不包含 wParam 低位。只在本次分发期间保留，兼容嵌套消息。
            Keys previous = wheelKeys;
            long flags = m.WParam.ToInt64();
            wheelKeys = ((flags & MK_SHIFT) != 0 ? Keys.Shift : Keys.None)
                      | ((flags & MK_CONTROL) != 0 ? Keys.Control : Keys.None);
            try { base.WndProc(ref m); }
            finally { wheelKeys = previous; }
        }

        protected void Fire(string kind, Point at, int step)
        {
            if (Gesture != null) Gesture(kind, at, step, kind == "wheel" ? wheelKeys : ModifierKeys);
        }
    }

    /// <summary>
    /// mpv 把自己的窗口建在这个控件里。mpv 的窗口被设成不接收鼠标，系统就把画面上的鼠标交给这里：
    /// 单击、双击、长按、滚轮都在这里认出来，再交给网页决定做什么（网页知道锁定、房间这些状态）。
    /// </summary>
    class VideoSurface : GestureSurface
    {
        public const int HoldMs = 350;
        // down 一按下就报，up 一松手就报（拖开了也报），中间照样认单击、双击和长按。
        /// <summary>Tracking 期间或按着右键时，鼠标动到哪里。</summary>
        public Action<Point> Moved;
        public bool Tracking;
        /// <summary>有东西拖到画面上了。窗口会把画面挖空，之后的拖放交给底下的网页。</summary>
        public Action DragIn;
        /// <summary>挖空前就松手了（很少见），文件直接交给窗口。</summary>
        public Action<string[], bool> Dropped;
        public bool DropBlocked;

        readonly Timer tapTimer = new Timer();
        readonly Timer holdTimer = new Timer { Interval = HoldMs };
        const int CursorIdleMs = 2500;
        readonly Timer idleTimer = new Timer { Interval = CursorIdleMs };
        bool down, pressed, holding, dragged, swallowUp, pendingTap, cursorHidden, rightDown, noArrow;
        Point downAt, tapAt, lastMove;
        DateTime lastUp;
        int movedAt;
        long tracedAt;
        int wheelRest;

        public VideoSurface()
        {
            SetStyle(ControlStyles.Opaque | ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint, true);
            SetStyle(ControlStyles.Selectable | ControlStyles.StandardDoubleClick, false);
            AllowDrop = true;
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
        }

        protected override void OnPaint(PaintEventArgs e) { e.Graphics.Clear(Color.Black); }

        protected override void OnMouseDown(MouseEventArgs e)
        {
            base.OnMouseDown(e);
            ShowCursor();
            if (e.Button == MouseButtons.Right) { rightDown = true; Fire("right_down", e.Location, 0); return; }
            if (e.Button != MouseButtons.Left) return;
            pressed = true;
            Fire("down", e.Location, 0);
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
            if (e.Location != lastMove)
            {
                lastMove = e.Location;
                ShowCursor();
                long now = System.Diagnostics.Stopwatch.GetTimestamp();         // 高回报率的鼠标一秒能报上千次，用不着
                if ((Tracking || rightDown) && Moved != null && now - tracedAt >= System.Diagnostics.Stopwatch.Frequency / 160) { tracedAt = now; Moved(e.Location); }
            }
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
            if (e.Button == MouseButtons.Middle && ClientRectangle.Contains(e.Location)) { ShowCursor(); Fire("middle", e.Location, 0); return; }
            if (e.Button == MouseButtons.Right && rightDown) { rightDown = false; Fire("right_up", e.Location, 0); return; }
            if (e.Button != MouseButtons.Left) return;
            Release(e.Location);
            holdTimer.Stop();
            if (swallowUp) { swallowUp = false; down = false; return; }
            if (!down) return;
            down = false;
            ShowCursor();
            if (holding) { holding = false; Fire("hold_end", e.Location, 0); return; }
            if (dragged) return;
            pendingTap = true;
            tapAt = e.Location;
            lastUp = DateTime.UtcNow;
            tapTimer.Stop();
            tapTimer.Start();
        }

        void Release(Point at)
        {
            if (!pressed) return;
            pressed = false;
            Fire("up", at, 0);
        }

        /// <summary>按住时窗口失去焦点、被别的窗口挡住，也要把长按结束掉，免得一直快进。</summary>
        protected override void OnMouseCaptureChanged(EventArgs e)
        {
            base.OnMouseCaptureChanged(e);
            if (Capture) return;
            if (rightDown) { rightDown = false; Fire("right_up", lastMove, 0); }
            Release(lastMove);
            swallowUp = false;
            if (!down) return;
            holdTimer.Stop();
            down = false;
            ShowCursor();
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

        // ------------------------------------------------------------ 拖放
        protected override void OnDragEnter(DragEventArgs e)
        {
            base.OnDragEnter(e);
            if (DropBlocked) { e.Effect = DragDropEffects.None; return; }
            // 文件和网页链接（比如从 B 站拖封面）都交给网页处理；这里只决定挖空前那一下的光标样子
            // 部分浏览器只允许 Link，移动源文件不在播放器支持的操作之内。
            var allowed = e.AllowedEffect & (DragDropEffects.Copy | DragDropEffects.Link);
            e.Effect = !Carries(e.Data) ? DragDropEffects.None :
                       (allowed & DragDropEffects.Copy) != 0 ? DragDropEffects.Copy : allowed;
            if (DragIn != null) DragIn();
        }

        static bool Carries(IDataObject d)
        {
            foreach (string f in new[] { DataFormats.FileDrop, "UniformResourceLocatorW", "UniformResourceLocator",
                                         DataFormats.UnicodeText, DataFormats.Text, DataFormats.Html })
                if (d.GetDataPresent(f)) return true;
            // 网页里拖的片单条目（application/x-yiqikan-item）：Chromium 把自定义类型放在这个格式里
            return d.GetDataPresent("Chromium Web Custom MIME Data Format");
        }

        protected override void OnDragDrop(DragEventArgs e)
        {
            base.OnDragDrop(e);
            var files = e.Data.GetData(DataFormats.FileDrop) as string[];
            if (!DropBlocked && files != null && files.Length > 0 && Dropped != null)
            {
                // 极快松手时 WebView 还没接管拖放，仍按画面左右分区处理。
                Point at = PointToClient(new Point(e.X, e.Y));
                if (ClientRectangle.Contains(at)) Dropped(files, at.X * 2 < ClientSize.Width);
            }
        }

        // ------------------------------------------------------------ 光标
        /// <summary>画面上不显示箭头。鼠标动也不出来，直到改回去。</summary>
        public bool NoArrow
        {
            set
            {
                if (noArrow == value) return;
                noArrow = value;
                if (Under()) Native.SetCursor(value || cursorHidden ? IntPtr.Zero : Cursors.Default.Handle);
            }
        }

        void ShowCursor()
        {
            movedAt = Environment.TickCount;
            if (!idleTimer.Enabled && Visible && !IsDisposed)
            {
                idleTimer.Interval = CursorIdleMs;
                idleTimer.Start();
            }
            if (!cursorHidden) return;
            cursorHidden = false;
            if (!noArrow && Under()) Cursor.Current = Cursors.Default;
        }

        void HideCursorWhenIdle()
        {
            idleTimer.Stop();
            if (cursorHidden || down || !Visible || !Under()) return;
            int left = CursorIdleMs - unchecked(Environment.TickCount - movedAt);
            if (left > 0)
            {
                idleTimer.Interval = Math.Max(15, left);
                idleTimer.Start();
                return;
            }
            cursorHidden = true;
            Native.SetCursor(IntPtr.Zero);
        }

        protected override void OnMouseEnter(EventArgs e)
        {
            base.OnMouseEnter(e);
            ShowCursor();
        }

        protected override void OnMouseLeave(EventArgs e)
        {
            base.OnMouseLeave(e);
            idleTimer.Stop();
            cursorHidden = false;
        }

        protected override void OnVisibleChanged(EventArgs e)
        {
            base.OnVisibleChanged(e);
            if (idleTimer == null || Disposing || IsDisposed) return;
            if (Visible && Under()) ShowCursor();
            else { idleTimer.Stop(); cursorHidden = false; }
        }

        bool Under()
        {
            Native.POINT p;
            return IsHandleCreated && Native.GetCursorPos(out p) && Native.WindowFromPoint(p) == Handle;
        }

        protected override void WndProc(ref Message m)
        {
            if (m.Msg == Native.WM_SETCURSOR && (cursorHidden || noArrow))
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

    partial class MainWindow : Form
    {
        internal const string Origin = "https://ui.yiqikan.example/";       // 只在本机有效的地址，对应 ui 文件夹
        internal static readonly Color Dark = Color.FromArgb(18, 19, 23);

        readonly Settings settings;
        readonly LibrarySites librarySites;
        readonly UpdateNotice updates;
        readonly Components components;
        readonly WebView2 web = new WebView2();
        readonly VideoSurface video = new VideoSurface();
        readonly Timer pointer = new Timer { Interval = 100 };
        readonly Timer guard = new Timer { Interval = 1000 };
        readonly Timer dragWatch = new Timer { Interval = 50 };
        Player player;
        Bridge bridge;
        bool playerRunning, closing, closed, controlPageReady;
        internal string StartupError { get; private set; }

        bool fullscreen, pip, wide, normalWide;
        bool compact, panelPinned;
        int panelHeight = 416;
        int DefaultPanelHeight { get { return settings.Dual ? 680 : 416; } }
        bool? pendingCompact;
        // 播放器和面板的大小只在用户自己拖边框时记下来（存进 window.json），收放、贴边、换屏都不改它。
        SizeF playerSize96 = new SizeF(1280, 800);
        bool panelHeightByUser;
        string why;             // 下一次窗口尺寸变化的原因，写进 desktop.log
        Size loggedSize;
        bool sizing;
        Size sizeAtEnter;
        bool playerMaximized, playerWide;
        Rectangle panelBefore, playerAfter;
        Rectangle pipBefore;
        FormWindowState pipBeforeState;
        bool returnToFullscreen;
        Rectangle before;
        FormWindowState beforeState;
        Native.POINT lastPointer;
        Rectangle pointerFrame;
        int pointerMovedAt;
        bool pointerActive, pointerInside;

        public MainWindow(Settings s)
        {
            settings = s;
            librarySites = new LibrarySites(s.Data);
            updates = new UpdateNotice(s.AppVersion, SendState,
                () => BeginInvoke(new Action(QuitApplication)), state => Send("window.update_progress", state));
            components = new Components(s, ReloadComponent, state => Send("window.component_progress", state));
            wide = s.Dual;
            Text = s.Title;
            if (s.Dual) ShowInTaskbar = false;      // 双窗口时任务栏按钮归面板窗，放映窗挂在它名下
            BackColor = Dark;
            AutoScaleMode = AutoScaleMode.None;
            StartPosition = FormStartPosition.Manual;
            string icon = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "app.ico");
            if (File.Exists(icon)) Icon = new Icon(icon);

            web.Dock = DockStyle.Fill;
            web.DefaultBackgroundColor = Dark;
            // 画面的位置和大小只由 window.video 决定。面板右上角的小画面不会随窗体高度拉伸。
            video.Anchor = AnchorStyles.Left | AnchorStyles.Top;
            video.Visible = false;
            Controls.Add(video);
            Controls.Add(web);
            video.BringToFront();
            pointer.Tick += delegate { WatchPointer(); };
            guard.Tick += delegate { video.KeepPlayerOutOfInput(); WatchHall(); };
            video.VisibleChanged += delegate
            {
                if (closing) return;
                guard.Enabled = video.Visible && WindowState != FormWindowState.Minimized;
                if (guard.Enabled) video.KeepPlayerOutOfInput();
            };
            VisibleChanged += delegate { if (!closing) TrackPointer(); };
            video.Gesture = OnGesture;
            video.Moved = OnSurfaceMove;
            video.MouseMove += OverVideo;
            video.DragIn = StartDrag;
            video.Dropped = OnSurfaceDrop;
            dragWatch.Tick += delegate { WatchDrag(); };
        }

        double Scale96 { get { return Native.GetDpiForWindow(Handle) / 96.0; } }

        // 固定上下栏时默认不轮询。画面或浮动按钮接到移动后，沿用同一只定时器，
        // 直到鼠标离开；不要用子控件自己的坐标判断窗口边缘。
        void OverVideo(object sender, MouseEventArgs e)
        {
            if (closing || !Visible || WindowState == FormWindowState.Minimized) return;
            // 首次进入立即通知。连续移动的最后一点交给定时器，避免停在边缘却丢掉最后一次移动。
            if (pointerActive && unchecked((uint)(Environment.TickCount - pointerMovedAt)) < 100) return;
            Point screen = ((Control)sender).PointToScreen(e.Location);
            SamplePointer(new Native.POINT { X = screen.X, Y = screen.Y });
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            int on = 1;
            Native.DwmSetWindowAttribute(Handle, 20, ref on, sizeof(int));     // 深色标题栏；旧系统不认识，忽略
        }

        protected override async void OnLoad(EventArgs e)
        {
            base.OnLoad(e);
            panelHeight = DefaultPanelHeight;
            LoadLayout();
            var area = Screen.FromPoint(Cursor.Position).WorkingArea;
            Location = area.Location;                                          // 先到那块屏幕上，缩放比例才对
            int w = Math.Min((int)Math.Round(playerSize96.Width * Scale96), area.Width);
            int h = Math.Min((int)Math.Round(playerSize96.Height * Scale96), area.Height);
            why = "启动";
            if (settings.Dual) StartDual(area);
            else if (File.Exists(Path.Combine(settings.Ui, "client.js")) && settings.Open.Count == 0)
            {
                compact = true;
                PanelFrame(true);
                int gap = (int)(24 * Scale96);
                Bounds = Anchored(area, area.Right - gap, area.Top + gap, PanelSize96);
            }
            else Bounds = new Rectangle(area.X + (area.Width - w) / 2, area.Y + (area.Height - h) / 2, w, h);
            why = null;
            // Both processes have a cold start. Keep all callbacks on this UI thread,
            // but don't wait for both WebViews before starting mpv and the bridge.
            var pages = StartWeb();
            var engine = StartEngine();
            try { await pages; }
            catch (Exception x)
            {
                if (closing || IsDisposed) return;
                Log.Write("webview: " + x);
                StartupError = x is WebView2RuntimeNotFoundException
                    ? "这台电脑缺少 Microsoft Edge WebView2 运行时，请到微软官网安装后再打开。"
                    : "界面打不开：" + x.Message;
                QuitApplication();
                return;
            }
            await engine;
            if (!closing) SendState();
        }

        async Task StartEngine()
        {
            bridge = new Bridge(settings.Data);
            bridge.Event = delegate(string type, object payload) { Send(type, payload); };
            bridge.Changed = delegate(bool up) {
                if (closing) return;
                SendState();
                if (up) OpenArguments();
            };
            player = new Player(settings, video.Handle);
            player.Message = OnPlayerKey;
            player.Shape = OnFilmShape;
            player.Started = async delegate(int pid)
            {
                if (closing) return;
                playerRunning = true;
                video.KeepPlayerOutOfInput();
                SendState();
                try { await bridge.Connect(pid); }
                catch (Exception x) { Log.Write("bridge: " + x.GetType().Name); }
            };
            player.Exited = delegate { playerRunning = false; bridge.Drop(); SendState(); };
            try { await player.Start(); }
            catch (Exception x) { Log.Write("player: " + x.GetType().Name); }
        }

        async void OpenArguments()
        {
            if (closing || !controlPageReady || bridge == null || !bridge.Ready || settings.Open.Count == 0) return;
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
            if (closing) return;
            webEnv = env;
            if (panel == null) await LoadPage(web, env, null);
            else await Task.WhenAll(LoadPage(panel.Web, env, "panel"), LoadPage(web, env, "player"));
        }

        async Task LoadPage(WebView2 view, CoreWebView2Environment env, string role)
        {
            await view.EnsureCoreWebView2Async(env);
            if (closing || view.IsDisposed) return;
            var core = view.CoreWebView2;
            ConfigureWeb(core);
            TrackWebMemory(view, core);
            if (role != "player")
            {
                core.NavigationCompleted += delegate(object sender, CoreWebView2NavigationCompletedEventArgs args)
                {
                    if (closing || !args.IsSuccess) return;
                    controlPageReady = true;
                    OpenArguments();
                };
            }
            core.Navigate(Origin + PageFor(role));
        }

        void TrackWebMemory(WebView2 view, CoreWebView2 core)
        {
            var owner = view.FindForm();
            if (owner == null) return;
            bool low = false, supported = true;
            EventHandler update = delegate
            {
                if (!supported || closing || view.IsDisposed || owner.IsDisposed) return;
                bool hidden = !owner.Visible || owner.WindowState == FormWindowState.Minimized;
                if (hidden == low) return;
                try
                {
                    // Both pages must keep receiving room state and window messages.
                    core.MemoryUsageTargetLevel = hidden ? CoreWebView2MemoryUsageTargetLevel.Low :
                                                           CoreWebView2MemoryUsageTargetLevel.Normal;
                    low = hidden;
                }
                catch (NotImplementedException) { supported = false; }
                catch (COMException) { supported = false; }
                catch (InvalidOperationException) { supported = false; }
            };
            owner.VisibleChanged += update;
            owner.Resize += update;
            update(owner, EventArgs.Empty);
        }

        string PageFor(string role)
        {
            if (role == null) return settings.Page;
            return settings.Page + (settings.Page.Contains("?") ? "&" : "?") + "role=" + role;
        }

        void ConfigureWeb(CoreWebView2 core)
        {
            var s = core.Settings;
            s.AreDevToolsEnabled = settings.Debug;
            s.AreDefaultContextMenusEnabled = true;     // 只留编辑用的几项，见 OnContextMenu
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
            core.ContextMenuRequested += OnContextMenu;
        }

        static readonly HashSet<string> EditMenu = new HashSet<string> { "undo", "redo", "cut", "copy", "paste", "selectAll", "emoji" };

        /// <summary>右键菜单：输入框里有剪切、复制、粘贴、全选，选中的文字可以复制，别处不弹。
        /// 后退、刷新、另存为、打印这些浏览器项都去掉（调试模式多留一个「检查」）。</summary>
        void OnContextMenu(object sender, CoreWebView2ContextMenuRequestedEventArgs a)
        {
            var target = a.ContextMenuTarget;
            bool editable = target.IsEditable, selected = target.HasSelection;
            var items = a.MenuItems;
            for (int i = items.Count - 1; i >= 0; i--)
            {
                var it = items[i];
                bool keep = it.Kind == CoreWebView2ContextMenuItemKind.Separator
                    || (editable && EditMenu.Contains(it.Name))
                    || (!editable && selected && it.Name == "copy")
                    || (settings.Debug && it.Name == "inspectElement");
                if (!keep) items.RemoveAt(i);
            }
            for (int i = items.Count - 1; i >= 0; i--)            // 去掉开头、结尾和连着的分隔线
                if (items[i].Kind == CoreWebView2ContextMenuItemKind.Separator &&
                    (i == 0 || i == items.Count - 1 || items[i - 1].Kind == CoreWebView2ContextMenuItemKind.Separator))
                    items.RemoveAt(i);
            var names = new List<string>();
            foreach (var it in items) if (it.Kind != CoreWebView2ContextMenuItemKind.Separator) names.Add(it.Name);
            Log.Write("context menu: " + (editable ? "input" : selected ? "selection" : "page") + " [" + string.Join(",", names) + "]");
            if (names.Count == 0) a.Handled = true;
        }

        internal enum Pages { Player, Panel, Both }

        internal static Pages EventPages(string type)
        {
            switch (type)
            {
                case "window.gesture": case "window.pointer": case "window.drag":
                case "window.key": case "window.float": case "window.track": return Pages.Player;
                case "window.go": return Pages.Panel;
                default: return Pages.Both;
            }
        }

        void Send(string type, object payload)
        {
            Post(Json.Obj("event", true, "type", type, "payload", payload), EventPages(type));
        }

        // 同一次广播只编码一次。状态和请求回复仍按各自窗口单独发送。
        void Post(object msg, Pages pages)
        {
            if (closing) return;
            var main = pages == Pages.Panel ? null : web.CoreWebView2;
            var side = pages == Pages.Player || panel == null ? null : panel.Web.CoreWebView2;
            if (main == null && side == null) return;
            string text = Json.Text(msg);
            if (main != null) main.PostWebMessageAsJson(text);
            if (!closing && side != null) side.PostWebMessageAsJson(text);
        }

        Dictionary<string, object> State(bool forPanel = false)
        {
            if (settings.Dual)
                return Json.Obj("fullscreen", fullscreen, "pip", pip, "wide", wide, "compact", !playerShown, "maximized", WindowState == FormWindowState.Maximized,
                                "minimized", panel != null && (panelHidden ? WindowState : panel.WindowState) == FormWindowState.Minimized,
                                "player", playerRunning, "bridge", bridge != null && bridge.Ready,
                                "role", forPanel ? "panel" : "player", "docked", dockSide, "player_visible", playerShown, "panel_visible", !panelHidden, "seam", Seam(),
                                "updates", updates.State(), "components", components.Available, "screenshot_clipboard", true, "aspect", Math.Round(filmAspect, 4),
                                "panel_height", panelHeight, "panel_height_fixed", panelHeightByUser);
            return Json.Obj("fullscreen", fullscreen, "pip", pip, "wide", wide, "compact", compact, "maximized", WindowState == FormWindowState.Maximized,
                            "minimized", WindowState == FormWindowState.Minimized,
                            "player", playerRunning, "bridge", bridge != null && bridge.Ready,
                            "role", "combined", "docked", "none", "player_visible", !compact, "panel_visible", true, "updates", updates.State(), "components", components.Available, "screenshot_clipboard", true, "aspect", Math.Round(filmAspect, 4),
                            "panel_height", panelHeight, "panel_height_fixed", panelHeightByUser);
        }

        void SendState()
        {
            Post(Json.Obj("event", true, "type", "window.state", "payload", State()), Pages.Player);
            if (panel != null) Post(Json.Obj("event", true, "type", "window.state", "payload", State(true)), Pages.Panel);
        }

        static bool SubstituteAction(string name)
        {
            if (name == null) return false;
            name = name.Trim();
            return name.Equals("room.substitute", StringComparison.OrdinalIgnoreCase) ||
                   name.Equals("substitute", StringComparison.OrdinalIgnoreCase);
        }

        static void RequireWebLink(Dictionary<string, object> item)
        {
            // Do not allow queue.add -> queue.poster to turn a guessed filename
            // into a local thumbnail. Native picks and drops call the bridge directly.
            string input = (Json.Str(item, "input") ?? "").Trim(' ', '\n', '\r', '\t');
            Uri uri;
            if (!(input.StartsWith("https://", StringComparison.OrdinalIgnoreCase) ||
                  input.StartsWith("http://", StringComparison.OrdinalIgnoreCase)) ||
                input.Contains("\\") || !Uri.TryCreate(input, UriKind.Absolute, out uri) || uri.Host.Length == 0)
                throw new AppError("BAD_REQUEST", "本机视频请使用选择文件或拖放");
        }

        // 只检查网页入口。本机路径只取自原生文件框或系统拖入的文件对象。
        internal static void CheckWebRequest(string type, Dictionary<string, object> payload)
        {
            if (type == "queue.poster")
            {
                long number;
                string key = Json.Str(payload, "room_item_id") ?? "";
                bool personal = payload.Count == 1 && System.Text.RegularExpressions.Regex.IsMatch(
                    Json.Str(payload, "id") ?? "", @"\A[a-zA-Z0-9_.-]{1,128}\z");
                bool room = payload.Count == 2 && System.Text.RegularExpressions.Regex.IsMatch(
                    Json.Str(payload, "room_session") ?? "", @"\A[a-f0-9]{24}\z") &&
                    System.Text.RegularExpressions.Regex.IsMatch(key, @"\A[1-9][0-9]{0,15}\z") &&
                    long.TryParse(key, out number) && number < (1L << 53);
                if (!personal && !room) throw new AppError("BAD_REQUEST", "请通过片单条目获取封面");
            }
            if (type == "open") RequireWebLink(payload);
            if (type == "queue.add")
            {
                var rows = Json.Get(payload, "items") as System.Collections.IList;
                if (rows == null) throw new AppError("BAD_REQUEST", "需要片单条目");
                foreach (object row in rows) RequireWebLink(Json.Dict(row));
            }
            if (type == "plugin.call" && Json.Str(payload, "plugin_id") == "sync")
            {
                string action = Json.Str(payload, "action");
                if (action == "room.add_files" || action == "add_files")
                    throw new AppError("BAD_REQUEST", "请直接拖入本机文件");
                if (action == "room.add" || action == "add") RequireWebLink(Json.Dict(Json.Get(payload, "args")));
            }
            if (type == "window.save_ticket" || type == "window.copy_ticket")
            {
                TicketPng.Payload(payload);
                return;
            }
            if (type == "control.screenshot")
            {
                FrameClipboard.Validate(payload);
                return;
            }
            if (LocalMedia.NativeRequest(type))
            {
                if (payload.Count != 0) throw new AppError("BAD_REQUEST", "此操作不接受网页参数");
                return;
            }
            if (type.Trim().Equals("components.reload", StringComparison.OrdinalIgnoreCase))
                throw new AppError("BAD_REQUEST", "只允许宿主刷新组件。");
            if (type.StartsWith("window.component", StringComparison.Ordinal)) Components.Validate(type, payload);
            if (LocalDocument.Private(type) || (type.Trim().Replace('_', '.').Equals("plugin.call", StringComparison.OrdinalIgnoreCase) &&
                LocalDocument.Private(Json.Str(payload, "action"), Json.Str(payload, "plugin_id"))))
                throw new AppError("BAD_REQUEST", "请通过本机文件选择框导入或导出");
            var document = LocalDocument.For(type);
            if (document != null) document.Validate(type, payload);
            if (type == "window.open_library" && payload.Count != 0)
                throw new AppError("BAD_REQUEST", "请在本机对话框中连接片库");
            if (type == "window.open_folder" && payload.Count != 0)
                throw new AppError("BAD_REQUEST", "请通过本机目录选择框选择文件夹");
            if (type == "window.drop")
                foreach (string key in payload.Keys)
                    if (key != "mode" && key != "entry" && key != "to" && key != "room_session")
                        throw new AppError("BAD_REQUEST", "请直接拖入文件或单个文件夹");
            if ((type.Equals("plugin.call", StringComparison.OrdinalIgnoreCase) &&
                 SubstituteAction(Json.Str(payload, "action"))) ||
                ((type == "window.drop" || type == "window.open_files") &&
                 SubstituteAction(Json.Str(payload, "mode"))))
                throw new AppError("BAD_REQUEST", "请通过本机替代片源选择框选择影片");
            if (type != "window.open_substitute") return;
            string session = Json.Str(payload, "room_session"), item = Json.Str(payload, "room_item_id");
            if (payload.Count != 2 || session == null || item == null ||
                !System.Text.RegularExpressions.Regex.IsMatch(session, @"\A[a-f0-9]{24}\z") ||
                !System.Text.RegularExpressions.Regex.IsMatch(item, @"\A[1-9][0-9]{0,18}\z"))
                throw new AppError("BAD_REQUEST", "请重新选择当前房间缺少的影片");
        }

        async void OnWebMessage(object sender, CoreWebView2WebMessageReceivedEventArgs e)
        {
            if (!e.Source.StartsWith(Origin)) return;
            bool fromPanel = panel != null && sender == panel.Web.CoreWebView2;
            // 超长或过深的消息没有可信的请求编号。只丢弃这条消息，不能让异常逃出 async void。
            Dictionary<string, object> msg;
            try { msg = Json.Dict(Json.Parse(e.WebMessageAsJson)); }
            catch (ArgumentException) { return; }
            catch (InvalidOperationException) { return; }
            object id = Json.Get(msg, "id");
            string type = Json.Str(msg, "type") ?? "";
            var payload = Json.Dict(Json.Get(msg, "payload"));
            if (type == "window.drop") EndDrag();
            object data = null, error = null;
            try
            {
                if (LocalMedia.NativeRequest(type) && !(Json.Get(msg, "payload") is Dictionary<string, object>))
                    throw new AppError("BAD_REQUEST", "参数必须是对象");
                if ((LocalDocument.For(type) != null || type == "window.open_folder" || type == "window.open_library" || type == "window.drop" ||
                     type.StartsWith("window.component", StringComparison.Ordinal)) && msg.ContainsKey("payload") &&
                    !(msg["payload"] is Dictionary<string, object>))
                    throw new AppError("BAD_REQUEST", "文件选择参数必须是对象");
                CheckWebRequest(type, payload);
                if (type == "window.drop")
                {
                    var dropped = new List<string>();
                    if (e.AdditionalObjects != null)
                        foreach (object o in e.AdditionalObjects)
                        {
                            var file = o as CoreWebView2File;
                            if (file == null) throw new AppError("INVALID_MEDIA", "请直接拖入文件或单个文件夹");
                            dropped.Add(file.Path);
                        }
                    data = await DropFiles(dropped, payload);
                }
                else if (type.StartsWith("window.")) data = await OnWindowRequest(type, payload, fromPanel);
                else if (bridge == null) throw new AppError("PLAYER_UNAVAILABLE", "播放器还没准备好，请稍等");
                else if (type == "control.screenshot")
                {
                    CheckMedia("screenshot");
                    data = await FrameClipboard.Capture(settings.Data, payload, bridge.Request);
                }
                else data = await bridge.Request(type, payload);
            }
            catch (AppError x) { error = x.ToDict(); }
            catch (BridgeFailure x) { error = x.Error; }
            catch (Exception x)
            {
                Log.Write("request " + type + ": " + (type == "window.drop" || LocalMedia.NativeRequest(type)
                    ? x.GetType().Name : x.ToString()));
                error = Json.Obj("code", "INTERNAL_ERROR", "message", "出错了（详情见 desktop.log）");
            }
            if (id == null) return;
            var reply = Json.Obj("id", id, "ok", error == null, "data", data, "error", error);
            Post(reply, fromPanel ? Pages.Panel : Pages.Player);
        }

        // Strictly unicast. A link-local scope ID has no meaning on another PC.
        internal static string RoomNetworkKind(System.Net.IPAddress ip, bool vpn)
        {
            var a = ip.GetAddressBytes();
            if (ip.AddressFamily == AddressFamily.InterNetworkV6)
            {
                if (ip.ScopeId != 0 || ((a[0] & 0xe0) != 0x20 && (a[0] & 0xfe) != 0xfc))
                    return null;
                // Tailscale fd7a:115c:a1e0::/48 also works on a renamed adapter.
                if (a[0] == 0xfd && a[1] == 0x7a && a[2] == 0x11 && a[3] == 0x5c &&
                    a[4] == 0xa1 && a[5] == 0xe0) vpn = true;
            }
            else if (ip.AddressFamily == AddressFamily.InterNetwork)
            {
                bool overlay = (a[0] == 100 && a[1] >= 64 && a[1] <= 127) || a[0] == 25 || a[0] == 26;
                bool local = a[0] == 10 || (a[0] == 172 && a[1] >= 16 && a[1] <= 31)
                             || (a[0] == 192 && a[1] == 168);
                if (!(overlay || local)) return null;
                vpn |= overlay;
            }
            else return null;
            return vpn ? "vpn" : "lan";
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
                    string kind = RoomNetworkKind(ip, vpn);
                    if (kind == null || unicast.DuplicateAddressDetectionState != DuplicateAddressDetectionState.Preferred ||
                        !seen.Add(ip.ToString())) continue;
                    string label = name;
                    if (ip.AddressFamily == AddressFamily.InterNetworkV6)
                        label += (ip.GetAddressBytes()[0] & 0xe0) == 0x20 ? "（公网 IPv6）" : "（内网 IPv6）";
                    entries.Add(Json.Obj("name", label, "address", ip.ToString(), "kind", kind));
                }
            }
            return Json.Obj("networks", entries);
        }

        async Task<bool> ReloadComponent(string id)
        {
            if (closing || bridge == null || !bridge.Ready) return false;
            try
            {
                var reply = bridge.Request("components.reload", Json.Obj("id", id));
                return await Task.WhenAny(reply, Task.Delay(10000)) == reply && Json.Bool(Json.Dict(await reply), "active");
            }
            catch (Exception) { return false; } // The verified file is still available on next start.
        }

        async Task<object> OnWindowRequest(string type, Dictionary<string, object> p, bool fromPanel = false)
        {
            if (settings.External && (type == "window.video" || type == "window.light" || type == "window.track"))
                return null;
            if (settings.External && (type == "window.hall" || type == "window.snapshot"))
                throw new AppError("NO_VIDEO", "外部播放器模式没有内嵌画面");
            if (settings.Dual)
            {
                object handled;
                if (DualRequest(type, p, fromPanel, out handled)) return handled;
            }
            switch (type)
            {
                case "window.state": return State();
                case "window.panel_dock": return State();       // 单窗口没有挂载可言
                case "window.compact":
                    // 页面给的高度只是默认值；用户拖过面板边框后就一直用用户的高度。
                    bool resizePanel = false;
                    if (!panelHeightByUser)
                    {
                        int height = (int)Math.Max(360, Math.Min(700, Json.Num(p, "height", 700)));
                        resizePanel = compact && panelHeight != height;
                        panelHeight = height;
                    }
                    why = Json.Bool(p, "on") ? (resizePanel ? "页面改面板高度" : "收起") : "展开";
                    SetCompact(Json.Bool(p, "on"), resizePanel);
                    why = null;
                    return State();
                case "window.panel_pin":
                    if (compact) Native.SetTop(this, panelPinned = !panelPinned);
                    return Json.Obj("pinned", panelPinned);
                case "window.panel_move":
                    if (compact) GrabFrame(2 /* HTCAPTION */);
                    return null;
                case "window.panel_resize":
                    // 页面上的拖动条：按住后由系统接着拖边框，松手时记下高度
                    string edge = Json.Str(p, "edge") ?? "bottom";
                    if (compact) GrabFrame(edge == "top" ? HTTOP : HTBOTTOM);
                    return null;
                case "window.layout_reset":
                    ResetWindowSize();
                    return State(fromPanel);
                case "window.minimize": WindowState = FormWindowState.Minimized; return null;
                case "window.close":
                    BeginInvoke(fromPanel ? new Action(QuitApplication) : new Action(Close));
                    return null;
                case "window.components":
                case "window.component_install":
                case "window.component_cancel":
                case "window.component_remove":
                    if (closing || (updates.Busy && type != "window.components" && type != "window.component_cancel"))
                        throw new AppError("UPDATE_BUSY", "正在退出或更新程序，请稍后重试。");
                    return await components.Request(type, p);
                case "window.update_start":
                case "window.update_cancel":
                case "window.update_install":
                    if (components.Busy && type != "window.update_cancel")
                        throw new AppError("COMPONENT_BUSY", "请等待当前组件操作结束。");
                    if (closing) throw new AppError("UPDATE_STATE", "正在退出。");
                    return updates.Request(type, p);
                case "window.update_auto":
                    if (!(Json.Get(p, "enabled") is bool) || updates.State() == null)
                        throw new AppError("BAD_REQUEST", "此版本不支持自动检查");
                    bool enabled = Json.Bool(p, "enabled");
                    if (enabled != updates.Enabled)
                    {
                        if (updates.Busy) throw new AppError("UPDATE_BUSY", "请先完成或取消当前更新。");
                        try { WindowLayout.Save(LayoutFile, Json.Obj(), Json.Obj("check_updates", enabled), false); }
                        catch (Exception) { throw new AppError("STORAGE_ERROR", "无法保存更新偏好，请检查目录写入权限。"); }
                        updates.Start(enabled, false);
                        SendState();
                    }
                    return null;
                case "window.open_update":
                    string url = updates.Page(Json.Str(p, "version"));
                    if (url == null) throw new AppError("NOT_FOUND", "更新信息已变化，请稍后再试。");
                    try
                    {
                        using (System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(url)
                            { UseShellExecute = true })) { }
                    }
                    catch (Exception) { throw new AppError("OPEN_FAILED", "无法打开浏览器，请前往 GitHub 的一起看发布页。"); }
                    return null;
                case "window.networks": return NetworkChoices();
                case "window.video": await PlaceVideo(p); return null;
                case "window.snapshot": return await Snapshot(p);
                case "window.hall": return await ShowHall(p);
                case "window.light": return await Light();
                case "window.track": return Track(p);
                case "window.pip":
                    if (!compact) SetPip(Json.Bool(p, "on"));
                    return State();
                case "window.wide":
                    if (compact) return State();
                    SetWide(Json.Bool(p, "on"));
                    return State();
                case "window.fullscreen":
                    if (compact) return State();
                    if (pip) SetPip(false);
                    object on = Json.Get(p, "on");
                    SetFullscreen(on is bool ? (bool)on : !fullscreen);
                    return State();
                case "window.players":
                    if (p.Count != 0) throw new AppError("BAD_REQUEST", "播放器列表不需要参数");
                    var players = await Task.Run(() => PlayerChoice.List(settings.Data, settings.BundledMpv));
                    players["active"] = settings.Engine;
                    players["builtin_active"] = settings.Mpv == settings.BundledMpv;
                    players["fallback"] = settings.Fallback;
                    return players;
                case "window.open_replay": case "window.save_replay":
                case "window.open_list": case "window.save_list":
                case "window.open_folder": case "window.open_library":
                case "window.open_audio": case "window.open_playlist":
                case "window.choose_player":
                case "window.save_ticket": case "window.copy_ticket":
                case "window.open_substitute": case "window.save_text":
                case "window.open_subtitle": case "window.open_files":
                    return await FileRequest(type, p, fromPanel);
                default: throw new AppError("BAD_REQUEST", "不认识的请求：" + type);
            }
        }

        bool fileDialogOpen;

        void CheckMedia(string kind)
        {
            if (bridge == null || !bridge.Ready)
                throw new AppError("PLAYER_UNAVAILABLE", "播放器还没准备好，请稍等");
            string capability = kind == "audio" ? "audio_file" : kind == "playlist" ? "playlist_import" : "screenshot";
            if (!bridge.Supports(capability)) throw new AppError("UNSUPPORTED", "当前播放器不支持这项操作");
            if (kind == "audio" && bridge.VideoEntry == null)
                throw new AppError("NO_VIDEO", "请先打开影片，再加载本地音轨");
        }

        async Task<object> FileRequest(string type, Dictionary<string, object> p, bool fromPanel)
        {
            // 两个页面共用一个模态文件框。先返回 WebMessageReceived，避免 WebView2 回调重入。
            if (fileDialogOpen) throw new AppError("BUSY", "请先完成已打开的文件选择");
            object session = bridge == null ? null : bridge.Session;
            object entry = bridge == null ? null : bridge.VideoEntry;
            fileDialogOpen = true;
            string[] files;
            try
            {
                await Task.Yield();
                if (type == "window.save_ticket" || type == "window.copy_ticket")
                {
                    string png = TicketPng.Payload(p);
                    var bytes = await Task.Run(() => TicketPng.Encode(png));
                    if (closing || IsDisposed) return Json.Obj("cancelled", true);
                    return type == "window.copy_ticket" ? TicketPng.Copy(bytes) : TicketPng.Save(DialogOwner(fromPanel), bytes);
                }
                if (closing || IsDisposed)
                    return type == "window.save_text" || type == "window.save_replay" || type == "window.save_list"
                        ? Json.Obj("saved", false, "cancelled", true) : Json.Obj("cancelled", true);
                var owner = DialogOwner(fromPanel);
                var document = LocalDocument.For(type);
                if (document != null)
                {
                    if (session == null) throw new AppError("PLAYER_UNAVAILABLE", "播放器还没准备好，请稍等");
                    return await document.Dialog(owner, type, p, bridge.Request,
                        () => !closing && !IsDisposed && bridge != null && session == bridge.Session);
                }
                if (type == "window.choose_player")
                    return await PlayerChoice.Choose(owner, settings.Data, settings.BundledMpv, p);
                if (type == "window.open_library")
                {
                    if (session == null || !bridge.Supports("webdav"))
                        throw new AppError("UNSUPPORTED", "连接私有片库需要使用 mpv");
                    using (var dialog = new LibraryDialog(librarySites))
                    {
                        if (dialog.ShowDialog(owner) != DialogResult.OK) return Json.Obj("cancelled", true);
                        if (closing || IsDisposed || bridge == null || bridge.Session != session)
                            throw new AppError("PLAYER_UNAVAILABLE", "播放器已重新连接，请重试");
                        var login = dialog.Take();
                        try
                        {
                            var result = await bridge.Request("library.connect", login);
                            dialog.Connected(login);
                            return result;
                        }
                        finally { login.Clear(); }
                    }
                }
                if (type == "window.open_folder")
                {
                    if (session == null) throw new AppError("PLAYER_UNAVAILABLE", "播放器还没准备好，请稍等");
                    var folder = FolderPicker.Show(owner.Handle);
                    if (folder == null) return Json.Obj("cancelled", true);
                    if (closing || IsDisposed || bridge == null || bridge.Session != session)
                        throw new AppError("PLAYER_UNAVAILABLE", "播放器已重新连接，请重新选择文件夹");
                    return await ImportFolder(folder);
                }
                if (type == "window.save_text") return TicketFile.Save(owner, p);
                using (var d = new OpenFileDialog { RestoreDirectory = true })
                {
                    const string video = "*.mkv;*.mp4;*.webm;*.avi;*.mov;*.flv;*.ts;*.m2ts;*.wmv;*.m4v;*.mpg;*.mpeg;*.rmvb;*.ogv";
                    string media = null;
                    if (type == "window.open_audio" || type == "window.open_playlist")
                    {
                        bool audio = type == "window.open_audio";
                        media = audio ? "audio" : "playlist";
                        CheckMedia(media);
                        d.Title = audio ? "为当前影片加载本地音轨" : "导入本地播放列表到我的片单";
                        d.Filter = audio ? "音轨|" + LocalMedia.Audio : "播放列表|" + LocalMedia.Playlist;
                        d.DereferenceLinks = false;
                    }
                    else if (type == "window.open_substitute")
                    {
                        d.Title = "选择本机替代片源";
                        d.Filter = "本机视频|" + video;
                        d.DereferenceLinks = false;
                    }
                    else if (type == "window.open_subtitle")
                    {
                        d.Title = "为当前影片加载本地字幕";
                        d.Filter = "字幕|*.srt;*.ass;*.ssa;*.vtt;*.lrc";
                    }
                    else
                    {
                        d.Multiselect = true;
                        d.Title = "选择视频";
                        d.Filter = "视频和音频|" + video + ";*.mp3;*.flac;*.m4a;*.wav;*.ogg;*.opus|所有文件|*.*";
                    }
                    if (d.ShowDialog(owner) != DialogResult.OK) return Json.Obj("cancelled", true);
                    files = d.FileNames;
                    if (type == "window.open_files" && Array.Exists(files, f => LocalMedia.Kind(f) == "playlist"))
                        throw new AppError("BAD_REQUEST", "请通过导入播放列表或单独拖入一份 M3U / M3U8 文件");
                    if (media != null)
                    {
                        if (closing || IsDisposed || bridge == null || bridge.Session != session)
                            throw new AppError("PLAYER_UNAVAILABLE", "播放器已重新连接，请重新选择文件");
                        return await DropFiles(files, Json.Obj("mode", media, "entry", entry));
                    }
                }
            }
            catch (AppError) { throw; }
            catch (BridgeFailure) { throw; }
            catch (Exception) { throw new AppError("DIALOG_FAILED", "无法打开系统文件选择框，请重试"); }
            finally { fileDialogOpen = false; }

            if (type == "window.open_subtitle") return await OpenSubtitle(files, Json.Get(p, "entry"));
            if (type == "window.open_files") return await Open(files, Json.Str(p, "mode") != "queue");
            if (files.Length != 1 || String.IsNullOrWhiteSpace(files[0]))
                throw new AppError("INVALID_MEDIA", "请只选择一个本机视频文件");
            if (bridge == null || closing) throw new AppError("PLAYER_UNAVAILABLE", "播放器还没准备好，请稍等");
            // 始终使用打开对话框前的会话和条目。后端在异步校验本机文件前后都复核缺片状态。
            var args = Json.Obj("room_session", Json.Str(p, "room_session"),
                                "room_item_id", Json.Str(p, "room_item_id"), "path", files[0]);
            await bridge.Request("plugin.call", Json.Obj("plugin_id", "sync", "action", "room.substitute", "args", args));
            return Json.Obj("substitute", true);
        }

        async Task<Dictionary<string, object>> ImportFolder(string folder)
        {
            var reply = await bridge.Request("queue.import_folder", Json.Obj("path", folder));
            return FolderResult(Json.Dict(reply));
        }

        internal static Dictionary<string, object> FolderResult(Dictionary<string, object> reply)
        {
            var result = Json.Obj("cancelled", false);
            foreach (var key in new[] { "added", "duplicates", "total", "rev" })
            {
                double n = Json.Num(reply, key, -1);
                if (n < 0 || n != Math.Floor(n))
                    throw new AppError("BAD_REQUEST", "无法确认导入结果，请检查我的片单");
                result[key] = n;
            }
            return result;
        }

        static bool HasSubtitle(IList<string> files)
        {
            foreach (var file in files)
            {
                switch (Path.GetExtension(file).ToLowerInvariant())
                {
                    case ".srt": case ".ass": case ".ssa": case ".vtt": case ".lrc": return true;
                }
            }
            return false;
        }

        async Task<object> OpenSubtitle(IList<string> files, object entry)
        {
            if (files.Count != 1 || !HasSubtitle(files))
                throw new AppError("INVALID_SUBTITLE", "请先打开影片，再单独拖入一份字幕文件");
            if (bridge == null) throw new AppError("PLAYER_UNAVAILABLE", "播放器还没准备好，请稍等");
            if (entry == null)
            {
                var state = Json.Dict(await bridge.Request("control.subtitles", Json.Obj()));
                entry = Json.Get(state, "entry");
            }
            await bridge.Request("control.subtitle_file", Json.Obj("entry", entry, "path", files[0]));
            return Json.Obj("subtitle", true);
        }

        /// <summary>拖放落点：片单里的零基插入位置，没有就是 -1（加到末尾）。</summary>
        static int DropIndex(Dictionary<string, object> p)
        {
            double to = Json.Num(p, "to", -1);
            return to >= 0 && to <= 100000 ? (int)to : -1;
        }

        // 先检查整批再分流，防止混拖时部分入队。目录名也可能以 .srt 或 .mkv 结尾。
        internal static bool IsFolderDrop(IList<string> files, string mode)
        {
            foreach (string path in files)
            {
                var flags = Native.LocalAttributes(path, allowOptical: true);
                if (!flags.HasValue)
                    throw new AppError("INVALID_FOLDER", "请拖入本机普通文件或文件夹，不能使用链接或共享目录");
                if ((flags.Value & FileAttributes.Directory) != 0)
                {
                    if (mode == "audio" || mode == "playlist")
                        throw new AppError("BAD_REQUEST", "请选择本机普通文件，不能选择文件夹");
                    if (files.Count != 1) throw new AppError("INVALID_FOLDER", "请单独拖入一个视频文件夹");
                    return true;
                }
                string extension = Path.GetExtension(path).ToLowerInvariant();
                if (extension == ".lnk" || extension == ".url")
                    throw new AppError("INVALID_MEDIA", "请直接拖入文件或文件夹，不能使用快捷方式");
            }
            if (mode == "folder") throw new AppError("INVALID_FOLDER", "请单独拖入一个视频文件夹");
            return false;
        }

        async Task<object> DropFiles(IList<string> files, Dictionary<string, object> payload)
        {
            var session = bridge == null ? null : bridge.Session;
            if (session == null) throw new AppError("PLAYER_UNAVAILABLE", "播放器还没准备好，请稍等");
            var entry = Json.Get(payload, "entry") ?? bridge.VideoEntry;
            string mode = Json.Str(payload, "mode");
            bool folder = await Task.Run(() => IsFolderDrop(files, mode));
            if (closing || IsDisposed || bridge == null || bridge.Session != session)
                throw new AppError("PLAYER_UNAVAILABLE", "播放器已重新连接，请重新拖入");
            if (folder)
            {
                // 所有落点均只追加至我的片单，不打开、不向房间发送目录。
                var result = await ImportFolder(files[0]);
                result["folder"] = true;
                return result;
            }
            string media = LocalMedia.Route(files, mode, entry != null || bridge.VideoEntry != null);
            if (media != null)
            {
                CheckMedia(media);
                if (media == "audio" && !object.Equals(entry, bridge.VideoEntry))
                    throw new AppError("STALE_MEDIA", "影片已切换，请重新选择音轨");
                // The picker expands 8.3 names, while FileDrop may keep them. Normalize
                // only after rejecting non-local paths and links, so both identify the same file.
                var path = files[0];
                if (path.Contains("~") && path.Length < 260) path = Path.GetFullPath(path);
                return await LocalMedia.Request(media, path, bridge.Request, bridge.VideoEntry);
            }
            if (HasSubtitle(files) || mode == "subtitle")
                return await OpenSubtitle(files, Json.Get(payload, "entry"));
            int to = DropIndex(payload);
            if (mode != "room") return await Open(files, mode != "queue", to);
            if (files.Count == 0 || files.Count > 20)
                throw new AppError("INVALID_MEDIA", "请一次拖入 1 到 20 个视频文件");
            var args = Json.Obj("files", files, "room_session", Json.Get(payload, "room_session"));
            if (to >= 0) args["to"] = to;
            return await bridge.Request("plugin.call", Json.Obj("plugin_id", "sync",
                "action", "room.add_files", "args", args));
        }

        /// <summary>路径只在这里用，网页看不到。play：第一个马上放，其余进待播列表。to：插到待播列表的这个位置。</summary>
        async Task<object> Open(IList<string> files, bool play, int to = -1)
        {
            if (files.Count == 0) throw new AppError("INVALID_MEDIA", "没有收到文件");
            if (HasSubtitle(files)) return await OpenSubtitle(files, null);
            if (bridge == null) throw new AppError("PLAYER_UNAVAILABLE", "播放器还没准备好，请稍等");
            int first = play ? 1 : 0;
            for (int start = first; start < files.Count; start += 20)
            {
                var items = new List<object>();
                for (int i = start; i < Math.Min(files.Count, start + 20); i++) items.Add(Json.Obj("input", files[i]));
                var add = Json.Obj("items", items);
                if (to >= 0) add["to"] = to + start - first;
                await bridge.Request("queue.add", add);
            }
            object opened = play ? await bridge.Request("open", Json.Obj("input", files[0])) : null;
            return Json.Obj("opened", opened, "added", files.Count);
        }

        // ============================================================== 画面
        // 画面窗口有三种「挖空」：网页要盖在画面上的小块（holes）、过渡动画期间整块挖空（cover），
        // 和有东西拖到画面上时整块挖空（dragging）。整块挖空时 mpv 照常播放，只是不显示。
        object[] holes;
        Rectangle holesIn;
        double holesK = 1;
        bool covered, dragging;
        Bitmap held;            // 整块挖空那一刻的画面：挖空后截不到 mpv，这期间要截图就给这一帧

        async Task PlaceVideo(Dictionary<string, object> p)
        {
            int mine = ++placing;
            video.DropBlocked = Json.Bool(p, "drop_blocked");
            double k = Json.Num(p, "dpr", Scale96);
            if (k < 0.5 || k > 8) k = Scale96;
            Rectangle r = ToPixels(p, k);
            bool show = Json.Bool(p, "visible") && r.Width > 1 && r.Height > 1;
            // 窄面板和放映页互换时，布局可能短暂把正在播放的占位挤到零宽。
            // 这段时间不截隐藏的画面，只允许截图请求等下一次真正显示。
            layoutGap = (video.Visible || layoutGap) && (r.Width <= 1 || r.Height <= 1);
            if (show) r.Intersect(new Rectangle(Point.Empty, ClientSize));
            object cover = Json.Get(p, "cover");
            bool coverNow = show && cover is bool && (bool)cover;
            // 明确说了 cover: false 是过渡收尾：画面换了大小或刚出现时，先挖空着等 mpv 在新位置画好再露，
            // 页面收到返回再撤截图。不带 cover 的普通摆放（跟着网页布局走）照旧马上返回。
            bool reveal = show && cover is bool && !coverNow;
            bool settle = reveal && (!video.Visible || video.Size != r.Size);
            bool waitForMask = coverNow && !dragging && (!covered || video.Bounds != r);
            if (coverNow || settle) SetCovered(true);       // 先在原处挖空（顺便留下这一帧）再挪，画面不会先跳到终点闪一下
            if (show)
            {
                if (video.Size != r.Size || !video.Visible)
                    Log.Write(string.Format("video {0}: {1}x{2} -> {3}x{4} at {5},{6}", Json.Str(p, "reason") ?? "页面布局",
                                            video.Visible ? video.Width : 0, video.Visible ? video.Height : 0, r.Width, r.Height, r.X, r.Y));
                bool moved = video.Bounds != r;
                if (moved) video.Bounds = r;
                holes = Json.Get(p, "holes") as object[];
                holesIn = r;
                holesK = k;
                AimBars(coverNow || reveal || moved || !video.Visible);
            }
            PlaceFloats(show && !coverNow ? Json.Get(p, "floats") as object[] : null, Json.Dict(Json.Get(p, "faces")), k);
            if (!show && video.Visible) Log.Write("video hidden: " + (Json.Str(p, "reason") ?? "页面布局"));
            if (video.Visible != show) video.Visible = show;
            video.KeepPlayerOutOfInput();
            // 挪动后等合成器接收空区域再回执。否则跨进程在子窗重排中读取区域会遇到
            // ERROR_INVALID_HANDLE，即使 SetWindowRgn 已经成功。新布局仍能立即打断本次请求。
            if (waitForMask)
            {
                await Task.Run(delegate { Native.DwmFlush(); });
                return;
            }
            if (settle)
            {
                await Redrawn();
                if (mine != placing) return;                // 等的时候页面又摆了一次，听新的
            }
            if (!coverNow) SetCovered(false);
            if (reveal && !dragging) await Task.Run(delegate { Native.DwmFlush(); });   // 露出来的这一下也上屏了再返回
        }
        int placing;
        bool layoutGap;
        TaskCompletionSource<bool> waitingForFrame;

        void SetCovered(bool on)
        {
            if (on && !covered) Hold();
            covered = on;
            ApplyRegion();
            if (!on && !layoutGap && waitingForFrame != null)
            {
                var pending = waitingForFrame;
                waitingForFrame = null;
                pending.TrySetResult(!closing && video.Visible);
            }
        }

        void ApplyRegion()
        {
            foreach (var one in floats.Values) one.Muted = covered || dragging;
            if (covered || dragging)
            {
                // 只有设置成功时系统才接管句柄。失败时释放并重试，避免把空句柄当作取消裁剪。
                for (int attempt = 0; attempt < 2; attempt++)
                {
                    IntPtr empty = Native.CreateRectRgn(0, 0, 0, 0);
                    if (empty == IntPtr.Zero) continue;
                    if (Native.SetWindowRgn(video.Handle, empty, true) != 0)
                    {
                        cut = true;
                        return;
                    }
                    Native.DeleteObject(empty);
                }
                Log.Write("video cover: failed to set empty region");
                return;
            }
            ReleaseHeld();
            CutHoles(holes, holesIn, holesK);
        }

        // ------------------------------------------------------------ 画面上的悬浮按钮
        readonly Dictionary<string, FloatButton> floats = new Dictionary<string, FloatButton>();
        readonly Dictionary<string, FloatFace> faces = new Dictionary<string, FloatFace>();

        /// <summary>每项给位置和图的名字；图只在第一次用到时随 faces 送来。没提到的按钮淡出。</summary>
        void PlaceFloats(object[] wanted, Dictionary<string, object> images, double k)
        {
            foreach (var pair in images)
                if (faces.Count < 200 && !faces.ContainsKey(pair.Key))
                {
                    var one = FloatFace.Read(pair.Value as object[]);
                    if (one != null) faces[pair.Key] = one;
                }
            var shown = new HashSet<string>();
            for (int i = 0; wanted != null && i < Math.Min(wanted.Length, 6); i++)
            {
                var d = Json.Dict(wanted[i]);
                string id = Json.Str(d, "id") ?? "";
                FloatFace face;
                if (id == "" || !faces.TryGetValue(Json.Str(d, "face") ?? "", out face)) continue;
                shown.Add(id);
                FloatButton button;
                if (!floats.TryGetValue(id, out button))
                {
                    button = floats[id] = new FloatButton { Muted = covered || dragging, DragIn = delegate { if (!video.DropBlocked) StartDrag(); } };
                    button.Clicked = delegate { web.Focus(); Send("window.float", Json.Obj("id", id)); };
                    button.Gesture = delegate(string kind, Point at, int step, Keys modifiers)
                    {
                        OnGesture(kind, new Point(button.Left + at.X - video.Left, button.Top + at.Y - video.Top), step, modifiers);
                    };
                    button.MouseMove += OverVideo;
                    Controls.Add(button);
                    button.BringToFront();
                }
                button.AccessibleName = Json.Str(d, "title");
                button.Put(face, new Point(Limit(Json.Num(d, "x", 0) * k), Limit(Json.Num(d, "y", 0) * k)));
            }
            foreach (var pair in floats) if (!shown.Contains(pair.Key)) pair.Value.Put(null, Point.Empty);
        }

        // ------------------------------------------------------------ 上下栏像拉帘一样收放
        // 网页里的栏一直摆在原位，这里让画面的边慢慢盖过去或让开，两边不会错帧。
        readonly Rectangle[] bars = new Rectangle[2];          // 上栏、下栏完全露出时的位置
        readonly double[] barSeen = new double[2];
        readonly double[] barGoal = new double[2];
        bool barsMoving;

        static int BarOf(object hole)
        {
            string edge = Json.Str(Json.Dict(hole), "edge");
            return edge == "top" ? 0 : edge == "bottom" ? 1 : -1;
        }

        void AimBars(bool instant)
        {
            barGoal[0] = barGoal[1] = 0;
            foreach (object hole in holes ?? new object[0])
            {
                int i = BarOf(hole);
                if (i < 0) continue;
                barGoal[i] = 1;
                bars[i] = ToPixels(Json.Dict(hole), holesK);
            }
            if (instant || !Native.Animations())
            {
                barSeen[0] = barGoal[0];
                barSeen[1] = barGoal[1];
            }
            else if (!barsMoving && (barSeen[0] != barGoal[0] || barSeen[1] != barGoal[1])) MoveBars();
        }

        async void MoveBars()
        {
            const double Ms = 170;
            barsMoving = true;
            var clock = System.Diagnostics.Stopwatch.StartNew();
            double last = 0;
            while (!closing && (barSeen[0] != barGoal[0] || barSeen[1] != barGoal[1]))
            {
                await Task.Run(delegate { Native.DwmFlush(); });
                double now = clock.Elapsed.TotalMilliseconds, step = (now - last) / Ms;
                last = now;
                for (int i = 0; i < 2; i++)
                    barSeen[i] = barSeen[i] < barGoal[i] ? Math.Min(barGoal[i], barSeen[i] + step) : Math.Max(barGoal[i], barSeen[i] - step);
                if (!closing && !covered && !dragging) ApplyRegion();
            }
            barsMoving = false;
        }

        /// <summary>这一刻栏露出来的那一条。</summary>
        Rectangle BarNow(int i)
        {
            double k = barSeen[i] * barSeen[i] * (3 - 2 * barSeen[i]);
            int h = (int)Math.Round(bars[i].Height * k);
            return new Rectangle(bars[i].X, i == 0 ? bars[i].Y : bars[i].Bottom - h, bars[i].Width, h);
        }

        /// <summary>等 mpv 的窗口跟上新尺寸，再等两次屏幕合成，新尺寸的画面就上屏了。最多等 300 毫秒。</summary>
        async Task Redrawn()
        {
            var clock = System.Diagnostics.Stopwatch.StartNew();
            while (clock.ElapsedMilliseconds < 300)
            {
                IntPtr m = MpvWindow();
                if (m == IntPtr.Zero || !video.Visible) return;
                Native.RECT c;
                if (Native.GetClientRect(m, out c) && c.Right == video.ClientSize.Width && c.Bottom == video.ClientSize.Height) break;
                await Task.Delay(4);
            }
            await Task.Run(delegate { Native.DwmFlush(); Native.DwmFlush(); });
            if (settings.Debug) Log.Write("video redrawn after " + clock.ElapsedMilliseconds + " ms");
        }

        IntPtr MpvWindow() { return video.IsHandleCreated ? Native.FindWindowEx(video.Handle, IntPtr.Zero, "mpv", null) : IntPtr.Zero; }

        /// <summary>只拍 mpv 自己的窗口（被别的窗口挡住也一样），拍不到返回 null。</summary>
        Bitmap GrabPicture()
        {
            IntPtr m = MpvWindow();
            Native.RECT c;
            if (!playerRunning || !video.Visible || m == IntPtr.Zero || !Native.GetClientRect(m, out c) || c.Right < 2 || c.Bottom < 2) return null;
            var bmp = new Bitmap(c.Right, c.Bottom, System.Drawing.Imaging.PixelFormat.Format32bppRgb);
            bool ok;
            using (var g = Graphics.FromImage(bmp))
            {
                IntPtr dc = g.GetHdc();
                ok = Native.PrintWindow(m, dc, Native.PW_RENDERFULLCONTENT);
                g.ReleaseHdc(dc);
            }
            if (ok) return bmp;
            bmp.Dispose();
            return null;
        }

        void Hold()
        {
            if (!video.Visible || covered || dragging) return;      // 已经挖空了，留着的那帧还是最新的
            ReleaseHeld();
            held = GrabPicture();
        }

        void ReleaseHeld() { if (held != null) { held.Dispose(); held = null; } }

        /// <summary>给过渡动画用的截图：缩到不超过 max_width 的 JPEG，只在内存里。</summary>
        async Task<object> Snapshot(Dictionary<string, object> p)
        {
            int max = (int)Math.Max(64, Math.Min(1920, Json.Num(p, "max_width", 960)));
            // 隐藏后首次露出时 Redrawn 先遮住新画面，Hold 没有旧帧可留。
            // 并发到达的截图等这次显示收尾，最多等 60ms，余下的页面预算用于采集和编码。
            // 如果布局又隐藏了画面或切换了宿主，就让页面按原有方式降级，不跨片缓存截图。
            if ((layoutGap || (covered && held == null && video.Visible)) && !dragging && !closing && playerRunning)
            {
                var session = bridge == null ? null : bridge.Session;
                if (waitingForFrame == null) waitingForFrame = new TaskCompletionSource<bool>();
                var pending = waitingForFrame.Task;
                if (await Task.WhenAny(pending, Task.Delay(60)) != pending || !pending.Result ||
                    closing || !playerRunning || bridge == null || session != bridge.Session)
                    throw new AppError("NO_VIDEO", "现在没有画面");
            }
            Bitmap source = (covered || dragging) ? held : GrabPicture();
            if (source == null) throw new AppError("NO_VIDEO", "现在没有画面");
            Bitmap small;
            try
            {
                int w = Math.Min(max, source.Width), h = Math.Max(1, (int)Math.Round(source.Height * (double)w / source.Width));
                small = new Bitmap(w, h, System.Drawing.Imaging.PixelFormat.Format24bppRgb);
                using (var g = Graphics.FromImage(small))
                {
                    g.InterpolationMode = System.Drawing.Drawing2D.InterpolationMode.Bilinear;
                    g.PixelOffsetMode = System.Drawing.Drawing2D.PixelOffsetMode.Half;
                    g.DrawImage(source, new Rectangle(0, 0, w, h));
                }
            }
            finally { if (source != held) source.Dispose(); }
            if (Blank(small))
            {
                small.Dispose();
                throw new AppError("NO_VIDEO", "现在没有画面");
            }
            int width = small.Width, height = small.Height;
            string data = await Task.Run(delegate
            {
                using (small)
                using (var mem = new MemoryStream())
                {
                    var args = new System.Drawing.Imaging.EncoderParameters(1);
                    args.Param[0] = new System.Drawing.Imaging.EncoderParameter(System.Drawing.Imaging.Encoder.Quality, 80L);
                    small.Save(mem, Jpeg, args);
                    return Convert.ToBase64String(mem.ToArray());
                }
            });
            return Json.Obj("url", "data:image/jpeg;base64," + data, "width", width, "height", height);
        }

        static readonly System.Drawing.Imaging.ImageCodecInfo Jpeg =
            Array.Find(System.Drawing.Imaging.ImageCodecInfo.GetImageEncoders(), c => c.MimeType == "image/jpeg");

        /// <summary>整张一个颜色（纯音频的黑窗口、还没出画面）就当没有画面，页面改用淡入淡出。</summary>
        static bool Blank(Bitmap b)
        {
            Color first = b.GetPixel(0, 0);
            for (int j = 0; j < 9; j++)
                for (int i = 0; i < 9; i++)
                {
                    Color c = b.GetPixel(b.Width * (2 * i + 1) / 18, b.Height * (2 * j + 1) / 18);
                    if (Math.Abs(c.R - first.R) + Math.Abs(c.G - first.G) + Math.Abs(c.B - first.B) > 24) return false;
                }
            return true;
        }

        // ------------------------------------------------------------ 拖到画面上
        // 画面是 mpv 的窗口，网页本来收不到拖到画面上的文件。拖进来时把画面整块挖空，
        // 之后的拖放就落到底下的网页上，页面照常显示「立即播放 | 加入片单」，松手后走 window.drop。
        void StartDrag()
        {
            if (dragging) return;
            Hold();
            dragging = true;
            ApplyRegion();
            dragWatch.Start();
            Send("window.drag", Json.Obj("active", true));
        }

        /// <summary>松开了鼠标，或者拖出了窗口：恢复画面。</summary>
        void WatchDrag()
        {
            bool pressed = (Native.GetAsyncKeyState(0x01) & 0x8000) != 0 || (Native.GetAsyncKeyState(0x02) & 0x8000) != 0;
            if (!Bounds.Contains(Cursor.Position)) { EndDrag(); return; }
            if (pressed) { releasedAt = DateTime.MinValue; return; }
            // 松手后网页的 drop 还要绕一圈才到这里（收到 window.drop 会马上收尾）。先等一会儿再恢复画面，
            // 免得拖放分区在松手那一瞬间先消失，页面按错了左右半边。
            if (releasedAt == DateTime.MinValue) releasedAt = DateTime.UtcNow;
            else if ((DateTime.UtcNow - releasedAt).TotalMilliseconds >= 400) EndDrag();
        }
        DateTime releasedAt = DateTime.MinValue;

        void EndDrag()
        {
            if (!dragging) return;
            dragging = false;
            releasedAt = DateTime.MinValue;
            dragWatch.Stop();
            ApplyRegion();
            Send("window.drag", Json.Obj("active", false));
        }

        async void OnSurfaceDrop(string[] files, bool play)
        {
            EndDrag();
            try
            {
                var result = Json.Dict(await DropFiles(files, Json.Obj("mode", play ? "play" : "queue")));
                if (Json.Bool(result, "audio"))
                    Send("ui.toast", Json.Obj("level", "info", "text", "已加载本地音轨，只有你能听到"));
                if (Json.Bool(result, "folder") || Json.Bool(result, "playlist"))
                {
                    string text = "我的片单新增 " + result["added"] + " 个视频";
                    if (Json.Num(result, "duplicates", 0) > 0) text += "，跳过 " + result["duplicates"] + " 个重复项";
                    Send("ui.toast", Json.Obj("level", "info", "text", text));
                }
            }
            catch (Exception x)
            {
                Log.Write("drop: " + x.GetType().Name);
                Send("ui.toast", Json.Obj("level", "error", "text", x is AppError || x is BridgeFailure ? x.Message : "打不开拖进来的文件"));
            }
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
            if ((holes == null || holes.Length == 0) && barSeen[0] == 0 && barSeen[1] == 0)
            {
                if (cut) { Native.SetWindowRgn(video.Handle, IntPtr.Zero, true); cut = false; }
                return;
            }
            IntPtr all = Native.CreateRectRgn(0, 0, r.Width, r.Height);
            for (int i = 0; i < 2; i++)
            {
                Rectangle bar = BarNow(i);
                if (bar.Width < 1 || bar.Height < 1) continue;
                IntPtr one = Native.CreateRectRgn(bar.Left - r.X, bar.Top - r.Y, bar.Right - r.X, bar.Bottom - r.Y);
                Native.CombineRgn(all, all, one, Native.RGN_DIFF);
                Native.DeleteObject(one);
            }
            for (int i = 0; holes != null && i < Math.Min(holes.Length, 16); i++)
            {
                if (BarOf(holes[i]) >= 0) continue;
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
            if (compact && (what == "fullscreen" || what == "wide" || what == "pip")) return;
            if (what == "fullscreen")
            {
                if (pip) SetPip(false);
                else SetFullscreen(!fullscreen);
            }
            else if (what == "escape")
            {
                if (pip) SetPip(false);
                else if (fullscreen) SetFullscreen(false);
                else if (wide && !settings.Dual) SetWide(false);        // 双窗口时这是用户的固定设置，Esc 不动它
            }
            else if (what == "pip") SetPip(!pip);
            else if (what == "wide")
            {
                if (!pip && !(settings.Dual && fullscreen)) SetWide(!wide);
            }
            else if (what == "close") Close();
            else
            {
                web.Focus();                    // 键盘一直归网页管，快捷键只有一处处理
                Send("window.key", Json.Obj("key", what));
            }
        }

        /// <summary>
        /// 画面铺满窗口，上下栏盖在画面上，不动鼠标就收起。单窗口时是临时的宽屏；
        /// 双窗口时放映窗默认就这样，用户选了固定上下栏就记住。
        /// </summary>
        void SetWide(bool on)
        {
            if (fullscreen) SetFullscreen(false);
            wide = on;
            TrackPointer();
            if (settings.Dual) SaveLayout();
            SendState();
        }

        /// <summary>画面上的鼠标动作。位置按画面宽高折成 0~1，网页按左右半边决定调亮度还是音量。</summary>
        void OnGesture(string kind, Point at, int step, Keys modifiers)
        {
            if (kind != "wheel" && kind != "up" && !kind.EndsWith("down")) web.Focus();       // 键盘一直归网页管。刚按下时先不动焦点，免得丢了鼠标捕获
            double w = Math.Max(1, video.Width), h = Math.Max(1, video.Height);
            var p = Json.Obj("kind", kind, "x", Math.Round(Math.Max(0, Math.Min(1, at.X / w)), 3),
                             "y", Math.Round(Math.Max(0, Math.Min(1, at.Y / h)), 3),
                             "shift", (modifiers & Keys.Shift) != 0, "ctrl", (modifiers & Keys.Control) != 0);
            if (kind == "wheel") p["step"] = step;
            Send("window.gesture", p);
        }

        // 面板与放映共用一个 HWND 和同一播放器。尺寸用逻辑像素，位置用工作区物理坐标。
        Size PanelSize96 { get { return new Size(360, panelHeight); } }

        Rectangle Anchored(Rectangle area, int right, int top, SizeF size96)
        {
            int w = Math.Min(area.Width, (int)Math.Round(size96.Width * Scale96));
            int h = Math.Min(area.Height, (int)Math.Round(size96.Height * Scale96));
            return new Rectangle(Math.Max(area.Left, Math.Min(area.Right, right) - w),
                                 Math.Max(area.Top, Math.Min(area.Bottom - h, top)), w, h);
        }

        void PanelFrame(bool on)
        {
            FormBorderStyle = on ? FormBorderStyle.None : FormBorderStyle.Sizable;
            Native.SetTop(this, on && panelPinned);
            int corners = on ? 2 : 0; // DWMWCP_ROUND，旧系统忽略
            Native.DwmSetWindowAttribute(Handle, 33, ref corners, sizeof(int));
            // 无边框面板底下留一条窄边，鼠标放上去可以拖高度（网页盖住的地方收不到 WM_NCHITTEST）
            Padding = on ? new Padding(0, 0, 0, Grip) : Padding.Empty;
        }

        const int HTCLIENT = 1, HTTOP = 12, HTBOTTOM = 15;
        const int WM_NCHITTEST = 0x0084, WM_ENTERSIZEMOVE = 0x0231, WM_EXITSIZEMOVE = 0x0232;
        int Grip { get { return Math.Max(3, (int)Math.Round(4 * Scale96)); } }

        /// <summary>页面上按住的拖动区交给系统：HTCAPTION 移动窗口，HTTOP/HTBOTTOM 拖边框。</summary>
        void GrabFrame(int hit)
        {
            if ((Native.GetAsyncKeyState(1) & 0x8000) == 0) return;
            var pt = Cursor.Position;
            Native.ReleaseCapture();
            Native.PostMessage(Handle, 0x00A1 /* WM_NCLBUTTONDOWN */, (IntPtr)hit, (IntPtr)((pt.Y << 16) | (pt.X & 65535)));
        }

        bool dpiChangedDuringMove;
        void OnEnterSizeMove()
        {
            dpiChangedDuringMove = false;
            sizing = true;
            sizeAtEnter = Size;
            why = "用户拖动";
        }

        /// <summary>用户拖完边框：面板记高度，播放器记大小，存进 window.json。只挪位置不算。</summary>
        void LogSize(string reason)
        {
            if (Size == loggedSize || !IsHandleCreated || closing) return;
            Log.Write(string.Format("window {0}: {1}x{2} -> {3}x{4} ({5})", reason, loggedSize.Width, loggedSize.Height,
                                    Width, Height, compact ? "面板" : pip ? "画中画" : fullscreen ? "全屏" : "播放器"));
            loggedSize = Size;
        }

        void OnExitSizeMove()
        {
            sizing = false;
            LogSize("用户拖动");
            why = null;
            if (panel != null && playerShown && WindowState == FormWindowState.Normal && Visible && !fullscreen && !pip)
            {
                if (dockSide == "none") detachedAt = Location;
                if (Size == sizeAtEnter || dpiChangedDuringMove) SaveLayout();
            }
            if (dpiChangedDuringMove || Size == sizeAtEnter || WindowState != FormWindowState.Normal || fullscreen || pip || closing) return;
            if (compact)
            {
                panelHeight = (int)Math.Round(Height / Scale96);
                panelHeightByUser = true;
            }
            else playerSize96 = new SizeF((float)(Width / Scale96), (float)(Height / Scale96));
            SaveLayout();
            SendState();
        }

        string LayoutFile { get { return Path.Combine(settings.Data, "window.json"); } }
        Dictionary<string, object> lastLayout;
        bool layoutWarning;

        void LoadLayout()
        {
            try
            {
                bool damaged;
                var d = WindowLayout.Read(LayoutFile, out damaged);
                if (damaged) Log.Write("window.json: 无法识别旧布局，暂用默认大小");
                double w = Json.Num(d, "player_w", 0), h = Json.Num(d, "player_h", 0);
                if (w >= 720 && h >= 480 && w <= 20000 && h <= 20000) playerSize96 = new SizeF((float)w, (float)h);
                double ph = Json.Num(d, "panel_h", 0);
                if (ph >= 360 && ph <= 10000)
                {
                    panelHeight = (int)ph;
                    panelHeightByUser = true;
                }
                if (settings.Dual) LoadDualLayout(d);
                // Keep automated and damaged-profile launches offline.
                updates.Start(!settings.Debug && !damaged &&
                    (!d.ContainsKey("check_updates") || Json.Bool(d, "check_updates")), true);
            }
            catch (Exception x) { Log.Write("window.json load: " + x.GetType().Name); }
            lastLayout = LocalLayout();
        }

        Dictionary<string, object> LocalLayout()
        {
            var d = Json.Obj("player_w", Math.Round(playerSize96.Width, 2), "player_h", Math.Round(playerSize96.Height, 2),
                             "panel_h", panelHeightByUser ? panelHeight : 0);
            SaveDualLayout(d);
            return d;
        }

        bool SaveLayout(bool reset = false)
        {
            try
            {
                var local = LocalLayout();
                WindowLayout.Save(LayoutFile, lastLayout, local, reset);
                lastLayout = local;
                layoutWarning = false;
                Log.Write(string.Format("layout saved: player {0}x{1}, panel {2}",
                          local["player_w"], local["player_h"], local["panel_h"]));
                return true;
            }
            catch (Exception x)
            {
                Log.Write("window.json save: " + x.GetType().Name);
                if (!layoutWarning && !reset)
                    Send("ui.toast", Json.Obj("level", "warn", "text", "本次布局未保存，请检查文件占用、版本和写入权限。"));
                layoutWarning = true;
                return false;
            }
        }

        void ResetWindowSize()
        {
            panelHeightByUser = false;
            panelHeight = DefaultPanelHeight;
            playerSize96 = new SizeF(1280, 800);
            if (panel != null && (!playerShown || dockSide == "none")) FitPanel();
            if (Visible && WindowState == FormWindowState.Normal && !fullscreen && !pip)
            {
                var area = Screen.FromHandle(Handle).WorkingArea;
                if (panel == null)
                    Bounds = Anchored(area, Right, Top, compact ? PanelSize96 : playerSize96);
                else if (playerShown)
                {
                    dualPlacing = true;
                    try
                    {
                        var size = WindowPlacement.Pixels(playerSize96, Scale96);
                        Bounds = WindowPlacement.Player(area, panel.Bounds, size, dockSide, Location);
                    }
                    finally { dualPlacing = false; }
                    SnapPlayerToPanel();
                }
            }
            bool saved = SaveLayout(true);
            SendState();
            if (!saved) throw new AppError("STORAGE_ERROR", "已恢复本次窗口尺寸，但未能保存。请检查文件占用、版本和写入权限。");
        }

        void SetCompact(bool on, bool resizePanel = false)
        {
            pendingCompact = null;
            if (closing || (compact == on && !resizePanel)) return;
            if (WindowState == FormWindowState.Minimized)
            {
                pendingCompact = on; // 后台开播不能把用户的最小化窗口抢回来
                return;
            }
            if (pip) SetPip(false);
            if (fullscreen) SetFullscreen(false);
            var size = PanelSize96;
            if (on && compact)
            {
                Bounds = Anchored(Screen.FromHandle(Handle).WorkingArea, Right, Top, size);
                return;
            }
            changingMode = true;
            if (on)
            {
                playerMaximized = WindowState == FormWindowState.Maximized;
                playerWide = playerMaximized ? normalWide : wide;
            }
            WindowState = FormWindowState.Normal;
            wide = normalWide = false;
            var old = Bounds;
            var area = Screen.FromHandle(Handle).WorkingArea;
            if (on)
            {
                // 收起时不再记当前大小：贴边被挤小、换屏缩放过的尺寸都不该变成下次展开的大小。
                // 播放器大小只在用户拖边框松手时记（OnExitSizeMove）。
                // 靠左或靠下展开时可能被工作区推开，收回时仍回到原面板位置。
                if (old.Location == playerAfter.Location && old.Right == playerAfter.Right && !panelBefore.IsEmpty)
                    old = panelBefore;
            }
            else panelBefore = old;
            compact = on;
            PanelFrame(on);
            Bounds = Anchored(area, old.Right, old.Top, on ? size : playerSize96);
            if (!on)
            {
                playerAfter = Bounds;
                normalWide = playerWide;
                wide = playerMaximized || playerWide;
                if (playerMaximized) WindowState = FormWindowState.Maximized;
            }
            changingMode = false;
            TrackPointer();
            SendState();
        }

        void SetPip(bool on)
        {
            if (pip == on) return;
            string was = why;
            why = why ?? (on ? "进入画中画" : "退出画中画");
            try { SetPipNow(on); }
            finally { why = was; }
        }

        void SetPipNow(bool on)
        {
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
                Native.SetTop(this, true);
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
            string was = why;
            why = why ?? (on ? "进入全屏" : "退出全屏");
            try { SetFullscreenNow(on); }
            finally { why = was; }
        }

        void SetFullscreenNow(bool on)
        {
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

        // 与 window.track 同一坐标系，按整个客户区计算。放映厅座位和挖孔也在窗口内，
        // 不能用随上下栏显隐而变化的 mpv 画面尺寸。小窗按比例限宽，四角允许命中两条边。
        internal static Dictionary<string, object> PointerPayload(Point at, Size size, double scale, bool active)
        {
            bool inside = new Rectangle(Point.Empty, size).Contains(at);
            bool on = inside && active;
            double side = Math.Min(56 * scale, size.Width * .2);
            return Json.Obj("active", on, "inside", inside,
                "x", inside ? (object)Math.Round(at.X / (double)size.Width, 5) : null,
                "y", inside ? (object)Math.Round(at.Y / (double)size.Height, 5) : null,
                "top", on && at.Y < Math.Min(56 * scale, size.Height * .2),
                "bottom", on && at.Y >= size.Height - Math.Min(96 * scale, size.Height * .25),
                "left", on && at.X < side, "right", on && at.X >= size.Width - side);
        }

        bool PollPointer { get { return fullscreen || pip || wide || WindowState == FormWindowState.Maximized; } }

        void TrackPointer()
        {
            bool present = Visible && WindowState != FormWindowState.Minimized;
            guard.Enabled = present && video.Visible;
            if (!present) ClearPointer();
            pointer.Enabled = present && (PollPointer || pointerInside);
            if (!pointerInside) Native.GetCursorPos(out lastPointer);
        }

        void ClearPointer()
        {
            if (!PollPointer) pointer.Stop();
            if (!pointerInside) return;
            pointerInside = pointerActive = false;
            Send("window.pointer", PointerPayload(new Point(-1, -1), ClientSize, 1, false));
        }

        void WatchPointer()
        {
            Native.POINT p;
            if (closing) return;
            if (Native.GetCursorPos(out p)) SamplePointer(p);
            else ClearPointer();
        }

        void SamplePointer(Native.POINT p)
        {
            bool moved = p.X != lastPointer.X || p.Y != lastPointer.Y;
            lastPointer = p;
            if (!moved && !pointerInside) return;
            Rectangle frame = RectangleToScreen(ClientRectangle);
            if (!frame.Contains(p.X, p.Y) || Native.GetAncestor(Native.WindowFromPoint(p), 2 /* GA_ROOT */) != Handle)
            {
                ClearPointer();       // 移出、面板遮住、鼠标被捕获后拖到窗外
                return;
            }
            int now = Environment.TickCount;
            if (moved) pointerMovedAt = now;
            bool active = moved || (pointerActive && unchecked((uint)(now - pointerMovedAt)) < 2500);
            // 切换画中画、跨屏或调整窗体后，即使鼠标没动也要重算位置，但不续期。
            if (!moved && active == pointerActive && frame == pointerFrame) return;
            pointerFrame = frame;
            pointerInside = true;
            if (!pointer.Enabled) pointer.Start();
            pointerActive = active;
            var at = new Point(p.X - frame.X, p.Y - frame.Y);
            Send("window.pointer", PointerPayload(at, frame.Size, Scale96, active));
        }

        bool changingMode;
        FormWindowState shown;
        protected override void OnSizeChanged(EventArgs e)
        {
            base.OnSizeChanged(e);
            // 每次窗口尺寸变化都记原因；用户拖边框的过程不记，松手时记一次。没人说原因的多半是系统（贴靠、换屏）
            if (!sizing) LogSize(why ?? (WindowState == shown ? "系统" : WindowState == FormWindowState.Maximized ? "最大化"
                                         : WindowState == FormWindowState.Minimized ? "最小化" : "还原"));
            if (WindowState == shown) return;
            if (!pip && !fullscreen && !changingMode && !settings.Dual)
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
            WatchHall();
            if (pendingCompact.HasValue && shown != FormWindowState.Minimized && !closing)
                BeginInvoke(new Action(delegate { if (pendingCompact.HasValue) SetCompact(pendingCompact.Value, compact); }));
            if (!changingMode && !closing && IsHandleCreated && pointer != null) { TrackPointer(); SendState(); }
        }

        protected override void OnLocationChanged(EventArgs e)
        {
            base.OnLocationChanged(e);
            if (settings.Dual) DockPanel();
        }

        protected override void OnResize(EventArgs e)
        {
            base.OnResize(e);
            if (settings.Dual) DockPanel();
        }

        protected override void WndProc(ref Message m)
        {
            if (m.Msg == Native.WM_DPICHANGED && ignoreDpi) return;     // 我们自己按目标屏幕的缩放算好了位置，不要再缩放一次
            if (m.Msg == 0x0112 /* WM_SYSCOMMAND */ && settings.Dual && panel != null && !panelHidden && ((int)m.WParam & 0xFFF0) == 0xF020 /* SC_MINIMIZE */)
            {
                panel.WindowState = FormWindowState.Minimized;              // 两个窗口一起进任务栏，放映窗不单独缩成小条
                return;
            }
            if (m.Msg == Native.WM_DPICHANGED && !fullscreen)
            {
                if (sizing) dpiChangedDuringMove = true;
                var r = (Native.RECT)Marshal.PtrToStructure(m.LParam, typeof(Native.RECT));
                string was = why;
                why = "换屏缩放 " + ((int)m.WParam & 0xFFFF) + " dpi";
                if (compact) Padding = new Padding(0, 0, 0, Grip);
                Bounds = Rectangle.FromLTRB(r.Left, r.Top, r.Right, r.Bottom);
                why = was;
                RefreshSeamAfterDpiChange();
                return;
            }
            if (m.Msg == WM_ENTERSIZEMOVE) OnEnterSizeMove();
            if (m.Msg == WM_EXITSIZEMOVE) OnExitSizeMove();
            if (m.Msg == WM_NCHITTEST && compact && !fullscreen && !pip && WindowState == FormWindowState.Normal)
            {
                base.WndProc(ref m);
                if ((int)m.Result == HTCLIENT)
                {
                    int lp = (int)(long)m.LParam;
                    var pt = PointToClient(new Point((short)(lp & 0xFFFF), (short)((lp >> 16) & 0xFFFF)));
                    if (pt.Y >= ClientSize.Height - Grip) m.Result = (IntPtr)HTBOTTOM;
                }
                return;
            }
            if (m.Msg == Native.WM_GETMINMAXINFO && IsHandleCreated)
            {
                base.WndProc(ref m);
                var i = (Native.MINMAXINFO)Marshal.PtrToStructure(m.LParam, typeof(Native.MINMAXINFO));
                var work = Screen.FromHandle(Handle).WorkingArea;
                int reserve = panel == null || panelHidden || dockSide == "none" || pip || fullscreen ? 0 : panel.Width;
                i.MinTrack.X = Math.Min((int)((pip || compact ? 300 : 720) * Scale96), Math.Max(1, work.Width - reserve));
                i.MinTrack.Y = Math.Min((int)((pip ? 192 : compact ? 360 : 480) * Scale96), work.Height);
                LimitMaximized(ref i);
                Marshal.StructureToPtr(i, m.LParam, false);
                return;
            }
            base.WndProc(ref m);
        }

        // ============================================================== 退出
        bool quitRequested;
        internal void QuitApplication()
        {
            quitRequested = true;
            Close();
        }

        protected override async void OnFormClosing(FormClosingEventArgs e)
        {
            Log.Write("closing: " + e.CloseReason + " requested=" + quitRequested + " shown=" + playerShown);
            base.OnFormClosing(e);
            if (closed) return;
            e.Cancel = true;                    // 先让 mpv 自己退干净，再真的关
            if (closing) return;
            // WinForms 将直接收到的 WM_CLOSE 归为 TaskManagerClosing，标题栏的 SC_CLOSE 则是 UserClosing。
            bool playerClose = settings.Dual && panel != null &&
                (e.CloseReason == CloseReason.UserClosing || e.CloseReason == CloseReason.TaskManagerClosing);
            // 单窗口的主窗也接受系统直接发来的退出请求。只拦截播放时用户点的 × / Alt+F4。
            bool combinedClose = !settings.Dual && !compact && e.CloseReason == CloseReason.UserClosing &&
                bridge != null && bridge.Ready && File.Exists(Path.Combine(settings.Ui, "client.js"));
            if (!quitRequested && (playerClose || combinedClose))
            {
                // 放映窗的 × 和 Alt+F4 只结束本人的同看。普通收起仍允许后台播放。
                if (playerClose && !playerShown) return;
                ReleaseHeld();
                if (playerClose) SetPlayerShown(false);
                Send("window.player_closed", Json.Obj());
                if (bridge != null && bridge.Ready)
                    try { await bridge.Request("control.pause", Json.Obj("scope", "personal")); }
                    catch (Exception x) { Log.Write("close player: " + x.GetType().Name); }
                return;
            }
            closing = true;
            components.Dispose();
            updates.Dispose();
            Hide();
            if (panel != null) panel.Hide();
            pointer.Dispose();
            guard.Dispose();
            dragWatch.Dispose();
            ReleaseHeld();
            if (hallIdle != null) hallIdle.Dispose();
            CloseHall();
            if (bridge != null) bridge.Drop();
            if (player != null)
                try { await player.Stop(); }
                catch (Exception x) { Log.Write("stop: " + x); }
            closed = true;
            if (panel != null)
            {
                Owner = null;
                panel.Shutdown();
            }
            web.Dispose();
            Close();
        }
    }
}
