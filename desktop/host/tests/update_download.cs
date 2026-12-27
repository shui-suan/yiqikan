using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using Yiqikan;

static class UpdateDownloadChecks
{
    const string Version = "v0.13.0";
    const string Name = "Yiqikan-v0.13.0-Win64-Online.zip";
    const string Api = "https://api.github.com/repos/shui-suan/yiqikan/releases/tags/v0.13.0";
    const string Assets = "https://github.com/shui-suan/yiqikan/releases/download/v0.13.0/";
    const string Cdn = "https://release-assets.githubusercontent.com/file";
    const string FileName = "update.zip";
    const string Published = "606c903292f668e0073afa544bc785b862547570ec5e5d8e1421b4baafcc60b9";
    static readonly byte[] Data = Encoding.ASCII.GetBytes("expected archive bytes");

    static string Digest(byte[] data)
    {
        using (var alg = SHA256.Create())
            return BitConverter.ToString(alg.ComputeHash(data)).Replace("-", "").ToLowerInvariant();
    }

    static void Assert(bool ok)
    {
        if (!ok) throw new Exception("unexpected result");
    }

    sealed class Fake : HttpMessageHandler
    {
        internal int Calls;
        internal string Mode;
        internal string Redirect = Cdn;

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Calls++;
            var url = request.RequestUri.AbsoluteUri;
            Assert(request.Method == HttpMethod.Get && request.Headers.Authorization == null
                && !request.Headers.Contains("Cookie") && !request.Headers.Contains("Referer"));
            if (Mode == "timeout") throw new TaskCanceledException();
            if (Mode == "error") return Task.FromResult(new HttpResponseMessage(HttpStatusCode.Forbidden));
            var response = new HttpResponseMessage(HttpStatusCode.OK);
            string hash = Digest(Data);
            var sidecar = Encoding.UTF8.GetBytes(hash + "  " + (Mode == "wrong name" ? "offline.zip" : Name) + "\r\n");
            if (url == Api)
            {
                var zip = new { name = Name, digest = "sha256:" + hash, state = "uploaded",
                    size = Mode == "huge" ? Int32.MaxValue : Data.Length,
                    browser_download_url = Assets + Name + (Mode == "url" ? "?extra" : "") };
                var sha = new { name = Name + ".sha256", digest = "sha256:" + Digest(sidecar),
                    size = sidecar.Length, state = "uploaded", browser_download_url = Assets + Name + ".sha256" };
                var assets = new List<object> { zip };
                if (Mode != "missing") assets.Add(sha);
                if (Mode == "duplicate") assets.Add(zip);
                var meta = new { draft = Mode == "draft", prerelease = true, assets,
                    tag_name = Mode == "tag" ? "v0.14.0" : Version };
                response.Content = new StringContent(Mode == "malformed" ? "{" : new JavaScriptSerializer().Serialize(meta));
            }
            else if (url == Assets + Name + ".sha256")
            {
                if (Mode == "checksum") sidecar[1] ^= 1;
                response.Content = new ByteArrayContent(sidecar);
            }
            else if (url == Assets + Name || (url == Cdn && Mode == "loop"))
            {
                response.StatusCode = HttpStatusCode.Found;
                response.Headers.Location = new Uri(Redirect, UriKind.RelativeOrAbsolute);
            }
            else if (url == Cdn)
            {
                var body = (byte[])Data.Clone();
                if (Mode == "corrupt") body[0] ^= 1;
                if (Mode == "short") Array.Resize(ref body, body.Length - 1);
                if (Mode == "long") Array.Resize(ref body, body.Length + 1);
                response.Content = new ByteArrayContent(body);
                if (Mode == "long") response.Content.Headers.ContentLength = Data.Length;
            }
            else throw new Exception("unexpected outbound request");
            return Task.FromResult(response);
        }
    }

    static void Reject<T>(Fake fake, string tag = Version) where T : Exception
    {
        using (var client = new HttpClient(fake))
        {
            try
            {
                UpdateDownload.Download(client, tag, FileName, null, CancellationToken.None).GetAwaiter().GetResult();
                throw new Exception("unexpected success");
            }
            catch (T)
            {
                Assert(!File.Exists(FileName));
                Console.WriteLine("PASS {0} ({1})", fake.Mode, typeof(T).Name);
            }
        }
    }

    static void Cancel(bool live)
    {
        using (var source = new CancellationTokenSource())
        using (var client = new HttpClient(new Fake()))
        {
            bool stopped = false;
            Action<long, long> progress = delegate(long done, long total) {
                if (!live || done > 0)
                {
                    stopped = true;
                    source.Cancel();
                    Console.WriteLine("Cancel requested at {0}/{1}", done, total);
                }
            };
            try
            {
                var task = live ? UpdateDownload.Fetch(Version, FileName, progress, source.Token)
                                : UpdateDownload.Download(client, Version, FileName, progress, source.Token);
                task.GetAwaiter().GetResult();
                throw new Exception("cancellation ignored");
            }
            catch (OperationCanceledException)
            {
                Assert(stopped && !File.Exists(FileName));
                Console.WriteLine("PASS cancellation and cleanup (live={0})", live);
            }
        }
    }

    static void Success(bool live)
    {
        using (var client = new HttpClient(new Fake()))
        {
            long previous = -1, count = 0, size = live ? 15722656 : Data.Length;
            Action<long, long> progress = delegate(long done, long total) {
                Assert(done > previous && done <= total && total == size && (count != 0 || done == 0));
                previous = done;
                count++;
            };
            var task = live ? UpdateDownload.Fetch(Version, FileName, progress, CancellationToken.None)
                            : UpdateDownload.Download(client, Version, FileName, progress, CancellationToken.None);
            string hash = task.GetAwaiter().GetResult();
            Assert(hash == (live ? Published : Digest(Data)) && hash == Digest(File.ReadAllBytes(FileName)));
            Assert(previous == size && count >= 2);
            Console.WriteLine("PASS {0} {1} bytes, {2} progress callbacks, sha256={3}",
                live ? Name : "offline", size, count, hash);
            File.Delete(FileName);
        }
    }

    static void Main(string[] args)
    {
        foreach (string tag in new[] { null, "0.13.0", "v0.13.0\n", "v0.13.0/..", "v00.13.0", "v0.13.0?x" })
        {
            var fake = new Fake { Mode = "invalid version" };
            Reject<InvalidDataException>(fake, tag);
            Assert(fake.Calls == 0);
        }
        foreach (string redirect in new[] { Cdn.Replace("https:", "http:"), Cdn.Replace(".com/", ".com.evil/"),
            Cdn.Replace(".com/", ".com:444/"), Cdn.Replace("https://", "https://user@"), "/relative", Cdn + "#x" })
            Reject<InvalidDataException>(new Fake { Mode = "redirect", Redirect = redirect });
        foreach (string mode in new[] { "draft", "tag", "malformed", "url", "missing", "duplicate", "huge",
            "checksum", "wrong name", "corrupt", "short", "long", "loop" })
            Reject<InvalidDataException>(new Fake { Mode = mode });
        Reject<TimeoutException>(new Fake { Mode = "timeout" });
        Reject<HttpRequestException>(new Fake { Mode = "error" });
        File.WriteAllText(FileName, "existing");
        using (var client = new HttpClient(new Fake()))
        {
            try
            {
                UpdateDownload.Download(client, Version, FileName, null, CancellationToken.None).GetAwaiter().GetResult();
                throw new Exception("overwrite");
            }
            catch (IOException) { Assert(File.ReadAllText(FileName) == "existing"); }
        }
        File.Delete(FileName);
        Console.WriteLine("PASS existing file untouched");
        Cancel(false);
        Success(false);
        if (args.Length > 0) { Cancel(true); Success(true); }
    }
}
