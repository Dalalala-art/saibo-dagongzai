// Build with the Windows .NET Framework C# compiler, no extra runtime.
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyTitle("赛博打工崽")]
[assembly: System.Reflection.AssemblyVersion("1.5.0.0")]

internal static class Launcher
{
    internal const string Name = "赛博打工崽";
    internal const string Version = "1.5.0";
    internal const string Url = "http://127.0.0.1:4899";
    internal static readonly string Data = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "SaiboStudio");
    private static readonly object LogLock = new object();

    internal static void Log(string text)
    {
        if (String.IsNullOrEmpty(text)) return;
        try
        {
            lock (LogLock)
            {
                File.AppendAllText(Path.Combine(Data, "launcher.log"),
                    DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss ") + text + Environment.NewLine,
                    new UTF8Encoding(false));
            }
        }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }

    [STAThread]
    private static int Main(string[] args)
    {
        if (args.Length > 0 && args[0] == "--complete-update")
            return StudioUpdate.Finish(args);
        bool smoke = args.Length == 1 && args[0] == "--smoke-test";
        bool first;
        using (var mutex = new Mutex(true, @"Local\SaiboStudio-4899", out first))
        {
            if (!first)
            {
                if (!smoke) MessageBox.Show("已有启动器在运行，请切回它打开工作台。", Name);
                return 2;
            }
            try
            {
                Directory.CreateDirectory(Data);
                string update;
                using (var host = new Backend())
                {
#if UPDATE_PROOF
                    // Only the CI fixture uses a local backend that exits with a handoff.
                    host.Start();
                    var timer = Stopwatch.StartNew();
                    while (host.Running && timer.ElapsedMilliseconds < 30000) Thread.Sleep(50);
                    if (!host.Updating) return 3;
#else
                    if (smoke)
                    {
                        host.Start();
                        host.WaitUntilReady();
                        Log("安装检查通过，准备关闭测试服务。");
                        return 0;
                    }
                    Application.EnableVisualStyles();
                    Application.SetCompatibleTextRenderingDefault(false);
                    using (var form = new LaunchWindow(host)) Application.Run(form);
#endif
                    update = host.ReadUpdate();
                }
                // Start outside the Python Job Object, after closing it.
                if (update != null) StudioUpdate.Begin(update);
                return 0;
            }
            catch (Exception error)
            {
                Log(error.ToString());
                if (!smoke) MessageBox.Show(error.Message, Name, MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
            finally { mutex.ReleaseMutex(); }
        }
    }
}

// Only the local Python service and its descendants belong to this job.
// The browser opened by the launcher stays outside it.
internal sealed class Backend : IDisposable
{
    [StructLayout(LayoutKind.Sequential)]
    private struct BasicLimits
    {
        internal long PerProcessUserTime, PerJobUserTime;
        internal uint Flags;
        internal UIntPtr MinSet, MaxSet;
        internal uint ProcessLimit;
        internal UIntPtr Affinity;
        internal uint Priority, Scheduling;
    }
    [StructLayout(LayoutKind.Sequential)]
    private struct JobLimits
    {
        internal BasicLimits Basic;
        internal ulong Reads, Writes, Other, ReadBytes, WriteBytes, OtherBytes;
        internal UIntPtr ProcessMemory, JobMemory, PeakProcessMemory, PeakJobMemory;
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr CreateJobObject(IntPtr attributes, string name);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetInformationJobObject(IntPtr job, int infoClass, ref JobLimits info, uint size);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
    [DllImport("kernel32.dll")]
    private static extern bool CloseHandle(IntPtr handle);

    private IntPtr job;
    private Process child;
    private volatile bool announced;
    private volatile bool stopping;
    private string handoff;
    private readonly ManualResetEvent stdoutClosed = new ManualResetEvent(false);
    private const string PortBusy = "端口 4899 已被占用。请关闭占用它的程序后重新启动工作台。";

    internal bool Running { get { return !stopping && child != null && !child.HasExited; } }
    internal bool Updating { get { return !stopping && child != null && child.HasExited && child.ExitCode == 77; } }

    internal string ReadUpdate()
    {
        if (!Updating) return null;
        if (!stdoutClosed.WaitOne(5000) || String.IsNullOrEmpty(handoff))
            throw new InvalidDataException("未收到完整的更新指令。原安装未改动。");
        return handoff;
    }

    internal void Start()
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string python = Path.Combine(root, @"runtime\python\python.exe");
        if (!File.Exists(python) || !File.Exists(Path.Combine(root, @"windows\start.py")))
            throw new FileNotFoundException("缺少工作台程序，请使用完整安装包重新安装。");
        var port = new TcpListener(IPAddress.Loopback, 4899);
        try { port.ExclusiveAddressUse = true; port.Start(); }
        catch (SocketException ex) { throw new InvalidOperationException(PortBusy, ex); }
        finally { port.Stop(); }

        job = CreateJobObject(IntPtr.Zero, null);
        if (job == IntPtr.Zero) throw new Win32Exception(Marshal.GetLastWin32Error());
        var limits = new JobLimits();
        limits.Basic.Flags = 0x2000; // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if (!SetInformationJobObject(job, 9, ref limits, (uint)Marshal.SizeOf(typeof(JobLimits))))
            throw new Win32Exception(Marshal.GetLastWin32Error());

        var info = new ProcessStartInfo(python, @"-B -X utf8 -u windows\start.py")
        {
            UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = root,
            RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
        };
        info.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
        info.EnvironmentVariables["PYTHONUTF8"] = "1";
        info.EnvironmentVariables["PYTHONNOUSERSITE"] = "1";
        info.EnvironmentVariables["SAIBO_LAUNCHER_PID"] = Process.GetCurrentProcess().Id.ToString();
        info.EnvironmentVariables.Remove("PYTHONHOME");
        info.EnvironmentVariables.Remove("PYTHONPATH");
        Launcher.Log("正在启动工作台 " + Launcher.Version);
        child = Process.Start(info);
        if (child == null) throw new InvalidOperationException("本机服务未启动。");
        if (!AssignProcessToJobObject(job, child.Handle))
        {
            var error = new Win32Exception(Marshal.GetLastWin32Error());
            if (!child.HasExited) child.Kill();
            throw error;
        }
        child.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e)
        {
            if (e.Data == null) stdoutClosed.Set();
            else if (e.Data.StartsWith("SAIBO_UPDATE ", StringComparison.Ordinal))
                handoff = handoff == null ? e.Data : "";
            else if (e.Data == Launcher.Name + " " + Launcher.Url) announced = true;
            else Launcher.Log(e.Data);
        };
        child.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e) { Launcher.Log(e.Data); };
        child.BeginOutputReadLine();
        child.BeginErrorReadLine();
    }

    private static bool Healthy()
    {
        var request = (HttpWebRequest)WebRequest.Create(Launcher.Url + "/api/health");
        request.AllowAutoRedirect = false;
        request.Proxy = null;
        request.KeepAlive = false;
        request.Timeout = request.ReadWriteTimeout = 1500;
        using (var response = (HttpWebResponse)request.GetResponse())
        {
            if (response.StatusCode != HttpStatusCode.OK || response.ContentLength < 1 ||
                response.ContentLength > 2048) return false;
            using (var input = new StreamReader(response.GetResponseStream(), Encoding.UTF8))
            {
                string json = input.ReadToEnd();
                return Regex.IsMatch(json, @"[,{]\s*""app""\s*:\s*""赛博打工崽""\s*[,}]")
                    && Regex.IsMatch(json, @"[,{]\s*""windowsVersion""\s*:\s*""" +
                        Regex.Escape(Launcher.Version) + @"""\s*[,}]");
            }
        }
    }

    internal void WaitUntilReady()
    {
        var watch = Stopwatch.StartNew();
        while (watch.ElapsedMilliseconds < 60000)
        {
            if (!Running) throw new InvalidOperationException("工作台启动失败，请在数据目录查看 launcher.log。");
            // Never trust an existing listener or follow redirects to a different host.
            if (announced)
            {
                try
                {
                    if (!Healthy()) throw new InvalidOperationException("本机服务版本不匹配，请重新安装。");
                    if (Running) { Launcher.Log("本机服务就绪。"); return; }
                }
                catch (WebException) { }
            }
            Thread.Sleep(200);
        }
        throw new TimeoutException("启动超时，请在数据目录查看 launcher.log。");
    }

    public void Dispose()
    {
        if (stopping) return;
        stopping = true;
        if (job != IntPtr.Zero) CloseHandle(job);
        if (child != null)
        {
            try
            {
                if (!child.WaitForExit(5000) && !child.HasExited)
                {
                    child.Kill();
                    if (!child.WaitForExit(5000)) throw new TimeoutException("后台服务未能停止。");
                }
            }
            finally { child.Dispose(); }
        }
        Launcher.Log("本机服务已停止。");
    }
}

internal sealed class LaunchWindow : Form
{
    private static readonly Color Blue = Color.FromArgb(17, 104, 229);
    private static readonly Color Ink = Color.FromArgb(24, 32, 48);
    private readonly Backend host;
    private readonly Label status;
    private readonly Button open;
    private readonly System.Windows.Forms.Timer ticker = new System.Windows.Forms.Timer();
    private volatile bool ready;
    private volatile string error;

    private Label AddLabel(string text, float size, bool bold, Color color, Rectangle bounds)
    {
        var label = new Label {
            Text = text, ForeColor = color, Bounds = bounds,
            Font = new Font("Microsoft YaHei UI", size, bold ? FontStyle.Bold : FontStyle.Regular),
            TextAlign = ContentAlignment.MiddleLeft
        };
        Controls.Add(label);
        return label;
    }

    private Button AddButton(string text, int left, int width, bool primary, EventHandler click)
    {
        var button = new Button {
            Text = text, FlatStyle = FlatStyle.Flat, Cursor = Cursors.Hand,
            Bounds = new Rectangle(left, 198, width, 43),
            ForeColor = primary ? Color.White : Ink,
            BackColor = primary ? Blue : Color.FromArgb(237, 241, 248)
        };
        button.FlatAppearance.BorderSize = 0;
        button.Click += click;
        Controls.Add(button);
        return button;
    }

    internal LaunchWindow(Backend backend)
    {
        host = backend;
        Text = Launcher.Name + "  ·  Windows";
        Icon = System.Drawing.Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        Font = new Font("Microsoft YaHei UI", 10);
        AutoScaleMode = AutoScaleMode.Dpi;
        AutoScaleDimensions = new SizeF(96, 96);
        StartPosition = FormStartPosition.CenterScreen;
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        BackColor = Color.White;
        ClientSize = new Size(538, 273);
        AddLabel(Launcher.Name, 21, true, Ink, new Rectangle(30, 25, 345, 48));
        AddLabel("v" + Launcher.Version, 10, false, Blue, new Rectangle(446, 34, 85, 28));
        AddLabel("医生口播与医学科普视频工作台", 10, false, Color.SlateGray, new Rectangle(32, 75, 464, 28));
        status = AddLabel("正在启动本机服务…", 10, false, Blue, new Rectangle(32, 115, 470, 63));
        open = AddButton("打开工作台", 34, 190, true, delegate { Open(Launcher.Url); });
        open.Enabled = false;
        AddButton("数据目录", 237, 127, false, delegate { Open(Launcher.Data); });
        AddButton("停止并退出", 377, 127, false, delegate { Close(); });
        Shown += delegate
        {
            try
            {
                host.Start();
                ThreadPool.QueueUserWorkItem(delegate
                {
                    try { host.WaitUntilReady(); ready = true; }
                    catch (Exception ex) { Launcher.Log(ex.ToString()); error = ex.Message; }
                });
            }
            catch (Exception ex) { Launcher.Log(ex.ToString()); error = ex.Message; }
            ticker.Start();
        };
        ticker.Interval = 350;
        ticker.Tick += delegate
        {
            if (error != null || (ready && !host.Running))
            {
                ticker.Stop();
                if (ready && host.Updating) { Close(); return; }
                host.Dispose();
                open.Enabled = false;
                status.ForeColor = Color.Firebrick;
                status.Text = error ?? "本机服务已中断。请查看日志后重新启动。";
            }
            else if (ready && !open.Enabled)
            {
                status.Text = "本机服务正在运行。制作期间请保持此窗口开启。";
                status.ForeColor = Color.SeaGreen;
                open.Enabled = true;
                Open(Launcher.Url);
            }
        };
        FormClosing += delegate(object sender, FormClosingEventArgs e)
        {
            if (host.Running && e.CloseReason == CloseReason.UserClosing &&
                MessageBox.Show(this, "退出会中断正在进行的任务。请先确认已保存需要的内容。\n现在停止工作台吗？",
                Text, MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2)
                != DialogResult.Yes) { e.Cancel = true; return; }
            ticker.Dispose();
        };
    }

    private void Open(string path)
    {
        try
        {
            if (path == Launcher.Url && !host.Running) return;
            using (Process.Start(new ProcessStartInfo(path) { UseShellExecute = true })) { }
        }
        catch (Exception ex)
        {
            Launcher.Log(ex.ToString());
            MessageBox.Show(this, "自动打开失败，请手动打开\n" + path, Text);
        }
    }
}
