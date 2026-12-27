using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Threading;
using System.Threading.Tasks;
using Yiqikan;

class ComponentChecks
{
    const string Ytdlp = "https://github.com/yt-dlp/yt-dlp/releases/download/2026.10.21/yt-dlp.exe";
    static readonly string App = Path.GetFullPath("app");
    static readonly string Tool = Path.Combine(App, "yt-dlp.exe");

    static void Check(bool ok, string detail)
    {
        if (!ok) throw new Exception(detail);
    }

    sealed class Fake : HttpMessageHandler
    {
        internal int Calls;
        internal string Mode;
        internal string Redirect;

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Check(++Calls == 1 && request.Method == HttpMethod.Get && request.RequestUri.AbsoluteUri == Ytdlp,
                  "untrusted outbound request");
            Check(!request.Headers.Contains("Cookie") && request.Headers.Authorization == null, "unexpected credentials");
            var reply = new HttpResponseMessage();
            if (Redirect != null)
            {
                reply.StatusCode = HttpStatusCode.Found;
                reply.Headers.Location = new Uri(Redirect, UriKind.RelativeOrAbsolute);
            }
            else if (Mode == "network") reply.StatusCode = HttpStatusCode.Forbidden;
            else if (Mode == "valid") reply.Content = new ByteArrayContent(File.ReadAllBytes("valid.exe"));
            else
            {
                reply.Content = new ByteArrayContent(new byte[Mode == "wrong hash" ? 17880111 : 1]);
                if (Mode == "oversize") reply.Content.Headers.ContentLength = 17880112;
                if (Mode == "short read") reply.Content.Headers.ContentLength = 17880111;
            }
            return Task.FromResult(reply);
        }
    }

    static void Reject<T>(Fake fake, string id = "yt-dlp", Action<long,long> progress = null,
                           CancellationToken token = default(CancellationToken)) where T : Exception
    {
        try
        {
            using (var client = new HttpClient(fake))
                ComponentFiles.Install(client, App, id, progress, token, true).GetAwaiter().GetResult();
        }
        catch (T)
        {
            Check(Directory.GetFiles(App, ".component-*").Length == 0, "partial file retained");
            return;
        }
        throw new Exception("expected rejection: " + typeof(T).Name);
    }

    static void Main(string[] args)
    {
        foreach (string id in new[] { "yt-dlp", "deno", "mpv" })
        {
            Check(ComponentFiles.Status(App, id) == "missing", "new app");
            Check(ComponentFiles.Version(id).Length > 0 && ComponentFiles.Hash(id).Length == 64, "pins");
        }
        foreach (string bad in new[] { null, "", "../mpv", "deno.exe", "MPV", "C:\\mpv", "https://example.org" })
            Reject<ArgumentException>(new Fake(), bad);
        foreach (string dir in new[] { "", "..", @"\\example.invalid\share\app", @"\\?\C:\app", "app", Path.GetFullPath("../alias/app") })
            Check(ComponentFiles.Status(dir, "mpv") == "unsafe", "unsafe folder");

        File.WriteAllText(Tool, "original");
        Check(ComponentFiles.Status(App, "yt-dlp") == "mismatch", "incorrect file should be repairable");
        var unconfirmed = new Fake();
        using (var client = new HttpClient(unconfirmed))
        {
            try
            {
                ComponentFiles.Install(client, App, "yt-dlp", null, CancellationToken.None).GetAwaiter().GetResult();
                throw new Exception("replacement needs user consent");
            }
            catch (ComponentFiles.ConfirmationRequired) { }
        }
        Check(unconfirmed.Calls == 0, "unconfirmed replacement must not download anything");
        foreach (string target in new[] { "https://example.com/asset", "https://release-assets.githubusercontent.com.evil/file",
            "http://objects.githubusercontent.com/file", "https://user@objects.githubusercontent.com/file", "/local",
            "https://objects.githubusercontent.com:444/file", "file:///C:/temp" })
            Reject<InvalidDataException>(new Fake { Redirect = target });
        foreach (string mode in new[] { "short read", "oversize", "wrong hash" })
            Reject<InvalidDataException>(new Fake { Mode = mode });
        Reject<HttpRequestException>(new Fake { Mode = "network" });
        using (var cancel = new CancellationTokenSource())
            Reject<OperationCanceledException>(new Fake { Mode = "short read" }, "yt-dlp", (n, size) => cancel.Cancel(), cancel.Token);
        Check(File.ReadAllText(Tool) == "original", "failed download changed the old file");
        Console.WriteLine("PASS IDs, local folder, trusted network, size, digest, cancellation, old binary preserved");

        File.Move(Path.Combine(App, "hold"), Path.Combine(App, "mpv.exe"));
        Check(ComponentFiles.Status(App, "mpv") == "unsafe", "hard link");
        Reject<UnauthorizedAccessException>(new Fake(), "mpv");
        File.Delete(Path.Combine(App, "mpv.exe"));
        Check(File.ReadAllText("outside") == "outside", "changed outside file");
        Directory.CreateDirectory(Path.Combine(App, "deno.exe"));
        Reject<UnauthorizedAccessException>(new Fake(), "deno");
        Directory.Delete(Path.Combine(App, "deno.exe"));
        Console.WriteLine("PASS hard link, reparse and directory rejection");

        if (File.Exists("valid.exe"))
        {
            // Simulate two setup windows racing to install the same component.
            Reject<IOException>(new Fake { Mode = "valid" }, "yt-dlp", (n, size) =>
            {
                if (n == size) File.WriteAllText(Tool, "changed meanwhile");
            });
            Check(File.ReadAllText(Tool) == "changed meanwhile", "stale replacement");
            using (var client = new HttpClient(new Fake { Mode = "valid" }))
                ComponentFiles.Install(client, App, "yt-dlp", null, CancellationToken.None, true).GetAwaiter().GetResult();
            Check(ComponentFiles.Status(App, "yt-dlp") == "installed", "repair");
            var offline = new Fake();
            using (var client = new HttpClient(offline))
                ComponentFiles.Install(client, App, "yt-dlp", null, CancellationToken.None).GetAwaiter().GetResult();
            Check(offline.Calls == 0, "re-downloaded good binary");
            Console.WriteLine("PASS concurrent edit preserved, atomic repair, verified installation reused offline");
        }

        if (Array.IndexOf(args, "--live") < 0) return;
        File.WriteAllText(Tool, "damaged");
        foreach (string id in new[] { "yt-dlp", "mpv", "deno" })
        {
            var elapsed = Stopwatch.StartNew();
            long previous = 0, length = 0;
            int callbacks = 0;
            ComponentFiles.Install(App, id, (done, total) =>
            {
                Check(done >= previous && done <= total && (length == 0 || total == length), "progress");
                previous = done;
                length = total;
                callbacks++;
            }, CancellationToken.None, true).GetAwaiter().GetResult();
            Check(length > 0 && previous == length && callbacks >= 2, "missing progress");
            Check(ComponentFiles.Status(App, id) == "installed", "live component hash");
            Console.WriteLine("PASS {0} {1}, {2} bytes, {3} events, {4:F2}s, {5}",
                id, ComponentFiles.Version(id), length, callbacks, elapsed.Elapsed.TotalSeconds, ComponentFiles.Hash(id));
        }
        Check(Directory.GetFiles(App).Length == 3, "unexpected extraction");
    }
}
