// An installed launcher copies itself to the private staging folder so Inno
// can replace the original launcher after all its file handles have closed.
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;
using Microsoft.Win32;
using Microsoft.Win32.SafeHandles;

internal sealed class StudioUpdate
{
    private readonly string nonce, version, hash, folder, package, helper;
    private static readonly StringComparison Same = StringComparison.OrdinalIgnoreCase;
    private const string Product = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\DalalalaArt.SaiboStudio_is1";

    internal StudioUpdate(string line)
    {
        var match = Regex.Match(line, @"\ASAIBO_UPDATE ([0-9a-f]{32}) ([0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}) ([0-9a-f]{64})\z");
        if (!match.Success) throw new InvalidDataException("更新指令无效。");
        nonce = match.Groups[1].Value;
        version = match.Groups[2].Value;
        hash = match.Groups[3].Value;
        var target = new Version(version);
        if (target.ToString() != version || target <= new Version(Launcher.Version))
            throw new InvalidDataException("更新版本必须高于已安装版本。");

        string updates = Path.Combine(Launcher.Data, "updates");
        folder = Path.Combine(updates, nonce);
        package = Path.Combine(folder, "SaiboStudio-" + version + "-Windows-x64-Setup.exe");
        helper = Path.Combine(folder, "SaiboStudio.Update.exe");
        foreach (string path in new [] { Launcher.Data, updates, folder, package }) CheckPath(path);
    }

    private static void CheckPath(string path)
    {
        if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
            throw new IOException("更新路径不能使用链接或目录联接。");
    }

    private static string Installed(string expected)
    {
        using (var key = Registry.CurrentUser.OpenSubKey(Product))
        {
            if (key == null || key.GetValue("DisplayVersion") as string != expected)
                throw new InvalidDataException("安装版本与记录不符，请在应用列表中核对已安装版本。");
            string directory = key.GetValue("InstallLocation") as string;
            if (String.IsNullOrEmpty(directory) || !Path.IsPathRooted(directory))
                throw new InvalidDataException("未找到当前用户安装目录。");
            directory = Path.GetFullPath(directory).TrimEnd('\\');
            string home = Environment.GetEnvironmentVariable("SAIBO_HOME");
            foreach (string data in new [] { Launcher.Data, home })
            {
                if (String.IsNullOrEmpty(data)) continue;
                string root = Path.GetFullPath(data).TrimEnd('\\') + "\\";
                if (root.StartsWith(directory + "\\", Same) || (directory + "\\").StartsWith(root, Same))
                    throw new InvalidDataException("程序目录和数据目录重叠，请先核实安装位置。");
            }
            string exe = Path.Combine(directory, "SaiboStudio.exe");
            CheckPath(directory);
            CheckPath(exe);
            if (AssemblyName.GetAssemblyName(exe).Version.ToString(3) != expected)
                throw new InvalidDataException("启动器版本不符，已停止自动更新。");
            return exe;
        }
    }

    private FileStream VerifiedPackage()
    {
        CheckPath(package);
        var stream = File.Open(package, FileMode.Open, FileAccess.Read, FileShare.Read);
        try
        {
            using (var sha = SHA256.Create())
            {
                var actual = BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
                if (actual != hash) throw new InvalidDataException("安装包校验失败，请重新下载。");
            }
            return stream;
        }
        catch { stream.Dispose(); throw; }
    }

    // .NET Framework doesn't consistently support NTFS streams through File.Open.
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern SafeFileHandle CreateFile(string name, uint access, uint share, IntPtr security,
        uint creation, uint flags, IntPtr template);

    private void MarkInternetDownload(string file)
    {
        using (var handle = CreateFile(file + ":Zone.Identifier", 0xC0000000, 0, IntPtr.Zero, 4, 0, IntPtr.Zero))
        {
            if (handle.IsInvalid) throw new Win32Exception(Marshal.GetLastWin32Error(), "无法标记安装包的网络来源。");
            using (var stream = new FileStream(handle, FileAccess.ReadWrite))
            {
                if (stream.Length != 0)
                {
                    if (stream.Length > 16384) throw new InvalidDataException("下载来源标记过长。");
                    using (var text = new StreamReader(stream))
                        if (!Regex.IsMatch(text.ReadToEnd(), @"(?m)^ZoneId=[34]\r?$"))
                            throw new InvalidDataException("安装包的下载来源标记异常。");
                    return;
                }
                var mark = Encoding.ASCII.GetBytes("[ZoneTransfer]\r\nZoneId=3\r\nHostUrl=https://github.com/" +
                    "Dalalala-art/saibo-dagongzai/releases/download/v" + version + "/" + Path.GetFileName(package) + "\r\n");
                stream.Write(mark, 0, mark.Length);
            }
        }
    }

    internal static void Begin(string line)
    {
        var update = new StudioUpdate(line);
        var self = Assembly.GetExecutingAssembly().Location;
        if (!String.Equals(Installed(Launcher.Version), self, Same))
            throw new InvalidDataException("当前工作台和登记的安装位置不同。");
        using (update.VerifiedPackage()) { }
        File.Copy(self, update.helper, false);
        var args = "--complete-update " + Process.GetCurrentProcess().Id + " " +
                   update.nonce + " " + update.version + " " + update.hash;
        using (var process = Process.Start(new ProcessStartInfo(update.helper, args)
            { WorkingDirectory = update.folder, UseShellExecute = false }))
        {
            if (process == null) throw new IOException("更新助手未能启动。");
        }
    }

    internal static int Finish(string[] args)
    {
        try
        {
            int pid;
            if (args.Length != 5 || !Int32.TryParse(args[1], out pid) || pid <= 0)
                throw new InvalidDataException("更新助手参数无效。");
            var update = new StudioUpdate("SAIBO_UPDATE " + args[2] + " " + args[3] + " " + args[4]);
            CheckPath(update.helper);
            if (!String.Equals(update.helper, Assembly.GetExecutingAssembly().Location, Same))
                throw new InvalidDataException("更新助手位置无效。");
            Process previous = null;
            try { previous = Process.GetProcessById(pid); }
            catch (ArgumentException) { /* The launcher already exited. */ }
            using (previous)
            {
                if (previous != null && !previous.WaitForExit(60000))
                    throw new TimeoutException("启动器仍在运行，请等待它退出。");
            }
            update.Install();
            return 0;
        }
        catch (Exception error)
        {
            Launcher.Log("更新未完成：" + error);
#if !UPDATE_PROOF
            MessageBox.Show("更新未完成。\n" + error.Message + "\n请核对已安装版本和数据目录中的 launcher.log。",
                Launcher.Name, MessageBoxButtons.OK, MessageBoxIcon.Warning);
#endif
            return 1;
        }
    }

    private void Install()
    {
        string exe = Installed(Launcher.Version);
        string directory = Path.GetDirectoryName(exe);
        string options = "/SP- /SILENT /NORESTART /NOCLOSEAPPLICATIONS /RESTARTEXITCODE=3010 /SAIBOUPDATE=1 /DIR=\"" +
                         directory + "\"";
#if UPDATE_PROOF
        // The fixture is built locally by this job. Exercise marking on test data.
        string sample = Path.Combine(folder, "origin-test.bin");
        File.WriteAllText(sample, "fixture");
        MarkInternetDownload(sample);
        MarkInternetDownload(sample);
        options += " /SUPPRESSMSGBOXES";
#else
        MarkInternetDownload(package);
#endif
        Launcher.Log("准备安装 Windows " + version);
        using (VerifiedPackage())
        using (var setup = Process.Start(new ProcessStartInfo(package, options)
            { WorkingDirectory = folder, UseShellExecute = true }))
        {
            if (setup == null) throw new IOException("安装程序没有启动。");
            setup.WaitForExit();
            if (setup.ExitCode == 3010) throw new IOException("请保存工作并重新启动 Windows 后核对版本。");
            if (setup.ExitCode != 0) throw new IOException("安装取消或失败，退出码 " + setup.ExitCode + "。");
        }
        if (!String.Equals(Installed(version), exe, Same))
            throw new IOException("安装路径发生变化，请核对程序位置。");
        var restart = new ProcessStartInfo(exe) { WorkingDirectory = directory, UseShellExecute = true };
#if UPDATE_PROOF
        restart.Arguments = "--smoke-test";
#endif
        using (var app = Process.Start(restart))
        {
            if (app == null) throw new IOException("安装完成，但未能重新打开工作台。");
#if UPDATE_PROOF
            if (!app.WaitForExit(90000) || app.ExitCode != 0)
                throw new IOException("重启后的检查失败。");
#endif
        }
        Launcher.Log("更新后已启动 Windows " + version);
        try { File.Delete(package); }
        catch (IOException) { Launcher.Log("请稍后清理已用过的安装包。"); }
        catch (UnauthorizedAccessException) { Launcher.Log("请稍后清理已用过的安装包。"); }
    }
}
