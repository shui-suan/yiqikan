// The parent passes a one-use HKCU\Software\Yiqikan.Test.<GUID> key.
// Chrome and Edge keys exist ONLY underneath that disposable test root.
using System;
using System.IO;
using System.Text.RegularExpressions;
using Microsoft.Win32;
using Yiqikan;

class BrowserLinkChecks
{
    const string Name = "com.yiqikan.bridge";
    const string Chrome = @"Software\Google\Chrome\NativeMessagingHosts\" + Name;
    const string Edge = @"Software\Microsoft\Edge\NativeMessagingHosts\" + Name;
    const string Origin = "chrome-extension://pjmkapoakjbehbmjiaifijhhhklkblna/";

    static void Check(bool ok, string label)
    {
        if (!ok) throw new Exception(label);
    }

    static string Get(RegistryKey user, string path)
    {
        using (var k = user.OpenSubKey(path))
            return k == null ? null : k.GetValue("") as string;
    }

    static void State(BrowserLink link, string status, string chrome, string edge, bool remove)
    {
        var value = Json.Dict(link.Status());
        Check(Json.Str(value, "status") == status && Json.Str(value, "chrome") == chrome &&
            Json.Str(value, "edge") == edge && Json.Bool(value, "can_remove") == remove, "wrong status " + status);
        Check(!Json.Text(value).Contains("\\") && !Json.Text(value).Contains(":/"), "private path in status");
    }

    static void Run(RegistryKey user)
    {
        string app = Path.GetFullPath("app"), folder = Path.Combine(app, "browser-bridge");
        string manifest = Path.Combine(folder, Name + ".json");
        string launcher = Path.Combine(folder, "native_host.bat");
        var link = new BrowserLink(app, user);
        State(link, "missing", "missing", "missing", false);
        try { link.Apply(false, false); throw new Exception("accepted a hard link"); }
        catch (IOException) { }
        Check(Get(user, Chrome) == null && Get(user, Edge) == null, "registered invalid launcher");
        File.Delete(launcher);
        link.Apply(false, false);
        State(link, "installed", "registered", "registered", true);
        Check(Get(user, Chrome) == manifest && Get(user, Edge) == manifest, "wrong installation");
        string descriptor = File.ReadAllText(manifest), script = File.ReadAllText(launcher);
        var data = Json.Dict(Json.Parse(descriptor));
        var origins = Json.Get(data, "allowed_origins") as object[];
        Check(Json.Str(data, "name") == Name && Json.Str(data, "type") == "stdio" && Json.Str(data, "path") == launcher &&
            origins != null && origins.Length == 1 && (string)origins[0] == Origin, "unexpected native messaging manifest");
        Check(script.Contains("YQK_BROWSER_PORTABLE=1") && script.Contains(" -I -B -u -X utf8 "), "launcher isolation");
        Console.WriteLine("PASS isolated dual registry, origin, native manifest, Chinese paths, hard links");

        File.WriteAllText(launcher, "damaged");
        File.WriteAllText(manifest, "{}");
        State(link, "mismatch", "registered", "registered", true);
        link.Apply(false, false);
        Check(File.ReadAllText(launcher) == script && File.ReadAllText(manifest) == descriptor, "repair failed");
        using (var k = user.OpenSubKey(Edge, true)) k.DeleteValue("");
        State(link, "mismatch", "registered", "missing", true);
        link.Apply(false, false);
        State(link, "installed", "registered", "registered", true);

        string other = Path.GetFullPath("other/manifest.json");
        using (var k = user.OpenSubKey(Edge, true)) k.SetValue("", other);
        State(link, "other", "registered", "other", true);
        try { link.Apply(false, false); throw new Exception("replaced another installation"); }
        catch (AppError ex) { Check(ex.Code == "COMPONENT_OTHER", "wrong conflict"); }
        link.Apply(true, false);
        State(link, "other", "missing", "other", false);
        Check(Get(user, Edge) == other, "removed another installation");
        link.Apply(false, true);
        State(link, "installed", "registered", "registered", true);
        Console.WriteLine("PASS repair, single-browser recovery, other installation protected, explicit switch");

        string host = Path.Combine(app, @"portable_config\scripts\yiqikan\native_host.py");
        var original = File.ReadAllBytes(host);
        File.AppendAllText(host, "\n# local change\n");
        State(link, "unsafe", "registered", "registered", true);
        try { link.Apply(false, true); throw new Exception("accepted changed host"); }
        catch (InvalidDataException) { }
        link.Apply(true, false);
        File.WriteAllBytes(host, original);
        State(link, "missing", "missing", "missing", false);
        using (var k = user.OpenSubKey(Chrome, true)) k.SetValue("", "%TEMP%\\other", RegistryValueKind.ExpandString);
        try { link.Apply(false, true); throw new Exception("accepted expanding registry value"); }
        catch (IOException) { }
        using (var k = user.OpenSubKey(Chrome, true)) k.DeleteValue("");
        link.Apply(false, false);
        State(link, "installed", "registered", "registered", true);
        Console.WriteLine("PASS tampered package, unregister, expansion refused, fresh registration");
    }

    static void Main(string[] args)
    {
        Check(args.Length == 1 && Regex.IsMatch(args[0], @"\AYiqikan\.Test\.[0-9a-f]{32}\z"), "missing private root");
        using (var key = Registry.CurrentUser.OpenSubKey(@"Software\" + args[0], true))
        {
            Check(key != null && key.SubKeyCount == 0, "not an isolated registry");
            Run(key);
        }
    }
}
