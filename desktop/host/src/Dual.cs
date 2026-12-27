// Test14 双窗口：放映窗（MainWindow，role=player）和面板窗（PanelWindow，role=panel）。
// 在 desktop.json 里写 "windows": "dual" 才启用，默认仍是一个窗口。
// 两个窗口共用一个浏览器环境、一条本机桥连接和同一个 mpv。任务栏按钮归面板窗，放映窗挂在它名下：
// 面板最小化时放映窗跟着隐藏，放映窗永远在面板上面，不单独占任务栏和 Alt+Tab。
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.WinForms;

namespace Yiqikan
{
    class PanelWindow : Form
    {
        public readonly WebView2 Web = new WebView2();
        readonly MainWindow main;
        bool allowClose, wasMinimized;
        Size sizeAtEnter;
        bool dpiChangedDuringMove;

        public Action Moved, Resized, Restored, MoveStarted, MoveEnded;
        public Func<bool> CanResize;
        public bool Moving;             // 用户正在拖面板（系统的移动循环里）

        public PanelWindow(MainWindow main, string title, Icon icon)
        {
            this.main = main;
            Text = title;
            if (icon != null) Icon = icon;
            BackColor = MainWindow.Dark;
            AutoScaleMode = AutoScaleMode.None;
            StartPosition = FormStartPosition.Manual;
            FormBorderStyle = FormBorderStyle.None;
            Web.Dock = DockStyle.Fill;
            Web.DefaultBackgroundColor = MainWindow.Dark;
            Controls.Add(Web);
        }

        /// <summary>垫在网页下面的底色，窗口变大、网页还没画到时露出来的就是它。只认 rgb(r, g, b)。</summary>
        public void Backdrop(string css)
        {
            var m = Regex.Match(css ?? "", @"^rgb\((\d{1,3}), (\d{1,3}), (\d{1,3})\)$");
            if (!m.Success) return;
            Func<int, int> part = i => Math.Min(255, int.Parse(m.Groups[i].Value));
            var color = Color.FromArgb(part(1), part(2), part(3));
            if (BackColor != color) BackColor = Web.DefaultBackgroundColor = color;
        }

        public double Scale96 { get { return Native.GetDpiForWindow(Handle) / 96.0; } }
        int Grip { get { return Math.Max(3, (int)Math.Round(4 * Scale96)); } }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            int on = 1, corners = 2;
            Native.DwmSetWindowAttribute(Handle, 20, ref on, sizeof(int));         // 深色
            Native.DwmSetWindowAttribute(Handle, 33, ref corners, sizeof(int));    // 圆角
            Padding = new Padding(0, 0, 0, Grip);
        }

        /// <summary>页面上按住的地方交给系统：2 移动窗口，12/15 拖上/下边框。</summary>
        public void Grab(int hit)
        {
            if ((Native.GetAsyncKeyState(1) & 0x8000) == 0) return;
            var pt = Cursor.Position;
            Native.ReleaseCapture();
            Native.PostMessage(Handle, 0x00A1, (IntPtr)hit, (IntPtr)((pt.Y << 16) | (pt.X & 65535)));
        }

        protected override void OnLocationChanged(EventArgs e)
        {
            base.OnLocationChanged(e);
            if (Moved != null) Moved();
        }

        protected override void OnResize(EventArgs e)
        {
            base.OnResize(e);
            bool minimized = WindowState == FormWindowState.Minimized;
            if (wasMinimized && !minimized && Restored != null) Restored();
            wasMinimized = minimized;
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            base.OnFormClosing(e);
            if (allowClose) return;
            e.Cancel = true;            // 关面板就是退出程序，由放映窗负责收尾（先让 mpv 退干净）
            main.QuitApplication();
        }

        public void Shutdown()
        {
            allowClose = true;
            Web.Dispose();
            Close();
        }

        protected override void WndProc(ref Message m)
        {
            const int WM_NCHITTEST = 0x0084, HTCLIENT = 1, HTBOTTOM = 15;
            if (m.Msg == WM_NCHITTEST && WindowState == FormWindowState.Normal && (CanResize == null || CanResize()))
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
            if (m.Msg == 0x0231)                                                      // WM_ENTERSIZEMOVE
            {
                dpiChangedDuringMove = false;
                sizeAtEnter = Size;
                Moving = true;
                if (MoveStarted != null) MoveStarted();
            }
            if (m.Msg == 0x0232)                                                      // WM_EXITSIZEMOVE
            {
                Moving = false;
                if (!dpiChangedDuringMove && Size.Height != sizeAtEnter.Height && Resized != null) Resized();
                else if (MoveEnded != null) MoveEnded();
            }
            if (m.Msg == Native.WM_DPICHANGED)
            {
                if (Moving) dpiChangedDuringMove = true;
                var r = (Native.RECT)Marshal.PtrToStructure(m.LParam, typeof(Native.RECT));
                Padding = new Padding(0, 0, 0, Grip);
                Bounds = Rectangle.FromLTRB(r.Left, r.Top, r.Right, r.Bottom);
                main.RefreshSeamAfterDpiChange();
                return;
            }
            if (m.Msg == Native.WM_GETMINMAXINFO && IsHandleCreated)
            {
                base.WndProc(ref m);
                var i = (Native.MINMAXINFO)Marshal.PtrToStructure(m.LParam, typeof(Native.MINMAXINFO));
                var work = Screen.FromHandle(Handle).WorkingArea;
                i.MinTrack.X = Math.Min(work.Width, (int)(300 * Scale96));
                i.MinTrack.Y = Math.Min(work.Height, (int)(360 * Scale96));
                Marshal.StructureToPtr(i, m.LParam, false);
                return;
            }
            base.WndProc(ref m);
        }
    }

    /// <summary>拖面板靠近放映窗时，在要挂上去的位置显示的半透明预览。不抢焦点，鼠标穿透。</summary>
    class DockPreview : Form
    {
        public DockPreview()
        {
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            StartPosition = FormStartPosition.Manual;
            BackColor = Color.FromArgb(217, 107, 56);
            Opacity = 0.35;
            TopMost = true;
        }

        protected override bool ShowWithoutActivation { get { return true; } }

        protected override CreateParams CreateParams
        {
            get
            {
                var cp = base.CreateParams;
                cp.ExStyle |= 0x08000000 /* NOACTIVATE */ | 0x80 /* TOOLWINDOW */ | 0x20 /* TRANSPARENT */;
                return cp;
            }
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            int corners = 2;
            Native.DwmSetWindowAttribute(Handle, 33, ref corners, sizeof(int));
        }
    }

    partial class MainWindow
    {
        PanelWindow panel;
        DockPreview preview;
        string previewSide;             // 松手就挂到这一边
        Point panelDragFrom;
        Point? savedPanelAt;            // window.json 里记的面板位置
        string dockSide = "right";      // right / left / none（分离）
        bool playerShown;               // 放映窗现在该不该露出来
        bool dualPlacing;               // 我们自己在摆窗口，别互相跟随
        bool ignoreDpi;                 // 按目标屏幕缩放算好了位置，不要再缩放一次
        bool showWhenRestored;          // 面板最小化期间开播：不抢回来，还原时再露
        Point? detachedAt;              // 分离时放映窗自己的位置
        bool panelHidden;               // 放映窗上点了「收起侧边栏」：面板藏起来，放映窗临时自己占任务栏和 Alt+Tab
        Native.ITaskbarList taskbar;

        protected override CreateParams CreateParams
        {
            get
            {
                var cp = base.CreateParams;
                if (panelHidden) cp.ExStyle |= 0x40000;    // WS_EX_APPWINDOW
                return cp;
            }
        }

        /// <summary>收起或展开面板窗。只在放映窗露出来时能收起：两个窗口不能同时看不见。</summary>
        void SetPanelHidden(bool hide, bool instant = false)
        {
            if (panel == null || closing) return;
            if (hide && (!playerShown || !Visible || panel.WindowState == FormWindowState.Minimized)) return;
            if (hide == panelHidden) return;
            panelHidden = hide;
            bool active = Form.ActiveForm == this;
            ShowPreview(null);
            if (taskbar == null)
                try { taskbar = (Native.ITaskbarList)new Native.TaskbarList(); taskbar.HrInit(); }
                catch (Exception x) { Log.Write("taskbar: " + x.GetType().Name); taskbar = null; }
            UpdateStyles();
            if (hide)
            {
                if (taskbar != null) taskbar.AddTab(Handle);      // 先给放映窗按钮再藏面板，任务栏上不会空一下
                TuckPanel(true, instant);
            }
            else
            {
                TuckPanel(false, instant);
                if (taskbar != null) taskbar.DeleteTab(Handle);
            }
            RefitMaximized(hide ? "收起面板" : "展开面板");
            if (active && Visible && WindowState != FormWindowState.Minimized) Activate();     // 用户在放映窗上点的，焦点留在放映窗
            Log.Write("panel window " + (hide ? "hidden" : "shown"));
            SendState();
        }

        int tucking;                    // 侧栏每次开始新的过渡加一，旧的自动作废
        bool panelGliding;
        Point? playerHome;              // 展开侧栏时放映窗让了位，收起后回到这里
        Point playerPlaced;

        /// <summary>
        /// 收起、展开侧栏。面板本来就在放映窗下面一层，横着挪一个身位就像抽屉收进去。
        /// 屏幕边上放不下时放映窗会让位，收起后回到原处；用户中途自己挪过就不再动它。
        /// </summary>
        async void TuckPanel(bool hide, bool instant)
        {
            int mine = ++tucking;
            bool wasOut = panel.Visible;
            var start = Location;
            var panelStart = panel.Left;
            panelGliding = false;
            Point goal = start;
            if (hide)
            {
                if (playerHome.HasValue && start == playerPlaced && WindowState == FormWindowState.Normal) goal = playerHome.Value;
                playerHome = null;
            }
            else
            {
                var size = Size;
                DockPanel();
                SnapPlayerToPanel();
                goal = Location;
                playerHome = goal != start && Size == size ? start : (Point?)null;
                playerPlaced = goal;
                if (Size != size) start = goal;
            }
            var seen = VisibleBounds();
            seen.Offset(goal.X - Left, goal.Y - Top);
            int outside = dockSide == "left" ? seen.Left - panel.Width : seen.Right;
            int under = dockSide == "left" ? seen.Left : seen.Right - panel.Width;
            int to = hide ? under : outside;
            int from = wasOut ? panelStart : under + start.X - goal.X;
            bool glide = !instant && Native.Animations() && dockSide != "none" && WindowState == FormWindowState.Normal &&
                !fullscreen && !pip && Visible && panel.WindowState == FormWindowState.Normal;
            if (glide)
            {
                panelGliding = true;
                Action<double> place = k =>
                {
                    dualPlacing = true;
                    try
                    {
                        if (start != goal) Location = new Point(Ease(start.X, goal.X, k), Ease(start.Y, goal.Y, k));
                        panel.Location = new Point(Ease(from, to, k), Ease(seen.Top + start.Y - goal.Y, seen.Top, k));
                    }
                    finally { dualPlacing = false; }
                };
                place(0);
                if (!hide) panel.Show();
                double ms = hide ? 200 : 260;
                var clock = Stopwatch.StartNew();
                for (double elapsed = 0; elapsed < ms; elapsed = Math.Min(elapsed + 32, clock.Elapsed.TotalMilliseconds))
                {
                    double left = 1 - elapsed / ms;
                    place(1 - left * left * left);
                    await GlideFrame();
                    if (mine != tucking || closing) return;
                }
                place(1);
                panelGliding = false;
            }
            else if (hide && goal != start) Location = goal;
            if (hide) panel.Hide();
            else { panel.Show(); DockPanel(); }
        }

        static int Ease(int from, int to, double k) { return (int)Math.Round(from + (to - from) * k); }

        void RefitMaximized(string reason)
        {
            if (!playerShown || WindowState != FormWindowState.Maximized || pip || fullscreen) return;
            changingMode = true;
            why = reason;
            try { WindowState = FormWindowState.Normal; WindowState = FormWindowState.Maximized; }
            finally { changingMode = false; why = null; }
        }

        void StartDual(Rectangle area)
        {
            panel = new PanelWindow(this, settings.Title, Icon);
            var work = WorkAt(ref savedPanelAt, area);
            panel.Location = work.Location;   // Set the monitor before reading its actual DPI.
            double scale = panel.Scale96;
            int gap = (int)(24 * scale);
            var size = WindowPlacement.Pixels(PanelSize96, scale);
            var anchor = savedPanelAt ?? new Point(work.Right - gap - size.Width, work.Top + gap);
            panel.Bounds = WindowPlacement.Fit(work, anchor, size);
            panel.Moved = PanelMoved;
            panel.MoveStarted = delegate { panelDragFrom = panel.Location; };
            panel.MoveEnded = PanelMoveEnded;
            panel.Resized = PanelResized;
            panel.Restored = delegate { if (showWhenRestored) { showWhenRestored = false; SetPlayerShown(playerShown, true); } };
            panel.CanResize = delegate { return !(playerShown && dockSide != "none"); };
            panel.Show();
            Owner = panel;
            // 空闲时只有面板。放映窗先在屏幕外出现一下（mpv 要一个窗口句柄），随即隐藏。
            Location = new Point(area.Left - 30000, area.Top - 30000);
            BeginInvoke(new Action(delegate { if (!playerShown && !closing) Hide(); }));
        }

        IWin32Window DialogOwner(bool fromPanel)
        {
            return panel != null && !panelHidden && (fromPanel || !Visible) ? (IWin32Window)panel : this;
        }

        /// <summary>双窗口时先过一遍窗口请求。返回 true 表示这里处理完了。</summary>
        bool DualRequest(string type, Dictionary<string, object> p, bool fromPanel, out object result)
        {
            result = null;
            switch (type)
            {
                case "window.state":
                    result = State(fromPanel);
                    return true;
                case "window.video":
                    return fromPanel;                       // 面板窗没有画面，它的布局不能把放映窗的画面藏掉
                case "window.snapshot":
                    if (fromPanel) throw new AppError("NO_VIDEO", "面板窗没有画面");
                    return false;
                case "window.compact":
                    // 只听面板页的：on=true 收起（隐藏放映窗），false 露出放映窗。放映窗页发的忽略。
                    if (fromPanel)
                    {
                        panel.Backdrop(Json.Str(p, "background"));
                        if (!panelHeightByUser) panelHeight = (int)Math.Max(360, Math.Min(700, Json.Num(p, "height", panelHeight)));
                        SetPlayerShown(!Json.Bool(p, "on"));
                    }
                    result = State(fromPanel);
                    return true;
                case "window.panel_dock":
                    string side = Json.Str(p, "side");
                    if (side != dockSide && (side == "right" || side == "left" || side == "none"))
                    {
                        if (side == "none" && playerShown)
                            detachedAt = WindowState == FormWindowState.Normal ? Location : RestoreBounds.Location;
                        dockSide = side;
                        Log.Write("panel dock: " + side);
                        if (playerShown && side != "none") SnapPlayerToPanel();
                        RefitMaximized("切换挂载位置");
                        SaveLayout();
                        SendState();
                    }
                    result = State(fromPanel);
                    return true;
                case "window.panel_move":
                    if (fromPanel) panel.Grab(2);
                    return true;
                case "window.panel_resize":
                    if (fromPanel && panel.CanResize()) panel.Grab(Json.Str(p, "edge") == "top" ? 12 : 15);
                    return true;
                case "window.panel_pin":
                    panelPinned = !panelPinned;
                    Native.SetTop(panel, panelPinned);
                    result = Json.Obj("pinned", panelPinned);
                    return true;
                case "window.panel_visible":
                    // 放映窗顶栏的「收起 / 展开侧边栏」。on 不给就是切换
                    object want = Json.Get(p, "on");
                    SetPanelHidden(want is bool ? !(bool)want : !panelHidden);
                    result = State(fromPanel);
                    return true;
                case "window.go":
                    // 在放映窗里选了面板的界面：让面板露面，再由面板页自己切过去。
                    string to = Json.Str(p, "to") ?? "";
                    if (!fromPanel && System.Text.RegularExpressions.Regex.IsMatch(to, "^[a-z]{2,16}$"))
                    {
                        if (fullscreen) SetFullscreen(false);
                        SetPanelHidden(false);
                        Send("window.go", Json.Obj("to", to));
                        panel.Activate();
                    }
                    result = State(fromPanel);
                    return true;
                case "window.minimize":
                    if (panelHidden) WindowState = FormWindowState.Minimized;
                    else panel.WindowState = FormWindowState.Minimized;
                    return true;
                case "window.pip":
                    if (playerShown) SetPip(Json.Bool(p, "on"));
                    result = State(fromPanel);
                    return true;
                case "window.fullscreen":
                    if (playerShown)
                    {
                        if (pip) SetPip(false);
                        object on = Json.Get(p, "on");
                        SetFullscreen(on is bool ? (bool)on : !fullscreen);
                    }
                    result = State(fromPanel);
                    return true;
                case "window.wide":
                    if (playerShown) SetWide(Json.Bool(p, "on"));
                    result = State(fromPanel);
                    return true;
            }
            return false;
        }

        // 合成器偶尔会一帧等上 80ms。两边的滑动共用一个在途信号，迟到时由定时器驱动，
        // 不堆积 DwmFlush 任务。每步最多前进 32ms，线程恢复时也不会一下跳到终点。
        Task glideFence;
        Task GlideFrame()
        {
            if (glideFence == null || glideFence.IsCompleted)
                glideFence = Task.Run(delegate { Native.DwmFlush(); });
            return Task.WhenAny(glideFence, Task.Delay(20));
        }

        Drawer drawer;                  // 过渡期间替放映窗露面的替身，平时没有
        int sliding;                    // 每次开始新的过渡加一，旧的自动作废
        Point? panelHome;               // 展开放映窗时面板让了位，收起后回到这里
        Point panelPlaced;
        Size glide;                     // 面板原位离让位后的位置有多远，过渡时按比例走

        /// <summary>隐身：窗口照常存在、排版、播放，只是不画到屏幕上。</summary>
        void Cloak(bool on)
        {
            int value = on ? 1 : 0;
            Native.DwmSetWindowAttribute(Handle, 13 /* DWMWA_CLOAK */, ref value, sizeof(int));
        }

        /// <summary>滑出或滑回放映窗，放完调用 done。系统关了动画或给不了画面时马上完成。</summary>
        async void SlidePlayer(bool open, Action done)
        {
            int mine = ++sliding;
            if (drawer == null && Native.Animations())
            {
                string side = WindowState == FormWindowState.Normal && !fullscreen ? dockSide : "none";
                drawer = Drawer.Cover(this, panel, VisibleBounds(), side, open ? 0 : 1);
                Native.DwmFlush();      // 替身先上屏，真窗口再隐身，中间不闪
            }
            double to = open ? 1 : 0;
            if (drawer != null)
            {
                Cloak(true);
                double from = drawer.Seen;
                double ms = (open ? 280 : 200) * Math.Abs(to - from);
                var clock = Stopwatch.StartNew();
                for (double elapsed = 0; elapsed < ms; elapsed = Math.Min(elapsed + 32, clock.Elapsed.TotalMilliseconds))
                {
                    double left = 1 - elapsed / ms;
                    double seen = to + (from - to) * left * left * left;
                    drawer.Slide(seen, GlidePanel(seen));
                    await GlideFrame();
                    if (mine != sliding || closing) return;
                }
                drawer.Slide(to, GlidePanel(to));
            }
            else GlidePanel(to);
            if (done != null) done();
            Cloak(false);
            if (drawer == null) return;
            Native.DwmFlush();
            drawer.Dispose();
            drawer = null;
        }

        /// <summary>放映窗露出 seen 这么多时，面板该走到哪。返回离让位后的位置还差多少。</summary>
        Size GlidePanel(double seen)
        {
            if (glide.IsEmpty) return glide;
            var rest = new Size((int)Math.Round(glide.Width * (1 - seen)), (int)Math.Round(glide.Height * (1 - seen)));
            if (panel.Moving) return rest;
            dualPlacing = true;
            try { panel.Location = panelPlaced + rest; }
            finally { dualPlacing = false; }
            return rest;
        }

        /// <summary>露出或隐藏放映窗。挂载时贴着面板出现，面板不动；放不下时两个一起往屏幕里挪。</summary>
        void SetPlayerShown(bool show, bool force = false)
        {
            if (closing || panel == null) return;
            if (settings.External) show = false;
            if (!force && show == playerShown && Visible == show) return;
            playerShown = show;
            if (panel.WindowState == FormWindowState.Minimized)
            {
                showWhenRestored = true;        // 后台开播不能把用户最小化的窗口抢回来
                SendState();
                return;
            }
            if (show && drawer != null)
            {
                SlidePlayer(true, null);        // 正在收起时又点了展开，窗口还在原处
                SendState();
                return;
            }
            if (show)
            {
                bool fresh = !Visible;
                var home = panel.Location;
                if (fresh) Cloak(true);         // 摆好位置再露面
                var area = Screen.FromHandle(panel.Handle).WorkingArea;
                dualPlacing = ignoreDpi = true;
                why = "露出放映窗";
                try
                {
                    if (dockSide == "none") area = WorkAt(ref detachedAt, area);
                    if (!Visible && Screen.FromHandle(Handle).WorkingArea != area)
                        Bounds = new Rectangle(area.Location, new Size(320, 240));
                    double k = dockSide == "none" ? Scale96 : panel.Scale96;
                    Bounds = WindowPlacement.Player(area, panel.Bounds,
                        WindowPlacement.Pixels(playerSize96, k), dockSide, detachedAt);
                    Show();
                    if (playerMaximized) WindowState = FormWindowState.Maximized;
                }
                finally { dualPlacing = ignoreDpi = false; why = null; }
                if (dockSide != "none" && WindowState == FormWindowState.Normal) SnapPlayerToPanel();
                DockPanel();
                TrackPointer();
                if (fresh)
                {
                    panelPlaced = panel.Location;
                    glide = dockSide == "none" ? Size.Empty : new Size(home.X - panelPlaced.X, home.Y - panelPlaced.Y);
                    panelHome = glide.IsEmpty ? (Point?)null : home;
                    GlidePanel(0);              // 面板先回到原位，再和放映窗一起走过去
                    SlidePlayer(true, null);
                }
            }
            else
            {
                if (panelHidden) SetPanelHidden(false, true);   // 放映窗要藏了，面板先回来
                // 用户挪过这一组窗口，就留在新地方；没挪过，面板回到展开前的位置。
                if (drawer == null && (!panelHome.HasValue || panel.Location != panelPlaced)) glide = Size.Empty;
                if (Visible && !pip) SlidePlayer(false, PutAway);
                else PutAway();
            }
            Log.Write("player window " + (show ? "shown" : "hidden") + ", dock " + dockSide);
            SendState();
        }

        /// <summary>真正藏起放映窗。先还原成普通窗口，下次从普通大小露出来。</summary>
        void PutAway()
        {
            if (pip) SetPip(false);
            if (fullscreen) SetFullscreen(false);
            playerMaximized = WindowState == FormWindowState.Maximized;
            if (Visible && dockSide == "none") detachedAt = playerMaximized ? RestoreBounds.Location : Location;
            changingMode = true;
            if (WindowState != FormWindowState.Normal) WindowState = FormWindowState.Normal;
            changingMode = false;
            Hide();
            if (panelHome.HasValue && panel.Location == panelPlaced) panel.Location = panelHome.Value;     // 从全屏、最大化收起
            panelHome = null;
            glide = Size.Empty;
            FitPanel();
            SendState();
        }

        void FitPanel()
        {
            if (panel == null || panel.WindowState != FormWindowState.Normal) return;
            dualPlacing = true;
            try
            {
                var work = Screen.FromHandle(panel.Handle).WorkingArea;
                panel.Bounds = WindowPlacement.Fit(work, panel.Location,
                    WindowPlacement.Pixels(PanelSize96, panel.Scale96));
            }
            finally { dualPlacing = false; }
        }

        /// <summary>放映窗四周有看不见的拖动边框，贴边按看得见的边算。</summary>
        Rectangle VisibleBounds()
        {
            Native.RECT r;
            if (Visible && Native.DwmGetWindowAttribute(Handle, 9 /* DWMWA_EXTENDED_FRAME_BOUNDS */, out r, Marshal.SizeOf(typeof(Native.RECT))) == 0)
                return Rectangle.FromLTRB(r.Left, r.Top, r.Right, r.Bottom);
            return Bounds;
        }

        double seam;
        bool seamPending;

        // 两边可先后收到换屏消息。等本轮尺寸、标题栏和面板拖边都更新后再对齐。
        internal void RefreshSeamAfterDpiChange()
        {
            if (seamPending || panel == null || closing || !IsHandleCreated) return;
            seamPending = true;
            BeginInvoke(new Action(delegate {
                seamPending = false;
                if (!closing && panel != null && !panel.IsDisposed) SendState();
            }));
        }

        /// <summary>
        /// 放映窗顶上有标题栏，面板底下有一条拖边，两张网页的正中不在同一高度。面板按这个差（逻辑像素）
        /// 摆拉耳，接缝两侧的三角就齐了。全屏、画中画和最小化时沿用之前的数。
        /// </summary>
        double Seam()
        {
            if (panel == null || fullscreen || pip || WindowState == FormWindowState.Minimized) return seam;
            var c = RectangleToScreen(ClientRectangle);
            var v = VisibleBounds();
            double off = Visible ? (c.Top + c.Bottom - v.Top - v.Bottom) / 2.0 : (c.Top - Top) / 2.0;
            return seam = Math.Round((off + panel.Padding.Bottom / 2.0) / panel.Scale96, 2);
        }

        /// <summary>挪放映窗，让它看得见的边正好贴着面板。</summary>
        void SnapPlayerToPanel()
        {
            if (panel == null || WindowState != FormWindowState.Normal || !Visible ||
                dockSide == "none" || fullscreen || pip) return;
            var v = VisibleBounds();
            var work = Screen.FromHandle(panel.Handle).WorkingArea;
            var target = WindowPlacement.Player(work, panel.Bounds, v.Size, dockSide, null);
            if (v == target) { DockPanel(); return; }
            dualPlacing = true;
            try
            {
                // Apply only the visible frame delta. An unconditional snap back
                // to the old panel origin can push the entire video off screen.
                Bounds = new Rectangle(Left + target.Left - v.Left, Top + target.Top - v.Top,
                    Width + target.Width - v.Width, Height + target.Height - v.Height);
            }
            finally { dualPlacing = false; }
            DockPanel();
        }

        /// <summary>放映窗动了：挂载的面板跟着贴过去，高度和放映窗一样。</summary>
        void DockPanel()
        {
            if (panel == null || dualPlacing || panelGliding || closing || !playerShown || dockSide == "none" || fullscreen || pip) return;
            if (drawer != null && !glide.IsEmpty) return;       // 正和放映窗一起走，别半路拽过去
            if (!Visible || WindowState == FormWindowState.Minimized) return;
            var v = VisibleBounds();
            var r = dockSide == "left" ? new Rectangle(v.Left - panel.Width, v.Top, panel.Width, v.Height)
                                       : new Rectangle(v.Right, v.Top, panel.Width, v.Height);
            if (panel.Bounds == r) return;
            dualPlacing = true;
            try { panel.Bounds = r; }
            finally { dualPlacing = false; }
        }

        /// <summary>面板动了。用户拖：拖开 12 像素就分离，靠近放映窗左右边缘时显示落点预览。
        /// 程序挪的（换屏缩放之类）：挂载时贴回放映窗。整组移动请拖放映窗。</summary>
        void PanelMoved()
        {
            if (dualPlacing || closing) return;
            if (!panel.Moving)
            {
                if (playerShown && dockSide != "none") BeginInvoke(new Action(DockPanel));
                return;
            }
            if (!playerShown || fullscreen || pip || !Visible || WindowState == FormWindowState.Minimized) return;
            if (dockSide != "none")
            {
                // 最大化时不分离，松手弹回；没拖够 12 像素也弹回
                if (WindowState == FormWindowState.Maximized) return;
                int dx = panel.Left - panelDragFrom.X, dy = panel.Top - panelDragFrom.Y;
                if (dx * dx + dy * dy < Math.Pow(12 * panel.Scale96, 2)) return;
                detachedAt = Location;
                dockSide = "none";
                Log.Write("panel detached");
                SendState();
            }
            ShowPreview(NearSide());
        }

        /// <summary>面板离放映窗看得见的左右边缘 24 像素以内、上下有重叠时，返回要挂的一边。</summary>
        string NearSide()
        {
            if (!playerShown || !Visible || WindowState != FormWindowState.Normal) return null;
            var v = VisibleBounds();
            var p = panel.Bounds;
            int near = (int)Math.Round(24 * panel.Scale96);
            if (p.Bottom <= v.Top + near || p.Top >= v.Bottom - near) return null;
            if (Math.Abs(p.Left - v.Right) <= near) return "right";
            if (Math.Abs(p.Right - v.Left) <= near) return "left";
            return null;
        }

        void ShowPreview(string side)
        {
            previewSide = side;
            if (side == null)
            {
                if (preview != null && preview.Visible) preview.Hide();
                return;
            }
            var v = VisibleBounds();
            var r = side == "left" ? new Rectangle(v.Left - panel.Width, v.Top, panel.Width, v.Height)
                                   : new Rectangle(v.Right, v.Top, panel.Width, v.Height);
            if (preview == null) preview = new DockPreview();
            preview.Bounds = r;
            if (!preview.Visible) preview.Show();
        }

        /// <summary>松手：有预览就挂上去；还挂着（没拖够）就弹回原位。然后记住布局。</summary>
        void PanelMoveEnded()
        {
            string side = previewSide;
            ShowPreview(null);
            if (side != null)
            {
                dockSide = side;
                detachedAt = Location;
                Log.Write("panel docked: " + side);
                DockPanel();
                SendState();
            }
            else if (playerShown && dockSide != "none") DockPanel();
            SaveLayout();
        }

        static Rectangle WorkAt(ref Point? saved, Rectangle fallback)
        {
            if (!saved.HasValue) return fallback;
            var work = WindowPlacement.WorkAt(saved, Rectangle.Empty,
                Array.ConvertAll(Screen.AllScreens, screen => screen.WorkingArea));
            if (!work.IsEmpty) return work;
            saved = null;
            return fallback;
        }

        /// <summary>双窗口的布局（挂哪边、面板位置、分离时放映窗的位置）也存进 window.json。</summary>
        void LoadDualLayout(Dictionary<string, object> d)
        {
            wide = Json.Str(d, "bars") != "fixed";
            string side = Json.Str(d, "dock");
            if (side == "right" || side == "left" || side == "none") dockSide = side;
            if (Json.Get(d, "panel_x") != null) savedPanelAt = new Point((int)Json.Num(d, "panel_x", 0), (int)Json.Num(d, "panel_y", 0));
            if (Json.Get(d, "player_x") != null) detachedAt = new Point((int)Json.Num(d, "player_x", 0), (int)Json.Num(d, "player_y", 0));
        }

        void SaveDualLayout(Dictionary<string, object> d)
        {
            if (!settings.Dual) return;
            d["dock"] = dockSide;
            d["bars"] = wide ? "auto" : "fixed";
            if (panel != null && panel.WindowState == FormWindowState.Normal)
            {
                bool away = playerShown && panelHome.HasValue && panel.Location == panelPlaced;      // 只是给放映窗让位
                d["panel_x"] = away ? panelHome.Value.X : panel.Left;
                d["panel_y"] = away ? panelHome.Value.Y : panel.Top;
            }
            else if (savedPanelAt.HasValue)
            {
                d["panel_x"] = savedPanelAt.Value.X;
                d["panel_y"] = savedPanelAt.Value.Y;
            }
            if (detachedAt.HasValue)
            {
                d["player_x"] = detachedAt.Value.X;
                d["player_y"] = detachedAt.Value.Y;
            }
        }

        /// <summary>用户拖完面板边框（放映窗没露出来时）：记下面板高度。</summary>
        void PanelResized()
        {
            if (playerShown && dockSide != "none") return;
            panelHeight = (int)Math.Round(panel.Height / panel.Scale96);
            panelHeightByUser = true;
            SaveLayout();
            SendState();
        }

        /// <summary>挂载时最大化放映窗，给面板留出一边。保留系统把边框推到屏幕外的那个量。</summary>
        void LimitMaximized(ref Native.MINMAXINFO i)
        {
            if (!settings.Dual || panel == null || panelHidden || !playerShown || dockSide == "none" || fullscreen || pip) return;
            var screen = Screen.FromHandle(Handle);
            Rectangle work = screen.WorkingArea, mon = screen.Bounds;
            int bx = -i.MaxPosition.X, by = -i.MaxPosition.Y;
            if (bx < 0 || bx > 64) bx = 0;
            if (by < 0 || by > 64) by = 0;
            int w = panel.Width;
            i.MaxPosition.X = work.Left - mon.Left - bx + (dockSide == "left" ? w : 0);
            i.MaxPosition.Y = work.Top - mon.Top - by;
            i.MaxSize.X = work.Width + 2 * bx - w;
            i.MaxSize.Y = work.Height + 2 * by;
        }
    }
}
