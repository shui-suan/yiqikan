// Win32 的声明都放在这里。
using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using Microsoft.Win32.SafeHandles;

namespace Yiqikan
{
    static class Native
    {
        [StructLayout(LayoutKind.Sequential)]
        struct FileInfoByHandle
        {
            public uint Attributes, CreatedLow, CreatedHigh, AccessLow, AccessHigh, WriteLow, WriteHigh;
            public uint Volume, SizeHigh, SizeLow, Links, IndexHigh, IndexLow;
        }

        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool GetFileInformationByHandle(SafeFileHandle file, out FileInfoByHandle info);

        public static bool SingleLink(System.IO.FileStream stream)
        {
            FileInfoByHandle info;
            return GetFileInformationByHandle(stream.SafeFileHandle, out info) && info.Links == 1;
        }

        static readonly Regex Device = new Regex(@"^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[0-9¹²³]|LPT[0-9¹²³])$",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
        static extern FileAttributes GetFileAttributes(string path);

        // 逐层检查，不能先对完整路径调用 Directory.Exists 穿过联接点或访问共享目录。
        public static FileAttributes? LocalAttributes(string path, bool allowOptical = false)
        {
            try
            {
                if (string.IsNullOrEmpty(path) || path.Length > 4096 || !Regex.IsMatch(path, @"^[A-Za-z]:\\") ||
                    path.IndexOf(':', 2) >= 0 || Regex.IsMatch(path, @"[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]")) return null;
                string current = path.Substring(0, 3);
                var drive = new DriveInfo(current).DriveType;
                if (drive != DriveType.Fixed && drive != DriveType.Removable && drive != DriveType.Ram &&
                    !(allowOptical && drive == DriveType.CDRom)) return null;
                foreach (string part in path.Substring(3).Split('\\'))
                {
                    if (part.Length == 0 || part != part.TrimEnd(' ', '.') || part.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 ||
                        Device.IsMatch(part.Split('.')[0].TrimEnd())) return null;
                    current = Path.Combine(current, part);
                    // 长路径前缀仅在已检查的本机盘符与分量前添加，不接收外部传入的设备路径。
                    var flags = current.Length > 259 ? GetFileAttributes(@"\\?\" + current) : File.GetAttributes(current);
                    if (flags == (FileAttributes)(-1) ||
                        (flags & (FileAttributes.ReparsePoint | FileAttributes.Device | FileAttributes.Offline)) != 0) return null;
                    if (current == path) return flags;
                    if ((flags & FileAttributes.Directory) == 0) return null;
                }
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
            catch (ArgumentException) { }
            catch (NotSupportedException) { }
            return null;
        }

#if !YQK_WORKER
        public const int WM_DPICHANGED = 0x02E0;
        public const int WM_GETMINMAXINFO = 0x0024;
        public const int RGN_OR = 2, RGN_DIFF = 4;

        [StructLayout(LayoutKind.Sequential)]
        public struct POINT { public int X, Y; }

        [StructLayout(LayoutKind.Sequential)]
        public struct RECT { public int Left, Top, Right, Bottom; }

        [StructLayout(LayoutKind.Sequential)]
        public struct MINMAXINFO { public POINT Reserved, MaxSize, MaxPosition, MinTrack, MaxTrack; }

        [DllImport("user32.dll")] public static extern bool GetCursorPos(out POINT p);
        [DllImport("user32.dll")] public static extern IntPtr WindowFromPoint(POINT p);
        [DllImport("user32.dll")] public static extern IntPtr GetAncestor(IntPtr hwnd, uint flags);
        [DllImport("user32.dll")] public static extern int GetDpiForWindow(IntPtr hwnd);
        [DllImport("user32.dll")] public static extern int SetWindowRgn(IntPtr hwnd, IntPtr rgn, bool redraw);
        [DllImport("user32.dll")] static extern int GetWindowLong(IntPtr hwnd, int index);

        /// <summary>别的程序占着前台时，Windows 可能悄悄忽略 TopMost（画中画就会被挡住），设完核对一遍再补。</summary>
        public static void SetTop(System.Windows.Forms.Form form, bool on)
        {
            form.TopMost = on;
            if (on && (GetWindowLong(form.Handle, -20) & 8) == 0)
                SetWindowPos(form.Handle, (IntPtr)(-1), 0, 0, 0, 0, 0x13);      // 不移动、不改大小、不抢焦点
        }

        [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr hwnd, IntPtr after, int x, int y, int w, int h, uint flags);
        [DllImport("gdi32.dll")] public static extern IntPtr CreateRectRgn(int l, int t, int r, int b);
        [DllImport("gdi32.dll")] public static extern IntPtr CreateRoundRectRgn(int l, int t, int r, int b, int w, int h);
        [DllImport("gdi32.dll")] public static extern int CombineRgn(IntPtr dest, IntPtr a, IntPtr b, int mode);
        [DllImport("gdi32.dll")] public static extern bool DeleteObject(IntPtr o);
        [DllImport("dwmapi.dll")] public static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int value, int size);
        [DllImport("dwmapi.dll")] public static extern int DwmGetWindowAttribute(IntPtr hwnd, int attr, out RECT value, int size);

        // 任务栏按钮：双窗口收起面板时，放映窗临时自己占一个
        [ComImport, Guid("56FDF342-FD6D-11d0-958A-006097C9A090"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        public interface ITaskbarList
        {
            void HrInit();
            void AddTab(IntPtr hwnd);
            void DeleteTab(IntPtr hwnd);
            void ActivateTab(IntPtr hwnd);
            void SetActiveAlt(IntPtr hwnd);
        }

        [ComImport, Guid("56FDF344-FD6D-11d0-958A-006097C9A090"), ClassInterface(ClassInterfaceType.None)]
        public class TaskbarList { }
        [DllImport("user32.dll")] public static extern bool EnableWindow(IntPtr hwnd, bool enable);
        [DllImport("user32.dll")] public static extern bool IsWindowEnabled(IntPtr hwnd);
        [DllImport("user32.dll")] public static extern IntPtr SetCursor(IntPtr cursor);
        [DllImport("user32.dll")] public static extern uint GetDoubleClickTime();
        public delegate bool EnumProc(IntPtr hwnd, IntPtr param);
        [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr parent, EnumProc fn, IntPtr param);
        public const int WM_SETCURSOR = 0x0020;
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr FindWindowEx(IntPtr parent, IntPtr after, string cls, string title);
        [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr hwnd, out RECT r);
        [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr hwnd, IntPtr hdc, uint flags);
        public const uint PW_RENDERFULLCONTENT = 2;
        [DllImport("user32.dll")] public static extern short GetAsyncKeyState(int key);
        [DllImport("user32.dll")] public static extern bool ReleaseCapture();
        [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr hwnd, int msg, IntPtr wParam, IntPtr lParam);
        [DllImport("dwmapi.dll")] public static extern int DwmFlush();
        [DllImport("user32.dll")] static extern bool SystemParametersInfo(uint what, uint param, out bool value, uint flags);

        /// <summary>系统设置里的“动画效果”开着没有。</summary>
        public static bool Animations()
        {
            bool on;
            return !SystemParametersInfo(0x1042 /* SPI_GETCLIENTAREAANIMATION */, 0, out on, 0) || on;
        }

        // ------------------------------------------------------------ 作业对象
        // 窗口程序不管怎么结束（包括崩溃），Windows 都会顺手结束它启动的 mpv 和伴随程序。
        [StructLayout(LayoutKind.Sequential)]
        struct BasicLimits
        {
            public long PerProcessTime, PerJobTime;
            public uint LimitFlags;
            public UIntPtr MinWorkingSet, MaxWorkingSet;
            public uint ActiveProcessLimit;
            public UIntPtr Affinity;
            public uint PriorityClass, SchedulingClass;
        }

        [StructLayout(LayoutKind.Sequential)]
        struct ExtendedLimits
        {
            public BasicLimits Basic;
            public ulong ReadOps, WriteOps, OtherOps, ReadBytes, WriteBytes, OtherBytes;
            public UIntPtr ProcessMemory, JobMemory, PeakProcess, PeakJob;
        }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern IntPtr CreateJobObject(IntPtr attrs, string name);
        [DllImport("kernel32.dll")] static extern bool SetInformationJobObject(IntPtr job, int kind, ref ExtendedLimits info, int size);
        [DllImport("kernel32.dll")] static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);

        static IntPtr children;

        public static void EndChildrenWithUs()
        {
            IntPtr job = CreateJobObject(IntPtr.Zero, null);
            if (job == IntPtr.Zero) return;
            var info = new ExtendedLimits();
            info.Basic.LimitFlags = 0x2000;     // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if (!SetInformationJobObject(job, 9, ref info, Marshal.SizeOf(typeof(ExtendedLimits))) ||
                !AssignProcessToJobObject(job, Process.GetCurrentProcess().Handle))
                Log.Write("job object: " + Marshal.GetLastWin32Error());
            else children = job;
            // 句柄故意不关：进程结束时才关，那一刻作业里剩下的进程一起结束
        }

        // Let only the update handoff outlive this host. This does not change any
        // enclosing job (e.g. a test runner) or release existing children.
        public static Process StartUpdater(ProcessStartInfo info)
        {
            if (children == IntPtr.Zero) return Process.Start(info);
            var limits = new ExtendedLimits();
            limits.Basic.LimitFlags = 0x2000 | 0x1000; // KILL_ON_JOB_CLOSE | SILENT_BREAKAWAY_OK
            int size = Marshal.SizeOf(typeof(ExtendedLimits));
            if (!SetInformationJobObject(children, 9, ref limits, size)) throw new IOException();
            try { return Process.Start(info); }
            finally
            {
                limits.Basic.LimitFlags = 0x2000;
                if (!SetInformationJobObject(children, 9, ref limits, size))
                    Log.Write("update job: restore failed");
            }
        }
#endif
    }
}
