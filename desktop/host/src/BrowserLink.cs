using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using Microsoft.Win32;

namespace Yiqikan
{
    // Only our extension ID and our own portable host. No browser profile,
    // executable path, command line or registry key is supplied by WebView.
    internal sealed class BrowserLink
    {
        const string Name = "com.yiqikan.bridge";
        const string Origin = "chrome-extension://pjmkapoakjbehbmjiaifijhhhklkblna/";
        const string Launcher = "@echo off\r\nsetlocal DisableDelayedExpansion\r\n" +
            "set \"YQK_RUNTIME_DIR=%~dp0..\\..\\data\"\r\nset \"YQK_BROWSER_PORTABLE=1\"\r\n" +
            "\"%~dp0..\\python\\python.exe\" -I -B -u -X utf8 \"%~dp0..\\portable_config\\scripts\\yiqikan\\native_host.py\"\r\n";
        static readonly string[] Keys = {
            @"Software\Google\Chrome\NativeMessagingHosts\" + Name,
            @"Software\Microsoft\Edge\NativeMessagingHosts\" + Name
        };
        static readonly UTF8Encoding Utf8 = new UTF8Encoding(false);
        readonly string folder, manifest, launcher, descriptor, root;
        readonly RegistryKey user;

        internal BrowserLink(string app, RegistryKey user)
        {
            this.user = user;
            root = Path.GetDirectoryName(app);
            folder = Path.Combine(app, "browser-bridge");
            manifest = Path.Combine(folder, Name + ".json");
            launcher = Path.Combine(folder, "native_host.bat");
            descriptor = Json.Text(Json.Obj("name", Name, "description", "Yiqikan", "path", launcher,
                "type", "stdio", "allowed_origins", new[] { Origin }));
        }

        string Read(string key)
        {
            using (var k = user.OpenSubKey(key))
            {
                if (k == null) return null;
                object value = k.GetValue("", null, RegistryValueOptions.DoNotExpandEnvironmentNames);
                if (value == null) return null;
                if (k.GetValueKind("") != RegistryValueKind.String) throw new IOException();
                return (string)value;
            }
        }

        string Target(string value)
        {
            return value == null ? "missing" :
                manifest.Equals(value, StringComparison.OrdinalIgnoreCase) ? "registered" : "other";
        }

        static string Text(string path, int max)
        {
            if (!Native.LocalAttributes(path).HasValue) throw new IOException();
            using (var input = File.OpenRead(path))
            using (var reader = new StreamReader(input, Utf8))
            {
                if (!Native.SingleLink(input) || input.Length > max) throw new IOException();
                return reader.ReadToEnd();
            }
        }

        void VerifyBundle()
        {
            var config = Json.Dict(Json.Parse(Text(Path.Combine(root, "desktop.json"), 65536)));
            if (Json.Str(config, "data") != "data") throw new IOException();
            var inv = Json.Dict(Json.Parse(Text(Path.Combine(root, "tools", "managed.json"), 1024 * 1024)));
            var hashes = Json.Dict(Json.Get(inv, "sha256"));
            foreach (string name in new[] { "app/python/python.exe", "app/portable_config/scripts/yiqikan/native_host.py",
                                            "tools/extension/manifest.json" })
            {
                string file = Path.Combine(root, name.Replace('/', '\\'));
                if (!Native.LocalAttributes(file).HasValue) throw new IOException();
                using (var input = File.OpenRead(file))
                using (var sha = SHA256.Create())
                    if (!Native.SingleLink(input) || input.Length > 4 * 1024 * 1024 ||
                        BitConverter.ToString(sha.ComputeHash(input)).Replace("-", "").ToLowerInvariant() != Json.Str(hashes, name))
                        throw new InvalidDataException();
            }
        }

        static bool Exists(string file)
        {
            try { File.GetAttributes(file); }
            catch (FileNotFoundException) { return false; }
            catch (DirectoryNotFoundException) { return false; }
            if (!Native.LocalAttributes(file).HasValue) throw new IOException();
            return true;
        }

        internal object Status()
        {
            string chrome = "unknown", edge = "unknown", status = "unsafe";
            try
            {
                chrome = Target(Read(Keys[0]));
                edge = Target(Read(Keys[1]));
                VerifyBundle();
                if (chrome == "other" || edge == "other") status = "other";
                else if (chrome == "missing" && edge == "missing") status = "missing";
                else status = chrome == "registered" && edge == "registered" &&
                    Exists(folder) && Exists(launcher) && Exists(manifest) &&
                    Text(launcher, 4096) == Launcher && Text(manifest, 8192) == descriptor ? "installed" : "mismatch";
            }
            catch (Exception) { status = "unsafe"; }
            return Json.Obj("id", "browser", "status", status, "chrome", chrome, "edge", edge,
                "can_remove", chrome == "registered" || edge == "registered");
        }

        static void Write(string file, string text)
        {
            bool replace = Exists(file);
            if (replace && Text(file, 8192) == text) return;
            string temp = file + "." + Guid.NewGuid().ToString("N");
            try
            {
                using (var output = new FileStream(temp, FileMode.CreateNew, FileAccess.Write))
                using (var writer = new StreamWriter(output, Utf8)) writer.Write(text);
                if (replace) File.Replace(temp, file, null);
                else File.Move(temp, file);
            }
            finally { File.Delete(temp); }
        }

        void Set(string key, string value)
        {
            using (var k = user.CreateSubKey(key))
            {
                if (value == null) k.DeleteValue("", false);
                else k.SetValue("", value, RegistryValueKind.String);
            }
        }

        internal void Apply(bool remove, bool replace)
        {
            var original = Array.ConvertAll(Keys, Read);
            if (!remove)
            {
                if (!replace && Array.Exists(original, v => Target(v) == "other"))
                    throw new AppError("COMPONENT_OTHER", "浏览器已关联其他安装。请确认是否改为当前版本。");
                VerifyBundle();
                if (!Exists(folder)) Directory.CreateDirectory(folder);
                if (!Native.LocalAttributes(folder).HasValue) throw new IOException();
                Write(launcher, Launcher);
                Write(manifest, descriptor);
            }
            // Don't touch a registration left by a different copy on uninstall.
            string destination = remove ? null : manifest;
            int i = 0;
            try
            {
                for (; i < Keys.Length; i++)
                {
                    if ((Target(original[i]) == "registered") != remove) continue;
                    if (Read(Keys[i]) != original[i]) throw new IOException();
                    Set(Keys[i], destination);
                }
            }
            catch
            {
                if (i == 1 && (Target(original[0]) == "registered") == remove && Read(Keys[0]) == destination)
                    Set(Keys[0], original[0]);
                throw;
            }
        }
    }
}
