using System;
using System.Drawing;
using System.IO;
using System.Windows.Forms;
using Yiqikan;

class FirstPlayerChecks
{
    static void Check(bool ok, string why) { if (!ok) throw new Exception(why); }

    static void OriginalError(params string[] args)
    {
        try { Settings.Load(args); }
        catch (Exception e)
        {
            Check(e.Message.Contains("Setup.cmd") || e.Message.Contains("--choose-player"), "unexpected launch error");
            return;
        }
        throw new Exception("first-run prompt unexpectedly enabled");
    }

    static DialogResult Prompt(Settings settings, string mode, string screens)
    {
        using (var f = new FirstPlayer(settings))
        using (var poll = new Timer { Interval = 70 })
        {
            var install = (Button)f.Controls["install"];
            var cancel = (Button)f.Controls["cancel"];
            var parser = (CheckBox)f.Controls["parser"];
            bool first = true, failed = false;
            poll.Tick += delegate {
                if (first)
                {
                    first = false;
                    if (mode == "idle")
                    {
                        Check(parser.Visible && parser.Checked && install.Enabled && f.Controls["browse"].Enabled, "opt-in controls");
                        if (screens != "")
                            using (var b = new Bitmap(f.Width, f.Height))
                            {
                                f.DrawToBitmap(b, new Rectangle(0,0,f.Width,f.Height));
                                b.Save(Path.Combine(screens, "first-player.png"), System.Drawing.Imaging.ImageFormat.Png);
                            }
                        cancel.PerformClick();
                    }
                    else
                    {
                        install.PerformClick();
                        if (mode == "cancel") f.Close();
                    }
                }
                else if (install.Enabled && f.DialogResult != DialogResult.OK)
                {
                    if (mode != "cancel" || !f.Controls["status"].Text.Contains("取消"))
                    {
                        failed = true;
                        Console.WriteLine(f.Controls["status"].Text);
                    }
                    cancel.PerformClick();
                }
            };
            poll.Start();
            var result = f.ShowDialog();
            Check(!failed, "dialog did not finish");
            return result;
        }
    }

    [STAThread]
    static void Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.SetUnhandledExceptionMode(UnhandledExceptionMode.ThrowException);
        Directory.CreateDirectory("app");
        Directory.CreateDirectory("interface");
        File.WriteAllText("interface/index.html", "");
        var cfg = Json.Obj("ui", "interface", "data", "data", "mpv", "app/mpv.exe");
        File.WriteAllText("desktop.json", Json.Text(cfg));
        OriginalError();
        File.WriteAllText("Setup.cmd", "");
        File.WriteAllText("setup_media.py", "");
        OriginalError("--debug");
        OriginalError("--config", "desktop.json");
        OriginalError("--diagnostic");
        var chooser = Settings.Load(new[] { "--choose-player" });
        Check(chooser.ChoosePlayer && !chooser.NeedsPlayer, "explicit player choice");
        cfg["data"] = "other-data";
        File.WriteAllText("desktop.json", Json.Text(cfg));
        OriginalError();
        cfg["data"] = "data";
        File.WriteAllText("desktop.json", Json.Text(cfg));
        string[] open = { "影片 01.mkv" };
        string other = Path.GetFullPath("../mpv.exe");
        Check(Components.Standard(chooser), "valid package including a short TEMP path");
        var s = Settings.Load(open);
        Check(s.NeedsPlayer && s.Open.Count == 1, "default online package");
        Check(Prompt(s, "idle", args[1]) == DialogResult.Cancel && Directory.GetFiles("app").Length == 0,
            "exit must be inert");
        File.Copy(other, s.BundledMpv);
        Check(!Settings.Load(open).NeedsPlayer, "bundle ready");
        File.Delete(s.BundledMpv);
        var config = PlayerChoice.ConfigFile(s.Data);
        File.WriteAllText(config, Json.Text(Json.Obj("path", other, "engine", "mpv")));
        var saved = Settings.Load(open);
        Check(!saved.NeedsPlayer && saved.Mpv == other && saved.Open[0] == open[0], "existing local player");
        File.Delete(other);
        s = Settings.Load(open);
        Check(s.NeedsPlayer && s.Fallback, "saved player lost");
        Console.WriteLine("PASS chooser, offline, debug, config, nonstandard layout, missing and existing player, idle exit");
        if (args[0] != "live") return;
        Check(Prompt(s, "cancel", "") == DialogResult.Cancel && Directory.GetFiles("app").Length == 0 &&
            File.Exists(config), "download cancellation");
        Check(Prompt(s, "download", "") == DialogResult.OK, "download consent");
        s = Settings.Load(open);
        Check(!s.NeedsPlayer && !s.Fallback && s.Open[0] == open[0] && !File.Exists(config), "reload after install");
        foreach (string id in new[] { "mpv", "yt-dlp" })
            Check(ComponentFiles.Status(Path.GetFullPath("app"), id) == "installed", id);
        Check(Directory.GetFiles("app").Length == 2, "unexpected temporary files");
        Console.WriteLine("PASS real cancel, retry, mpv + yt-dlp pinned download, verify, reload, open queue retained");
    }
}
