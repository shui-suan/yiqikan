// 放映窗展开、收起时的过渡：像抽屉一样从面板后面滑出来，收起时滑回去；分离时原地淡入淡出。
// 滑动的是一个临时替身，里面是系统合成的放映窗实时画面（DWM 缩略图），真窗口这时隐身不动。
// 所以全程不改放映窗大小，网页和 mpv 不用重新排版，影片照常在播。
// 不用 SetWindowRgn：窗口一裁剪，系统会改画老式标题栏和白边，贴边位置也会差几像素。
using System;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace Yiqikan
{
    sealed class Drawer : Form
    {
        [StructLayout(LayoutKind.Sequential, Pack = 1)]
        struct Props
        {
            public int Flags;
            public Native.RECT Dest, Source;
            public byte Opacity;
            public bool Visible, ClientOnly;
        }

        [DllImport("dwmapi.dll")] static extern int DwmRegisterThumbnail(IntPtr dest, IntPtr source, out IntPtr thumb);
        [DllImport("dwmapi.dll")] static extern int DwmUnregisterThumbnail(IntPtr thumb);
        [DllImport("dwmapi.dll")] static extern int DwmUpdateThumbnailProperties(IntPtr thumb, ref Props props);
        [DllImport("dwmapi.dll")] static extern int DwmQueryThumbnailSourceSize(IntPtr thumb, out Size size);
        [DllImport("user32.dll")] static extern IntPtr GetWindow(IntPtr hwnd, uint which);

        IntPtr thumb;
        Size source;
        string side;
        Point at;                       // 放映窗到位时替身的位置

        /// <summary>现在露出多少，0 到 1。中途反向时从这里接着走。</summary>
        public double Seen { get; private set; }

        Drawer() { }

        protected override bool ShowWithoutActivation { get { return true; } }

        protected override CreateParams CreateParams
        {
            get
            {
                var p = base.CreateParams;
                p.Style = unchecked((int)0x80000000);           // WS_POPUP，没有边框
                p.ExStyle |= 0x00200000 | 0x08000000 | 0x80 | 0x20;     // 自己不画底色、不抢焦点、不进 Alt+Tab、点击穿过
                return p;
            }
        }

        /// <summary>在放映窗原位盖上替身。系统不给缩略图时返回 null，直接显示或隐藏就行。</summary>
        public static Drawer Cover(Form player, Form panel, Rectangle seen, string side, double open)
        {
            var d = new Drawer { side = side, StartPosition = FormStartPosition.Manual, Owner = panel };
            IntPtr thumb;
            var source = Size.Empty;
            bool ok = DwmRegisterThumbnail(d.Handle, player.Handle, out thumb) == 0;
            d.thumb = thumb;
            if (!ok || DwmQueryThumbnailSourceSize(thumb, out source) != 0 || source.Width < 1 || seen.Width < 1 || seen.Height < 1)
            {
                d.Dispose();
                return null;
            }
            d.source = source;
            d.at = seen.Location;
            d.Show();
            // 紧挨着放在放映窗上面一层，置顶和被别的窗口挡住的情况都跟它一样。
            // 刚露面的替身往往已经在那儿了，拿它自己当参照会让整次调用失败，要跳过。
            IntPtr above = GetWindow(player.Handle, 3 /* GW_HWNDPREV */);
            if (above == d.Handle) above = GetWindow(above, 3);
            Native.SetWindowPos(d.Handle, IntPtr.Zero, seen.X, seen.Y, seen.Width, seen.Height, 0x14);     // NOZORDER | NOACTIVATE
            Native.SetWindowPos(d.Handle, above, 0, 0, 0, 0, 0x13);                                        // 只改层级
            d.Slide(open, Size.Empty);
            return d;
        }

        /// <summary>露出 open 这么多。面板要挪位时，shift 是它此刻离终点还差多少，替身跟着它走。</summary>
        public void Slide(double open, Size shift)
        {
            Seen = open;
            if (Location != at + shift) Native.SetWindowPos(Handle, IntPtr.Zero, at.X + shift.Width, at.Y + shift.Height, 0, 0, 0x15);
            int w = ClientSize.Width, h = ClientSize.Height;
            var p = new Props { Flags = 0x1 | 0x2 | 0x4 | 0x8, Opacity = 255, Visible = open > 0 };
            if (side == "none")
            {
                double k = 0.96 + 0.04 * open;
                int dx = (int)Math.Round(w * (1 - k) / 2), dy = (int)Math.Round(h * (1 - k) / 2);
                p.Dest = Box(dx, dy, w - dx, h - dy);
                p.Source = Box(0, 0, source.Width, source.Height);
                p.Opacity = (byte)Math.Round(255 * open);
            }
            else
            {
                // 面板在右边时，放映窗的左边先探出来，一路往左滑到位
                int part = Math.Max(1, (int)Math.Round(w * open));
                int from = Math.Max(1, (int)Math.Round((double)source.Width * part / w));
                bool right = side == "right";
                p.Dest = right ? Box(w - part, 0, w, h) : Box(0, 0, part, h);
                p.Source = right ? Box(0, 0, from, source.Height) : Box(source.Width - from, 0, source.Width, source.Height);
            }
            DwmUpdateThumbnailProperties(thumb, ref p);
        }

        static Native.RECT Box(int l, int t, int r, int b)
        {
            return new Native.RECT { Left = l, Top = t, Right = r, Bottom = b };
        }

        protected override void Dispose(bool disposing)
        {
            if (thumb != IntPtr.Zero) DwmUnregisterThumbnail(thumb);
            thumb = IntPtr.Zero;
            base.Dispose(disposing);
        }
    }
}
