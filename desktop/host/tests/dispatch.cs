using System;
using System.Text;
using Yiqikan;

// No WinForms windows, network or real media needed.
class DispatchChecks
{
    static void Check(bool ok, string why)
    {
        if (!ok) throw new Exception(why);
    }

    class Counter
    {
        int reads;
        public int Value { get { return ++reads; } }
        public int Reads() { return reads; }
    }

    static void Main()
    {
        foreach (string name in new[] { "gesture", "pointer", "drag", "key", "float" })
            Check(MainWindow.EventPages("window." + name) == MainWindow.Pages.Player, name);
        Check(MainWindow.EventPages("window.go") == MainWindow.Pages.Panel, "panel navigation");
        foreach (string name in new[] { "plugin.event", "playback.updated", "queue.updated", "ui.toast" })
            Check(MainWindow.EventPages(name) == MainWindow.Pages.Both, name);

        var probe = new Counter();
        LinePipe.Encode(Json.Obj("payload", probe), 65536);
        Check(probe.Reads() == 1, "duplicate encoding");

        var msg = Json.Obj("type", "plugin.call", "payload", Json.Obj("text", "你好\\n\n🎬"));
        string json = Json.Text(msg);
        int limit = Encoding.UTF8.GetByteCount(json) + 2;
        Check(Encoding.UTF8.GetString(LinePipe.Encode(msg, limit)) == json + "\n", "UTF-8 frame boundary");
        Check(Encoding.UTF8.GetString(LinePipe.Encode(msg)) == json + "\n", "mpv frame");
        try
        {
            LinePipe.Encode(msg, limit - 1);
            throw new Exception("oversized frame was accepted");
        }
        catch (AppError e) { Check(e.Code == "MESSAGE_TOO_LARGE", "frame size error"); }
    }
}
