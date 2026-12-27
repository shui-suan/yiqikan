// Run via test_window.host_check(tmp, "pointer_zones", "PointerZones").
using System;
using System.Drawing;
using Yiqikan;

class PointerZones
{
    static int checks;

    static void Check(Size size, double dpi, int x, int y, string edges, bool active = true)
    {
        var p = MainWindow.PointerPayload(new Point(x, y), size, dpi, active);
        bool inside = x >= 0 && y >= 0 && x < size.Width && y < size.Height;
        if (!(p["active"] is bool) || Json.Bool(p, "active") != (inside && active) ||
            !(p["inside"] is bool) || Json.Bool(p, "inside") != inside)
            throw new Exception("active / inside");
        foreach (var key in new[] { "top", "bottom", "left", "right" })
            if (!(p[key] is bool) || Json.Bool(p, key) != edges.Contains(key))
                throw new Exception("edge at " + x + "," + y + " expected " + edges + " got " + Json.Text(p));
        if (inside ? Math.Abs(Json.Num(p, "x", -1) - x / (double)size.Width) > .000006 ||
                     Math.Abs(Json.Num(p, "y", -1) - y / (double)size.Height) > .000006
                   : p["x"] != null || p["y"] != null)
            throw new Exception("window-relative point");
        ++checks;
    }

    public static void Main()
    {
        if (MainWindow.EventPages("window.pointer") != MainWindow.Pages.Player)
            throw new Exception("pointer must not be sent to the companion panel");
        foreach (double k in new[] { 1, 1.25, 1.5, 1.75, 2, 3 })
        {
            var size = new Size((int)(1280 * k), (int)(720 * k));
            int w = size.Width, h = size.Height, side = (int)(56 * k), lower = h - (int)(96 * k);
            Check(size, k, w / 2, h / 2, "");
            Check(size, k, side, side, "");
            Check(size, k, side - 1, side, "left");
            Check(size, k, side, side - 1, "top");
            Check(size, k, w - side - 1, lower - 1, "");
            Check(size, k, w - side, lower - 1, "right");
            Check(size, k, w - side - 1, lower, "bottom");
            Check(size, k, w - 1, h - 1, "bottom right");
            Check(size, k, 0, 0, "top left");
            Check(size, k, 0, h - 1, "", false);
            Check(size, k, -1, 0, "");
            Check(size, k, 0, -1, "");
            Check(size, k, w, h - 1, "");
            Check(size, k, w - 1, h, "");
        }
        Check(Size.Empty, 1, 0, 0, "");
        Check(new Size(320, 192), 2, 64, 143, "");
        Check(new Size(320, 192), 2, 255, 144, "bottom");
        Check(new Size(320, 192), 2, 256, 38, "top right");
        Check(new Size(320, 192), 2, 160, 96, "");
        Console.WriteLine("Pointer: " + checks + " geometry checks and player-only dispatch passed.");
    }
}
