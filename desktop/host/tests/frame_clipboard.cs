using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Yiqikan;

class FrameChecks
{
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern IntPtr CreateWindowStation(string name, uint flags, uint access, IntPtr attrs);
    [DllImport("user32.dll")]
    static extern IntPtr GetProcessWindowStation();
    [DllImport("user32.dll")]
    static extern bool SetProcessWindowStation(IntPtr station);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern IntPtr CreateDesktop(string name, IntPtr device, IntPtr mode, uint flags, uint access, IntPtr attrs);
    [DllImport("user32.dll", SetLastError = true)]
    static extern bool SetThreadDesktop(IntPtr desktop);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern bool GetUserObjectInformation(IntPtr obj, int index, StringBuilder result, int len, out int needed);

    static void Check(bool ok, string why)
    {
        if (!ok) throw new Exception(why);
    }

    static void Reject(Action action, string code)
    {
        try { action(); }
        catch (AppError e)
        {
            Check(e.Code == code, "unexpected error " + e.Code);
            return;
        }
        throw new Exception("expected " + code);
    }

    static void Isolate()
    {
        // This process never rejoins the original station, even on error.
        string name = "YQK-" + Guid.NewGuid().ToString("N");
        IntPtr old = GetProcessWindowStation();
        IntPtr ws = CreateWindowStation(name, 0, 0x000F037F, IntPtr.Zero);
        Check(ws != IntPtr.Zero && old != ws && SetProcessWindowStation(ws), "cannot isolate station");
        IntPtr desktop = CreateDesktop("Default", IntPtr.Zero, IntPtr.Zero, 0, 0x000F01FF, IntPtr.Zero);
        Check(desktop != IntPtr.Zero, "cannot create desktop " + Marshal.GetLastWin32Error());
        Check(SetThreadDesktop(desktop), "cannot isolate desktop " + Marshal.GetLastWin32Error());
        var buffer = new StringBuilder(300);
        int needed;
        Check(GetUserObjectInformation(GetProcessWindowStation(), 2, buffer, 600, out needed)
              && buffer.ToString() == name, "refuse to test on an unverified station");
    }

    const string file = "Yiqikan-20261228-124959-012345abcdef.png";
    static Dictionary<string, object> Capture(string root, bool save)
    {
        var args = Json.Obj("clipboard", true, "save", save);
        MainWindow.CheckWebRequest("control.screenshot", args);
        return Json.Dict(FrameClipboard.Capture(root, args, (kind, payload) =>
        {
            Check(kind == "control.screenshot" && payload.Count == 0, "host-only options sent to bridge");
            return Task.FromResult<object>(Json.Obj("filename", file, "private", root));
        }).GetAwaiter().GetResult());
    }

    static void Main(string[] argv)
    {
        Isolate();
        var t = new Thread(() => Exercise(argv));
        t.SetApartmentState(ApartmentState.STA);
        t.Start();
        t.Join();
    }

    static void Exercise(string[] argv)
    {
        var root = argv[0];
        var path = Path.Combine(root, "screenshots", file);
        foreach (var args in new[] { Json.Obj("save", false), Json.Obj("clipboard", 1), Json.Obj("clipboard", "true"),
                                     Json.Obj("clipboard", true, "path", root), Json.Obj("save", null) })
            Reject(() => MainWindow.CheckWebRequest("control.screenshot", args), "BAD_REQUEST");
        Check(!Json.Bool(Capture(root, true), "clipboard"), "hard link was read");
        File.Delete(path);
        File.WriteAllText(path, "invalid PNG");
        Reject(() => Capture(root, false), "CLIPBOARD_FAILED");
        Check(!File.Exists(path), "temporary file leaked on failure");
        using (var frame = new Bitmap(19, 17))
        {
            frame.SetPixel(8, 7, Color.Gold);
            frame.Save(path, ImageFormat.Png);
        }
        var bytes = File.ReadAllBytes(path);
        foreach (bool save in new[] { true, false })
        {
            var reply = Capture(root, save);
            Check(Json.Bool(reply, "clipboard") && !reply.ContainsKey("private"), "no paste or leaked path");
            Check(reply.Count == (save ? 2 : 1) && (Json.Str(reply, "filename") == file) == save, "receipt");
            Check(File.Exists(path) == save, "save flag");
            using (var raw = (MemoryStream)Clipboard.GetData("PNG"))
                Check(raw.ToArray().SequenceEqual(bytes), "PNG changed");
            using (var bitmap = (Bitmap)Clipboard.GetImage())
                Check(bitmap.Width == 19 && bitmap.Height == 17 &&
                      bitmap.GetPixel(8, 7).ToArgb() == Color.Gold.ToArgb(), "bitmap changed");
            foreach (string flag in new[] { "CanIncludeInClipboardHistory", "CanUploadToCloudClipboard" })
                using (var data = (MemoryStream)Clipboard.GetData(flag))
                    Check(data.ToArray().SequenceEqual(new byte[4]), "clipboard privacy flag");
        }
        Console.WriteLine("PASS private window station: PNG exact, bitmap pixel, copy-only, copy+save, privacy flags");
        if (argv.Length == 3)
        {
            string frame = Path.Combine(argv[1], "screenshots", argv[2]);
            byte[] source = File.ReadAllBytes(frame);
            var got = Json.Dict(FrameClipboard.Capture(argv[1], Json.Obj("clipboard", true),
                (k, p) => Task.FromResult<object>(Json.Obj("filename", argv[2]))).GetAwaiter().GetResult());
            Check(got.Count == 1 && Json.Bool(got, "clipboard") && !File.Exists(frame), "mpv copy-only");
            using (var raw = (MemoryStream)Clipboard.GetData("PNG"))
                Check(raw.ToArray().SequenceEqual(source), "mpv PNG changed");
            using (var bitmap = (Bitmap)Clipboard.GetImage())
            using (var stream = new MemoryStream(source))
            using (var expected = new Bitmap(stream))
            {
                Check(bitmap.Size == expected.Size, "frame dimensions");
                Console.WriteLine("PASS original mpv PNG {0}x{1}, {2} bytes", bitmap.Width, bitmap.Height, source.Length);
            }
        }
    }
}
