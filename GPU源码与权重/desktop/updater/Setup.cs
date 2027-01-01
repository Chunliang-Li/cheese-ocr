using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace Cheese.Update
{
    sealed class Setup : Form
    {
        readonly RadioButton cpu = new RadioButton { Text = "CPU 版", AutoSize = true };
        readonly RadioButton gpu = new RadioButton { Text = "NVIDIA GPU 版（含 CPU）", AutoSize = true };
        readonly CheckBox desktop = new CheckBox { Text = "在桌面创建带版本号的快捷方式", AutoSize = true, Checked = true };
        readonly CheckBox api = new CheckBox { Text = "改用 GitHub API 检测", AutoSize = true };
        readonly Label state = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft, AutoEllipsis = true };
        readonly ProgressBar bar = new ProgressBar { Dock = DockStyle.Fill, Maximum = 100, AccessibleName = "安装进度" };
        readonly Button next = new Button { AutoSize = true, Text = "检查安装包", BackColor = Color.FromArgb(255,209,71), FlatStyle = FlatStyle.Flat };
        readonly Button cancel = new Button { AutoSize = true, Text = "关闭" };
        readonly string expected;
        CancellationTokenSource active;
        string installed;

        [STAThread] static void Main(string[] args)
        {
            if (args.Length != 0 && (args.Length != 3 || (args[0] != "CPU" && args[0] != "GPU") ||
                !Installer.IsVersion(args[1]) || new Version(args[1]) <= new Version(Installer.Floor) ||
                (args[2] != "raw" && args[2] != "api"))) return;
            using (var mutex = new Mutex(false, "cheese-ocr.setup.windows.v1"))
            {
                try { if (!mutex.WaitOne(0)) { MessageBox.Show("安装助手已打开，请在原窗口继续。", "cheese-ocr"); return; } }
                catch (AbandonedMutexException) {}
                ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
                Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new Setup(args));
            }
        }
        Setup(string[] args)
        {
            bool integrated = args.Length > 0; expected = integrated ? args[1] : null;
            gpu.Checked = integrated && args[0] == "GPU"; cpu.Checked = !gpu.Checked;
            api.Checked = integrated && args[2] == "api";
            cpu.Enabled = gpu.Enabled = !integrated;
            Text = "cheese-ocr  ·  安装与更新"; Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            Font = new Font("Microsoft YaHei UI", 10); BackColor = Color.White; ForeColor = Color.FromArgb(39,44,55);
            StartPosition = FormStartPosition.CenterScreen; AutoScaleMode = AutoScaleMode.Font;
            ClientSize = new Size(576, 406); MinimumSize = Size; MaximizeBox = false;
            var grid = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 9, Padding = new Padding(22,18,22,18) };
            grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));
            foreach (int h in new int[] {42,39,65,32,32,0,20,9,47})
                grid.RowStyles.Add(h == 0 ? new RowStyle(SizeType.Percent, 100) : new RowStyle(SizeType.Absolute,h));
            Controls.Add(grid);
            grid.Controls.Add(new Label { Text = integrated ? "安装 cheese-ocr  v" + expected : "选择 Windows 版本", Dock = DockStyle.Fill,
                Font = new Font(Font.FontFamily, 15, FontStyle.Bold), TextAlign = ContentAlignment.MiddleLeft });
            var editions = new FlowLayoutPanel { Dock = DockStyle.Fill }; editions.Controls.AddRange(new Control[]{cpu, gpu}); grid.Controls.Add(editions);
            grid.Controls.Add(new Label { Dock = DockStyle.Fill, Text = "完整包已包含模型。安装到当前用户的独立目录，不覆盖旧版。旧版的设置和校订记录留在原处，不会自动搬移。" });
            grid.Controls.Add(desktop); grid.Controls.Add(api);
            state.Text = "先向 GitHub 核对版本和大小，经你确认后再下载。无需手动解压。";
            grid.Controls.Add(state); grid.Controls.Add(bar);
            var actions = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.RightToLeft };
            actions.Controls.AddRange(new Control[]{next, cancel}); grid.Controls.Add(actions,0,8);
            next.Padding = cancel.Padding = new Padding(9,4,9,4); next.FlatAppearance.BorderSize = 0;
            next.Click += (sender,e) => Begin(); cancel.Click += (sender,e) => Close();
            AcceptButton = next; CancelButton = cancel;
            FormClosing += (sender,e) => { if (active != null) { e.Cancel = true; active.Cancel(); cancel.Enabled = false; state.Text = "正在安全取消…"; } };
            if (integrated) Shown += (sender,e) => Begin();
        }
        void Report(string message, int value)
        {
            BeginInvoke((Action)delegate { if (active != null && !active.IsCancellationRequested) { state.Text = message; bar.Value = value; } });
        }
        bool AddShortcut(string label)
        {
            try
            {
                string folder = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
                if (String.IsNullOrEmpty(folder)) return false;
                string link = Path.Combine(folder, "cheese-ocr " + label + ".lnk");
                if (File.Exists(link) || Directory.Exists(link)) return false;
                dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
                dynamic shortcut = shell.CreateShortcut(link);
                shortcut.TargetPath = installed; shortcut.WorkingDirectory = Path.GetDirectoryName(installed);
                shortcut.IconLocation = installed + ",0"; shortcut.Save(); return File.Exists(link);
            }
            catch (Exception) { return false; }
        }
        async void Begin()
        {
            if (active != null) return;
            if (installed != null)
            {
                try
                {
                    Process.Start(new ProcessStartInfo(installed) { WorkingDirectory = Path.GetDirectoryName(installed), UseShellExecute = false }); Close();
                }
                catch (Exception) { state.Text = "未能启动，请检查系统环境。程序位置：" + installed; }
                return;
            }
            active = new CancellationTokenSource(); var token = active.Token;
            string edition = gpu.Checked ? "GPU" : "CPU"; bool viaApi = api.Checked;
            var job = new Installer(edition, Report, token);
            cpu.Enabled = gpu.Enabled = api.Enabled = desktop.Enabled = next.Enabled = false;
            cancel.Text = "取消"; next.Text = "正在检查…"; bar.Value = 0;
            try
            {
                await Task.Run(() => job.Prepare(expected, viaApi)); token.ThrowIfCancellationRequested();
                string root = Installer.ManagedRoot();
                string message = String.Format("安装 cheese-ocr v{0} · {1} 版？{2}{2}从 GitHub 下载 {3:N0} MiB，安装时需要约 {4:N1} GiB 可用空间。{2}保存到：{5}{2}{2}保留原版与原记录。请先保存当前工作。",
                    job.VersionName, edition, Environment.NewLine, job.DownloadBytes / 1048576.0, job.RequiredBytes / 1073741824.0, Path.Combine(root, job.DirectoryName));
                if (MessageBox.Show(this, message, "确认下载并安装", MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) != DialogResult.Yes)
                { state.Text = "已取消，没有下载安装包。"; return; }
                next.Text = "正在安装…";
                installed = await Task.Run(() => job.Install(root));
                bool link = desktop.Checked && AddShortcut(job.DirectoryName);
                state.Text = (link ? "已安装并创建桌面快捷方式。" : desktop.Checked ? "已安装，未创建快捷方式。" : "已安装。") + "旧版仍可用。" + Environment.NewLine + installed;
                bar.Value = 100;
            }
            catch (Exception e)
            {
                state.Text = token.IsCancellationRequested ? "已取消，原版不受影响。" : e is InvalidDataException ? e.Message :
                    e is WebException ? "连接 GitHub 失败。请检查网络，或切换检测方式后重试。" :
                    e is UnauthorizedAccessException ? "安装目录不可写，原版未改动。请改用完整包。" :
                    e is IOException ? "读取或写入失败，请检查可用空间和文件占用。原版未改动。" :
                    "未能完成安装。请检查稳定版清单和 Windows 环境，或从发布页下载完整包。";
                bar.Value = 0;
            }
            finally
            {
                active.Dispose(); active = null; next.Enabled = cancel.Enabled = true; cancel.Text = "关闭";
                cpu.Enabled = gpu.Enabled = expected == null && installed == null; api.Enabled = desktop.Enabled = installed == null;
                next.Text = installed != null ? "启动新版" : "重新检查";
            }
        }
    }
}