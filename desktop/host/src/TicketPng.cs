using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Windows.Forms;

namespace Yiqikan
{
    // The WebView supplies a single 2x, 8-bit RGBA ticket. Names and paths
    // always come from the native dialog. This never crosses the mpv bridge.
    static class TicketPng
    {
        const int Width = 1440, Height = 864, Limit = 2 * 1024 * 1024;

        static AppError Invalid()
        {
            return new AppError("INVALID_PNG", "票图需要是 1440 × 864 像素、2 MB 以内的 PNG");
        }

        public static string Payload(Dictionary<string, object> payload)
        {
            var value = Json.Str(payload, "png");
            if (payload.Count != 1 || value == null || value.Length > (Limit + 2) / 3 * 4 ||
                value.Length % 4 != 0 || !value.StartsWith("iVBORw0KGgo", StringComparison.Ordinal))
                throw Invalid();
            return value;
        }

        static uint Word(byte[] b, int i)
        {
            return ((uint)b[i] << 24) | ((uint)b[i + 1] << 16) | ((uint)b[i + 2] << 8) | b[i + 3];
        }

        // Accept only the canvas encoding. Reject other dimensions before the
        // decoder allocates anything. Re-encode the pixels to discard metadata.
        public static byte[] Encode(string png)
        {
            try
            {
                if (png == null || png.Length > (Limit + 2) / 3 * 4) throw Invalid();
                byte[] raw = Convert.FromBase64String(png);
                if (raw.Length < 57 || raw.Length > Limit || Word(raw, 0) != 0x89504e47 ||
                    Word(raw, 4) != 0x0d0a1a0a || Word(raw, 8) != 13 || Word(raw, 12) != 0x49484452 ||
                    Word(raw, 16) != Width || Word(raw, 20) != Height || Word(raw, 24) != 0x08060000 ||
                    raw[28] != 0 || Word(raw, raw.Length - 12) != 0 || Word(raw, raw.Length - 8) != 0x49454E44 ||
                    Word(raw, raw.Length - 4) != 0xAE426082) throw Invalid();
                // Disallow animation, text and profiles, including compressed
                // ancillary chunks. Chromium optionally writes sRGB and pHYs.
                int end = raw.Length - 12;
                bool found = false;
                for (int at = 33; at < end;)
                {
                    if (end - at < 12 || Word(raw, at) > end - at - 12) throw Invalid();
                    int size = (int)Word(raw, at);
                    uint tag = Word(raw, at + 4);
                    if (tag == 0x49444154) found = true;
                    else if (found || !((tag == 0x73524742 && size == 1) ||
                                        (tag == 0x70485973 && size == 9) ||
                                        (tag == 0x67414D41 && size == 4) ||
                                        (tag == 0x6348524D && size == 32))) throw Invalid();
                    at += 12 + size;
                }
                if (!found) throw Invalid();
                using (var stream = new MemoryStream(raw, false))
                using (var image = Image.FromStream(stream, false, true))
                using (var output = new MemoryStream())
                {
                    if (image.RawFormat.Guid != ImageFormat.Png.Guid ||
                        image.Width != Width || image.Height != Height) throw Invalid();
                    using (var clean = new Bitmap(image)) clean.Save(output, ImageFormat.Png);
                    if (output.Length > Limit) throw Invalid();
                    return output.ToArray();
                }
            }
            catch (Exception) { throw Invalid(); }
        }

        public static object Copy(byte[] data)
        {
            try { FrameClipboard.PublishPng(data); }
            catch (Exception) { throw new AppError("CLIPBOARD_FAILED", "票图未能复制，请重试或存成票图"); }
            return Json.Obj("clipboard", true);
        }

        public static object Save(IWin32Window owner, byte[] data)
        {
            return SaveWith(data, delegate {
                using (var d = new SaveFileDialog {
                    Title = "保存电影票", Filter = "PNG 图片 (*.png)|*.png",
                    FileName = "一起看-电影票.png", DefaultExt = "png", RestoreDirectory = true,
                    DereferenceLinks = false, OverwritePrompt = false
                })
                    return d.ShowDialog(owner) == DialogResult.OK ? d.FileName : null;
            }, delegate {
                return MessageBox.Show(owner, "要用这张电影票替换已有的图片吗？", "保存电影票",
                    MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) == DialogResult.Yes;
            });
        }

        internal static object SaveWith(byte[] data, Func<string> choose, Func<bool> confirm)
        {
            try
            {
                string path = choose();
                var cancelled = Json.Obj("saved", false, "cancelled", true);
                if (path == null) return cancelled;
                bool replace = TicketFile.CheckDestination(path, ".png");
                if (replace && !confirm()) return cancelled;
                if (replace && !TicketFile.CheckDestination(path, ".png")) throw new IOException();
                TicketFile.WriteAtomic(path, replace, data);
                return Json.Obj("saved", true, "cancelled", false);
            }
            catch (AppError) { throw; }
            catch (Exception) { throw new AppError("SAVE_FAILED", "票图保存失败，请换一个文件夹再试"); }
        }
    }
}
