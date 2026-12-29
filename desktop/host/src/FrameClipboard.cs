using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace Yiqikan
{
    // A WebView can ask for the current frame. It cannot supply a file,
    // paste arbitrary data, or read the contents of the Windows clipboard.
    static class FrameClipboard
    {
        static int copying;

        public static void Validate(Dictionary<string, object> payload)
        {
            foreach (var pair in payload)
                if ((pair.Key != "clipboard" && pair.Key != "save") || !(pair.Value is bool))
                    throw new AppError("BAD_REQUEST", "请检查截图参数");
            if (!Json.Bool(payload, "clipboard") && payload.ContainsKey("save") && !Json.Bool(payload, "save"))
                throw new AppError("BAD_REQUEST", "请至少选择复制或保存");
        }

        public static async Task<object> Capture(string data, Dictionary<string, object> payload,
            Func<string, Dictionary<string, object>, Task<object>> backend)
        {
            Validate(payload);
            if (!Json.Bool(payload, "clipboard"))
                return await LocalMedia.Request("screenshot", null, backend);

            if (Interlocked.CompareExchange(ref copying, 1, 0) != 0)
                throw new AppError("BUSY", "正在复制上一张截图");
            try
            {
                // LocalMedia checks the generated basename and strips all extra fields.
                var receipt = Json.Dict(await LocalMedia.Request("screenshot", null, backend));
                bool save = Json.Bool(payload, "save");
                string path = Path.Combine(data, "screenshots", Json.Str(receipt, "filename"));
                var done = new TaskCompletionSource<bool>();
                var thread = new Thread(() =>
                {
                    try
                    {
                        Publish(path, save);
                        done.SetResult(true);
                    }
                    catch (Exception)
                    {
                        done.SetResult(false);
                    }
                });
                thread.IsBackground = true;
                thread.SetApartmentState(ApartmentState.STA);
                thread.Start();
                bool copied = await done.Task;
                if (save)
                {
                    // A copy failure must not encourage an accidental duplicate save.
                    receipt["clipboard"] = copied;
                    return receipt;
                }
                if (!copied) throw new AppError("CLIPBOARD_FAILED", "截图未能复制，请重试或选择保存文件");
                return Json.Obj("clipboard", true);
            }
            finally { Interlocked.Exchange(ref copying, 0); }
        }

        static uint Size(byte[] b, int i)
        {
            return ((uint)b[i] << 24) | ((uint)b[i + 1] << 16) | ((uint)b[i + 2] << 8) | b[i + 3];
        }

        static void Publish(string path, bool save)
        {
            if (!Native.LocalAttributes(path).HasValue) throw new IOException();
            byte[] bytes;
            // Only hold a protected handle while reading. Even if the clipboard
            // is busy, the temporary capture is released before calling OLE.
            using (var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.None, 8192,
                                             save ? FileOptions.None : FileOptions.DeleteOnClose))
            {
                if (!Native.SingleLink(file) || file.Length < 45 || file.Length > 96 * 1024 * 1024)
                    throw new InvalidDataException();
                bytes = new byte[(int)file.Length];
                for (int p = 0; p < bytes.Length; )
                {
                    int n = file.Read(bytes, p, bytes.Length - p);
                    if (n < 1) throw new EndOfStreamException();
                    p += n;
                }
            }
            PublishPng(bytes);
        }

        internal static void PublishPng(byte[] bytes)
        {
            uint width = Size(bytes, 16), height = Size(bytes, 20);
            if (Size(bytes, 0) != 0x89504e47 || Size(bytes, 4) != 0x0d0a1a0a ||
                Size(bytes, 8) != 13 || Size(bytes, 12) != 0x49484452 ||
                width == 0 || height == 0 || width > 16384 || height > 16384 ||
                width * height > 36000000) throw new InvalidDataException();

            using (var source = new MemoryStream(bytes, false))
            using (var decoded = Image.FromStream(source, false, true))
            using (var bitmap = new Bitmap(decoded))
            using (var png = new MemoryStream(bytes, false))
            using (var history = new MemoryStream(new byte[4]))
            using (var cloud = new MemoryStream(new byte[4]))
            {
                if (decoded.RawFormat.Guid != ImageFormat.Png.Guid ||
                    bitmap.Width != width || bitmap.Height != height) throw new InvalidDataException();
                var contents = new DataObject();
                contents.SetData("PNG", false, png);
                contents.SetImage(bitmap);
                contents.SetData("CanIncludeInClipboardHistory", false, history);
                contents.SetData("CanUploadToCloudClipboard", false, cloud);
                Clipboard.SetDataObject(contents, true, 3, 45);
            }
        }
    }
}
