// Windows full-package protocol 1. Only HTTPS at the two project repositories; no feed-supplied URLs.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net;
using System.Runtime.Serialization.Json;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Threading;

namespace Cheese.Update
{
    public class Feed { public int schema_version; public string project, channel; public Release full_release; }
    public class Release { public string tag; public Channel windows; }
    public class Channel { public int protocol; public string sha256; public long cpu_bytes, gpu_bytes; }
    public class Index { public int protocol; public string project, version; public Package cpu, gpu; }
    public class Digest { public long size; public string sha256; }
    public class Entry : Digest { public string path; }
    public class Package { public Digest[] parts; public Entry[] files; }

    internal sealed class Installer
    {
        const string Project = "Chunliang-Li/cheese-ocr";
        const string FeedUrl = "https://raw.githubusercontent.com/" + Project + "-updates/main/manifest.json";
        const string ApiUrl = "https://api.github.com/repos/" + Project + "-updates/contents/manifest.json?ref=main";
        internal const string Floor = "1.2.0";
        const long GiB = 1L << 30;
        // All callers, including offline tests, use the same size, digest and path checks.
        internal delegate void Fetch(string url, Action<Stream> receive);
        readonly Fetch fetch;
        readonly Action<string,int> progress;
        readonly CancellationToken stop;
        readonly string edition;
        readonly byte[] buffer = new byte[256 * 1024];
        string baseUrl;
        Package package;
        public string VersionName { get; private set; }
        public long DownloadBytes { get; private set; }
        public long RequiredBytes { get; private set; }
        public string FilePrefix { get { return "cheese-ocr-v" + VersionName + "-Windows-x64-" + edition; } }
        public string DirectoryName { get { return edition + "-v" + VersionName; } }

        public Installer(string variant, Action<string,int> report, CancellationToken token, Fetch transport = null)
        {
            Check(variant == "CPU" || variant == "GPU", "不支持此安装类型。");
            edition = variant; progress = report; stop = token; fetch = transport ?? Network;
        }
        static void Check(bool ok, string message = "安装清单不完整或不匹配。请稍后重新检测。")
        {
            if (!ok) throw new InvalidDataException(message);
        }
        internal static bool IsVersion(string value)
        {
            return Regex.IsMatch(value ?? "", @"\A(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}\z");
        }
        static bool HashText(string s) { return Regex.IsMatch(s ?? "", @"\A[a-f0-9]{64}\z"); }
        static string Hex(byte[] value) { return BitConverter.ToString(value).Replace("-", "").ToLowerInvariant(); }

        internal static bool Trusted(Uri uri, bool redirect)
        {
            if (uri == null || !uri.IsAbsoluteUri || uri.Scheme != Uri.UriSchemeHttps || !uri.IsDefaultPort ||
                uri.UserInfo.Length != 0 || uri.Fragment.Length != 0) return false;
            if (redirect) return uri.Host == "release-assets.githubusercontent.com" ||
                uri.Host == "objects.githubusercontent.com" || uri.Host == "github-releases.githubusercontent.com";
            return uri.AbsoluteUri == FeedUrl || uri.AbsoluteUri == ApiUrl ||
                (uri.Host == "github.com" && uri.AbsolutePath.StartsWith("/" + Project + "/releases/download/v", StringComparison.Ordinal));
        }
        void Network(string url, Action<Stream> receive)
        {
            Uri uri = new Uri(url);
            for (int hop = 0; hop <= 3; hop++)
            {
                stop.ThrowIfCancellationRequested();
                Check(Trusted(uri, hop > 0), "下载地址不属于指定的 GitHub 发布服务。");
                var request = (HttpWebRequest)WebRequest.Create(uri);
                request.UserAgent = "cheese-ocr-setup";
                request.AllowAutoRedirect = false; request.UseDefaultCredentials = false;
                request.Timeout = 20000; request.ReadWriteTimeout = 45000;
                request.CachePolicy = new System.Net.Cache.RequestCachePolicy(System.Net.Cache.RequestCacheLevel.NoCacheNoStore);
                if (url == ApiUrl) request.Accept = "application/vnd.github.raw+json";
                using (stop.Register(request.Abort))
                using (var response = (HttpWebResponse)request.GetResponse())
                {
                    int code = (int)response.StatusCode;
                    if (code == 301 || code == 302 || code == 303 || code == 307 || code == 308)
                    {
                        Check(url != FeedUrl && url != ApiUrl && !String.IsNullOrEmpty(response.Headers["Location"]));
                        uri = new Uri(uri, response.Headers["Location"]);
                        continue;
                    }
                    Check(code == 200, "下载未成功，请稍后重试。");
                    using (var body = response.GetResponseStream()) receive(body);
                    return;
                }
            }
            throw new InvalidDataException("下载重定向过多。");
        }
        T Json<T>(string url, int max, string expected = null)
        {
            using (var data = new MemoryStream())
            {
                fetch(url, delegate(Stream input) {
                    int n;
                    while ((n = input.Read(buffer, 0, Math.Min(buffer.Length, max + 1))) != 0)
                    {
                        stop.ThrowIfCancellationRequested(); Check(data.Length + n <= max);
                        data.Write(buffer, 0, n);
                    }
                });
                data.Position = 0;
                if (expected != null) using (var hash = SHA256.Create())
                    Check(Hex(hash.ComputeHash(data)) == expected, "主仓安装索引与更新仓摘要不一致，已停止。");
                data.Position = 0;
                return (T)new DataContractJsonSerializer(typeof(T)).ReadObject(data);
            }
        }

        internal static void SafeEntry(string name, HashSet<string> names)
        {
            Check(!String.IsNullOrEmpty(name) && name.Length <= 165 && names.Add(name));
            string[] segments = name.Split('/');
            Check(segments[0] != "用户设置" && segments[0] != "识别结果");
            foreach (string part in segments)
            {
                Check(Regex.IsMatch(part, @"\A[\p{L}\p{Nd}_-][\p{L}\p{Nd}_.-]*\z") && !part.EndsWith(".") &&
                    !Regex.IsMatch(part.Split('.')[0], @"\A(CON|NUL|AUX|PRN|COM[0-9]|LPT[0-9])\z", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant),
                    "安装清单中有不安全的路径。");
            }
        }

        public void Prepare(string expected, bool api)
        {
            package = null; stop.ThrowIfCancellationRequested();
            progress("核对 GitHub 稳定版与安装清单…", 0);
            Feed feed = Json<Feed>(api ? ApiUrl : FeedUrl, 65536);
            Check(feed != null && feed.schema_version == 1 && feed.project == Project && feed.channel == "stable");
            Release release = feed.full_release;
            Check(release != null && release.tag != null && release.tag.StartsWith("v", StringComparison.Ordinal) && release.windows != null,
                "稳定版暂未提供自动安装包。请稍后重试或到发布页下载完整包。");
            string version = release.tag.Substring(1);
            Check(IsVersion(version) && new Version(version) >= new Version(Floor));
            Check(expected == null || version == expected, "稳定版本已变化，请在工作台重新检测。");
            var channel = release.windows;
            Check(channel.protocol == 1 && HashText(channel.sha256));
            baseUrl = "https://github.com/" + Project + "/releases/download/v" + version + "/";
            Index plan = Json<Index>(baseUrl + "Windows-Install.json", 1024 * 1024, channel.sha256);
            Check(plan != null && plan.project == Project && plan.protocol == 1 && plan.version == version);
            Package p = edition == "GPU" ? plan.gpu : plan.cpu;
            Check(p != null && p.parts != null && p.files != null && p.files.Length > 0 && p.files.Length <= 6000);
            Check(edition == "CPU" ? p.parts.Length == 1 : p.parts.Length >= 2 && p.parts.Length <= 12);
            foreach (var part in p.parts) Check(part != null && HashText(part.sha256) && part.size > 0 && part.size <= 2 * GiB);
            var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (var item in p.files)
            {
                Check(item != null && HashText(item.sha256) && item.size >= 0 && item.size <= 4 * GiB);
                SafeEntry(item.path, names);
            }
            Check(names.Contains("cheese-ocr.exe") && names.Contains("cheese-ocr-Windows-Setup.exe") &&
                names.Contains("app/component-versions.json") &&
                names.Contains("app/ppsv3-env/python.exe") && names.Contains("程序文件SHA256.txt") &&
                names.Contains("overlay/device69.py") == (edition == "GPU"));
            DownloadBytes = p.parts.Sum(x => x.size);
            Check(DownloadBytes == (edition == "CPU" ? channel.cpu_bytes : channel.gpu_bytes));
            RequiredBytes = DownloadBytes + p.files.Sum(x => x.size) + 256 * 1024 * 1024;
            Check(RequiredBytes <= 32 * GiB); VersionName = version; package = p;
        }

        int lastPercent = -1;
        void Pump(Stream input, Stream output, Digest item, bool requireEnd, long before, long total, bool installing, string label)
        {
            using (var hash = SHA256.Create())
            {
                long sent = 0;
                while (sent < item.size)
                {
                    stop.ThrowIfCancellationRequested();
                    int n = input.Read(buffer, 0, (int)Math.Min(buffer.Length, item.size - sent));
                    Check(n != 0, "文件未读完。请检查网络或系统解压支持后重试。");
                    hash.TransformBlock(buffer, 0, n, buffer, 0);
                    output.Write(buffer, 0, n); sent += n;
                    int percent = (int)((before + sent) * (installing ? 35 : 64) / total) + (installing ? 64 : 0);
                    if (percent != lastPercent)
                    {
                        lastPercent = percent;
                        progress(label + String.Format("　{0:N0} / {1:N0} MiB", (before + sent) / 1048576.0, total / 1048576.0), percent);
                    }
                }
                if (requireEnd) Check(input.ReadByte() == -1, "文件超出清单长度。");
                hash.TransformFinalBlock(buffer, 0, 0);
                Check(Hex(hash.Hash) == item.sha256, "SHA-256 校验不通过，已停止安装。请重新下载。");
            }
        }
        void Download(FileStream packed)
        {
            for (int i = 0; i < package.parts.Length; i++)
            {
                stop.ThrowIfCancellationRequested();
                string name = FilePrefix + (edition == "CPU" ? ".zip" : ".7z." + (i + 1).ToString("D3", System.Globalization.CultureInfo.InvariantCulture));
                string step = "下载并校验 " + edition + (edition == "CPU" ? "" : String.Format(" 第 {0}/{1} 卷", i + 1, package.parts.Length));
                fetch(baseUrl + name, stream => Pump(stream, packed, package.parts[i], true, packed.Position, DownloadBytes, false, step));
            }
            Check(packed.Length == DownloadBytes); packed.Flush();
        }
        void Extract(string target, Func<Entry, Stream> read, bool shared)
        {
            long written = 0, total = package.files.Sum(x => x.size);
            foreach (var item in package.files)
            {
                stop.ThrowIfCancellationRequested();
                string file = Path.GetFullPath(Path.Combine(target, item.path));
                Check(file.StartsWith(target + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase) && file.Length < 259,
                    "本机安装路径过长。请使用完整包并解压到较短的路径。");
                string parent = Path.GetDirectoryName(file); Directory.CreateDirectory(parent); CheckTree(parent);
                Stream input = read(item);
                using (shared ? null : input)
                using (var writer = new FileStream(file, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                    Pump(input, writer, item, !shared, written, total, true, "展开并逐项校验");
                written += item.size;
            }
        }
        void ExpandZip(string archive, string target)
        {
            using (var file = File.OpenRead(archive))
            using (var zip = new ZipArchive(file, ZipArchiveMode.Read))
            {
                Check(zip.Entries.Count == package.files.Length);
                Extract(target, item => {
                    var member = zip.GetEntry("CPU/" + item.path);
                    Check(member != null && member.Length == item.size); return member.Open();
                }, false);
            }
        }
        void ExpandVolumes(string archive, string target)
        {
            // tar emits bytes only. No path, link or permission from the 7z is applied to disk.
            string tar = Path.Combine(Environment.SystemDirectory, "tar.exe");
            Check(File.Exists(tar), "系统缺少 tar。请使用新版 Windows 或从发布页手动解压 GPU 完整包。");
            var start = new ProcessStartInfo(tar, "-xOf payload.7z") {
                WorkingDirectory = Path.GetDirectoryName(archive), UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardOutput = true, RedirectStandardError = true
            };
            start.EnvironmentVariables.Remove("TAR_OPTIONS");
            using (var process = Process.Start(start))
            {
                Action kill = () => { try { if (!process.HasExited) process.Kill(); } catch (InvalidOperationException) {} catch (System.ComponentModel.Win32Exception) {} };
                try
                {
                    process.BeginErrorReadLine();
                    using (stop.Register(kill))
                    using (var stream = process.StandardOutput.BaseStream)
                    {
                        Extract(target, item => stream, true);
                        Check(stream.ReadByte() == -1 && process.WaitForExit(30000) && process.ExitCode == 0,
                            "系统未完整展开 GPU 包。请更新 Windows 或使用发布页的 7-Zip 方案。");
                    }
                }
                finally { kill(); process.WaitForExit(5000); }
            }
        }
        internal static void CheckTree(string dir)
        {
            for (var current = new DirectoryInfo(dir); current != null; current = current.Parent)
                Check((current.Attributes & FileAttributes.ReparsePoint) == 0, "目标目录含有链接，已停止安装。");
        }
        internal static string ManagedRoot()
        {
            string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            Check(!String.IsNullOrEmpty(local) && Path.IsPathRooted(local));
            return Path.Combine(local, "Programs", "cheese-ocr");
        }
        static void DiscardStage(string path)
        {
            // Only our random scratch directory. Never recurse through junctions or clean unrelated files.
            if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0) return;
            foreach (string child in Directory.EnumerateDirectories(path)) DiscardStage(child);
            foreach (string file in Directory.EnumerateFiles(path)) File.Delete(file);
            Directory.Delete(path, false);
        }
        public string Install(string root)
        {
            Check(package != null); stop.ThrowIfCancellationRequested();
            root = Path.GetFullPath(root);
            var drive = new DriveInfo(Path.GetPathRoot(root));
            Check(drive.DriveType == DriveType.Fixed && drive.AvailableFreeSpace >= RequiredBytes,
                "系统盘可用空间不足或不是本地磁盘。请清理空间或选择手动安装。");
            string ancestor = root;
            while (!Directory.Exists(ancestor)) { ancestor = Path.GetDirectoryName(ancestor); Check(!String.IsNullOrEmpty(ancestor)); }
            CheckTree(ancestor); Directory.CreateDirectory(root); CheckTree(root);
            string dest = Path.Combine(root, DirectoryName);
            Check(!Directory.Exists(dest) && !File.Exists(dest), "这个版本已安装或同名目录已存在。没有覆盖任何文件，请使用已安装的快捷方式。");
            string scratch = Path.Combine(root, ".stage-" + Guid.NewGuid().ToString("N"));
            string target = Path.Combine(scratch, "app");
            string archive = Path.Combine(scratch, edition == "GPU" ? "payload.7z" : "payload.zip");
            Directory.CreateDirectory(target); CheckTree(target);
            try
            {
                using (var file = new FileStream(archive, FileMode.CreateNew, FileAccess.Write, FileShare.None)) Download(file);
                stop.ThrowIfCancellationRequested(); progress("解压并校验每个文件…", 64);
                if (edition == "CPU") ExpandZip(archive, target); else ExpandVolumes(archive, target);
                stop.ThrowIfCancellationRequested(); CheckTree(target);
                // Same-volume publish: a cancelled or corrupt download is never an installed version.
                Directory.Move(target, dest);
                return Path.Combine(dest, "cheese-ocr.exe");
            }
            finally
            {
                try { DiscardStage(scratch); } catch (IOException) {} catch (UnauthorizedAccessException) {}
            }
        }
    }
}