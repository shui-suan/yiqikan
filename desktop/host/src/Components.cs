using System;
using System.Collections.Generic;
using System.IO;
using System.Net.Http;
using System.Threading;
using System.Threading.Tasks;

namespace Yiqikan
{
    // One UI-thread coordinator for both WebViews. Only the worker touches disk or the network.
    internal sealed class Components : IDisposable
    {
        static readonly string Root = Path.GetFullPath(AppDomain.CurrentDomain.BaseDirectory);
        static readonly string App = Path.Combine(Root, "app");
        static readonly string[] Binaries = { "mpv", "yt-dlp", "deno" };
        readonly Settings settings;
        readonly Func<string, Task<bool>> reload;
        readonly Action<object> notify;
        readonly BrowserLink browser = new BrowserLink(App, Microsoft.Win32.Registry.CurrentUser);
        CancellationTokenSource current;
        Task<Dictionary<string,object>> inventory;
        string id, phase = "idle";
        long received, total;
        object error;
        bool live, disposed;

        internal static bool Standard(Settings s)
        {
            return string.Equals(s.BundledMpv, Path.Combine(App, "mpv.exe"), StringComparison.OrdinalIgnoreCase)
                && string.Equals(s.Ui, Path.Combine(Root, "interface"), StringComparison.OrdinalIgnoreCase)
                && string.Equals(s.Data, Path.Combine(Root, "data"), StringComparison.OrdinalIgnoreCase)
                && Native.LocalAttributes(App).HasValue;
        }

        internal Components(Settings s, Func<string,Task<bool>> reload, Action<object> notify)
        {
            settings = s;
            Available = Standard(s);
            this.reload = reload;
            this.notify = notify;
        }

        internal bool Available { get; private set; }
        internal bool Busy { get { return current != null; } }
        bool Cancellable { get { return Busy && id != "browser" && (phase == "checking" || phase == "downloading"); } }
        bool Builtin { get { return string.Equals(settings.BundledMpv, settings.Mpv, StringComparison.OrdinalIgnoreCase); } }

        object State()
        {
            return Json.Obj("id", id, "phase", phase, "received", received, "total", total,
                "cancellable", Cancellable, "error", error, "active", live,
                "restart_required", phase == "done" && !live && id != "browser" && (id == "mpv" || !settings.External));
        }

        Dictionary<string,object> Inspect()
        {
            var items = new List<object>();
            string resolver = "missing";
            foreach (var key in Binaries)
            {
                string status = ComponentFiles.Status(App, key);
                items.Add(Json.Obj("id", key, "status", status, "version", ComponentFiles.Version(key)));
                if (key == "yt-dlp")
                {
                    if (status == "installed") resolver = "bundled";
                    else if (!settings.External && !Builtin && PlayerChoice.Extractor(settings.BundledMpv, settings.Mpv) != null)
                        resolver = "adjacent";
                }
            }
            items.Add(browser.Status());
            return Json.Obj("items", items, "engine", settings.Engine, "builtin_active", Builtin, "resolver_source", resolver);
        }

        static AppError Invalid()
        {
            return new AppError("BAD_REQUEST", "只接受内置组件和固定操作。");
        }

        internal static void Validate(string type, Dictionary<string,object> p)
        {
            if (type == "window.components" && p.Count == 0) return;
            string key = Json.Str(p, "id");
            if (key != "browser" && Array.IndexOf(Binaries, key) < 0) throw Invalid();
            switch (type)
            {
                case "window.component_install":
                    if (p.Count == 1 || (p.Count == 2 && Json.Get(p, "replace") is bool)) return;
                    break;
                case "window.component_remove":
                    if (key == "browser" && p.Count == 1) return;
                    break;
                case "window.component_cancel":
                    if (key != "browser" && p.Count == 1) return;
                    break;
            }
            throw Invalid();
        }

        internal async Task<object> Request(string type, Dictionary<string,object> p)
        {
            Validate(type, p);
            if (!Available || disposed) throw new AppError("COMPONENT_UNAVAILABLE", "请使用完整便携包。");
            if (type == "window.components")
            {
                if (inventory == null || inventory.IsCompleted) inventory = Task.Run(() => Inspect());
                var result = new Dictionary<string, object>(await inventory);
                result["task"] = State();
                return result;
            }
            if (type == "window.component_cancel")
            {
                if (!Cancellable || id != Json.Str(p, "id"))
                    throw new AppError("COMPONENT_STATE", "当前没有可取消的下载。");
                phase = "cancelling";
                current.Cancel();
                notify(State());
                return State();
            }
            if (Busy) throw new AppError("COMPONENT_BUSY", "请等待当前组件操作结束。");
            id = Json.Str(p, "id");
            received = total = 0;
            live = false;
            error = null;
            phase = id == "browser" ? "registering" : "checking";
            current = new CancellationTokenSource();
            notify(State());
            Run(current, type == "window.component_remove", Json.Bool(p, "replace"));
            return State();
        }

        void Fail(string code, string message)
        {
            error = Json.Obj("code", code, "message", message);
            phase = "failed";
        }

        void DownloadFailed(string code, string message)
        {
            Fail(code, id == "browser" ? message : message + ComponentFiles.OfflineHint(id));
        }

        async void Run(CancellationTokenSource job, bool remove, bool replace)
        {
            try
            {
                if (id == "browser")
                {
                    await Task.Run(() => browser.Apply(remove, replace));
                    live = !remove;
                }
                else
                {
                    IProgress<Tuple<long,long>> progress = new Progress<Tuple<long,long>>(n =>
                    {
                        if (current != job || disposed || !Cancellable) return;
                        received = n.Item1;
                        total = n.Item2;
                        phase = received < total ? "downloading" : "verifying";
                        notify(State());
                    });
                    await Task.Run(() => ComponentFiles.Install(App, id,
                        (n, size) => progress.Report(Tuple.Create(n, size)), job.Token, replace));
                    // Cancellation after the atomic move must not report that nothing was installed.
                    if (disposed) return;
                    if (id == "mpv") live = Builtin;
                    else if (!settings.External)
                    {
                        phase = "activating";
                        notify(State());
                        live = await reload(id);
                    }
                }
                phase = "done";
            }
            catch (OperationCanceledException) { phase = "cancelled"; }
            catch (ComponentFiles.ConfirmationRequired) { Fail("COMPONENT_REPLACE", "已有文件校验不符，请确认是否替换为随包指定的版本。"); }
            catch (ComponentFiles.OfflineRejected) { Fail("COMPONENT_INTEGRITY", "离线文件不符合要求。请替换或移走 Yiqikan.exe 旁的 " + ComponentFiles.OfflinePath(id) + " 后重试。"); }
            catch (AppError ex) { Fail(ex.Code, ex.Message); }
            catch (InvalidDataException) { DownloadFailed("COMPONENT_INTEGRITY", "组件校验失败。"); }
            catch (HttpRequestException) { DownloadFailed("COMPONENT_NETWORK", "下载失败。"); }
            catch (TimeoutException) { DownloadFailed("COMPONENT_TIMEOUT", "下载超时。"); }
            catch (UnauthorizedAccessException) { Fail("COMPONENT_UNSAFE", "请检查安装目录是否为普通本地目录并允许写入。"); }
            catch (FileNotFoundException) { Fail("COMPONENT_MISSING", "缺少系统解包工具或便携包文件，请检查安装。"); }
            catch (IOException) { Fail("COMPONENT_STORAGE", "读写失败，请检查程序占用和剩余空间。"); }
            catch (Exception) { Fail("COMPONENT_FAILED", "操作未完成，请重新检查组件状态。"); }
            finally
            {
                job.Dispose();
                current = null;
                inventory = null;
                if (!disposed) notify(State());
            }
        }

        public void Dispose()
        {
            disposed = true;
            if (Cancellable) current.Cancel();
        }
    }
}
