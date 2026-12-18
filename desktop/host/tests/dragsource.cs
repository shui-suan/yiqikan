// 测试用的拖放源：在这个小窗口上按下鼠标，就开始拖一个文件，和从资源管理器里拖视频一样。
// 由 test_window.py 现编现用：dragsource.exe <文件或网址> <x> <y>。给网址时像从浏览器里拖链接。
using System;
using System.Collections.Specialized;
using System.Drawing;
using System.Windows.Forms;

class DragSource : Form
{
    readonly string file;

    DragSource(string f, int x, int y)
    {
        file = f;
        Text = "yqk drag source";
        StartPosition = FormStartPosition.Manual;
        Location = new Point(x, y);
        Size = new Size(240, 240);
        TopMost = true;
        ShowInTaskbar = false;
    }

    protected override void OnMouseDown(MouseEventArgs e)
    {
        base.OnMouseDown(e);
        var data = new DataObject();
        if (file.StartsWith("http"))
        {
            data.SetData(DataFormats.UnicodeText, file);
            data.SetData("UniformResourceLocatorW", new System.IO.MemoryStream(System.Text.Encoding.Unicode.GetBytes(file + "\0")));
        }
        else
        {
            var files = new StringCollection();
            files.Add(file);
            data.SetFileDropList(files);
        }
        DoDragDrop(data, DragDropEffects.Copy);
    }

    [STAThread]
    static void Main(string[] a) { Application.Run(new DragSource(a[0], int.Parse(a[1]), int.Parse(a[2]))); }
}
