using System;
using System.Drawing;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace Yiqikan
{
    // A standard online package can be opened before Setup.cmd has run.
    // Keep this native: the WebView and player have not started yet.
    internal sealed class FirstPlayer : Form
    {
        readonly Settings settings;
        readonly string app;
        readonly Button install = new Button { Name = "install", Text = "下载内置播放器", Width = 228, Height = 38 };
        readonly Button browse = new Button { Name = "browse", Text = "选择已有播放器…", Width = 228, Height = 38 };
        readonly Button cancel = new Button { Name = "cancel", Text = "退出", Width = 82, Height = 32 };
        readonly CheckBox parser = new CheckBox { Name = "parser", Text = "下载内置播放器时，同时安装在线解析器 yt-dlp", AutoSize = true, Checked = true };
        readonly Label status = new Label { Name = "status", AutoSize = false, Width = 378, Height = 58 };
        readonly ProgressBar bar = new ProgressBar { Width = 468, Height = 8 };
        CancellationTokenSource active;

        internal FirstPlayer(Settings s)
        {
            settings = s;
            app = Path.GetDirectoryName(s.BundledMpv);
            Text = "一起看 · 选择播放器";
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MinimizeBox = MaximizeBox = false;
            AutoScaleMode = AutoScaleMode.Dpi;
            AutoScaleDimensions = new SizeF(96, 96);
            Font = new Font("Microsoft YaHei UI", 10);
            ClientSize = new Size(516, 272);
            BackColor = SystemColors.Window;
            ForeColor = SystemColors.WindowText;
            var intro = new Label { Width = 468, Height = 30, Font = new Font(Font.FontFamily, 13, FontStyle.Bold),
                Text = s.Fallback ? "上次选的播放器已不可用" : "你想用哪个播放器？" };
            intro.Location = new Point(24, 18);
            var tip = new Label { Width = 468, Height = 48, Location = new Point(24, 52),
                Text = "内置 mpv 支持放映厅和在线影片。\n也可以直接使用电脑上的 mpv、VLC、MPC-HC 或 MPC-BE。" };
            install.Location = new Point(24, 102);
            browse.Location = new Point(264, 102);
            install.FlatStyle = FlatStyle.Flat;
            install.FlatAppearance.BorderSize = 0;
            install.BackColor = SystemColors.Highlight;
            install.ForeColor = SystemColors.HighlightText;
            browse.UseVisualStyleBackColor = cancel.UseVisualStyleBackColor = true;
            parser.Location = new Point(24, 152);
            parser.Visible = parser.Checked = !File.Exists(Path.Combine(app, "yt-dlp.exe"));
            bar.Location = new Point(24, 190);
            bar.Visible = false;
            status.Location = new Point(24, 212);
            cancel.Location = new Point(410, 206);
            status.Text = "点击下载后先检查 offline 文件夹，缺少时再从 GitHub 下载并校验。";
            Controls.AddRange(new Control[] { intro, tip, install, browse, parser, bar, status, cancel });
            install.Click += delegate { Start(true); };
            browse.Click += delegate { Start(false); };
            cancel.Click += delegate { if (active == null) Close(); else active.Cancel(); };
            FormClosing += delegate(object sender, FormClosingEventArgs e) {
                if (active != null) { e.Cancel = true; active.Cancel(); }
            };
        }

        async Task Download(string id, CancellationToken token)
        {
            bar.Value = 0;
            status.Text = "正在检查 " + id + "，缺少时从 GitHub 下载…";
            IProgress<int> progress = new Progress<int>(p => {
                if (IsDisposed || active == null) return;
                bar.Value = p;
                status.Text = p < 100 ? "正在下载 " + id + " · " + p + "%" : "正在校验并安装 " + id + "…";
            });
            await Task.Run(() => ComponentFiles.Install(app, id, (n, total) => progress.Report((int)(100 * n / total)), token));
        }

        async void Start(bool download)
        {
            if (active != null) return;
            active = new CancellationTokenSource();
            install.Enabled = browse.Enabled = parser.Enabled = false;
            bar.Visible = download;
            cancel.Text = "取消";
            cancel.Enabled = download;
            bool saved = false, ready = false;
            try
            {
                if (download)
                {
                    await Download("mpv", active.Token);
                    active.Token.ThrowIfCancellationRequested();
                    ready = true;
                    if (parser.Checked) await Download("yt-dlp", active.Token);
                }
                else status.Text = "请选择信任的播放器程序。";
                active.Token.ThrowIfCancellationRequested();
                var result = await PlayerChoice.Choose(this, settings.Data, settings.BundledMpv,
                    Json.Obj("choice", download ? "bundled" : "browse"));
                saved = Json.Bool(Json.Dict(result), "saved");
                if (!saved) status.Text = "已取消选择。";
            }
            catch (OperationCanceledException) { status.Text = "下载已取消。"; }
            catch (ComponentFiles.ConfirmationRequired) { status.Text = "已有文件的版本不匹配，未替换。请改选已有播放器，或解压到新目录。"; }
            catch (ComponentFiles.OfflineRejected) { status.Text = "请替换或移走 Yiqikan.exe 旁的离线文件后重试。\n" + ComponentFiles.OfflinePath(ready ? "yt-dlp" : "mpv"); }
            catch (AppError e) { status.Text = e.Message; }
            catch (Exception e)
            {
                if (download && (e is System.Net.Http.HttpRequestException || e is TimeoutException || e is InvalidDataException))
                    status.Text = (ready ? "解析器" : "播放器") + "下载失败。请在 Yiqikan.exe 旁放好文件后重试。\n" +
                                  ComponentFiles.OfflinePath(ready ? "yt-dlp" : "mpv");
                else status.Text = ready ? "播放器已就绪，解析器安装失败。可重试或取消勾选后进入。"
                    : "安装失败。请检查网络、磁盘空间和文件夹权限，或运行 Setup.cmd。";
            }
            finally
            {
                active.Dispose();
                active = null;
                cancel.Text = "退出";
                install.Enabled = browse.Enabled = parser.Enabled = cancel.Enabled = true;
                bar.Visible = false;
                bar.Value = 0;
                if (ready) install.Text = "继续";
            }
            if (saved) DialogResult = DialogResult.OK;
        }
    }
}
