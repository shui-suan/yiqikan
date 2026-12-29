// Fetch the two exact release assets. Never accept a URL or output filename from a WebView.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace Yiqikan
{
    internal static class UpdateDownload
    {
        const string Metadata = "https://api.github.com/repos/shui-suan/yiqikan/releases/tags/";
        const string Assets = "https://github.com/shui-suan/yiqikan/releases/download/";
        const int MetadataLimit = 512 * 1024;
        const int ArchiveLimit = 256 * 1024 * 1024;
        static readonly Regex Tag = new Regex(@"\Av(?:0|[1-9][0-9]{0,6})(?:\.(?:0|[1-9][0-9]{0,6})){2}\z");

        internal static async Task<string> Fetch(string version, string zipPath, Action<long, long> progress,
                                                CancellationToken token)
        {
            using (var client = new HttpClient(new HttpClientHandler {
                SslProtocols = System.Security.Authentication.SslProtocols.Tls12,
                AllowAutoRedirect = false, UseCookies = false, UseDefaultCredentials = false
            }))
            {
                client.DefaultRequestHeaders.UserAgent.ParseAdd("Yiqikan-Desktop");
                client.Timeout = TimeSpan.FromSeconds(30); // response headers only
                return await Download(client, version, zipPath, progress, token).ConfigureAwait(false);
            }
        }

        static object Field(Dictionary<string, object> row, string key)
        {
            object value;
            return row != null && row.TryGetValue(key, out value) ? value : null;
        }

        internal sealed class Asset
        {
            public string Url, Hash;
            public int Size;
        }

        // Only component downloads ask for retry metadata. Never retain a
        // signed redirect URI, response body or other untrusted headers.
        internal sealed class ResponseError : HttpRequestException
        {
            internal readonly int Code;
            internal readonly TimeSpan Delay;

            internal ResponseError(HttpResponseMessage response)
            {
                Code = (int)response.StatusCode;
                var retry = response.Headers.RetryAfter;
                if (retry != null)
                    Delay = retry.Delta ?? (retry.Date.GetValueOrDefault() - DateTimeOffset.UtcNow);
            }
        }

        // Public previews are a supported release channel. Drafts, moved assets and
        // assets without an independent digest from the GitHub API are not.
        static Asset Find(object[] items, string version, string name, int limit)
        {
            Asset asset = null;
            foreach (var item in items)
            {
                var row = item as Dictionary<string, object>;
                if ((Field(row, "name") as string) != name) continue;
                var url = Assets + version + "/" + name;
                var size = Field(row, "size");
                var digest = Field(row, "digest") as string;
                if (asset != null || (Field(row, "state") as string) != "uploaded"
                    || (Field(row, "browser_download_url") as string) != url
                    || !(size is int) || (int)size <= 0 || (int)size > limit
                    || digest == null || !Regex.IsMatch(digest, @"\Asha256:[a-f0-9]{64}\z"))
                    throw new InvalidDataException();
                asset = new Asset { Url = url, Hash = digest.Substring(7), Size = (int)size };
            }
            if (asset == null) throw new InvalidDataException();
            return asset;
        }

        static async Task<HttpResponseMessage> Open(HttpClient client, string url, bool allowCdn,
                                                     CancellationToken token, bool component)
        {
            var uri = new Uri(url);
            for (int i = 0; ; i++)
            {
                var response = await client.GetAsync(uri, HttpCompletionOption.ResponseHeadersRead, token)
                                           .ConfigureAwait(false);
                if ((int)response.StatusCode == 200) return response;
                using (response)
                {
                    int code = (int)response.StatusCode;
                    if (code >= 400 && component) throw new ResponseError(response);
                    if (code >= 400) throw new HttpRequestException();
                    var target = response.Headers.Location;
                    if (!allowCdn || i >= 2 || (code != 302 && code != 303 && code != 307 && code != 308)
                        || target == null || !target.IsAbsoluteUri || target.Scheme != Uri.UriSchemeHttps
                        || !target.IsDefaultPort || target.UserInfo != "" || target.Fragment != ""
                        || (target.Host != "release-assets.githubusercontent.com"
                            && target.Host != "objects.githubusercontent.com"))
                        throw new InvalidDataException();
                    uri = target;
                }
            }
        }

        internal static async Task Copy(HttpClient client, Asset source, Stream output, Action<long, long> progress,
                               CancellationToken token, bool component = false)
        {
            bool asset = source.Hash != null;
            using (var response = await Open(client, source.Url, asset, token, component).ConfigureAwait(false))
            using (token.Register(response.Dispose)) // interrupt a blocked .NET Framework body read
            using (var hash = SHA256.Create())
            {
                var headers = response.Content.Headers;
                var length = headers.ContentLength;
                if (headers.ContentEncoding.Count != 0 || length > source.Size || (asset && length.HasValue && length != source.Size))
                    throw new InvalidDataException();
                var timer = Stopwatch.StartNew();
                var buffer = new byte[65536];
                long done = 0;
                if (progress != null) progress(0, source.Size);
                token.ThrowIfCancellationRequested();
                using (var input = await response.Content.ReadAsStreamAsync().ConfigureAwait(false))
                {
                    while (true)
                    {
                        token.ThrowIfCancellationRequested();
                        int n;
                        try { n = await input.ReadAsync(buffer, 0, buffer.Length, token).ConfigureAwait(false); }
                        catch (IOException ex)
                        {
                            // A network read failed. A local disk write failure
                            // below must NOT trigger another component download.
                            if (component) throw new HttpRequestException("Interrupted body", ex);
                            throw;
                        }
                        if (n == 0) break;
                        done += n;
                        if (done > source.Size) throw new InvalidDataException();
                        hash.TransformBlock(buffer, 0, n, buffer, 0);
                        output.Write(buffer, 0, n);
                        if (progress != null && done < source.Size && timer.ElapsedMilliseconds >= 150)
                        {
                            timer.Restart();
                            progress(done, source.Size);
                        }
                    }
                }
                if (!asset) return;
                hash.TransformFinalBlock(buffer, 0, 0);
                if (done != source.Size || BitConverter.ToString(hash.Hash).Replace("-", "").ToLowerInvariant() != source.Hash)
                    throw new InvalidDataException();
                if (progress != null) progress(done, done);
            }
        }

        static async Task<string> Text(HttpClient client, Asset source, CancellationToken token)
        {
            using (var output = new MemoryStream())
            {
                await Copy(client, source, output, null, token).ConfigureAwait(false);
                return new UTF8Encoding(false, true).GetString(output.ToArray());
            }
        }

        internal static async Task<string> Download(HttpClient client, string version, string zipPath,
                                                     Action<long, long> progress, CancellationToken token)
        {
            if (version == null || !Tag.IsMatch(version)) throw new InvalidDataException();
            bool created = false;
            using (var timeout = CancellationTokenSource.CreateLinkedTokenSource(token))
            {
                timeout.CancelAfter(TimeSpan.FromMinutes(5));
                var ct = timeout.Token;
                try
                {
                    ct.ThrowIfCancellationRequested();
                    var meta = new Asset { Url = Metadata + version, Size = MetadataLimit };
                    string json = await Text(client, meta, ct).ConfigureAwait(false);
                    var parser = new JavaScriptSerializer { MaxJsonLength = MetadataLimit, RecursionLimit = 20 };
                    var release = parser.DeserializeObject(json) as Dictionary<string, object>;
                    var items = Field(release, "assets") as object[];
                    if (items == null || !false.Equals(Field(release, "draft"))
                        || (Field(release, "tag_name") as string) != version) throw new InvalidDataException();
                    string name = "Yiqikan-" + version + "-Win64-Online.zip";
                    var zip = Find(items, version, name, ArchiveLimit);
                    var checksum = Find(items, version, name + ".sha256", 1024);
                    string text = await Text(client, checksum, ct).ConfigureAwait(false);
                    if (!Regex.IsMatch(text, @"\A" + zip.Hash + "  " + Regex.Escape(name) + @"(?:\r?\n)?\z"))
                        throw new InvalidDataException();
                    ct.ThrowIfCancellationRequested();
                    using (var file = new FileStream(zipPath, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                    {
                        created = true;
                        await Copy(client, zip, file, progress, ct).ConfigureAwait(false);
                        file.Flush(true);
                    }
                    ct.ThrowIfCancellationRequested();
                    return zip.Hash;
                }
                catch (Exception ex)
                {
                    if (created) File.Delete(zipPath);
                    token.ThrowIfCancellationRequested();
                    if (ct.IsCancellationRequested || ex is OperationCanceledException) throw new TimeoutException();
                    if (ex is ArgumentException || ex is InvalidOperationException || ex is FormatException)
                        throw new InvalidDataException();
                    throw;
                }
            }
        }
    }
}
