// Drive the actual worker without starting either synthetic executable.
using System;
using System.IO;
using Yiqikan;

class WorkerTests
{
    static void Require(bool ok, string message)
    {
        if (!ok) throw new Exception(message);
    }

    static void Main(string[] args)
    {
        string mode = args[0], work = Environment.CurrentDirectory;
        string root = Directory.GetParent(work).Parent.FullName;
        var worker = new UpdateWorker(work);
        try { worker.Prepare("v1.0.0", "v1.1.0", args[1]); }
        catch (InvalidDataException) { if (mode == "reject") return; throw; }
        catch (IOException) { if (mode == "reject") return; throw; }
        Require(mode != "reject", "unexpectedly prepared unsafe update");
        string added = Path.Combine(root, "interface/new/page.js");
        if (mode == "stage" || mode == "Program-before")
            File.AppendAllText(Path.Combine(work, mode, "Yiqikan.exe"), "changed");
        int restarts = 0;
        try
        {
            // Allow verification reads but hold back replacement of the executable,
            // which is installed after both new and obsolete files have been changed.
            using (var held = mode == "locked" ? File.Open(Path.Combine(root, "Yiqikan.exe"),
                FileMode.Open, FileAccess.Read, FileShare.Read) : null)
            {
                worker.Apply(delegate
                {
                    ++restarts;
                    Require(File.Exists(added), "restart before install");
                    if (mode == "restart") throw new IOException("unable to start");
                });
            }
        }
        catch (Exception ex)
        {
            if (mode == "locked" || mode == "restart")
                Require(ex is IOException && File.Exists(added), "did not reach partial update");
            else if (mode == "stage" || mode == "Program-before")
                Require(ex is InvalidDataException && !File.Exists(added), "tampered file was accepted");
            else throw;
            Require(restarts == (mode == "restart" ? 1 : 0), "wrong restart count");
            Require(worker.Restore(), "restore failed");
            return;
        }
        Require(mode == "install" && restarts == 1, "unexpected install");
    }
}
