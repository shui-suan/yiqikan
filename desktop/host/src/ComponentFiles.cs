// Windows x64, fixed release files only. Paths and URLs are never supplied by the page.
using System;
using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Security.Cryptography;
using System.Threading;
using System.Threading.Tasks;

namespace Yiqikan
{
    internal static class ComponentFiles
    {
        sealed class Pin
        {
            internal readonly string File, Version, ExecutableHash;
            internal readonly int ExecutableSize;
            internal readonly UpdateDownload.Asset Asset;

            internal Pin(string file, string version, string release, int size, string hash,
                         int extractedSize = 0, string extractedHash = null)
            {
                File = file;
                Version = version;
                Asset = new UpdateDownload.Asset { Url = "https://github.com/" + release, Size = size, Hash = hash };
                ExecutableSize = extractedSize == 0 ? size : extractedSize;
                ExecutableHash = extractedHash ?? hash;
            }
        }

        // mpv and yt-dlp must match packaging/online/setup_media.py. For Deno the
        // release digest and the .sha256sum asset both identify the same ZIP.
        static readonly Pin Mpv = new Pin("mpv.exe", "20261210",
            "shinchiro/mpv-winbuild-cmake/releases/download/20261210/mpv-x86_64-20261210-git-afd386480c.7z",
            34578079, "f91b579ecbbf620c7dcd4de100e5a79589fb5ea224e9d2e95c78c792d5eea63a",
            123271680, "96339a3869bdbaeb4dde87bd38bada73dfdd7ac36a9b8b3139a27d947e5dc1f0");
        static readonly Pin YtDlp = new Pin("yt-dlp.exe", "2026.10.21",
            "yt-dlp/yt-dlp/releases/download/2026.10.21/yt-dlp.exe",
            17880111, "33121d192d706e62f684a06f80918e3f3a8ba52ac3a65213b6951c39c7d9f555");
        static readonly Pin Deno = new Pin("deno.exe", "2.9.10",
            "denoland/deno/releases/download/v2.9.10/deno-x86_64-pc-windows-msvc.zip",
            44231544, "a450f28de01bcad49005eb4a1963883e871c19a0a1f642292882e5d079f3482d",
            101156128, "428008ea031e5de664a50d321e1f628bde45d6d40d333e861868b1af412340b2");

        static Pin Lookup(string id)
        {
            switch (id)
            {
                case "mpv": return Mpv;
                case "yt-dlp": return YtDlp;
                case "deno": return Deno;
                default: throw new ArgumentException("Unknown component");
            }
        }

        internal static string Version(string id) { return Lookup(id).Version; }
        internal static string Hash(string id) { return Lookup(id).ExecutableHash; }

        // Only fixed release filenames may be placed beside Yiqikan.exe.
        internal static string OfflinePath(string id)
        {
            return Path.Combine("offline", Path.GetFileName(Lookup(id).Asset.Url));
        }

        internal static string OfflineHint(string id)
        {
            return "离线时请在 Yiqikan.exe 旁放好 " + OfflinePath(id) + " 后重试。";
        }

        static bool AppDirectory(string app)
        {
            var flags = Native.LocalAttributes(app);
            return flags.HasValue && flags.Value.HasFlag(FileAttributes.Directory) &&
                string.Equals(Path.GetFileName(app), "app", StringComparison.OrdinalIgnoreCase);
        }

        static string Digest(Stream data)
        {
            using (var sha = SHA256.Create())
                return BitConverter.ToString(sha.ComputeHash(data)).Replace("-", "").ToLowerInvariant();
        }

        // Only genuine absence permits a new file. A broken link, unreadable
        // file or inaccessible parent must never be treated as absence.
        static string Inspect(string app, Pin pin, out string identity)
        {
            identity = null;
            if (!AppDirectory(app)) return "unsafe";
            string file = Path.Combine(app, pin.File);
            try
            {
                File.GetAttributes(file);
                var attrs = Native.LocalAttributes(file);
                if (!attrs.HasValue || attrs.Value.HasFlag(FileAttributes.Directory)) return "unsafe";
                using (var input = File.OpenRead(file))
                {
                    if (!Native.SingleLink(input) || input.Length > 256L * 1024 * 1024) return "unsafe";
                    identity = Digest(input);
                    return input.Length == pin.ExecutableSize && identity == pin.ExecutableHash ? "installed" : "mismatch";
                }
            }
            catch (FileNotFoundException) { return "missing"; }
            catch (IOException) { return "unsafe"; }
            catch (UnauthorizedAccessException) { return "unsafe"; }
        }

        internal static string Status(string app, string id)
        {
            string ignored;
            return Inspect(app, Lookup(id), out ignored);
        }

        // Windows tar handles both ZIP and 7z. Feed a verified, read-locked
        // archive to the system tool. Output goes only to an already open,
        // bounded stream, never to paths chosen by archive entries.
        static async Task Extract(string archive, Pin pin, Stream target, CancellationToken token)
        {
            string tar = Path.Combine(Environment.SystemDirectory, "tar.exe");
            if (!Native.LocalAttributes(tar).HasValue) throw new FileNotFoundException("tar.exe");
            var start = new ProcessStartInfo(tar, "-xOf \"" + archive + "\" " + pin.File) {
                WorkingDirectory = Environment.SystemDirectory, UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardOutput = true, RedirectStandardError = true, RedirectStandardInput = true
            };
            using (var process = Process.Start(start))
            {
                Action stop = () => { try { if (!process.HasExited) process.Kill(); } catch (Exception) { } };
                try
                {
                    process.StandardInput.Close();
                    process.BeginErrorReadLine();
                    using (token.Register(stop))
                    {
                        byte[] buffer = new byte[65536];
                        int length = 0;
                        while (true)
                        {
                            token.ThrowIfCancellationRequested();
                            int n = await process.StandardOutput.BaseStream.ReadAsync(buffer, 0, buffer.Length, token)
                                                 .ConfigureAwait(false);
                            if (n == 0) break;
                            if (n > pin.ExecutableSize - length) throw new InvalidDataException();
                            length += n;
                            target.Write(buffer, 0, n);
                        }
                        if (!process.WaitForExit(5000) || process.ExitCode != 0 || length != pin.ExecutableSize)
                            throw new InvalidDataException();
                    }
                }
                finally { stop(); }
            }
        }

        internal sealed class ConfirmationRequired : Exception { }
        internal sealed class OfflineRejected : Exception { }

        static bool Offline(string app, string id, Stream output, Action<long,long> progress, CancellationToken token)
        {
            var pin = Lookup(id);
            string file = Path.Combine(Path.GetDirectoryName(app), OfflinePath(id));
            string folder = Path.GetDirectoryName(file);
            // Check each level before probing the next. Never read through a
            // junction or silently download over a damaged offline selection.
            try
            {
                File.GetAttributes(folder);
                var attrs = Native.LocalAttributes(folder);
                if (!attrs.HasValue || !attrs.Value.HasFlag(FileAttributes.Directory)) throw new OfflineRejected();
                File.GetAttributes(file);
            }
            catch (FileNotFoundException) { return false; }
            catch (DirectoryNotFoundException) { return false; }
            var flags = Native.LocalAttributes(file);
            if (!flags.HasValue || flags.Value.HasFlag(FileAttributes.Directory)) throw new OfflineRejected();
            using (var input = File.OpenRead(file))
            {
                if (!Native.SingleLink(input) || input.Length != pin.Asset.Size || Digest(input) != pin.Asset.Hash)
                    throw new OfflineRejected();
                token.ThrowIfCancellationRequested();
                input.Position = 0;
                input.CopyTo(output);
                // Install checks the staged archive and extracted binary again.
                if (progress != null) progress(pin.Asset.Size, pin.Asset.Size);
            }
            return true;
        }

        // Retain the five-minute hard deadline across all attempts. A healthy
        // slow stream can run longer than the per-attempt inactivity timeout.
        static async Task Transfer(HttpClient client, string app, string id, Stream output,
                                   Action<long,long> progress, CancellationToken token)
        {
            token.ThrowIfCancellationRequested();
            if (Offline(app, id, output, progress, token)) return;
            var asset = Lookup(id).Asset;
            long reported = -1;
            var silence = TimeSpan.FromSeconds(30);
            for (int attempt = 1; ; attempt++)
            {
                token.ThrowIfCancellationRequested();
                var delay = TimeSpan.FromMilliseconds(attempt * 500);
                using (var idle = CancellationTokenSource.CreateLinkedTokenSource(token))
                {
                    idle.CancelAfter(silence);
                    try
                    {
                        await UpdateDownload.Copy(client, asset, output, (done, size) => {
                            idle.CancelAfter(silence);
                            if (progress != null && done > reported)
                            {
                                reported = done;
                                progress(done, size);
                            }
                        }, idle.Token, true).ConfigureAwait(false);
                        return;
                    }
                    catch (Exception ex)
                    {
                        token.ThrowIfCancellationRequested();
                        bool timeout = idle.IsCancellationRequested || ex is OperationCanceledException || ex is TimeoutException;
                        if (!timeout && !(ex is HttpRequestException)) throw;
                        var http = ex as UpdateDownload.ResponseError;
                        if (http != null)
                        {
                            if (http.Code != 408 && http.Code != 429 && (http.Code < 500 || http.Code >= 600)) throw;
                            if (http.Delay.TotalSeconds > 10) throw; // don't retry earlier than requested
                            if (http.Delay > delay) delay = http.Delay;
                        }
                        if (attempt >= 3)
                        {
                            if (timeout) throw new TimeoutException();
                            throw;
                        }
                    }
                }
                output.SetLength(0);
                output.Position = 0;
                await Task.Delay(delay, token).ConfigureAwait(false);
            }
        }

        internal static async Task Install(string app, string id, Action<long, long> progress, CancellationToken token,
                                           bool replace = false)
        {
            using (var client = new HttpClient(new HttpClientHandler {
                SslProtocols = System.Security.Authentication.SslProtocols.Tls12,
                AllowAutoRedirect = false, UseCookies = false, UseDefaultCredentials = false
            }))
            {
                client.DefaultRequestHeaders.UserAgent.ParseAdd("Yiqikan-Desktop");
                client.Timeout = TimeSpan.FromSeconds(60);
                await Install(client, app, id, progress, token, replace).ConfigureAwait(false);
            }
        }

        static void Discard(string file)
        {
            try { if (file != null && Native.LocalAttributes(file).HasValue) File.Delete(file); }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }

        internal static async Task Install(HttpClient client, string app, string id,
                                           Action<long, long> progress, CancellationToken token, bool replace = false)
        {
            token.ThrowIfCancellationRequested();
            Pin pin = Lookup(id);
            string original;
            string status = Inspect(app, pin, out original);
            if (status == "unsafe") throw new UnauthorizedAccessException();
            if (status == "mismatch" && !replace) throw new ConfirmationRequired();
            if (status == "installed")
            {
                if (progress != null) progress(pin.Asset.Size, pin.Asset.Size);
                return;
            }

            string destination = Path.Combine(app, pin.File);
            string temp = Path.Combine(app, ".component-" + Guid.NewGuid().ToString("N"));
            string staged = null, archive = null;
            using (var deadline = CancellationTokenSource.CreateLinkedTokenSource(token))
            {
                deadline.CancelAfter(TimeSpan.FromMinutes(5));
                var ct = deadline.Token;
                try
                {
                    using (var output = new FileStream(temp, FileMode.CreateNew, FileAccess.ReadWrite, FileShare.None))
                    {
                        staged = temp;
                        if (pin == YtDlp)
                            await Transfer(client, app, id, output, progress, ct).ConfigureAwait(false);
                        else
                        {
                            string name = temp + ".archive";
                            using (var input = new FileStream(name, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                            {
                                archive = name;
                                await Transfer(client, app, id, input, progress, ct).ConfigureAwait(false);
                            }
                            if (!Native.LocalAttributes(archive).HasValue) throw new UnauthorizedAccessException();
                            using (var file = File.OpenRead(archive))
                            {
                                if (!Native.SingleLink(file) || file.Length != pin.Asset.Size || Digest(file) != pin.Asset.Hash)
                                    throw new InvalidDataException();
                                await Extract(archive, pin, output, ct).ConfigureAwait(false);
                            }
                        }
                        output.Flush(true);
                        output.Position = 0;
                        if (!Native.SingleLink(output) || output.Length != pin.ExecutableSize ||
                            Digest(output) != pin.ExecutableHash) throw new InvalidDataException();
                        // Keep the staged image exclusively open during the second
                        // (potentially expensive) check of the destination.
                        ct.ThrowIfCancellationRequested();
                        string current;
                        if (Inspect(app, pin, out current) != status || current != original ||
                            !Native.LocalAttributes(staged).HasValue) throw new IOException("Component changed");
                    }
                    ct.ThrowIfCancellationRequested();
                    if (status == "missing") File.Move(staged, destination);
                    else File.Replace(staged, destination, null);
                    staged = null;
                }
                catch (Exception ex)
                {
                    token.ThrowIfCancellationRequested();
                    if (deadline.IsCancellationRequested || ex is OperationCanceledException) throw new TimeoutException();
                    throw;
                }
                finally
                {
                    Discard(archive);
                    Discard(staged);
                }
            }
        }
    }
}
