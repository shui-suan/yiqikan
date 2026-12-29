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

    static void TicketChecks(string root)
    {
        byte[] image;
        using (var ticket = new Bitmap(1440, 864))
        using (var stream = new MemoryStream())
        {
            ticket.SetPixel(22, 25, Color.Salmon);
            ticket.Save(stream, ImageFormat.Png);
            image = stream.ToArray();
        }
        var encoded = Convert.ToBase64String(image);
        var p = Json.Obj("png", encoded);
        foreach (var op in new[] { "window.save_ticket", "window.copy_ticket" })
        {
            MainWindow.CheckWebRequest(op, p);
            foreach (var bad in new[] { Json.Obj("png", encoded, "filename", "private"), Json.Obj("png", 1),
                                        Json.Obj("png", encoded, "path", root), Json.Obj("png", "data:image/png;base64," + encoded),
                                        Json.Obj("png", "iVBORw0KGgo" + new string('a', 3000001)) })
                Reject(() => MainWindow.CheckWebRequest(op, bad), "INVALID_PNG");
        }
        foreach (int offset in new[] { 0, 7, 11, 15, 16, 20, 24, 25, 28, 37, image.Length - 1 })
        {
            byte[] corrupt = (byte[])image.Clone();
            corrupt[offset] ^= 1;
            Reject(() => TicketPng.Encode(Convert.ToBase64String(corrupt)), "INVALID_PNG");
        }
        Reject(() => TicketPng.Encode(encoded.Substring(0, 64)), "INVALID_PNG");
        var bytes = TicketPng.Encode(TicketPng.Payload(p));
        var outpath = Path.Combine(root, "film.png");
        Reject(() => TicketPng.SaveWith(bytes, () => outpath + ".exe", () => true), "INVALID_PATH");
        Check(Json.Bool(Json.Dict(TicketPng.SaveWith(bytes, () => null, () => true)), "cancelled"), "PNG cancel");
        Check(Json.Bool(Json.Dict(TicketPng.SaveWith(bytes, () => outpath, () => false)), "saved"), "PNG save");
        Check(File.ReadAllBytes(outpath).SequenceEqual(bytes), "PNG changed on save");
        File.WriteAllText(outpath, "keep");
        TicketPng.SaveWith(bytes, () => outpath, () => false);
        Check(File.ReadAllText(outpath) == "keep", "PNG overwrite without consent");
        TicketPng.SaveWith(bytes, () => outpath, () => true);
        Check(File.ReadAllBytes(outpath).SequenceEqual(bytes), "PNG overwrite");
        Check(Json.Bool(Json.Dict(TicketPng.Copy(bytes)), "clipboard"), "PNG copy");
        using (var raw = (MemoryStream)Clipboard.GetData("PNG"))
            Check(raw.ToArray().SequenceEqual(bytes), "ticket clipboard bytes");
        using (var bitmap = (Bitmap)Clipboard.GetImage())
            Check(bitmap.Width == 1440 && bitmap.Height == 864 &&
                  bitmap.GetPixel(22, 25).ToArgb() == Color.Salmon.ToArgb(), "ticket clipboard bitmap");
        Console.WriteLine("PASS ticket PNG dimensions, data bounds, save/cancel/replace and native clipboard");
    }

    static void Exercise(string[] argv)
    {
        var root = argv[0];
        TicketChecks(root);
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
