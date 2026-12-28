using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;

namespace Yiqikan
{
    // The site record deliberately has no login fields. Never serialize the pipe request.
    internal sealed class LibrarySite
    {
        internal readonly string Alias, Url;
        internal readonly bool AllowPrivate, AllowHttp;

        internal LibrarySite(string alias, string url, bool allowPrivate, bool allowHttp)
        {
            if (String.IsNullOrWhiteSpace(alias) || alias.Length > 32 || alias != alias.Trim() ||
                Regex.IsMatch(alias, @"[\p{Cc}\p{Cf}\p{Zl}\p{Zp}@:/\\?#=]") || !ValidAddress(url, allowHttp))
                throw new InvalidDataException();
            Alias = alias;
            Url = url;
            AllowPrivate = allowPrivate;
            AllowHttp = allowHttp;
        }

        public override string ToString() { return Alias; }
        internal string AccountKey { get { return Alias + "\0" + Url; } }

        // Check the *original* authority and path too. System.Uri will silently
        // discard dot segments or accept backslashes. The bridge still applies
        // its own DNS, private address, HTTPS and redirect policy at connect time.
        internal static bool ValidAddress(string url, bool allowHttp)
        {
            Uri uri;
            if (String.IsNullOrEmpty(url) || url.Length > 2048 || url.Trim() != url ||
                Regex.IsMatch(url, @"[\p{Cc}\p{Cf}\p{Zl}\p{Zp}\\?#]|%(?![a-fA-F0-9]{2})") ||
                !Uri.TryCreate(url, UriKind.Absolute, out uri) ||
                (uri.Scheme != "https" && !(allowHttp && uri.Scheme == "http")) ||
                uri.UserInfo.Length != 0 || uri.Query.Length != 0 || uri.Fragment.Length != 0 ||
                uri.Port < 1024 && uri.Port != 80 && uri.Port != 443) return false;
            var parts = Regex.Match(url, @"\Ahttps?://([^/]+)(?:/(.*))?\z", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
            if (!parts.Success || Regex.IsMatch(parts.Groups[1].Value, @"[@%\s]|:$")) return false;
            string path = parts.Groups[2].Value;
            if (path.Length == 0) return true;
            if (path.EndsWith("/")) path = path.Substring(0, path.Length - 1);
            foreach (string part in path.Split('/'))
            {
                string name;
                try { name = Uri.UnescapeDataString(part).Normalize(NormalizationForm.FormKC); }
                catch (ArgumentException) { return false; }
                if (name.Length == 0 || name.Length > 255 || name != name.Trim() || name.EndsWith(".") ||
                    Regex.IsMatch(name, @"[\p{Cc}\p{Cf}\p{Zl}\p{Zp}/\\:*?""<>|;#∕∖⁄]|%(?:[a-fA-F0-9]{2}|[uU][a-fA-F0-9]{4})"))
                    return false;
            }
            return true;
        }

        internal Dictionary<string, object> Record()
        {
            return Json.Obj("alias", Alias, "url", Url, "allow_private", AllowPrivate, "allow_http", AllowHttp);
        }
    }

    // One instance per native application. Successful account names only live
    // in this process, bound to the exact alias and URL. Passwords never enter it.
    internal sealed class LibrarySites
    {
        const int MaxBytes = 128 * 1024;
        internal const int Limit = 32;
        static readonly UTF8Encoding Utf8 = new UTF8Encoding(false, true);
        readonly Dictionary<string, string> users = new Dictionary<string, string>();
        readonly string path;
        string snapshot;

        internal LibrarySites(string data)
        {
            path = Path.Combine(data, "library-sites.json");
        }

        string Read()
        {
            if (!TicketFile.CheckDestination(path, ".json", true)) return null;
            using (var input = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read))
            using (var reader = new BinaryReader(input))
            {
                if (!Native.SingleLink(input)) throw new InvalidDataException();
                var bytes = reader.ReadBytes(MaxBytes + 1);
                if (bytes.Length > MaxBytes) throw new InvalidDataException();
                return Utf8.GetString(bytes);
            }
        }

        internal List<LibrarySite> Load()
        {
            var sites = new List<LibrarySite>();
            var aliases = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            string text = Read();
            if (text != null)
            {
                var records = Json.Parse(text) as object[];
                if (records == null || records.Length > Limit) throw new InvalidDataException();
                foreach (var item in records)
                {
                    var row = Json.Dict(item);
                    if (row.Count != 4 || !(Json.Get(row, "allow_private") is bool) ||
                        !(Json.Get(row, "allow_http") is bool) || !aliases.Add(Json.Str(row, "alias")))
                        throw new InvalidDataException();
                    sites.Add(new LibrarySite(Json.Str(row, "alias"), Json.Str(row, "url"),
                        Json.Bool(row, "allow_private"), Json.Bool(row, "allow_http")));
                }
            }
            snapshot = text;
            return sites;
        }

        internal void Store(List<LibrarySite> sites)
        {
            if (sites.Count > Limit) throw new InvalidDataException();
            var aliases = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var rows = new List<object>();
            foreach (var site in sites)
            {
                if (!aliases.Add(site.Alias)) throw new InvalidDataException();
                rows.Add(site.Record());
            }
            string text = Json.Text(rows);
            byte[] bytes = Utf8.GetBytes(text);
            if (bytes.Length > MaxBytes) throw new InvalidDataException();
            TicketFile.CheckDestination(path, ".json");
            // Never overwrite a concurrent edit in a second running copy.
            using (new FileStream(path + ".lock", FileMode.CreateNew, FileAccess.Write, FileShare.None,
                                  1, FileOptions.DeleteOnClose))
            {
                if (Read() != snapshot) throw new IOException();
                TicketFile.WriteAtomic(path, snapshot != null, bytes);
                snapshot = text;
            }
        }

        internal string Account(LibrarySite site)
        {
            string user;
            return site != null && users.TryGetValue(site.AccountKey, out user) ? user : "";
        }

        internal void Remember(LibrarySite site, string user)
        {
            if (String.IsNullOrEmpty(user)) users.Remove(site.AccountKey);
            else if (users.Count < Limit || users.ContainsKey(site.AccountKey)) users[site.AccountKey] = user;
        }
    }
}
