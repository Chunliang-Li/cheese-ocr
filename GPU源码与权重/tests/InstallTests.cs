// Offline only. Run against a freshly generated index and unchanged official archives.
using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
namespace Cheese.Update
{
    class InstallTests
    {
        static void Must(bool ok) { if (!ok) throw new Exception("test assertion failed"); }
        static void Refuses(Action f)
        {
            try { f(); } catch (InvalidDataException) { return; }
            throw new Exception("failure did not stop the install");
        }
        static void Main(string[] args)
        {
            string info = Path.GetFullPath(args[0]), files = Path.GetFullPath(args[1]), root = Path.GetFullPath(args[2]);
            Must(!Directory.Exists(root)); Directory.CreateDirectory(root);
            string old = Path.Combine(root,"test-old"); File.WriteAllText(old,"keep");
            Must(Installer.Trusted(new Uri("https://release-assets.githubusercontent.com/file"),true));
            foreach (string u in new [] { "https://example.org/a", "http://objects.githubusercontent.com/", "https://objects.githubusercontent.com.invalid/a", "https://example.org@objects.githubusercontent.com/a", "file:///x", "https://release-assets.githubusercontent.com:9443/a" })
                Must(!Installer.Trusted(new Uri(u),true));
            foreach (string v in new [] { "01.0.1", "1.3", "v1.3.2", "1.2.0-rc", "1.2.0/..", "2.3.4.5", "1x2x3" }) Must(!Installer.IsVersion(v));
            Must(Installer.IsVersion("1.10.0"));
            foreach (string name in new [] { "../x", "a/b:c", "a//b", "..", "C:/x", "a/Aux.txt", "用户设置/x", "识别结果/x", "/root" })
                Refuses(() => Installer.SafeEntry(name, new System.Collections.Generic.HashSet<string>()));
            foreach (string edition in args.Skip(3))
            {
                var cancel = new CancellationTokenSource(); string mode = "valid"; int last = 0;
                Installer.Fetch local = (url, read) => {
                    string leaf = new Uri(url).Segments.Last();
                    Must(!leaf.Contains("..") && !leaf.Contains("%"));
                    if (leaf == "manifest.json" || leaf == "Windows-Install.json") {
                        var data = File.ReadAllBytes(Path.Combine(info, leaf));
                        if (mode == "other-channel" && leaf == "manifest.json") data = Encoding.UTF8.GetBytes(Encoding.UTF8.GetString(data).Replace("stable", "beta"));
                        if (mode == "index" && leaf == "Windows-Install.json") data[data.Length-1] ^= 1;
                        using (var stream = new MemoryStream(data)) read(stream); return;
                    }
                    Must(leaf.Contains("Windows-x64-" + edition));
                    using (var src = File.OpenRead(Path.Combine(files,leaf))) {
                        if (mode == "short") { using (var stream = new MemoryStream(new byte[15])) read(stream); return; }
                        if (mode == "cancel") cancel.Cancel();
                        read(src);
                    }
                };
                var job = new Installer(edition, (text,p) => {last = p;}, cancel.Token, local);
                mode = "other-channel"; Refuses(() => job.Prepare(null,false));
                mode = "index"; Refuses(() => job.Prepare(null,true));
                mode = "valid"; Refuses(() => job.Prepare("0.0.1",false));
                job.Prepare(null,true); Must(job.RequiredBytes > job.DownloadBytes);
                mode = "short"; Refuses(() => job.Install(root));
                mode = "cancel"; bool aborted = false;
                try { job.Install(root); } catch (OperationCanceledException) { aborted = true; }
                Must(aborted && !Directory.GetDirectories(root,".stage-*").Any() && !Directory.Exists(Path.Combine(root, job.DirectoryName)));
                mode = "valid"; job = new Installer(edition, (text,p) => {last = p;}, CancellationToken.None, local);
                job.Prepare(null,false); string exe = job.Install(root);
                Must(last == 99 && File.Exists(exe) && File.ReadAllText(old) == "keep");
                Refuses(() => job.Install(root));
                Must(!Directory.GetDirectories(root,".stage-*").Any());
                Console.WriteLine("OK {0}: {1} bytes, endpoint and path rejection, bad index, version pin, interruption, cancellation, all files, no overwrite",edition,job.DownloadBytes);
            }
        }
    }
}