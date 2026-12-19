// Fit in physical desktop coordinates. Keep the user's logical size separate:
// a smaller work area, taskbar or temporarily docked panel is not a resize.
using System;
using System.Drawing;

namespace Yiqikan
{
    internal static class WindowPlacement
    {
        public static Size Pixels(SizeF logical, double scale)
        {
            return new Size((int)Math.Round(logical.Width * scale), (int)Math.Round(logical.Height * scale));
        }

        public static Rectangle Fit(Rectangle work, Point at, Size size)
        {
            int w = Math.Max(1, Math.Min(work.Width, size.Width));
            int h = Math.Max(1, Math.Min(work.Height, size.Height));
            return new Rectangle(Math.Max(work.Left, Math.Min(work.Right - w, at.X)),
                Math.Max(work.Top, Math.Min(work.Bottom - h, at.Y)), w, h);
        }

        // Choose the display that still contains the saved top of the window,
        // including negative origins and the invisible resize border. A missing
        // display should never strand the only button that can restore playback.
        public static Rectangle WorkAt(Point? saved, Rectangle fallback, Rectangle[] screens)
        {
            if (!saved.HasValue) return fallback;
            int best = 0;
            Rectangle result = fallback;
            foreach (var work in screens)
            {
                long x = saved.Value.X, y = saved.Value.Y;
                int w = (int)Math.Max(0L, Math.Min(x + 320, work.Right) - Math.Max(x, work.Left));
                int h = (int)Math.Max(0L, Math.Min(y + 96, work.Bottom) - Math.Max(y, work.Top));
                if (w >= 24 && h >= 16 && w * h > best)
                {
                    best = w * h;
                    result = work;
                }
            }
            return result;
        }

        public static Rectangle Player(Rectangle work, Rectangle panel, Size size, string side, Point? detached)
        {
            if (side == "none")
                return Fit(work, detached ?? new Point(panel.Left - size.Width, panel.Top), size);
            int space = Math.Max(1, work.Width - panel.Width);
            var room = new Rectangle(work.Left + (side == "left" ? panel.Width : 0), work.Top,
                                     space, work.Height);
            int x = side == "left" ? panel.Right : panel.Left - size.Width;
            return Fit(room, new Point(x, panel.Top), size);
        }
    }
}
