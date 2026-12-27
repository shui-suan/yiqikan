// One transaction shared by both WebViews. Only the UI thread owns the
// state machine. Network and file work run off that thread.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;

namespace Yiqikan
{
    internal sealed class UpdateInstall : IDisposable
    {
        readonly Action changed, quit;
        readonly string installed;
        string phase = "idle", version, error;
        long received, total;
        CancellationTokenSource active;
        TaskCompletionSource<bool> confirmation;
        bool disposed;

        internal UpdateInstall(string current, Action changed, Action quit)
        {
            this.installed = current;
            this.changed = changed;
            this.quit = quit;
        }

        internal bool Busy { get { return active != null || phase == "installing"; } }

        internal Dictionary<string, object> State()
        {
            return Json.Obj("phase", phase, "version", version, "received", received, "total", total,
                "cancellable", active != null && phase != "installing" && !active.IsCancellationRequested,
                "error", error);
        }

        void Notify()
        {
            if (!disposed) changed();
        }

        public void Dispose()
        {
            disposed = true;
            if (active != null && phase != "installing") active.Cancel();
        }

        internal void Request(string command, string target, bool automatic)
        {
            if (disposed || quit == null) throw new AppError("UNSUPPORTED", "此安装不支持应用内更新。");
            if (command == "window.update_start")
            {
                if (Busy) throw new AppError("UPDATE_BUSY", "更新正在进行，请稍候。");
                version = target;
                received = total = 0;
                error = null;
                phase = "downloading";
                active = new CancellationTokenSource();
                confirmation = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
                Run(automatic);
            }
            else if (command == "window.update_install" && phase == "ready" && version == target)
            {
                phase = "installing";
                confirmation.TrySetResult(true);
            }
            else if (command == "window.update_cancel" && active != null && phase != "installing")
            {
                phase = "cancelling";
                active.Cancel();
            }
            else throw new AppError("UPDATE_STATE", "更新状态已变化，请重新查看。");
            Notify();
        }

        static string NewWork()
        {
            string root = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
            string area = Path.Combine(root, "backups");
            if (!Native.LocalAttributes(root).HasValue ||
                !Native.LocalAttributes(Path.Combine(root, "tools", "managed.json")).HasValue)
                throw new IOException();
            Directory.CreateDirectory(area);
            if (!Native.LocalAttributes(area).HasValue) throw new IOException();
            string work = Path.Combine(area, "YQK-update-" + Guid.NewGuid().ToString("N"));
            if (Directory.Exists(work)) throw new IOException();
            Directory.CreateDirectory(work);
            if (!Native.LocalAttributes(work).HasValue) throw new IOException();
            return work;
        }

        static Process Worker(string work)
        {
            string exe = Path.Combine(work, "Updater.exe");
            using (var input = Assembly.GetExecutingAssembly().GetManifestResourceStream("Yiqikan.Updater"))
            using (var output = new FileStream(exe, FileMode.CreateNew, FileAccess.Write))
            {
                if (input == null) throw new IOException();
                input.CopyTo(output);
                output.Flush(true);
            }
            return Native.StartUpdater(new ProcessStartInfo(exe) { WorkingDirectory = work,
                CreateNoWindow = true, UseShellExecute = false, RedirectStandardInput = true, RedirectStandardOutput = true });
        }

        static async Task<string> Read(Process child, int seconds)
        {
            var line = child.StandardOutput.ReadLineAsync();
            if (await Task.WhenAny(line, Task.Delay(TimeSpan.FromSeconds(seconds))).ConfigureAwait(false) != line)
                throw new TimeoutException();
            return await line.ConfigureAwait(false);
        }

        async Task Prepare(string work, string digest, Action prepared, CancellationToken ct)
        {
            using (var child = Worker(work))
            using (var input = child.StandardInput)
            {
                // The worker pins this PID to the running exe in the parent directory.
                // EOF before INSTALL aborts. No CLI flags or files can approve an update.
                input.WriteLine("{0} {1} {2} {3}", Process.GetCurrentProcess().Id, installed, version, digest);
                string reply = await Read(child, 90).ConfigureAwait(false);
                if (reply == "BAD_PACKAGE") throw new InvalidDataException();
                if (reply != "READY") throw new IOException();
                ct.ThrowIfCancellationRequested();
                prepared();
                using (ct.Register(() => confirmation.TrySetCanceled()))
                    await confirmation.Task.ConfigureAwait(false);
                ct.ThrowIfCancellationRequested();
                input.WriteLine("INSTALL");
                if (await Read(child, 10).ConfigureAwait(false) != "WAITING") throw new IOException();
            }
        }

        async void Run(bool automatic)
        {
            var ct = active.Token;
            bool handoff = false;
            string work = null;
            var context = SynchronizationContext.Current;
            Action<long, long> progress = (n, length) => context.Post(_ =>
            {
                if (ct.IsCancellationRequested || phase != "downloading") return;
                received = n;
                total = length;
                Notify();
            }, null);
            Action prepared = () => context.Post(_ =>
            {
                if (ct.IsCancellationRequested || phase != "preparing") return;
                phase = automatic ? "installing" : "ready";
                if (automatic) confirmation.TrySetResult(true);
                Notify();
            }, null);
            try
            {
                work = await Task.Run(() => NewWork(), ct);
                string zip = Path.Combine(work, "package.zip");
                var digest = await Task.Run(() => UpdateDownload.Fetch(version, zip, progress, ct), ct);
                ct.ThrowIfCancellationRequested();
                phase = "preparing";
                Notify();
                await Task.Run(() => Prepare(work, digest, prepared, ct), ct);
                handoff = true;
            }
            catch (Exception ex)
            {
                if (!ct.IsCancellationRequested)
                {
                    error = ex is InvalidDataException ? "UPDATE_INTEGRITY" :
                            ex is TimeoutException ? "UPDATE_TIMEOUT" :
                            ex is HttpRequestException ? "UPDATE_NETWORK" :
                            ex is IOException || ex is UnauthorizedAccessException ? "UPDATE_STORAGE" : "UPDATE_FAILED";
                    Log.Write("update: " + error + " " + ex.GetType().Name);
                }
                phase = ct.IsCancellationRequested ? "cancelled" : "failed";
            }
            finally
            {
                active.Dispose();
                active = null;
                confirmation = null;
                if (!handoff && work != null)
                {
                    try
                    {
                        if (Native.LocalAttributes(work).HasValue)
                        {
                            File.Delete(Path.Combine(work, "package.zip"));
                            Directory.Delete(work, false);
                        }
                    }
                    catch (Exception) { } // the worker owns its staging area
                }
            }
            Notify();
            if (handoff && !disposed) quit();
        }
    }
}
