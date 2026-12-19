using System;
using System.Collections.Generic;
using System.IO;
using System.Text;

namespace Yiqikan
{
    /// <summary>Two copies of the player can use the same data directory.
    /// Merge only local edits under a short writer lock, preserving unrelated fields.</summary>
    static class WindowLayout
    {
        const int Limit = 64 * 1024;
        static readonly UTF8Encoding Utf8 = new UTF8Encoding(false, true);
        static readonly string[][] Geometry = {
            new[] { "player_w", "player_h" }, new[] { "panel_x", "panel_y" }, new[] { "player_x", "player_y" }
        };

        public static Dictionary<string, object> Read(string path, out bool damaged)
        {
            damaged = false;
            byte[] bytes;
            try
            {
                using (var input = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete))
                using (var reader = new BinaryReader(input))
                    bytes = reader.ReadBytes(Limit + 1);
            }
            catch (FileNotFoundException) { return Json.Obj(); }
            if (bytes.Length > Limit) throw new InvalidDataException();
            Dictionary<string, object> d = null;
            try
            {
                string text = Utf8.GetString(bytes).TrimStart('\uFEFF');
                d = Json.Parse(text) as Dictionary<string, object>;
            }
            catch (ArgumentException) { }
            catch (InvalidOperationException) { }
            if (d == null)
            {
                damaged = true;
                return Json.Obj();
            }
            if ((d.ContainsKey("schema") && Json.Num(d, "schema", -1) != 1)
                || (d.ContainsKey("v") && Json.Num(d, "v", -1) != 1))
                throw new InvalidDataException();
            return d;
        }

        static FileStream Lock(string path)
        {
            for (int attempt = 0; ; attempt++)
            {
                try { return new FileStream(path + ".lock", FileMode.OpenOrCreate, FileAccess.Write, FileShare.None); }
                catch (IOException)
                {
                    if (attempt >= 3) throw;
                    System.Threading.Thread.Sleep(4);
                }
            }
        }

        public static void Save(string path, Dictionary<string, object> before,
                                Dictionary<string, object> local, bool reset)
        {
            using (Lock(path))
            {
                bool damaged;
                var data = Read(path, out damaged);
                var changed = new HashSet<string>();
                foreach (var pair in local)
                {
                    // Reset explicitly changes the three size preferences, not docking.
                    bool size = pair.Key == "player_w" || pair.Key == "player_h" || pair.Key == "panel_h";
                    if ((reset && size) || !data.ContainsKey(pair.Key) || !Equals(Json.Get(before, pair.Key), pair.Value))
                        changed.Add(pair.Key);
                }
                // A width and height or a pair of screen coordinates always
                // describe one geometry. Don't combine halves of two edits.
                foreach (var keys in Geometry)
                    if (changed.Overlaps(keys)) changed.UnionWith(keys);
                foreach (var key in changed)
                    if (local.ContainsKey(key)) data[key] = local[key];
                if (changed.Count == 0) return;
                byte[] bytes = Utf8.GetBytes(Json.Text(data));
                if (bytes.Length > Limit) throw new InvalidDataException();
                string token = Guid.NewGuid().ToString("N");
                string temp = path + "." + token + ".tmp~";
                string backup = damaged ? Path.ChangeExtension(path, ".broken-" + token + ".json") : null;
                bool created = false;
                try
                {
                    using (var file = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                    {
                        created = true;
                        file.Write(bytes, 0, bytes.Length);
                        file.Flush(true);
                    }
                    if (File.Exists(path)) File.Replace(temp, path, backup);
                    else File.Move(temp, path);
                }
                finally
                {
                    if (created && File.Exists(temp)) File.Delete(temp);
                }
            }
        }
    }
}
