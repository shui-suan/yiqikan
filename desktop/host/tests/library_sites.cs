using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;
using Yiqikan;

class LibraryChecks
{
    const string FileName = "library-sites.json";
    const string Address = "https://nas.example.org/dav/电影/";
    static string Data = Directory.GetCurrentDirectory();

    static void Check(bool ok, string why) { if (!ok) throw new Exception(why); }

    static void Rejected(Action action)
    {
        try { action(); }
        catch (InvalidDataException) { return; }
        catch (IOException) { return; }
        throw new Exception("Invalid operation accepted");
    }

    static void TestStorage()
    {
        foreach (var url in new[] { "", "file:///film", "https://u:p@example.org/", "https://@nas/",
                "https://u%40example.org/", "https://nas/?key=x", "https://nas/#k", "https://nas/%3ftoken",
                "https://nas/%253Fx", "https://nas/../", "https://nas//", "https://nas/%2E./",
                "https://nas/dir%2fnext", "https://nas/%5C", @"https://nas\@hidden/", "https://nas/%00",
                "https://nas/%xz", "https://nas/\u202eevil", "https://nas:23/", "https://nas/path;id=4" })
            Check(!LibrarySite.ValidAddress(url, true), "URL should be rejected");
        Check(!LibrarySite.ValidAddress("http://nas:5005/dav/", false), "HTTP requires consent");
        foreach (var url in new[] { Address, "https://dav.example.org", "http://nas:5005/dav/",
                "https://[fd01::2]:5006/Series%20A/", "https://nas/我的 电影/" })
            Check(LibrarySite.ValidAddress(url, true), "valid folder rejected");
        var store = new LibrarySites(Data);
        var other = new LibrarySites(Data);
        var sites = store.Load();
        Check(!sites.Any() && !other.Load().Any() && !File.Exists(FileName), "empty and inert");
        var first = new LibrarySite("家里", Address, true, false);
        sites.Add(first);
        store.Store(sites);
        store.Remember(first, "volatile-account");
        Check(store.Account(new LibrarySite("另一个收藏", Address, true, false)) == "", "isolate same-URL accounts");
        var text = File.ReadAllText(FileName);
        Check(text == Json.Text(new[] { first.Record() }) && !text.Contains("volatile-account"), "strict record");
        Rejected(() => other.Store(new List<LibrarySite>()));
        Check(File.ReadAllText(FileName) == text, "prevent stale writer");
        var copies = other.Load();
        Check(copies.Single().Url == Address && copies[0].AllowPrivate && !copies[0].AllowHttp &&
            store.Account(copies[0]) == "volatile-account" && other.Account(copies[0]) == "", "process scope");
        copies.Add(first);
        Rejected(() => store.Store(copies));
        for (int i = 0; i < LibrarySites.Limit; ++i)
            sites.Add(new LibrarySite("站点" + i, Address, true, false));
        Rejected(() => store.Store(sites));
        Check(File.ReadAllText(FileName) == text, "limit must preserve file");
        foreach (var broken in new[] { "null", "{}", new string(' ', 128 * 1024 + 1),
              text.Replace("true", "1"), text.Replace("https://", "https://u:p@"),
              text.Replace("{", "{\"username\":\"not-a-site\",") })
        {
            File.WriteAllText(FileName, broken);
            Rejected(() => store.Load());
            Check(File.ReadAllText(FileName) == broken, "damaged file must survive");
        }
        File.Delete(FileName);
        Console.WriteLine("PASS unsafe URLs, cleartext opt-in, strict local schema, stale write, size, corruption, privacy");
    }

    static void Capture(Form f, string path)
    {
        Application.DoEvents();
        foreach (Control node in f.Controls)
        {
            Check(f.ClientRectangle.Contains(node.Bounds), node.Name + " outside client area");
            foreach (Control other in f.Controls)
                if (node != other) Check(!node.Bounds.IntersectsWith(other.Bounds), "overlap " + node.Name + " / " + other.Name);
        }
        using (var bitmap = new Bitmap(f.Width, f.Height))
        {
            f.DrawToBitmap(bitmap, new Rectangle(0, 0, f.Width, f.Height));
            bitmap.Save(path, System.Drawing.Imaging.ImageFormat.Png);
        }
    }

    static void TestDialog(string dir)
    {
        var store = new LibrarySites(Data);
        using (var form = new LibraryDialog(store))
        {
            form.Show();
            var box = (ComboBox)form.Controls["sites"];
            var save = (Button)form.Controls["save"];
            var remove = (Button)form.Controls["remove"];
            var addr = (TextBox)form.Controls["url"];
            var alias = (TextBox)form.Controls["alias"];
            var user = (TextBox)form.Controls["username"];
            var pass = (TextBox)form.Controls["password"];
            var http = (CheckBox)form.Controls["http"];
            var local = (CheckBox)form.Controls["private"];
            Check(!http.Checked && !local.Checked && pass.UseSystemPasswordChar && !remove.Enabled, "defaults");
            alias.Text = "客厅影音库";
            addr.Text = Address;
            user.Text = "only-in-memory";
            pass.Text = "never-persisted";
            local.Checked = true;
            save.PerformClick();
            Check(box.SelectedIndex == 1 && box.Items.Count == 2 && remove.Enabled, "saved");
            Check(user.Text != "" && pass.Text != "", "save preserves current login");
            var login = form.Take();
            Check(login.Count == 5 && Json.Str(login, "username") == "only-in-memory"
                && Json.Str(login, "password") == "never-persisted" && user.Text == "" && pass.Text == "", "handoff");
            form.Connected(login);
            login.Clear();
            box.SelectedIndex = 0;
            alias.Text = "客厅影音库";
            addr.Text = "http://nas.example.org:5005/series/";
            save.PerformClick();
            Check(box.Items.Count == 2, "no HTTP consent");
            http.Checked = true;
            save.PerformClick();
            Check(box.Items.Count == 2, "duplicate alias");
            alias.Text = "家庭剧集";
            save.PerformClick();
            Check(box.Items.Count == 3 && box.SelectedIndex == 2, "second site");
            pass.Text = "clear-me";
            box.SelectedIndex = 1;
            Check(addr.Text == Address && !http.Checked && local.Checked && user.Text == "only-in-memory" &&
                pass.Text == "", "switch isolated by site");
            pass.Text = "clear-me";
            addr.Text = "https://nas.example.org/dav/新片/";
            Check(user.Text == "" && pass.Text == "" && !local.Checked && !http.Checked, "edit resets consent and login");
            local.Checked = true;
            alias.Text = "家庭影院";
            save.PerformClick();
            Check(store.Load().First().Url == addr.Text && box.Items.Count == 3, "replace");
            box.SelectedIndex = 2;
            Check(http.Checked && !local.Checked && user.Text.Length == 0 && pass.Text.Length == 0, "restore flags");
            remove.PerformClick();
            Check(box.Items.Count == 3, "confirm before deletion");
            remove.PerformClick();
            Check(box.SelectedIndex == 0 && box.Items.Count == 2 && addr.Text == "", "remove");
            string json = File.ReadAllText(FileName);
            Check(!json.Contains("only-in-memory") && !json.Contains("never-persisted") &&
                !json.Contains("clear-me") && !json.Contains("username") && !json.Contains("password"), "disk");
        }
        var fresh = new LibrarySites(Data);
        using (var form = new LibraryDialog(fresh))
        {
            form.Shown += delegate {
                ((ComboBox)form.Controls["sites"]).SelectedIndex = 1;
                Check(form.Controls["username"].Text == "" && form.Controls["password"].Text == "", "reopen after restart");
                form.Controls["connect"].Focus();
                Capture(form, Path.Combine(dir, "library-favorites.png"));
                ((Button)form.Controls["connect"]).PerformClick();
            };
            Check(form.ShowDialog() == DialogResult.OK, "anonymous login");
            var login = form.Take();
            Check(Json.Str(login, "username") == "" && Json.Str(login, "password") == "", "no credentials sent");
            form.Connected(login);
        }
        using (var form = new LibraryDialog(fresh))
        {
            form.Shown += delegate {
                ((ComboBox)form.Controls["sites"]).SelectedIndex = 1;
                form.Controls["username"].Text = "test-account";
                form.Controls["password"].Text = "test-secret";
                ((Button)form.Controls["connect"]).PerformClick();
            };
            Check(form.ShowDialog() == DialogResult.OK, "authenticated login");
            var login = form.Take();
            Check(fresh.Account(fresh.Load()[0]) == "", "not remembered before confirmed");
            form.Connected(login);
            login.Clear();
            Check(fresh.Account(fresh.Load()[0]) == "test-account" &&
                !File.ReadAllText(FileName).Contains("test-"), "remember only in memory after dialog closed");
        }
        File.WriteAllText(FileName, "damaged");
        using (var form = new LibraryDialog(store))
        {
            form.Show();
            Check(!form.Controls["save"].Enabled && form.Controls["connect"].Enabled, "temporary login survives");
            ((Button)form.Controls["cancel"]).PerformClick();
            Check(form.DialogResult == DialogResult.Cancel && File.ReadAllText(FileName) == "damaged", "safe cancel");
        }
        Console.WriteLine("PASS local WinForms selection, explicit save/update/delete, memory-only account, raw login isolation, DPI bounds");
    }

    [STAThread]
    static void Main(string[] args)
    {
        TestStorage();
        if (args.Length == 0 || args[0] == "") return;
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.SetUnhandledExceptionMode(UnhandledExceptionMode.ThrowException);
        TestDialog(args[0]);
    }
}
