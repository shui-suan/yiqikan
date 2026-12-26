// 放映厅：盖在画面上的透明层，和银幕的取色。画什么由网页决定（app/hall.html），这里只负责把它贴上去。
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;

namespace Yiqikan
{
    /// <summary>
    /// 盖住整个窗口的一张透明网页。mpv 的画面、悬浮按钮和界面都在它下面，每个点都能半透明，不收鼠标和键盘。
    /// 它不是另一个窗口：WebView2 的合成模式直接画进 DirectComposition，贴在主窗口最上面，拖动、全屏都不会错开。
    /// </summary>
    class HallLayer : IDisposable
    {
        // 三个接口都只写到用得着的那几个方法，顺序不能动
        [ComImport, Guid("C37EA93A-E7AA-450D-B16F-9746CB0407F3"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IDCompositionDevice
        {
            void Commit();
            void WaitForCommitCompletion();
            void GetFrameStatistics(IntPtr statistics);
            void CreateTargetForHwnd(IntPtr hwnd, [MarshalAs(UnmanagedType.Bool)] bool topmost, out IDCompositionTarget target);
            void CreateVisual(out IDCompositionVisual visual);
        }

        [ComImport, Guid("EACDD04C-117E-4E17-88F4-D1B12B0E3D89"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IDCompositionTarget { void SetRoot(IDCompositionVisual visual); }

        [ComImport, Guid("4D93059D-097B-4651-9A60-F0F25116E2F3"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IDCompositionVisual { }

        [DllImport("dcomp.dll")] static extern int DCompositionCreateDevice2(IntPtr rendering, ref Guid iid, out IDCompositionDevice device);

        readonly Form owner;
        IDCompositionDevice device;
        IDCompositionTarget target;
        IDCompositionVisual visual;
        CoreWebView2CompositionController web;
        bool attached, awake = true, gone;

        HallLayer(Form owner) { this.owner = owner; }

        public static async Task<HallLayer> Open(Form owner, CoreWebView2Environment env, Action<CoreWebView2> setup, string page, double scale)
        {
            var layer = new HallLayer(owner);
            bool done = false;
            try
            {
                Guid iid = typeof(IDCompositionDevice).GUID;
                Marshal.ThrowExceptionForHR(DCompositionCreateDevice2(IntPtr.Zero, ref iid, out layer.device));
                layer.device.CreateTargetForHwnd(owner.Handle, true, out layer.target);
                layer.device.CreateVisual(out layer.visual);
                layer.web = await env.CreateCoreWebView2CompositionControllerAsync(owner.Handle);
                if (owner.IsDisposed || owner.Disposing) return null;
                layer.web.DefaultBackgroundColor = Color.Transparent;
                layer.web.ShouldDetectMonitorScaleChanges = false;          // 比例跟着界面那张网页走，两边的坐标才对得上
                layer.web.RasterizationScale = scale;
                layer.web.RootVisualTarget = layer.visual;
                layer.Fit();
                setup(layer.web.CoreWebView2);
                layer.web.CoreWebView2.Settings.IsWebMessageEnabled = false; // 它只听界面的，不和宿主说话
                layer.web.CoreWebView2.Navigate(page);
                owner.ClientSizeChanged += layer.OnSize;
                done = true;
                return layer;
            }
            finally { if (!done) layer.Dispose(); }
        }

        void OnSize(object sender, EventArgs e) { Fit(); }

        void Fit()
        {
            Size s = owner.ClientSize;
            if (!gone && web != null && s.Width > 0 && s.Height > 0) web.Bounds = new Rectangle(Point.Empty, s);
        }

        public double Scale { set { if (!gone && Math.Abs(web.RasterizationScale - value) > .001) web.RasterizationScale = value; } }

        /// <summary>贴上或揭下。揭下是立刻的；再贴上前先让网页画一会儿，免得闪出上次剩下的那一帧。</summary>
        public async Task Attach(bool on)
        {
            attached = on;
            if (gone) return;
            if (on)
            {
                Wake(true);
                await Task.Delay(50);
                if (gone || !attached) return;
            }
            target.SetRoot(on ? visual : null);
            device.Commit();
            if (!on) Wake(false);
        }

        /// <summary>窗口被挡住、最小化时让网页停下，不白费显卡。贴着的画面不动。</summary>
        public void Wake(bool on)
        {
            if (gone || awake == (on && attached)) return;
            awake = on && attached;
            web.IsVisible = awake;
            try
            {
                web.CoreWebView2.MemoryUsageTargetLevel = awake ? CoreWebView2MemoryUsageTargetLevel.Normal : CoreWebView2MemoryUsageTargetLevel.Low;
            }
            catch (NotImplementedException) { }
            catch (COMException) { }
        }

        public bool Awake { get { return awake && !gone; } }

        public void Dispose()
        {
            if (gone) return;
            gone = true;
            owner.ClientSizeChanged -= OnSize;
            try { if (target != null) { target.SetRoot(null); device.Commit(); } }
            catch (COMException) { }
            try { if (web != null) web.Close(); }
            catch (COMException) { }
            catch (InvalidOperationException) { }
            foreach (object o in new object[] { visual, target, device }) if (o != null) Marshal.ReleaseComObject(o);
        }
    }

    /// <summary>银幕现在是什么颜色：把画面缩成 12×5 格，墙和人的光都从这里来。只算颜色，图用完就扔。</summary>
    static class ScreenLight
    {
        const int Cols = 12, Rows = 5;
        [DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr hwnd);
        [DllImport("user32.dll")] static extern int ReleaseDC(IntPtr hwnd, IntPtr dc);
        [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr dc);
        [DllImport("gdi32.dll")] static extern bool DeleteDC(IntPtr dc);
        [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleBitmap(IntPtr dc, int w, int h);
        [DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr dc, IntPtr o);
        [DllImport("gdi32.dll")] static extern int SetStretchBltMode(IntPtr dc, int mode);
        [DllImport("gdi32.dll")] static extern bool SetBrushOrgEx(IntPtr dc, int x, int y, IntPtr before);
        [DllImport("gdi32.dll")] static extern bool StretchBlt(IntPtr to, int x, int y, int w, int h, IntPtr from, int fx, int fy, int fw, int fh, uint op);

        /// <summary>一格三个数（红绿蓝），从左上开始一行一行排。拍不到返回 null。1440p 上约 20 毫秒，放在后台线程做。</summary>
        public static int[] Read(IntPtr hwnd)
        {
            Native.RECT c;
            if (!Native.GetClientRect(hwnd, out c) || c.Right < Cols || c.Bottom < Rows) return null;
            IntPtr screen = GetDC(IntPtr.Zero), dc = CreateCompatibleDC(screen), big = CreateCompatibleBitmap(screen, c.Right, c.Bottom);
            IntPtr old = SelectObject(dc, big);
            try
            {
                if (big == IntPtr.Zero || !Native.PrintWindow(hwnd, dc, Native.PW_RENDERFULLCONTENT)) return null;
                using (var small = new Bitmap(Cols, Rows, PixelFormat.Format24bppRgb))
                {
                    using (var g = Graphics.FromImage(small))
                    {
                        IntPtr to = g.GetHdc();
                        SetStretchBltMode(to, 4 /* HALFTONE，按面积平均 */);
                        SetBrushOrgEx(to, 0, 0, IntPtr.Zero);
                        StretchBlt(to, 0, 0, Cols, Rows, dc, 0, 0, c.Right, c.Bottom, 0x00CC0020 /* SRCCOPY */);
                        g.ReleaseHdc(to);
                    }
                    var rgb = new int[Cols * Rows * 3];
                    for (int y = 0, i = 0; y < Rows; y++)
                        for (int x = 0; x < Cols; x++)
                        {
                            Color one = small.GetPixel(x, y);
                            rgb[i++] = one.R; rgb[i++] = one.G; rgb[i++] = one.B;
                        }
                    return rgb;
                }
            }
            finally
            {
                SelectObject(dc, old);
                Native.DeleteObject(big);
                DeleteDC(dc);
                ReleaseDC(IntPtr.Zero, screen);
            }
        }
    }

    partial class MainWindow
    {
        CoreWebView2Environment webEnv;
        HallLayer hall;
        Task<HallLayer> hallOpening;
        Timer hallIdle;
        bool hallOn, lighting;
        double filmAspect;

        /// <summary>页面要用放映厅时才开透明层，不用了先揭下，过一会儿还没人用就关掉。fresh 表示网页是新开的。</summary>
        async Task<object> ShowHall(Dictionary<string, object> p)
        {
            hallOn = Json.Bool(p, "on");
            if (hallIdle != null) hallIdle.Stop();
            if (!hallOn)
            {
                if (hall != null)
                {
                    await hall.Attach(false);
                    if (hallIdle == null)
                    {
                        hallIdle = new Timer { Interval = 60000 };
                        hallIdle.Tick += delegate { hallIdle.Stop(); if (!hallOn) CloseHall(); };
                    }
                    hallIdle.Start();
                }
                return Json.Obj("layer", hall != null);
            }
            double scale = Json.Num(p, "dpr", Scale96);
            if (scale < 0.5 || scale > 8) scale = Scale96;
            bool fresh = hall == null;
            if (fresh)
            {
                try
                {
                    if (hallOpening == null) hallOpening = HallLayer.Open(this, webEnv, ConfigureWeb, Origin + "hall.html", scale);
                    var layer = await hallOpening;
                    if (closing) { if (layer != null) layer.Dispose(); return null; }
                    hall = layer;
                }
                catch (Exception x) { Log.Write("hall: " + x); }        // 旧系统贴不了透明层，界面会改画在自己那一页
                finally { hallOpening = null; }
                if (hall == null) return Json.Obj("layer", false);
            }
            hall.Scale = scale;
            if (hallOn) await hall.Attach(true);
            WatchHall();
            return Json.Obj("layer", hall != null, "fresh", fresh);
        }

        void CloseHall()
        {
            if (hall == null) return;
            hall.Dispose();
            hall = null;
        }

        void WatchHall() { if (hall != null && hallOn && !closing) hall.Wake(InSight()); }

        /// <summary>窗口有没有露出来。被别的窗口整个挡住（比如正在全屏打游戏）就算没有。</summary>
        bool InSight()
        {
            if (!Visible || WindowState == FormWindowState.Minimized) return false;
            Rectangle r = RectangleToScreen(ClientRectangle);
            for (int j = 0; j < 4; j++)
                for (int i = 0; i < 6; i++)
                {
                    Native.POINT at;
                    at.X = r.Left + r.Width * (2 * i + 1) / 12;
                    at.Y = r.Top + r.Height * (2 * j + 1) / 8;
                    IntPtr top = Native.WindowFromPoint(at);
                    if (top != IntPtr.Zero && Native.GetAncestor(top, 2 /* GA_ROOT */) == Handle) return true;
                }
            return false;
        }

        async Task<object> Light()
        {
            if (lighting || closing || covered || dragging || !playerRunning || !video.Visible || (hall != null && !hall.Awake)) return null;
            IntPtr m = MpvWindow();
            if (m == IntPtr.Zero) return null;
            lighting = true;
            try
            {
                int[] rgb = await Task.Run(delegate { return ScreenLight.Read(m); });
                return rgb == null ? null : Json.Obj("rgb", rgb);
            }
            finally { lighting = false; }
        }

        /// <summary>按住激光笔、选动作时，画面上的鼠标一动就报。cursor 为 false 时藏起箭头，光点就是箭头。</summary>
        object Track(Dictionary<string, object> p)
        {
            bool on = Json.Bool(p, "on");
            object cursor = Json.Get(p, "cursor");
            video.Tracking = on;
            video.NoArrow = on && cursor is bool && !(bool)cursor;
            return PointerAt(PointToClient(Cursor.Position));
        }

        object PointerAt(Point at)
        {
            return Json.Obj("x", Math.Round(at.X / (double)Math.Max(1, ClientSize.Width), 5), "y", Math.Round(at.Y / (double)Math.Max(1, ClientSize.Height), 5));
        }

        void OnSurfaceMove(Point at) { Send("window.track", PointerAt(new Point(video.Left + at.X, video.Top + at.Y))); }

        /// <summary>银幕按影片的形状挂，不留黑边。</summary>
        void OnFilmShape(double aspect)
        {
            if (closing || Math.Abs(aspect - filmAspect) < .0005) return;
            filmAspect = aspect;
            SendState();
        }
    }
}
