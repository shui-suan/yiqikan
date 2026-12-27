using System;
using System.Runtime.InteropServices;

namespace Yiqikan
{
    // The system folder picker supports Unicode paths and keyboard navigation.
    // Only the desktop host receives the result. The bridge checks every component.
    internal static class FolderPicker
    {
        const uint PickFolders = 0x20, ForceFileSystem = 0x40, NoChangeDir = 8, PathMustExist = 0x800;
        const uint NoDereferenceLinks = 0x100000, DontAddToRecent = 0x2000000;
        const uint FileSystemPath = 0x80058000;
        const int Cancelled = unchecked((int)0x800704C7);

        [ComImport, Guid("DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7")]
        class FileOpenDialog { }

        // IFileDialog and IShellItem slots through GetResult and GetDisplayName.
        [ComImport, Guid("42F85136-DB7E-439C-85F1-E4075D135FC8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IFileDialog
        {
            [PreserveSig] int Show(IntPtr owner);
            void SetFileTypes(); void SetFileTypeIndex(); void GetFileTypeIndex();
            void Advise(); void Unadvise();
            void SetOptions(uint flags);
            void GetOptions(out uint flags);
            void SetDefaultFolder(); void SetFolder(); void GetFolder();
            void GetCurrentSelection(); void SetFileName(); void GetFileName();
            void SetTitle([MarshalAs(UnmanagedType.LPWStr)] string title);
            void SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string label);
            void SetFileNameLabel();
            void GetResult(out IShellItem result);
        }

        [ComImport, Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IShellItem
        {
            void BindToHandler(); void GetParent();
            void GetDisplayName(uint kind, [MarshalAs(UnmanagedType.LPWStr)] out string result);
        }

        internal static string Show(IntPtr owner)
        {
            var dialog = (IFileDialog)new FileOpenDialog();
            IShellItem item = null;
            try
            {
                uint flags;
                dialog.GetOptions(out flags);
                dialog.SetOptions(flags | PickFolders | ForceFileSystem | NoChangeDir |
                                  PathMustExist | NoDereferenceLinks | DontAddToRecent);
                dialog.SetTitle("选取一季视频 · 仅当前文件夹，最多 200 集");
                dialog.SetOkButtonLabel("加入我的片单");
                int status = dialog.Show(owner);
                if (status == Cancelled) return null;
                Marshal.ThrowExceptionForHR(status);
                dialog.GetResult(out item);
                string path;
                item.GetDisplayName(FileSystemPath, out path);
                return path;
            }
            finally
            {
                if (item != null) Marshal.ReleaseComObject(item);
                Marshal.ReleaseComObject(dialog);
            }
        }
    }
}
