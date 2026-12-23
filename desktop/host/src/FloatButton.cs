// 画面上的悬浮按钮：两侧的锁、侧栏拉耳。
// 画面是 mpv 自己的窗口，网页盖不上去；在画面上挖洞只能挖出锯齿边，也没法半透明。
// 所以由网页按自己的样式画好图，这里用系统的分层子窗口贴在画面上面：边缘平滑、能透出影片。
using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace Yiqikan
{
    /// <summary>一个按钮的两张图：平时的和鼠标放上去的。大小一样，像素是预乘透明度的 BGRA。</summary>
    sealed class FloatFace
    {
        public readonly Size Size;
        public readonly byte[] Calm, Hot;

        FloatFace(Size size, byte[] calm, byte[] hot) { Size = size; Calm = calm; Hot = hot; }

        /// <summary>两张 PNG 的 data 地址。格式不对或大得离谱就返回 null。</summary>
        public static FloatFace Read(object[] urls)
        {
            if (urls == null || urls.Length != 2) return null;
            try
            {
                Size a, b;
                byte[] calm = Pixels(urls[0] as string, out a), hot = Pixels(urls[1] as string, out b);
                return calm != null && hot != null && a == b ? new FloatFace(a, calm, hot) : null;
            }
            catch (Exception x)
            {
                Log.Write("float image: " + x.GetType().Name);
                return null;
            }
        }

        static byte[] Pixels(string url, out Size size)
        {
            const string Head = "data:image/png;base64,";
            size = Size.Empty;
            if (url == null || url.Length > 400000 || !url.StartsWith(Head, StringComparison.Ordinal)) return null;
            using (var mem = new MemoryStream(Convert.FromBase64String(url.Substring(Head.Length))))
            using (var bmp = new Bitmap(mem))
            {
                if (bmp.Width > 1600 || bmp.Height > 800) return null;
                size = bmp.Size;
                var data = bmp.LockBits(new Rectangle(Point.Empty, size), ImageLockMode.ReadOnly, PixelFormat.Format32bppPArgb);
                try
                {
                    var bytes = new byte[size.Width * size.Height * 4];
                    for (int y = 0; y < size.Height; y++)
                        Marshal.Copy(data.Scan0 + y * data.Stride, bytes, y * size.Width * 4, size.Width * 4);
                    return bytes;
                }
                finally { bmp.UnlockBits(data); }
            }
        }
    }

    sealed class FloatButton : Control
    {
        const double FadeMs = 150, HoverMs = 130;
        readonly Timer clock = new Timer { Interval = 15 };
        readonly Stopwatch watch = Stopwatch.StartNew();
        FloatFace face;
        double seen, heat;              // 露出多少、变亮多少，0 到 1
        bool want, over, pressed, muted;

        public Action Clicked;
        /// <summary>按钮上的滚轮和中键照样算画面的。</summary>
        public Action<string, Point, int> Gesture;
        public Action DragIn;

        public FloatButton()
        {
            SetStyle(ControlStyles.Selectable, false);
            AccessibleRole = AccessibleRole.PushButton;
            Cursor = Cursors.Hand;
            AllowDrop = true;
            Visible = false;
            clock.Tick += delegate { Step(); };
        }

        protected override CreateParams CreateParams
        {
            get
            {
                var p = base.CreateParams;
                p.ExStyle |= 0x00080000;            // WS_EX_LAYERED，子窗口也能用（清单里声明了 Win10）
                return p;
            }
        }

        /// <summary>摆到 at。face 为 null 表示这个按钮该收起了，淡出后隐藏。</summary>
        public void Put(FloatFace next, Point at)
        {
            bool fresh = next != null && next != face;
            if (next != null) face = next;
            want = next != null;
            if (want && (Location != at || Size != face.Size)) SetBounds(at.X, at.Y, face.Size.Width, face.Size.Height);
            if (want && !muted && !Visible)
            {
                Visible = true;
                Native.SetWindowPos(Handle, IntPtr.Zero, 0, 0, 0, 0, 0x13);     // 放到最上面，盖过画面；不抢焦点
                fresh = true;
            }
            if (fresh && Visible) Draw();
            Run();
        }

        /// <summary>画面整块让开时（过渡动画、拖文件进来）马上消失，底下网页里有同样的按钮。</summary>
        public bool Muted
        {
            set
            {
                if (muted == value) return;
                muted = value;
                if (muted)
                {
                    clock.Stop();
                    over = pressed = false;
                    heat = 0;
                    Visible = false;
                }
                else if (want)
                {
                    seen = 1;
                    Put(face, Location);
                }
            }
        }

        void Run()
        {
            if (muted || face == null || clock.Enabled) return;
            if (seen == (want ? 1 : 0) && heat == (over ? 1 : 0)) return;
            watch.Restart();
            clock.Start();
        }

        void Step()
        {
            double ms = watch.Elapsed.TotalMilliseconds;
            watch.Restart();
            bool calm = !Native.Animations();
            seen = Toward(seen, want ? 1 : 0, calm ? 1 : ms / FadeMs);
            heat = Toward(heat, over ? 1 : 0, calm ? 1 : ms / HoverMs);
            if (seen > 0) Draw();
            else { Visible = over = pressed = false; heat = 0; }
            if (seen == (want ? 1 : 0) && heat == (over && seen > 0 ? 1 : 0)) clock.Stop();
        }

        static double Toward(double v, double to, double step) { return v < to ? Math.Min(to, v + step) : Math.Max(to, v - step); }

        // ------------------------------------------------------------ 贴图
        [StructLayout(LayoutKind.Sequential)]
        struct Header { public int Size, Width, Height; public short Planes, Bits; public int Compression, Image, X, Y, Used, Important; }
        [StructLayout(LayoutKind.Sequential, Pack = 1)]
        struct Blend { public byte Op, Flags, Alpha, Format; }

        [DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr hwnd);
        [DllImport("user32.dll")] static extern int ReleaseDC(IntPtr hwnd, IntPtr dc);
        [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr dc);
        [DllImport("gdi32.dll")] static extern bool DeleteDC(IntPtr dc);
        [DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr dc, IntPtr obj);
        [DllImport("gdi32.dll")] static extern IntPtr CreateDIBSection(IntPtr dc, ref Header info, uint usage, out IntPtr bits, IntPtr section, uint offset);
        [DllImport("user32.dll")]
        static extern bool UpdateLayeredWindow(IntPtr hwnd, IntPtr screen, IntPtr at, ref Size size, IntPtr dc, ref Native.POINT from, int key, ref Blend blend, int flags);

        void Draw()
        {
            if (face == null || !IsHandleCreated) return;
            var size = face.Size;
            var pixels = face.Calm;
            if (heat > 0)
            {
                pixels = new byte[face.Calm.Length];
                int k = (int)Math.Round(heat * 256);
                for (int i = 0; i < pixels.Length; i++) pixels[i] = (byte)((face.Calm[i] * (256 - k) + face.Hot[i] * k) >> 8);
            }
            IntPtr screen = GetDC(IntPtr.Zero), dc = CreateCompatibleDC(screen), bits;
            var info = new Header { Size = 40, Width = size.Width, Height = -size.Height, Planes = 1, Bits = 32 };
            IntPtr map = CreateDIBSection(screen, ref info, 0, out bits, IntPtr.Zero, 0);
            if (map != IntPtr.Zero)
            {
                Marshal.Copy(pixels, 0, bits, pixels.Length);
                IntPtr old = SelectObject(dc, map);
                var from = new Native.POINT();
                var blend = new Blend { Alpha = (byte)Math.Round(255 * seen), Format = 1 /* AC_SRC_ALPHA */ };
                UpdateLayeredWindow(Handle, screen, IntPtr.Zero, ref size, dc, ref from, 0, ref blend, 2 /* ULW_ALPHA */);
                SelectObject(dc, old);
                Native.DeleteObject(map);
            }
            DeleteDC(dc);
            ReleaseDC(IntPtr.Zero, screen);
        }

        // ------------------------------------------------------------ 鼠标
        bool Solid(Point p)
        {
            if (face == null || p.X < 0 || p.Y < 0 || p.X >= face.Size.Width || p.Y >= face.Size.Height) return false;
            return (over ? face.Hot : face.Calm)[(p.Y * face.Size.Width + p.X) * 4 + 3] > 100;     // 影子不算按钮
        }

        protected override void WndProc(ref Message m)
        {
            if (m.Msg == 0x0084 /* WM_NCHITTEST */)
            {
                int at = (int)(long)m.LParam;
                if (!Solid(PointToClient(new Point((short)(at & 0xFFFF), (short)((at >> 16) & 0xFFFF)))))
                {
                    m.Result = (IntPtr)(-1);        // HTTRANSPARENT，让给画面
                    return;
                }
            }
            base.WndProc(ref m);
        }

        protected override void OnMouseMove(MouseEventArgs e) { base.OnMouseMove(e); if (want && !over) { over = true; Run(); } }
        protected override void OnMouseLeave(EventArgs e) { base.OnMouseLeave(e); over = pressed = false; Run(); }
        protected override void OnMouseDown(MouseEventArgs e) { base.OnMouseDown(e); if (e.Button == MouseButtons.Left) pressed = true; }

        protected override void OnMouseUp(MouseEventArgs e)
        {
            base.OnMouseUp(e);
            if (e.Button == MouseButtons.Middle && Gesture != null) Gesture("middle", e.Location, 0);
            if (e.Button != MouseButtons.Left || !pressed) return;
            pressed = false;
            if (want && Solid(e.Location) && Clicked != null) Clicked();
        }

        protected override void OnMouseWheel(MouseEventArgs e)
        {
            base.OnMouseWheel(e);
            var handled = e as HandledMouseEventArgs;
            if (handled != null) handled.Handled = true;
            if (Gesture != null && e.Delta != 0) Gesture("wheel", e.Location, Math.Sign(e.Delta));
        }

        protected override void OnDragEnter(DragEventArgs e)
        {
            base.OnDragEnter(e);
            e.Effect = DragDropEffects.None;
            if (DragIn != null) DragIn();
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing) clock.Dispose();
            base.Dispose(disposing);
        }
    }
}
