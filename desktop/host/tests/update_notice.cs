using System;
using System.Threading;
using System.Collections.Generic;
using Yiqikan;

class UpdateChecks
{
    static Dictionary<string,object> Release(string tag, bool preview)
    {
        var name = "Yiqikan-" + tag + "-Win64-Online.zip";
        var asset = Json.Obj("state", "uploaded", "size", 1024, "name", name,
            "browser_download_url", "https://github.com/shui-suan/yiqikan/releases/download/" + tag + "/" + name);
        return Json.Obj("tag_name", tag, "draft", false, "prerelease", preview, "assets", new[] { asset });
    }

    static void Check(bool ok, string why)
    {
        if (!ok) throw new Exception(why);
    }

    static void Main(string[] args)
    {
        using (var idle = new UpdateNotice("0.9.0", () => {}))
        {
            Check(Json.Str(Json.Dict(idle.State()), "phase") == "idle", "no implicit download");
            foreach (var invalid in new[] {
                Json.Obj(), Json.Obj("version", 1), Json.Obj("version", "v1.0.0", "install", "yes"),
                Json.Obj("version", "v1.0.0", "path", "some.exe"),
                Json.Obj("version", "v1.0.0", "url", "https://example.invalid"),
                Json.Obj("version", "v1.0.0", "sha256", new string('a', 64)) })
            {
                try { idle.Request("window.update_start", invalid); throw new Exception("unexpected payload accepted"); }
                catch (AppError error) { Check(error.Code == "BAD_REQUEST", "reject extra fields"); }
            }
            foreach (string verb in new[] { "window.update_start", "window.update_install" })
            {
                try { idle.Request(verb, Json.Obj("version", "v0.13.0")); throw new Exception("unknown release"); }
                catch (AppError error) { Check(error.Code == "NOT_FOUND" && !idle.Busy, "only verified release"); }
            }
            Check(MainWindow.EventPages("window.update_progress") == MainWindow.Pages.Both, "shared progress");
        }
        var latest = Release("v0.10.0", true);
        var draft = Release("v2.0.0", false);
        draft["draft"] = true;
        var noPackage = Release("v1.0.0", false);
        noPackage["assets"] = new object[0];
        string list = Json.Text(new object[] { draft, latest, Release("v0.9.8", false), noPackage,
            Release("v1.0.0-beta", true), Release("v1.00.0", false), Release("v1.1.0/other", false) });
        Check(UpdateNotice.Newest(list, "v0.9.9") == "v0.10.0", "numeric order / preview");
        Check(UpdateNotice.Newest(list, "v0.10.0") == null, "same version");
        Check(UpdateNotice.Newest(list, "v0.11.0") == null, "no downgrade");
        Check(UpdateNotice.Newest(list, "Test18") == null, "unknown local version");
        Check(UpdateNotice.Newest("[]", "v0.9.9") == null, "empty response");
        var asset = ((Dictionary<string,object>[])latest["assets"])[0];
        asset["state"] = "starter";
        Check(UpdateNotice.Newest(Json.Text(new[] { latest }), "v0.9.9") == null, "upload incomplete");
        asset["state"] = "uploaded";
        asset["browser_download_url"] = "https://example.invalid/other";
        Check(UpdateNotice.Newest(Json.Text(new[] { latest }), "v0.9.9") == null, "untrusted host");
        using (var signal = new ManualResetEventSlim())
        using (var notice = new UpdateNotice("0.9.0", () => signal.Set()))
        {
            notice.Start(true, true);
            Check(notice.Enabled && notice.Page("v0.10.0") == null, "no action before result");
            notice.Start(false, false);
            Check(!notice.Enabled && !signal.IsSet, "cancel delayed check");
            if (Array.IndexOf(args, "--live") < 0) return;
            notice.Start(true, false);
            Check(signal.Wait(25000), "no public update found for v0.9.0");
            string tag = notice.Available;
            Check(notice.Page(tag) == "https://github.com/shui-suan/yiqikan/releases/tag/" + tag, "release link");
            Check(notice.Page("v0.9.0") == null && notice.Page("https://example.invalid") == null, "unverified link");
            Console.WriteLine("GitHub v0.9.0 -> " + tag);
            notice.Start(false, false);
            Check(notice.Page(tag) == null && notice.Available == null, "withdraw on opt out");
        }
    }
}
