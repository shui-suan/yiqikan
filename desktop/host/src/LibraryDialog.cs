using System;
using System.Collections.Generic;
using System.Drawing;
using System.Windows.Forms;

namespace Yiqikan
{
    // Never fill these fields from a web message. Only the authenticated
    // local pipe receives the account, and only after the user clicks Connect.
    internal sealed class LibraryDialog : Form
    {
        readonly LibrarySites storage;
        readonly ComboBox choices;
        readonly TextBox alias, address, user, secret;
        readonly CheckBox local, insecure;
        readonly Button save, remove;
        readonly Label hint;
        bool refreshing, confirming;

        internal LibraryDialog(LibrarySites storage)
        {
            this.storage = storage;
            Text = "连接私有片库";
            SuspendLayout();
            AutoScaleMode = AutoScaleMode.Dpi;
            AutoScaleDimensions = new SizeF(96, 96);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            StartPosition = FormStartPosition.CenterParent;
            MaximizeBox = MinimizeBox = ShowInTaskbar = ShowIcon = false;
            Font = new Font("Microsoft YaHei UI", 10);
            BackColor = SystemColors.Window;
            ForeColor = SystemColors.WindowText;
            ClientSize = new Size(502, 466);
            Caption("常用站点", 22, 16, 211);
            Caption("站点别名", 251, 16, 150);
            choices = new ComboBox { Name = "sites", AccessibleName = "常用站点", DropDownStyle = ComboBoxStyle.DropDownList,
                DropDownWidth = 340, MaxDropDownItems = 8, IntegralHeight = false, DropDownHeight = 200 };
            choices.SetBounds(22, 41, 213, 28);
            Controls.Add(choices);
            alias = Field("alias", "站点别名", 251, 41, 145, 32);
            save = ActionButton("save", "保存", 404, 39, 76);
            address = Field("url", "WebDAV 服务地址", 22, 113, 458, 4096);
            Caption("WebDAV 服务地址", 22, 88, 458);
            Caption("例如 https://nas.example.org/dav/电影/　请勿填分享链接。", 22, 145, 458);
            Caption("账号（可选）", 22, 185, 213);
            Caption("密码或应用专用密码", 251, 185, 229);
            user = Field("username", "账号", 22, 210, 213, 512);
            secret = Field("password", "密码或应用专用密码", 251, 210, 229, 512);
            secret.UseSystemPasswordChar = true;
            local = Option("private", "允许连接这个地址的局域网或组网服务", 257);
            insecure = Option("http", "允许明文 HTTP（同网段的人可能看到账号、密码和视频）", 286);
            Caption("收藏只在本机保存别名、地址与两项许可。账号和密码不写入磁盘。", 22, 329, 458);
            hint = Caption("", 22, 356, 458);
            hint.Name = "hint";
            hint.Height = 50;
            remove = ActionButton("remove", "删除站点", 22, 415, 99);
            var cancel = ActionButton("cancel", "取消", 271, 415, 84);
            var connect = ActionButton("connect", "连接片库", 365, 415, 115);
            connect.FlatStyle = FlatStyle.Flat;
            connect.FlatAppearance.BorderSize = 0;
            connect.BackColor = SystemColors.Highlight;
            connect.ForeColor = SystemColors.HighlightText;
            cancel.DialogResult = DialogResult.Cancel;
            AcceptButton = connect;
            CancelButton = cancel;
            choices.SelectedIndexChanged += delegate { if (!refreshing) SelectSite(); };
            choices.DropDownClosed += delegate { if (Current != null && user.Text.Length > 0) secret.Focus(); };
            address.TextChanged += delegate {
                user.Clear();
                secret.Clear();
                local.Checked = insecure.Checked = false;
                ResetConfirm();
            };
            alias.TextChanged += delegate { ResetConfirm(); };
            connect.Click += delegate {
                if (!ValidateAddress()) return;
                if (user.Text.Contains(":") || user.Text.Length == 0 && secret.Text.Length > 0)
                {
                    Warn("请填写与密码对应的账号。账号不能包含冒号。");
                    user.Focus();
                    return;
                }
                DialogResult = DialogResult.OK;
            };
            save.Click += delegate { ApplyEdit(false); };
            remove.Click += delegate { ApplyEdit(true); };
            choices.Items.Add("临时连接 / 新建站点");
            choices.SelectedIndex = 0;
            try { choices.Items.AddRange(storage.Load().ToArray()); }
            catch (Exception)
            {
                choices.Enabled = alias.Enabled = save.Enabled = false;
                Warn("常用站点暂时无法读取，原文件已保留。仍可临时连接。");
            }
            ResumeLayout(false);
            PerformLayout();
            ActiveControl = choices.Items.Count > 1 ? (Control)choices : address;
        }

        LibrarySite Current { get { return choices.SelectedItem as LibrarySite; } }

        void SelectSite()
        {
            var site = Current;
            ResetConfirm();
            alias.Text = site == null ? "" : site.Alias;
            address.Text = site == null ? "" : site.Url;
            address.SelectionStart = 0;
            local.Checked = site != null && site.AllowPrivate;
            insecure.Checked = site != null && site.AllowHttp;
            user.Text = storage.Account(site);
            secret.Clear();
            remove.Enabled = site != null;
            save.Text = site == null ? "保存" : "更新";
            Status(user.Text.Length == 0 ? "只读访问。免登录站点可直接连接。" : "本次运行已记住该站点的账号，请补填密码。");
        }

        bool ValidateAddress()
        {
            if (!LibrarySite.ValidAddress(address.Text.Trim(), true))
            {
                Warn("请填完整 WebDAV 目录地址，不要在地址中填写账号、密码或参数。");
                address.Focus();
                return false;
            }
            if (address.Text.Trim().StartsWith("http:", StringComparison.OrdinalIgnoreCase) && !insecure.Checked)
            {
                Warn("建议使用 HTTPS。确认网络可信后才能允许明文 HTTP。");
                insecure.Focus();
                return false;
            }
            return true;
        }

        void ResetConfirm()
        {
            if (confirming) Status("");
            confirming = false;
            remove.Text = "删除站点";
        }

        void ApplyEdit(bool deleting)
        {
            int index = choices.SelectedIndex;
            var old = Current;
            LibrarySite next = null;
            if (deleting)
            {
                if (old == null) return;
                if (!confirming)
                {
                    confirming = true;
                    remove.Text = "确认删除";
                    Warn("再点一次确认删除所选收藏。片库中的文件不会改变。");
                    return;
                }
            }
            else
            {
                ResetConfirm();
                if (!ValidateAddress()) return;
                var name = alias.Text.Trim();
                if (name.Length == 0 || name == user.Text.Trim() || name == secret.Text)
                {
                    Warn("请给站点取一个别名，不要填入账号或密码。");
                    alias.Focus();
                    return;
                }
                try { next = new LibrarySite(name, address.Text.Trim(), local.Checked, insecure.Checked); }
                catch (System.IO.InvalidDataException)
                {
                    Warn("请使用简短的站点别名，避免网址和特殊符号。");
                    alias.Focus();
                    return;
                }
            }
            var sites = new List<LibrarySite>();
            for (int i = 1; i < choices.Items.Count; ++i)
            {
                var site = (LibrarySite)choices.Items[i];
                if (i == index) { if (!deleting) sites.Add(next); }
                else
                {
                    if (!deleting && String.Equals(site.Alias, next.Alias, StringComparison.OrdinalIgnoreCase))
                    {
                        Warn("已保存同名站点，请更换别名或选中原站点更新。");
                        return;
                    }
                    sites.Add(site);
                }
            }
            if (index == 0) { sites.Add(next); index = sites.Count; }
            if (sites.Count > LibrarySites.Limit)
            {
                Warn("最多收藏 32 个站点。请先删除不再使用的收藏。");
                return;
            }
            try { storage.Store(sites); }
            catch (Exception)
            {
                Warn("收藏未更改。请重新打开窗口，或检查是否有写入权限。");
                return;
            }
            if (old != null && (deleting || old.AccountKey != next.AccountKey)) storage.Remember(old, "");
            refreshing = true;
            choices.Items.Clear();
            choices.Items.Add("临时连接 / 新建站点");
            choices.Items.AddRange(sites.ToArray());
            choices.SelectedIndex = deleting ? 0 : index;
            refreshing = false;
            if (deleting) SelectSite();
            else
            {
                remove.Enabled = true;
                save.Text = "更新";
            }
            Status(deleting ? "已删除收藏。" : "已在本机保存站点。点击「连接片库」开始浏览。");
        }

        void Status(string message) { hint.ForeColor = SystemColors.WindowText; hint.Text = message; }
        void Warn(string message) { hint.ForeColor = SystemInformation.HighContrast ? SystemColors.WindowText : Color.Firebrick; hint.Text = message; }

        Label Caption(string text, int x, int y, int width)
        {
            var l = new Label { Text = text, UseMnemonic = false };
            l.SetBounds(x, y, width, 23);
            Controls.Add(l);
            return l;
        }

        TextBox Field(string name, string label, int x, int y, int width, int limit)
        {
            var box = new TextBox { Name = name, AccessibleName = label, MaxLength = limit };
            box.SetBounds(x, y, width, 26);
            Controls.Add(box);
            return box;
        }

        CheckBox Option(string name, string text, int y)
        {
            var box = new CheckBox { Name = name, Text = text, UseMnemonic = false };
            box.SetBounds(22, y, 458, 27);
            Controls.Add(box);
            return box;
        }

        Button ActionButton(string name, string text, int x, int y, int width)
        {
            var button = new Button { Name = name, Text = text, UseVisualStyleBackColor = true };
            button.SetBounds(x, y, width, 32);
            Controls.Add(button);
            return button;
        }

        internal Dictionary<string, object> Take()
        {
            var data = Json.Obj("url", address.Text.Trim(), "username", user.Text, "password", secret.Text,
                                "allow_private", local.Checked, "allow_http", insecure.Checked);
            secret.Clear();
            user.Clear();
            address.Clear();
            return data;
        }

        internal void Connected(Dictionary<string, object> login)
        {
            var site = Current;
            if (site != null && site.Url == Json.Str(login, "url"))
                storage.Remember(site, Json.Str(login, "username"));
        }
    }
}
