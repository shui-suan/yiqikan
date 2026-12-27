// Desktop-only release notifications. The two WebViews share this one check.
using System;
using System.Collections.Generic;
using System.Net.Http;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace Yiqikan
{
    sealed class UpdateNotice : IDisposable
    {
        const string Releases = "https://api.github.com/repos/shui-suan/yiqikan/releases?per_page=10";
        const string Project = "https://github.com/shui-suan/yiqikan/releases/";
        const int Limit = 512 * 1024;
        static readonly Regex Tag = new Regex(@"\Av(?:0|[1-9][0-9]{0,6})(?:\.(?:0|[1-9][0-9]{0,6})){2}\z");
        readonly string current;
        readonly Action changed;
        readonly UpdateInstall install;
        readonly Action<object> progress;
        public bool Busy { get { return install.Busy; } }
        CancellationTokenSource running;
        public bool Enabled { get; private set; }
        public string Available { get; private set; }

        public UpdateNotice(string version, Action changed, Action quit = null, Action<object> progress = null)
        {
            if (Tag.IsMatch("v" + version)) current = "v" + version;
            this.changed = changed;
            this.progress = progress;
            install = new UpdateInstall(current, OnProgress, quit);
        }

        public object State()
        {
            if (current == null) return null;
            var state = install.State();
            state["current"] = current;
            state["enabled"] = Enabled;
            state["available"] = Available;
            return state;
        }

        void OnProgress()
        {
            if (!Enabled) return;
            if (progress != null) progress(State());
            changed();
        }

        public object Request(string command, Dictionary<string, object> payload)
        {
            bool cancel = command == "window.update_cancel";
            bool auto = payload.ContainsKey("install");
            if (payload.Count != (cancel ? 0 : auto ? 2 : 1) ||
                (auto && (command != "window.update_start" || !(payload["install"] is bool))) ||
                (!cancel && !(Json.Get(payload, "version") is string)))
                throw new AppError("BAD_REQUEST", "只接受已检查的发布版本。");
            string target = Json.Str(payload, "version");
            if (!cancel && Page(target) == null) throw new AppError("NOT_FOUND", "更新信息已变化，请重新检查。");
            install.Request(command, target, Json.Bool(payload, "install"));
            return State();
        }

        // Do not trust an arbitrary URL from a page, plugin, asset or release description.
        public string Page(string expected)
        {
            return Enabled && Available != null && Available == expected ? Project + "tag/" + Available : null;
        }

        internal static string Newest(string json, string installed)
        {
            if (installed == null || !Tag.IsMatch(installed)) return null;
            var reader = new JavaScriptSerializer { MaxJsonLength = Limit, RecursionLimit = 20 };
            var rows = reader.DeserializeObject(json) as object[];
            if (rows == null) throw new FormatException();
            var best = new Version(installed.Substring(1));
            string found = null;
            foreach (var item in rows)
            {
                var release = Json.Dict(item);
                string tag = Json.Str(release, "tag_name");
                if (!false.Equals(Json.Get(release, "draft")) || tag == null || !Tag.IsMatch(tag)) continue;
                // Published previews are the normal release channel for Yiqikan.
                var candidate = new Version(tag.Substring(1));
                var assets = Json.Get(release, "assets") as object[];
                if (candidate <= best || assets == null) continue;
                foreach (var entry in assets)
                {
                    var asset = Json.Dict(entry);
                    string name = Json.Str(asset, "name");
                    if ((name == "Yiqikan-" + tag + "-Win64-Online.zip" || name == "Yiqikan-" + tag + "-Win64-Offline.zip")
                        && Json.Str(asset, "state") == "uploaded" && Json.Num(asset, "size", 0) > 0
                        && Json.Str(asset, "browser_download_url") == Project + "download/" + tag + "/" + name)
                    {
                        best = candidate;
                        found = tag;
                        break;
                    }
                }
            }
            return found;
        }

        internal static async Task<string> Fetch(string installed, CancellationToken token)
        {
            using (var client = new HttpClient(new HttpClientHandler {
                // The inbox C# compiler targets a runtime whose default may still be TLS 1.0.
                SslProtocols = System.Security.Authentication.SslProtocols.Tls12,
                AllowAutoRedirect = false, UseCookies = false, UseDefaultCredentials = false
            }))
            {
                client.DefaultRequestHeaders.UserAgent.ParseAdd("Yiqikan-Desktop");
                client.DefaultRequestHeaders.Accept.ParseAdd("application/vnd.github+json");
                client.Timeout = TimeSpan.FromSeconds(12);
                client.MaxResponseContentBufferSize = Limit;
                using (var reply = await client.GetAsync(Releases, token).ConfigureAwait(false))
                {
                    reply.EnsureSuccessStatusCode();
                    return Newest(await reply.Content.ReadAsStringAsync().ConfigureAwait(false), installed);
                }
            }
        }

        public void Start(bool enabled, bool startup)
        {
            if (Busy) throw new AppError("UPDATE_BUSY", "请先完成或取消当前更新。");
            StopWatching();
            Enabled = enabled && current != null;
            if (!Enabled) return;
            running = new CancellationTokenSource();
            Watch(running.Token, startup);
        }

        async void Watch(CancellationToken token, bool startup)
        {
            try
            {
                if (startup) await Task.Delay(12000, token);
                while (!token.IsCancellationRequested)
                {
                    string next = null;
                    var interval = TimeSpan.FromHours(6);
                    try
                    {
                        // Even proxy discovery and DNS must stay off the window thread.
                        next = await Task.Run(() => Fetch(current, token), token);
                    }
                    catch (Exception) { interval = TimeSpan.FromMinutes(30); }
                    if (token.IsCancellationRequested) return;
                    if (!Busy && Available != next)
                    {
                        Available = next;
                        changed();
                    }
                    await Task.Delay(interval, token);
                }
            }
            catch (OperationCanceledException) { }
            catch (Exception e) { Log.Write("update notice: " + e.GetType().Name); }
        }

        public void Dispose()
        {
            StopWatching();
            install.Dispose();
        }

        void StopWatching()
        {
            Enabled = false;
            Available = null;
            if (running == null) return;
            running.Cancel();
            running.Dispose();
            running = null;
        }
    }
}
