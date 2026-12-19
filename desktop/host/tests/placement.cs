// Geometry checks run without moving real monitors or changing their DPI.
using System;
using System.Drawing;
using Yiqikan;

class PlacementTests
{
    static int checks;
    static void Require(bool test, string what)
    {
        if (!test) throw new Exception(what);
        ++checks;
    }

    public static void Main()
    {
        var home = new Rectangle(40, 0, 1880, 1040);   // left and bottom taskbars
        var left = new Rectangle(-2560, -180, 2560, 1400);
        var up = new Rectangle(220, -2160, 3840, 2120);
        var screens = new Rectangle[] {home, left, up};
        var video = new SizeF(1280, 800);
        Require(WindowPlacement.WorkAt(new Point(-2420, -80), home, screens) == left, "negative X");
        Require(WindowPlacement.WorkAt(new Point(512, -2100), home, screens) == up, "negative Y");
        Require(WindowPlacement.WorkAt(new Point(-2420, -80), home, new[] {home}) == home, "unplug");
        Require(WindowPlacement.WorkAt(new Point(int.MaxValue, int.MinValue), home, screens) == home, "bad save");
        var detached = WindowPlacement.Player(left, new Rectangle(900, 220, 360, 680),
            WindowPlacement.Pixels(video, 1.5), "none", new Point(-2440, -170));
        Require(detached == new Rectangle(-2440, -170, 1920, 1200), "detached monitor DPI");

        foreach (var scale in new[] {1.0, 1.25, 1.5, 1.75, 2.0})
        foreach (var work in new[] {home, left, up, new Rectangle(0, 24, 1366, 694)})
        foreach (var side in new[] {"left", "right"})
        foreach (var at in new[] {work.Location, new Point(work.Right-360, work.Bottom-450),
                                  new Point(work.Right-60, work.Top-10)})
        {
            var panel = WindowPlacement.Fit(work, at, WindowPlacement.Pixels(new Size(360, 680), scale));
            var target = WindowPlacement.Player(work, panel, WindowPlacement.Pixels(video, scale), side, null);
            var docked = new Rectangle(side == "left" ? target.Left-panel.Width : target.Right,
                target.Top, panel.Width, target.Height);
            Require(work.Contains(target) && work.Contains(docked), "both windows in " + work);
            Require(!target.IntersectsWith(docked) && target.Width > 0 && target.Height > 0, "separate");
            Require(WindowPlacement.Player(work, docked, target.Size, side, null) == target, "stable repeated placement");
            Require(WindowPlacement.Pixels(video, 1) == new Size(1280,800), "stored logical size");
        }
        Console.WriteLine("Window placement: " + checks + " checks passed.");
    }
}
