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
        readonly TextBox address, user, secret;
        readonly CheckBox local, insecure;
        readonly Label hint;

        internal LibraryDialog()
        {
            Text = "连接私有片库";
            AutoScaleMode = AutoScaleMode.Dpi;
            AutoScaleDimensions = new SizeF(96, 96);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            StartPosition = FormStartPosition.CenterParent;
            MaximizeBox = MinimizeBox = ShowInTaskbar = ShowIcon = false;
            Font = SystemFonts.MessageBoxFont;
            BackColor = SystemColors.Window;
            ForeColor = SystemColors.WindowText;
            ClientSize = new Size(456, 380);
            Caption("WebDAV 服务地址", 20, 18, 415);
            address = Field(20, 42, 416, false);
            Caption("例如 https://nas.example.org/dav/电影/　请勿填分享链接。", 20, 74, 416);
            Caption("账号（可选）", 20, 116, 200);
            Caption("密码或应用专用密码", 236, 116, 200);
            user = Field(20, 140, 200, false);
            secret = Field(236, 140, 200, true);
            local = Option("允许连接这个地址的局域网或组网服务", 188);
            insecure = Option("允许明文 HTTP（同网段的人可能看到账号、密码和视频）", 217);
            hint = Caption("只读连接。账号仅本次使用，断开后需重新输入。", 20, 264, 416);
            var cancel = new Button {Text = "取消", DialogResult = DialogResult.Cancel};
            var connect = new Button {Text = "连接片库"};
            cancel.SetBounds(239, 327, 92, 32);
            connect.SetBounds(341, 327, 95, 32);
            connect.Click += delegate {
                Uri uri;
                if (!Uri.TryCreate(address.Text.Trim(), UriKind.Absolute, out uri)
                    || !(uri.Scheme == "https" || uri.Scheme == "http")
                    || uri.UserInfo.Length != 0 || uri.Query.Length != 0 || uri.Fragment.Length != 0)
                {
                    Warn("请使用完整的 WebDAV 地址，不要在地址中填写账号、密码或参数。");
                    return;
                }
                if (uri.Scheme == "http" && !insecure.Checked)
                {
                    Warn("优先使用 HTTPS。确认网络可信后才能允许明文 HTTP。");
                    return;
                }
                DialogResult = DialogResult.OK;
            };
            Controls.AddRange(new Control[]{ cancel, connect });
            AcceptButton = connect;
            CancelButton = cancel;
        }

        void Warn(string message)
        {
            hint.ForeColor = Color.Firebrick;
            hint.Text = message;
        }

        Label Caption(string text, int x, int y, int width)
        {
            var l = new Label { Text = text, UseMnemonic = false };
            l.SetBounds(x, y, width, y == 264 ? 48 : 21);
            Controls.Add(l);
            return l;
        }

        TextBox Field(int x, int y, int width, bool password)
        {
            var box = new TextBox { UseSystemPasswordChar = password, MaxLength = y == 42 ? 2048 : 512 };
            box.SetBounds(x, y, width, 26);
            Controls.Add(box);
            box.BringToFront();
            return box;
        }

        CheckBox Option(string text, int y)
        {
            var box = new CheckBox { Text = text, UseMnemonic = false };
            box.SetBounds(20, y, 423, 27);
            Controls.Add(box);
            return box;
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
    }
}
